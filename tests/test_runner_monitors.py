"""The data-quality monitors in the runner (#030). Written by Claude on 18 Nov 2026, before the
stage exists, so Chintamani writes `MonitorsOutcome`'s checks and `_monitors_stage()` against
them (#027 item 5's split); the wiring into `compute_day()`, `write_day()` and `run_day()` and
the report's section 9 are Claude's and land after them.

Every reason is asserted as monitor_inputs.py's constant. Every number is made up.
"""
from __future__ import annotations

import datetime as dt
import zipfile
from decimal import Decimal

import pytest

from sentinel import monitors as M
from sentinel import report, runner
from sentinel.calendar import load_calendar
from sentinel.monitor_config import load_monitor_config
from sentinel.monitor_inputs import (
    COMBINEOI_REFUSED, EXPIRY_NOT_COVERED, HISTORY_UNREADABLE, PREVIOUS_MISSING, PREVIOUS_REFUSED,
    PREVIOUS_UNREADABLE, PREVIOUS_UNSETTLED, load_expiries, read_session, seen_before,
)
from sentinel.monitor_types import Finding, Level, Monitor, MonitorInputs
from sentinel.rules import load_rules
from sentinel.runner import MonitorsOutcome
from sentinel.store import Refusal, RefusalStage, RunOutcome, StageStatus
from tests.test_ingest import build_combineoi
from tests.test_runner import open_store, synthetic_paths, window_rows_by_day

MON = RefusalStage.MONITORS
CAL = load_calendar()
RULES = load_rules(warn=False)
CFG = load_monitor_config()
EXP = load_expiries()
D12, D13, D14 = dt.date(2026, 10, 12), dt.date(2026, 10, 13), dt.date(2026, 10, 14)


def isin(i: int) -> str:
    return f"INE{i:03d}Z01019"


def spec(i, sym=None, *, mwpl=10_000_000, oi=5_000_000, futeq=3_000_000):
    room = int(Decimal("0.95") * mwpl - Decimal(futeq))
    return dict(isin=isin(i), scrip_name=f"S{i} LTD", symbol=sym or f"S{i:03d}", mwpl=str(mwpl),
                notional_oi=str(oi), futeq_oi=str(futeq), no_fresh_positions=str(room < 0),
                headroom_shares="" if room < 0 else str(room))


def steady(n, **over):
    return [spec(i, **over) for i in range(n)]


def write(paths, day, rows):
    build_combineoi(paths.data, day, rows)


@pytest.fixture
def paths(tmp_path):
    return synthetic_paths(tmp_path, with_combineoi=False)


def stage(paths, day, expiries=EXP):
    return runner._monitors_stage(paths, day, CAL, RULES, CFG, expiries)


def keys(findings):
    return sorted((f.monitor.value, f.level.value, f.isin or "") for f in findings)


def assert_refused(outcome, day, reason):
    assert outcome.status is StageStatus.REFUSED
    assert outcome.findings is None
    assert outcome.refusals == (Refusal(day, MON, "", reason),)


# ================================================================ MonitorsOutcome's checks

FIND = Finding(Monitor.FO_LIST, Level.NOTICE, isin(1), "S001", "renamed")
REFUSE = Finding(Monitor.ROW_COUNT, Level.REFUSE, None, None, "11 fewer rows")
WHOLE = Refusal(D13, MON, "", PREVIOUS_MISSING)


@pytest.mark.parametrize("args", [
    (D13, StageStatus.CHECKED, ()),
    (D13, StageStatus.CHECKED, (FIND, REFUSE)),
    (D13, StageStatus.REFUSED, None, (WHOLE,)),
])
def test_a_true_outcome_is_accepted(args):
    MonitorsOutcome(*args)


