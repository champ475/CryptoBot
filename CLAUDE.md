# Crypto Automate Trading: project guide

Automated spot crypto trading on CoinDCX (India): backtest -> paper trade -> small live pilot. Read `IDEA.md` (why/constraints) and `PLAN.md` (phases, status, verified facts) first.

## Current state
Phases 1 (data), 2 (backtester) and 3 (strategy research) are complete. Phase 3 result: none of the 5 strategies passed `docs/criteria.md`; the holdout was never touched (`docs/phase3_results.md`). New strategy ideas need their grids declared in `docs/criteria.md` first. Phase 4 (paper-trading engine) and a strategy scoring system are built (`docs/paper_trading.md`, `docs/scoring.md`); Telegram bot verified; the paper daemon runs as the `CtraderPaper` scheduled task. Since 2026-12-07 12:51 UTC it is a **1-minute live forward test** of `trend_pullback` on BTC/ETH/SOL (owner's choice: live candles, no bulk 1m download, cost gate; no backtest exists for it; judging rules in `docs/criteria.md`). Phase 3b (2026-12-07): four chart strategies with candlestick patterns (`trend_pullback`, `candle_reversal`, `squeeze_breakout`, `confluence`), grids declared in `docs/criteria.md`, backtests on stored 1d/1h data not run yet. Trades/analysis: `ctrader dashboard` (web UI, run history), `ctrader paper trades|report`, CSVs in `reports/paper/default/`. `paper init --reset` archives the old run (stop the task AND the leftover `paper run` process first, see `docs/paper_trading.md`). Still to come: the 5-day unattended check (on/after 2026-12-12 13:00 UTC), the Phase 3b backtests, and a strategy that passes. Spec in `PLAN.md`.

## Setup and commands (Windows, PowerShell or Git Bash)
```
.venv\Scripts\python -m pytest -q          # tests (223 pass)
.venv\Scripts\ruff check src tests         # lint
.venv\Scripts\ctrader data update          # fetch new closed candles for all configured pairs
.venv\Scripts\ctrader data validate        # gap / OHLC checks (1h/4h gaps are known and expected)
.venv\Scripts\ctrader data list            # stored ranges
.venv\Scripts\ctrader backtest run --strategy buy_and_hold --pairs B-BTC_USDT --interval 1d   # report in reports/
.venv\Scripts\ctrader backtest list         # available strategies
.venv\Scripts\ctrader backtest sweep|walkforward|verdict --strategy X --grid k=a,b ...   # dev window only, logs to docs/research_log.md
.venv\Scripts\ctrader score --strategy X | --all   # 0-100 score vs BTC buy-and-hold, adds to docs/scoreboard.md
.venv\Scripts\ctrader paper init|once|run|status|trades|report|pause|resume|replay   # Phase 4 paper trading
.venv\Scripts\ctrader dashboard                       # read-only web UI on http://127.0.0.1:8050
.venv\Scripts\ctrader backtest holdout --verdict-file reports/<run>/verdict.json   # one-shot final check, survivors only
```
If `.venv` is missing: `py -3.11 -m venv .venv` then `.venv\Scripts\python -m pip install -e ".[dev]"`. The SQLite DB (`data/ctrader.db`) is gitignored; rebuild with `ctrader data download`.

## Rules that matter
- **Backtests and strategies must load data with `load_clean_candles()`**, never `load_candles()`. Early INR data is corrupt.
- Signals use the closed bar; fills happen at the **next bar's open**. No look-ahead.
- Costs are never optional: per-quote fee + 18% GST, slippage, 1% TDS on sells, 30% tax on gains (`config/settings.yaml`).
- Backtests withhold the last 12 months (holdout) unless `--include-holdout`; use that flag only for the final check.
- Never store the still-forming candle. Never fill data gaps silently.
- Secrets only in `.env` (gitignored). Phase 1-3 need no keys. Never log keys.
- Spot only. No leverage or futures unless the owner decides otherwise later.
- Success criteria must be written (`docs/criteria.md`) before strategy results are viewed. Hold out the last 12 months.
- Honest reporting: if a strategy fails, record it and say so.

## Layout
`src/ctrader/{config,db,logging_setup,cli}.py`, `src/ctrader/data/{coindcx_client,downloader,store,validate}.py`, `config/settings.yaml`, `tests/`.
`src/ctrader/backtest/{costs,portfolio,engine,metrics,benchmarks,validation,report,research}.py`, `src/ctrader/strategies/{base,reference,indicators,ma_cross,donchian,momentum_rotation,vol_target_trend,dca_trend}.py`; chart strategies: `strategies/{npind,candles,chart_base,trend_pullback,candle_reversal,squeeze_breakout,confluence}.py` (finite-window indicators, timestamp-tracked state, cost gate, safe on a live sliding window).
`src/ctrader/{broker,risk,notify,app}/` (paper broker, risk manager, Telegram, runner/daemon/store/replay/paper_report), `src/ctrader/dashboard/{data,server}.py` + `static/index.html` (local read-only dashboard), `scripts/` (Windows task).
Planned: live `CoinDCXBroker` (Phase 6).

## Owner
AI engineer; comfortable in any language. Claude writes code, owner reviews/tests. Paper trading runs on the owner's Windows PC (24/7). Alerts via Telegram.
