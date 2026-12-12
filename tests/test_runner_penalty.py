"""The penalty stage in the runner (#033 item 7 and addendum 2), on the synthetic window.

Plumbing, by Claude, 19 Nov 2026, written before the stage. The window and book are row 7's
(tests/test_runner_row7.py): H1, a client, is over its 10% of QUIETCO on every day, by 10,000
shares on 12 Oct (cause unknown, the book start) and 20,000 on 13 Oct (active). QUIETCO's CM
close is Rs 100 here, so 12 Oct costs 1% of Rs 10,00,000 = Rs 10,000 and 13 Oct Rs 20,000.

Every reason is asserted as text. Change a text here and in the stage together.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal

import pytest

from sentinel import runner
from sentinel.engine import EntityLimitResult, LimitCause, ReductionCheck
from sentinel.penalty import (
    Bound, EntityPenalty, NotPriced, PenaltyAmount, PenaltyResult, Row6Base,
)
from sentinel.rules import load_rules
from sentinel.runner import PenaltyOutcome, Row6Outcome, Row7Outcome, StageStatus
from sentinel.store import Refusal, RefusalStage, RunOutcome
from tests.test_delta_readers import cm_row, write_bhav
from tests.test_runner import open_store
from tests.test_runner_row7 import BOOK, CLIENT_LIMIT, D12, D13, QUIET, row7_paths

PENALTY = RefusalStage.PENALTY


def write_cm(paths, day, closes=None, **over):
    """D's CM bhavcopy: QUIETCO's EQ close (Rs 100 unless given), under the window's ISIN."""
    closes = {"QUIETCO": ("100.00", QUIET)} if closes is None else closes
    rows = [cm_row(TradDt=day.isoformat(), BizDt=day.isoformat(), TckrSymb=sym, ISIN=isin,
                   ClsPric=close, **over) for sym, (close, isin) in closes.items()]
    write_bhav(paths.data, rows, name=paths.cm_bhavcopy(day).name)


def run(paths, day):
    assert runner.run_day(day, paths) is RunOutcome.COMPLETED     # the penalty never stops the run


def penalty_refusals(store, day):
    return sorted((r.subject, r.reason) for r in store.refusals(day) if r.stage is PENALTY)


def assert_refused(paths, day, reason):
    with open_store(paths) as store:
        assert store.stages_ran(day)[PENALTY] is StageStatus.REFUSED
        assert penalty_refusals(store, day) == [("", reason)]
        assert store.penalty_result(day) == PenaltyResult((), ())
        assert store.row6_bases(day) == ()
        assert store.row7_result(day).checks                       # row 7's verdicts untouched


# ---------------------------------------------------------------- paths and checksums

def test_the_cm_bhavcopy_path_is_nses_name():
    paths = runner.RunPaths.default()
    assert paths.cm_bhavcopy(D13) == paths.data / "BhavCopy_NSE_CM_0_0_0_20261013_F_0000.csv.zip"


def test_the_cm_bhavcopy_is_checksummed_when_present(tmp_path):
    paths = row7_paths(tmp_path)
    assert paths.cm_bhavcopy(D13).name not in runner.input_checksums(paths, D13, D12)
    write_cm(paths, D13)
    sums = runner.input_checksums(paths, D13, D12)
    assert sums[paths.cm_bhavcopy(D13).name] == runner._sha256(paths.cm_bhavcopy(D13))


# ---------------------------------------------------------------- priced

