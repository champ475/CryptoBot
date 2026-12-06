import argparse

import numpy as np
import pandas as pd
import pytest
from conftest import ZERO, bars

from ctrader.backtest.engine import run_backtest
from ctrader.backtest.metrics import compute_metrics
from ctrader.backtest.research import (
    append_log,
    neighbours,
    parse_grid,
    select_params,
    sweep_verdict,
    walkforward_verdict,
)
from ctrader.backtest.validation import param_sweep, valid_grid
from ctrader.cli import cmd_backtest_sweep, cmd_backtest_walkforward
from ctrader.config import CostSettings, ResearchSettings, Settings
from ctrader.data import store
from ctrader.strategies import REGISTRY
from ctrader.strategies.base import Strategy

DAY = 86_400_000


class SmaTrend(Strategy):
    """Test-only: long when close > SMA(n). Rejects n < 2 like a real strategy would."""

    name = "test_sma"

    def __init__(self, n=20, bad=0):
        if n < 2:
            raise ValueError("n must be >= 2")
        self.n = n

    def target_weights(self, history):
        out = {}
        for p, df in history.items():
            if len(df) >= self.n and df["close"].iloc[-1] > df["close"].iloc[-self.n:].mean():
                out[p] = 1.0 / len(history)
        return out


def test_parse_grid():
    assert parse_grid(["a=1,2", "b=0.5", "c=x,y"]) == {"a": [1, 2], "b": [0.5], "c": ["x", "y"]}
    with pytest.raises(SystemExit):
        parse_grid(["oops"])


def _grid_df():
    rows = [{"a": a, "b": b, "post_tax_sharpe": 1.0 + a * 0.1 + b * 0.01}
            for a in (1, 2, 3) for b in (10, 20, 30)]
    return pd.DataFrame(rows)


def test_neighbours_are_one_step_in_one_parameter():
    df = _grid_df()
    centre = int(df.index[(df.a == 2) & (df.b == 20)][0])
    nb = neighbours(df, ["a", "b"], centre)
    assert sorted(zip(df.loc[nb, "a"], df.loc[nb, "b"], strict=True)) == [
        (1, 20), (2, 10), (2, 30), (3, 20)]
    corner = int(df.index[(df.a == 1) & (df.b == 10)][0])
    assert len(neighbours(df, ["a", "b"], corner)) == 2


def test_select_params_picks_median_of_stable_neighbourhood_not_best():
    df = _grid_df()  # best cell is a=3,b=30
    sel = select_params(df, ["a", "b"], bench_sharpe=0.5, min_share=0.7)
    assert sel["stable"] and sel["share"] == 1.0
    assert sel["selected"] != sel["best"]
    assert df.loc[sel["best"], ["a", "b"]].tolist() == [3, 30]


def test_select_params_rejects_isolated_spike():
    df = _grid_df()
    df["post_tax_sharpe"] = 0.1
    df.loc[4, "post_tax_sharpe"] = 5.0  # one spike, neighbours weak
    sel = select_params(df, ["a", "b"], bench_sharpe=0.5, min_share=0.7)
    assert not sel["stable"] and sel["selected"] is None
    ok, fails = sweep_verdict(sel, df, {"post_tax_sharpe": 0.5, "inr_post_tax_calmar": 0.5},
                              ResearchSettings())
    assert not ok and "stability" in fails[0]


def test_sweep_verdict_flags_drawdown_and_benchmark():
    df = pd.DataFrame([{"a": 1, "post_tax_sharpe": 0.4, "inr_post_tax_calmar": 0.1,
                        "post_tax_max_drawdown": -0.6, "round_trips": 5}])
    sel = {"stable": True, "selected": 0, "share": 1.0, "best": 0}
    ok, fails = sweep_verdict(sel, df, {"post_tax_sharpe": 0.9, "inr_post_tax_calmar": 0.9},
                              ResearchSettings())
    assert not ok and len(fails) == 3  # trips are a strategy-level check


def test_walkforward_verdict():
    wf = pd.DataFrame({"post_tax_total_return": [0.1, 0.05, -0.02, 0.03]})
    ok, fails, st = walkforward_verdict(wf, [0.0, 0.0, 0.0, 0.0], ResearchSettings())
    assert ok and st["positive_share"] == 0.75
    ok, fails, _ = walkforward_verdict(wf, [0.5, 0.5, 0.5, 0.5], ResearchSettings())
    assert not ok and "median" in fails[0]
    ok, fails, _ = walkforward_verdict(wf.assign(post_tax_total_return=[0.1, -1, -1, 0.1]),
                                       [0, 0, 0, 0], ResearchSettings())
    assert not ok and "positive windows" in fails[0]


def test_append_log_creates_header_then_only_appends(tmp_path):
    f = tmp_path / "docs" / "log.md"
    append_log(f, "sweep", "s", "B-X_USDT", "1d", "a..b", 9, "res | pipe", "FAIL: x")
    append_log(f, "walkforward", "s", "B-X_USDT", "1d", "a..b", 4, "res", "PASS")
    lines = f.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Research log" and sum(ln.startswith("| 20") for ln in lines) == 2
    assert "res / pipe" in f.read_text(encoding="utf-8")


