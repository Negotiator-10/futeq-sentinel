"""The report's section 9, the data-quality monitors (#030 item 5). Plumbing, by Claude, 18 Nov
2026. The tests at the top need only the section; the end-to-end ones, in
tests/test_runner_monitors.py, need the stage and the wiring.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sentinel import report
from sentinel.monitor_types import Finding, Level, Monitor
from sentinel.report import MONITORS_HEADING, NO_FINDINGS, NOT_RUN, StageView
from sentinel.runner import MonitorsOutcome
from sentinel.store import Refusal, RefusalStage, StageStatus

DAY = dt.date(2026, 10, 13)
MON = RefusalStage.MONITORS


def view(status, findings=None, refusals=()):
    return StageView(MON, outcome=MonitorsOutcome(DAY, status, findings, refusals))


def test_a_stage_with_no_marker_is_not_run():
    out = report._monitors(StageView(MON))
    assert out[0] == MONITORS_HEADING and NOT_RUN in out


def test_an_inconsistent_stage_says_so():
    assert "Inconsistent: x." in report._monitors(StageView(MON, inconsistent="x"))


def test_a_refused_stage_says_refused_and_why_never_no_findings():
    out = report._monitors(view(StageStatus.REFUSED, None,
                                (Refusal(DAY, MON, "", "inputs missing: combineoi for the previous session"),)))
    assert "Refused: inputs missing: combineoi for the previous session." in out
    assert NO_FINDINGS not in out


def test_a_checked_stage_with_nothing_found_says_so():
    assert NO_FINDINGS in report._monitors(view(StageStatus.CHECKED, ()))


def test_findings_are_grouped_refuse_alert_notice_with_monitor_stock_and_reason():
    findings = (
        Finding(Monitor.FO_LIST, Level.NOTICE, "INE000B01012", "BBB", "BBB returned to the list"),
        Finding(Monitor.FUTEQ_JUMP, Level.ALERT, "INE000A01011", "AAA", "moved 13 pts",
                Decimal("13")),
        Finding(Monitor.ROW_COUNT, Level.REFUSE, None, None, "11 fewer rows"),
    )
    out = report._monitors(view(StageStatus.CHECKED, findings))
    text = "\n".join(out)
    assert "Findings: refuse 1, alert 1, notice 1." in text
    assert text.index("**Refuse**") < text.index("**Alert**") < text.index("**Notice**")
    assert "| item 4, row count | the file | 11 fewer rows |" in text
    assert "| item 2, FutEq OI jump | AAA | moved 13 pts |" in text
    assert "| item 7, F&O list | BBB | BBB returned to the list |" in text


def test_a_level_with_no_findings_gets_no_heading():
    out = report._monitors(view(StageStatus.CHECKED, (
        Finding(Monitor.FO_LIST, Level.NOTICE, "INE000B01012", "BBB", "renamed"),)))
    text = "\n".join(out)
    assert "**Notice**" in text and "**Alert**" not in text and "**Refuse**" not in text
    assert "Findings: refuse 0, alert 0, notice 1." in text


def test_a_pipe_in_a_reason_does_not_break_the_table():
    out = report._monitors(view(StageStatus.CHECKED, (
        Finding(Monitor.FO_LIST, Level.NOTICE, "INE000B01012", "BBB", "a | b"),)))
    assert "| item 7, F&O list | BBB | a / b |" in out


def test_every_monitor_has_a_name():
    assert set(report.MONITOR_NAMES) == set(Monitor)