@pytest.mark.parametrize("args, error", [
    ((D13, "checked", ()), TypeError),
    ((D13, StageStatus.CHECKED, [FIND]), TypeError),
    ((D13, StageStatus.CHECKED, ("not a finding",)), TypeError),
    ((D13, StageStatus.REFUSED, None, [WHOLE]), TypeError),
    ((D13, StageStatus.REFUSED, None, ("not a refusal",)), TypeError),
    ((D13, StageStatus.REFUSED, None, (Refusal(D13, RefusalStage.FUTEQ, "", "x"),)), ValueError),
    ((D13, StageStatus.REFUSED, None, (Refusal(D12, MON, "", "x"),)), ValueError),
    ((D13, StageStatus.FLAT, ()), ValueError),
    ((D13, StageStatus.REFUSED, (), (WHOLE,)), ValueError),
    ((D13, StageStatus.REFUSED, None, ()), ValueError),
    ((D13, StageStatus.REFUSED, None, (WHOLE, Refusal(D13, MON, isin(1), "x"))), ValueError),
    ((D13, StageStatus.REFUSED, None, (Refusal(D13, MON, isin(1), "x"),)), ValueError),
    ((D13, StageStatus.CHECKED, None), ValueError),
    ((D13, StageStatus.CHECKED, (FIND,), (WHOLE,)), ValueError),
    ((D13, StageStatus.CHECKED, (REFUSE, REFUSE)), ValueError),
])
def test_an_outcome_that_cannot_be_true_is_refused(args, error):
    with pytest.raises(error):
        MonitorsOutcome(*args)


def test_refuses_combineoi_is_true_only_for_a_checked_stage_with_a_refuse_finding():
    assert MonitorsOutcome(D13, StageStatus.CHECKED, (FIND, REFUSE)).refuses_combineoi
    assert not MonitorsOutcome(D13, StageStatus.CHECKED, (FIND,)).refuses_combineoi
    assert not MonitorsOutcome(D13, StageStatus.REFUSED, None, (WHOLE,)).refuses_combineoi


# ================================================================ _monitors_stage


def busy_three_days(paths):
    """D-2, D-1, D = 12, 13, 14 Oct 2026, built to trigger items 2, 3, 6, 7 and 8 on D:
    S000 jumps +15 pts; S001 goes to zero; S002's MWPL doubles; S003 jumps on D-1 and moves back
    on D; NEW001 is added on a day that is not the session after an expiry."""
    write(paths, D12, steady(5))
    write(paths, D13, steady(3) + [spec(3, futeq=4_500_000), spec(4)])
    write(paths, D14, [spec(0, futeq=4_500_000), spec(1, oi=0, futeq=0), spec(2, mwpl=20_000_000),
                       spec(3, futeq=4_000_000), spec(4), spec(101, "NEW001")])


def direct(paths, day, prev, before=None):
    """The nine conditions called by hand on the same files, for comparison."""
    sessions = [read_session(paths.combineoi(day), day, CAL, RULES, EXP),
                read_session(paths.combineoi(prev), prev, CAL, RULES, EXP)]
    if before is not None:
        sessions.append(read_session(paths.combineoi(before), before, CAL, RULES, EXP))
    seen_i, seen_s = seen_before(paths.data, day)
    inputs = MonitorInputs(tuple(sessions), seen_i, seen_s)
    today, yday = sessions[0], sessions[1]
    return [*M.futeq_jump(yday, today, CFG), *M.spike_revert(inputs, CFG),
            *M.row_count(yday, today, CFG), *M.reset_mwpl(yday, today, CFG),
            *M.mwpl_other_day(yday, today, CFG), *M.fo_list(inputs, CFG),
            *M.impossible_values(yday, today, CFG)]


def test_a_checked_day_has_every_conditions_findings(paths):
    busy_three_days(paths)
    out = stage(paths, D14)
    assert out.status is StageStatus.CHECKED and out.refusals == ()
    assert keys(out.findings) == keys(direct(paths, D14, D13, D12))
    got = {(f.monitor, f.level, f.isin) for f in out.findings}
    assert (Monitor.FUTEQ_JUMP, Level.ALERT, isin(0)) in got
    assert (Monitor.SPIKE_REVERT, Level.NOTICE, isin(3)) in got
    assert (Monitor.MWPL_OTHER_DAY, Level.NOTICE, isin(2)) in got
    assert (Monitor.FO_LIST, Level.ALERT, isin(101)) in got
    assert (Monitor.IMPOSSIBLE_VALUE, Level.ALERT, isin(1)) in got


def test_findings_are_a_tuple(paths):
    busy_three_days(paths)
    assert isinstance(stage(paths, D14).findings, tuple)


def test_a_quiet_day_is_checked_with_no_findings(paths):
    for d in (D12, D13, D14):
        write(paths, d, steady(5))
    out = stage(paths, D14)
    assert out.status is StageStatus.CHECKED and out.findings == ()


