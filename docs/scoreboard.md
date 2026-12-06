# Scoreboard

Every strategy scored on the same 0-100 scale (`ctrader score`, see `docs/scoring.md`). Development window only. Newest rows at the bottom; compare rows with the same period.

| Date (UTC) | Strategy | Params | Period | Total | Grade | Risk-adj | Growth | Drawdown | Consist. | Breadth | Gates | 2x-slippage total |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-06 18:05 | buy_and_hold | defaults | 2017-08-17..2025-12-05 | 37 | weak | 46 | 50 | 0 | 57 | 33 | fail: drawdown within cap, enough trades | 37 |
| 2026-12-06 18:05 | dca_trend | defaults | 2017-08-17..2025-12-05 | 18 | poor | 27 | 17 | 0 | 35 | 11 | fail: drawdown within cap, beats BTC Sharpe widely | 18 |
| 2026-12-06 18:05 | donchian | defaults | 2017-08-17..2025-12-05 | 29 | poor | 37 | 32 | 0 | 41 | 33 | fail: drawdown within cap | 28 |
| 2026-12-06 18:05 | ma_cross | defaults | 2017-08-17..2025-12-05 | 18 | poor | 33 | 0 | 0 | 45 | 11 | fail: drawdown within cap, beats BTC Sharpe widely | 18 |
| 2026-12-06 18:05 | momentum_rotation | defaults | 2017-08-17..2025-12-05 | 8 | poor | 0 | 0 | 0 | 53 | 0 | fail: drawdown within cap, beats BTC Sharpe widely | 22 |
| 2026-12-06 18:05 | vol_target_trend | defaults | 2017-08-17..2025-12-05 | 7 | poor | 0 | 0 | 0 | 46 | 0 | fail: drawdown within cap, beats BTC Sharpe widely | 7 |
