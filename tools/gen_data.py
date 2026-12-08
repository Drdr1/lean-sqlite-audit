"""Generate the synthetic daily price series. Seeded, so the file is reproducible byte for byte.

    python3 -m tools.gen_data            # rewrites data/SYN.csv
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20270115
START = date(2022, 1, 3)
# (number of trading days, daily drift, daily volatility)
REGIMES = [(120, 0.0012, 0.010), (60, -0.0015, 0.012), (120, 0.0014, 0.010), (45, -0.0090, 0.018), (175, 0.0010, 0.011)]


def rows() -> list[str]:
    rng = random.Random(SEED)
    out, day, close = ["date,open,high,low,close,volume"], START, 100.0
    for days, drift, vol in REGIMES:
        for _ in range(days):
            while day.weekday() >= 5:
                day += timedelta(days=1)
            open_ = close * (1 + rng.gauss(0, vol / 4))
            close = max(1.0, open_ * (1 + rng.gauss(drift, vol)))
            high = max(open_, close) * (1 + abs(rng.gauss(0, vol / 3)))
            low = min(open_, close) * (1 - abs(rng.gauss(0, vol / 3)))
            out.append(f"{day:%Y-%m-%d},{open_:.2f},{high:.2f},{low:.2f},{close:.2f},{rng.randint(50_000, 250_000)}")
            close = round(close, 2)
            day += timedelta(days=1)
    return out


def text() -> str:
    return "\n".join(rows()) + "\n"


if __name__ == "__main__":
    path = Path(__file__).resolve().parent.parent / "data" / "SYN.csv"
    path.write_text(text())
    print(f"wrote {path} ({len(rows()) - 1} bars)")
