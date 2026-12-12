"""The data-quality monitors in the store: their marker, their refusal and the `monitor_finding`
table (#030 item 6). Plumbing, by Claude, 18 Nov 2026, written before the store code.
"""
from __future__ import annotations

import sqlite3
from decimal import Decimal

import pytest

from sentinel.monitor_types import Finding, Level, Monitor
from sentinel.store import (
    MARKED_STAGES, BanStateStore, Refusal, RefusalStage, StageStatus, StoreError,
)
from tests.test_runstore import WED4, lock, start, store  # noqa: F401  (fixtures)

MON = RefusalStage.MONITORS
A, B = "INE000A01011", "INE000B01012"

JUMP = Finding(Monitor.FUTEQ_JUMP, Level.ALERT, A, "AAA", "FutEq OI moved", Decimal("-13.3333333"))
ZERO = Finding(Monitor.IMPOSSIBLE_VALUE, Level.NOTICE, A, "AAA", "a zero: exiting F&O")
OVER = Finding(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, A, "AAA", "FutEq OI is above Open Interest")
FILE = Finding(Monitor.ROW_COUNT, Level.REFUSE, None, None, "combineoi has 11 fewer rows")
NEW = Finding(Monitor.FO_LIST, Level.ALERT, B, "BBB", "BBB added on a day that is not after an expiry")
ALL = (JUMP, ZERO, OVER, FILE, NEW)


def write(store, run, findings=ALL):
    with store.day_transaction(WED4, run.run_id):
        return store.record_monitor_findings(WED4, findings)


# ---------------------------------------------------------------- the stage's name

def test_monitors_is_a_marked_stage():
    assert MON.value == "monitors"
    # The penalty stage joined after the monitors on 19 Nov 2026 (#033).
    assert MARKED_STAGES == (RefusalStage.ROW6, RefusalStage.ROW7, RefusalStage.FUTEQ, MON,
                             RefusalStage.PENALTY)


@pytest.mark.parametrize("status", [StageStatus.CHECKED, StageStatus.REFUSED])
def test_a_monitors_marker_is_accepted(store, lock, status):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        store.record_stage_ran(WED4, MON, status)
    assert store.stages_ran(WED4) == {MON: status}


def test_a_monitors_refusal_is_accepted(store, lock):
    run = start(store, lock)
    with store.day_transaction(WED4, run.run_id):
        store.record_refusals([Refusal(WED4, MON, "", "inputs missing: combineoi for the previous session")])
    assert [r.stage for r in store.refusals(WED4)] == [MON]


# ---------------------------------------------------------------- writing and reading back

def test_findings_read_back_exactly(store, lock):
    write(store, start(store, lock))
    got = store.monitor_findings(WED4)
    assert set(got) == set(ALL)
    assert len(got) == len(ALL)
    [jump] = [f for f in got if f.monitor is Monitor.FUTEQ_JUMP]
    assert jump.points == Decimal("-13.3333333")          # exact, as text


def test_one_stock_may_have_two_findings_from_one_monitor(store, lock):
    # #029 item 8, as reviewed: FutEq above OI and a zero are one finding each.
    write(store, start(store, lock), (ZERO, OVER))
    assert len(store.monitor_findings(WED4)) == 2


def test_the_order_written_does_not_change_what_is_stored(store, lock):
    # The sequence numbers come from a fixed order, so a re-run that lists the same findings
    # differently is still an identical re-run.
    run = start(store, lock)
    write(store, run, ALL)
    result = write(store, run, tuple(reversed(ALL)))
    assert result.was_a_no_op


def test_reading_back_is_in_a_fixed_order(store, lock):
    write(store, start(store, lock), tuple(reversed(ALL)))
    got = store.monitor_findings(WED4)
    assert got == tuple(sorted(got, key=lambda f: (f.monitor.value, f.isin or "", f.level.value, f.reason)))


def test_a_rerun_with_a_different_finding_is_refused(store, lock):
    run = start(store, lock)
    write(store, run, (JUMP,))
    with pytest.raises(StoreError, match="differ"):
        write(store, run, (Finding(Monitor.FUTEQ_JUMP, Level.ALERT, A, "AAA", "FutEq OI moved",
                                   Decimal("-14")),))


def test_an_empty_write_is_refused(store, lock):
    # A CHECKED day with no findings writes its marker only (#019 decision 5).
    run = start(store, lock)
    with pytest.raises(StoreError, match="no findings"):
        write(store, run, ())


