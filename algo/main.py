"""LEAN algorithm: a thin adapter between the engine, the frozen strategy and the ledger.

It contains no trading logic of its own. Each bar it hands the price and the portfolio
state to integration.bridge, which asks existing_system.strategy for a target and
existing_system.risk how much of the order may go ahead, and records every step in the
SQLite ledger. This file only places the approved order and forwards order events.

Environment:
  LAB_DATA    path of the synthetic price CSV          (default: <repo>/data/SYN.csv)
  LAB_LEDGER  path of the SQLite ledger to write       (default: <repo>/runs/local/ledger.sqlite)
  LAB_LABEL   free-text label stored in meta, not hashed
"""
import hashlib
import os
import sys
from pathlib import Path

from AlgorithmImports import *

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from existing_system import strategy                 # noqa: E402
from integration.bridge import Bridge                # noqa: E402
from integration.ledger import Ledger, num           # noqa: E402

DATA_PATH = os.environ.get("LAB_DATA", str(ROOT / "data" / "SYN.csv"))
LEDGER_PATH = os.environ.get("LAB_LEDGER", str(ROOT / "runs" / "local" / "ledger.sqlite"))
STARTING_CASH = 100_000

STATUS_NAMES = {
    OrderStatus.NEW: "New", OrderStatus.SUBMITTED: "Submitted",
    OrderStatus.PARTIALLY_FILLED: "PartiallyFilled", OrderStatus.FILLED: "Filled",
    OrderStatus.CANCELED: "Canceled", OrderStatus.INVALID: "Invalid",
    OrderStatus.CANCEL_PENDING: "CancelPending", OrderStatus.UPDATE_SUBMITTED: "UpdateSubmitted",
}


def sha256_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class SynBar(PythonData):
    """One daily bar from the synthetic CSV: date,open,high,low,close,volume."""

    def get_source(self, config, date, is_live_mode):
        return SubscriptionDataSource(DATA_PATH, SubscriptionTransportMedium.LOCAL_FILE)

    def reader(self, config, line, date, is_live_mode):
        if not line or not line[0].isdigit():
            return None
        parts = line.split(",")
        bar = SynBar()
        bar.symbol = config.symbol
        bar.time = datetime.strptime(parts[0], "%Y-%m-%d")
        bar.end_time = bar.time + timedelta(days=1)
        bar.value = float(parts[4])
        bar["Open"], bar["High"], bar["Low"] = float(parts[1]), float(parts[2]), float(parts[3])
        bar["Close"], bar["Volume"] = float(parts[4]), float(parts[5])
        return bar


class LabAlgorithm(QCAlgorithm):

    def initialize(self):
        dates = [l.split(",")[0] for l in Path(DATA_PATH).read_text().splitlines() if l[:1].isdigit()]
        first, last = (datetime.strptime(d, "%Y-%m-%d") for d in (dates[0], dates[-1]))
        self.set_start_date(first.year, first.month, first.day)
        self.set_end_date(last + timedelta(days=2))
        self.set_cash(STARTING_CASH)
        self.syn = self.add_data(SynBar, "SYN", Resolution.DAILY).symbol
        self.set_benchmark(self.syn)

        Path(LEDGER_PATH).parent.mkdir(parents=True, exist_ok=True)
        if Path(LEDGER_PATH).exists():
            raise RuntimeError(f"{LEDGER_PATH} already exists; each run writes a new ledger")
        self.ledger = Ledger(LEDGER_PATH)
        self.ledger.set_meta("label", os.environ.get("LAB_LABEL", ""))
        self.ledger.append(self._now(), "run_start", {
            "cash": num(STARTING_CASH),
            "data_sha256": sha256_file(DATA_PATH),
            "strategy_sha256": sha256_file(ROOT / "existing_system" / "strategy.py"),
            "risk_sha256": sha256_file(ROOT / "existing_system" / "risk.py"),
            "fast": strategy.FAST, "slow": strategy.SLOW,
        })
        self.bridge = Bridge(self.ledger, STARTING_CASH)

    def _now(self) -> str:
        return self.time.strftime("%Y-%m-%dT%H:%M:%S")

    def on_data(self, data):
        if not data.contains_key(self.syn):
            return
        qty = self.bridge.on_bar(
            self._now(),
            price=float(data[self.syn].value),
            equity=float(self.portfolio.total_portfolio_value),
            cash=float(self.portfolio.cash),
            position=int(self.portfolio[self.syn].quantity),
        )
        self.ledger.commit()
        if qty != 0:
            self.market_order(self.syn, qty)

    def on_order_event(self, order_event):
        self.bridge.on_fill(
            self._now(),
            order_id=int(order_event.order_id),
            symbol=str(order_event.symbol.value),
            status=STATUS_NAMES.get(order_event.status, "Other"),
            quantity=float(order_event.fill_quantity),
            price=float(order_event.fill_price),
            fee=float(order_event.order_fee.value.amount),
        )

    def on_end_of_algorithm(self):
        self.ledger.append(self._now(), "run_end", {
            "bars": self.bridge.bars,
            "equity": num(self.portfolio.total_portfolio_value),
            "position": int(self.portfolio[self.syn].quantity),
        })
        self.ledger.close()
        self.log(f"LEDGER_HEAD {self.ledger.head}")
