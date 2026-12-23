"""Arus Tenang Capital — live crypto spot bot for predicted-crypto-race-01.

Strategy in one paragraph: every tick the bot reads 15-minute candles for a
fixed basket of liquid crypto pairs from a public exchange feed, scores each
pair by a blend of its 1-hour and 4-hour momentum, and holds only the
strongest positive names. Position size is deliberately boring: total
exposure is capped at a fraction of equity, each name is capped again, and
the bot rebalances only when a position drifts far from its target, so fees
and variance stay small against the MPPM(gamma=10) objective. A drawdown
guard flattens everything if equity falls too far from its observed peak.

The bot runs on the entrant's own machine against https://api.predicted.gg.
It never contains a key: CT_API_KEY and RACE_COMMIT8 come from the
environment, and every race order is tagged mf1.<commit8>.<n> with a
monotonic counter persisted in a local state file outside the repository.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
FEED_BASE = "https://api.exchange.coinbase.com"
BASKET = [
    "BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "DOGE-USD",
    "LINK-USD", "AVAX-USD", "SUI-USD", "HYPE-USD", "ZEC-USD",
]
# Sizing: steady beats heroic under gamma=10. At most 70% of equity is ever
# deployed, at most 24% in one name, and only the top 4 positive-momentum
# names are held at once.
MAX_EXPOSURE_FRAC = float(os.environ.get("MAX_EXPOSURE_FRAC", "0.70"))
MAX_NAME_FRAC = float(os.environ.get("MAX_NAME_FRAC", "0.24"))
TOP_N = int(os.environ.get("TOP_N", "4"))
REBALANCE_BAND_FRAC = 0.012          # ignore drift under 1.2% of equity
MIN_TRADE_USD = 250.0                # never send dust orders
DRAWDOWN_STOP_FRAC = 0.012           # flatten if equity drops 1.2% from peak
POLL_SEC = int(os.environ.get("POLL_INTERVAL_SEC", "180"))
# Optional hard stop: after this UTC instant the bot only flattens, so a
# position is never left to be marked stale at the deadline lock.
FLATTEN_AFTER_UTC = os.environ.get("FLATTEN_AFTER_UTC", "")
STATE_PATH = Path(os.environ.get("BOT_STATE_PATH", "bot_state.json"))


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def http_json(method: str, url: str, api_key: str = "", payload: dict | None = None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {method} {url}: {body[:300]}") from exc


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {"seq": 0, "peak_equity": 0.0, "fills_seen": 0}


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def candle_closes(symbol: str) -> list[float]:
    """15-minute closes, oldest first, from the public Coinbase feed."""
    url = f"{FEED_BASE}/products/{symbol}/candles?granularity=900"
    rows = http_json("GET", url)
    if not isinstance(rows, list) or len(rows) < 18:
        return []
    rows = sorted(rows, key=lambda row: row[0])
    return [float(row[4]) for row in rows]


def momentum_score(closes: list[float]) -> float:
    """Blend of 1h and 4h returns; positive means the trend is up."""
    if len(closes) < 18 or closes[-1] <= 0:
        return -999.0
    one_hour = closes[-1] / closes[-5] - 1.0
    four_hour = closes[-1] / closes[-17] - 1.0
    return 0.65 * one_hour + 0.35 * four_hour


def place_order(api_key: str, commit8: str, state: dict, order: dict) -> dict:
    state["seq"] = int(state.get("seq", 0)) + 1
    order = dict(order)
    order["client_order_id"] = f"mf1.{commit8}.{state['seq']}"
    order["asset_class"] = "crypto"
    order["time_in_force"] = "gtc"
    save_state(state)  # persist the counter before sending, never reuse a tag
    accepted = http_json("POST", f"{API_BASE}/v1/orders", api_key, order)
    status = (accepted.get("order") or {}).get("status", "accepted")
    log(f"{order['side']} {order['symbol']} tag={order['client_order_id']} status={status}")
    return accepted


def current_positions(api_key: str) -> dict[str, dict]:
    doc = http_json("GET", f"{API_BASE}/v1/positions", api_key)
    positions: dict[str, dict] = {}
    for item in doc.get("items", []):
        qty = float(item.get("qty") or 0.0)
        if qty != 0.0:
            positions[str(item["symbol"])] = {
                "qty": qty,
                "qty_text": str(item.get("qty")),
                "mark": float(item["mark_price"]) if item.get("mark_price") else None,
            }
    return positions


def flatten(api_key: str, commit8: str, state: dict, positions: dict[str, dict]) -> None:
    for symbol, pos in sorted(positions.items()):
        if pos["qty"] > 0:
            place_order(api_key, commit8, state, {
                "symbol": symbol, "side": "sell", "type": "market",
                "qty": pos["qty_text"],
            })


def tick(api_key: str, commit8: str, state: dict) -> None:
    account = http_json("GET", f"{API_BASE}/v1/account", api_key)
    equity = float(account.get("equity") or 0.0)
    if not math.isfinite(equity) or equity <= 0:
        raise RuntimeError("equity unavailable")
    state["peak_equity"] = max(float(state.get("peak_equity", 0.0)), equity)
    positions = current_positions(api_key)
    log(f"equity={equity:.2f} cash={account.get('cash')} positions={len(positions)}")
    if FLATTEN_AFTER_UTC and datetime.now(timezone.utc).isoformat() >= FLATTEN_AFTER_UTC:
        if positions:
            log("past FLATTEN_AFTER_UTC; flattening")
            flatten(api_key, commit8, state, positions)
            save_state(state)
        return

    peak = float(state["peak_equity"])
    if peak > 0 and equity < peak * (1.0 - DRAWDOWN_STOP_FRAC) and positions:
        log(f"drawdown guard: equity {equity:.2f} vs peak {peak:.2f}; flattening")
        flatten(api_key, commit8, state, positions)
        save_state(state)
        return

    scored: list[tuple[float, str, float]] = []
    for symbol in BASKET:
        try:
            closes = candle_closes(symbol)
        except Exception as exc:  # one bad feed must not stop the tick
            log(f"feed error {symbol}: {exc}")
            continue
        if closes:
            scored.append((momentum_score(closes), symbol, closes[-1]))
    scored.sort(reverse=True)
    log("momentum " + " ".join(f"{s}:{score*100:+.2f}%" for score, s, _ in scored))

    # A score under +0.05% is feed noise, not a trend; staying in cash beats
    # paying the spread to chase it, and cash scores exactly par.
    winners = [(score, symbol, price) for score, symbol, price in scored if score > 0.0005][:TOP_N]
    targets: dict[str, float] = {}
    if winners:
        weight_sum = sum(score for score, _, _ in winners)
        for score, symbol, _price in winners:
            share = MAX_EXPOSURE_FRAC * (score / weight_sum)
            targets[symbol] = equity * min(share, MAX_NAME_FRAC)
    price_of = {symbol: price for _, symbol, price in scored}

    # Sell first: names that fell out of the winner set, then trims.
    for symbol, pos in sorted(positions.items()):
        price = pos["mark"] or price_of.get(symbol)
        if not price:
            continue
        held_value = pos["qty"] * price
        target = targets.get(symbol, 0.0)
        excess = held_value - target
        if excess > max(MIN_TRADE_USD, equity * REBALANCE_BAND_FRAC):
            sell_qty = pos["qty"] if target <= 0 else min(pos["qty"], excess / price)
            qty_text = pos["qty_text"] if target <= 0 else f"{sell_qty:.8f}".rstrip("0").rstrip(".")
            place_order(api_key, commit8, state, {
                "symbol": symbol, "side": "sell", "type": "market", "qty": qty_text,
            })

    # Then buy up to target in the winning names, in tranches so the race
    # tape shows steady participation instead of one lump.
    positions = current_positions(api_key)
    for _score, symbol, price in winners:
        pos = positions.get(symbol)
        held_value = (pos["qty"] * (pos["mark"] or price)) if pos else 0.0
        deficit = targets[symbol] - held_value
        if deficit > max(MIN_TRADE_USD, equity * REBALANCE_BAND_FRAC):
            tranche = deficit if held_value > 0 else deficit / 2.0
            place_order(api_key, commit8, state, {
                "symbol": symbol, "side": "buy", "type": "market",
                "notional": f"{tranche:.2f}",
            })
    save_state(state)


def main() -> int:
    api_key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not api_key:
        print("CT_API_KEY is required (never commit it)", file=sys.stderr)
        return 2
    if len(commit8) != 8 or any(c not in "0123456789abcdef" for c in commit8):
        print("RACE_COMMIT8 must be the first 8 hex chars of the submitted commit", file=sys.stderr)
        return 2
    state = load_state()
    once = os.environ.get("ONCE", "") == "1" or "--once" in sys.argv
    flatten_now = "--flatten" in sys.argv
    log(f"Arus Tenang bot start commit8={commit8} exposure<={MAX_EXPOSURE_FRAC} top={TOP_N}")
    while True:
        try:
            if flatten_now:
                flatten(api_key, commit8, state, current_positions(api_key))
                save_state(state)
                return 0
            tick(api_key, commit8, state)
        except Exception as exc:
            log(f"tick error: {exc}")
        if once:
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
