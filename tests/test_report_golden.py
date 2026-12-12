"""Today's Markdown report, locked byte for byte (#034 item 8). Plumbing, by Claude, 20 Nov 2026,
written before the report was split into one document structure and two writers.

Each case below builds a day with the existing synthetic helpers, renders it with the real
report (no stand-ins), and compares the text with a committed file in
`tests/fixtures/report_golden/`. Every scrip, ISIN and figure comes from the synthetic window
and the made-up books in the runner tests: no real NSE value is in any golden file (the
`298b628` lesson), and `scripts/check_public_history.py` checks them like every other blob.

What is not compared, because it is not layout: the run ids, the run and alert times, the
input checksums (the test zips carry the time they were written), and the rules and calendar
checksums. Each is replaced by a placeholder, by its exact value read back from the store,
never by a pattern. The code version is fixed by patching `runner.code_version`.

What the files still depend on beyond the report code: `config/rules.yaml` (the footer's
assumed and unverified lists), `config/monitors.yaml` and the calendar. A change there is a
reason to re-record on purpose, never to edit a golden file by hand.

To re-record, on purpose only, after reading the diff it will make:

    SENTINEL_RECORD_GOLDEN=1 pytest tests/test_report_golden.py
"""

from __future__ import annotations

import dataclasses
import os
import shutil
from pathlib import Path

import pytest

from sentinel import report, runner
from sentinel.store import RunOutcome
from tests.test_report_stage_ran import rendered as stage_rendered
from tests.test_runner_futeq import contract, delta_line, write_inputs
from tests.test_runner import (
    COMPLETE, EMPTY_STATUS, HOLIDAY, NO_LIST, open_store, synthetic_paths,
)
from tests.test_runner_monitors import busy_three_days, cut_short
from tests.test_runner_penalty import write_cm
from tests.test_runner_row6 import CLOSE_OUT, FLAT_BOTH, HOLD, paths_for
from tests.test_runner_row7 import D12, D13, D14, QUIET, row7_paths
from sentinel.runlock import RunLock

GOLDEN = Path(__file__).parent / "fixtures" / "report_golden"
RECORD = os.environ.get("SENTINEL_RECORD_GOLDEN") == "1"
CODE = ("c0de" * 10, False)


def normalised(text: str, paths, day) -> str:
    """The rendered text with every value that is not layout replaced by a placeholder."""
    with open_store(paths) as store:
        runs = store.runs_for(day)
        alerts = store.alert_records(day)
    swaps: list[tuple[str, str]] = []
    for i, r in enumerate(runs, 1):
        swaps += [(r.run_id, f"<run-{i}>"), (r.run_id[:8], f"<run-{i}>"),
                  (r.started_at, f"<started-{i}>")]
        if r.finished_at:
            swaps.append((r.finished_at, f"<finished-{i}>"))
        swaps += [(sha, "<sha256>") for sha in r.input_checksums.values()]
        swaps += [(r.rules_checksum, "<rules-sha256>"),
                  (r.calendar_checksum, "<calendar-sha256>")]
    swaps += [(a.recorded_at, "<alert-time>") for a in alerts]
    swaps.append((report._sha256(paths.rules), "<rules-now-sha256>"))
    for old, new in swaps:                  # full ids before their 8-character prefixes
        text = text.replace(old, new)
    return text


def run_ok(paths, day):
    assert runner.run_day(day, paths) is RunOutcome.COMPLETED
    return paths


# ---------------------------------------------------------------- the cases
#
# Each returns (paths, day). Together they reach every state the report's sections can show:
# checked with and without findings, flat, none held, refused, not run, inconsistent, a refused
# run with and without the monitors' findings, and the footer's dirty, changed-rules and
# other-runs lines.


def synthetic_13_oct(tmp_path):
    return run_ok(synthetic_paths(tmp_path), COMPLETE), COMPLETE


def synthetic_14_oct(tmp_path):
    return run_ok(synthetic_paths(tmp_path), NO_LIST), NO_LIST


def refused_run_holiday(tmp_path):
    paths = synthetic_paths(tmp_path)
    assert runner.run_day(HOLIDAY, paths) is RunOutcome.REFUSED
    return paths, HOLIDAY


def refused_run_with_monitors(tmp_path):
    paths = synthetic_paths(tmp_path)
    cut_short(paths)
    assert runner.run_day(D13, paths) is RunOutcome.REFUSED
    return paths, D13


