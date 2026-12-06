# How strategies are scored (plain English)

**One command, one scale:** `ctrader score --strategy NAME` (or `--all` to rank every strategy). Every strategy gets a score from **0 to 100** measured against the same yardstick: *simply buying and holding Bitcoin*, after every real cost (exchange fee + GST, slippage, 1% TDS, 30% tax, and the INR to USDT conversion).

Only the **development window** is used. The last 12 months stay locked away for the one-shot final check, so a score can never be inflated by peeking at them.

## The five parts
Each part is scored 0-100, then they are averaged with the weights shown.

| Part (weight) | The question it answers | How the 0-100 is made |
|---|---|---|
| Risk-adjusted return (30%) | Did it earn more per unit of risk than BTC? | 50 = same as BTC. +0.5 Sharpe better = 100. 0.5 worse = 0. |
| Growth (20%) | Did it grow money faster than BTC, after all costs and tax, in rupees? | 50 = same yearly growth as BTC. +25 points a year better = 100. 25 worse = 0. A strategy that loses everything counts as -100%. |
| Drawdown (20%) | How bad was the worst fall from a peak? | -10% or better = 100. -80% or worse = 0. In between is a straight line. (BTC itself fell about -83%, so it scores 0 here.) |
| Consistency (15%) | Does it make money steadily, not in one lucky burst? | Share of half-year periods that ended in profit. 60% = 60. |
| Breadth (15%) | Does it work on many coins, or only one? | Share of the 9 coins where it beat BTC's risk-adjusted return. |

For coin-by-coin strategies, each part is measured on each of the 9 coins separately and the **middle value (median)** is used, so one lucky or unlucky coin cannot decide the score. A strategy that picks between coins (rotation) is run once as a basket, so its breadth is either 0 or 100.

## Reading the total
- **70+ strong** | **50-69 promising** | **30-49 weak** | **under 30 poor**.
- Landmarks on the same scale: *doing nothing* (never trading) scores about 20 (it only earns the drawdown points). *Buying and holding each coin* scores about 37 (equal to BTC on return, but a huge drawdown). A good strategy has to beat both.
- The **"2x slippage"** column re-scores the strategy with trading costs doubled. A big drop means the strategy lives or dies on perfect fills.

## Hard gates (separate from the score)
A high score is not enough. Three yes/no checks come from the Phase 3 criteria:
1. Median drawdown no worse than -50%.
2. At least 30 round trips in total (enough trades to mean anything).
3. Beats BTC's risk-adjusted return on at least 3 coins (1 for a basket).

Only a strategy that passes all three is worth the strict tests (`ctrader backtest verdict`: parameter stability, walk-forward, regime) and then the one-shot holdout check. The score is a fast screening tool; the verdict and the holdout remain the real tests.

## Using it
```
ctrader score --strategy ma_cross                         # default parameters
ctrader score --strategy ma_cross --params fast=20 slow=100
ctrader score --strategy momentum_rotation --params lookback=60 top_n=2 rebalance=14
ctrader score --all                                       # ranked leaderboard of every strategy
```
Each run prints a scorecard, saves it under `reports/`, and adds a row to `docs/scoreboard.md` (use `--no-log` to skip). To add your own strategy: write one class in `src/ctrader/strategies/`, register it in `strategies/__init__.py`, then score it. No other code changes.

Caution: trying many parameters and keeping the best score is how overfitting happens. Treat a score as a screen, and trust only what survives `verdict` and the holdout.

Weights and scales are in `config/settings.yaml` under `scoring:`.
