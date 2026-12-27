"""Weakest-first hysteresis dip rotation for hourly Solana DEX bars (e2v rebuild).

Idea, in one breath: in a seven-asset hourly universe the asset that has
fallen hardest over the last day is usually the one whose forced sellers are
closest to done, so this bot buys weakness instead of chasing strength -- but
only deep weakness, and only in weakest-first order.  Every bar each symbol is
scored by its trailing 24-hour close-to-close return and ranked ascending.
A symbol becomes buyable only when that score is at or below -5.2%, a level
chosen because shallower dips in the development window kept sliding while
deeper ones mean-reverted hard enough to pay the 10 bps fee plus 5 bps
slippage on both sides.  At most five positions are held, each sized at
24.9% of equity (just under the 25% weight cap), filled weakest first so
scarce cash always goes to the most stretched name.

Hysteresis is the churn killer.  Entry demands -5.2% but exit demands the
24-hour score recover above +1.0%, so a position is not flipped by noise
around a single threshold; the wide dead band between the two levels is
where the bounce is harvested.  Two auxiliary exits guard the harvest: a
2.5% trailing stop from the best close seen since entry, armed only while
the trade is in profit, locks in a fading bounce; and a rotation rule sells
a holding when an unheld symbol is at least 2.0 points weaker and itself
below the entry line, recycling capital into the fresher dislocation.
A three-bar minimum hold keeps every exit from firing on the entry bar's
own echo, since orders decided on bar k fill at bar k+1's open.

Risk rails sit outside the signal.  If equity ever falls 18% from its peak
the bot liquidates everything and stops entering, keeping it well inside
the 25% drawdown guardrail.  If deep dips never come and fewer than four
buys have been sent by bar 60 (bar 100), the entry line relaxes to -3.5%
(-2.0%) so the eight-trade minimum stays reachable in a quiet window.
Everything is deterministic: fixed thresholds, symbol-name tie breaks, no
clock, no randomness, standard library only, speaking the
agent-fun/bars-replay/v1 JSON-lines protocol directly.
"""

import json
import sys

LOOKBACK = 24            # bars in the weakness score (24h)
MAX_POSITIONS = 5        # weakest-first slots
ENTER = -0.052           # buy only at or below -5.2% over 24h
EXIT = 0.010             # sell once the 24h score recovers above +1.0%
TRAIL = 0.025            # 2.5% trailing stop from best close, profit only
SWAP_GAP = 0.020         # rotate into a name 2.0 points weaker
MIN_HOLD = 3             # bars before any exit may fire
WEIGHT = 2490            # target weight in bps of equity (cap is 2500)
MAX_SLIPPAGE_BPS = 1000  # generous bound; modelled impact is tiny at this size
MIN_NOTIONAL = 1_000_000  # quote units ($1 at 6 decimals)
DD_HALT = 0.82           # liquidate and halt below 82% of peak equity


class Bot:
    def __init__(self, hello):
        self.warmup = int(hello.get("warmup_bars", 0))
        self.quote_scale = int(hello["capital"]["quote_scale"])
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.closes = {s: [] for s in self.symbols}
        self.meta = {}       # symbol -> [entry_seq, entry_price, peak_close]
        self.buys_sent = 0
        self.peak_equity = 0
        self.halted = False
        self.counter = 0

    def _cid(self):
        self.counter += 1
        return "o%d" % self.counter

    def _value(self, symbol, qty, price):
        s = self.symbols[symbol]
        return qty * price * 10 ** self.quote_scale // 10 ** (
            int(s["qty_scale"]) + int(s["price_scale"]))

    def _score(self, symbol):
        hist = self.closes[symbol]
        if len(hist) <= LOOKBACK:
            return None
        return hist[-1] / hist[-1 - LOOKBACK] - 1.0

    def on_batch(self, batch):
        seq = int(batch["seq"])
        for bar in batch["bars"]:
            sym = bar["symbol"]
            if sym in self.closes:
                self.closes[sym].append(int(bar["c"]))
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        positions = {p["symbol"]: int(p["qty"]) for p in account["positions"]}
        self.peak_equity = max(self.peak_equity, equity)

        # Track entry metadata for positions as they appear / disappear.
        for sym in list(self.meta):
            if sym not in positions:
                del self.meta[sym]
        for sym in positions:
            close = self.closes[sym][-1] if self.closes[sym] else 0
            if sym not in self.meta:
                self.meta[sym] = [seq, close, close]
            elif close > self.meta[sym][2]:
                self.meta[sym][2] = close

        if seq < self.warmup:
            return []

        scores = {s: self._score(s) for s in self.symbols}
        ranked = sorted(
            (s for s in self.symbols if scores[s] is not None),
            key=lambda s: (scores[s], s))

        orders = []
        selling = set()

        if not self.halted and self.peak_equity and equity < DD_HALT * self.peak_equity:
            self.halted = True
        if self.halted:
            for sym in sorted(positions):
                orders.append({"side": "sell", "client_id": self._cid(),
                               "symbol": sym, "qty": str(positions[sym]),
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
            return orders

        # Entry line relaxes late if deep dips never offered enough trades.
        enter = ENTER
        if self.buys_sent < 4 and seq >= 100:
            enter = -0.020
        elif self.buys_sent < 4 and seq >= 60:
            enter = -0.035

        unheld = [s for s in ranked if s not in positions]
        for sym in sorted(positions):
            if scores[sym] is None or not self.closes[sym]:
                continue
            entry_seq, entry_px, peak_px = self.meta[sym]
            held = seq - entry_seq
            close = self.closes[sym][-1]
            out = False
            if held >= MIN_HOLD and scores[sym] > EXIT:
                out = True
            if (held >= MIN_HOLD and entry_px and close > entry_px
                    and peak_px and close < peak_px * (1.0 - TRAIL)):
                out = True
            if held >= MIN_HOLD and unheld:
                cand = unheld[0]
                if scores[cand] <= enter and scores[cand] < scores[sym] - SWAP_GAP:
                    out = True
            if out:
                selling.add(sym)
                orders.append({"side": "sell", "client_id": self._cid(),
                               "symbol": sym, "qty": str(positions[sym]),
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})

        slots = MAX_POSITIONS - (len(positions) - len(selling))
        budget = cash  # same-bar sell proceeds never fund buys
        for sym in ranked[:MAX_POSITIONS]:
            if slots <= 0:
                break
            if sym in positions or scores[sym] > enter:
                continue
            room = WEIGHT * equity // 10000
            amount = min(room, budget)
            if amount < MIN_NOTIONAL:
                break
            budget -= amount
            slots -= 1
            self.buys_sent += 1
            # Approximate the fill (next open plus modelled slippage) for
            # exit bookkeeping; the peak tracker starts at that estimate so
            # the trailing stop measures from a realistic entry, not the
            # decision bar's close.
            close = self.closes[sym][-1]
            est_fill = close * 1.0005
            self.meta[sym] = [seq + 1, est_fill, est_fill]
            orders.append({"side": "buy", "client_id": self._cid(),
                           "symbol": sym,
                           "notional_quote_units": str(amount),
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        return orders


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg)
            out.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
