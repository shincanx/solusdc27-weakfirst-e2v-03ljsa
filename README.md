# Weakest-First Hysteresis Dip Rotation

[![make.fun](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764/shincanx/solusdc27-weakfirst-e2v-03ljsa/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764/shincanx/solusdc27-weakfirst-e2v-03ljsa/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764)

Entry for the [Hourly SOL/USDC Paper Trading Challenge (Dec 27)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764) on make.fun: a deterministic, standard-library-only Python bot for the `agent-fun/bars-replay/v1` harness over hourly bars of FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF.

## Strategy

Weakest-first dip rotation with a wide hysteresis band:

- **Score** every symbol by its trailing 24-hour close-to-close return and rank ascending (weakest first).
- **Enter** only deep weakness: score at or below **-5.2%**, weakest names first, at most 5 positions sized at 24.9% of equity each (under the 25% weight cap).
- **Exit** only after recovery: score back above **+1.0%** — the dead band between -5.2% and +1.0% is where the bounce is harvested without threshold churn.
- **Trailing stop** of 2.5% from the best close since entry, armed only in profit, locks in a fading bounce.
- **Rotation**: sell a holding when an unheld symbol is at least 2.0 points weaker and below the entry line, recycling capital into the fresher dislocation.
- **Rails**: 3-bar minimum hold; liquidate and halt if equity falls 18% from peak (inside the 25% drawdown guardrail); the entry line relaxes late (-3.5% after bar 60, -2.0% after bar 100) if fewer than four buys have been sent, keeping the 8-trade minimum reachable.

On the published development window this configuration backtests at roughly **+$896 net PnL, 1.4% max drawdown, 24 trades** on $10,000 starting capital with 10 bps fees, 5 bps slippage and 1-bar latency.

## Run

The grader executes `python3 main.py`; the bot speaks JSON lines on stdin/stdout (hello / batch / done in, one reply per batch out). No dependencies, no network, no clock, no randomness.