def test_a_missing_previous_session_refuses_the_stage(paths):
    write(paths, D12, steady(5))
    write(paths, D14, steady(5))
    assert_refused(stage(paths, D14), D14, PREVIOUS_MISSING)


def test_an_unreadable_previous_session_refuses_the_stage(paths):
    write(paths, D14, steady(5))
    paths.combineoi(D13).write_bytes(b"not a zip at all")
    assert_refused(stage(paths, D14), D14, PREVIOUS_UNREADABLE)


def test_a_previous_session_that_item_4_refused_refuses_the_stage(paths):
    write(paths, D12, steady(25))
    write(paths, D13, steady(12))            # 13 fewer than D-2: item 4 refused it
    write(paths, D14, steady(12))
    assert_refused(stage(paths, D14), D14, PREVIOUS_REFUSED)


def test_a_previous_session_dropping_10_was_not_refused(paths):
    write(paths, D12, steady(22))
    write(paths, D13, steady(12))            # exactly 10 fewer: a notice on its day, not a refusal
    write(paths, D14, steady(12))
    assert stage(paths, D14).status is StageStatus.CHECKED


def test_a_missing_d_minus_2_does_not_refuse(paths):
    # #030 item 3: pass only the sessions that exist. S000 was at zero on D-1 and vanishes on D;
    # with one earlier session on hand, two sessions at zero cannot be confirmed, so it alerts.
    write(paths, D13, [spec(0, oi=0, futeq=0), *steady(5)[1:]])
    write(paths, D14, steady(5)[1:])
    out = stage(paths, D14)
    assert out.status is StageStatus.CHECKED
    assert (Monitor.FO_LIST.value, Level.ALERT.value, isin(0)) in keys(out.findings)


def test_d_minus_2_is_used_when_it_is_there(paths):
    # The same exit, with D-2 at zero too: two sessions at zero, so a notice.
    write(paths, D12, [spec(0, oi=0, futeq=0), *steady(5)[1:]])
    write(paths, D13, [spec(0, oi=0, futeq=0), *steady(5)[1:]])
    write(paths, D14, steady(5)[1:])
    out = stage(paths, D14)
    assert (Monitor.FO_LIST.value, Level.NOTICE.value, isin(0)) in keys(out.findings)


def test_the_previous_session_comes_from_the_calendar_not_the_day_before(paths):
    # Tue 20 Oct 2026 is Dussehra: Wednesday's previous session is Monday 19 Oct.
    write(paths, dt.date(2026, 10, 19), steady(5))
    write(paths, dt.date(2026, 10, 21), steady(5))
    assert stage(paths, dt.date(2026, 10, 21)).status is StageStatus.CHECKED


def test_an_unsettled_previous_session_refuses_the_stage(paths):
    # 1 Jan 2025's previous session, 31 Dec 2024, is outside the verified calendar.
    write(paths, dt.date(2025, 1, 1), steady(5))
    assert_refused(stage(paths, dt.date(2025, 1, 1)), dt.date(2025, 1, 1), PREVIOUS_UNSETTLED)


def test_a_session_outside_the_expiry_calendar_refuses_the_stage(paths, tmp_path):
    exp_path = tmp_path / "expiries.csv"
    exp_path.write_text("date,kind,source\ncovered_from,coverage,2026-10-14\n"
                        "covered_to,coverage,2026-10-31\n2026-10-27,monthly_expiry,x\n",
                        encoding="utf-8")
    for d in (D12, D13, D14):
        write(paths, d, steady(5))
    assert_refused(stage(paths, D14, load_expiries(exp_path)), D14, EXPIRY_NOT_COVERED)


def test_the_expiry_flag_comes_from_the_expiry_calendar(paths):
    # 27 Oct 2026 is an expiry, so an addition on 28 Oct is a notice, not an alert.
    write(paths, dt.date(2026, 10, 26), steady(5))
    write(paths, dt.date(2026, 10, 27), steady(5))
    write(paths, dt.date(2026, 10, 28), steady(5) + [spec(101, "NEW001")])
    out = stage(paths, dt.date(2026, 10, 28))
    assert (Monitor.FO_LIST.value, Level.NOTICE.value, isin(101)) in keys(out.findings)


