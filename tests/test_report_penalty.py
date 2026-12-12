"""The penalty stage in the report (#033 items 1, 5, 6 and 7). Plumbing, by Claude, 19 Nov 2026,
written before the report code. Row 7's synthetic window (tests/test_runner_row7.py): H1 over
its 10% of QUIETCO on 13 Oct by 20,000 shares, active; QUIETCO's CM close Rs 100, so Rs 20,000.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from sentinel import report
from sentinel.report import rupees
from tests.test_runner_penalty import run, write_cm
from tests.test_runner_row7 import BOOK, D13, QUIET, row7_paths


def section(text: str, number: int) -> str:
    start = text.index(f"## {number}. ")
    nxt = text.find("\n## ", start + 1)
    return text[start:] if nxt == -1 else text[start:nxt]


@pytest.mark.parametrize("amount, shown", [
    (Decimal("6471.288395"), "Rs 6,471.29"), (Decimal("5000"), "Rs 5,000.00"),
    (Decimal("100000"), "Rs 1,00,000.00"), (Decimal("12345678.905"), "Rs 1,23,45,678.91"),
    (Decimal("0.005"), "Rs 0.01"), (Decimal("999.994"), "Rs 999.99"),
])
def test_rupees_show_paise_in_indian_grouping(amount, shown):
    assert rupees(amount) == shown


def test_a_priced_breach_shows_its_penalty_and_the_totals_by_cause(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    run(paths, D13)
    s4 = section(report.render(D13, paths), 4)
    assert "Penalties (NSE Clearing FAQ 16; the figures are assumed, #033)" in s4
    assert ("| H1 | QUIETCO | client_nri | client_nri | 20000 | Rs 100.00 | Rs 20,00,000.00 | "
            "Rs 20,000.00 | Rs 20,000.00 | none | active |") in s4
    assert ("Totals by cause: active Rs 20,000.00; passive Rs 0.00 (whether a passive breach "
            "escapes the penalty is open, doubts entry 9); unknown Rs 0.00.") in s4
    assert "NCL charges the clearing member" in s4


def test_a_refused_penalty_stage_says_so_under_the_breaches(tmp_path):
    paths = row7_paths(tmp_path)
    run(paths, D13)                                   # no CM file
    text = report.render(D13, paths)
    s4 = section(text, 4)
    assert ("Penalties: Refused: missing: BhavCopy_NSE_CM_0_0_0_20261013_F_0000.csv.zip.") in s4
    assert "**penalty** refused: missing: BhavCopy_NSE_CM_0_0_0_20261013_F_0000.csv.zip" in section(text, 1)


def test_an_unpriced_breach_is_listed_with_its_reason(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13, closes={"OTHERCO": ("50.00", "INE000O01010")})
    run(paths, D13)
    s4 = section(report.render(D13, paths), 4)
    assert f"- H1 QUIETCO: not priced: no CM close for {QUIET} on {D13}." in s4


def test_a_day_with_no_breach_adds_no_penalty_lines(tmp_path):
    book = {**BOOK, D13: [("TMA", "C1", QUIET, 90), ("TMA", "PRO", QUIET, 50)]}
    paths = row7_paths(tmp_path, book=book)
    run(paths, D13)
    text = report.render(D13, paths)
    assert "Penalties" not in text
    assert "penalty" not in section(text, 1)


def test_row_6s_base_is_shown_under_its_breaches_and_never_as_a_penalty():
    from sentinel.engine import ReductionCheck
    from sentinel.penalty import PenaltyResult, Row6Base
    from sentinel.runner import PenaltyOutcome, Row6Outcome, StageStatus
    from sentinel.store import Refusal, RefusalStage
    from sentinel.report import StageView, _row6

    other = "INE000O01010"
    c1 = ReductionCheck(D13, "TMA", "C1", QUIET, Decimal(2000), Decimal(2000), Decimal(-1000), False,
                        "crossed zero")
    c2 = ReductionCheck(D13, "TMA", "C2", other, Decimal(0), Decimal(0), Decimal(500), False, "fresh")
    row6 = StageView(RefusalStage.ROW6, outcome=Row6Outcome(D13, StageStatus.CHECKED, (c1, c2)))
    why = "no CM close for this stock; 1 row 6 base not valued"
    pen = StageView(RefusalStage.PENALTY, outcome=PenaltyOutcome(
        D13, StageStatus.CHECKED, PenaltyResult(()),
        (Row6Base(D13, "TMA", "C1", QUIET, Decimal(1000), Decimal(100), Decimal(100_000)),),
        (Refusal(D13, RefusalStage.PENALTY, other, why),), (("TMA", "C2", other),)))
    text = "\n".join(_row6(row6, {QUIET: "QUIETCO", other: "OTHERCO"}, pen))
    assert "not a penalty" in text
    assert "| TMA/C1 | QUIETCO | 1000 | Rs 100.00 | Rs 1,00,000.00 |" in text
    assert f"- TMA/C2 OTHERCO: not valued: {why}." in text
    refused = StageView(RefusalStage.PENALTY, outcome=PenaltyOutcome(
        D13, StageStatus.REFUSED, None, None, (Refusal(D13, RefusalStage.PENALTY, "", "missing: x"),)))
    assert "Base: Refused: missing: x." in "\n".join(_row6(row6, {}, refused))


def test_the_footer_no_longer_lists_the_verified_penalty_keys_as_assumed(tmp_path):
    """The penalty keys were verified on 7 Dec 2026 (NCL/CMPT/70271, 70085). The footer's
    assumed-rules line now names only what is still assumed. The ASSUMED marks beside penalty
    figures stay until Week 6, when they are read from the rules' status."""
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    run(paths, D13)
    text = report.render(D13, paths)
    footer = text[text.rindex("\n## "):]
    (assumed_line,) = [ln for ln in footer.splitlines() if "assumed rules, used without a citation" in ln]
    assert "mechanics.delta.expiry_day_end_time_stock" in assumed_line
    for key in ("single_stock.entity_limits_penalty.rate", "single_stock.entity_limits_penalty.cap_rupees",
                "single_stock.entity_limits_penalty.floor_rupees", "single_stock.ban.penalty_rate"):
        assert key not in assumed_line
