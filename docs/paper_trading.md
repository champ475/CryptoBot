# Paper trading (Phase 4)

A virtual account that trades like the real thing: real closed candles, real live prices, the same cost model as the backtester, and every decision saved to the database. No real orders are ever placed (`CoinDCXBroker` deliberately raises until Phase 6).

## What happens on each bar
1. The daemon waits until a bar has closed (plus `run_delay_s`), then fetches new candles. In live mode (`paper.live_window`, used by the current 1-minute run) it fetches only the newest closed candles from the exchange each minute; no history is downloaded.
2. The strategy decides using closed bars only.
3. The **risk manager** checks the decision (position cap, total exposure, daily loss limit, drawdown circuit breaker). A decision can be reduced or blocked, never enlarged.
4. The **paper broker** fills at the live order-book mid price plus slippage, charging fee + GST and TDS. It uses the backtester's own rebalance code, so the two cannot drift apart.
5. Everything (trades, the decision and any risk interventions, equity, the account snapshot) is saved in **one database transaction**. A crash can never leave a half-done step; on restart the account is rebuilt from the last saved snapshot, and the same bar is never traded twice.
6. A Telegram alert is sent for each trade, halt, price anomaly, error, and late bar.

## Commands
```
ctrader paper init [--rate 104.3] [--reset [--discard]]   # create the account; --reset archives the old run
ctrader paper once [--no-sync] [--force]       # process the newest closed bar now (safe to repeat)
ctrader paper run                              # the unattended daemon (Ctrl+C to stop)
ctrader paper status | pause | resume
ctrader paper trades [--last N | --all]         # executed trades
ctrader paper report                           # analysis + refresh the CSV files below
ctrader paper replay [--start 2023-01-01] [--bars N]   # paper engine vs backtester on the same history
```
## Dashboard
`ctrader dashboard` then open http://127.0.0.1:8050 (this PC only; `--port` to change). Read-only, refreshes every 15 s, light/dark.
- **Dashboard:** current value at live order-book prices (and the INR estimate), total / 24h / realised / unrealised P&L, cash, max drawdown, buy-and-hold of the same pairs; portfolio-value chart against buy-and-hold (1D/1W/1M/All, hover for details, table view); allocation; strategy-run card (params, last bar, next decision, risk limits); recent orders.
- **Holdings:** qty, average cost (incl. fees), LTP, value, P&L, net and 24h change, weight. **Orders:** every fill with fees, TDS, spread, realised P&L, tax; filter by pair/side; CSV download. **Round trips**, **Activity** (strategy target vs risk-adjusted weights per bar, run log) and **Runs history**.
- The header shows the run status (running / paused / halted) and whether the trader daemon is alive (it writes a heartbeat every loop; "offline" after 3 minutes without one).
- Run history: `ctrader paper init --reset` now **archives** the current run as `default@<start time>` instead of deleting it, so every past run stays in the dashboard. `--reset --discard` deletes it instead.
- Pause/resume stay in Telegram or the CLI; the dashboard cannot change anything.

## Seeing and analysing the trades
All of this is read-only and safe while the daemon runs (the database is in WAL mode).
- `ctrader paper trades` lists fills; `ctrader paper report` prints the analysis: return vs equal-weight buy-and-hold of the same pairs, max drawdown, round trips (win rate, average/best/worst, holding time), fees/TDS/tax, and observed half-spread vs the modelled 5 bps slippage (the Phase 5 check).
- The daemon rewrites `reports/paper/<run_id>/` after every processed bar: `trades.csv` (every fill), `round_trips.csv` (entry to exit per position, P&L before and after tax), `equity.csv`, `decisions.csv` (strategy target vs risk-adjusted weights), `log.csv`, `summary.md`. Open them in Excel or pandas any time (times are UTC). If a CSV is open in Excel when the daemon refreshes it, that refresh is skipped and logged; trading is not affected.
- Telegram: `/trades` (last 10) and `/report`.