def test_valid_grid_drops_invalid_combinations():
    g = valid_grid(SmaTrend, {"n": [1, 5, 10]})
    assert [p["n"] for p in g] == [5, 10]
    with pytest.raises(ValueError):
        valid_grid(SmaTrend, {"n": [0, 1]})
    c = {"B-X_USDT": bars(np.linspace(100, 200, 80))}
    assert list(param_sweep(SmaTrend, {"n": [1, 5]}, c, ZERO, 1000, "1d")["n"]) == [5]


def test_post_tax_metrics_deduct_tax_when_booked():
    px = [100.0] * 5 + [150.0] * 5
    cfg = CostSettings(fee_pct_by_quote={"USDT": 0.0}, gst_on_fee_pct=0, slippage_bps=0,
                       tds_sell_pct=0, tax_gain_pct=30.0)

    class OneShot(Strategy):
        def target_weights(self, history):
            return {"B-X_USDT": 1.0 if len(history["B-X_USDT"]) < 8 else 0.0}

    res = run_backtest(OneShot(), {"B-X_USDT": bars(px)}, cfg, 1000.0, liquidate_at_end=True)
    m = compute_metrics(res, "1d")
    assert m["post_tax_final_equity"] == pytest.approx(1000 + 0.7 * 500)
    assert m["post_tax_max_drawdown"] <= 0
    assert not np.isnan(m["post_tax_sharpe"])


def test_post_tax_metrics_no_trades():
    class Idle(Strategy):
        def target_weights(self, history):
            return {}

    res = run_backtest(Idle(), {"B-X_USDT": bars([100.0] * 10)}, ZERO, 1000.0)
    m = compute_metrics(res, "1d")
    assert m["post_tax_max_drawdown"] == 0 and np.isnan(m["post_tax_sharpe"])


# ---- CLI end to end ----

def _fill(conn, pair, n=1800, seed=3):
    rng = np.random.default_rng(seed)
    px = 100 * np.cumprod(1 + rng.normal(0.001, 0.02, n))
    start = int(pd.Timestamp("2020-01-01", tz="UTC").timestamp() * 1000)
    store.upsert_candles(conn, "coindcx", pair, "1d", [
        {"time": start + i * DAY, "open": px[i], "high": px[i] * 1.01, "low": px[i] * 0.99,
         "close": px[i], "volume": 5.0} for i in range(n)])


def _args(**kw):
    base = {"strategy": "test_sma", "pairs": "B-ETH_USDT,B-SOL_USDT", "interval": "1d",
            "grid": ["n=1,5,10,20"], "basket": False, "train_months": None,
            "test_months": None, "select_metric": "post_tax_sharpe"}
    return argparse.Namespace(**{**base, **kw})


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setitem(REGISTRY, "test_sma", SmaTrend)
    s = Settings()
    s.backtest.reports_dir = str(tmp_path / "reports")
    s.research.research_log = str(tmp_path / "log.md")
    return s


@pytest.fixture
def filled(conn):
    for i, p in enumerate(("B-BTC_USDT", "B-ETH_USDT", "B-SOL_USDT")):
        _fill(conn, p, seed=i + 1)
    return conn


def test_sweep_cli_logs_each_pair_and_withholds_holdout(filled, settings, capsys):
    assert cmd_backtest_sweep(_args(), settings, filled) == 0
    out = capsys.readouterr().out
    assert "B-ETH_USDT" in out and "B-SOL_USDT" in out and "BTC buy&hold" in out
    log = settings.research_log_path.read_text(encoding="utf-8")
    assert log.count("| sweep |") == 2
    last = pd.Timestamp("2020-01-01", tz="UTC") + pd.Timedelta(days=1799)
    for csv in settings.reports_dir.glob("*sweep*/sweep.csv"):
        assert len(pd.read_csv(csv)) == 3  # n=1 rejected as invalid, 3 cells remain
    assert str(last.date()) not in log  # run ended 12 months before the final bar


def test_walkforward_cli_logs_and_scores_windows(filled, settings, capsys):
    assert cmd_backtest_walkforward(_args(pairs="B-ETH_USDT"), settings, filled) == 0
    out = capsys.readouterr().out
    assert "walk-forward" in out and "windows" in out
    log = settings.research_log_path.read_text(encoding="utf-8")
    assert log.count("| walkforward |") == 1 and ("PASS" in log or "FAIL" in log)
    (d,) = list(settings.reports_dir.glob("*wf*"))
    wf = pd.read_csv(d / "walkforward.csv")
    assert len(wf) >= 2 and "btc_post_tax_return" in wf.columns


def test_basket_mode_is_one_run(filled, settings, capsys):
    cmd_backtest_sweep(_args(basket=True), settings, filled)
    assert settings.research_log_path.read_text(encoding="utf-8").count("| sweep |") == 1