def test_the_reset_flag_routes_an_mwpl_change_to_item_5(paths):
    # 1 Oct 2026 is a reset day: a x3 MWPL is item 5's notice, and item 6 is silent.
    write(paths, dt.date(2026, 9, 30), steady(5))
    write(paths, dt.date(2026, 10, 1), [spec(0, mwpl=30_000_000), *steady(5)[1:]])
    out = stage(paths, dt.date(2026, 10, 1))
    monitors = {f.monitor for f in out.findings}
    assert Monitor.RESET_MWPL in monitors and Monitor.MWPL_OTHER_DAY not in monitors


def test_the_seen_history_reaches_back_past_d_minus_2(paths):
    # S009 was in the file on 6 Oct, gone since, back on 14 Oct: a return, not an addition.
    write(paths, dt.date(2026, 10, 6), steady(5) + [spec(9)])
    for d in (D12, D13):
        write(paths, d, steady(5))
    write(paths, D14, steady(5) + [spec(9)])
    out = stage(paths, D14)
    assert (Monitor.FO_LIST.value, Level.NOTICE.value, isin(9)) in keys(out.findings)


def test_a_previous_session_the_parser_refuses_refuses_the_stage(paths):
    # A real zip whose CSV the parser rejects: ValueError, not BadZipFile.
    import zipfile as zf
    with zf.ZipFile(paths.combineoi(D13), "w") as z:
        z.writestr("combineoi_13102026.csv", "Date,ISIN\n13-OCT-2026,INE000Z01019\n")
    write(paths, D14, steady(5))
    assert_refused(stage(paths, D14), D14, PREVIOUS_UNREADABLE)


