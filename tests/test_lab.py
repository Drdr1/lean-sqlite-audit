import shutil
import sqlite3

import pytest

from existing_system import risk, strategy
from integration.ledger import GENESIS, Ledger, num, verify_chain
from tools import gen_data, replay, verify


# ---- frozen strategy and risk rules ----

def test_strategy_warms_up_then_follows_the_crossover():
    model = strategy.Crossover(fast=2, slow=4)
    assert [model.update(p) for p in (10, 10, 10)] == [None, None, None]
    assert model.update(10) == 0.0                      # averages equal: flat
    assert model.update(14) == strategy.TARGET_FRACTION
    assert [model.update(p) for p in (8, 6)][-1] == 0.0


def test_wanted_qty_band_and_full_exit():
    assert strategy.wanted_qty(0.5, 100_000, 100, 0) == 500
    assert strategy.wanted_qty(0.5, 100_000, 100, 495) == 0          # inside the 2% band
    assert strategy.wanted_qty(0.5, 100_000, 100, 450) == 50
    assert strategy.wanted_qty(0.0, 100_000, 100, 7) == -7           # an exit closes everything


@pytest.mark.parametrize("args, expected", [
    ((500, 100.0, 0, 100_000, 100_000), (400, "order_size_limit")),
    ((100, 100.0, 450, 100_000, 100_000), (50, "position_limit")),
    ((100, 100.0, 0, 89_000, 100_000), (0, "drawdown_halt")),
    ((-300, 100.0, 300, 80_000, 100_000), (-300, "ok")),             # exits pass even in drawdown
    ((100, 0.0, 0, 100_000, 100_000), (0, "bad_inputs")),
    ((100, 100.0, 0, 100_000, 100_000), (100, "ok")),
    ((0, 100.0, 0, 100_000, 100_000), (0, "ok")),
])
def test_risk_rules(args, expected):
    v = risk.check(*args)
    assert (v.approved_qty, v.rule) == expected


# ---- ledger ----

def test_ledger_is_append_only_and_chained(tmp_path):
    path = tmp_path / "l.sqlite"
    ledger = Ledger(path)
    h1 = ledger.append("2022-01-04T00:00:00", "signal", {"b": 1, "a": num(2)})
    h2 = ledger.append("2022-01-05T00:00:00", "risk", {"rule": "ok"})
    ledger.close()
    assert verify_chain(path) == (2, h2) and h1 != h2 != GENESIS
    db = sqlite3.connect(path)
    for statement in ("update events set payload = '{}' where seq = 1", "delete from events where seq = 2"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(statement)
    db.close()


def test_tampering_is_detected_even_if_the_triggers_are_put_back(tmp_path):
    path = tmp_path / "l.sqlite"
    ledger = Ledger(path)
    for i in range(3):
        ledger.append(f"2022-01-0{i + 4}T00:00:00", "equity", {"equity": num(100 + i)})
    ledger.close()
    db = sqlite3.connect(path)
    db.execute("drop trigger events_no_update")
    db.commit()
    with pytest.raises(ValueError, match="triggers are missing"):
        verify_chain(path)
    db.execute("""update events set payload = '{"equity":"999.000000"}' where seq = 2""")
    db.execute("create trigger events_no_update before update on events "
               "begin select raise(abort, 'events is append-only'); end")
    db.commit()
    db.close()
    with pytest.raises(ValueError, match="hash mismatch at seq 2"):
        verify_chain(path)


def test_reopening_a_ledger_continues_the_chain(tmp_path):
    path = tmp_path / "l.sqlite"
    first = Ledger(path)
    first.append("2022-01-04T00:00:00", "equity", {"equity": num(1)})
    first.close()
    second = Ledger(path)
    head = second.append("2022-01-05T00:00:00", "equity", {"equity": num(2)})
    second.close()
    assert verify_chain(path) == (2, head)


def test_numbers_and_payloads_have_one_canonical_form():
    assert num(1) == num(1.0) == "1.000000" and num(0.1 + 0.2) == "0.300000"


# ---- synthetic data, replay, reproducibility ----

def test_committed_data_matches_the_generator():
    assert (verify.ROOT / "data" / "SYN.csv").read_text() == gen_data.text()


def test_replay_is_reproducible_and_exercises_the_rules(tmp_path, capsys):
    a, b = tmp_path / "a.sqlite", tmp_path / "b.sqlite"
    assert replay.replay(a).head == replay.replay(b).head
    verify.cmd_compare(str(a), str(b))
    verify.cmd_crosscheck(str(a), str(b))
    verify.cmd_summary(str(a))
    out = capsys.readouterr().out
    assert "identical" in out and "order_size_limit" in out and "drawdown_halt" in out
    count, _ = verify_chain(a)
    assert count > 500


def test_a_different_price_series_changes_the_fingerprint(tmp_path):
    data = tmp_path / "SYN.csv"
    lines = gen_data.rows()
    lines[200] = lines[200].replace(lines[200].split(",")[4], "1.00")
    data.write_text("\n".join(lines) + "\n")
    a, b = tmp_path / "a.sqlite", tmp_path / "b.sqlite"
    assert replay.replay(a).head != replay.replay(b, data).head
    with pytest.raises(SystemExit, match="differ"):
        verify.cmd_compare(str(a), str(b))
    with pytest.raises(SystemExit, match="differ"):
        verify.cmd_crosscheck(str(a), str(b))


# ---- the existing code is frozen ----

def test_frozen_check_passes_now_and_fails_on_any_edit(tmp_path, monkeypatch):
    verify.cmd_frozen()
    copy = tmp_path / "existing_system"
    shutil.copytree(verify.FROZEN_DIR, copy)
    monkeypatch.setattr(verify, "FROZEN_DIR", copy)
    monkeypatch.setattr(verify, "CHECKSUMS", copy / "CHECKSUMS.sha256")
    verify.cmd_frozen()
    (copy / "risk.py").write_text((copy / "risk.py").read_text().replace("0.10", "0.50"))
    with pytest.raises(SystemExit, match="risk.py"):
        verify.cmd_frozen()


# ---- reconciliation against the engine's own file ----

def test_reconcile_against_an_engine_order_event_file(tmp_path, capsys):
    import json
    ledger = tmp_path / "l.sqlite"
    replay.replay(ledger)
    fills = verify._fills(verify._events(str(ledger)))
    records = []
    for qty, price in fills:
        records.append({"status": "submitted", "fill-quantity": 0, "fill-price": 0})
        records.append({"status": "filled", "fill-quantity": float(qty), "fill-price": float(price)})
    (tmp_path / "X-order-events.json").write_text(json.dumps(records))
    verify.cmd_reconcile(str(ledger), str(tmp_path))
    assert f"{len(fills)} fills" in capsys.readouterr().out
    records[-1]["fill-price"] += 0.01
    (tmp_path / "X-order-events.json").write_text(json.dumps(records))
    with pytest.raises(SystemExit, match="differs"):
        verify.cmd_reconcile(str(ledger), str(tmp_path))
