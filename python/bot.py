"""Archipelago Dip Buyer: a low-variance mean-reversion bot for predicted.gg.

Runs one step per invocation (cron every 10 minutes) against the live
paper crypto markets. The race is scored by MPPM(gamma=10), which punishes
variance hard, so this bot keeps gross exposure near 4.5% of the $100k
paper account, buys small dips in BTC/ETH/SOL, takes profit on modest
bounces, cuts losers, and rotates one position at a time on a slow clock
so the window clears the 10-fill gate without churning.

Every race order is tagged client_order_id mf1.<commit8>.<n>. The counter
is persisted before an order is sent; on a timeout the bot asks the venue
whether that exact client_order_id landed before it ever retries, so a
slow server can never cause a double order.

Environment:
  CT_API_KEY    predicted.gg agent API key (never committed)
  RACE_COMMIT8  first 8 hex chars of the submitted commit
  STATE_PATH    where the JSON state file lives
  ONCE          accepted for compatibility; one step always runs
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("CT_API_URL", "https://api.predicted.gg")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "00000000")
STATE_PATH = os.environ.get("STATE_PATH", os.path.join(os.getcwd(), "bot-state.json"))
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# ETH/SOL first: the venue's BTC-USD order path is intermittently very
# slow, so the calmer names fill first and BTC retries on later steps.
SYMBOLS = ["ETH-USD", "SOL-USD", "BTC-USD"]
NOTIONAL = 1500.0            # per position; ~4.5% gross across three names
# Fixed quantities sized near $1,500 at recent marks. Orders go in as
# limit orders priced far through the book (the venue's market-order
# path times out for minutes; its limit path answers), so they fill
# at the touch like market orders while staying bounded.
QTY = {"ETH-USD": 1.0, "SOL-USD": 25.0, "BTC-USD": 0.03}
BUY_LIMIT = {"ETH-USD": "10000", "SOL-USD": "1000", "BTC-USD": "250000"}
SELL_LIMIT = "1"
TAKE_PROFIT = 0.008          # sell a position up 0.8% from its average cost
STOP_LOSS = -0.015           # cut a position down 1.5%
REBUY_BAND = 1.004           # rebuy only near/below the price we sold at
ROTATE_AFTER_S = 110 * 60    # slow rotation clock for the fill gate
REBUY_WAIT_S = 50 * 60       # minimum pause between a sale and its rebuy
RACE_END = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
FLATTEN_BEFORE_S = 90 * 60   # de-risk into the close of the second split


def now():
    return datetime.now(timezone.utc)


def log(msg):
    print(f"[{now().isoformat()}] {msg}", flush=True)


def call(method, path, body=None, timeout=90):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + KEY,
                 "Content-Type": "application/json",
                 "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def load_state():
    try:
        with open(STATE_PATH) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"seq": 0, "orders": 0, "sold_at": {}, "sold_price": {},
                "last_rotate": 0, "rotate_idx": 0, "flattened": False,
                "marks": {}}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.replace(tmp, STATE_PATH)


def positions():
    data = call("GET", "/v1/positions")
    items = data.get("items", data) if isinstance(data, dict) else data
    out = {}
    for pos in items or []:
        if pos.get("asset_class") == "crypto" and float(pos.get("qty", 0)) != 0:
            out[pos["symbol"]] = pos
    return out


def order_landed(client_order_id):
    """Ask the venue whether an order with this id exists (timeout check)."""
    q = urllib.parse.urlencode({"client_order_id": client_order_id})
    try:
        data = call("GET", "/v1/orders?" + q, timeout=60)
    except Exception as exc:  # venue unreachable: assume it may have landed
        log(f"verify failed for {client_order_id}: {exc}")
        return None
    items = data.get("items", []) if isinstance(data, dict) else []
    return items[0] if items else False


def place(state, side, symbol, qty=None, notional=None):
    state["seq"] += 1
    cid = f"mf1.{COMMIT8}.{state['seq']}"
    save_state(state)  # persist the counter before sending: no reuse, ever
    body = {"client_order_id": cid, "symbol": symbol,
            "asset_class": "crypto", "side": side, "type": "limit",
            "time_in_force": "day",
            "limit_price": BUY_LIMIT[symbol] if side == "buy" else SELL_LIMIT}
    if qty is not None:
        body["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".")
    if notional is not None:
        body["qty"] = f"{QTY[symbol]:.8f}".rstrip("0").rstrip(".")
    try:
        result = call("POST", "/v1/orders", body, timeout=180)
        order = result.get("order", {})
        state["orders"] += 1
        save_state(state)
        log(f"order {cid} {side} {symbol} status={order.get('status')} "
            f"filled={order.get('filled_qty')} avg={order.get('avg_fill_price')}")
        return order
    except Exception as exc:
        landed = order_landed(cid)
        if landed:
            state["orders"] += 1
            save_state(state)
            log(f"order {cid} {side} {symbol} landed despite error: {exc}")
            return landed
        log(f"order failed {cid} {side} {symbol}: {exc} "
            f"(verified {'not on server' if landed is False else 'unknown'})")
        return None


def mark_of(pos):
    raw = pos.get("mark_price") or pos.get("avg_cost")
    return float(raw) if raw else None


def step():
    if not KEY:
        log("CT_API_KEY missing; refusing to run")
        return 1
    state = load_state()
    remaining = (RACE_END - now()).total_seconds()
    log(f"bot start commit8={COMMIT8} seq={state['seq']} "
        f"orders={state['orders']} remaining_h={remaining / 3600:.2f}")
    if remaining <= 0:
        log("race window over; nothing to do")
        return 0

    account = call("GET", "/v1/account")
    held = positions()
    for symbol, pos in held.items():
        mark = mark_of(pos)
        if mark:
            state["marks"][symbol] = mark
    gross = sum(abs(float(p.get("market_value") or 0)) for p in held.values())
    log(f"equity={account.get('equity')} gross={gross:.2f} "
        f"held={sorted(held)}")

    # De-risk into the deadline: flatten everything once, then stop.
    if remaining <= FLATTEN_BEFORE_S:
        if held and not state["flattened"]:
            for symbol in sorted(held):
                place(state, "sell", symbol, qty=abs(float(held[symbol]["qty"])))
            state["flattened"] = True
            save_state(state)
        log("flatten window; holding cash")
        return 0

    # Exit rules first: take profit on a bounce, cut a real loser.
    for symbol in sorted(held):
        pos = held[symbol]
        mark, cost = mark_of(pos), float(pos.get("avg_cost") or 0)
        if not mark or not cost:
            continue
        change = mark / cost - 1.0
        if change >= TAKE_PROFIT or change <= STOP_LOSS:
            log(f"exit {symbol} change={change:+.4f}")
            if place(state, "sell", symbol, qty=abs(float(pos["qty"]))):
                state["sold_at"][symbol] = time.time()
                state["sold_price"][symbol] = mark
                save_state(state)
            return 0  # one order per step keeps the tape calm

    # Entry / re-entry: fill empty slots with small dip buys. A rebuy waits
    # for the pause and for price to come back near where we sold, unless
    # the slot has been empty so long that coverage matters more.
    for symbol in SYMBOLS:
        if symbol in held:
            continue
        sold_at = state["sold_at"].get(symbol)
        if sold_at and time.time() - sold_at < REBUY_WAIT_S:
            continue
        last_mark = state["marks"].get(symbol)
        sold_price = state["sold_price"].get(symbol)
        waited_long = sold_at and time.time() - sold_at > 4 * 3600
        if (sold_price and last_mark and not waited_long
                and last_mark > sold_price * REBUY_BAND):
            log(f"skip rebuy {symbol}: mark {last_mark} above band")
            continue
        log(f"buy {symbol} notional={NOTIONAL}")
        if place(state, "buy", symbol, notional=NOTIONAL):
            state["sold_at"].pop(symbol, None)
            save_state(state)
        return 0

    # Slow rotation: sell the next held name so the rebuy clock produces
    # steady fills across both splits without overtrading.
    if held and time.time() - state["last_rotate"] >= ROTATE_AFTER_S:
        symbol = SYMBOLS[state["rotate_idx"] % len(SYMBOLS)]
        state["rotate_idx"] += 1
        state["last_rotate"] = time.time()
        save_state(state)
        if symbol in held:
            pos = held[symbol]
            mark = mark_of(pos)
            log(f"rotate sell {symbol} mark={mark}")
            if place(state, "sell", symbol, qty=abs(float(pos["qty"]))):
                state["sold_at"][symbol] = time.time()
                if mark:
                    state["sold_price"][symbol] = mark
                save_state(state)
            return 0

    log("hold; no action this step")
    return 0


if __name__ == "__main__":
    sys.exit(step())
