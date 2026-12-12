"""The penalty stage in the store (#033 item 7 and its plumbing): three tables, their writers and
readers, and the `penalty` refusal stage and marker. Plumbing, by Claude, 19 Nov 2026, written
before the store code. These do not need the runner.

Every value is synthetic; the ISINs use the INE000 block that no real issuer has.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from decimal import Decimal

import pytest

from sentinel.engine import LimitCause
from sentinel.entities import TM_COMBINED_LIMIT_KEY, Category
from sentinel.penalty import (
    Bound, EntityPenalty, NotPriced, PenaltyAmount, PenaltyResult, Row6Base,
)
from sentinel.store import (
    MARKED_STAGES, BanStateStore, Refusal, RefusalStage, StageStatus, StoreError,
)
from tests.test_runstore import WED4, lock, start, store  # noqa: F401  (fixtures)

PENALTY = RefusalStage.PENALTY
X, Y, Z = "INE000X01010", "INE000Y01018", "INE000Z01016"
CLIENT = Category.CLIENT_NRI.limit_key
TM20 = Category.TM_PROPRIETARY.limit_key
TM30 = TM_COMBINED_LIMIT_KEY

# 4,193.15 shares over at Rs 154.33: 1% is Rs 6,471.288395, between the floor and the cap.
P1 = EntityPenalty(WED4, "C1", X, (CLIENT,), CLIENT, Decimal("4193.15"), Decimal("154.33"),
                   PenaltyAmount(Decimal("647128.8395"), Decimal("6471.288395"),
                                 Decimal("6471.288395"), Bound.NONE), LimitCause.ACTIVE)
# The TM over both its limits on Y: one penalty, on the 30%'s excess, at the floor.
P2 = EntityPenalty(WED4, "SYNTM", Y, tuple(sorted((TM20, TM30))), TM30, Decimal(10),
                   Decimal(100), PenaltyAmount(Decimal(1_000), Decimal(10), Decimal(5_000),
                                               Bound.FLOOR), LimitCause.PASSIVE)
N1 = NotPriced(WED4, "C2", Z, f"no CM close for {Z} on {WED4}")
RESULT = PenaltyResult((P1, P2), (N1,))
B1 = Row6Base(WED4, "SYNTM", "C1", X, Decimal("250.5"), Decimal("154.33"), Decimal("38659.665"))


def write(store, run, result=RESULT, bases=(B1,)):
    with store.day_transaction(WED4, run.run_id):
        out = [store.record_penalties(result)] if (result.penalties or result.not_priced) else []
        if bases:
            out.append(store.record_row6_bases(bases))
        return out


# ---------------------------------------------------------------- the stage's name

def test_penalty_is_a_marked_stage_after_the_others():
    assert PENALTY.value == "penalty"
    assert MARKED_STAGES[-1] is PENALTY and len(set(MARKED_STAGES)) == len(MARKED_STAGES)


def test_a_penalty_refusal_and_marker_are_accepted(store, lock):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        store.record_stage_ran(WED4, PENALTY, StageStatus.REFUSED)
        store.record_refusals([Refusal(WED4, PENALTY, "", "row 7 not checked; nothing priced")])
    assert store.stages_ran(WED4) == {PENALTY: StageStatus.REFUSED}
    assert [r.reason for r in store.refusals(WED4)] == ["row 7 not checked; nothing priced"]


# ---------------------------------------------------------------- writing and reading back

def test_a_result_and_its_bases_read_back_exactly(store, lock):
    write(store, start(store, lock))
    assert store.penalty_result(WED4) == RESULT           # every Decimal digit, every row
    assert store.row6_bases(WED4) == (B1,)


def test_a_day_with_nothing_stored_reads_as_empty(store, lock):
    start(store, lock)
    assert store.penalty_result(WED4) == PenaltyResult((), ())
    assert store.row6_bases(WED4) == ()


def test_the_decimals_are_stored_as_text_not_real(store, lock):
    write(store, start(store, lock))
    conn = sqlite3.connect(store.path)
    try:
        p = {r[0] for r in conn.execute(
            "SELECT typeof(excess_shares) || typeof(close) || typeof(value) || "
            "typeof(one_percent) || typeof(penalty) FROM penalty")}
        b = {r[0] for r in conn.execute(
            "SELECT typeof(excess_shares) || typeof(close) || typeof(value) FROM row6_base")}
    finally:
        conn.close()
    assert p == {"text" * 5} and b == {"text" * 3}


def test_an_identical_rerun_is_a_no_op(store, lock):
    run = start(store, lock)
    write(store, run)
    write(store, run)
    assert store.penalty_result(WED4) == RESULT and store.row6_bases(WED4) == (B1,)


def test_a_rerun_with_a_different_penalty_is_refused(store, lock):
    run = start(store, lock)
    write(store, run)
    changed = dataclasses.replace(P1, cause=LimitCause.PASSIVE)
    with pytest.raises(StoreError):
        write(store, run, PenaltyResult((changed, P2), (N1,)))
    assert store.penalty_result(WED4) == RESULT


def test_a_rerun_that_moves_an_entity_between_priced_and_not_priced_is_refused(store, lock):
    run = start(store, lock)
    write(store, run)
    moved = PenaltyResult((P2,), (N1, NotPriced(WED4, "C1", X, "no CM close")))
    with pytest.raises(StoreError, match="C1"):
        write(store, run, moved, bases=())


def test_a_rerun_with_a_different_base_is_refused(store, lock):
    run = start(store, lock)
    write(store, run)
    other = Row6Base(WED4, "SYNTM", "C1", X, Decimal("250.5"), Decimal("154.34"), Decimal("38662.17"))
    with pytest.raises(StoreError):
        write(store, run, bases=(other,))


def test_an_empty_write_is_refused(store, lock):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        with pytest.raises(StoreError, match="nothing"):
            store.record_penalties(PenaltyResult((), ()))
        with pytest.raises(StoreError, match="nothing"):
            store.record_row6_bases(())


def test_the_writers_take_only_their_own_types(store, lock):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        with pytest.raises(StoreError, match="PenaltyResult"):
            store.record_penalties((P1,))
        with pytest.raises(StoreError, match="Row6Base"):
            store.record_row6_bases((P1,))


def test_the_writers_run_only_inside_the_day_transaction(store, lock):
    start(store, lock)
    with pytest.raises(StoreError, match="only inside day_transaction"):
        store.record_penalties(RESULT)
    with pytest.raises(StoreError, match="only inside day_transaction"):
        store.record_row6_bases((B1,))


def test_a_crash_inside_the_day_rolls_the_penalty_rows_back(store, lock):
    run = start(store, lock)
    with pytest.raises(RuntimeError):
        with store.day_transaction(WED4, run.run_id):
            store.record_penalties(RESULT)
            store.record_row6_bases((B1,))
            raise RuntimeError("a later stage failed")
    assert store.penalty_result(WED4) == PenaltyResult((), ())
    assert store.row6_bases(WED4) == ()


# ---------------------------------------------------------------- the schema's own guards

@pytest.mark.parametrize("sql", [
    "UPDATE penalty SET bound = 'nonsense'",
    "UPDATE penalty SET cause = 'nonsense'",
    "UPDATE penalty SET cause = NULL",
    "UPDATE penalty SET limits_breached = '[]'",
    "UPDATE penalty_not_priced SET reason = ''",
])
def test_the_schema_refuses_a_bad_row(store, lock, sql):
    write(store, start(store, lock))
    conn = sqlite3.connect(store.path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)
    finally:
        conn.close()


@pytest.mark.parametrize("table, old", [("refusal", ",'penalty'"), ("stage_ran", ",'penalty'")])
def test_a_store_whose_checks_predate_the_penalty_stage_is_refused_at_open(tmp_path, table, old):
    from sentinel.calendar import load_calendar
    path = tmp_path / "old.sqlite"
    with BanStateStore(path, load_calendar()):
        pass
    conn = sqlite3.connect(path)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
    assert old in sql
    conn.executescript(f"DROP TABLE {table};" + sql.replace(old, "") + ";")
    conn.close()
    with pytest.raises(StoreError, match="penalty"):
        BanStateStore(path, load_calendar())


# ---------------------------------------------------------------- row 6 bases not valued

NV = (("SYNTM", "C9", Z),)


def test_bases_not_valued_read_back_and_an_identical_rerun_is_a_no_op(store, lock):
    run = start(store, lock)
    for _ in range(2):
        with store.day_transaction(WED4, run.run_id):
            store.record_row6_not_valued(WED4, NV)
    assert store.row6_not_valued(WED4) == NV


def test_an_account_valued_and_not_valued_on_one_day_is_refused(store, lock):
    run = start(store, lock)
    write(store, run)                                        # B1 is SYNTM/C1 on X
    with store.day_transaction(WED4, run.run_id):
        with pytest.raises(StoreError, match="row6_base"):
            store.record_row6_not_valued(WED4, (("SYNTM", "C1", X),))
    with pytest.raises(StoreError, match="row6_not_valued"):
        with store.day_transaction(WED4, run.run_id):
            store.record_row6_not_valued(WED4, (("SYNTM", "C2", X),))
            store.record_row6_bases((dataclasses.replace(B1, ucc="C2"),))


def test_an_empty_not_valued_write_is_refused(store, lock):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        with pytest.raises(StoreError, match="nothing"):
            store.record_row6_not_valued(WED4, ())
