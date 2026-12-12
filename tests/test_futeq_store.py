"""The FutEq OI stage in the store: its three tables, its writer and its reader (#027). Plumbing,
by Claude, 17 Nov 2026, written before the store code. These do not need FutEqOutcome.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from decimal import Decimal as D

import pytest

from sentinel.futeq import CAUSE_ABOVE_UPPER
from sentinel.futeq_join import MISSING_DELTA
from sentinel.futeq_result import (
    NOT_IN_COMBINEOI, FutEqCheck, FutEqNotComputed, FutEqResult,
)
from sentinel.store import (
    MARKED_STAGES, BanStateStore, Refusal, RefusalStage, StageStatus, StoreError,
)
from tests.test_runstore import SHA_A, SHA_B, WED4, lock, start, store  # noqa: F401  (fixtures)

FUTEQ = RefusalStage.FUTEQ


def a_check(**over):
    base = dict(trade_date=WED4, isin="INE000A01010", symbol="ALPHA",
                published=D("1234567.12345678"), signed=D("-10.5"),
                absolute=D("1000000.00000001"), open_interest=2_000_000, published_oi=2_000_050,
                extra=50, upper=D("2000100.02000002"), inside=True,
                netting_share=D("0.3827164393827164393827164394"), above_one_side=True,
                first_cause=None)
    base.update(over)
    return FutEqCheck(**base)


BREAK = a_check(isin="INE000B01010", symbol="BETA", published=D("2000100.03"), inside=False,
                first_cause=CAUSE_ABOVE_UPPER, netting_share=D("-0.00005"))
GAP = FutEqNotComputed(WED4, "GAMMA", "INE000C01010", MISSING_DELTA, "GAMMA: 0 ..., 2 ...")
LONER = FutEqNotComputed(WED4, "DELTA", "", NOT_IN_COMBINEOI, "")
# In symbol order, as the reader returns them.
RESULT = FutEqResult(D("5E-9"), SHA_A, SHA_B, (a_check(), BREAK), (LONER, GAP))


def write(store, run, result=RESULT):
    with store.day_transaction(WED4, run.run_id):
        return store.record_futeq(result)


# ---------------------------------------------------------------- the stage's name

def test_futeq_is_a_marked_stage_after_row_6_and_row_7():
    assert FUTEQ.value == "futeq"
    assert MARKED_STAGES[:3] == (RefusalStage.ROW6, RefusalStage.ROW7, FUTEQ)


def test_a_futeq_refusal_and_marker_are_accepted(store, lock):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        store.record_stage_ran(WED4, FUTEQ, StageStatus.REFUSED)
        store.record_refusals([Refusal(WED4, FUTEQ, "", "inputs missing: F&O bhavcopy")])
    assert store.stages_ran(WED4) == {FUTEQ: StageStatus.REFUSED}
    assert [r.reason for r in store.refusals(WED4)] == ["inputs missing: F&O bhavcopy"]


# ---------------------------------------------------------------- writing and reading back

def test_a_result_reads_back_exactly(store, lock):
    write(store, start(store, lock))
    got = store.futeq_result(WED4)
    assert got == RESULT                                   # every Decimal digit, every row
    assert got.allowance == D("5E-9")


def test_a_day_with_nothing_stored_reads_as_none(store, lock):
    start(store, lock)
    assert store.futeq_result(WED4) is None


def test_the_decimals_are_stored_as_text_not_real(store, lock):
    write(store, start(store, lock))
    conn = sqlite3.connect(store.path)
    try:
        types = {r[0] for r in conn.execute(
            "SELECT typeof(published) || typeof(absolute_sum) || typeof(upper) FROM futeq_check")}
        allowance = conn.execute("SELECT typeof(allowance) FROM futeq_day").fetchone()[0]
    finally:
        conn.close()
    assert types == {"texttexttext"} and allowance == "text"


def test_no_netting_share_reads_back_as_none(store, lock):
    nothing = a_check(absolute=D(0), signed=D(0), published=D(0), upper=D(100), extra=50,
                      netting_share=None, above_one_side=False)
    write(store, start(store, lock), FutEqResult(D("5E-9"), SHA_A, SHA_B, (nothing,)))
    assert store.futeq_result(WED4).checks[0].netting_share is None


def test_an_identical_rerun_is_a_no_op(store, lock):
    run = start(store, lock)
    write(store, run)
    write(store, run)
    assert store.futeq_result(WED4) == RESULT


def test_a_rerun_with_a_different_figure_is_refused(store, lock):
    run = start(store, lock)
    write(store, run)
    changed = dataclasses.replace(RESULT, checks=(a_check(published=D("1234567.12345679")),
                                                  BREAK))
    with pytest.raises(StoreError):
        write(store, run, changed)
    assert store.futeq_result(WED4) == RESULT


def test_a_rerun_that_moves_a_stock_between_the_tables_is_refused(store, lock):
    run = start(store, lock)
    write(store, run)
    moved = FutEqResult(D("5E-9"), SHA_A, SHA_B, (a_check(),),
                        (GAP, LONER, FutEqNotComputed(WED4, "BETA", "INE000B01010",
                                                      MISSING_DELTA, "")))
    with pytest.raises(StoreError, match="BETA"):
        write(store, run, moved)


def test_a_rerun_with_another_allowance_is_refused(store, lock):
    run = start(store, lock)
    write(store, run)
    with pytest.raises(StoreError):
        write(store, run, dataclasses.replace(RESULT, allowance=D("5E-5")))


def test_the_writer_takes_only_a_futeq_result(store, lock):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        with pytest.raises(StoreError, match="FutEqResult"):
            store.record_futeq((a_check(),))


def test_the_writer_runs_only_inside_the_day_transaction(store, lock):
    start(store, lock)
    with pytest.raises(StoreError, match="only inside day_transaction"):
        store.record_futeq(RESULT)
    assert store.futeq_result(WED4) is None


def test_a_crash_inside_the_day_rolls_the_futeq_rows_back(store, lock):
    run = start(store, lock)
    with pytest.raises(RuntimeError):
        with store.day_transaction(WED4, run.run_id):
            store.record_futeq(RESULT)
            raise RuntimeError("a later stage failed")
    assert store.futeq_result(WED4) is None


# ---------------------------------------------------------------- the schema's own guards

def test_the_schema_ties_the_first_cause_to_inside(store, lock):
    write(store, start(store, lock))
    conn = sqlite3.connect(store.path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE futeq_check SET first_cause = NULL WHERE symbol = 'BETA'")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE futeq_check SET first_cause = 'nonsense' WHERE symbol = 'BETA'")
    finally:
        conn.close()


def test_a_store_whose_refusal_table_predates_futeq_is_refused_at_open(tmp_path):
    from sentinel.calendar import load_calendar
    path = tmp_path / "old.sqlite"
    with BanStateStore(path, load_calendar()):
        pass
    conn = sqlite3.connect(path)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'refusal'").fetchone()[0]
    conn.executescript("DROP TABLE refusal;" + sql.replace(",'futeq'", "") + ";")
    conn.close()
    with pytest.raises(StoreError, match="futeq"):
        BanStateStore(path, load_calendar())