Current run (started 2026-12-07 12:51 UTC): `trend_pullback` on **live 1-minute candles**, BTC/ETH/SOL, INR 1,00,000 virtual (owner's choice; the rules for judging it are in `docs/criteria.md`, "1-minute paper forward test"). It has no backtest: this run is the test. The previous system-test run (`donchian` 20/10 on 4h, no trades) is archived as `default@20261207-054730`.

### Live 1-minute mode and the cost gate
- Each minute the bot fetches the newest 1000 closed 1-minute candles per pair (`paper.live_window`), stores them, and gives the strategy only that window. A gap from downtime longer than the window stays a gap. Only the chart strategies (`trend_pullback`, `candle_reversal`, `squeeze_breakout`, `confluence`) can run this way; `init` refuses strategies that count bars.
- `trend_pullback` buys a dip in an uptrend (price above its 200-bar average, RSI dipped below 35) only when a bullish reversal candle (hammer, engulfing, piercing, morning star) confirms it. Target: the highest high of the last 240 bars. Stop: just under the reversal candle's low. Exits: stop, target, trend break, or a bearish reversal candle once in profit.
- **Cost gate:** an entry is taken only if the after-tax profit at the target is larger than the round-trip cost (0.50%: fee + GST + slippage, both sides), and the target is at least 1.5x as far away as the stop. TDS is not counted in the gate (it is credited against tax) but is still charged on every sell. On 1-minute charts most dips are too small to pay for a trade, so **expect few trades**.
- Altcoins are bought only while BTC is above its 200-bar average.
- Every signal the strategy saw on a bar, and why it bought, sold or skipped it (e.g. `cost gate: target +0.62% leaves 0.08% after costs and tax`), is saved with that bar's decision: dashboard **Activity** tab, `decisions.csv`, and `logs/ctrader.log`.

Which strategy and pairs: `paper:` in `config/settings.yaml`. The strategy, parameters and pairs are saved when you run `init`, so editing the config does not silently change a running account. To switch strategy: `ctrader paper init --reset` (the old run is archived and stays visible in the dashboard's Runs history).

Risk limits (also in `paper.risk`): max position 100%, max exposure 100%, no buying after a 5% loss in a UTC day, circuit breaker at a 40% drawdown from peak (goes to cash and stays halted until you send `/resume`), and trading is skipped if the live price is more than 10% from the last close.

## Telegram (optional, but you want it)
1. In Telegram open `@BotFather`, send `/newbot`, follow the prompts, copy the token.
2. Send any message to your new bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `"chat":{"id": ...}`.
3. Put both in `.env`: `TELEGRAM_BOT_TOKEN=...` and `TELEGRAM_CHAT_ID=...`. Never commit `.env`.
4. Commands (only from that chat): `/status /positions /trades /report /pause /resume /help`.
Without these two values everything still runs; alerts go to the log only.

## Running unattended on your Windows PC
```
powershell -ExecutionPolicy Bypass -File scripts\install_paper_task.ps1
Start-ScheduledTask -TaskName CtraderPaper
powercfg /change standby-timeout-ac 0          # never sleep on power
```
`scripts\run_paper.ps1` restarts the daemon 30 s after any exit, and the task restarts it if the script itself dies. Logs: `logs\ctrader.log` and `logs\paper_task.log`. A late-bar heartbeat alert fires if a bar is more than `heartbeat_grace_s` overdue.

To stop it (e.g. before `paper init --reset`): `Stop-ScheduledTask` alone leaves the trader process running, so stop that too:
```
Stop-ScheduledTask -TaskName CtraderPaper
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'paper run|run_paper\.ps1' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## What is verified, and what is not
Verified by tests and a live smoke test: fills and costs, the risk rules, atomic saves and crash-safe restart, one trade per bar, pause/halt/resume, heartbeat, command authorisation, and that **replaying history through the paper engine produces exactly the backtester's trades** (checked for ma_cross, donchian and momentum_rotation, with and without costs).

Verified 2026-12-07: the real Telegram bot (token, chat and delivery), and the scheduled task installed and running on the owner's PC (registered per user, no admin needed). Still open: the Phase 4 "done when" condition of **5+ days running unattended with no errors**. Start the task, check `ctrader paper status` and the log after a few days, and run `ctrader paper replay` for the same period.

Modelling limits to remember: fills use the book mid plus a fixed 5 bps slippage (the observed book spread is stored with each fill, so Phase 5 can compare it with reality); there is no partial-fill or latency model; the equity is in USDT, with an INR estimate at the start rate; and the day boundary for the daily loss limit is UTC.
