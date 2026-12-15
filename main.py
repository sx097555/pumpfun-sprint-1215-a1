#!/usr/bin/env python3
"""Selective strong-coin pullback bot for the make.fun pump.fun replay.

Protocol: agent-fun/replay/v2. The harness sends hello, then batch lines
(each with a slot, events, fills and the account), then done. The bot
answers every batch with one reply line echoing the batch seq and carrying
its orders for that slot.

Strategy, in one breath: most pump.fun coins bleed fees, so this bot only
takes rare, proven runners -- a coin that has already run at least +400%
from its creation price within its first 600 slots, still holds at least
20 SOL of real reserves and 50 distinct buyers, has pulled back 22-45%
from its peak, whose creator has never sold, and where buy flow over the
last 30 slots is returning. One pyramid add on strength, then disciplined
exits: take profit, stop, trailing stop once armed, creator-sell exit,
stale exit, hard time exit. Small pace probes on fresh coins keep the run
above the 20-coin round-trip guardrail without costing much when no real
setup appears. Parameters were chosen on the kit dev window against two
rival families (momentum breakout, fresh-launch sniper), both of which
bled steadily, and kept off the extremes of the sweep so the entry does
not lean on one window's particular coins. Everything is deterministic:
no clocks, no randomness, sorted iteration wherever order could
otherwise depend on dict layout.
"""

import json
import sys
from collections import deque

SOL = 1_000_000_000
SLIPPAGE_BPS = 5000          # wide: a decided order should fill, not fail
MAX_ORDERS = 16
MAX_OPEN = 5

# main setup
STAKE = 160_000_000          # 0.16 SOL, further capped at 0.95% of real reserves
AGE_LO, AGE_HI = 25, 600     # slots since creation; stale runners are skipped
PEAK_GAIN_MIN = 4.0          # coin must have run >= +400% at its peak
PB_LO, PB_HI = 0.22, 0.45    # pullback band below the peak
MIN_REAL = 20 * SOL
MIN_BUYERS = 50
FLOW_RATIO = 0.7             # buy flow vs sell flow, last 30 slots
MIN_FLOW = 0.1 * SOL
# exits
TAKE_PROFIT = 1.0
STOP_LOSS = 0.25
TRAIL_ARM = 0.5
TRAIL = 0.15
MAX_HOLD = 1200              # slots
ADD_TRIGGER = 0.18
# pace probes (guardrail: >= 20 coins round-tripped at >= 0.01 SOL)
PROBE_STAKE = 20_000_000
PROBE_TP, PROBE_SL, PROBE_HOLD = 0.18, 0.10, 36
PACE_TARGET = 24
PACE_WINDOW = 54_000         # slots in the 6h final window


class Coin:
    __slots__ = ("mint", "created", "creator", "price0", "price", "peak",
                 "real", "buyers", "creator_sold", "last_trade", "recent",
                 "complete", "first_buyers")

    def __init__(self, mint, slot):
        self.mint = mint
        self.created = slot
        self.creator = None
        self.price0 = None
        self.price = None
        self.peak = 0.0
        self.real = 0
        self.buyers = set()
        self.creator_sold = False
        self.last_trade = slot
        self.recent = deque()
        self.complete = False
        self.first_buyers = set()