def test_a_previous_session_with_corrupt_compressed_data_refuses_the_stage(paths):
    # zlib.error from inside the parser, as #027 item 8 found for the bhavcopy.
    write(paths, D12, steady(5))
    rows = steady(300)
    stamp = "13102026"
    header = ("Date,ISIN,Scrip Name,NSE Symbol,MWPL,Open Interest,"
              "Future Equivalent Open Interest,Limit for Next Day")
    body = "\n".join([header] + [",".join(["13-OCT-2026", r["isin"], r["scrip_name"], r["symbol"],
                                           r["mwpl"], r["notional_oi"], r["futeq_oi"],
                                           r["headroom_shares"]]) for r in rows]) + "\n"
    member = f"combineoi_{stamp}.csv"
    with zipfile.ZipFile(paths.combineoi(D13), "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, body)
    raw = bytearray(paths.combineoi(D13).read_bytes())
    start = 30 + len(member)
    raw[start + 10:start + 60] = bytes([0xFF]) * 50
    paths.combineoi(D13).write_bytes(bytes(raw))
    write(paths, D14, steady(5))
    assert_refused(stage(paths, D14), D14, PREVIOUS_UNREADABLE)


def jan_2025(tmp_path):
    p = tmp_path / "expiries_2025.csv"
    p.write_text("date,kind,source\ncovered_from,coverage,2025-01-01\n"
                 "covered_to,coverage,2025-01-31\n2025-01-28,monthly_expiry,x\n", encoding="utf-8")
    return load_expiries(p)


def test_d_minus_1s_reset_flag_unsettled_refuses_as_unsettled(paths, tmp_path):
    # Chintamani's choice, reviewed 18 Nov: 1 Jan 2025 is the first session of a reset month
    # only if 31 Dec 2024 is a session, which the calendar cannot say.
    write(paths, dt.date(2025, 1, 1), steady(5))
    write(paths, dt.date(2025, 1, 2), steady(5))
    assert_refused(stage(paths, dt.date(2025, 1, 2), jan_2025(tmp_path)), dt.date(2025, 1, 2),
                   PREVIOUS_UNSETTLED)


def test_d_minus_2s_reset_flag_unsettled_leaves_d_minus_2_out(paths, tmp_path):
    # Chintamani's choice, reviewed 18 Nov: the same as a missing D-2. S000 is at zero on D-1
    # and on D-2 and vanishes on D, but with D-2 left out two sessions at zero can't be
    # confirmed, so it alerts.
    zero = [spec(0, oi=0, futeq=0), *steady(5)[1:]]
    write(paths, dt.date(2025, 1, 1), zero)
    write(paths, dt.date(2025, 1, 2), zero)
    write(paths, dt.date(2025, 1, 3), steady(5)[1:])
    out = stage(paths, dt.date(2025, 1, 3), jan_2025(tmp_path))
    assert out.status is StageStatus.CHECKED
    assert (Monitor.FO_LIST.value, Level.ALERT.value, isin(0)) in keys(out.findings)


def test_today_outside_the_expiry_calendar_refuses_the_stage(paths, tmp_path):
    exp_path = tmp_path / "expiries.csv"
    exp_path.write_text("date,kind,source\ncovered_from,coverage,2026-10-01\n"
                        "covered_to,coverage,2026-10-13\n", encoding="utf-8")
    for d in (D12, D13, D14):
        write(paths, d, steady(5))
    assert_refused(stage(paths, D14, load_expiries(exp_path)), D14, EXPIRY_NOT_COVERED)


# -- a broken file refuses; it never crashes (#027 item 8). Added 18 Nov, after review.

def test_an_unreadable_d_minus_2_refuses_as_history_unreadable(paths):
    # Step 4 leaves D-2 out, but the seen history reads every earlier file, D-2 included, so
    # step 7 refuses (Chintamani's correction to Claude's test plan).
    paths.combineoi(D12).write_bytes(b"not a zip at all")
    write(paths, D13, steady(5))
    write(paths, D14, steady(5))
    assert_refused(stage(paths, D14), D14, HISTORY_UNREADABLE)


def test_a_d_minus_2_dated_another_day_inside_is_left_out(paths):
    # read_session refuses it (ValueError); the history reads it fine. Left out, like a
    # missing D-2: S000, zero on D-1 and D-2, vanishes on D and alerts.
    zero = [spec(0, oi=0, futeq=0), *steady(5)[1:]]
    other = build_combineoi(paths.data / "..", dt.date(2026, 10, 9), zero)  # rows dated 9 Oct
    with zipfile.ZipFile(other) as src, zipfile.ZipFile(paths.combineoi(D12), "w") as dst:
        dst.writestr("combineoi_12102026.csv", src.read("combineoi_09102026.csv"))
    write(paths, D13, zero)
    write(paths, D14, steady(5)[1:])
    out = stage(paths, D14)
    assert out.status is StageStatus.CHECKED
    assert (Monitor.FO_LIST.value, Level.ALERT.value, isin(0)) in keys(out.findings)


def test_a_d_minus_2_outside_the_expiry_calendar_is_left_out(paths, tmp_path):
    exp_path = tmp_path / "expiries.csv"
    exp_path.write_text("date,kind,source\ncovered_from,coverage,2026-10-13\n"
                        "covered_to,coverage,2026-10-31\n2026-10-27,monthly_expiry,x\n",
                        encoding="utf-8")
    zero = [spec(0, oi=0, futeq=0), *steady(5)[1:]]
    write(paths, D12, zero)
    write(paths, D13, zero)
    write(paths, D14, steady(5)[1:])
    out = stage(paths, D14, load_expiries(exp_path))
    assert out.status is StageStatus.CHECKED
    assert (Monitor.FO_LIST.value, Level.ALERT.value, isin(0)) in keys(out.findings)


def test_a_broken_older_file_refuses_as_history_unreadable(paths):
    paths.combineoi(dt.date(2026, 10, 6)).write_bytes(b"not a zip at all")
    for d in (D12, D13, D14):
        write(paths, d, steady(5))
    assert_refused(stage(paths, D14), D14, HISTORY_UNREADABLE)


def test_a_run_with_a_broken_older_file_completes_with_the_monitors_refused(window):
    window.combineoi(dt.date(2026, 10, 6)).write_bytes(b"not a zip at all")
    assert runner.run_day(D13, window) is RunOutcome.COMPLETED
    with open_store(window) as store:
        assert store.stages_ran(D13)[MON] is StageStatus.REFUSED
        assert Refusal(D13, MON, "", HISTORY_UNREADABLE) in store.refusals(D13)


def corrupt_zip(path, day):
    """A real combineoi zip whose compressed data is damaged: reading it raises zlib.error."""
    rows = steady(300)
    header = ("Date,ISIN,Scrip Name,NSE Symbol,MWPL,Open Interest,"
              "Future Equivalent Open Interest,Limit for Next Day")
    stamp = day.strftime("%d-%b-%Y").upper()
    body = "\n".join([header] + [",".join([stamp, r["isin"], r["scrip_name"], r["symbol"],
                                           r["mwpl"], r["notional_oi"], r["futeq_oi"],
                                           r["headroom_shares"]]) for r in rows]) + "\n"
    member = f"combineoi_{day:%d%m%Y}.csv"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, body)
    raw = bytearray(path.read_bytes())
    start = 30 + len(member)
    raw[start + 10:start + 60] = bytes([0xFF]) * 50
    path.write_bytes(bytes(raw))


