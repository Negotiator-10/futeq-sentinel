"""The circular watcher in the run and the report (#031 and its addendum): under_review in the
run log, the log's checksums, the header's circulars lines and the footer. Written by Claude on
18 Nov 2026, before the wiring. On the synthetic window (12-14 Oct 2026); every check and
circular is made up.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import yaml

from sentinel import report, runner
from sentinel.circulars import UNREADABLE
from sentinel.monitor_config import DEFAULT_MONITOR_CONFIG_PATH
from sentinel.runner import REPO_ROOT, RunPaths
from sentinel.store import RunOutcome
from tests.test_circular_log import ONE_LOGGED, ONE_LOGGED_CHECK, write_log
from tests.test_runner import COMPLETE, open_store, synthetic_paths
from tests.test_runner_monitors import cut_short

BAN = "single_stock.ban.entry_utilisation"
D12, D13 = dt.date(2026, 10, 12), dt.date(2026, 10, 13)


def with_tracking(paths, tmp_path, tracked_from):
    raw = yaml.safe_load(DEFAULT_MONITOR_CONFIG_PATH.read_text(encoding="utf-8"))
    raw["circulars"]["tracked_from"]["value"] = tracked_from
    cfg = tmp_path / "monitors_tracked.yaml"
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return dataclasses.replace(paths, monitors_config=cfg)


def under_review(paths, day):
    with open_store(paths) as store:
        return store.runs_for(day)[-1].rules_status["under_review"]


# ================================================================ paths

def test_the_default_paths_point_at_the_committed_log_and_reading():
    p = RunPaths.default()
    assert p.circulars == REPO_ROOT / "docs" / "circulars"
    assert p.reading == REPO_ROOT / "docs" / "READING.md"


def test_the_synthetic_paths_have_their_own_empty_log(tmp_path):
    p = synthetic_paths(tmp_path)
    assert p.circulars.parent == tmp_path and p.reading.parent == tmp_path
    assert sorted(f.name for f in p.circulars.iterdir()) == ["checks.csv", "logged.csv", "resolved.csv"]


# ================================================================ the run log

def test_a_run_with_no_circulars_has_nothing_under_review(tmp_path):
    paths = synthetic_paths(tmp_path)
    assert runner.run_day(COMPLETE, paths) is RunOutcome.COMPLETED
    assert under_review(paths, COMPLETE) == ()


def test_an_open_circulars_targets_are_under_review_in_the_run_log(tmp_path):
    paths = synthetic_paths(tmp_path)
    write_log(paths.circulars, ONE_LOGGED_CHECK, ONE_LOGGED)
    assert runner.run_day(COMPLETE, paths) is RunOutcome.COMPLETED
    assert under_review(paths, COMPLETE) == ("calendar", BAN)


def test_an_accepted_resolution_clears_it(tmp_path):
    paths = synthetic_paths(tmp_path)
    write_log(paths.circulars, ONE_LOGGED_CHECK, ONE_LOGGED,
              [("2026-11-18T20:00:00+05:30", "SURV99001", "applied", "")])
    paths.reading.write_text("- SURV99001, read.\n", encoding="utf-8")
    runner.run_day(COMPLETE, paths)
    assert under_review(paths, COMPLETE) == ()


def test_an_unreadable_log_never_blocks_the_run(tmp_path):
    # #031 item 5 and addendum item 4: the run completes, and the run log says "unknown".
    paths = synthetic_paths(tmp_path)
    write_log(paths.circulars, ONE_LOGGED_CHECK, [])                # says 1 logged, has none
    assert runner.run_day(COMPLETE, paths) is RunOutcome.COMPLETED
    assert under_review(paths, COMPLETE) == (UNREADABLE,)
    with open_store(paths) as store:
        assert store.measurements(COMPLETE) != ()


def test_a_refused_run_records_under_review_too(tmp_path):
    paths = synthetic_paths(tmp_path)
    write_log(paths.circulars, ONE_LOGGED_CHECK, ONE_LOGGED)
    cut_short(paths)
    assert runner.run_day(D13, paths) is RunOutcome.REFUSED
    assert under_review(paths, D13) == ("calendar", BAN)


def test_the_run_checksums_the_three_csvs_and_reading(tmp_path):
    paths = synthetic_paths(tmp_path)
    sums = runner.input_checksums(paths, COMPLETE, None)
    for name in ("checks.csv", "logged.csv", "resolved.csv", "READING.md"):
        assert len(sums[name]) == 64, name


# ================================================================ the report

def first_section(text):
    return text.index("\n## ")


def test_the_header_says_not_tracked_before_the_start_date_is_set(tmp_path):
    paths = synthetic_paths(tmp_path)
    paths = with_tracking(paths, tmp_path, None)
    runner.run_day(COMPLETE, paths)
    text = report.render(COMPLETE, paths)
    line = "Circulars: not tracked (circulars.tracked_from in config/monitors.yaml is not set)."
    assert line in text and text.index(line) < first_section(text)


def test_the_header_names_a_stale_source(tmp_path):
    paths = with_tracking(synthetic_paths(tmp_path), tmp_path, D12)
    write_log(paths.circulars, [("2026-10-12T19:30:00+05:30", s, "X1", "nothing relevant")
                                for s in ("nse", "nse_clearing", "sebi")]
              + [("2026-10-13T19:30:00+05:30", s, "X2", "nothing relevant")
                 for s in ("nse", "sebi")])
    runner.run_day(D13, paths)
    text = report.render(D13, paths)
    assert "Circulars: checked for this session (NSE, SEBI)." in text
    stale = "**NSE Clearing circulars not checked since 2026-10-12** (1 session missed)."
    assert stale in text and text.index(stale) < first_section(text)


def test_the_header_names_whats_under_review(tmp_path):
    paths = synthetic_paths(tmp_path)
    write_log(paths.circulars, ONE_LOGGED_CHECK, ONE_LOGGED)
    runner.run_day(COMPLETE, paths)
    text = report.render(COMPLETE, paths)
    line = ("**Under review in this run:** `calendar` (SURV99001, effective 2026-12-01); "
            f"`{BAN}` (SURV99001, effective 2026-12-01).")
    assert line in text and text.index(line) < first_section(text)


def test_the_header_says_nothing_is_under_review(tmp_path):
    paths = synthetic_paths(tmp_path)
    runner.run_day(COMPLETE, paths)
    assert "Under review in this run: nothing." in report.render(COMPLETE, paths)


def test_the_footer_lists_the_rules_under_review(tmp_path):
    paths = synthetic_paths(tmp_path)
    write_log(paths.circulars, ONE_LOGGED_CHECK, ONE_LOGGED)
    runner.run_day(COMPLETE, paths)
    text = report.render(COMPLETE, paths)
    assert f"- rules under review, a logged circular open: calendar, {BAN}" in text


def test_the_footer_says_none_under_review(tmp_path):
    paths = synthetic_paths(tmp_path)
    runner.run_day(COMPLETE, paths)
    assert "- rules under review, a logged circular open: none" in report.render(COMPLETE, paths)


def test_the_refused_page_carries_the_circulars_lines(tmp_path):
    paths = with_tracking(synthetic_paths(tmp_path), tmp_path, None)
    write_log(paths.circulars, ONE_LOGGED_CHECK, ONE_LOGGED)
    cut_short(paths)
    runner.run_day(D13, paths)
    text = report.render(D13, paths)
    assert "Circulars: not tracked" in text
    assert "**Under review in this run:** `calendar`" in text


def test_an_unreadable_log_shows_in_the_header_and_the_report_still_renders(tmp_path):
    paths = with_tracking(synthetic_paths(tmp_path), tmp_path, D12)
    write_log(paths.circulars, ONE_LOGGED_CHECK, [])
    runner.run_day(COMPLETE, paths)
    text = report.render(COMPLETE, paths)
    assert "**Circular check log unreadable:** " in text
    assert "**Under review in this run: unknown**" in text
    assert "## 9. Data-quality monitors" in text
