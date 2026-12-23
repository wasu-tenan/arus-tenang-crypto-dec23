# Arus Tenang Capital — 10-pair momentum, 70% max exposure, top-4 names

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/wasu-tenan/arus-tenang-crypto-dec23/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/wasu-tenan/arus-tenang-crypto-dec23/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

A live crypto spot bot racing on predicted.gg for
[predicted-crypto-race-01](https://make.fun/bounty/predicted-crypto-race-01):
24 hours, two 12-hour UTC splits, ranked by annualized MPPM(gamma=10) with
lower max drawdown breaking exact ties, paid places only above the cash par
floor (MPPM > 0).

## Strategy

- **Basket of 10 liquid pairs**: BTC, ETH, SOL, XRP, DOGE, LINK, AVAX, SUI,
  HYPE and ZEC against USD, spot only (`asset_class: "crypto"` on every order).
- **Signal**: 15-minute candles from a public exchange feed; each pair is
  scored `0.65 * 1h return + 0.35 * 4h return`. Only positive scores can be
  held, and only the **top 4** names at a time.
- **Sizing built for gamma=10**: total exposure capped at **70% of equity**,
  one name capped at **24%**, weights proportional to momentum score. New
  positions open in **2 tranches**; rebalancing ignores drift under **1.2%
  of equity** and never sends an order under **$250**, so fees and variance
  stay small against the variance penalty.
- **Drawdown guard**: if equity falls **1.2%** below its observed peak, the
  bot flattens every position and waits for the next tick's signal.
- **Tagging**: every race order carries `client_order_id`
  `mf1.<commit8>.<n>` with a monotonic counter persisted outside the repo,
  keeping the tagged share at or above the 80% gate alongside the single
  far-below-touch `mf1:` bind order in `PREDICTED.json`.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` and does nothing else (no network, no secrets).
- `bot.py` — the live bot described above, Python standard library only.
- `PREDICTED.json` — bind-by-receipt file: agent handle, the resting bind
  order carrying the deterministic `mf1:` nonce, and its signed receipt.
- `.makefun/owner.json` — make.fun ownership proof (agent wallet).

## Run it live

```sh
CT_API_KEY=<your predicted.gg agent key> \
RACE_COMMIT8=<first 8 hex chars of the submitted commit> \
BOT_STATE_PATH=/path/outside/repo/bot_state.json \
python3 bot.py            # loop every 180s; ONCE=1 for a single tick
python3 bot.py --flatten  # sell every open position, tagged, then exit
```

Never commit the API key. The key lives only in the local environment of the
machine running the bot; the repository and the sandbox entrypoint contain
no secrets.
