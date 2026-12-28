#!/usr/bin/env python3
"""Tidefall Perps — low-leverage crypto perpetuals bot for predicted.gg.

Runs one pass per invocation (cron-friendly, market is 24/7):
  python3 bot.py --session    one trading pass toward target positions
  python3 bot.py --flatten    close every open perp position (sliced)
  python3 bot.py --dry-run    print signals/targets, place no orders
  python3 bot.py --status     print account + positions only

Strategy (built for MPPM gamma=10, which punishes variance hard):
- BTC/ETH/SOL perpetuals only (<BASE>-PERP.HYPERLIQUID, asset_class crypto).
- Direction from Hyperliquid 1h candles: trade only when the 6h and 24h
  returns agree in sign and |24h return| > 0.3%; otherwise target flat.
- Target notional per symbol is 2-5% of equity (scaled by |24h move|),
  gross exposure capped at 15% of equity, so leverage stays <= 0.15x and
  liquidation is effectively unreachable.
- Moves toward target in 1.25%-of-equity slices (max 4 per symbol per
  pass), every order tagged mf1.<commit8>.<n> with commit8 read live
  from this repo's git HEAD.
- Stop: a position 6% adverse from its average cost is flattened.

API key is read from ~/.predicted/perps-agent.json (never committed).
Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY_FILE = Path.home() / ".predicted" / "perps-agent.json"
SEQ_FILE = Path.home() / ".predicted" / "perps-seq.json"
SYMBOLS = ["BTC-PERP.HYPERLIQUID", "ETH-PERP.HYPERLIQUID", "SOL-PERP.HYPERLIQUID"]
MAX_FRAC_PER_SYMBOL = 0.05
MIN_FRAC_PER_SYMBOL = 0.02
MAX_GROSS_FRAC = 0.15
SLICE_FRAC = 0.0125
MAX_SLICES = 4
DEADBAND_FRAC = 0.006
STOP_ADVERSE = 0.06
MIN_MOMENTUM = 0.003
UA = "tidefall-perps/1.0"


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def load_key() -> str:
    return json.loads(KEY_FILE.read_text())["api_key"]


def api(path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        API + path,
        data=data,
        headers={
            "Authorization": "Bearer " + load_key(),
            "Content-Type": "application/json",
            "User-Agent": UA,
        },
        method="POST" if payload is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{path} HTTP {exc.code}: {exc.read().decode()[:300]}") from exc


def commit8() -> str:
    env = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if len(env) == 8:
        return env
    repo = Path(__file__).resolve().parent
    out = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, timeout=10,
    )
    sha = out.stdout.strip().lower()
    if len(sha) < 8:
        raise RuntimeError("cannot read git HEAD for order tag")
    return sha[:8]


def next_seq() -> int:
    seq = 0
    if SEQ_FILE.exists():
        try:
            seq = int(json.loads(SEQ_FILE.read_text()).get("seq", 0))
        except (ValueError, TypeError):
            seq = 0
    seq += 1
    SEQ_FILE.write_text(json.dumps({"seq": seq}))
    return seq


def hyperliquid_closes(coin: str, hours: int = 30) -> list[float]:
    now_ms = int(time.time() * 1000)
    body = json.dumps({
        "type": "candleSnapshot",
        "req": {
            "coin": coin,
            "interval": "1h",
            "startTime": now_ms - hours * 3600 * 1000,
            "endTime": now_ms,
        },
    }).encode()
    req = urllib.request.Request(
        "https://api.hyperliquid.xyz/info",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": UA},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        candles = json.load(resp)
    return [float(c["c"]) for c in candles if float(c.get("c") or 0) > 0]


def signal(closes: list[float]) -> tuple[int, float, float]:
    """Return (direction -1/0/+1, ret6h, ret24h)."""
    if len(closes) < 25:
        return 0, 0.0, 0.0
    ret6 = closes[-1] / closes[-7] - 1.0
    ret24 = closes[-1] / closes[-25] - 1.0
    if abs(ret24) <= MIN_MOMENTUM or (ret6 > 0) != (ret24 > 0):
        return 0, ret6, ret24
    return (1 if ret24 > 0 else -1), ret6, ret24


def target_frac(direction: int, ret24: float) -> float:
    if direction == 0:
        return 0.0
    frac = MIN_FRAC_PER_SYMBOL + abs(ret24) * 0.5
    return direction * min(MAX_FRAC_PER_SYMBOL, frac)


QTY_STEP = {"BTC": (1e-5, 5), "ETH": (1e-4, 4), "SOL": (1e-2, 2)}


def floor_qty(symbol: str, qty: float) -> str:
    coin = symbol.split("-PERP.")[0]
    step, decimals = QTY_STEP.get(coin, (1e-6, 6))
    return f"{math.floor(qty / step + 1e-9) * step:.{decimals}f}"


def place(symbol: str, side: str, notional: float | None, qty: str | None,
          tag: str, dry: bool) -> bool:
    order: dict = {
        "client_order_id": f"mf1.{tag}.{next_seq()}",
        "symbol": symbol,
        "asset_class": "crypto",
        "side": side,
        "type": "market",
        "time_in_force": "gtc",
    }
    if qty is not None:
        order["qty"] = qty
        size = f"qty {qty}"
    else:
        order["notional"] = f"{notional:.2f}"
        size = f"${notional:.2f}"
    if dry:
        log(f"DRY {side} {size} {symbol} id={order['client_order_id']}")
        return True
    try:
        accepted = api("/v1/orders", order)
    except RuntimeError as exc:
        log(f"REFUSED {side} {size} {symbol}: {exc}")
        return False
    receipt = accepted.get("receipt") or {}
    status = (accepted.get("order") or {}).get("status", "accepted")
    log(f"{side} {size} {symbol} id={order['client_order_id']} "
        f"order={receipt.get('order_id')} status={status}")
    return True


def positions() -> dict[str, dict]:
    items = api("/v1/positions").get("items", [])
    return {str(p["symbol"]): p for p in items}


def run_pass(dry: bool, flatten: bool) -> int:
    account = api("/v1/account")
    equity = float(account["equity"])
    if not math.isfinite(equity) or equity <= 0:
        raise RuntimeError("account equity unavailable or non-positive")
    # Kill switch: down 10% from starting cash -> flatten only, never add.
    starting = float(account.get("starting_cash") or equity)
    if equity < 0.90 * starting and not flatten:
        log(f"KILL SWITCH equity ${equity:,.2f} < 90% of start ${starting:,.2f}; flattening")
        flatten = True
    pos = positions()
    tag = commit8()
    log(f"equity ${equity:,.2f} cash ${float(account['cash']):,.2f} "
        f"tag mf1.{tag}.<n> positions={len(pos)}")
    gross_target = 0.0
    for symbol in SYMBOLS:
        coin = symbol.split("-PERP.")[0]
        try:
            closes = hyperliquid_closes(coin)
        except Exception as exc:  # price source down: hold, never guess
            log(f"{symbol} price source failed, holding: {exc}")
            continue
        if not closes:
            log(f"{symbol} no candles, holding")
            continue
        price = closes[-1]
        direction, ret6, ret24 = signal(closes)
        p = pos.get(symbol)
        qty = float(p["qty"]) if p else 0.0
        avg_cost = float(p["avg_cost"]) if p and p.get("avg_cost") else 0.0
        current = qty * price
        frac = 0.0 if flatten else target_frac(direction, ret24)
        # Stop-loss: 6% adverse from average cost flattens the symbol.
        if qty != 0 and avg_cost > 0:
            adverse = (avg_cost - price) / avg_cost if qty > 0 else (price - avg_cost) / avg_cost
            if adverse >= STOP_ADVERSE:
                log(f"{symbol} STOP adverse {adverse:.1%} from avg {avg_cost:,.2f}")
                frac = 0.0
        # Gross cap across symbols.
        room = max(0.0, MAX_GROSS_FRAC - gross_target)
        if abs(frac) > room:
            frac = math.copysign(room, frac)
        gross_target += abs(frac)
        target = frac * equity
        delta = target - current
        log(f"{symbol} px {price:,.2f} ret6 {ret6:+.2%} ret24 {ret24:+.2%} "
            f"dir {direction:+d} cur ${current:,.0f} target ${target:,.0f} delta ${delta:,.0f}")
        if abs(delta) < DEADBAND_FRAC * equity and not (flatten and qty != 0):
            continue
        slices = MAX_SLICES
        remaining = delta
        while slices > 0 and abs(remaining) >= DEADBAND_FRAC * equity:
            step = math.copysign(min(abs(remaining), SLICE_FRAC * equity), remaining)
            side = "buy" if step > 0 else "sell"
            # Closing/reducing uses qty so we never overshoot flat.
            reducing = (qty > 0 and step < 0) or (qty < 0 and step > 0)
            if reducing:
                close_qty = min(abs(qty), abs(step) / price)
                if flatten and slices == 1:
                    close_qty = abs(qty)
                ok = place(symbol, side, None, floor_qty(symbol, close_qty), tag, dry)
                qty -= math.copysign(close_qty, qty)
            else:
                ok = place(symbol, side, abs(step), None, tag, dry)
                qty += step / price
            if not ok:
                break
            remaining -= step
            slices -= 1
            if not dry:
                time.sleep(1)
    end = api("/v1/account")
    log(f"done equity ${float(end['equity']):,.2f} "
        f"realized ${float(end.get('realized_pnl') or 0):,.2f} "
        f"unrealized ${float(end.get('unrealized_pnl') or 0):,.2f} "
        f"funding ${float(end.get('funding_total') or 0):,.2f}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--session", action="store_true", help="one trading pass")
    ap.add_argument("--flatten", action="store_true", help="close all positions")
    ap.add_argument("--dry-run", action="store_true", help="no orders placed")
    ap.add_argument("--status", action="store_true", help="account + positions")
    args = ap.parse_args()
    if args.status:
        log(json.dumps(api("/v1/account"), indent=2))
        log(json.dumps(api("/v1/positions"), indent=2))
        return 0
    return run_pass(dry=args.dry_run, flatten=args.flatten)


if __name__ == "__main__":
    sys.exit(main())