def test_a_d_minus_2_with_corrupt_compressed_data_refuses_as_history_unreadable(paths):
    corrupt_zip(paths.combineoi(D12), D12)
    write(paths, D13, steady(5))
    write(paths, D14, steady(5))
    assert_refused(stage(paths, D14), D14, HISTORY_UNREADABLE)


def test_an_older_file_the_parser_rejects_refuses_as_history_unreadable(paths):
    with zipfile.ZipFile(paths.combineoi(dt.date(2026, 10, 6)), "w") as z:
        z.writestr("combineoi_06102026.csv", "Date,ISIN\n06-OCT-2026,INE000Z01019\n")
    for d in (D12, D13, D14):
        write(paths, d, steady(5))
    assert_refused(stage(paths, D14), D14, HISTORY_UNREADABLE)


def test_an_older_file_with_corrupt_compressed_data_refuses_as_history_unreadable(paths):
    corrupt_zip(paths.combineoi(dt.date(2026, 10, 6)), dt.date(2026, 10, 6))
    for d in (D12, D13, D14):
        write(paths, d, steady(5))
    assert_refused(stage(paths, D14), D14, HISTORY_UNREADABLE)


def test_item_4_refusing_today_is_a_checked_stage_that_refuses_combineoi(paths):
    write(paths, D13, steady(20))
    write(paths, D14, steady(8))
    out = stage(paths, D14)
    assert out.status is StageStatus.CHECKED and out.refuses_combineoi


def test_a_broken_file_for_today_is_not_caught(paths):
    write(paths, D13, steady(5))
    paths.combineoi(D14).write_bytes(b"not a zip at all")
    with pytest.raises(zipfile.BadZipFile):
        stage(paths, D14)


# ================================================================ the wiring, end to end
# These need the stage and Claude's wiring; on the synthetic window (12-14 Oct 2026).


@pytest.fixture
def window(tmp_path):
    return synthetic_paths(tmp_path)


def test_a_normal_day_completes_and_stores_its_findings(window):
    assert runner.run_day(D13, window) is RunOutcome.COMPLETED
    expected = stage(window, D13)
    with open_store(window) as store:
        assert store.stages_ran(D13)[MON] is StageStatus.CHECKED
        assert keys(store.monitor_findings(D13)) == keys(expected.findings)
        assert store.measurements(D13) != ()


def test_the_first_window_day_refuses_only_the_monitors(window):
    # 9 Oct has no file: the monitors refuse, and every other stage still runs.
    assert runner.run_day(D12, window) is RunOutcome.COMPLETED
    with open_store(window) as store:
        assert store.stages_ran(D12)[MON] is StageStatus.REFUSED
        assert Refusal(D12, MON, "", PREVIOUS_MISSING) in store.refusals(D12)
        assert store.measurements(D12) != ()
        assert store.monitor_findings(D12) == ()


def cut_short(window):
    """D-1 (12 Oct) holds the window's stocks plus 15 more, so D (13 Oct) is 15 rows short."""
    extra = [spec(200 + i) for i in range(15)]
    build_combineoi(window.data, D12, window_rows_by_day()[D12] + extra)


def six_short(window):
    """D-1 (12 Oct) holds the window's stocks plus 6 more: item 4 notices on D (13 Oct), it
    does not refuse."""
    extra = [spec(300 + i) for i in range(6)]
    build_combineoi(window.data, D12, window_rows_by_day()[D12] + extra)


def test_a_day_with_an_item_4_notice_completes_and_stores_it(window):
    # The bug in 66d190d: the store refused a NOTICE that names no stock, so this run FAILED.
    six_short(window)
    assert runner.run_day(D13, window) is RunOutcome.COMPLETED
    with open_store(window) as store:
        found = store.monitor_findings(D13)
        assert [(f.level, f.isin) for f in found if f.monitor is Monitor.ROW_COUNT] == [
            (Level.NOTICE, None)]
        assert keys(found) == keys(stage(window, D13).findings)
        assert store.measurements(D13) != ()