def test_a_breach_is_priced_at_the_days_cm_close(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    run(paths, D13)
    with open_store(paths) as store:
        assert store.stages_ran(D13)[PENALTY] is StageStatus.CHECKED
        assert penalty_refusals(store, D13) == []
        (p,) = store.penalty_result(D13).penalties
        assert (p.holder_id, p.isin, p.limits_breached, p.limit_key) == (
            "H1", QUIET, (CLIENT_LIMIT,), CLIENT_LIMIT)
        assert (p.excess_shares, p.close) == (Decimal(20_000), Decimal(100))
        assert p.amount == PenaltyAmount(Decimal(2_000_000), Decimal(20_000), Decimal(20_000),
                                         Bound.NONE)
        assert p.cause is LimitCause.ACTIVE


def test_the_book_start_prices_an_unknown_cause(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D12)
    run(paths, D12)
    with open_store(paths) as store:
        (p,) = store.penalty_result(D12).penalties
        assert (p.amount.penalty, p.cause) == (Decimal(10_000), LimitCause.UNKNOWN)


def test_an_identical_rerun_changes_nothing(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    run(paths, D13)
    with open_store(paths) as store:
        first = store.penalty_result(D13)
    run(paths, D13)
    with open_store(paths) as store:
        assert store.penalty_result(D13) == first


# ---------------------------------------------------------------- nothing to price

def test_a_day_with_no_breach_needs_no_cm_file(tmp_path):
    book = {**BOOK, D13: [("TMA", "C1", QUIET, 90), ("TMA", "PRO", QUIET, 50)]}
    paths = row7_paths(tmp_path, book=book)
    run(paths, D13)
    with open_store(paths) as store:
        assert store.stages_ran(D13)[PENALTY] is StageStatus.CHECKED
        assert penalty_refusals(store, D13) == []
        assert store.penalty_result(D13) == PenaltyResult((), ())


def test_a_flat_book_is_checked_with_nothing_priced(tmp_path):
    paths = row7_paths(tmp_path, book={**BOOK, D13: "FLAT"})
    run(paths, D13)
    with open_store(paths) as store:
        assert store.stages_ran(D13)[RefusalStage.ROW7] is StageStatus.FLAT
        assert store.stages_ran(D13)[PENALTY] is StageStatus.CHECKED
        assert penalty_refusals(store, D13) == []


# ---------------------------------------------------------------- refused as a whole stage

def test_a_refused_row_7_refuses_the_penalty_stage(tmp_path):
    """#033 addendum 2: row 7 not checked means nothing can be priced, and no row 6 base."""
    paths = row7_paths(tmp_path, book_start=D13)
    run(paths, D12)                                   # before the book's start: row 7 refused
    with open_store(paths) as store:
        assert store.stages_ran(D12)[RefusalStage.ROW7] is StageStatus.REFUSED
        assert store.stages_ran(D12)[PENALTY] is StageStatus.REFUSED
        assert penalty_refusals(store, D12) == [("", runner.ROW7_NOT_CHECKED)]
    assert runner.ROW7_NOT_CHECKED == "row 7 not checked; nothing priced"


def test_a_missing_cm_file_on_a_breach_day_refuses_the_stage_not_row_7(tmp_path):
    paths = row7_paths(tmp_path)
    run(paths, D13)
    assert_refused(paths, D13, "missing: BhavCopy_NSE_CM_0_0_0_20261013_F_0000.csv.zip")


def test_an_unreadable_cm_file_refuses_the_stage(tmp_path):
    paths = row7_paths(tmp_path)
    paths.cm_bhavcopy(D13).write_bytes(b"not a zip at all")
    run(paths, D13)
    assert_refused(paths, D13, runner.CM_UNREADABLE)
    assert runner.CM_UNREADABLE == "CM bhavcopy unreadable"


def test_a_cm_file_for_another_day_is_unreadable(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    other = paths.cm_bhavcopy(D13)
    rows = [cm_row(TradDt=D12.isoformat(), BizDt=D12.isoformat(), TckrSymb="QUIETCO", ISIN=QUIET)]
    write_bhav(paths.data, rows, name=other.name)                 # D12's rows under D13's name
    run(paths, D13)
    assert_refused(paths, D13, runner.CM_UNREADABLE)


def _rules_with(tmp_path, old, new):
    text = runner.RunPaths.default().rules.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path = tmp_path / "rules.yaml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return path


@pytest.mark.parametrize("old, new, reason", [
    ('value: "cm_normal_market_close"', 'value: "cm_vwap"',
     "rules.yaml single_stock.entity_limits_penalty.price_basis is 'cm_vwap'; the code "
     "implements 'cm_normal_market_close'"),
    ('value: "entity_stock_day"', 'value: "check_stock_day"',
     "rules.yaml single_stock.entity_limits_penalty.charged_per is 'check_stock_day'; the code "
     "implements 'entity_stock_day'"),
    ("floor_rupees:\n      value: 5000", "floor_rupees:\n      value: 200000",
     "rules.yaml single_stock.entity_limits_penalty: floor_rupees 200000 is above cap_rupees "
     "100000"),
])
def test_a_config_the_code_does_not_implement_refuses_the_stage(tmp_path, old, new, reason):
    """#033 addendum 2. Refused even on a day with nothing to price: a broken config is worth
    seeing every day, not only on a breach day."""
    paths = dataclasses.replace(row7_paths(tmp_path), rules=_rules_with(tmp_path, old, new))
    write_cm(paths, D13)
    run(paths, D13)
    assert_refused(paths, D13, reason)


# ---------------------------------------------------------------- per-stock refusals

def test_a_stock_missing_from_the_cm_file_is_one_refusal_with_its_count(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13, closes={"OTHERCO": ("50.00", "INE000O01010")})
    run(paths, D13)
    with open_store(paths) as store:
        assert store.stages_ran(D13)[PENALTY] is StageStatus.CHECKED
        assert penalty_refusals(store, D13) == [(QUIET, "no CM close for this stock; 1 penalty "
                                                        "not priced")]
        result = store.penalty_result(D13)
        assert result.penalties == ()
        (n,) = result.not_priced
        assert (n.holder_id, n.isin) == ("H1", QUIET) and QUIET in n.reason


def test_a_not_computable_close_is_not_priced_with_its_reason(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13, closes={"QUIETCO": ("", QUIET)})
    run(paths, D13)
    with open_store(paths) as store:
        assert penalty_refusals(store, D13) == [(QUIET, "no CM close for this stock; 1 penalty "
                                                        "not priced")]
        (n,) = store.penalty_result(D13).not_priced
        assert "blank" in n.reason


# ---------------------------------------------------------------- row 6's base, at the stage

def _row6(day, *checks):
    return Row6Outcome(day, StageStatus.CHECKED, tuple(checks))


def _flat_row7(day):
    return Row7Outcome(day, StageStatus.FLAT, EntityLimitResult(()))


def breach6(baseline, today, isin=QUIET, ucc="C1"):
    return ReductionCheck(D13, "TMA", ucc, isin, Decimal(baseline), Decimal(baseline),
                          Decimal(today), False, "synthetic")


def stage(paths, row6, row7, rules=None):
    return runner._penalty_stage(paths, D13, rules or load_rules(paths.rules, warn=False), row6, row7)


def test_a_row_6_breach_gets_its_base_valued_at_the_close(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    out = stage(paths, _row6(D13, breach6("2000", "-1000")), _flat_row7(D13))
    assert out.status is StageStatus.CHECKED and out.refusals == ()
    assert out.bases == (Row6Base(D13, "TMA", "C1", QUIET, Decimal(1_000), Decimal(100),
                                  Decimal(100_000)),)
    assert out.result == PenaltyResult((), ())


def test_a_permitted_row_6_check_has_no_base(tmp_path):
    paths = row7_paths(tmp_path)
    permitted = dataclasses.replace(breach6("1000", "800"), permitted=True)
    out = stage(paths, _row6(D13, permitted), _flat_row7(D13))      # no CM file: none needed
    assert (out.status, out.bases, out.refusals) == (StageStatus.CHECKED, (), ())


def test_a_row_6_breach_alone_needs_the_cm_file(tmp_path):
    paths = row7_paths(tmp_path)
    out = stage(paths, _row6(D13, breach6("0", "500")), _flat_row7(D13))
    assert out.status is StageStatus.REFUSED
    assert out.refusals == (Refusal(D13, PENALTY, "",
                                    "missing: BhavCopy_NSE_CM_0_0_0_20261013_F_0000.csv.zip"),)


def test_one_stock_with_no_close_counts_penalties_and_bases_together(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13, closes={"OTHERCO": ("50.00", "INE000O01010")})
    out = stage(paths, _row6(D13, breach6("0", "500"), breach6("0", "700", ucc="C2")),
                _flat_row7(D13))
    assert out.bases == ()
    assert out.refusals == (Refusal(D13, PENALTY, QUIET,
                                    "no CM close for this stock; 2 row 6 bases not valued"),)


def test_row_6_not_checked_gives_no_bases_and_is_not_a_refusal(tmp_path):
    paths = row7_paths(tmp_path)
    refused6 = Row6Outcome(D13, StageStatus.REFUSED, None,
                           (Refusal(D13, RefusalStage.ROW6, "", "missing: x"),))
    out = stage(paths, refused6, _flat_row7(D13))
    assert (out.status, out.bases, out.refusals) == (StageStatus.CHECKED, (), ())
    assert stage(paths, None, _flat_row7(D13)).status is StageStatus.CHECKED


def test_row_7_not_run_refuses_the_stage(tmp_path):
    paths = row7_paths(tmp_path)
    out = stage(paths, None, None)
    assert out.refusals == (Refusal(D13, PENALTY, "", runner.ROW7_NOT_CHECKED),)


# ---------------------------------------------------------------- PenaltyOutcome's own checks

A_PENALTY = EntityPenalty(D13, "H1", QUIET, (CLIENT_LIMIT,), CLIENT_LIMIT, Decimal(10), Decimal(100),
                          PenaltyAmount(Decimal(1_000), Decimal(10), Decimal(5_000), Bound.FLOOR),
                          LimitCause.ACTIVE)


def test_a_refused_outcome_has_no_result_and_one_whole_stage_refusal():
    whole = Refusal(D13, PENALTY, "", "row 7 not checked; nothing priced")
    PenaltyOutcome(D13, StageStatus.REFUSED, None, None, (whole,))
    with pytest.raises(ValueError):
        PenaltyOutcome(D13, StageStatus.REFUSED, PenaltyResult(()), (), (whole,))
    with pytest.raises(ValueError):
        PenaltyOutcome(D13, StageStatus.REFUSED, None, None, ())


def test_a_checked_outcome_needs_a_refusal_for_each_unpriced_stock_and_no_other():
    np_ = NotPriced(D13, "H2", "INE000N01010", "no CM close")
    per_stock = Refusal(D13, PENALTY, "INE000N01010", "no CM close for this stock; 1 penalty not priced")
    PenaltyOutcome(D13, StageStatus.CHECKED, PenaltyResult((A_PENALTY,), (np_,)), (), (per_stock,))
    with pytest.raises(ValueError, match="must match"):
        PenaltyOutcome(D13, StageStatus.CHECKED, PenaltyResult((A_PENALTY,), (np_,)), (), ())
    with pytest.raises(ValueError, match="must match"):
        PenaltyOutcome(D13, StageStatus.CHECKED, PenaltyResult((A_PENALTY,)), (), (per_stock,))


def test_an_outcome_has_no_flat_day_and_refuses_another_stages_refusal():
    with pytest.raises(ValueError, match="no flat day"):
        PenaltyOutcome(D13, StageStatus.FLAT, PenaltyResult(()), (), ())
    with pytest.raises(ValueError, match="does not belong"):
        PenaltyOutcome(D13, StageStatus.REFUSED, None, None,
                       (Refusal(D13, RefusalStage.ROW7, "", "x"),))
