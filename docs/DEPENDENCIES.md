# Dependency map

## What depends on what

| Component | Imports | Depends on the engine? |
|---|---|---|
| `existing_system/strategy.py` | standard library only | No |
| `existing_system/risk.py` | standard library only | No |
| `integration/ledger.py` | `sqlite3`, `hashlib`, `json` (standard library) | No |
| `integration/bridge.py` | `existing_system`, `integration.ledger` | No |
| `algo/main.py` | `AlgorithmImports` (LEAN), `integration`, `existing_system` | Yes, and it is the only file that does |
| `tools/replay.py` | `integration`, `existing_system` | No |
| `tools/verify.py` | `integration.ledger`, standard library | No |
| `tools/gen_data.py` | standard library only | No |

The dependency direction is one way: the adapter depends on the bridge, the bridge depends on the existing code, and the existing code depends on nothing in this repository. Removing LEAN would mean replacing one file.

## Pinned versions

| Dependency | Pin | Where |
|---|---|---|
| LEAN engine | Docker image digest | `LEAN_IMAGE` |
| Python inside the engine | whatever the pinned image ships | fixed by the digest |
| Python for tools and tests | 3.11 or newer; CI uses 3.12 | `.github/workflows/ci.yml` |
| Third-party Python packages at run time | none | |
| Test-only package | `pytest` | CI installs the current release |

The engine image is pinned by digest, not by tag, because `latest` moves. Upgrading the engine is a one-line change to `LEAN_IMAGE`, and CI then shows whether the ledger fingerprint changed.

## What the engine provides and what it does not

- Provided by LEAN: the event loop, time, the portfolio and cash accounting, order handling and fills.
- Not delegated to LEAN: the strategy, the risk rules, and the audit trail. Those stay in plain Python and plain SQLite so they can be read, tested and verified without the engine.

## Files a run reads and writes

| Path | Access during a run |
|---|---|
| Repository (code and `data/SYN.csv`) | read-only mount at `/Lab` |
| `runs/<label>/` | the only writable mount, at `/Results` |
| `runs/<label>/ledger.sqlite` | written by the integration |
| `runs/<label>/LabAlgorithm-*.json`, `log.txt` | written by LEAN itself |
| `runs/<label>/engine.log` | engine console output captured by `run_backtest.sh` |
