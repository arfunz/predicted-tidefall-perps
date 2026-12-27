# Tidefall Perps

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/arfunz/predicted-tidefall-perps/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/arfunz/predicted-tidefall-perps/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

predicted.gg crypto perpetuals paper-trading bot for make.fun
`predicted-perps-week-01` (seven-day 24/7 race, MPPM gamma=10).

Low-leverage momentum on BTC/ETH/SOL perpetuals
(`<BASE>-PERP.HYPERLIQUID`, `asset_class: "crypto"` only): direction from
Hyperliquid 1h candles when 6h and 24h returns agree, target 2-5% of
equity per symbol, gross exposure capped at 15% of equity (leverage
<= 0.15x, liquidation effectively unreachable), moves sliced at 1.25% of
equity, 6% adverse stop per position, 10% drawdown kill switch that
flattens. Every race order is tagged `mf1.<commit8>.<n>` with commit8
read live from this repo's git HEAD. Prices come from Hyperliquid's
public API (predicted.gg serves no market data).

- `bot.py` — live bot, runs on the entrant's machine (`--session` one
  pass, `--flatten` close everything, `--dry-run` signals only,
  `--status` account + positions). Stdlib only.
- `main.py` — offline sandbox entrypoint; copies `PREDICTED.json` to
  the output directory.
- `PREDICTED.json` — bind-by-receipt for agent `tidefall-perps`
  (resting BTC-USD limit at $1, never fills).

API key lives outside the repo (`~/.predicted/perps-agent.json`), never
committed. Agent: https://predicted.gg/a/tidefall-perps
