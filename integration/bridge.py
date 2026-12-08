"""The per-bar decision path, kept free of engine imports so it can be tested and replayed.

The LEAN algorithm (algo/main.py) and the reference replay (tools/replay.py) both call
Bridge.on_bar. The only thing each side adds is where prices come from and who fills orders.
"""
from __future__ import annotations

from existing_system import risk, strategy

from .ledger import Ledger, num


class Bridge:
    def __init__(self, ledger: Ledger, starting_cash: float):
        self.ledger = ledger
        self.model = strategy.Crossover()
        self.peak_equity = float(starting_cash)
        self.bars = 0

    def on_bar(self, ts: str, price: float, equity: float, cash: float, position: int) -> int:
        """Record the bar, the signal and the risk verdict. Returns the quantity to order (0 for none)."""
        self.bars += 1
        self.peak_equity = max(self.peak_equity, equity)
        self.ledger.append(ts, "equity", {"equity": num(equity), "cash": num(cash), "position": position})
        target = self.model.update(price)
        if target is None:
            return 0
        wanted = strategy.wanted_qty(target, equity, price, position)
        self.ledger.append(ts, "signal", {
            "close": num(price), "target_fraction": num(target), "position": position, "wanted_qty": wanted,
        })
        if wanted == 0:
            return 0
        verdict = risk.check(wanted, price, position, equity, self.peak_equity)
        self.ledger.append(ts, "risk", {
            "wanted_qty": wanted, "approved_qty": verdict.approved_qty, "rule": verdict.rule,
            "equity": num(equity), "peak_equity": num(self.peak_equity),
        })
        return verdict.approved_qty

    def on_fill(self, ts: str, order_id: int, symbol: str, status: str, quantity: float, price: float, fee: float) -> None:
        self.ledger.append(ts, "order", {
            "order_id": order_id, "symbol": symbol, "status": status,
            "fill_quantity": num(quantity), "fill_price": num(price), "fee": num(fee),
        })
