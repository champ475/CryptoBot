import argparse

import numpy as np
import pandas as pd
import pytest

from ctrader.backtest.scoring import (
    ScoreCard,
    UnitResult,
    append_scoreboard,
    cagr_of,
    clip100,
    drawdown_of,
    gates,
    grade,
    half_year_positive_share,
    score_units,
    scorecard_markdown,
)
from ctrader.cli import cmd_score
from ctrader.config import ResearchSettings, ScoringSettings, Settings
from ctrader.data import store
from ctrader.strategies import REGISTRY
from ctrader.strategies.base import Strategy

SC = ScoringSettings()


def metrics(sharpe=0.8, cagr=0.3, dd=-0.4, trips=20, final=1.0):
    return {"post_tax_sharpe": sharpe, "inr_post_tax_cagr": cagr, "post_tax_max_drawdown": dd,
            "round_trips": trips, "inr_post_tax_final_equity": final}


def unit(label="A", m=None, b=None, halves=0.5):
    return UnitResult(label, m or metrics(), b or metrics(), halves)


def test_clip_and_grade():
    assert clip100(-5) == 0 and clip100(150) == 100 and clip100(42.5) == 42.5
    assert [grade(x) for x in (95, 70, 69.9, 50, 49.9, 30, 29.9, 0)] == [
        "strong", "strong", "promising", "promising", "weak", "weak", "poor", "poor"]


def test_matching_btc_scores_50_on_relative_parts():
    raw, scores, _ = score_units([unit()], SC)
    assert scores["risk_adjusted"] == 50 and scores["growth"] == 50
    assert raw["risk_adjusted"] == 0 and raw["growth"] == 0


def test_better_than_btc_scores_higher_and_caps_at_100():
    better = unit(m=metrics(sharpe=0.8 + SC.sharpe_scale, cagr=0.3 + SC.cagr_scale))
    _, scores, _ = score_units([better], SC)
    assert scores["risk_adjusted"] == 100 and scores["growth"] == 100
    huge = unit(m=metrics(sharpe=9, cagr=5))
    assert score_units([huge], SC)[1]["risk_adjusted"] == 100
    worse = unit(m=metrics(sharpe=-3, cagr=-0.9))
    assert score_units([worse], SC)[1]["risk_adjusted"] == 0


def test_drawdown_scale_endpoints():
    s = lambda dd: score_units([unit(m=metrics(dd=dd))], SC)[1]["drawdown"]
    assert s(-0.05) == 100 and s(-0.10) == pytest.approx(100)
    assert s(-0.80) == pytest.approx(0) and s(-1.0) == 0
    assert s(-0.45) == pytest.approx(50)         # midpoint of -10% and -80%


def test_total_loss_is_minus_100_not_zero_and_drawdown_is_floored():
    assert cagr_of(metrics(cagr=float("nan"), final=-5.0)) == -1.0
    assert cagr_of(metrics(cagr=0.25)) == 0.25
    assert drawdown_of(metrics(dd=-1.4)) == -1.0


def test_consistency_and_breadth_are_shares():
    units = [unit("A", m=metrics(sharpe=1.5), halves=1.0), unit("B", m=metrics(sharpe=0.1), halves=0.0),
             unit("C", m=metrics(sharpe=1.5), halves=0.5), unit("D", m=metrics(sharpe=0.1), halves=0.5)]
    raw, scores, _ = score_units(units, SC)
    assert raw["breadth"] == 0.5 and scores["breadth"] == 50
    assert raw["consistency"] == 0.5 and scores["consistency"] == 50


def test_nan_sharpe_from_a_strategy_that_never_trades_scores_as_zero_not_nan():
    idle = unit(m=metrics(sharpe=float("nan"), cagr=0.0, dd=0.0, trips=0))
    _raw, scores, total = score_units([idle], SC)
    assert not np.isnan(total) and scores["drawdown"] == 100 and scores["breadth"] == 0
    assert scores["risk_adjusted"] == 0          # 0 Sharpe is 0.8 below BTC's, past the full scale


def test_weights_normalised_and_total_is_the_weighted_average():
    _, scores, total = score_units([unit(halves=1.0)], SC)
    w = {"risk_adjusted": SC.w_risk_adjusted, "growth": SC.w_growth, "drawdown": SC.w_drawdown,
         "consistency": SC.w_consistency, "breadth": SC.w_breadth}
    assert total == pytest.approx(sum(scores[k] * w[k] for k in w) / sum(w.values()))
    assert sum(w.values()) == pytest.approx(1.0)


def test_half_year_positive_share():
    idx = pd.date_range("2020-01-01", "2021-12-31", freq="D", tz="UTC")
    eq = pd.Series(1000.0, index=idx)
    eq[eq.index >= "2020-07-01"] = 1100.0
    eq[eq.index >= "2021-01-01"] = 1050.0
    eq[eq.index >= "2021-07-01"] = 1200.0
    # halves: 2020H1 flat (not a gain), 2020H2 up, 2021H1 down, 2021H2 up
    assert half_year_positive_share(eq, 1000.0) == 0.5


