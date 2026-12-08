"""Stand-in for existing risk-management rules. Pure Python, no engine imports.

Frozen in the same way as strategy.py.
"""
from dataclasses import dataclass

MAX_ORDER_QTY = 400             # largest single order, in units
MAX_POSITION_FRACTION = 0.5     # largest position as a share of equity
MAX_DRAWDOWN = 0.10             # stop opening or adding once equity is this far below its peak


@dataclass(frozen=True)
class Verdict:
    approved_qty: int
    rule: str           # "ok", or the rule that changed or blocked the order


def check(order_qty: int, price: float, position_qty: int, equity: float, peak_equity: float) -> Verdict:
    """Decide how much of a proposed order may go ahead. Sells that reduce a position always pass."""
    if order_qty == 0:
        return Verdict(0, "ok")
    if price <= 0 or equity <= 0:
        return Verdict(0, "bad_inputs")
    reducing = order_qty < 0 and position_qty > 0 and -order_qty <= position_qty
    if reducing:
        return Verdict(order_qty, "ok")
    if peak_equity > 0 and (peak_equity - equity) / peak_equity >= MAX_DRAWDOWN:
        return Verdict(0, "drawdown_halt")
    qty, rule = order_qty, "ok"
    room = int(MAX_POSITION_FRACTION * equity / price) - position_qty
    if qty > room:
        qty, rule = max(room, 0), "position_limit"
    if qty > MAX_ORDER_QTY:
        qty, rule = MAX_ORDER_QTY, "order_size_limit"
    return Verdict(qty, rule)
