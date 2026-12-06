# Plan: Automated Crypto Trading System

Background and constraints: `IDEA.md`. Session handoff / how to run: `CLAUDE.md`.

## Status
| Phase | Status |
|---|---|
| 1. Foundation + data pipeline | **DONE** (2026-12-06) |
| 2. Backtester | next |
| 3. Strategy research | pending |
| 4. Paper-trading engine | pending |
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

## PHASE 2 — Backtester (next)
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

## PHASE 3 — Strategy research
- `strategies/` with a `Strategy` base class (`target_weights(history) -> dict`). Candidates: MA crossover, Donchian breakout, momentum rotation, DCA + trend filter, volatility-targeted trend.
- **Write `docs/criteria.md` BEFORE running anything.** Suggested acceptance bar: beats buy-and-hold BTC on risk-adjusted return after all costs and tax; max drawdown below an agreed cap; ≥30 trades across the history or a stated reason why not; positive in ≥70% of walk-forward windows; stable across neighbouring parameters; works on ≥3 assets.
- Record every run (including failures) in `docs/research_log.md`. Hold out the last 12 months untouched until the final check.
- Prefer USDT pairs (0.17% vs 0.50% fees). Model the one-time INR↔USDT conversion cost.
- **Done when:** one or more strategies pass the criteria, or we document that none do (a valid result; then iterate on ideas).

## PHASE 4 — Paper-trading engine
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
- Decide the drawdown cap and risk limits when writing `docs/criteria.md` in Phase 3.
