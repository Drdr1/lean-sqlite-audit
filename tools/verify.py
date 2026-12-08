"""Independent checks. Each command exits 0 on success and 1 with a reason on failure.

    python3 -m tools.verify frozen                 existing_system/ matches its recorded checksums
    python3 -m tools.verify chain  RUN.sqlite      the ledger's hash chain is intact
    python3 -m tools.verify compare A.sqlite B.sqlite   two runs are identical, event for event
    python3 -m tools.verify crosscheck ENGINE.sqlite REPLAY.sqlite   engine fills match the reference replay
    python3 -m tools.verify reconcile RUN.sqlite RESULTS_DIR   ledger fills match the engine's own order-event file
    python3 -m tools.verify summary RUN.sqlite     what happened in a run
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from integration.ledger import verify_chain

ROOT = Path(__file__).resolve().parent.parent
FROZEN_DIR = ROOT / "existing_system"
CHECKSUMS = FROZEN_DIR / "CHECKSUMS.sha256"


def frozen_hashes() -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(FROZEN_DIR.glob("*.py"))}


def cmd_frozen(write: bool = False) -> None:
    current = frozen_hashes()
    if write:
        CHECKSUMS.write_text("".join(f"{h}  {n}\n" for n, h in current.items()))
        print(f"recorded {len(current)} checksums")
        return
    recorded = dict(reversed(l.split("  ")) for l in CHECKSUMS.read_text().splitlines() if l)
    changed = sorted(n for n in set(current) | set(recorded) if current.get(n) != recorded.get(n))
    if changed:
        raise SystemExit("existing_system changed: " + ", ".join(changed))
    print(f"existing_system unchanged ({len(current)} files)")


def _events(path: str) -> list[tuple]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return db.execute("select seq, ts, kind, payload, hash from events order by seq").fetchall()
    finally:
        db.close()


def cmd_chain(path: str) -> None:
    try:
        count, head = verify_chain(path)
    except ValueError as e:
        raise SystemExit(f"{path}: {e}")
    print(f"{path}: {count} events, chain intact, head {head}")


def cmd_compare(a: str, b: str) -> None:
    ea, eb = _events(a), _events(b)
    for ra, rb in zip(ea, eb):
        if ra != rb:
            raise SystemExit(f"runs differ at seq {ra[0]}:\n  {a}: {ra[1:4]}\n  {b}: {rb[1:4]}")
    if len(ea) != len(eb):
        raise SystemExit(f"runs differ in length: {len(ea)} vs {len(eb)} events")
    print(f"identical: {len(ea)} events, head {ea[-1][4]}")


def _fills(events: list[tuple]) -> list[tuple[str, str]]:
    out = []
    for _, _, kind, payload, _ in events:
        p = json.loads(payload)
        if kind == "order" and p["status"] in ("Filled", "PartiallyFilled"):
            out.append((p["fill_quantity"], p["fill_price"]))
    return out


def _end(events: list[tuple]) -> dict:
    ends = [json.loads(e[3]) for e in events if e[2] == "run_end"]
    if len(ends) != 1:
        raise SystemExit("the run did not finish: expected exactly one run_end event")
    return ends[0]


def cmd_crosscheck(engine: str, reference: str) -> None:
    ee, er = _events(engine), _events(reference)
    fe, fr = _fills(ee), _fills(er)
    for i, (x, y) in enumerate(zip(fe, fr), 1):
        if x != y:
            raise SystemExit(f"fill {i} differs: engine qty/price {x}, replay {y}")
    if len(fe) != len(fr):
        raise SystemExit(f"fill count differs: engine {len(fe)}, replay {len(fr)}")
    end_e, end_r = _end(ee), _end(er)
    if end_e != end_r:
        raise SystemExit(f"final state differs: engine {end_e}, replay {end_r}")
    print(f"engine matches replay: {len(fe)} fills, final equity {end_e['equity']}, position {end_e['position']}")


def _field(record: dict, *names: str):
    for name in names:
        if name in record:
            return record[name]
    raise SystemExit(f"the engine's order-event file has none of {names}; keys are {sorted(record)}")


def cmd_reconcile(ledger: str, results_dir: str) -> None:
    """Compare our ledger with the file the engine writes itself, which our code never touches."""
    files = sorted(Path(results_dir).glob("*-order-events.json"))
    if len(files) != 1:
        raise SystemExit(f"expected one *-order-events.json in {results_dir}, found {len(files)}")
    engine = []
    for record in json.loads(files[0].read_text()):
        status = str(_field(record, "status")).lower().replace("_", "")
        if status in ("filled", "partiallyfilled", "3", "2"):
            engine.append((f"{float(_field(record, 'fill-quantity', 'fillQuantity')):.6f}",
                           f"{float(_field(record, 'fill-price', 'fillPrice')):.6f}"))
    ours = _fills(_events(ledger))
    for i, (x, y) in enumerate(zip(ours, engine), 1):
        if x != y:
            raise SystemExit(f"fill {i} differs: ledger qty/price {x}, engine file {y}")
    if len(ours) != len(engine):
        raise SystemExit(f"fill count differs: ledger {len(ours)}, engine file {len(engine)}")
    print(f"ledger matches {files[0].name}: {len(ours)} fills")


def cmd_summary(path: str) -> None:
    events = _events(path)
    kinds = Counter(e[2] for e in events)
    rules = Counter(json.loads(e[3])["rule"] for e in events if e[2] == "risk")
    end = _end(events)
    print(f"{path}\n  events: {dict(kinds)}\n  risk verdicts: {dict(rules)}\n  fills: {len(_fills(events))}"
          f"\n  bars: {end['bars']}, final equity {end['equity']}, final position {end['position']}")


def main(argv: list[str]) -> None:
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "frozen":
        cmd_frozen(write="--write" in args)
    elif cmd == "chain" and len(args) == 1:
        cmd_chain(args[0])
    elif cmd == "compare" and len(args) == 2:
        cmd_compare(*args)
    elif cmd == "crosscheck" and len(args) == 2:
        cmd_crosscheck(*args)
    elif cmd == "reconcile" and len(args) == 2:
        cmd_reconcile(*args)
    elif cmd == "summary" and len(args) == 1:
        cmd_summary(args[0])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
