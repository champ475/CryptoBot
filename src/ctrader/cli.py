"""Command line: ctrader data download|update|validate|list|markets, ctrader backtest run|list"""

from __future__ import annotations

import argparse
import json
import time

import pandas as pd

from ctrader.backtest import costs
from ctrader.backtest.benchmarks import run_benchmarks
from ctrader.backtest.engine import run_backtest
from ctrader.backtest.report import write_report
from ctrader.backtest.validation import split_holdout
from ctrader.config import load_settings
from ctrader.data import store
from ctrader.data.coindcx_client import CoinDCXClient
from ctrader.data.downloader import sync_all
from ctrader.data.validate import validate_candles
from ctrader.db import connect
from ctrader.logging_setup import setup_logging
from ctrader.strategies import REGISTRY, get_strategy


def _pairs(args, settings) -> list[str]:
    return args.pairs.split(",") if args.pairs else settings.data.pairs


def _all_intervals(settings) -> list[str]:
    return settings.data.native_intervals + list(settings.data.derived_intervals)


def cmd_sync(args, settings, conn) -> int:
    client = CoinDCXClient(min_interval_s=settings.data.min_request_interval_s)
    derived = {k: (v.source, v.rule) for k, v in settings.data.derived_intervals.items()}
    native = args.intervals.split(",") if args.intervals else settings.data.native_intervals
    res = sync_all(
        conn, client, settings.data.exchange, _pairs(args, settings), native, derived,
        settings.data.request_limit, progress=print,
    )
    failed = [k for k, v in res.items() if v < 0]
    print(f"\nDone. New rows: {sum(v for v in res.values() if v > 0)}. Failures: {len(failed)}")
    return 1 if failed else 0


def cmd_validate(args, settings, conn) -> int:
    ex = settings.data.exchange
    bad = 0
    for pair in _pairs(args, settings):
        for interval in _all_intervals(settings):
            df = store.load_candles(conn, ex, pair, interval)
            if df.empty:
                continue
            rep = validate_candles(df, interval)
            status = "OK " if rep.ok else "BAD"
            bad += 0 if rep.ok else 1
            extra = ""
            if not rep.ok:
                extra = (
                    f" gaps={len(rep.gaps)}(missing {rep.missing_candles}) bad_ohlc={rep.bad_ohlc}"
                    f" non_positive={rep.non_positive} neg_vol={rep.negative_volume}"
                    f" dup/unsorted={rep.unsorted_or_duplicate}"
                )
            print(f"[{status}] {pair:<12} {interval:<3} rows={rep.rows}{extra}")
            if args.verbose:
                for g in rep.gaps[:10]:
                    print(f"        gap {g[0]} -> {g[1]} ({g[2]} missing)")
    return 1 if bad else 0


def cmd_list(args, settings, conn) -> int:
    df = store.summary(conn, settings.data.exchange)
    print(df.to_string(index=False) if not df.empty else "No data stored yet.")
    return 0


def cmd_markets(args, settings, conn) -> int:
    client = CoinDCXClient(min_interval_s=settings.data.min_request_interval_s)
    markets = client.get_markets_details()
    now = int(time.time() * 1000)
    conn.executemany(
        "INSERT OR REPLACE INTO market_snapshots (exchange, fetched_at, pair, details) VALUES (?,?,?,?)",
        [(settings.data.exchange, now, m["pair"], json.dumps(m)) for m in markets if m.get("pair")],
    )
    conn.commit()
    active = [m for m in markets if m.get("status") == "active"]
    print(f"Stored snapshot of {len(markets)} markets ({len(active)} active).")
    return 0


def _coerce(v: str):
    for cast in (int, float):
        try:
            return cast(v)
        except ValueError:
            pass
    return v


def parse_params(items: list[str] | None) -> dict:
    out = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"--params expects key=value, got {item!r}")
        k, v = item.split("=", 1)
        out[k] = _coerce(v)
    return out


def cmd_backtest_list(args, settings, conn) -> int:
    for name in sorted(REGISTRY):
        print(name)
    return 0


