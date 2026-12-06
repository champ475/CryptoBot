"""Command line: ctrader data download|update|validate|list|markets"""

from __future__ import annotations

import argparse
import json
import time

from ctrader.config import load_settings
from ctrader.data import store
from ctrader.data.coindcx_client import CoinDCXClient
from ctrader.data.downloader import sync_all
from ctrader.data.validate import validate_candles
from ctrader.db import connect
from ctrader.logging_setup import setup_logging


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
