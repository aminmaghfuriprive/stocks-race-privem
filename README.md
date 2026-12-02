# Stocks Race 24h — tranche mean-reversion bot

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/aminmaghfuriprive/stocks-race-privem/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/aminmaghfuriprive/stocks-race-privem/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A Python 3.13 bot for make.fun's **stocks-race-24h-20261202-0400** bounty
($100, 50 paid places). It trades 4 tokenized stocks (NVDAX, QQQX, SPYX,
TSLAX) on 1-minute bars, long only, starting from $1,000 paper money.

## Strategy

Tranche mean-reversion, chosen by grid search on the 24h dev window
(2026-12-01 04:00 → 2026-12-02 04:00 UTC) and verified with a faithful
local replay of the bars-replay/v1 engine:

- The dev window is nearly flat but choppy intraday. All six kit
  baselines lose except buy-and-hold (+$1.96, but only 4 trades — it
  fails the race guardrail of ≥ 20 trades). A round trip costs ~42 bps
  (10 bps fee + 5 bps slippage per side, plus price impact), so a trade
  must catch a move bigger than that.
- NVDAX is the only asset whose dips recover enough to beat the cost
  (7 dips ≥ 0.8% below its 180-bar SMA, average recovery +1.57%).
  QQQX and SPYX never dip 0.5% below their SMA; TSLAX dips recover
  only +0.26%. In practice only NVDAX ever triggers a trade.
- The bot buys a deep dip (up to 50% of equity, the platform's max
  weight), adds a second tranche if the dip deepens, sells half when the
  price recovers to its 180-bar mean, and sells the rest at z ≥ +1.5,
  at +3% take-profit, or at −3% stop-loss. One dip cycle yields up to
  3 trades, which is how it reaches the 20-trade guardrail.

Parameters: SMA/std lookback 180 bars; buy at z < −1.0 and dip ≥ 0.8%;
add at z < −2.0 and dip ≥ 1.2%; sell half at z ≥ 0; sell rest at
z ≥ +1.5; take-profit +3%; stop-loss −3%; max slippage 100 bps.

## Dev-window result (local replay)

| Metric | Value |
|---|---|
| Net PnL | **+$10.42 (+1.04%)** |
| Trades | **46** (guardrail: ≥ 20) |
| Max drawdown | **0.81%** (guardrail: ≤ 25%) |
| Fees paid | $6.06 |
| Sharpe (per-bar) | +0.031 |

The replay was validated against the kit's official `grade-local`:
buy-and-hold and momentum reproduce the official grades exactly
(return, trades, max drawdown, Sharpe, per-symbol trades).

Robustness: first half of dev +1.21% (22 trades), second half −0.32%
(14 trades). The edge is real but regime-dependent — the race window
is a different 24h, so the outcome depends on whether NVDAX dips and
recovers there. See `BUILD-REPORT.md` in the workspace for the full
grid, the sensitivity table, and the risks.

## Files

- `main.py` — the bot (stdlib only, deterministic: no clock, no network,
  no randomness).
- `vendor/makefun_bars.py` — byte-for-byte copy of the kit's Python SDK
  shim (excluded from authorship counts).
- `LICENSE` — MIT.
- `.makefun/owner.json` — claim file naming the @privem payout wallet.

## Run locally

Grade the bot on the dev window with the kit CLI (from the kit folder):

```
node cli/makefun.mjs grade-local --driver process --entry <path-to-this-repo>
```

`--driver process` is used because this VM has no Docker (the official
`--driver docker` reproduce path is unavailable here).

## Dev grade (grade-local resmi)

The official kit grade was run twice with `--driver process` and
reproduced byte-identically both times: net PnL **+$10.42 (+1.04%)**
on **46 trades**, max drawdown **0.81%**, fees **$6.06**, win rate
**80%**. Strategy: tranche mean-reversion
on NVDAX (SMA 180; buy dip z < −1 & ≥ 0.8%, add z < −2 & ≥ 1.2%,
sell half at z ≥ 0, sell rest at z ≥ +1.5 / TP +3% / SL −3%, max
position 50% of equity).
