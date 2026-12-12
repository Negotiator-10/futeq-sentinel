"""The report's FutEq OI section (#027 items 3 and 6 (a)), on the synthetic window. Plumbing,
by Claude, 17 Nov 2026, written before the section. The end-to-end tests need the stage and
its wiring; the two at the top need only the section.

Section 8, after "Checks passed", so no earlier section is renumbered.
"""

from __future__ import annotations

import pytest

from sentinel import report, runner
from sentinel.futeq import CAUSE_ABOVE_UPPER
from sentinel.futeq_join import MISSING_DELTA
from sentinel.futeq_result import BHAVCOPY, CONTRACT_DELTA, inputs_missing
from sentinel.report import NOT_RUN, StageView
from sentinel.store import RefusalStage, RunOutcome
from tests.test_runner_futeq import D13, contract, delta_line, write_inputs
from tests.test_runner import synthetic_paths

HEADING = "## 8. FutEq OI from public data"


def section(text: str) -> str:
    start = text.index(HEADING)
    rest = text[start + len(HEADING):]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


@pytest.fixture
def paths(tmp_path):
    return synthetic_paths(tmp_path)


def rendered(paths, **inputs):
    if inputs.get("files", True):
        inputs.pop("files", None)
        write_inputs(paths, **inputs)
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED
    return section(report.render(D13, paths))


# ---------------------------------------------------------------- the section alone

def test_a_stage_with_no_marker_is_not_run():
    out = report._futeq(StageView(RefusalStage.FUTEQ), {})
    assert out[0] == HEADING and NOT_RUN in out


def test_an_inconsistent_stage_says_so_and_shows_no_rows():
    out = report._futeq(StageView(RefusalStage.FUTEQ, inconsistent="something"), {})
    assert "Inconsistent: something." in out


# ---------------------------------------------------------------- end to end

def test_a_checked_day_gives_the_summary(paths):
    text = rendered(paths)
    assert "Inside the bound: 7 of 7." in text
    assert "Above the one-side line: 0 of 7." in text
    assert "Breaks: none." in text
    assert "Rounding allowance 5E-9 per share a side." in text
    assert "Lowest five netting shares:" in text and "Highest five netting shares:" in text
    assert "QUIETCO 0.5900" in text


def test_a_break_is_listed_with_its_first_cause(paths):
    text = rendered(paths, bhav={"HOLDCO": [contract("HOLDCO", 800000, kind="STO",
                                                     strike="100", option="CE")]},
                    deltas={"HOLDCO": [delta_line("HOLDCO", "0.10000000", strike="100",
                                                  option="CE")]})
    assert "Inside the bound: 6 of 7." in text
    assert "first cause" in text
    [row] = [line for line in text.splitlines() if line.startswith("| HOLDCO |")]
    assert CAUSE_ABOVE_UPPER in row


def test_a_not_computed_stock_is_listed_with_its_reason(paths):
    text = rendered(paths, deltas={"HOLDCO": None})
    assert "Inside the bound: 6 of 6." in text
    assert f"- HOLDCO: {MISSING_DELTA}." in text


def test_a_refused_day_says_refused_never_not_run_and_never_zero(paths):
    text = rendered(paths, files=False)
    assert f"Refused: {inputs_missing([BHAVCOPY, CONTRACT_DELTA])}." in text
    assert "Not run" not in text
    assert "0 of" not in text and "none" not in text.lower().split("refused")[0]


def test_the_refusals_section_lists_the_stage(paths):
    write_inputs(paths, deltas={"HOLDCO": None})
    runner.run_day(D13, paths)
    text = report.render(D13, paths)
    first = text[text.index("## 1. Refusals"):text.index("## 2.")]
    assert "**futeq** refused for 1 scrip(s): HOLDCO" in first
