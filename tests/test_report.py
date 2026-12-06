import pandas as pd
from conftest import bars

from ctrader.backtest.benchmarks import run_benchmarks
from ctrader.backtest.engine import run_backtest
from ctrader.backtest.report import summary_markdown, write_report
from ctrader.config import CostSettings
from ctrader.strategies.reference import BuyAndHold


def _results():
    cfg = CostSettings()
    c = {"B-BTC_USDT": bars([100 + i for i in range(60)]),
         "B-ETH_USDT": bars([50 + i for i in range(60)])}
    strat = run_backtest(BuyAndHold("B-ETH_USDT"), c, cfg, 1000, liquidate_at_end=True)
    return {"buy_and_hold": strat, **run_benchmarks(c, cfg, 1000)}


def test_summary_has_benchmarks_posttax_and_footer():
    md = summary_markdown(_results(), "1d", "rid")
    assert "buy_and_hold B-BTC_USDT" in md and "equal_weight_hold" in md
    assert "POST-TAX total return" in md and "not predictions" in md


def test_write_report_files(tmp_path):
    res = _results()
    out = write_report(res, "buy_and_hold", "1d", tmp_path)
    for f in ("summary.md", "trades.csv", "equity.csv", "equity.png", "drawdown.png"):
        assert (out / f).stat().st_size > 0
    trades = pd.read_csv(out / "trades.csv")
    assert len(trades) == len(res["buy_and_hold"].trades)