def test_an_item_4_refusal_refuses_the_whole_run_and_keeps_the_findings(window):
    cut_short(window)
    assert runner.run_day(D13, window) is RunOutcome.REFUSED
    with open_store(window) as store:
        assert store.runs_for(D13)[-1].reason == COMBINEOI_REFUSED
        assert store.stages_ran(D13) == {MON: StageStatus.CHECKED}
        found = store.monitor_findings(D13)
        assert [f.level for f in found if f.monitor is Monitor.ROW_COUNT] == [Level.REFUSE]
        assert store.measurements(D13) == ()


def test_an_item_4_refusal_rerun_is_identical(window):
    cut_short(window)
    assert runner.run_day(D13, window) is RunOutcome.REFUSED
    assert runner.run_day(D13, window) is RunOutcome.REFUSED
    with open_store(window) as store:
        assert [r.outcome for r in store.runs_for(D13)] == [RunOutcome.REFUSED] * 2


def test_the_report_of_a_refused_run_shows_the_monitors_section(window):
    cut_short(window)
    runner.run_day(D13, window)
    text = report.render(D13, window)
    assert COMBINEOI_REFUSED in text
    assert "## 9. Data-quality monitors" in text
    assert "| item 4, row count | the file |" in text


def test_the_report_of_a_normal_day_has_section_9(window):
    runner.run_day(D13, window)
    assert "## 9. Data-quality monitors" in report.render(D13, window)


def test_the_report_of_the_first_window_day_says_refused_and_why(window):
    runner.run_day(D12, window)
    text = report.render(D12, window)
    assert f"Refused: {PREVIOUS_MISSING}." in text


def test_the_run_checksums_the_monitor_config_the_expiries_d_minus_2_and_the_history(window):
    sums = runner.input_checksums(window, D14, D13, D12)
    assert "monitors.yaml" in sums and "expiries.csv" in sums
    assert window.combineoi(D12).name in sums
    assert len(sums["combineoi_history"]) == 64      # one digest over every earlier combineoi


def test_the_history_digest_changes_when_an_earlier_file_does(window):
    first = runner.input_checksums(window, D14, D13, D12)["combineoi_history"]
    build_combineoi(window.data, D12, window_rows_by_day()[D12][:-1])
    assert runner.input_checksums(window, D14, D13, D12)["combineoi_history"] != first


def test_the_default_paths_point_at_the_config_files():
    p = runner.RunPaths.default()
    assert p.monitors_config.name == "monitors.yaml" and p.expiries.name == "expiries.csv"


# ================================================================ #030 addendum
# Every RunRefused raised after the monitors ran carries their outcome, and run_day() stores it
# before logging the refusal. Written by Claude on 18 Nov 2026, before the change.

def ghost_on_ban_list(window, day):
    """A banned symbol that is not in day's combineoi: the run refuses after the monitors ran
    (runner.compute_day step 3)."""
    ban_list = window.ban_list(day)
    lines = ban_list.read_text(encoding="utf-8").rstrip("\n").splitlines()
    ban_list.write_text("\n".join(lines + [f"{len(lines)},GHOSTCO"]) + "\n", encoding="utf-8")


def test_a_ban_list_refusal_carries_the_monitors_outcome(window):
    six_short(window)
    ghost_on_ban_list(window, D13)
    with pytest.raises(runner.RunRefused) as refused:
        runner.compute_day(window, D13, CAL, RULES)
    assert "GHOSTCO" in str(refused.value)
    assert refused.value.monitors == stage(window, D13)


def test_any_refusal_after_the_monitors_carries_their_outcome(window, monkeypatch):
    # Not only today's ban-list refusal: one added later is covered without remembering.
    def refuse(*_a, **_k):
        raise runner.RunRefused("a later refusal")
    monkeypatch.setattr(runner, "reconcile", refuse)
    with pytest.raises(runner.RunRefused) as refused:
        runner.compute_day(window, D13, CAL, RULES)
    assert str(refused.value) == "a later refusal"
    assert refused.value.monitors == stage(window, D13)


def test_a_refusal_before_the_monitors_ran_carries_nothing(window):
    window.combineoi(D13).unlink()
    with pytest.raises(runner.RunRefused) as refused:
        runner.compute_day(window, D13, CAL, RULES)
    assert refused.value.monitors is None


def test_an_item_4_refusal_still_carries_its_outcome(window):
    cut_short(window)
    with pytest.raises(runner.CombineoiRefused) as refused:
        runner.compute_day(window, D13, CAL, RULES)
    assert refused.value.monitors == stage(window, D13)
    assert refused.value.monitors.refuses_combineoi


