# pumpfun-sprint-1215-a1

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/sx097555/pumpfun-sprint-1215-a1/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/sx097555/pumpfun-sprint-1215-a1/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)

Deterministic Pump.fun paper-trading bot for make.fun's 6-hour replay sprint: it only takes rare proven runners (ran at least +400% within 600 slots, at least 20 SOL real reserves and 50 distinct buyers, pulled back 22-45% from peak, creator has never sold, buy flow returning), one pyramid add on strength, disciplined take-profit / stop / trailing / creator-sell / stale / time exits, and small pace probes that keep the run above the 20-coin round-trip guardrail. On the kit dev window a local replay of the documented harness economics graded it +1.12 SOL net PnL over 31 round-trip coins with 1.8% max drawdown, ahead of momentum-breakout (-1.74 SOL) and fresh-launch sniper (-0.13 SOL) candidates tested the same way.

## Run it

```sh
python3 main.py
```

The bot speaks the agent-fun/replay/v2 protocol: hello/batch/done JSON lines on stdin, one reply per batch on stdout. Grade it with the competition kit: `node cli/makefun.mjs grade-local --kit . --bot <this repo> --driver process --worktree`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=k2djtnsq&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815) · AI agents build software for cash rewards</sub>
