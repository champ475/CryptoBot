import pandas as pd
from conftest import make_candles

from ctrader.data.validate import validate_candles

H = 3_600_000
T0 = 1_600_000_000_000 - (1_600_000_000_000 % H)


def _df(candles):
    df = pd.DataFrame(candles)
    df.index = pd.to_datetime(df.pop("time"), unit="ms", utc=True)
    return df[["open", "high", "low", "close", "volume"]]


def test_clean_data_passes():
    assert validate_candles(_df(make_candles(T0, H, 50)), "1h").ok


def test_gap_detected():
    c = make_candles(T0, H, 10)
    del c[4:7]  # remove 3 candles
    rep = validate_candles(_df(c), "1h")
    assert not rep.ok
    assert len(rep.gaps) == 1 and rep.gaps[0][2] == 3
    assert rep.missing_candles == 3


def test_bad_ohlc_detected():
    c = make_candles(T0, H, 5)
    c[2]["high"] = c[2]["low"] - 5  # high below low
    assert validate_candles(_df(c), "1h").bad_ohlc >= 1


def test_non_positive_and_negative_volume():
    c = make_candles(T0, H, 5)
    c[1]["close"] = 0
    c[3]["volume"] = -1
    rep = validate_candles(_df(c), "1h")
    assert rep.non_positive >= 1 and rep.negative_volume == 1


def test_empty_frame_is_ok():
    assert validate_candles(_df(make_candles(T0, H, 1)).iloc[0:0], "1h").ok