def test_the_writer_takes_only_findings(store, lock):
    run = start(store, lock)
    with pytest.raises(StoreError, match="Finding"):
        write(store, run, ("not a finding",))


def test_a_day_with_nothing_stored_reads_as_empty(store, lock):
    assert store.monitor_findings(WED4) == ()


def test_the_writer_runs_only_inside_the_day_transaction(store, lock):
    start(store, lock)
    with pytest.raises(StoreError, match="only inside day_transaction"):
        store.record_monitor_findings(WED4, ALL)


def test_a_crash_inside_the_day_rolls_the_findings_back(store, lock):
    run = start(store, lock)
    with pytest.raises(RuntimeError):
        with store.day_transaction(WED4, run.run_id):
            store.record_monitor_findings(WED4, ALL)
            raise RuntimeError("a later stage failed")
    assert store.monitor_findings(WED4) == ()


# ---------------------------------------------------------------- the schema's own guards

NOTE = Finding(Monitor.ROW_COUNT, Level.NOTICE, None, None, "combineoi has 6 fewer rows")


def test_an_item_4_notice_names_no_stock_and_is_stored(store, lock):
    # Item 4 is about the file at every level, not only REFUSE (#029 item 4). The first
    # CHECK, (level = 'refuse') = (isin = ''), refused this NOTICE and failed the run.
    write(store, start(store, lock), (NOTE, JUMP))
    assert set(store.monitor_findings(WED4)) == {NOTE, JUMP}


def test_the_schema_ties_a_missing_stock_to_item_4(store, lock):
    write(store, start(store, lock), (NOTE, JUMP))
    conn = sqlite3.connect(store.path)
    try:
        with pytest.raises(sqlite3.IntegrityError):    # item 4 naming a stock
            conn.execute("UPDATE monitor_finding SET isin = 'INE000A01011' WHERE monitor = 4")
        with pytest.raises(sqlite3.IntegrityError):    # another monitor naming none
            conn.execute("UPDATE monitor_finding SET isin = '' WHERE monitor = 2")
        with pytest.raises(sqlite3.IntegrityError):    # only item 4 refuses (#029)
            conn.execute("UPDATE monitor_finding SET level = 'refuse' WHERE monitor = 2")
    finally:
        conn.close()


def test_the_schema_refuses_a_refuse_finding_that_names_a_stock(store, lock):
    write(store, start(store, lock))
    conn = sqlite3.connect(store.path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE monitor_finding SET isin = 'INE000A01011' WHERE level = 'refuse'")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE monitor_finding SET level = 'warning' WHERE level = 'alert'")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE monitor_finding SET monitor = 9 WHERE level = 'alert'")
    finally:
        conn.close()


def _old_store(tmp_path, table, value):
    from sentinel.calendar import load_calendar
    path = tmp_path / "old.sqlite"
    with BanStateStore(path, load_calendar()):
        pass
    conn = sqlite3.connect(path)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
    assert f",'{value}'" in sql
    conn.executescript(f"DROP TABLE {table};" + sql.replace(f",'{value}'", "") + ";")
    conn.close()
    return path


@pytest.mark.parametrize("table", ["refusal", "stage_ran"])
def test_a_store_whose_checks_predate_the_monitors_is_refused_at_open(tmp_path, table):
    from sentinel.calendar import load_calendar
    path = _old_store(tmp_path, table, "monitors")
    with pytest.raises(StoreError, match="monitors"):
        BanStateStore(path, load_calendar())


def test_a_store_with_the_first_finding_check_is_refused_at_open(tmp_path):
    # A store created by 66d190d would refuse the first item 4 NOTICE inside the day
    # transaction and fail the run, so it is refused at open, with the usual remedy.
    from sentinel.calendar import load_calendar
    path = tmp_path / "old.sqlite"
    with BanStateStore(path, load_calendar()):
        pass
    conn = sqlite3.connect(path)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'monitor_finding'").fetchone()[0]
    new, old = "CHECK ((monitor = 4) = (isin = ''))", "CHECK ((level = 'refuse') = (isin = ''))"
    assert new in sql
    conn.executescript("DROP TABLE monitor_finding;" + sql.replace(new, old) + ";")
    conn.close()
    with pytest.raises(StoreError, match="item 4.*Move it aside and re-run its days"):
        BanStateStore(path, load_calendar())
