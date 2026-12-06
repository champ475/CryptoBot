# Idea: Automated Crypto Trading System

_Captured in ideation session, 2026-12-06._

## Vision
Build an automated crypto trading system that is first validated through backtesting and weeks of paper trading, then moved to small live trades on CoinDCX. The final goal is meaningful, growing income from one or more validated strategies.

## Primary goals
1. Learn and build a proper system (engineering quality matters as much as returns).
2. Paper trade with a virtual wallet of ₹1,00,000. Track every trade as if real, analyse performance, refine over several weeks.
3. Go live only after consistent, cost-adjusted performance.
4. Then scale and add strategies to grow the capital.

## Owner profile and preferences
- AI engineer, comfortable in any language. Claude writes the code; the owner reviews, tests and fixes.
- Exchange: CoinDCX account already set up (India). Other venues are possible if a better fit is found.
- Live capital range: ₹10,000 – ₹1,00,000.
- Paper phase runs on the owner's Windows PC, kept on 24/7. Move to a VPS for live if needed.
- Alerts and control via Telegram.
- Coins: unrestricted. Whichever is shown to be profitable.
- LLM/AI layer: not required. Add only if it significantly improves performance.

## Key constraints and realities
- Profit is not guaranteed. Most retail bots lose money after fees and slippage.
- Indian costs: 1% TDS on sells, 30% tax on gains with no loss offset, exchange fees, spread. Estimated round-trip cost is about 1.5–2.5% (verify actual figures).
- Consequence: avoid scalping and intraday. Prefer spot only, slow timeframes (4h/daily), few trades.
- Futures and leverage are out of scope initially.
- CoinDCX has no testnet, so paper trading simulates fills against live order-book data.
- Slow strategies make few trades over a few weeks, so backtests carry most of the statistical weight. Paper trading validates plumbing and realism.
- LLMs are poor price predictors. If used, they act as research/summary/filter tools, with no direct order authority at first.

## Candidate strategies (to be tested, not assumed)
- Trend-following (moving-average crossover, Donchian breakout)
- Momentum rotation across top coins
- DCA with a trend filter
- Buy-and-hold BTC as the benchmark that everything must beat

## Risks
Overfitting, backtest bias (look-ahead, survivorship, unrealistic fills), API outages and partial fills, key leakage, runaway-order bugs, exchange custody risk, tax and record-keeping.

## Open questions
- Which strategies survive costs? (Answer comes from backtesting.)
- Does an LLM layer add measurable value? (Evaluate after the core system works.)
- VPS vs home PC for live trading.
