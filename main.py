"""Stocks Race 24h bot (@privem) — tranche mean-reversion on xStocks.

Strategy (chosen by grid search on the 24h dev window, 2026-12-01 04:00 ->
2026-12-02 04:00 UTC, verified with a faithful local replay of the
bars-replay/v1 engine and confirmed with the kit's grade-local):
  * The dev window is nearly flat overall but choppy intraday. All six
    kit baselines lose except buy-and-hold (+$1.96, but only 4 trades, so
    it fails the race guardrail of >= 20 trades). Trend-following loses to
    whipsaw + the ~42 bps round-trip cost (10 bps fee + 5 bps slippage
    per side, plus constant-product price impact).
  * NVDAX is the only asset whose dips recover enough to beat that cost
    (7 dips >= 0.8% below its 180-bar SMA, avg recovery +1.57%; QQQX and
    SPYX never dip 0.5% below their SMA; TSLAX dips recover only +0.26%).
  * So the bot buys deep NVDAX dips (in practice only NVDAX ever triggers)
    and sells in two tranches on the recovery, with a take-profit and a
    stop-loss. One dip cycle yields up to 3 trades, which is how the bot
    reaches the 20-trade guardrail on a window with only ~7 deep dips.

Parameters (see BUILD-REPORT.md for the full grid + robustness):
  L=180 bars SMA/std, buy tranche 1 at z < -1.0 and dip >= 0.8%,
  buy tranche 2 at z < -2.0 and dip >= 1.2% (to the 50% weight cap),
  sell half at z >= 0.0, sell the rest at z >= +1.5, TP +3%, SL -3%,
  each tranche up to 50% of equity, max slippage 100 bps.

v2 change (2026-12-03, optimize round after dev rank fell to #1528):
  capitulation filter CAP=0.2 — only enter a dip when the bar closes in
  the bottom 20% of its own high-low range, i.e. buy near the dip low
  instead of after the price already bounced inside the bar. Fail-open:
  if a bar's high/low are unavailable the filter passes (v1 behaviour).
  Dev (local replay): net PnL +$11.24 (+1.12%), 45 trades, max drawdown
  0.72%, vs v1 +$10.42, 46 trades, 0.81%. See IMPROVE-V2-REPORT.md for
  everything else that was tried and rejected.

Dev result (local replay, exact match to official grade-local on the
baselines): net PnL +$11.24 (+1.12%), 45 trades, max drawdown 0.72%,
fees $6.06 (v1: +$10.42, 46 trades, 0.81%). First half of dev +1.20%
(21 trades), second half -0.23% (14 trades): the edge is real but
regime-dependent; the race window is a different 24h, so the outcome
depends on whether NVDAX dips and recovers there. See BUILD-REPORT.md
and IMPROVE-V2-REPORT.md.

Deterministic: no clock, no network, no randomness, no environment reads.
History is a plain list per symbol; orders are emitted in the fixed
symbol order from hello. Float math is IEEE 754, identical on re-runs.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- strategy parameters (grid-searched on the dev window) ---
LOOKBACK = 180        # bars for the SMA / std
Z_BUY1 = -1.0         # tranche 1: buy when z-score below this
DIP1 = 0.008          # tranche 1: and the dip below the SMA is at least this (fraction)
Z_BUY2 = -2.0         # tranche 2: buy more when the dip deepens to this z-score
DIP2 = 0.012          # tranche 2: and the dip below the SMA is at least this (fraction)
Z_SELL_HALF = 0.0     # sell half the position when z recovers to this
Z_SELL_REST = 1.5     # sell the rest when z reaches this
TAKE_PROFIT = 0.03    # sell the rest at +3% vs cost
STOP_LOSS = 0.03      # sell the rest at -3% vs cost
TRANCHE = 0.50        # each buy spends up to this fraction of equity (capped by max weight)
MAX_SLIPPAGE_BPS = 100
CAP = 0.20            # capitulation filter: enter only if the bar closes
                      # in the bottom CAP fraction of its high-low range

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")

_hist = {s: [] for s in SYMBOLS}  # closes as float USDC (price_scale 7)
_bar_hl = {s: None for s in SYMBOLS}  # (high, low) of the current bar


def _cap_ok(s, closes):
    """True if the bar closed near its low (buy near the dip low).

    Fail-open: if high/low are unavailable, behave like v1 (pass).
    """
    hl = _bar_hl.get(s)
    if hl is None or hl[0] <= hl[1]:
        return True
    return (closes[-1] - hl[1]) / (hl[0] - hl[1]) <= CAP


def on_batch(state, batch):
    if state.warming_up:
        return []
    fresh = {b["symbol"] for b in batch["bars"]}
    for b in batch["bars"]:
        _bar_hl[b["symbol"]] = (int(b["h"]) / 1e7, int(b["l"]) / 1e7)
    for s in SYMBOLS:
        c = state.close(s)
        if c is not None:
            _hist[s].append(c / 1e7)
    if len(_hist[SYMBOLS[0]]) < LOOKBACK:
        return []
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    max_orders = state.hello["caps"]["max_orders_per_bar"]
    orders = []
    for s in SYMBOLS:
        if s not in fresh:
            continue
        closes = _hist[s]
        if len(closes) < LOOKBACK:
            continue
        w = closes[-LOOKBACK:]
        mean = sum(w) / LOOKBACK
        var = sum((x - mean) ** 2 for x in w) / LOOKBACK
        std = var ** 0.5
        if std <= 0:
            continue
        z = (closes[-1] - mean) / std
        dip = (mean - closes[-1]) / mean
        held = state.positions.get(s)
        cur_frac = (state.value(s, held.qty) / state.equity) if held else 0.0
        # --- exits ---
        if held is not None:
            value = state.value(s, held.qty)
            cost = held.cost
            if (z >= Z_SELL_REST or value >= cost * (1 + TAKE_PROFIT)
                    or value <= cost * (1 - STOP_LOSS)):
                orders.append({"side": "sell", "symbol": s, "qty": held.qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                continue
            if z >= Z_SELL_HALF:
                half = held.qty // 2
                if half > 0 and state.value(s, half) >= min_notional:
                    orders.append({"side": "sell", "symbol": s, "qty": half,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                continue
        # --- entries ---
        if held is None and z < Z_BUY1 and dip >= DIP1 and _cap_ok(s, closes):
            size = int(TRANCHE * state.equity)
            room = state.weight_room(s)
            if size > room:
                size = room
            cash_left = state.cash - sum(
                int(o["notional_quote_units"]) for o in orders if o["side"] == "buy")
            if size > cash_left:
                size = cash_left
            if min_notional <= size and size > 0:
                orders.append({"side": "buy", "symbol": s,
                               "notional_quote_units": size,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
        elif (held is not None and cur_frac < 2 * TRANCHE
                and z < Z_BUY2 and dip >= DIP2 and _cap_ok(s, closes)):
            size = int(TRANCHE * state.equity)
            room = state.weight_room(s)
            if size > room:
                size = room
            cash_left = state.cash - sum(
                int(o["notional_quote_units"]) for o in orders if o["side"] == "buy")
            if size > cash_left:
                size = cash_left
            if min_notional <= size and size > 0:
                orders.append({"side": "buy", "symbol": s,
                               "notional_quote_units": size,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
        if len(orders) >= max_orders:
            break
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