def test_missing_benchmark_data_exits(conn, settings):
    _fill(conn, "B-ETH_USDT")
    with pytest.raises(SystemExit):
        cmd_backtest_sweep(_args(pairs="B-ETH_USDT"), settings, conn)


# ---- strategy-level verdict, regime, holdout ----

def test_strategy_verdict_sums_trips_and_needs_breadth():
    from ctrader.backtest.research import strategy_verdict

    rs = ResearchSettings()
    unit = lambda lab, ok, trips: {"label": lab, "sweep_passed": ok, "wf_passed": ok,
                                   "round_trips": trips}
    ok, fails = strategy_verdict([unit("A", True, 12), unit("B", True, 10), unit("C", True, 9)],
                                 rs, basket=False)
    assert ok and not fails                      # 31 trips summed, 3 pairs pass
    ok, fails = strategy_verdict([unit("A", True, 12), unit("B", True, 10), unit("C", False, 9)],
                                 rs, basket=False)
    assert not ok and any("pairs" in f for f in fails)
    ok, fails = strategy_verdict([unit("A", True, 5), unit("B", True, 5), unit("C", True, 5)],
                                 rs, basket=False)
    assert not ok and "15 < 30" in fails[0]
    ok, _ = strategy_verdict([unit("A+B+C", True, 40)], rs, basket=True)
    assert ok                                    # a basket is one run over many assets


def test_holdout_verdict():
    from ctrader.backtest.research import holdout_verdict

    rs = ResearchSettings()
    bench = {"post_tax_sharpe": 0.5, "inr_post_tax_calmar": 0.4}
    good = {"post_tax_sharpe": 0.9, "inr_post_tax_calmar": 0.8, "post_tax_max_drawdown": -0.2}
    assert holdout_verdict(good, bench, rs) == (True, [])
    ok, fails = holdout_verdict({**good, "post_tax_max_drawdown": -0.7}, bench, rs)
    assert not ok and "drawdown" in fails[0]
    ok, fails = holdout_verdict({**good, "post_tax_sharpe": 0.1}, bench, rs)
    assert not ok and "Sharpe" in fails[0]


def test_regime_report_flags_single_regime_wins():
    from ctrader.backtest.research import regime_report

    idx = pd.date_range("2018-01-01", "2023-12-31", freq="D", tz="UTC", name="open_time")
    t = np.arange(len(idx))
    px = pd.Series(100 + 20 * np.sin(t / 150.0) + t * 0.05, index=idx)
    btc = pd.DataFrame({"open": px, "high": px + 1, "low": px - 1, "close": px, "volume": 1.0})
    rep = regime_report(lambda **k: SmaTrend(**k), {"n": 20}, {"B-BTC_USDT": btc}, btc, ZERO,
                        1000.0, 0.01, ResearchSettings(), basket=False)
    assert set(rep["table"].columns) == {"strategy", "btc", "excess"}
    assert {2018, 2022} <= set(rep["table"].index)
    assert isinstance(rep["flag"], bool) and rep["note"]


def test_verdict_and_holdout_cli_end_to_end_and_holdout_is_one_shot(filled, settings, capsys):
    import json

    from ctrader.cli import cmd_backtest_holdout, cmd_backtest_verdict

    settings.research.min_pairs_passing = 1
    args = _args(train_months=None, test_months=None)
    assert cmd_backtest_verdict(args, settings, filled) == 0
    out = capsys.readouterr().out
    assert "STRATEGY VERDICT" in out and "Regime" in out
    (vf,) = list(settings.reports_dir.glob("*verdict*/verdict.json"))
    spec = json.loads(vf.read_text(encoding="utf-8"))
    assert spec["strategy"] == "test_sma" and len(spec["units"]) == 2
    assert "| verdict |" in settings.research_log_path.read_text(encoding="utf-8")
    # force a pass so the holdout path runs, then confirm it only runs once per unit
    for u in spec["units"]:
        u["sweep_passed"] = u["wf_passed"] = True
        u["params"] = {"n": 20}
    vf.write_text(json.dumps(spec), encoding="utf-8")
    hargs = argparse.Namespace(verdict_file=str(vf))
    assert cmd_backtest_holdout(hargs, settings, filled) == 0
    log = settings.research_log_path.read_text(encoding="utf-8")
    assert log.count("| holdout |") == 2
    capsys.readouterr()
    cmd_backtest_holdout(hargs, settings, filled)
    assert "one-shot" in capsys.readouterr().out
    assert settings.research_log_path.read_text(encoding="utf-8").count("| holdout |") == 2


def test_dev_commands_never_load_holdout_months(filled, settings, capsys):
    from ctrader.cli import _load_units

    units, bench, hstart = _load_units(_args(), settings, filled)
    for _, candles in units:
        for df in candles.values():
            assert df.index[-1] < hstart
    assert bench.index[-1] < hstart
