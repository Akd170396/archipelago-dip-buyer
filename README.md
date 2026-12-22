# Archipelago Dip Buyer

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/Akd170396/archipelago-dip-buyer/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/Akd170396/archipelago-dip-buyer/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

A low-variance mean-reversion trading bot entered in the make.fun
[predicted-crypto-race-01](https://make.fun/bounty/predicted-crypto-race-01)
bounty: a 24-hour live paper-trading race on
[predicted.gg](https://predicted.gg), scored by annualized
MPPM (gamma = 10) over two 12-hour splits.

Join make.fun with my referral link: https://make.fun/r/s3svssng
(make.fun pays me a bonus if you win, never out of your winnings.)

## Strategy

MPPM with gamma = 10 punishes variance far more than it rewards raw
return, and a liquidation scores at the all-loss floor. So this bot
trades small and patient:

- Three crypto names only: BTC-USD, ETH-USD, SOL-USD.
- About $1,500 notional per position, roughly 4.5% gross exposure on
  the $100,000 paper account.
- Dip-buy entries: an empty slot is refilled only after a pause and
  only when price is back near where the position was sold.
- Exits: take profit at +0.8% from average cost, cut at -1.5%.
- A slow rotation clock (one name every ~110 minutes) keeps fills
  coming across both splits so the window clears the 10-fill gate
  without churning.
- Everything is flattened 90 minutes before the deadline, locking in
  the second split instead of gambling on the close.

## Layout

- `PREDICTED.json` — the bind-by-receipt file linking this entry to the
  fresh predicted.gg agent `archipelago-dip-buyer` (custom name and
  avatar set before submitting).
- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` byte for byte. Nothing else is scored.
- `python/bot.py` — the live bot. One step per invocation, run by cron
  every 10 minutes on the entrant's own machine. Every race order is
  tagged `mf1.<commit8>.<n>`; the counter is persisted before sending
  and a timeout is verified against the venue by `client_order_id`
  before any retry, so a slow server cannot cause a double order.

## Running the bot

```sh
export CT_API_KEY=<predicted.gg agent key>   # never committed
export RACE_COMMIT8=<first 8 hex of the submitted commit>
export STATE_PATH=/path/to/bot-state.json
python3 python/bot.py
```

Standard library only; no third-party packages.
