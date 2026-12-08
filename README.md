# LEAN + SQLite audit trail lab

A small, complete example of integrating an existing Python trading simulation with a local QuantConnect LEAN engine **without changing the existing code**, recording everything the run does in SQLite, and proving the result is reproducible.

Everything here runs on synthetic data. There is no live trading, no broker connection and no real market data.

## What it shows

| Requirement | How it is met here |
|---|---|
| Preserve existing source code | `existing_system/` holds the strategy and risk rules. Their checksums are recorded, the engine mounts the repository read-only, and CI fails if either file changes. |
| Minimal, non-disruptive integration | `algo/main.py` is a thin LEAN adapter with no trading logic. The decision path lives in `integration/bridge.py`, which has no engine imports. |
| SQLite transaction records and audit trail | `integration/ledger.py`: one append-only table of signals, risk verdicts, order events and equity, hash-chained so any later edit is detectable. |
| Reproducible operation on synthetic data | The same run executed twice in LEAN produces the same ledger, event for event, with the same final hash. |
| Independent verification | Three checks that do not trust the integration code: the hash chain is recomputed, fills are compared with a reference replay that does not use LEAN, and fills are compared with the order-event file LEAN writes itself. |

## Result of the recorded run

CI runs the real engine on every push. Engine image: the digest in [`LEAN_IMAGE`](LEAN_IMAGE).

- 520 daily bars, 24 orders filled, final equity 92,508.80 from 100,000 (the synthetic series includes a crash on purpose).
- Two LEAN runs: 1,144 ledger events each, identical, same chain head.
- Engine fills and final equity match the reference replay exactly.
- Risk rules exercised: order size limit 8 times, drawdown halt 59 times.

The strategy is a deliberately plain moving-average crossover. It loses money on this series, and that is fine: the lab is about integration, records and reproducibility, not about the strategy.

## Run it

Requirements: Docker, Python 3.11 or newer. No QuantConnect account is needed.

```bash
python3 -m tools.verify frozen                  # existing code matches its recorded checksums
./run_backtest.sh a                             # run in LEAN; writes runs/a/
./run_backtest.sh b                             # run again
python3 -m tools.verify chain   runs/a/ledger.sqlite
python3 -m tools.verify compare runs/a/ledger.sqlite runs/b/ledger.sqlite
python3 -m tools.replay runs/replay/ledger.sqlite
python3 -m tools.verify crosscheck runs/a/ledger.sqlite runs/replay/ledger.sqlite
python3 -m tools.verify reconcile  runs/a/ledger.sqlite runs/a
python3 -m tools.verify summary    runs/a/ledger.sqlite
```

The first `run_backtest.sh` pulls the engine image, which is several gigabytes. Files in `runs/` are written by the container as root, so remove them with `sudo rm -rf runs/<label>`.

Unit tests need no Docker:

```bash
pip install pytest && pytest -q
```

## How it fits together

```
data/SYN.csv ──► LEAN engine (Docker, pinned digest)
                   │  algo/main.py            adapter: prices in, approved orders out
                   ▼
                 integration/bridge.py        per-bar decision path, no engine imports
                   ├─► existing_system/strategy.py   frozen
                   ├─► existing_system/risk.py       frozen
                   └─► integration/ledger.py ──► runs/<label>/ledger.sqlite

tools/replay.py   same bridge, simplest possible fills, no LEAN  ──► cross-check
tools/verify.py   frozen | chain | compare | crosscheck | reconcile | summary
```

## The ledger

One table, `events(seq, ts, kind, payload, prev_hash, hash)`:

- `kind` is `run_start`, `equity`, `signal`, `risk`, `order` or `run_end`. The `run_start` row records the checksums of the data file and of the frozen strategy and risk files, so a ledger states exactly which inputs produced it.
- `hash = sha256(prev_hash | seq | ts | kind | payload)`. The last hash is the fingerprint of the whole run.
- Triggers reject `UPDATE` and `DELETE`. If someone drops the triggers, edits a row and restores them, `verify chain` still fails at the edited row.
- Nothing in the chain depends on the wall clock or the host: timestamps are simulation time and numbers are fixed-precision text. That is what makes two runs comparable byte for byte.

A `fills` view gives the transaction records as plain columns.

## Changing the existing code on purpose

The freeze is a tripwire, not a lock. An approved change to `existing_system/` is made, reviewed, and then recorded with `python3 -m tools.verify frozen --write`, which shows up as its own line in version control. Any ledger produced afterwards carries the new checksums in its `run_start` row.

## Limits

- One instrument, daily bars, market orders only. Fills are whatever LEAN's default model gives for custom data: the full quantity at the bar's price with no fee, which is why the simple replay can match it exactly. With a real fee or slippage model the cross-check would compare against that model instead.
- The synthetic series is loaded as LEAN custom data from a CSV, not in LEAN's native equity data format.
- This is a lab on invented data, built to show the method. It is not a trading system.

See [`docs/DEPENDENCIES.md`](docs/DEPENDENCIES.md) for the dependency map.
