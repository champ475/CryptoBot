"""Command line: ctrader data download|update|validate|list|markets,
ctrader backtest run|list|sweep|walkforward|verdict|holdout, ctrader score,
ctrader paper init|run|once|status|trades|report|pause|resume|replay"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from ctrader.backtest import costs
from ctrader.backtest.benchmarks import run_benchmarks
from ctrader.backtest.engine import run_backtest
from ctrader.backtest.metrics import compute_metrics
from ctrader.backtest.report import write_report
from ctrader.backtest.research import (
    append_log,
    benchmark_metrics,
    evaluate_sweep,
    evaluate_walkforward,
    holdout_already_run,
    holdout_verdict,
    parse_grid,
    regime_report,
    strategy_verdict,
)
from ctrader.backtest.scoring import append_scoreboard, score_strategy, scorecard_markdown
from ctrader.backtest.validation import holdout_cutoff, split_holdout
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


def _load_units(args, settings, conn, include_holdout: bool = False):
    """Load clean candles for the requested pairs plus the benchmark pair.

    Returns (units, bench_candles, holdout_start). The holdout is withheld unless
    include_holdout (only the final `holdout` command passes True). Single-asset strategies run
    per pair; --basket runs all pairs together (rotation).
    """
    ex, rs = settings.data.exchange, settings.research
    pairs = _pairs(args, settings)
    wanted = list(dict.fromkeys([*pairs, rs.benchmark_pair]))
    loaded = {p: store.load_clean_candles(conn, ex, p, args.interval) for p in wanted}
    empty = [p for p, df in loaded.items() if df.empty]
    if empty:
        raise SystemExit(f"No stored {args.interval} data for: {', '.join(empty)}")
    cutoff = holdout_cutoff(loaded, settings.backtest.holdout_months)
    hstart = min(df.index[df.index > cutoff][0] for df in loaded.values()
                 if (df.index > cutoff).any())
    loaded = split_holdout(loaded, settings.backtest.holdout_months, include_holdout)
    bench = loaded[rs.benchmark_pair]
    if getattr(args, "basket", False):
        return [("+".join(pairs), {p: loaded[p] for p in pairs})], bench, hstart
    return [(p, {p: loaded[p]}) for p in pairs], bench, hstart


def _factory(name):
    return lambda **params: get_strategy(name, **params)


def _params_str(params: dict | None) -> str:
    return ", ".join(f"{k}={v:g}" if isinstance(v, float) else f"{k}={v}"
                     for k, v in (params or {}).items())


def _sweep_text(res, grid) -> str:
    sel, bench, sw = res["sel"], res["bench"], res["sweep"]
    if sel["selected"] is not None:
        r = sw.loc[sel["selected"]]
        return (f"selected {_params_str(res['params'])}: Sharpe {r['post_tax_sharpe']:.2f}, "
                f"DD {r['post_tax_max_drawdown']:.0%}, {int(r['round_trips'])} trips; "
                f"stability {sel['share']:.0%}; BTC Sharpe {bench['post_tax_sharpe']:.2f}")
    if sel["best"] is None:
        return "no valid result"
    return (f"no stable cell (stability {sel['share']:.0%}); "
            f"BTC Sharpe {bench['post_tax_sharpe']:.2f}")


def _print_sweep(strategy, label, res, grid) -> None:
    sw = res["sweep"]
    show = [*grid, "post_tax_sharpe", "inr_post_tax_cagr", "inr_post_tax_calmar",
            "post_tax_max_drawdown", "round_trips"]
    print(f"\n== {strategy} on {label}  {res['start'].date()} -> {res['end'].date()}  "
          f"({len(sw)} valid cells) ==")
    print(sw[show].sort_values("post_tax_sharpe", ascending=False).head(12)
          .to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    b = res["bench"]
    print(f"BTC buy&hold: post-tax Sharpe {b['post_tax_sharpe']:.2f}, INR-net Calmar "
          f"{b['inr_post_tax_calmar']:.2f}, DD {b['post_tax_max_drawdown']:.0%}")


def _log_sweep(settings, args, label, res) -> str:
    verdict = "PASS (sweep criteria)" if res["passed"] else "FAIL: " + "; ".join(res["fails"])
    append_log(settings.research_log_path, "sweep", args.strategy, label, args.interval,
               f"{res['start'].date()}..{res['end'].date()}", len(res["sweep"]),
               _sweep_text(res, None), verdict)
    return verdict


def _log_wf(settings, args, label, res) -> str:
    st = res["stats"]
    result = (f"{st['windows']} windows; positive {st['positive_share']:.0%}; median "
              f"{st['median']:.1%} vs BTC {st['bench_median']:.1%}" if st else "no windows")
    verdict = "PASS (walk-forward)" if res["passed"] else "FAIL: " + "; ".join(res["fails"])
    append_log(settings.research_log_path, "walkforward", args.strategy, label, args.interval,
               f"{res['start'].date()}..{res['end'].date()}", len(res["wf"]), result, verdict)
    return verdict


def _grid_or_exit(args) -> dict:
    grid = parse_grid(args.grid)
    if not grid:
        raise SystemExit("--grid is required, e.g. --grid fast=10,20 slow=50,100")
    return grid


def _run_dir(settings, kind, strategy, label):
    d = settings.reports_dir / (f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{kind}-"
                                f"{strategy}-{label.replace('+', '_')}")
    d.mkdir(parents=True, exist_ok=True)
    return d


def cmd_backtest_sweep(args, settings, conn) -> int:
    grid = _grid_or_exit(args)
    units, bench_c, _ = _load_units(args, settings, conn)
    cp, bt = settings.costs, settings.backtest
    for label, candles in units:
        res = evaluate_sweep(_factory(args.strategy), grid, candles, bench_c, cp,
                             bt.initial_capital, args.interval, bt.min_rebalance_weight,
                             settings.research, args.basket)
        _print_sweep(args.strategy, label, res, grid)
        out = _run_dir(settings, "sweep", args.strategy, label)
        res["sweep"].to_csv(out / "sweep.csv", index=False)
        print(f"{_sweep_text(res, grid)}\n{_log_sweep(settings, args, label, res)}\nSaved {out}")
    return 0


def cmd_backtest_walkforward(args, settings, conn) -> int:
    grid = _grid_or_exit(args)
    units, bench_c, _ = _load_units(args, settings, conn)
    cp, bt, rs = settings.costs, settings.backtest, settings.research
    train, test = args.train_months or rs.wf_train_months, args.test_months or rs.wf_test_months
    for label, candles in units:
        res = evaluate_walkforward(_factory(args.strategy), grid, candles, bench_c, cp,
                                   bt.initial_capital, args.interval, bt.min_rebalance_weight,
                                   rs, train, test, args.select_metric)
        verdict = _log_wf(settings, args, label, res)
        if res["wf"].empty:
            print(f"{label}: not enough history for {train}m train + {test}m test windows")
            continue
        out = _run_dir(settings, "wf", args.strategy, label)
        res["wf"].assign(params=res["wf"]["params"].astype(str),
                         btc_post_tax_return=res["bench_rets"]).to_csv(
            out / "walkforward.csv", index=False)
        show = res["wf"].assign(btc=res["bench_rets"])[
            ["test_start", "params", "post_tax_total_return", "btc"]]
        print(f"\n== walk-forward {args.strategy} on {label} ({train}m / {test}m) ==")
        print(show.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
        print(f"{verdict}\nSaved {out}")
    return 0


def cmd_backtest_verdict(args, settings, conn) -> int:
    """Sweep + walk-forward + regime report per unit, then the strategy-level verdict."""
    grid = _grid_or_exit(args)
    units, bench_c, _ = _load_units(args, settings, conn)
    cp, bt, rs = settings.costs, settings.backtest, settings.research
    train, test = args.train_months or rs.wf_train_months, args.test_months or rs.wf_test_months
    rows, summary, regime_lines = [], [], []
    for label, candles in units:
        sw = evaluate_sweep(_factory(args.strategy), grid, candles, bench_c, cp,
                            bt.initial_capital, args.interval, bt.min_rebalance_weight, rs,
                            args.basket)
        wf = evaluate_walkforward(_factory(args.strategy), grid, candles, bench_c, cp,
                                  bt.initial_capital, args.interval, bt.min_rebalance_weight, rs,
                                  train, test)
        _log_sweep(settings, args, label, sw)
        _log_wf(settings, args, label, wf)
        trips = 0
        if sw["params"] is not None:
            trips = int(sw["sweep"].loc[sw["sel"]["selected"], "round_trips"])
            rg = regime_report(_factory(args.strategy), sw["params"], candles, bench_c, cp,
                               bt.initial_capital, bt.min_rebalance_weight, rs, args.basket)
            regime_lines.append(f"{label}: {rg['note']} (bear excess {rg['bear_excess']:+.1%}, "
                                f"other {rg['other_excess']:+.1%})")
        rows.append({"label": label, "pairs": sorted(candles), "params": sw["params"],
                     "sweep_passed": sw["passed"], "wf_passed": wf["passed"],
                     "round_trips": trips, "sweep_fails": sw["fails"], "wf_fails": wf["fails"]})
        summary.append(f"{label:<12} sweep={'PASS' if sw['passed'] else 'fail'} "
                       f"wf={'PASS' if wf['passed'] else 'fail'} trips={trips} "
                       f"params={_params_str(sw['params']) or '-'}"
                       f" | {'; '.join(sw['fails'] + wf['fails']) or 'ok'}")
    passed, fails = strategy_verdict(rows, rs, args.basket)
    verdict = "PASS (dev window)" if passed else "FAIL: " + "; ".join(fails)
    print(f"\n== {args.strategy}: per-unit results ==")
    print("\n".join(summary))
    print("\nRegime (criterion 6):\n" + ("\n".join(regime_lines) or "n/a"))
    print(f"\nSTRATEGY VERDICT: {verdict}")
    out = _run_dir(settings, "verdict", args.strategy, "all")
    (out / "verdict.json").write_text(json.dumps(
        {"strategy": args.strategy, "interval": args.interval, "basket": args.basket,
         "grid": grid, "units": rows, "passed": passed, "fails": fails}, indent=2),
        encoding="utf-8")
    flagged = [ln for ln in regime_lines if "only in" in ln]
    append_log(settings.research_log_path, "verdict", args.strategy,
               f"{len(units)} unit(s)", args.interval, "dev window", 0,
               f"{sum(r['sweep_passed'] and r['wf_passed'] for r in rows)} unit(s) pass sweep+wf; "
               f"trips {sum(r['round_trips'] for r in rows)}"
               + (f"; regime flag: {len(flagged)}" if flagged else ""), verdict)
    print(f"Saved {out}")
    return 0


def cmd_backtest_holdout(args, settings, conn) -> int:
    """Final check (criterion 7): run locked parameters ONCE on the withheld months.

    Reads the units that passed the dev window from a verdict.json. Refuses to run a unit twice.
    """
    spec = json.loads(Path(args.verdict_file).read_text(encoding="utf-8"))
    args.strategy, args.interval, args.basket = spec["strategy"], spec["interval"], spec["basket"]
    args.pairs = ",".join(sorted({p for u in spec["units"] for p in u["pairs"]}))
    units, bench_c, hstart = _load_units(args, settings, conn, include_holdout=True)
    cp, bt, rs = settings.costs, settings.backtest, settings.research
    todo = {u["label"]: u for u in spec["units"] if u["sweep_passed"] and u["wf_passed"]}
    if not todo:
        print("No unit passed the development window; nothing to check on the holdout.")
        return 0
    for label, candles in units:
        if label not in todo:
            continue
        if holdout_already_run(settings.research_log_path, args.strategy, label):
            print(f"{label}: holdout already run for {args.strategy}. It is a one-shot check.")
            continue
        params = todo[label]["params"]
        res = run_backtest(get_strategy(args.strategy, **params), candles, cp, bt.initial_capital,
                           bt.min_rebalance_weight, trade_start=hstart, liquidate_at_end=True)
        m = compute_metrics(res, args.interval)
        b = benchmark_metrics(bench_c, rs.benchmark_pair, hstart, None, cp, bt.initial_capital,
                              args.interval, bt.min_rebalance_weight)
        ok, fails = holdout_verdict(m, b, rs)
        verdict = "PASS (holdout)" if ok else "FAIL: " + "; ".join(fails)
        result = (f"{_params_str(params)}: post-tax return {m['post_tax_total_return']:.1%} "
                  f"(BTC {b['post_tax_total_return']:.1%}), DD {m['post_tax_max_drawdown']:.0%}, "
                  f"Sharpe {m['post_tax_sharpe']:.2f} vs {b['post_tax_sharpe']:.2f}")
        print(f"{label}: {result}\n  {verdict}")
        append_log(settings.research_log_path, "holdout", args.strategy, label, args.interval,
                   f"{hstart.date()}..end", 1, result, verdict)
    return 0

def cmd_score(args, settings, conn) -> int:
    """Score strategies on one 0-100 scale (dev window only). One strategy, or --all."""
    if not args.all and not args.strategy:
        raise SystemExit("give --strategy NAME or --all")
    # equal_weight is a benchmark helper that needs a trimmed common window, so it is not scored
    names = [n for n in sorted(REGISTRY) if n != "equal_weight"] if args.all else [args.strategy]
    params = {} if args.all else parse_params(args.params)
    args.pairs = args.pairs or ",".join(settings.research.universe)
    cp, bt, rs, sc = settings.costs, settings.backtest, settings.research, settings.scoring
    when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
    forced = args.basket                      # None = decide per strategy
    loaded: dict[bool, tuple] = {}
    cards = []
    for name in names:
        cls = REGISTRY[name]
        basket = cls.multi_asset if forced is None else forced
        if basket not in loaded:
            view = argparse.Namespace(**{**vars(args), "basket": basket})
            loaded[basket] = _load_units(view, settings, conn)[:2]
        units, bench_c = loaded[basket]
        card = score_strategy(_factory(name) if not params else (lambda n=name, p=params: get_strategy(n, **p)),
                              name, params, units, bench_c, cp, bt.initial_capital, args.interval,
                              bt.min_rebalance_weight, rs, sc, basket)
        cards.append(card)
        if not args.no_log:
            append_scoreboard(settings.scoreboard_path, card, when)
        if not args.all:
            md = scorecard_markdown(card, sc)
            out = _run_dir(settings, "score", name, "all")
            (out / "scorecard.md").write_text(md, encoding="utf-8")
            print(md)
            print(f"Saved {out}")
    if args.all:
        print(f"{'Strategy':<20}{'Total':>6}  {'Grade':<10}{'Risk':>5}{'Grow':>5}{'DD':>5}"
              f"{'Cons':>5}{'Brdt':>5}  {'2x slip':>7}  Gates")
        for c in sorted(cards, key=lambda c: -c.total):
            s = c.scores
            print(f"{c.strategy:<20}{c.total:>6.0f}  {c.grade:<10}{s['risk_adjusted']:>5.0f}"
                  f"{s['growth']:>5.0f}{s['drawdown']:>5.0f}{s['consistency']:>5.0f}"
                  f"{s['breadth']:>5.0f}  {c.stress_total:>7.0f}  "
                  f"{'all pass' if c.gates_ok else 'fail'}")
    return 0


def _paper_app(settings, conn, sync=True):
    from ctrader.app.paper_app import PaperApp
    from ctrader.notify.telegram import make_notifier

    sec = settings.secrets
    return PaperApp(conn, settings, notifier=make_notifier(sec.telegram_bot_token, sec.telegram_chat_id),
                    sync=sync)


def cmd_paper(args, settings, conn) -> int:
    from ctrader.app import daemon
    from ctrader.app.commands import CommandHandler
    from ctrader.app.paper_app import init_run
    from ctrader.app.paper_store import PaperStore
    from ctrader.app.replay import replay
    from ctrader.notify.telegram import make_notifier

    sec = settings.secrets
    sub = args.paper_cmd
    if sub == "init":
        info = init_run(conn, settings, rate=args.rate, reset=args.reset, discard=args.discard)
        if info["archived_as"]:
            print(f"Previous run archived as {info['archived_as']!r} (still visible in the dashboard).")
        print(f"Paper account created: INR {info['initial_inr']:,.0f} -> {info['initial_cash']:,.2f} USDT "
              f"at {info['rate']:.2f} INR/USDT (after modelled conversion costs).")
        return 0
    if sub == "replay":
        return _paper_replay(args, settings, conn, replay)
    ps = PaperStore(conn, settings.paper.run_id)
    if not ps.exists():
        print("No paper run yet. Run `ctrader paper init` first.")
        return 1
    if sub in ("pause", "resume"):
        app = _paper_app(settings, conn, sync=False)
        print(CommandHandler(app, sec.telegram_chat_id).handle("/" + sub))
        return 0
    app = _paper_app(settings, conn, sync=not args.no_sync if sub == "once" else sub == "run")
    if sub == "status":
        print(app.status_text())
        print(app.positions_text())
        for t, lvl, msg in reversed(app.store.recent_log(5)):
            print(f"  [{lvl}] {pd.Timestamp(t, unit='ms', tz='UTC'):%Y-%m-%d %H:%M} {msg}")
        return 0
    if sub == "trades":
        from ctrader.app.paper_report import trades_table
        print(trades_table(app.store, None if args.all else args.last))
        return 0
    if sub == "report":
        from ctrader.app.paper_report import summary, summary_text
        print(summary_text(summary(app.store, conn, settings.data.exchange,
                                   settings.costs.slippage_bps)))
        out = app.export_reports()
        print()
        print(f"Files written to {out}")
        return 0
    if sub == "once":
        res = app.tick(force=args.force)
        if res is not None:
            app.export_reports()
        if res is None:
            print("Nothing to do: the newest closed bar is already processed (or not due yet).")
        else:
            print(f"Processed bar: {len(res.trades)} trade(s), equity {res.equity:,.2f}"
                  + (f", skipped: {res.skipped}" if res.skipped else ""))
        return 0
    if sub == "run":
        notifier = make_notifier(sec.telegram_bot_token, sec.telegram_chat_id)
        print("Paper trader running. Ctrl+C to stop. Telegram: "
              + ("on" if notifier.enabled else "off (no token in .env)"))
        try:
            daemon.serve(app, CommandHandler(app, sec.telegram_chat_id), notifier,
                         settings.paper.poll_s)
        except KeyboardInterrupt:
            print("Stopped.")
        return 0
    return 1


def _paper_replay(args, settings, conn, replay) -> int:
    """Replay the configured strategy over stored history through the paper Runner and through
    the backtester; both must produce the same trades (the Phase 4 equivalence check)."""
    pc, ex = settings.paper, settings.data.exchange
    candles = {p: store.load_clean_candles(conn, ex, p, pc.interval) for p in pc.pairs}
    candles = split_holdout(candles, settings.backtest.holdout_months)
    cut = pd.Timestamp(args.start, tz="UTC") if args.start else None
    candles = {p: (df[df.index >= cut] if cut is not None else df).iloc[: args.bars or None]
               for p, df in candles.items()}
    if len(candles) > 1:  # known 1h/4h gaps differ per pair: compare on the shared bars only
        common = sorted(set.intersection(*(set(df.index) for df in candles.values())))
        candles = {p: df.loc[common] for p, df in candles.items()}
    cap = settings.backtest.initial_capital
    mrw = settings.backtest.min_rebalance_weight
    ps, _ = replay(get_strategy(pc.strategy, **pc.params), candles, settings.costs, cap, mrw)
    bt = run_backtest(get_strategy(pc.strategy, **pc.params), candles, settings.costs, cap, mrw)
    a = ps.trades()[["pair", "side", "qty", "price", "fee", "tds"]].reset_index(drop=True)
    b = bt.trades[["pair", "side", "qty", "price", "fee", "tds"]].reset_index(drop=True)
    same = len(a) == len(b) and (a.empty or ((a[["qty", "price", "fee", "tds"]] - b[["qty", "price", "fee", "tds"]]).abs().max().max() < 1e-9
                                             and (a[["pair", "side"]] == b[["pair", "side"]]).all().all()))
    print(f"Replay: {len(a)} paper trades vs {len(b)} backtest trades over "
          f"{len(next(iter(candles.values())))} bars -> {'IDENTICAL' if same else 'MISMATCH'}")
    return 0 if same else 2


def cmd_dashboard(args, settings, conn) -> int:
    from ctrader.dashboard.server import serve

    conn.close()  # the server opens its own read-only connections per request
    serve(settings, args.host, args.port)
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

    for name, fn, helptext in [("sweep", cmd_backtest_sweep, "parameter grid on the development window"),
                               ("walkforward", cmd_backtest_walkforward,
                                "rolling train/test validation on the development window"),
                               ("verdict", cmd_backtest_verdict,
                                "sweep + walk-forward + regime, then the strategy-level verdict")]:
        r = bsub.add_parser(name, help=helptext)
        r.add_argument("--strategy", required=True)
        r.add_argument("--pairs", help="comma-separated pairs (default: all configured)")
        r.add_argument("--interval", default="1d", choices=["1h", "4h", "1d"])
        r.add_argument("--grid", nargs="+", required=True, help="k=v1,v2,... per parameter")
        r.add_argument("--basket", action="store_true",
                       help="run all pairs together (rotation) instead of one run per pair")
        if name in ("walkforward", "verdict"):
            r.add_argument("--train-months", type=int)
            r.add_argument("--test-months", type=int)
            r.add_argument("--select-metric", default="post_tax_sharpe")
        r.set_defaults(func=fn)

    pp = sub.add_parser("paper", help="paper trading: init, run, once, status, trades, report, pause, resume, replay")
    psub = pp.add_subparsers(dest="paper_cmd", required=True)
    pi = psub.add_parser("init", help="create the virtual account (INR converted to USDT)")
    pi.add_argument("--rate", type=float, help="USDT/INR rate (default: live I-USDT_INR book)")
    pi.add_argument("--reset", action="store_true",
                    help="archive the existing paper run and start a new one")
    pi.add_argument("--discard", action="store_true",
                    help="with --reset: DELETE the old run instead of archiving it")
    po = psub.add_parser("once", help="process the newest closed bar now (if new)")
    po.add_argument("--no-sync", action="store_true", help="do not download candles first")
    po.add_argument("--force", action="store_true", help="ignore the bar timing")
    for name, h in (("run", "run unattended (the daemon)"), ("status", "show account and state"),
                    ("pause", "stop new orders"), ("resume", "resume (clears a halt)")):
        psub.add_parser(name, help=h)
    pt = psub.add_parser("trades", help="list executed paper trades")
    pt.add_argument("--last", type=int, default=20, help="show the newest N (default 20)")
    pt.add_argument("--all", action="store_true", help="show every trade")
    psub.add_parser("report", help="analyse the run and write CSVs to reports/paper/<run_id>/")
    pr = psub.add_parser("replay", help="paper engine vs backtester on the same history")
    pr.add_argument("--start", help="first date YYYY-MM-DD")
    pr.add_argument("--bars", type=int, help="limit the number of bars")
    pp.set_defaults(func=cmd_paper)

    sc = sub.add_parser("score", help="score strategies on one 0-100 scale (dev window only)")
    sc.add_argument("--strategy", help="registered strategy name")
    sc.add_argument("--all", action="store_true", help="score every registered strategy (defaults)")
    sc.add_argument("--params", nargs="*", help="strategy parameters as key=value")
    sc.add_argument("--pairs", help="comma-separated pairs (default: the research universe)")
    sc.add_argument("--interval", default="1d", choices=["1h", "4h", "1d"])
    sc.add_argument("--basket", action="store_true", default=None,
                    help="force one basket run (default: automatic from the strategy)")
    sc.add_argument("--no-log", action="store_true", help="do not append to docs/scoreboard.md")
    sc.set_defaults(func=cmd_score)

    ho = bsub.add_parser("holdout", help="one-shot final check of dev-window survivors on the holdout")
    ho.add_argument("--verdict-file", required=True, help="verdict.json written by `verdict`")
    ho.set_defaults(func=cmd_backtest_holdout)

    db = sub.add_parser("dashboard", help="local web dashboard (read-only) for paper runs")
    db.add_argument("--port", type=int, default=8050)
    db.add_argument("--host", default="127.0.0.1",
                    help="bind address (default: this PC only)")
    db.set_defaults(func=cmd_dashboard)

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
