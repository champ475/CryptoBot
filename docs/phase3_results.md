# Phase 3 results (development window, 2026-12-06)

Criteria: `docs/criteria.md` (committed before any run). Every run: `docs/research_log.md`.
Window: all data except the last 12 months (dev window ends 2025-12-05). Pairs: BTC, ETH, BNB, XRP, LTC, ADA, LINK, SOL, DOGE (all USDT). Interval 1d. Costs as in criteria (fee + GST, 5 bps slippage, TDS, 30% tax, INR-net funding factor 0.975).

## Outcome: no strategy passed. The holdout was not touched.

| Strategy | Units passing sweep + walk-forward | Verdict |
|---|---|---|
| ma_cross | 0 of 9 pairs | FAIL (needs 3) |
| donchian | 0 of 9 pairs | FAIL (needs 3) |
| vol_target_trend | 0 of 9 pairs | FAIL (also 0 round trips selected) |
| dca_trend | 0 of 9 pairs | FAIL (also 0 round trips selected) |
| momentum_rotation | 0 of 1 basket | FAIL |

Because nothing survived, criterion 7 (holdout) was never run, so the last 12 months remain unseen.

## What the numbers say
- **Benchmark (BTC buy-and-hold, dev window):** post-tax Sharpe 0.82, post-tax CAGR 38%, max drawdown -83%.
- **Best BTC cells:** ma_cross 30/50 reaches post-tax Sharpe 0.71 (CAGR 29%, drawdown -80%, 55% exposure); donchian 55/50 reaches 0.72 (CAGR 29%, drawdown -80%). Both are below the benchmark on Sharpe and CAGR, and the drawdown cap of -50% is missed by a wide margin.
- **Stability:** for most pairs not even the best cell's neighbourhood reaches the BTC Sharpe, so no parameters were selected ("stability 0%").
- **Walk-forward:** the share of positive 6-month test windows is mostly 12-50%, well under the 70% bar, and the median window return trails BTC's in every pair. Closest were ETH (donchian 67%, vol_target_trend 75% of windows positive) but both still trail BTC's median.
- **BNB and SOL:** the best cells beat BTC's return in both bear and other years, but with drawdowns of -78% to -97% (breaching -50%) and walk-forward failures. They are survivors of today's universe (survivorship), so this is weak evidence.
- Slow trend rules on daily closes exit late in fast crypto crashes, and each exit books a 30% tax with no loss offset plus 1% TDS, so costs and lag eat most of the drawdown protection.

## Caveats
- Only about two full crypto cycles exist in the data. The walk-forward windows (24m train, 6m test) are few and noisy.
- The pair universe is today's survivors.
- The fee tier (Regular 1) and the tax treatment are assumptions; the spread comes from one order-book snapshot.

## What this does and does not show
It shows these five simple daily-bar rules, as specified, do not beat BTC buy-and-hold after Indian costs under the written criteria. It does not show that no strategy can.

## Next ideas (not run; any new idea needs its grid declared in `docs/criteria.md` first)
- Fewer, longer-horizon exits (weekly bars, wider stops) to cut tax and TDS drag.
- BTC-only regime filter applied to alt exposure.
- Treat the problem differently: the benchmark's own -83% drawdown means a -50% cap may favour partial allocation (e.g. a fixed cash share) over trend timing.
- Re-run on 4h only if a daily-bar candidate first shows promise (more trades, more cost drag).
