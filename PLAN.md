# Plan: Automated Crypto Trading System

Background and constraints: `IDEA.md`. Session handoff / how to run: `CLAUDE.md`.

## Status
| Phase | Status |
|---|---|
| 1. Foundation + data pipeline | **DONE** (2026-12-06) |
| 2. Backtester | **DONE** (2026-12-06) |
| 3. Strategy research | **DONE** (2026-12-06): no strategy passed; holdout untouched |
| 3b. Chart strategies + candlesticks | **BUILT** (2026-12-07): 4 strategies, grids declared in `docs/criteria.md`; backtests not run yet |
| 4. Paper-trading engine | **BUILT** (2026-12-06); the unattended 5-day run and a real Telegram bot still need the owner |
| 5. Paper evaluation | pending |
| 6. Live pilot | pending |
| 7. Optional AI layer | pending |

## Decisions
| Item | Decision |
|---|---|
| Paper capital | ₹1,00,000 virtual |
| Paper host | Owner's Windows PC, 24/7 |
| Live capital | ₹10k–₹1L, ₹5–10k pilot first |
| Alerts/control | Telegram (bot not yet created; needed in Phase 4) |
| Market | Spot only, slow timeframes (1d primary, 4h secondary) |
| Coins | Data-driven; whichever proves profitable |
| LLM | Optional, only if it measurably improves results |
| Stack | Python 3.11, SQLite, pandas |

## Verified facts (checked against the real exchange, 2026-12-06)
**Fees** (coindcx.com/fees), per side, plus **18% GST on the fee**:
- INR spot: Regular 1 (<₹2L/30d) **0.50%**, Regular 2 0.42%, VIP1 (₹5L–75L) 0.17%, lower above that.
- Crypto-to-crypto (USDT pairs): flat **0.17%** at all levels.
- Effective round trip: ~1.2% fees on INR pairs, ~0.4% on USDT pairs. Plus 1% TDS on each sell, plus slippage.
- Owner's actual fee level is not yet confirmed (assume Regular 1).
- Coverage fee: extra fee on some "emerging" (illiquid) pairs. Avoid those pairs.

**API** (public, no key):
- Candles: `public.coindcx.com/market_data/candles`. Intervals only `1m, 15m, 1h, 1d`. Max 1000 per call, returned newest-first. The newest candle is still forming.
- `4h` does not exist natively; it is derived from 1h.
- Markets: `api.coindcx.com/exchange/v1/markets_details` (tick size, min notional, precision).
- No testnet exists, so paper trading simulates fills.