def row7_breach_priced(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    return run_ok(paths, D13), D13


def row7_breach_penalty_refused(tmp_path):
    return run_ok(row7_paths(tmp_path), D13), D13          # no CM file


def row7_breach_not_priced(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13, closes={"OTHERCO": ("50.00", "INE000O01010")})
    return run_ok(paths, D13), D13


def row7_refused(tmp_path):
    paths = row7_paths(tmp_path)
    paths.holders().unlink()
    return run_ok(paths, D13), D13


def row6_breach_with_base(tmp_path):
    paths = paths_for(tmp_path, book={D12: [("TMA", "C1", HOLD, 5)],
                                      D13: [("TMA", "C1", HOLD, 10)]})
    write_cm(paths, D13, closes={"HOLDCO": ("50.00", HOLD), "QUIETCO": ("100.00", QUIET)})
    return run_ok(paths, D13), D13


def flat_book(tmp_path):
    return run_ok(paths_for(tmp_path, book=FLAT_BOTH), D13), D13


def close_out(tmp_path):
    return run_ok(paths_for(tmp_path, book=CLOSE_OUT), D13), D13


def inconsistent_row7(tmp_path):
    paths, _ = stage_rendered(tmp_path, sql=["DELETE FROM stage_ran WHERE stage = 'row7'"])
    return paths, D13


def futeq_with_a_break(tmp_path):
    paths = synthetic_paths(tmp_path)
    write_inputs(paths, bhav={"HOLDCO": [contract("HOLDCO", 800000, kind="STO", strike="100",
                                                  option="CE")]},
                 deltas={"HOLDCO": [delta_line("HOLDCO", "0.10000000", strike="100",
                                               option="CE")]})
    return run_ok(paths, D13), D13


def futeq_not_computed(tmp_path):
    paths = synthetic_paths(tmp_path)
    write_inputs(paths, deltas={"HOLDCO": None})
    return run_ok(paths, D13), D13


def monitors_findings(tmp_path):
    paths = synthetic_paths(tmp_path, with_combineoi=False)
    busy_three_days(paths)
    return run_ok(paths, D14), D14


def footer_dirty_rules_changed_other_run(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "code_version", lambda: ("abc1234", True))
    paths = synthetic_paths(tmp_path)
    rules = tmp_path / "rules.yaml"
    shutil.copy(paths.rules, rules)
    paths = dataclasses.replace(paths, rules=rules)
    run_ok(paths, COMPLETE)
    with RunLock(paths.lock) as lock, open_store(paths) as store:
        later = store.start_run(COMPLETE, lock=lock, input_checksums={}, code_version="x",
                                dirty=False, rules_checksum="0" * 64, calendar_checksum="0" * 64,
                                rules_status=EMPTY_STATUS)
        store.finish_run(later.run_id, RunOutcome.FAILED, "simulated", lock=lock)
    rules.write_text(rules.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    return paths, COMPLETE


CASES = {f.__name__: f for f in (
    synthetic_13_oct, synthetic_14_oct, refused_run_holiday, refused_run_with_monitors,
    row7_breach_priced, row7_breach_penalty_refused, row7_breach_not_priced, row7_refused,
    row6_breach_with_base, flat_book, close_out, inconsistent_row7, futeq_with_a_break,
    futeq_not_computed, monitors_findings, footer_dirty_rules_changed_other_run,
)}


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_markdown_is_byte_identical_to_the_golden_file(name, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "code_version", lambda: CODE)
    case = CASES[name]
    paths, day = (case(tmp_path, monkeypatch) if "monkeypatch" in case.__code__.co_varnames
                  else case(tmp_path))
    text = normalised(report.render(day, paths), paths, day)
    golden = GOLDEN / f"{name}.md"
    if RECORD:
        GOLDEN.mkdir(parents=True, exist_ok=True)
        golden.write_bytes(text.encode("utf-8"))
        return
    assert golden.exists(), f"no golden file {golden.name}; record it on purpose (see the docstring)"
    assert text.encode("utf-8") == golden.read_bytes(), (
        f"{name}: the Markdown differs from {golden.name}")


def test_every_golden_file_has_a_case():
    """A golden file with no case would never be compared, and look like coverage."""
    assert sorted(p.stem for p in GOLDEN.glob("*.md")) == sorted(CASES)
