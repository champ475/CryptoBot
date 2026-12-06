# Research log

Every sweep, walk-forward and holdout run is appended here, failures included. Thresholds: `docs/criteria.md`.

_Note 2026-12-06: the first full batch crashed on an engine float-tolerance bug (`Portfolio.buy`, absolute 1e-9 tolerance with millions in cash) after logging some per-pair rows. Those rows were removed and the whole batch re-run from scratch after the fix; the bug raised an error and could not change any result._

| Date (UTC) | Kind | Strategy | Pair(s) | Interval | Period | Trials | Result | Verdict |
|---|---|---|---|---|---|---|---|---|
| 2026-12-06 14:05 | sweep | ma_cross | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 15 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:05 | walkforward | ma_cross | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 33%; median -7.7% vs BTC 10.0% | FAIL: positive windows 33% < 70%; median window return -7.7% < BTC 10.0% |
| 2026-12-06 14:06 | sweep | ma_cross | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 15 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:06 | walkforward | ma_cross | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 50%; median 2.2% vs BTC 10.0% | FAIL: positive windows 50% < 70%; median window return 2.2% < BTC 10.0% |
| 2026-12-06 14:06 | sweep | ma_cross | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 15 | selected fast=20, slow=50: Sharpe 1.04, DD -78%, 30 trips; stability 100%; BTC Sharpe 0.74 | FAIL: drawdown -78% < -50% |
| 2026-12-06 14:06 | walkforward | ma_cross | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 12 | 12 windows; positive 50%; median -3.1% vs BTC 8.4% | FAIL: positive windows 50% < 70%; median window return -3.1% < BTC 8.4% |
| 2026-12-06 14:07 | sweep | ma_cross | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 15 | no stable cell (stability 0%); BTC Sharpe 0.71 | FAIL: stability 0% < 70% |
| 2026-12-06 14:07 | walkforward | ma_cross | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 11 | 11 windows; positive 36%; median -5.5% vs BTC 12.1% | FAIL: positive windows 36% < 70%; median window return -5.5% < BTC 12.1% |
| 2026-12-06 14:07 | sweep | ma_cross | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 15 | no stable cell (stability 0%); BTC Sharpe 0.60 | FAIL: stability 0% < 70% |
| 2026-12-06 14:07 | walkforward | ma_cross | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 11 | 11 windows; positive 36%; median -15.6% vs BTC 30.6% | FAIL: positive windows 36% < 70%; median window return -15.6% < BTC 30.6% |
| 2026-12-06 14:08 | sweep | ma_cross | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 15 | no stable cell (stability 50%); BTC Sharpe 0.75 | FAIL: stability 50% < 70% |
| 2026-12-06 14:08 | walkforward | ma_cross | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 11 | 11 windows; positive 45%; median -12.6% vs BTC 15.3% | FAIL: positive windows 45% < 70%; median window return -12.6% < BTC 15.3% |
| 2026-12-06 14:08 | sweep | ma_cross | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 15 | no stable cell (stability 0%); BTC Sharpe 0.98 | FAIL: stability 0% < 70% |
| 2026-12-06 14:08 | walkforward | ma_cross | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 9 | 9 windows; positive 22%; median -10.1% vs BTC 22.8% | FAIL: positive windows 22% < 70%; median window return -10.1% < BTC 22.8% |
| 2026-12-06 14:09 | sweep | ma_cross | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 15 | selected fast=10, slow=100: Sharpe 1.04, DD -97%, 18 trips; stability 100%; BTC Sharpe 0.83 | FAIL: drawdown -97% < -50% |
| 2026-12-06 14:09 | walkforward | ma_cross | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 6 | 6 windows; positive 33%; median -2.5% vs BTC 20.6% | FAIL: positive windows 33% < 70%; median window return -2.5% < BTC 20.6% |
| 2026-12-06 14:09 | sweep | ma_cross | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 15 | no stable cell (stability 50%); BTC Sharpe 0.76 | FAIL: stability 50% < 70% |
| 2026-12-06 14:09 | walkforward | ma_cross | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 8 | 8 windows; positive 38%; median -6.1% vs BTC 18.9% | FAIL: positive windows 38% < 70%; median window return -6.1% < BTC 18.9% |
| 2026-12-06 14:09 | verdict | ma_cross | 9 unit(s) | 1d | dev window | 0 | 0 unit(s) pass sweep+wf; trips 48 | FAIL: passes on 0 pairs, need 3 |
| 2026-12-06 14:09 | sweep | donchian | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 9 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:09 | walkforward | donchian | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 50%; median -1.3% vs BTC 10.0% | FAIL: positive windows 50% < 70%; median window return -1.3% < BTC 10.0% |
| 2026-12-06 14:10 | sweep | donchian | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 9 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:10 | walkforward | donchian | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 67%; median 7.7% vs BTC 10.0% | FAIL: positive windows 67% < 70%; median window return 7.7% < BTC 10.0% |
| 2026-12-06 14:11 | sweep | donchian | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 9 | selected entry=20, exit=20: Sharpe 1.11, DD -89%, 26 trips; stability 100%; BTC Sharpe 0.74 | FAIL: drawdown -89% < -50% |
| 2026-12-06 14:11 | walkforward | donchian | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 12 | 12 windows; positive 33%; median -3.0% vs BTC 8.4% | FAIL: positive windows 33% < 70%; median window return -3.0% < BTC 8.4% |
| 2026-12-06 14:11 | sweep | donchian | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 9 | no stable cell (stability 0%); BTC Sharpe 0.71 | FAIL: stability 0% < 70% |
| 2026-12-06 14:11 | walkforward | donchian | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 11 | 11 windows; positive 45%; median -5.9% vs BTC 12.1% | FAIL: positive windows 45% < 70%; median window return -5.9% < BTC 12.1% |
| 2026-12-06 14:12 | sweep | donchian | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 9 | no stable cell (stability 0%); BTC Sharpe 0.60 | FAIL: stability 0% < 70% |
| 2026-12-06 14:12 | walkforward | donchian | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 11 | 11 windows; positive 45%; median -12.3% vs BTC 30.6% | FAIL: positive windows 45% < 70%; median window return -12.3% < BTC 30.6% |
| 2026-12-06 14:13 | sweep | donchian | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 9 | no stable cell (stability 67%); BTC Sharpe 0.75 | FAIL: stability 67% < 70% |
| 2026-12-06 14:13 | walkforward | donchian | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 11 | 11 windows; positive 27%; median -12.7% vs BTC 15.3% | FAIL: positive windows 27% < 70%; median window return -12.7% < BTC 15.3% |
| 2026-12-06 14:13 | sweep | donchian | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 9 | no stable cell (stability 0%); BTC Sharpe 0.98 | FAIL: stability 0% < 70% |
| 2026-12-06 14:13 | walkforward | donchian | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 9 | 9 windows; positive 11%; median -29.9% vs BTC 22.8% | FAIL: positive windows 11% < 70%; median window return -29.9% < BTC 22.8% |
| 2026-12-06 14:14 | sweep | donchian | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 9 | selected entry=100, exit=20: Sharpe 1.29, DD -65%, 7 trips; stability 100%; BTC Sharpe 0.83 | FAIL: drawdown -65% < -50% |
| 2026-12-06 14:14 | walkforward | donchian | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 6 | 6 windows; positive 50%; median 9.7% vs BTC 20.6% | FAIL: positive windows 50% < 70%; median window return 9.7% < BTC 20.6% |
| 2026-12-06 14:14 | sweep | donchian | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 9 | no stable cell (stability 50%); BTC Sharpe 0.76 | FAIL: stability 50% < 70% |
| 2026-12-06 14:14 | walkforward | donchian | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 8 | 8 windows; positive 12%; median -19.3% vs BTC 18.9% | FAIL: positive windows 12% < 70%; median window return -19.3% < BTC 18.9% |
| 2026-12-06 14:14 | verdict | donchian | 9 unit(s) | 1d | dev window | 0 | 0 unit(s) pass sweep+wf; trips 33 | FAIL: passes on 0 pairs, need 3 |
| 2026-12-06 14:14 | sweep | vol_target_trend | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:14 | walkforward | vol_target_trend | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 50%; median -0.6% vs BTC 10.0% | FAIL: positive windows 50% < 70%; median window return -0.6% < BTC 10.0% |
| 2026-12-06 14:15 | sweep | vol_target_trend | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:15 | walkforward | vol_target_trend | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 75%; median 6.2% vs BTC 10.0% | FAIL: median window return 6.2% < BTC 10.0% |
| 2026-12-06 14:15 | sweep | vol_target_trend | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.74 | FAIL: stability 0% < 70% |
| 2026-12-06 14:15 | walkforward | vol_target_trend | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 12 | 12 windows; positive 33%; median -4.1% vs BTC 8.4% | FAIL: positive windows 33% < 70%; median window return -4.1% < BTC 8.4% |
| 2026-12-06 14:15 | sweep | vol_target_trend | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.71 | FAIL: stability 0% < 70% |
| 2026-12-06 14:15 | walkforward | vol_target_trend | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 11 | 11 windows; positive 27%; median -11.4% vs BTC 12.1% | FAIL: positive windows 27% < 70%; median window return -11.4% < BTC 12.1% |
| 2026-12-06 14:16 | sweep | vol_target_trend | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.60 | FAIL: stability 0% < 70% |
| 2026-12-06 14:16 | walkforward | vol_target_trend | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 11 | 11 windows; positive 18%; median -12.5% vs BTC 30.6% | FAIL: positive windows 18% < 70%; median window return -12.5% < BTC 30.6% |
| 2026-12-06 14:16 | sweep | vol_target_trend | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.75 | FAIL: stability 0% < 70% |
| 2026-12-06 14:16 | walkforward | vol_target_trend | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 11 | 11 windows; positive 45%; median 0.0% vs BTC 15.3% | FAIL: positive windows 45% < 70%; median window return 0.0% < BTC 15.3% |
| 2026-12-06 14:16 | sweep | vol_target_trend | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.98 | FAIL: stability 0% < 70% |
| 2026-12-06 14:16 | walkforward | vol_target_trend | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 9 | 9 windows; positive 33%; median -21.1% vs BTC 22.8% | FAIL: positive windows 33% < 70%; median window return -21.1% < BTC 22.8% |
| 2026-12-06 14:16 | sweep | vol_target_trend | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.83 | FAIL: stability 0% < 70% |
| 2026-12-06 14:16 | walkforward | vol_target_trend | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 6 | 6 windows; positive 33%; median -4.4% vs BTC 20.6% | FAIL: positive windows 33% < 70%; median window return -4.4% < BTC 20.6% |
| 2026-12-06 14:17 | sweep | vol_target_trend | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.76 | FAIL: stability 0% < 70% |
| 2026-12-06 14:17 | walkforward | vol_target_trend | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 8 | 8 windows; positive 25%; median -9.3% vs BTC 18.9% | FAIL: positive windows 25% < 70%; median window return -9.3% < BTC 18.9% |
| 2026-12-06 14:17 | verdict | vol_target_trend | 9 unit(s) | 1d | dev window | 0 | 0 unit(s) pass sweep+wf; trips 0 | FAIL: round trips 0 < 30 (summed); passes on 0 pairs, need 3 |
| 2026-12-06 14:17 | sweep | dca_trend | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:17 | walkforward | dca_trend | B-BTC_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 33%; median -2.2% vs BTC 10.0% | FAIL: positive windows 33% < 70%; median window return -2.2% < BTC 10.0% |
| 2026-12-06 14:18 | sweep | dca_trend | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:18 | walkforward | dca_trend | B-ETH_USDT | 1d | 2017-08-17..2025-12-05 | 12 | 12 windows; positive 67%; median 2.9% vs BTC 10.0% | FAIL: positive windows 67% < 70%; median window return 2.9% < BTC 10.0% |
| 2026-12-06 14:18 | sweep | dca_trend | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 8 | no stable cell (stability 67%); BTC Sharpe 0.74 | FAIL: stability 67% < 70% |
| 2026-12-06 14:18 | walkforward | dca_trend | B-BNB_USDT | 1d | 2017-11-06..2025-12-05 | 12 | 12 windows; positive 33%; median -3.1% vs BTC 8.4% | FAIL: positive windows 33% < 70%; median window return -3.1% < BTC 8.4% |
| 2026-12-06 14:19 | sweep | dca_trend | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.71 | FAIL: stability 0% < 70% |
| 2026-12-06 14:19 | walkforward | dca_trend | B-XRP_USDT | 1d | 2018-05-04..2025-12-05 | 11 | 11 windows; positive 18%; median -11.0% vs BTC 12.1% | FAIL: positive windows 18% < 70%; median window return -11.0% < BTC 12.1% |
| 2026-12-06 14:19 | sweep | dca_trend | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.60 | FAIL: stability 0% < 70% |
| 2026-12-06 14:19 | walkforward | dca_trend | B-LTC_USDT | 1d | 2017-12-13..2025-12-05 | 11 | 11 windows; positive 27%; median -5.6% vs BTC 30.6% | FAIL: positive windows 27% < 70%; median window return -5.6% < BTC 30.6% |
| 2026-12-06 14:20 | sweep | dca_trend | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.75 | FAIL: stability 0% < 70% |
| 2026-12-06 14:20 | walkforward | dca_trend | B-ADA_USDT | 1d | 2018-04-17..2025-12-05 | 11 | 11 windows; positive 36%; median -2.8% vs BTC 15.3% | FAIL: positive windows 36% < 70%; median window return -2.8% < BTC 15.3% |
| 2026-12-06 14:20 | sweep | dca_trend | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.98 | FAIL: stability 0% < 70% |
| 2026-12-06 14:20 | walkforward | dca_trend | B-LINK_USDT | 1d | 2019-01-16..2025-12-05 | 9 | 9 windows; positive 22%; median -2.8% vs BTC 22.8% | FAIL: positive windows 22% < 70%; median window return -2.8% < BTC 22.8% |
| 2026-12-06 14:20 | sweep | dca_trend | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.83 | FAIL: stability 0% < 70% |
| 2026-12-06 14:20 | walkforward | dca_trend | B-SOL_USDT | 1d | 2020-08-11..2025-12-05 | 6 | 6 windows; positive 17%; median -7.8% vs BTC 20.6% | FAIL: positive windows 17% < 70%; median window return -7.8% < BTC 20.6% |
| 2026-12-06 14:20 | sweep | dca_trend | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 8 | no stable cell (stability 0%); BTC Sharpe 0.76 | FAIL: stability 0% < 70% |
| 2026-12-06 14:20 | walkforward | dca_trend | B-DOGE_USDT | 1d | 2019-07-05..2025-12-05 | 8 | 8 windows; positive 12%; median -10.6% vs BTC 18.9% | FAIL: positive windows 12% < 70%; median window return -10.6% < BTC 18.9% |
| 2026-12-06 14:20 | verdict | dca_trend | 9 unit(s) | 1d | dev window | 0 | 0 unit(s) pass sweep+wf; trips 0 | FAIL: round trips 0 < 30 (summed); passes on 0 pairs, need 3 |
| 2026-12-06 14:21 | sweep | momentum_rotation | B-BTC_USDT+B-ETH_USDT+B-BNB_USDT+B-XRP_USDT+B-LTC_USDT+B-ADA_USDT+B-LINK_USDT+B-SOL_USDT+B-DOGE_USDT | 1d | 2017-08-17..2025-12-05 | 27 | no stable cell (stability 0%); BTC Sharpe 0.82 | FAIL: stability 0% < 70% |
| 2026-12-06 14:21 | walkforward | momentum_rotation | B-BTC_USDT+B-ETH_USDT+B-BNB_USDT+B-XRP_USDT+B-LTC_USDT+B-ADA_USDT+B-LINK_USDT+B-SOL_USDT+B-DOGE_USDT | 1d | 2017-08-17..2025-12-05 | 6 | 6 windows; positive 33%; median -9.9% vs BTC 20.6% | FAIL: positive windows 33% < 70%; median window return -9.9% < BTC 20.6% |
| 2026-12-06 14:21 | verdict | momentum_rotation | 1 unit(s) | 1d | dev window | 0 | 0 unit(s) pass sweep+wf; trips 0 | FAIL: round trips 0 < 30 (summed); passes on 0 basket, need 1 |
