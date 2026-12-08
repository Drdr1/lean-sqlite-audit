"""Append-only SQLite audit trail for a simulation run.

Every signal, risk verdict, order event and equity snapshot is one row in `events`.
Rows are chained: each row's hash covers the previous row's hash, so removing or
changing any earlier row changes every hash after it. Triggers reject UPDATE and DELETE.

Nothing written here depends on the wall clock, the host or the process: timestamps are
simulation time and numbers are stored as fixed-precision text. Two runs of the same code
on the same data therefore end with the same chain head, which is the run's fingerprint.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

SCHEMA_VERSION = "1"
GENESIS = "0" * 64

_SCHEMA = """
create table if not exists meta (key text primary key, value text not null);
create table if not exists events (
    seq       integer primary key,
    ts        text not null,          -- simulation time, ISO 8601
    kind      text not null,          -- run_start, signal, risk, order, equity, run_end
    payload   text not null,          -- canonical JSON
    prev_hash text not null,
    hash      text not null unique
);
create trigger if not exists events_no_update before update on events
begin select raise(abort, 'events is append-only'); end;
create trigger if not exists events_no_delete before delete on events
begin select raise(abort, 'events is append-only'); end;
create view if not exists fills as
select seq, ts,
       json_extract(payload, '$.order_id')      as order_id,
       json_extract(payload, '$.symbol')        as symbol,
       json_extract(payload, '$.fill_quantity') as quantity,
       json_extract(payload, '$.fill_price')    as price,
       json_extract(payload, '$.fee')           as fee
from events
where kind = 'order' and json_extract(payload, '$.status') in ('Filled', 'PartiallyFilled');
"""


def num(x: float) -> str:
    """Fixed-precision text for a number, so the same value always hashes the same."""
    return f"{float(x):.6f}"


def canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def row_hash(prev_hash: str, seq: int, ts: str, kind: str, payload: str) -> str:
    return hashlib.sha256(f"{prev_hash}|{seq}|{ts}|{kind}|{payload}".encode()).hexdigest()


class Ledger:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._db = sqlite3.connect(self.path)
        self._db.executescript(_SCHEMA)
        self._db.execute("insert or ignore into meta values ('schema_version', ?)", (SCHEMA_VERSION,))
        last = self._db.execute("select seq, hash from events order by seq desc limit 1").fetchone()
        self._seq, self._head = last if last else (0, GENESIS)
        self._db.commit()

    @property
    def head(self) -> str:
        return self._head

    def set_meta(self, key: str, value: str) -> None:
        """Facts about the run that are not part of the fingerprint (label, host notes)."""
        self._db.execute("insert or replace into meta values (?, ?)", (key, value))

    def append(self, ts: str, kind: str, payload: dict) -> str:
        body = canonical(payload)
        self._seq += 1
        digest = row_hash(self._head, self._seq, ts, kind, body)
        self._db.execute("insert into events values (?, ?, ?, ?, ?, ?)",
                         (self._seq, ts, kind, body, self._head, digest))
        self._head = digest
        return digest

    def commit(self) -> None:
        self._db.commit()

    def close(self) -> None:
        self._db.commit()
        self._db.close()


def verify_chain(path: str | Path) -> tuple[int, str]:
    """Recompute every hash. Returns (event count, chain head) or raises ValueError."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        triggers = {r[0] for r in db.execute("select name from sqlite_master where type = 'trigger'")}
        if not {"events_no_update", "events_no_delete"} <= triggers:
            raise ValueError("the append-only triggers are missing")
        prev, count = GENESIS, 0
        for seq, ts, kind, payload, prev_hash, digest in db.execute(
                "select seq, ts, kind, payload, prev_hash, hash from events order by seq"):
            count += 1
            if seq != count:
                raise ValueError(f"sequence gap at row {count}: found seq {seq}")
            if prev_hash != prev or row_hash(prev, seq, ts, kind, payload) != digest:
                raise ValueError(f"hash mismatch at seq {seq}")
            prev = digest
        return count, prev
    finally:
        db.close()