def cmd_backtest_run(args, settings, conn) -> int:
    ex = settings.data.exchange
    pairs = _pairs(args, settings) if args.pairs else ["B-BTC_USDT"]
    candles = {p: store.load_clean_candles(conn, ex, p, args.interval) for p in pairs}
    empty = [p for p, df in candles.items() if df.empty]
    if empty:
        print(f"No stored {args.interval} data for: {', '.join(empty)}. Run `ctrader data download`.")
        return 1
    notes = []
    candles = split_holdout(candles, settings.backtest.holdout_months, args.include_holdout)
    notes.append(
        "Holdout INCLUDED (final check only)" if args.include_holdout
        else f"Last {settings.backtest.holdout_months} months withheld as holdout"
    )
    if args.end:
        end = pd.Timestamp(args.end, tz="UTC")
        candles = {p: df[df.index < end] for p, df in candles.items()}
    start = pd.Timestamp(args.start, tz="UTC") if args.start else None
    rules = {}
    for p in pairs:
        r = costs.load_market_rules(conn, ex, p)
        if r:
            rules[p] = r
    strat = get_strategy(args.strategy, **parse_params(args.params))
    capital = args.capital or settings.backtest.initial_capital
    mrw = settings.backtest.min_rebalance_weight
    res = run_backtest(strat, candles, settings.costs, capital, mrw, start, rules,
                       liquidate_at_end=True)
    results = {args.strategy: res, **run_benchmarks(candles, settings.costs, capital, mrw, start)}
    out = write_report(results, args.strategy, args.interval, settings.reports_dir, notes)
    print((out / "summary.md").read_text(encoding="utf-8"))
    print(f"Report written to {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ctrader")
    sub = parser.add_subparsers(dest="group", required=True)
    data = sub.add_parser("data", help="market data commands")
    dsub = data.add_subparsers(dest="cmd", required=True)
    for name, fn, helptext in [
        ("download", cmd_sync, "backfill full history for pairs/intervals"),
        ("update", cmd_sync, "fetch only candles newer than stored"),
        ("validate", cmd_validate, "check gaps and OHLC sanity"),
        ("list", cmd_list, "show stored row counts and ranges"),
        ("markets", cmd_markets, "store a markets_details snapshot"),
    ]:
        p = dsub.add_parser(name, help=helptext)
        p.add_argument("--pairs", help="comma-separated CoinDCX pairs, e.g. B-BTC_USDT,B-ETH_USDT")
        if name in ("download", "update"):
            p.add_argument("--intervals", help="comma-separated native intervals, e.g. 1h,1d")
        if name == "validate":
            p.add_argument("-v", "--verbose", action="store_true")
        p.set_defaults(func=fn)

    bt = sub.add_parser("backtest", help="backtesting commands")
    bsub = bt.add_subparsers(dest="cmd", required=True)
    bsub.add_parser("list", help="list available strategies").set_defaults(func=cmd_backtest_list)
    run = bsub.add_parser("run", help="run a strategy plus benchmarks and write a report")
    run.add_argument("--strategy", required=True)
    run.add_argument("--pairs", help="comma-separated pairs (one quote currency); default BTC_USDT")
    run.add_argument("--interval", default="1d", choices=["1h", "4h", "1d"])
    run.add_argument("--start", help="first traded date, YYYY-MM-DD (earlier bars = warm-up)")
    run.add_argument("--end", help="exclusive end date, YYYY-MM-DD")
    run.add_argument("--capital", type=float, help="initial capital (default from settings)")
    run.add_argument("--params", nargs="*", help="strategy parameters as key=value")
    run.add_argument("--include-holdout", action="store_true",
                     help="include the withheld final months (final check only)")
    run.set_defaults(func=cmd_backtest_run)

    args = parser.parse_args(argv)
    settings = load_settings()
    setup_logging(settings.log_dir)
    conn = connect(settings.db_path)
    try:
        return args.func(args, settings, conn)
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
