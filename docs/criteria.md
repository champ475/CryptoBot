# Phase 3 success criteria

Written before any strategy result was viewed. Changing a threshold after results exist invalidates the run; a new version needs a dated entry in the change log at the bottom.

## Fixed assumptions
- Spot only, long-only, 1d primary (4h secondary check). Closed-bar signals, fills at next open.
- Fees: USDT pairs 0.17% + 18% GST per side (Regular 1 tier assumed; owner's real tier unconfirmed).
- Slippage 5 bps per side (sensitivity at 10 and 20 bps on candidates).
- TDS 1% on every sell; tax 30% on gains per sell, no loss offset (reported as post-tax figures).
- Funding path: INR in, USDT pairs, INR out. A one-time INR<->USDT conversion cost on the I-USDT_INR market is applied to the whole run (INR 0.50% fee + 18% GST each way, 16 bps half-spread each way, 1% TDS on the exit; about 2.5% in total, factor 0.975). Walk-forward windows stay in USDT, so the conversion is not repeated per window. USDT/INR price drift is ignored. The benchmark Calmar comparison uses the INR-net figures for both sides.
- Data: `load_clean_candles()` only. Development window = all data except the last 12 months.
- Universe: B-BTC, ETH, BNB, XRP, LTC, ADA, LINK, SOL, DOGE (all `_USDT`). Survivorship caveat: these are today's survivors.

## Benchmark
Buy-and-hold B-BTC_USDT over the same window, paying entry and exit costs and tax. A strategy must beat it on **both** post-tax Sharpe and post-tax Calmar. Post-tax CAGR is reported alongside.

## Pass criteria (all required)
1. **Drawdown:** max drawdown no worse than **-50%** over the development window, after costs.
2. **Trades:** at least **30** round trips summed across pairs, or a written reason.
3. **Walk-forward:** 24-month train, 6-month test, non-overlapping tests. Post-tax return > 0 in at least **70%** of test windows, and median test-window return >= buy-and-hold median over the same windows.
4. **Parameter stability:** at least **70%** of the immediate neighbour cells of the chosen parameters have post-tax Sharpe >= BTC buy-and-hold Sharpe. Parameters are chosen as the **median** of the stable neighbourhood, not the best cell.
5. **Breadth:** criteria 1, 3 and the benchmark test pass on at least **3 pairs**, each run independently.
6. **Regime report:** results shown separately for bear years (2018, 2022) and other years. A strategy that only wins in one regime is flagged and needs an explicit written justification.
7. **Holdout:** each survivor is run once with `--include-holdout` using locked parameters. It must still beat the benchmark post-tax and keep drawdown within -50%. No changes after seeing it.

## Declared grids (fixed before running)
| Strategy | Grid |
|---|---|
| ma_cross | fast {10,20,30,50} x slow {50,100,150,200}, fast < slow |
| donchian | entry {20,55,100} x exit {10,20,50} |
| momentum_rotation | lookback {30,60,90} x top_n {1,2,3} x rebalance {7,14,30} |
| dca_trend | sma {100,200} x step {0.1,0.2} x interval {7,14} |
| vol_target_trend | sma {100,200} x target_vol {0.3,0.5} x vol_window {20,40} |

Multiple-testing note: every grid cell counts as a trial and is logged in `docs/research_log.md`.

## What fail means
Failing any criterion is a fail. It is recorded in the research log with the same weight as a pass. The holdout is never used for tuning. New ideas need a new declared grid added to this file's change log before they are run.
"None pass" is an acceptable Phase 3 outcome.

## Phase 5 go/no-go checklist (to fill in before paper evaluation)
- [ ] Paper results within tolerance of the backtest expectation
- [ ] Observed slippage <= modelled
- [ ] No unexplained missed or late fills
- [ ] Drawdown within the -50% cap

## Change log
- 2026-12-06: initial version. Drawdown cap -50% and INR-in/USDT/INR-out funding path chosen by the owner.
- 2026-12-06: clarified (no threshold changed) how the funding conversion is modelled and that the Calmar comparison is INR-net. Spread taken from one order-book snapshot (bid 104.17 / ask 104.50).
