"""Stand-in for an existing trading strategy. Pure Python, no engine imports.

In this lab the rule is to integrate around this file without editing it.
tools/verify.py fails if its content changes (see existing_system/CHECKSUMS.sha256).
"""
from collections import deque

FAST = 10
SLOW = 30
TARGET_FRACTION = 0.5       # share of equity to hold when long
REBALANCE_BAND = 0.02       # ignore adjustments worth less than this share of equity


class Crossover:
    """Long when the fast average is above the slow average, flat otherwise."""

    def __init__(self, fast: int = FAST, slow: int = SLOW):
        if not 0 < fast < slow:
            raise ValueError("need 0 < fast < slow")
        self.fast, self.slow = fast, slow
        self._closes: deque[float] = deque(maxlen=slow)

    def update(self, close: float) -> float | None:
        """Feed one close. Returns the target fraction of equity, or None while warming up."""
        self._closes.append(close)
        if len(self._closes) < self.slow:
            return None
        closes = list(self._closes)
        fast_avg = sum(closes[-self.fast:]) / self.fast
        slow_avg = sum(closes) / self.slow
        return TARGET_FRACTION if fast_avg > slow_avg else 0.0


def wanted_qty(target_fraction: float, equity: float, price: float, position: int) -> int:
    """Units to buy (+) or sell (-) to reach the target. Small drifts inside the band are left alone,
    but an exit always closes the whole position."""
    diff = int(target_fraction * equity / price) - position
    if target_fraction == 0.0:
        return -position
    if abs(diff) * price < REBALANCE_BAND * equity:
        return 0
    return diff
