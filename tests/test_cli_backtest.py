import argparse

import numpy as np
import pandas as pd
import pytest

from ctrader.cli import cmd_backtest_run, parse_params
from ctrader.config import Settings
from ctrader.data import store

DAY = 86_400_000


def _fill(conn, pair, n=900):
    rng = np.random.default_rng(3)
    px = 100 * np.cumprod(1 + rng.normal(0.001, 0.02, n))
    start = int(pd.Timestamp("2021-01-01", tz="UTC").timestamp() * 1000)
    store.upsert_candles(conn, "coindcx", pair, "1d", [
        {"time": start + i * DAY, "open": px[i], "high": px[i] * 1.01, "low": px[i] * 0.99,
         "close": px[i] * 1.001, "volume": 5.0} for i in range(n)])


def _args(**kw):
    base = {"strategy": "buy_and_hold", "pairs": "B-BTC_USDT,B-ETH_USDT", "interval": "1d",
            "start": None, "end": None, "capital": None, "params": None,
            "include_holdout": False}
    return argparse.Namespace(**{**base, **kw})


def test_parse_params():
    assert parse_params(["a=1", "b=2.5", "c=x"]) == {"a": 1, "b": 2.5, "c": "x"}
    with pytest.raises(SystemExit):
        parse_params(["oops"])


def test_backtest_run_end_to_end(conn, tmp_path, capsys):
    for p in ("B-BTC_USDT", "B-ETH_USDT"):
        _fill(conn, p)
    s = Settings()
    s.backtest.reports_dir = str(tmp_path)
    assert cmd_backtest_run(_args(), s, conn) == 0
    out = capsys.readouterr().out
    assert "withheld" in out and "equal_weight_hold" in out
    (run_dir,) = list(tmp_path.iterdir())
    assert (run_dir / "summary.md").exists()


def test_holdout_flag_changes_period(conn, tmp_path, capsys):
    _fill(conn, "B-BTC_USDT")
    s = Settings()
    s.backtest.reports_dir = str(tmp_path)
    cmd_backtest_run(_args(pairs="B-BTC_USDT"), s, conn)
    a = capsys.readouterr().out
    cmd_backtest_run(_args(pairs="B-BTC_USDT", include_holdout=True), s, conn)
    b = capsys.readouterr().out
    assert "INCLUDED" in b and "INCLUDED" not in a
    assert [ln for ln in a.splitlines() if "Period" in ln] != [
        ln for ln in b.splitlines() if "Period" in ln]


def test_missing_data_returns_error(conn, tmp_path, capsys):
    assert cmd_backtest_run(_args(pairs="B-BTC_USDT"), Settings(), conn) == 1
    assert "No stored" in capsys.readouterr().out