def test_gates():
    rs = ResearchSettings()
    good = [unit(str(i), m=metrics(sharpe=1.2, dd=-0.3, trips=15)) for i in range(3)]
    raw = score_units(good, SC)[0]
    g = gates(good, raw, rs, basket=False)
    assert all(ok for ok, _ in g.values())
    bad = [unit("x", m=metrics(sharpe=0.1, dd=-0.9, trips=2))]
    g = gates(bad, score_units(bad, SC)[0], rs, basket=False)
    assert not any(ok for ok, _ in g.values())
    assert gates(good[:1], score_units(good[:1], SC)[0], rs, basket=True)["beats BTC Sharpe widely"][0]


def test_markdown_and_scoreboard_append(tmp_path):
    card = ScoreCard("s", {"n": 5}, "2020..2021", [unit()], *score_units([unit()], SC)[:2],
                     total=score_units([unit()], SC)[2], gates=gates([unit()], score_units([unit()], SC)[0],
                                                                    ResearchSettings(), False),
                     stress_total=40.0)
    md = scorecard_markdown(card, SC)
    assert "Total" in md and "risk_adjusted" in md and "Hard gates" in md
    f = tmp_path / "board.md"
    append_scoreboard(f, card, "2026-01-01 00:00")
    append_scoreboard(f, card, "2026-01-02 00:00")
    lines = f.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Scoreboard" and sum(ln.startswith("| 2026") for ln in lines) == 2


# ---- CLI end to end ----

DAY = 86_400_000


class Idle(Strategy):
    name = "test_idle"

    def target_weights(self, history):
        return {}


class Hold(Strategy):
    name = "test_hold"

    def target_weights(self, history):
        return {p: 1.0 / len(history) for p in history}


def _fill(conn, pair, n=1800, seed=3):
    rng = np.random.default_rng(seed)
    px = 100 * np.cumprod(1 + rng.normal(0.001, 0.02, n))
    start = int(pd.Timestamp("2020-01-01", tz="UTC").timestamp() * 1000)
    store.upsert_candles(conn, "coindcx", pair, "1d", [
        {"time": start + i * DAY, "open": px[i], "high": px[i] * 1.01, "low": px[i] * 0.99,
         "close": px[i], "volume": 5.0} for i in range(n)])


@pytest.fixture
def env(conn, tmp_path, monkeypatch):
    monkeypatch.setitem(REGISTRY, "test_idle", Idle)
    monkeypatch.setitem(REGISTRY, "test_hold", Hold)
    s = Settings()
    s.backtest.reports_dir = str(tmp_path / "reports")
    s.scoring.scoreboard = str(tmp_path / "board.md")
    s.research.universe = ["B-BTC_USDT", "B-ETH_USDT", "B-SOL_USDT"]
    for i, p in enumerate(s.research.universe):
        _fill(conn, p, seed=i + 1)
    return s, conn


def _args(**kw):
    base = {"strategy": "test_idle", "all": False, "params": None, "pairs": None,
            "interval": "1d", "basket": None, "no_log": False}
    return argparse.Namespace(**{**base, **kw})


def test_score_cli_idle_is_low_and_buy_and_hold_is_the_btc_anchor(env, capsys):
    s, conn = env
    assert cmd_score(_args(strategy="test_idle"), s, conn) == 0
    out = capsys.readouterr().out
    assert "Total" in out and "FAIL: enough trades" in out
    assert cmd_score(_args(strategy="test_hold", pairs="B-BTC_USDT"), s, conn) == 0
    assert "risk_adjusted | +0.00 | 50 |" in capsys.readouterr().out   # BTC held vs BTC = anchor
    board = s.scoreboard_path.read_text(encoding="utf-8")
    assert board.count("| test_idle |") == 1 and board.count("| test_hold |") == 1


def test_score_all_ranks_and_uses_basket_flag_per_strategy(env, capsys, monkeypatch):
    s, conn = env
    for name in list(REGISTRY):
        if not name.startswith("test_"):
            monkeypatch.delitem(REGISTRY, name)
    cmd_score(_args(all=True, strategy=None, no_log=True), s, conn)
    out = capsys.readouterr().out
    assert "test_hold" in out and "test_idle" in out and "Total" in out
    assert not s.scoreboard_path.exists()        # --no-log


def test_score_never_sees_the_holdout(env):
    from ctrader.cli import _load_units

    s, conn = env
    args = _args(pairs=",".join(s.research.universe))
    args.basket = False
    units, _bench, hstart = _load_units(args, s, conn)
    assert all(df.index[-1] < hstart for _, c in units for df in c.values())


def test_score_requires_a_strategy_or_all(env):
    s, conn = env
    with pytest.raises(SystemExit):
        cmd_score(_args(strategy=None), s, conn)
