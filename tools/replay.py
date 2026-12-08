"""Reference replay: the same decision path as the LEAN run, with the simplest possible
execution model (market orders fill in full at the bar's close, no fees).

It exists so the engine's fills and final equity can be cross-checked against something
that does not use the engine at all.

    python3 -m tools.replay runs/replay/ledger.sqlite
"""
from __future__ import annotations

import hashlib
import sys
from datetime import datetime, timedelta
from pathlib import Path

from existing_system import strategy
from integration.bridge import Bridge
from integration.ledger import Ledger, num

ROOT = Path(__file__).resolve().parent.parent
STARTING_CASH = 100_000


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(ledger_path: str | Path, data_path: str | Path = ROOT / "data" / "SYN.csv") -> Ledger:
    data_path = Path(data_path)
    Path(ledger_path).parent.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(ledger_path)
    bars = [l.split(",") for l in data_path.read_text().splitlines() if l[:1].isdigit()]
    first = datetime.strptime(bars[0][0], "%Y-%m-%d")
    ledger.append(first.strftime("%Y-%m-%dT%H:%M:%S"), "run_start", {
        "cash": num(STARTING_CASH), "data_sha256": _sha(data_path),
        "strategy_sha256": _sha(ROOT / "existing_system" / "strategy.py"),
        "risk_sha256": _sha(ROOT / "existing_system" / "risk.py"),
        "fast": strategy.FAST, "slow": strategy.SLOW,
    })
    bridge = Bridge(ledger, STARTING_CASH)
    cash, position, order_id, ts, price = float(STARTING_CASH), 0, 0, "", 0.0
    for day, _open, _high, _low, close, _volume in bars:
        # a daily bar is known at the end of its day, which is when the engine delivers it
        ts = (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
        price = float(close)
        qty = bridge.on_bar(ts, price, cash + position * price, cash, position)
        if qty:
            order_id += 1
            cash -= qty * price
            position += qty
            bridge.on_fill(ts, order_id, "SYN", "Filled", qty, price, 0.0)
    ledger.append(ts, "run_end", {"bars": bridge.bars, "equity": num(cash + position * price), "position": position})
    ledger.commit()
    return ledger


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "runs" / "replay" / "ledger.sqlite")
    if Path(out).exists():
        sys.exit(f"{out} already exists; each run writes a new ledger")
    print(f"replay head {replay(out).head}")