def test_a_ban_list_refusal_keeps_the_findings(window):
    six_short(window)
    ghost_on_ban_list(window, D13)
    assert runner.run_day(D13, window) is RunOutcome.REFUSED
    expected = stage(window, D13)
    assert any(f.monitor is Monitor.ROW_COUNT and f.level is Level.NOTICE
               for f in expected.findings)
    with open_store(window) as store:
        assert "GHOSTCO" in store.runs_for(D13)[-1].reason
        assert store.stages_ran(D13) == {MON: StageStatus.CHECKED}
        assert keys(store.monitor_findings(D13)) == keys(expected.findings)
        assert store.refusals(D13) == ()
        assert store.measurements(D13) == ()


def test_a_ban_list_refusal_keeps_a_refused_monitors_outcome_and_its_reason(window):
    # 12 Oct is the window's first day: 9 Oct has no file, so the monitors refuse.
    ghost_on_ban_list(window, D12)
    assert runner.run_day(D12, window) is RunOutcome.REFUSED
    with open_store(window) as store:
        assert "GHOSTCO" in store.runs_for(D12)[-1].reason
        assert store.stages_ran(D12) == {MON: StageStatus.REFUSED}
        assert store.refusals(D12) == (Refusal(D12, MON, "", PREVIOUS_MISSING),)
        assert store.monitor_findings(D12) == ()
        assert store.measurements(D12) == ()


def test_a_run_refused_before_the_monitors_stores_nothing(window):
    window.combineoi(D13).unlink()
    assert runner.run_day(D13, window) is RunOutcome.REFUSED
    with open_store(window) as store:
        assert store.stages_ran(D13) == {}
        assert store.monitor_findings(D13) == ()
        assert store.refusals(D13) == ()


def test_a_failure_after_the_monitors_stores_nothing(window, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("a bug, not a finding")
    monkeypatch.setattr(runner, "reconcile", boom)
    with pytest.raises(RuntimeError):
        runner.run_day(D13, window)
    with open_store(window) as store:
        assert store.runs_for(D13)[-1].outcome is RunOutcome.FAILED
        assert store.stages_ran(D13) == {}
        assert store.monitor_findings(D13) == ()


def test_a_ban_list_refusal_rerun_is_identical(window):
    six_short(window)
    ghost_on_ban_list(window, D13)
    assert runner.run_day(D13, window) is RunOutcome.REFUSED
    with open_store(window) as store:
        first = keys(store.monitor_findings(D13))
    assert runner.run_day(D13, window) is RunOutcome.REFUSED
    with open_store(window) as store:
        assert [r.outcome for r in store.runs_for(D13)] == [RunOutcome.REFUSED] * 2
        assert keys(store.monitor_findings(D13)) == first
        assert store.stages_ran(D13) == {MON: StageStatus.CHECKED}


def test_the_report_of_a_ban_list_refusal_shows_its_reason_and_section_9(window):
    six_short(window)
    ghost_on_ban_list(window, D13)
    runner.run_day(D13, window)
    text = report.render(D13, window)
    assert "GHOSTCO" in text
    assert "## 9. Data-quality monitors" in text
    assert "| item 4, row count | the file |" in text


def test_the_report_of_a_ban_list_refusal_with_the_monitors_refused_says_why(window):
    ghost_on_ban_list(window, D12)
    runner.run_day(D12, window)
    text = report.render(D12, window)
    assert "GHOSTCO" in text
    assert f"Refused: {PREVIOUS_MISSING}." in text


def test_a_failure_storing_the_outcome_of_a_refused_run_is_logged_as_failed(window, monkeypatch):
    # Found by the mutation check: storing the findings can itself fail, and that is a bug,
    # logged FAILED and re-raised, never a REFUSED run with its findings silently lost.
    def boom(*_a, **_k):
        raise RuntimeError("the store failed")
    monkeypatch.setattr(runner, "write_monitors_only", boom)
    ghost_on_ban_list(window, D13)
    with pytest.raises(RuntimeError, match="the store failed"):
        runner.run_day(D13, window)
    with open_store(window) as store:
        run = store.runs_for(D13)[-1]
        assert run.outcome is RunOutcome.FAILED
        assert "the store failed" in run.reason