class Bot:
    def __init__(self):
        self.coins = {}
        self.pos = {}            # mint -> dict(tokens, cost, entry_slot, peak, adds, probe)
        self.pending = {}        # client_id -> (side, mint)
        self.traded = set()
        self.buy_lamports = {}
        self.probe_mints = set()
        self.cash = 10 * SOL
        self.first_slot = None
        self.counter = 0

    # -- state updates -------------------------------------------------
    def coin(self, mint, slot):
        c = self.coins.get(mint)
        if c is None:
            c = Coin(mint, slot)
            self.coins[mint] = c
        return c

    def on_event(self, e, slot, touched):
        mint = e["mint"]
        c = self.coin(mint, slot)
        kind = e.get("event")
        if kind == "CreateEvent":
            c.created = slot
            c.creator = e.get("creator") or e.get("user")
            vq = int(e["virtual_quote_reserves"])
            vt = int(e["virtual_token_reserves"])
            c.real = int(e.get("real_quote_reserves") or 0)
            if vt > 0:
                c.price = vq / vt
                c.price0 = c.price
                c.peak = c.price
        elif kind == "TradeEvent":
            vq = int(e["virtual_quote_reserves"])
            vt = int(e["virtual_token_reserves"])
            c.real = int(e["real_quote_reserves"])
            if vt > 0:
                c.price = vq / vt
            if c.price0 is None and c.price:
                c.price0 = c.price
                c.created = slot
            if c.price and c.price > c.peak:
                c.peak = c.price
            c.last_trade = slot
            amt = int(e.get("quote_amount") or e.get("sol_amount") or 0)
            if e.get("is_buy"):
                c.buyers.add(e["user"])
                if slot - c.created <= 12:
                    c.first_buyers.add(e["user"])
            elif e.get("user") == c.creator:
                c.creator_sold = True
            c.recent.append((slot, bool(e.get("is_buy")), amt))
            while c.recent and c.recent[0][0] < slot - 150:
                c.recent.popleft()
            touched.append(mint)
        elif kind == "CompleteEvent":
            c.complete = True
            touched.append(mint)

    def on_fill(self, f):
        side_mint = self.pending.pop(f.get("client_id"), None)
        if f.get("status") == "filled" and side_mint:
            side, mint = side_mint
            if side == "buy":
                self.traded.add(mint)
                self.buy_lamports[mint] = (self.buy_lamports.get(mint, 0)
                                           + int(f.get("quote_lamports") or 0))

    def reconcile(self, account, slot):
        if not account:
            return
        self.cash = int(account.get("cash_lamports") or self.cash)
        seen = set()
        for p in account.get("positions") or []:
            mint = p["mint"]
            seen.add(mint)
            tokens = int(p["token_amount"])
            cost = int(p["cost_lamports"])
            if mint in self.pos:
                self.pos[mint]["tokens"] = tokens
                self.pos[mint]["cost"] = cost
            else:
                c = self.coins.get(mint)
                self.pos[mint] = {
                    "tokens": tokens, "cost": cost, "entry_slot": slot,
                    "peak": c.price if c and c.price else 0.0,
                    "adds": 0, "probe": mint in self.probe_mints,
                }
                self.traded.add(mint)
        for mint in list(self.pos):
            if mint not in seen:
                del self.pos[mint]

    # -- orders ---------------------------------------------------------
    def order(self, orders, side, mint, amount):
        self.counter += 1
        cid = f"o{self.counter}"
        key = "quote_lamports" if side == "buy" else "token_amount"
        orders.append({"side": side, "client_id": cid, "mint": mint,
                       key: str(int(amount)), "max_slippage_bps": SLIPPAGE_BPS})
        self.pending[cid] = (side, mint)

    def pending_mints(self, side):
        return {m for s, m in self.pending.values() if s == side}

    def decide(self, slot, touched):
        orders = []
        pend_buy = self.pending_mints("buy")
        pend_sell = self.pending_mints("sell")

        # exits first, sorted for determinism
        for mint in sorted(self.pos):
            if len(orders) >= MAX_ORDERS or mint in pend_sell:
                continue
            c = self.coins.get(mint)
            pp = self.pos[mint]
            if c is None or not c.price or pp["tokens"] <= 0:
                continue
            pp["peak"] = max(pp["peak"], c.price)
            avg = pp["cost"] / pp["tokens"] if pp["cost"] else c.price
            ret = c.price / avg - 1 if avg else 0.0
            age = slot - pp["entry_slot"]
            if pp["probe"]:
                sell = (ret >= PROBE_TP or ret <= -PROBE_SL
                        or age >= PROBE_HOLD or c.complete)
            else:
                sell = (c.complete
                        or ret <= -STOP_LOSS
                        or ret >= TAKE_PROFIT
                        or (pp["peak"] / avg - 1 >= TRAIL_ARM
                            and c.price <= pp["peak"] * (1 - TRAIL))
                        or age >= MAX_HOLD
                        or (c.creator_sold and age > 6)
                        or (age >= 60 and slot - c.last_trade >= 45))
            if sell:
                self.order(orders, "sell", mint, pp["tokens"])
                pend_sell.add(mint)

        # one pyramid add on strength
        for mint in sorted(self.pos):
            if len(orders) >= MAX_ORDERS:
                break
            if mint in pend_buy or mint in pend_sell:
                continue
            c = self.coins.get(mint)
            pp = self.pos[mint]
            if c is None or not c.price or pp["probe"] or pp["adds"] >= 1:
                continue
            avg = pp["cost"] / pp["tokens"] if pp["tokens"] and pp["cost"] else c.price
            if c.price / avg - 1 >= ADD_TRIGGER and c.real >= 4 * SOL:
                amt = int(min(STAKE * 1.2, c.real // 100 * 0.95))
                if amt >= 10_000_000 and self.cash > amt:
                    self.order(orders, "buy", mint, amt)
                    pend_buy.add(mint)
                    pp["adds"] += 1

        # main entries, in event order
        seen = set()
        for mint in touched:
            if len(orders) >= MAX_ORDERS or len(self.pos) + len(pend_buy) >= MAX_OPEN:
                break
            if mint in seen or mint in self.pos or mint in pend_buy or mint in self.traded:
                continue
            seen.add(mint)
            c = self.coins[mint]
            if c.complete or not c.price or not c.price0 or not c.peak:
                continue
            age = slot - c.created
            if not (AGE_LO <= age <= AGE_HI):
                continue
            if c.peak / c.price0 - 1 < PEAK_GAIN_MIN:
                continue
            from_peak = c.price / c.peak - 1
            if not (-PB_HI <= from_peak <= -PB_LO):
                continue
            if c.real < MIN_REAL or len(c.buyers) < MIN_BUYERS or c.creator_sold:
                continue
            rb = sum(a for s, b, a in c.recent if b and s >= slot - 30)
            rs = sum(a for s, b, a in c.recent if not b and s >= slot - 30)
            if rb <= rs * FLOW_RATIO or rb < MIN_FLOW:
                continue
            amt = int(min(STAKE, c.real // 100 * 0.95))
            if amt < 10_000_000 or self.cash < amt:
                continue
            self.order(orders, "buy", mint, amt)
            pend_buy.add(mint)

        # pace probes toward the round-trip guardrail
        if self.first_slot is not None:
            elapsed = slot - self.first_slot
            required = min(PACE_TARGET,
                           int(PACE_TARGET * elapsed / PACE_WINDOW)
                           + (2 if elapsed > 6000 else 0))
            have = (len([m for m, a in self.buy_lamports.items() if a >= 10_000_000])
                    + len(pend_buy))
            nprobe = (len([m for m in self.pos if self.pos[m]["probe"]])
                      + len(pend_buy & self.probe_mints))
            if have < required and nprobe < 2:
                seen = set()
                for mint in touched:
                    if (len(orders) >= MAX_ORDERS or have >= required
                            or len(self.pos) + len(pend_buy) >= MAX_OPEN):
                        break
                    if (mint in seen or mint in self.pos or mint in pend_buy
                            or mint in self.traded):
                        continue
                    seen.add(mint)
                    c = self.coins[mint]
                    if c.complete or not c.price or not c.price0:
                        continue
                    if slot - c.created > 15:
                        continue
                    gain = c.price / c.price0 - 1
                    if not (0.05 <= gain <= 1.5):
                        continue
                    if len(c.first_buyers - {c.creator}) < 2:
                        continue
                    amt = int(min(PROBE_STAKE, c.real // 100 * 0.95))
                    if amt < 12_000_000 or self.cash < amt:
                        continue
                    self.order(orders, "buy", mint, amt)
                    pend_buy.add(mint)
                    self.probe_mints.add(mint)
                    have += 1
        return orders

    def on_batch(self, msg):
        slot = int(msg.get("slot") or 0)
        if self.first_slot is None:
            self.first_slot = slot
        for f in msg.get("fills") or []:
            self.on_fill(f)
        touched = []
        for e in msg.get("events") or []:
            self.on_event(e, int(e.get("slot") or slot), touched)
        for mk in msg.get("marks") or []:
            c = self.coin(mk["mint"], slot)
            vq = int(mk.get("virtual_quote_reserves") or 0)
            vt = int(mk.get("virtual_token_reserves") or 0)
            if vt > 0 and vq > 0:
                c.price = vq / vt
                c.peak = max(c.peak, c.price)
            c.real = int(mk.get("real_quote_reserves") or c.real)
        self.reconcile(msg.get("account"), slot)
        orders = self.decide(slot, touched)
        return {"type": "reply", "seq": msg.get("seq"), "orders": orders}


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("type")
        if kind == "batch":
            reply = bot.on_batch(msg)
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break
        # hello needs no reply


if __name__ == "__main__":
    main()