**Data quality** (Phase 1 findings):
- Daily series: clean, ~9 years for BTC/ETH (2017-08), shorter for newer coins (SOL 2020-08).
- 1h/4h series: ~30 small gaps per pair, mostly 2018–2019 (maintenance windows). Logged, never filled.
- Early INR history (2018–2020) is corrupt (other assets' prices, 23:59:59 timestamps). Use `load_clean_candles()`, which drops those rows.

---

## PHASE 1 — Foundation + data pipeline: DONE
Delivered: venv, `pyproject.toml`, config loader (YAML + `.env`), logging, SQLite schema, CoinDCX public client (retry, throttle), downloader (backfill, incremental update, 4h derivation, forming-candle exclusion), validator, corrupt-row cleaner, CLI, 17 passing tests, ~975k candles stored for 11 pairs.

Commands: `ctrader data download|update|validate|list|markets [--pairs ...]`.

---

## PHASE 2 — Backtester: DONE
**Goal:** a trustworthy engine that turns a strategy plus cleaned candles into cost-adjusted results.

Files: `src/ctrader/backtest/{costs,engine,portfolio,metrics,report}.py`, `tests/test_costs.py`, `tests/test_engine.py`, `tests/test_metrics.py`.

1. **`costs.py`**: pure functions with exhaustive unit tests.
   - `fee(notional, quote)` using `fee_pct_by_quote` × (1 + GST).
   - Slippage: fixed bps against the trader.
   - TDS: 1% of sell value, deducted at each sell (cash drag).
   - Tax: 30% of positive realised gains per trade, with no loss offset; reported separately as "post-tax" figures.
   - Min-notional and step-size rounding from stored `markets_details`.
2. **`engine.py`**: bar-by-bar, long-only spot. Signal computed at bar close, filled at **next bar open** (no look-ahead). Supports multiple assets and a target-weight interface. Cash and positions tracked in quote currency. Runs on `load_clean_candles`.
3. **`metrics.py`**: total return, CAGR, volatility, Sharpe, Sortino, max drawdown, Calmar, profit factor, win rate, trades, exposure %, turnover, total fees/TDS/tax paid.
4. **Benchmarks:** buy-and-hold BTC, and equal-weight buy-and-hold of the universe, both paying entry and exit costs.
5. **Walk-forward + parameter sweep helpers** (`validation.py`): rolling train/test windows and a heatmap-style table of metric vs parameters.
6. **`report.py`**: equity curve, drawdown, trade log CSV and a summary markdown into `reports/`.
7. **CLI:** `ctrader backtest run --strategy <name> --pairs ... --interval 1d`.

**Done when:** (a) a hand-checkable scenario (e.g. buy at 100, sell at 110) matches the engine to the paisa; (b) a fixture proves no look-ahead (a strategy that peeks at the next bar must NOT beat the benchmark); (c) buy-and-hold BTC over the full history reproduces the price return minus costs; (d) all tests pass.

Delivered: `backtest/{costs,portfolio,engine,metrics,benchmarks,validation,report}.py`, `strategies/{base,reference}.py` (buy_and_hold, equal_weight only), CLI `ctrader backtest run|list`, 69 passing tests. All four "done when" checks pass (paisa-exact hand scenario, look-ahead fixture proven to fail when the engine is mutated to fill same-bar, BTC buy-and-hold matches price return minus analytic costs on stored data, tests green).

Design notes: engine is pre-tax (fee+GST, slippage, TDS are cash); 30% tax is computed per sell on average-cost gain and reported as post-tax figures (TDS not credited, conservative). Positions are liquidated at the last close so strategies and benchmarks pay exit costs. `split_holdout` withholds the last 12 months by default; `--include-holdout` is for the final check only. Strategies may return `None` to hold. One quote currency per run.

## PHASE 3 — Strategy research: DONE (result: none of the 5 strategies passed)

**Result:** see `docs/phase3_results.md`, `docs/research_log.md`, criteria in `docs/criteria.md`. ma_cross, donchian, vol_target_trend, dca_trend and momentum_rotation all failed the development-window criteria (0 of 9 pairs each; rotation 0 of 1 basket). The holdout was never run. Phase 4 (paper trading) has no validated strategy to run; the owner decides next steps (new ideas with declared grids, or build the paper engine anyway for plumbing).

Delivered: `strategies/{indicators,ma_cross,donchian,momentum_rotation,vol_target_trend,dca_trend}.py`, CLI `ctrader backtest sweep|walkforward|verdict|holdout`, `backtest/research.py`, INR<->USDT funding factor (0.975), post-tax Sharpe/Calmar and INR-net metrics, an engine fix (relative float tolerance in `Portfolio.buy`), 142 tests.

### Original plan (kept for reference)

### Handoff: what Phase 2 gives you (all tested)
- `run_backtest(strategy, candles, cfg, capital, min_rebalance_weight, trade_start, market_rules, liquidate_at_end)` in `backtest/engine.py` returns a `BacktestResult` (equity, trades, config).
- `compute_metrics(result, interval)`; `run_benchmarks(...)` (buy-and-hold BTC, equal-weight hold); `write_report(...)`.
- `validation.py`: `split_holdout` (last 12 months withheld by default), `walk_forward`, `param_sweep`, `walk_forward_windows`. Not yet wired into the CLI.
- Strategy interface (`strategies/base.py`): `target_weights(history) -> {pair: weight} | None`, plus `reset()`. History holds closed bars only; weights are long-only and sum to <= 1. Register new strategies in `strategies/__init__.py` `REGISTRY`.
- One quote currency per run (USDT or INR). Mixed runs are rejected.
- Known limits: no INR<->USDT conversion cost yet; 30% tax is per-sell with no loss offset; TDS is not credited against tax.

### Step order
1. **Write `docs/criteria.md` FIRST and commit it before running any strategy.** Fix: benchmark (buy-and-hold BTC, risk-adjusted, after costs and tax), max drawdown cap (owner decides; suggest -35% to -50%), minimum trades (>= 30 or a stated reason), walk-forward positive in >= 70% of windows, neighbouring-parameter stability, works on >= 3 assets, holdout rule, and what "fail" means.
2. **CLI wiring:** `ctrader backtest sweep` and `ctrader backtest walkforward` using `param_sweep` / `walk_forward`; each run appends a row to `docs/research_log.md` (strategy, params, pairs, period, key metrics, verdict), failures included.
3. **Strategies** in `src/ctrader/strategies/` (one file each, with unit tests on synthetic data checking signal logic and no look-ahead): MA crossover, Donchian breakout, momentum rotation (top-N by lookback return), DCA + trend filter, volatility-targeted trend. Parameter grids small and declared up front.
4. **Run on the development window only** (holdout withheld). Sweep, then walk-forward. Check neighbouring-parameter stability and >= 3 assets.
5. **Cost realism:** prefer USDT pairs (0.17% vs 0.50%); add a one-time INR<->USDT conversion cost model (fee + spread + TDS implications) and confirm the owner's real fee tier before trusting INR numbers.
6. **Final check:** run survivors once with `--include-holdout`. Record the result whatever it is.
7. Update `PLAN.md`/`CLAUDE.md` status; list passing strategies and their locked parameters for Phase 4.

**Done when:** one or more strategies pass `docs/criteria.md` including the holdout, or we document that none do (a valid result; then iterate on ideas, never on the holdout).

Rules: no strategy results are viewed before criteria exist; no tuning on the holdout; every run is logged.

## PHASE 4 — Paper-trading engine
**Status: BUILT 2026-12-06** (details and what is still unverified: `docs/paper_trading.md`). Delivered: `broker/{base,paper,coindcx stub}`, `risk/manager`, `notify/telegram`, `app/{paper_store,runner,paper_app,commands,daemon,replay}`, CLI `ctrader paper ...`, Windows Task Scheduler scripts in `scripts/`, 190 tests. Replay through the paper engine matches the backtester exactly. 2026-12-07: Telegram bot verified; paper run started as the `CtraderPaper` task (donchian 20/10, 4h, BTC/ETH/SOL; a system test, not a passing strategy); trade views/exports added (`paper trades|report`, `reports/paper/default/`). Local web dashboard added (`ctrader dashboard`; runs are archived on `init --reset`, not wiped). 2026-12-07 12:51 UTC: switched by the owner to a **1-minute live forward test** of `trend_pullback` (live candles, no history download, cost gate; rules in `docs/criteria.md`); the donchian run is archived. Still needed: the 5+ day unattended run (it restarted with the switch: check on or after 2026-12-12 13:00 UTC) and a strategy that passes.

- `broker/base.py` interface; `PaperBroker` (virtual ₹1,00,000; fills against live ticker/order book with fee, GST, TDS, slippage, latency) and a `CoinDCXBroker` stub.
- `risk/`: max position %, max total exposure, daily loss limit, drawdown circuit breaker; all enforced before any order.
- `app/runner.py`: scheduler that wakes at each bar close, runs `ctrader data update`, evaluates the strategy, sends orders through the risk manager to the broker.
- SQLite tables: orders, fills, positions, equity snapshots, run log. Crash-safe restart (state rebuilt from DB).
- Telegram (`notify/telegram.py`): trade alerts, daily summary, `/status /positions /pause /resume`. Create the bot with BotFather first.
- Windows Task Scheduler wrapper with restart-on-failure; heartbeat alert if no bar processed on time.
- **Done when:** runs unattended for 5+ days with no errors and logs match a replay of the same period in the backtester.

## PHASE 5 — Paper evaluation (several weeks)
- Weekly report: paper vs backtest expectation, slippage actually seen, missed/late fills.
- Fix modelling gaps; re-run backtests with corrected costs.
- Go/no-go checklist from `docs/criteria.md`. Only a "go" moves to Phase 6.

## PHASE 6 — Live pilot
- `CoinDCXBroker`: HMAC-signed REST, place/cancel/status, balance sync. Keys trade-only, withdrawals disabled, IP whitelisted. Keys only in `.env`.
- Idempotent client order IDs, pre-trade checks (min notional, balance, price sanity), daily exchange-vs-journal reconciliation, kill switch via Telegram.
- ₹5–10k pilot, then staged scale-up only after sustained results. Keep tax/TDS records for the CA.

## PHASE 7 — Optional AI layer
- A/B in paper mode only. LLM for daily summaries, regime/news filter, post-mortems. No direct order authority. Adopt only with measured improvement.

---

## Open items (non-blocking)
- Owner to confirm their CoinDCX fee level (profile/fee page). Default assumption: Regular 1.
- Owner to confirm TDS/tax treatment with a CA (affects the cost model only by config).
- Create Telegram bot (token + chat id into `.env`) before Phase 4.
- Decide the drawdown cap and risk limits when writing `docs/criteria.md` (first step of Phase 3).
