"""The circular watcher's plumbing (#031 and its addendum): the three append-only CSVs and their
loader, the CLI that appends to them, what a run records as under review, and the report's
circulars lines. Written by Claude on 18 Nov 2026, before the plumbing exists.

Every check and circular here is made up.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import pytest

from sentinel import circulars as C
from sentinel.calendar import load_calendar
from sentinel.circulars import (
    CHECKS_HEADER, IST, LOGGED_HEADER, NON_RULE_TARGETS, RESOLVED_HEADER, UNREADABLE, Check,
    CircularLog, CircularLogError, LoggedCircular, NewCircular, Resolution, ResolutionKind,
    Source, load_circular_log, record_check, record_resolution,
)
from sentinel.rules import load_rules

CAL = load_calendar()
RULE_PATHS = tuple(load_rules(warn=False))
BAN = "single_stock.ban.entry_utilisation"
NOW = dt.datetime(2026, 11, 18, 22, 0, tzinfo=IST)
T1 = "2026-11-18T19:30:00+05:30"
T2 = "2026-11-19T19:45:00+05:30"


def write_log(folder: Path, checks=(), logged=(), resolved=()) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, header, rows in (("checks.csv", CHECKS_HEADER, checks),
                               ("logged.csv", LOGGED_HEADER, logged),
                               ("resolved.csv", RESOLVED_HEADER, resolved)):
        with (folder / name).open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            w.writerows(rows)
    return folder


def load(folder, now=NOW):
    return load_circular_log(folder, rule_paths=RULE_PATHS, now=now)


THREE_QUIET = [(T1, "nse", "SURV99000", "nothing relevant"),
               (T1, "nse_clearing", "NCL/CMPT/99000", "nothing relevant"),
               (T1, "sebi", "SEBI/HO/MRD/X/P/CIR/2026/99", "nothing relevant")]
ONE_LOGGED_CHECK = [(T1, "nse", "SURV99001", "1 logged"),
                    (T1, "sebi", "SEBI/HO/MRD/X/P/CIR/2026/99", "nothing relevant")]
ONE_LOGGED = [(T1, "nse", "SURV99001", "2026-11-18", "2026-12-01", f"{BAN};calendar",
               "made up: the ban entry moves")]


# ================================================================ reading

def test_an_empty_log_is_three_headers(tmp_path):
    assert load(write_log(tmp_path)) == CircularLog((), (), ())


def test_a_quiet_check_reads_back_one_row_per_source(tmp_path):
    log = load(write_log(tmp_path, THREE_QUIET))
    at = dt.datetime(2026, 11, 18, 19, 30, tzinfo=IST)
    assert log.checks == (Check(at, Source.NSE, "SURV99000", 0),
                          Check(at, Source.NSE_CLEARING, "NCL/CMPT/99000", 0),
                          Check(at, Source.SEBI, "SEBI/HO/MRD/X/P/CIR/2026/99", 0))


def test_check_dates_are_per_source(tmp_path):
    checks = THREE_QUIET + [(T2, "nse", "SURV99002", "nothing relevant")]
    log = load(write_log(tmp_path, checks), now=NOW + dt.timedelta(days=1))
    assert log.check_dates(Source.NSE) == (dt.date(2026, 11, 18), dt.date(2026, 11, 19))
    assert log.check_dates(Source.SEBI) == (dt.date(2026, 11, 18),)


def test_a_check_date_is_the_date_in_india(tmp_path):
    # 00:30 IST on 19 Nov is 19:00 UTC on 18 Nov: the check is dated 19 Nov.
    log = load(write_log(tmp_path, [("2026-11-19T00:30:00+05:30", "nse", "SURV99000",
                                     "nothing relevant")]), now=NOW + dt.timedelta(days=1))
    assert log.check_dates(Source.NSE) == (dt.date(2026, 11, 19),)


def test_a_logged_circular_reads_back_whole(tmp_path):
    log = load(write_log(tmp_path, ONE_LOGGED_CHECK, ONE_LOGGED))
    assert log.circulars == (LoggedCircular(
        issuer=Source.NSE, number="SURV99001", circular_date=dt.date(2026, 11, 18),
        effective_date=dt.date(2026, 12, 1), summary="made up: the ban entry moves",
        targets=(BAN, "calendar"), checked_at=dt.datetime(2026, 11, 18, 19, 30, tzinfo=IST)),)
    assert log.checks[0].logged == 1


def test_an_empty_effective_date_is_none(tmp_path):
    row = ONE_LOGGED[0][:4] + ("",) + ONE_LOGGED[0][5:]
    assert load(write_log(tmp_path, ONE_LOGGED_CHECK, [row])).circulars[0].effective_date is None


def test_each_non_rule_target_is_accepted(tmp_path):
    assert NON_RULE_TARGETS == ("calendar", "expiries", "file_formats")
    row = ONE_LOGGED[0][:5] + (";".join(NON_RULE_TARGETS),) + ONE_LOGGED[0][6:]
    assert load(write_log(tmp_path, ONE_LOGGED_CHECK, [row])).circulars[0].targets == NON_RULE_TARGETS


def test_resolutions_read_back_in_order(tmp_path):
    resolved = [("2026-11-18T20:00:00+05:30", "SURV99001", "no_change", "index options only"),
                ("2026-11-18T21:00:00+05:30", "SURV99001", "applied", "")]
    log = load(write_log(tmp_path, ONE_LOGGED_CHECK, ONE_LOGGED, resolved))
    assert [(r.kind, r.reason) for r in log.resolutions] == [
        (ResolutionKind.NO_CHANGE, "index options only"), (ResolutionKind.APPLIED, "")]
    assert log.resolutions[0] == Resolution("SURV99001", ResolutionKind.NO_CHANGE,
                                            "index options only",
                                            dt.datetime(2026, 11, 18, 20, 0, tzinfo=IST))


def test_the_real_log_loads():
    # The committed files in docs/circulars/ always load, whatever they hold.
    load_circular_log(rule_paths=RULE_PATHS)


# ================================================================ refusing a broken log

def refuses(tmp_path, match, checks=(), logged=(), resolved=(), now=NOW):
    with pytest.raises(CircularLogError, match=match):
        load(write_log(tmp_path, checks, logged, resolved), now=now)


@pytest.mark.parametrize("name", ["checks.csv", "logged.csv", "resolved.csv"])
def test_a_missing_file_is_refused(tmp_path, name):
    (write_log(tmp_path) / name).unlink()
    with pytest.raises(CircularLogError, match=name):
        load(tmp_path)


@pytest.mark.parametrize("name", ["checks.csv", "logged.csv", "resolved.csv"])
def test_a_wrong_header_is_refused(tmp_path, name):
    p = write_log(tmp_path) / name
    p.write_text(p.read_text(encoding="utf-8").replace(",", ";", 1), encoding="utf-8")
    with pytest.raises(CircularLogError, match="header"):
        load(tmp_path)


def test_a_short_row_is_refused(tmp_path):
    refuses(tmp_path, "fields", [(T1, "nse", "SURV99000")])


def test_a_long_row_is_refused(tmp_path):
    refuses(tmp_path, "fields", [(T1, "nse", "SURV99000", "nothing relevant", "extra")])


@pytest.mark.parametrize("row, match", [
    ((T1, "bse", "X", "nothing relevant"), "source"),
    ((T1, "nse", "  ", "nothing relevant"), "newest"),
    ((T1, "nse", "SURV99000", "nothing"), "result"),
    ((T1, "nse", "SURV99000", "0 logged"), "result"),
    ((T1, "nse", "SURV99000", "2 circulars"), "result"),
    (("2026-11-18T19:30:00", "nse", "SURV99000", "nothing relevant"), "\\+05:30"),
    (("2026-11-18T14:00:00+00:00", "nse", "SURV99000", "nothing relevant"), "\\+05:30"),
    (("18-11-2026 19:30", "nse", "SURV99000", "nothing relevant"), "checked_at"),
])
def test_a_bad_check_row_is_refused(tmp_path, row, match):
    refuses(tmp_path, match, [row])


def test_a_check_in_the_future_is_refused(tmp_path):
    # No backdating, and no forward-dating either: a check is stamped when it is made.
    refuses(tmp_path, "future", THREE_QUIET, now=NOW.replace(hour=19, minute=0))


def test_checks_out_of_time_order_are_refused(tmp_path):
    refuses(tmp_path, "order", [(T2, "nse", "SURV99002", "nothing relevant"),
                                (T1, "nse", "SURV99000", "nothing relevant")],
            now=NOW + dt.timedelta(days=1))


def test_one_source_twice_in_one_check_is_refused(tmp_path):
    refuses(tmp_path, "twice", [(T1, "nse", "SURV99000", "nothing relevant")] * 2)


def test_a_count_with_too_few_logged_rows_is_refused(tmp_path):
    refuses(tmp_path, "1 logged", ONE_LOGGED_CHECK, [])


def test_nothing_relevant_with_a_logged_row_is_refused(tmp_path):
    refuses(tmp_path, "nothing relevant", THREE_QUIET, ONE_LOGGED)


def test_a_circular_logged_at_no_check_is_refused(tmp_path):
    row = (T2,) + ONE_LOGGED[0][1:]
    refuses(tmp_path, "no check", ONE_LOGGED_CHECK, [row])


def test_a_circular_from_a_source_not_looked_at_is_refused(tmp_path):
    checks = [(T1, "sebi", "SEBI/HO/MRD/X/P/CIR/2026/99", "nothing relevant")]
    refuses(tmp_path, "nse", checks, ONE_LOGGED)


def logged_with(**change):
    fields = dict(zip(LOGGED_HEADER, ONE_LOGGED[0]))
    fields.update(change)
    return [tuple(fields[h] for h in LOGGED_HEADER)]


@pytest.mark.parametrize("change, match", [
    ({"targets": "single_stock.ban.made_up"}, "target"),
    ({"targets": ""}, "target"),
    ({"targets": f"{BAN};{BAN}"}, "twice"),
    ({"targets": "Calendar"}, "target"),
    ({"number": ""}, "number"),
    ({"number": "SURV 99001"}, "number"),
    ({"circular_date": "2026-11-19"}, "after"),
    ({"circular_date": "18-11-2026"}, "circular_date"),
    ({"effective_date": "1 Dec 2026"}, "effective_date"),
    ({"summary": "  "}, "summary"),
    ({"issuer": "bse"}, "issuer"),
])
def test_a_bad_logged_row_is_refused(tmp_path, change, match):
    refuses(tmp_path, match, ONE_LOGGED_CHECK, logged_with(**change))


def test_a_number_logged_twice_is_refused(tmp_path):
    check = [(T1, "nse", "SURV99001", "2 logged")]
    refuses(tmp_path, "logged twice", check, ONE_LOGGED * 2)


@pytest.mark.parametrize("row, match", [
    (("2026-11-18T20:00:00+05:30", "SURV99001", "done", ""), "kind"),
    (("2026-11-18T20:00:00+05:30", "SURV99001", "no_change", "  "), "reason"),
    (("2026-11-18T20:00:00+05:30", "", "applied", ""), "number"),
    (("2026-11-18T20:00:00", "SURV99001", "applied", ""), "\\+05:30"),
    (("2026-11-18T23:00:00+05:30", "SURV99001", "applied", ""), "future"),
])
def test_a_bad_resolution_is_refused(tmp_path, row, match):
    refuses(tmp_path, match, ONE_LOGGED_CHECK, ONE_LOGGED, [row])


def test_resolutions_out_of_time_order_are_refused(tmp_path):
    refuses(tmp_path, "order", ONE_LOGGED_CHECK, ONE_LOGGED,
            [("2026-11-18T21:00:00+05:30", "SURV99001", "applied", ""),
             ("2026-11-18T20:00:00+05:30", "SURV99001", "applied", "")])


def test_a_resolution_for_a_number_never_logged_loads(tmp_path):
    # Not the loader's to refuse: review_state() reports it as NEVER_LOGGED (#031 item 4).
    log = load(write_log(tmp_path, THREE_QUIET, [],
                         [("2026-11-18T20:00:00+05:30", "SURV99009", "applied", "")]))
    assert [r.number for r in log.resolutions] == ["SURV99009"]


# ================================================================ appending (the CLI's writers)

NEW = NewCircular(Source.NSE, "SURV99001", dt.date(2026, 11, 18), dt.date(2026, 12, 1),
                  (BAN, "calendar"), "made up: the ban entry moves")


def test_record_check_appends_one_row_per_source_stamped_now(tmp_path):
    folder = write_log(tmp_path)
    at = NOW.replace(hour=19, minute=30, second=12, microsecond=345)
    record_check(folder, {Source.NSE: "SURV99000", Source.SEBI: "SEBI/X/2026/99"}, (),
                 rule_paths=RULE_PATHS, now=at)
    log = load(folder)
    stamp = at.replace(microsecond=0)
    assert log.checks == (Check(stamp, Source.NSE, "SURV99000", 0),
                          Check(stamp, Source.SEBI, "SEBI/X/2026/99", 0))


def test_record_check_writes_its_circulars_and_their_count_together(tmp_path):
    folder = write_log(tmp_path)
    record_check(folder, {Source.NSE: "SURV99001"}, (NEW,), rule_paths=RULE_PATHS,
                 now=NOW.replace(hour=19))
    log = load(folder)
    assert log.checks[0].logged == 1
    assert [(c.number, c.targets) for c in log.circulars] == [("SURV99001", (BAN, "calendar"))]


def test_a_second_check_appends_after_the_first(tmp_path):
    folder = write_log(tmp_path)
    record_check(folder, {Source.NSE: "SURV99000"}, (), rule_paths=RULE_PATHS,
                 now=NOW.replace(hour=19))
    record_check(folder, {Source.NSE: "SURV99002"}, (), rule_paths=RULE_PATHS, now=NOW)
    assert [c.newest_seen for c in load(folder).checks] == ["SURV99000", "SURV99002"]


@pytest.mark.parametrize("sources, circulars, match", [
    ({}, (), "at least one source"),
    ({Source.SEBI: "SEBI/X/2026/99"}, (NEW,), "nse"),                     # issuer not looked at
    ({Source.NSE: "SURV99001"}, (NewCircular(Source.NSE, "SURV99001", dt.date(2026, 11, 18), None,
                                             ("single_stock.ban.made_up",), "x"),), "target"),
    ({Source.NSE: ""}, (), "newest"),
])
def test_a_bad_check_writes_nothing(tmp_path, sources, circulars, match):
    folder = write_log(tmp_path)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    with pytest.raises(CircularLogError, match=match):
        record_check(folder, sources, circulars, rule_paths=RULE_PATHS, now=NOW)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_a_check_on_a_broken_log_writes_nothing(tmp_path):
    folder = write_log(tmp_path, ONE_LOGGED_CHECK, [])          # already inconsistent
    before = (folder / "checks.csv").read_bytes()
    with pytest.raises(CircularLogError):
        record_check(folder, {Source.NSE: "SURV99002"}, (), rule_paths=RULE_PATHS, now=NOW)
    assert (folder / "checks.csv").read_bytes() == before


def test_record_resolution_appends_one_row(tmp_path):
    folder = write_log(tmp_path, ONE_LOGGED_CHECK, ONE_LOGGED)
    record_resolution(folder, "SURV99001", ResolutionKind.NO_CHANGE, "index options only",
                      rule_paths=RULE_PATHS, now=NOW)
    assert load(folder).resolutions == (Resolution(
        "SURV99001", ResolutionKind.NO_CHANGE, "index options only", NOW),)


def test_a_no_change_without_a_reason_writes_nothing(tmp_path):
    folder = write_log(tmp_path, ONE_LOGGED_CHECK, ONE_LOGGED)
    with pytest.raises(CircularLogError, match="reason"):
        record_resolution(folder, "SURV99001", ResolutionKind.NO_CHANGE, " ",
                          rule_paths=RULE_PATHS, now=NOW)
    assert load(folder).resolutions == ()


# ================================================================ what a run records

def reading(tmp_path, text="nothing read yet\n"):
    p = tmp_path / "READING.md"
    p.write_text(text, encoding="utf-8")
    return p


def test_under_review_now_is_review_states_targets(tmp_path):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, ONE_LOGGED)
    got = C.under_review_now(folder, reading(tmp_path), RULE_PATHS, now=NOW)
    assert got == ("calendar", BAN)


def test_an_accepted_resolution_leaves_nothing_under_review(tmp_path):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, ONE_LOGGED,
                       [("2026-11-18T20:00:00+05:30", "SURV99001", "applied", "")])
    got = C.under_review_now(folder, reading(tmp_path, "- SURV99001, read.\n"), RULE_PATHS, now=NOW)
    assert got == ()


def test_an_unreadable_log_records_the_marker_not_an_empty_list(tmp_path):
    # #031 addendum item 4: an empty list would say "nothing under review".
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, [])
    assert C.under_review_now(folder, reading(tmp_path), RULE_PATHS, now=NOW) == (UNREADABLE,)
    assert UNREADABLE == "circular_log_unreadable"


def test_a_missing_reading_file_is_unreadable_too(tmp_path):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, ONE_LOGGED)
    assert C.under_review_now(folder, tmp_path / "nope.md", RULE_PATHS, now=NOW) == (UNREADABLE,)


# ================================================================ the report's circulars lines

D16, D19 = dt.date(2026, 10, 16), dt.date(2026, 10, 19)
OCT16_EVENING = "2026-10-16T19:30:00+05:30"


def lines(tmp_path, day, checks=(), tracked_from=dt.date(2026, 10, 12), folder=None):
    folder = folder or write_log(tmp_path / "log", checks)
    return C.header_lines(day, CAL, folder, rule_paths=RULE_PATHS, tracked_from=tracked_from,
                          warn_after=1, now=NOW)


def quiet(at, sources=("nse", "nse_clearing", "sebi")):
    return [(at, s, "X1", "nothing relevant") for s in sources]


def test_every_source_checked_for_d_is_one_line(tmp_path):
    assert lines(tmp_path, D16, quiet(OCT16_EVENING)) == [
        "Circulars: checked for this session (NSE, NSE Clearing, SEBI)."]


def test_a_stale_source_says_since_when_and_how_many(tmp_path):
    checks = quiet(OCT16_EVENING) + quiet("2026-10-19T19:30:00+05:30", ("nse", "sebi"))
    assert lines(tmp_path, D19, checks) == [
        "Circulars: checked for this session (NSE, SEBI).",
        "**NSE Clearing circulars not checked since 2026-10-16** (1 session missed)."]


def test_the_plural_is_right(tmp_path):
    got = lines(tmp_path, dt.date(2026, 10, 21), quiet(OCT16_EVENING))
    assert got == ["**NSE circulars not checked since 2026-10-16** (2 sessions missed).",
                   "**NSE Clearing circulars not checked since 2026-10-16** (2 sessions missed).",
                   "**SEBI circulars not checked since 2026-10-16** (2 sessions missed)."]


def test_a_source_never_checked_says_since_tracking_began(tmp_path):
    got = lines(tmp_path, D16, quiet(OCT16_EVENING, ("nse", "sebi")), tracked_from=dt.date(2026, 10, 15))
    assert got == ["Circulars: checked for this session (NSE, SEBI).",
                   "**NSE Clearing circulars not checked since tracking began on 2026-10-15** "
                   "(2 sessions missed)."]


def test_before_tracking_began_says_not_tracked(tmp_path):
    assert lines(tmp_path, D16, (), tracked_from=dt.date(2026, 10, 19)) == [
        "Circulars: not tracked for this date (the check log begins on 2026-10-19)."]


def test_with_no_start_date_says_not_tracked(tmp_path):
    assert lines(tmp_path, D16, quiet(OCT16_EVENING), tracked_from=None) == [
        "Circulars: not tracked (circulars.tracked_from in config/monitors.yaml is not set)."]


def test_an_unreadable_log_says_so_and_why(tmp_path):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, [])
    got = lines(tmp_path, D16, folder=folder)
    assert len(got) == 1 and got[0].startswith("**Circular check log unreadable:** ")
    assert "1 logged" in got[0]


def test_under_review_lines_name_each_target_its_circular_and_effective_date(tmp_path):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, ONE_LOGGED)
    got = C.review_lines(("calendar", BAN), folder, RULE_PATHS, now=NOW)
    assert got == [
        "**Under review in this run:** `calendar` (SURV99001, effective 2026-12-01); "
        f"`{BAN}` (SURV99001, effective 2026-12-01)."]


def test_no_effective_date_says_none_stated(tmp_path):
    row = ONE_LOGGED[0][:4] + ("",) + ONE_LOGGED[0][5:]
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, [row])
    got = C.review_lines((BAN,), folder, RULE_PATHS, now=NOW)
    assert got == [f"**Under review in this run:** `{BAN}` (SURV99001, no effective date stated)."]


def test_nothing_under_review_is_said(tmp_path):
    assert C.review_lines((), write_log(tmp_path / "log"), RULE_PATHS, now=NOW) == [
        "Under review in this run: nothing."]


def test_a_target_whose_circular_has_since_closed_is_still_named(tmp_path):
    # The run recorded it; the log no longer has it open. Say what the run used.
    got = C.review_lines((BAN,), write_log(tmp_path / "log"), RULE_PATHS, now=NOW)
    assert got == [f"**Under review in this run:** `{BAN}`."]


def test_the_unreadable_marker_is_said_plainly(tmp_path):
    got = C.review_lines((UNREADABLE,), write_log(tmp_path / "log"), RULE_PATHS, now=NOW)
    assert got == ["**Under review in this run: unknown**, the circular check log was unreadable "
                   "when the run started."]


# ================================================================ the CLI

def cli(folder, *argv, now=NOW, tracked_from=dt.date(2026, 10, 12), reading_path=None):
    return C.main(list(argv), directory=folder, now=now, tracked_from=tracked_from,
                  reading=reading_path)


def test_cli_check_with_nothing_relevant(tmp_path):
    folder = write_log(tmp_path / "log")
    assert cli(folder, "check", "--nse", "SURV99000", "--nse-clearing", "NCL/1", "--sebi", "S/1") == 0
    assert [(c.source, c.logged) for c in load(folder).checks] == [
        (Source.NSE, 0), (Source.NSE_CLEARING, 0), (Source.SEBI, 0)]


def test_cli_check_with_a_circular(tmp_path):
    folder = write_log(tmp_path / "log")
    assert cli(folder, "check", "--nse", "SURV99001",
               "--circular", "nse", "SURV99001", "2026-11-18", "2026-12-01", f"{BAN};calendar",
               "made up: the ban entry moves") == 0
    log = load(folder)
    assert log.checks[0].logged == 1 and log.circulars[0].targets == (BAN, "calendar")


def test_cli_check_with_no_effective_date(tmp_path):
    folder = write_log(tmp_path / "log")
    assert cli(folder, "check", "--nse", "SURV99001",
               "--circular", "nse", "SURV99001", "2026-11-18", "-", "calendar", "made up") == 0
    assert load(folder).circulars[0].effective_date is None


def test_cli_refuses_a_bad_check_and_writes_nothing(tmp_path, capsys):
    folder = write_log(tmp_path / "log")
    assert cli(folder, "check", "--nse", "SURV99001",
               "--circular", "nse", "SURV99001", "2026-11-18", "-", "single_stock.made_up", "x") == 2
    assert "target" in capsys.readouterr().err
    assert load(folder).checks == ()


def test_cli_resolve(tmp_path):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, ONE_LOGGED)
    assert cli(folder, "resolve", "SURV99001", "no_change", "--reason", "index options only") == 0
    assert load(folder).resolutions[0].kind is ResolutionKind.NO_CHANGE


def test_cli_status_prints_each_sources_staleness_and_whats_under_review(tmp_path, capsys):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, ONE_LOGGED)
    assert cli(folder, "status", "2026-11-18", reading_path=reading(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "Circulars: checked for this session (NSE, SEBI)." in out
    assert "**NSE Clearing circulars not checked since tracking began on 2026-10-12**" in out
    assert f"`{BAN}` (SURV99001, effective 2026-12-01)" in out


def test_cli_status_reminds_to_set_tracked_from(tmp_path, capsys):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, ONE_LOGGED)
    assert cli(folder, "status", "2026-11-18", tracked_from=None, reading_path=reading(tmp_path)) == 0
    assert ("set circulars.tracked_from in config/monitors.yaml to 2026-11-18, the session the "
            "first check covers") in capsys.readouterr().out


def test_cli_status_on_an_unreadable_log_says_so(tmp_path, capsys):
    folder = write_log(tmp_path / "log", ONE_LOGGED_CHECK, [])
    assert cli(folder, "status", "2026-11-18", reading_path=reading(tmp_path)) == 0
    assert "**Circular check log unreadable:** " in capsys.readouterr().out


def test_cli_usage_error_is_exit_1(tmp_path, capsys):
    assert cli(write_log(tmp_path / "log"), "frobnicate") == 1


def test_a_day_staleness_cannot_judge_says_so_instead_of_crashing(tmp_path):
    # A refused run's page is rendered for a holiday too; staleness() refuses a day with no
    # session, and the report must still render.
    got = lines(tmp_path, dt.date(2026, 10, 20), quiet(OCT16_EVENING))
    assert got == ["Circulars: not judged for 2026-10-20 (2026-10-20 has no session, so it has "
                   "no report to judge)."]
