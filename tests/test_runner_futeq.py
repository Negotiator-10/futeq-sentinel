"""The FutEq OI stage in the runner (#025 item 2, #026, #027), on the synthetic window.

Written by Claude on 17 Nov 2026, before the stage exists, so Chintamani writes `FutEqOutcome`
and `_futeq_stage()` against them; the wiring into `compute_day()` and `write_day()` is
Claude's (#027 item 7) and lands after them. Every reason is asserted as text, from
futeq_result.py's constants, so a reason is changed there and nowhere else.

The setup, on 13 Oct (the window's seven stocks, from its combineoi): each stock gets one
October future in the F&O bhavcopy with combineoi's own Open Interest, and a delta factor of
exactly 1 in Contract_Delta. So sum(OI x |delta|) is the Open Interest, the extra is 0, the
allowance is 5E-9, and every stock is inside the bound and below the one-side line: QUIETCO,
Open Interest 500,000 and FutEq OI 410,000, has a netting share of 1 - 410,000 / 1,000,000 =
0.59. A test that needs a break, a gap or a missing file changes only that.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import zipfile
from decimal import Decimal

import pytest

from sentinel import runner
from sentinel.futeq import CAUSE_ABOVE_UPPER, CAUSE_EXTRA_NEGATIVE
from sentinel.futeq_join import MISSING_DELTA, UNREADABLE_OPEN_INTEREST
from sentinel.futeq_result import (
    BHAVCOPY, BHAVCOPY_UNREADABLE, CONTRACT_DELTA, DELTA_UNREADABLE, DIFFERENT_DAYS,
    NOT_IN_BHAVCOPY, NOT_IN_COMBINEOI, FutEqCheck, FutEqNotComputed, FutEqResult,
    inputs_missing,
)
from sentinel.parsers import parse_mwpl_file
from sentinel.runner import FutEqOutcome, RunPaths, StageStatus
from sentinel.store import Refusal, RefusalStage, RunOutcome
from tests.test_delta_readers import _csv_text, a_future, fo_row, write_bhav
from tests.test_runner import isin_of, open_store, synthetic_paths, window_rows_by_day

D12, D13 = dt.date(2026, 10, 12), dt.date(2026, 10, 13)
EXPIRY = dt.date(2026, 10, 27)
FUTEQ = RefusalStage.FUTEQ
QUIET, HOLD = isin_of("QUIETCO"), isin_of("HOLDCO")


# ---------------------------------------------------------------- setup

def bhav_name(day: dt.date) -> str:
    return f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"


def contract(symbol, oi, *, kind="STF", strike="", option="", day=D13):
    stamp = day.isoformat()
    over = dict(TradDt=stamp, BizDt=stamp, TckrSymb=symbol, XpryDt=EXPIRY.isoformat(),
                FininstrmActlXpryDt=EXPIRY.isoformat(), OpnIntrst=str(oi))
    if kind == "STF":
        return a_future(**over)
    return fo_row(FinInstrmTp=kind, StrkPric=strike, OptnTp=option, **over)


def delta_line(symbol, factor="1.00000000", *, strike="0", option="FF", day=D13):
    return f"{day:%d-%m-%Y},{symbol},{EXPIRY:%d-%m-%Y},{strike},{option},{factor}\n"


def write_inputs(paths: RunPaths, day=D13, *, bhav=None, deltas=None, skip=(),
                 bhav_file=True, delta_file=True) -> None:
    """D's F&O bhavcopy and Contract_Delta: by default one future per combineoi stock at its
    own Open Interest, factor 1. `bhav` and `deltas` replace or add rows by symbol; a value of
    None removes that symbol's rows. `skip` leaves a stock out of both files."""
    rows = {r["symbol"]: int(r["notional_oi"]) for r in window_rows_by_day()[day]}
    bhav_rows = {s: [contract(s, oi, day=day)] for s, oi in rows.items() if s not in skip}
    delta_rows = {s: [delta_line(s, day=day)] for s in rows if s not in skip}
    for s, value in (bhav or {}).items():
        bhav_rows.pop(s, None) if value is None else bhav_rows.__setitem__(s, value)
    for s, value in (deltas or {}).items():
        delta_rows.pop(s, None) if value is None else delta_rows.__setitem__(s, value)
    if bhav_file:
        write_bhav(paths.data, [r for rs in bhav_rows.values() for r in rs], name=bhav_name(day))
    if delta_file:
        paths.delta(day).write_text(
            "Date,Symbol,Expiry day,Strike Price,Option Type,Delta Factor\n"
            + "".join(line for ls in delta_rows.values() for line in ls), encoding="utf-8")


def stage(paths: RunPaths, day=D13) -> FutEqOutcome:
    return runner._futeq_stage(paths, day, parse_mwpl_file(paths.combineoi(day)))


def check_for(outcome: FutEqOutcome, isin: str) -> FutEqCheck:
    [c] = [c for c in outcome.result.checks if c.isin == isin]
    return c


def assert_refused(outcome: FutEqOutcome, reason: str) -> None:
    assert outcome.status is StageStatus.REFUSED
    assert outcome.result is None
    assert outcome.refusals == (Refusal(D13, FUTEQ, "", reason),)


@pytest.fixture
def paths(tmp_path) -> RunPaths:
    return synthetic_paths(tmp_path)


# ---------------------------------------------------------------- plumbing (passes before the stage)

def test_the_bhavcopy_path_is_nses_name_for_the_day(paths):
    assert paths.fo_bhavcopy(D13) == paths.data / "BhavCopy_NSE_FO_0_0_0_20261013_F_0000.csv.zip"


def test_the_bhavcopy_is_checksummed_with_the_run(paths):
    write_inputs(paths)
    sums = runner.input_checksums(paths, D13, D12)
    data = paths.fo_bhavcopy(D13).read_bytes()
    assert sums[bhav_name(D13)] == hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- FutEqOutcome refuses what cannot be true

SHA = "a" * 64
A_CHECK = FutEqCheck(D13, QUIET, "QUIETCO", Decimal("410000.0"), Decimal(500000),
                     Decimal(500000), 500000, 500000, 0, Decimal("1000000.005"), True,
                     Decimal("0.59"), False, None)
A_GAP = FutEqNotComputed(D13, "HOLDCO", HOLD, MISSING_DELTA, "")
A_LONER = FutEqNotComputed(D13, "LONERCO", "", NOT_IN_COMBINEOI, "")
RESULT = FutEqResult(Decimal("5E-9"), SHA, SHA, (A_CHECK,), (A_GAP, A_LONER))
CHECKS_ONLY = FutEqResult(Decimal("5E-9"), SHA, SHA, (A_CHECK,))


def a_refusal(subject="", *, day=D13, stage=FUTEQ, reason="a reason"):
    return Refusal(day, stage, subject, reason)


def test_the_two_valid_shapes_construct():
    FutEqOutcome(D13, StageStatus.REFUSED, None, (a_refusal(),))
    FutEqOutcome(D13, StageStatus.CHECKED, RESULT, (a_refusal(HOLD, reason=MISSING_DELTA),))
    FutEqOutcome(D13, StageStatus.CHECKED, CHECKS_ONLY)


@pytest.mark.parametrize("status, result, refusals, error, match", [
    # types
    ("checked", CHECKS_ONLY, [], TypeError, "must be a tuple"),
    ("refused", None, ("not a refusal",), TypeError, "not a Refusal"),
    ("checked", (A_CHECK,), (), TypeError, "must be a FutEqResult"),
    # every refusal is this stage's, and today's
    ("refused", None, (a_refusal(stage=RefusalStage.ROW7),), ValueError, "does not belong"),
    ("refused", None, (a_refusal(day=D12),), ValueError, "a refusal is dated 2026-10-12"),
    ("checked", dataclasses.replace(CHECKS_ONLY, checks=(dataclasses.replace(
        A_CHECK, trade_date=D12),)), (), ValueError, "the result is for 2026-10-12"),
    # FLAT does not exist for this stage
    ("flat", CHECKS_ONLY, (), ValueError, "no flat day"),
    # REFUSED
    ("refused", CHECKS_ONLY, (a_refusal(),), ValueError, "has no result"),
    ("refused", None, (), ValueError, "exactly one whole-stage refusal"),
    ("refused", None, (a_refusal(HOLD),), ValueError, "exactly one whole-stage refusal"),
    ("refused", None, (a_refusal(), a_refusal(HOLD)), ValueError, "exactly one whole-stage"),
    # CHECKED
    ("checked", None, (), ValueError, "needs its result"),
    ("checked", RESULT, (a_refusal(HOLD), a_refusal()), ValueError,
     "cannot carry a whole-stage refusal"),
    ("checked", RESULT, (a_refusal(HOLD), a_refusal(HOLD)), ValueError, "duplicates"),
    ("checked", RESULT, (), ValueError, rf"Not computed but not refused: \['{HOLD}'\]"),
    ("checked", CHECKS_ONLY, (a_refusal(HOLD),), ValueError,
     rf"Refused but nothing not computed: \['{HOLD}'\]"),
])
def test_an_outcome_that_disagrees_with_itself_is_refused(status, result, refusals, error, match):
    with pytest.raises(error, match=match):
        FutEqOutcome(D13, StageStatus(status), result, refusals)


def test_a_status_that_is_not_a_stage_status_is_refused():
    with pytest.raises(TypeError, match="must be a StageStatus"):
        FutEqOutcome(D13, "checked", CHECKS_ONLY, ())


def test_a_bhavcopy_only_stock_needs_no_refusal_and_may_not_have_one():
    # #027 item 7: it has no ISIN, so the refusal subject could only be "", the whole stage.
    only_loner = FutEqResult(Decimal("5E-9"), SHA, SHA, (A_CHECK,), (A_LONER,))
    FutEqOutcome(D13, StageStatus.CHECKED, only_loner)
    with pytest.raises(ValueError, match="cannot carry a whole-stage refusal"):
        FutEqOutcome(D13, StageStatus.CHECKED, only_loner, (a_refusal(),))


# ---------------------------------------------------------------- _futeq_stage(): the files

@pytest.mark.parametrize("bhav_file, delta_file, kinds", [
    (False, True, [BHAVCOPY]), (True, False, [CONTRACT_DELTA]),
    (False, False, [BHAVCOPY, CONTRACT_DELTA])])
def test_missing_inputs_refuse_the_stage_naming_the_kinds(paths, bhav_file, delta_file, kinds):
    write_inputs(paths, bhav_file=bhav_file, delta_file=delta_file)
    assert_refused(stage(paths), inputs_missing(kinds))


def test_an_unreadable_bhavcopy_refuses_the_stage(paths):
    write_inputs(paths)
    paths.fo_bhavcopy(D13).write_bytes(b"not a zip")
    assert_refused(stage(paths), BHAVCOPY_UNREADABLE)


def test_an_unreadable_delta_file_refuses_the_stage(paths):
    write_inputs(paths)
    paths.delta(D13).write_text("not,a,delta,file\n", encoding="utf-8")
    assert_refused(stage(paths), DELTA_UNREADABLE)


def test_a_bhavcopy_with_corrupt_compressed_data_refuses_the_stage(paths):
    # A broken download, not a bug: zipfile raises zlib.error from inside the parser.
    write_inputs(paths)
    rows = [contract(r["symbol"], r["notional_oi"]) for r in window_rows_by_day()[D13]] * 30
    member = bhav_name(D13)[:-4]
    with zipfile.ZipFile(paths.fo_bhavcopy(D13), "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, _csv_text(rows))
    raw = bytearray(paths.fo_bhavcopy(D13).read_bytes())
    start = 30 + len(member)                   # the local header, then the compressed data
    raw[start + 10:start + 60] = bytes([0xFF]) * 50
    paths.fo_bhavcopy(D13).write_bytes(bytes(raw))
    assert_refused(stage(paths), BHAVCOPY_UNREADABLE)


def test_a_delta_file_the_csv_reader_rejects_refuses_the_stage(paths):
    # csv.Error: a field longer than the reader's 131,072-character limit. (A NUL byte would
    # not do: since Python 3.11 the csv module reads one without complaint.)
    write_inputs(paths)
    paths.delta(D13).write_text(
        "Date,Symbol,Expiry day,Strike Price,Option Type,Delta Factor\n"
        + delta_line("Q" * 200_000), encoding="utf-8")
    assert_refused(stage(paths), DELTA_UNREADABLE)


def test_a_delta_file_with_an_unterminated_quote_refuses_the_stage(paths):
    # Found 17 Nov while testing 2a: this used to end the run FAILED with an AttributeError.
    # book.py now raises BookError for a row shorter than the header (#027 item 8).
    write_inputs(paths)
    rows = window_rows_by_day()[D13]
    lines = [delta_line(r["symbol"]) for r in rows]
    lines[0] = lines[0].replace(rows[0]["symbol"], '"' + rows[0]["symbol"], 1)
    paths.delta(D13).write_text(
        "Date,Symbol,Expiry day,Strike Price,Option Type,Delta Factor\n" + "".join(lines),
        encoding="utf-8")
    assert_refused(stage(paths), DELTA_UNREADABLE)


def test_a_delta_file_for_another_day_refuses_the_stage(paths):
    write_inputs(paths)
    rows = window_rows_by_day()[D13]
    paths.delta(D13).write_text(
        "Date,Symbol,Expiry day,Strike Price,Option Type,Delta Factor\n"
        + "".join(delta_line(r["symbol"], day=D12) for r in rows), encoding="utf-8")
    assert_refused(stage(paths), DIFFERENT_DAYS)


def test_only_the_parsers_refusals_are_caught(paths, monkeypatch):
    # Anything else is a real failure, and the run ends FAILED, as for row 7.
    write_inputs(paths)
    def broken(*args, **kwargs):
        raise RuntimeError("a bug, not a bad file")
    monkeypatch.setattr(runner, "side_sums", broken)
    with pytest.raises(RuntimeError, match="a bug"):
        stage(paths)


# ---------------------------------------------------------------- _futeq_stage(): the scores

def test_every_stock_is_scored_inside_the_bound(paths):
    write_inputs(paths)
    got = stage(paths)
    assert got.status is StageStatus.CHECKED and got.refusals == ()
    assert len(got.result.checks) == 7 and got.result.not_computed == ()
    assert all(c.inside and not c.above_one_side for c in got.result.checks)
    assert got.result.allowance == Decimal("5E-9")


def test_one_stock_scored_exactly(paths):
    write_inputs(paths)
    q = check_for(stage(paths), QUIET)
    assert (q.symbol, q.published, q.published_oi, q.open_interest, q.extra) == (
        "QUIETCO", Decimal("410000.0"), 500000, 500000, 0)
    assert q.absolute == Decimal(500000) and q.signed == Decimal(500000)
    assert q.upper == Decimal("1000000.005")               # 2 x (500,000 + 5e-9 x 500,000)
    assert q.netting_share == Decimal("0.59")
    assert q.first_cause is None


def test_the_checksums_are_of_the_two_files_read(paths):
    write_inputs(paths)
    got = stage(paths).result
    assert got.bhavcopy_sha256 == hashlib.sha256(paths.fo_bhavcopy(D13).read_bytes()).hexdigest()
    assert got.delta_sha256 == hashlib.sha256(paths.delta(D13).read_bytes()).hexdigest()


def test_a_figure_above_the_top_is_a_break_with_its_first_cause_not_a_refusal(paths):
    # HOLDCO's 800,000 shares as calls at delta 0.1: the top is about 160,000, and combineoi's
    # FutEq OI is 700,000.
    write_inputs(paths, bhav={"HOLDCO": [contract("HOLDCO", 800000, kind="STO", strike="100",
                                                  option="CE")]},
                 deltas={"HOLDCO": [delta_line("HOLDCO", "0.10000000", strike="100",
                                               option="CE")]})
    got = stage(paths)
    assert got.status is StageStatus.CHECKED and got.refusals == ()
    h = check_for(got, HOLD)
    assert not h.inside and h.first_cause == CAUSE_ABOVE_UPPER


def test_more_open_interest_in_the_bhavcopy_than_in_combineoi_is_a_negative_extra(paths):
    write_inputs(paths, bhav={"QUIETCO": [contract("QUIETCO", 500001)]})
    q = check_for(stage(paths), QUIET)
    assert q.extra == -1 and q.first_cause == CAUSE_EXTRA_NEGATIVE


def test_index_contracts_are_not_scored(paths):
    write_inputs(paths, bhav={"NIFTY": [contract("NIFTY", 75, kind="IDF")]},
                 deltas={"NIFTY": [delta_line("NIFTY")]})
    got = stage(paths)
    assert {c.symbol for c in got.result.checks} == {
        r["symbol"] for r in window_rows_by_day()[D13]}
    assert got.result.not_computed == ()


# ---------------------------------------------------------------- _futeq_stage(): not computable

def test_no_delta_for_a_contract_with_open_interest_is_one_refusal_and_one_row(paths):
    write_inputs(paths, deltas={"HOLDCO": None})
    got = stage(paths)
    assert got.status is StageStatus.CHECKED
    [gap] = got.result.not_computed
    assert (gap.symbol, gap.isin, gap.reason) == ("HOLDCO", HOLD, MISSING_DELTA)
    assert got.refusals == (Refusal(D13, FUTEQ, HOLD, MISSING_DELTA),)
    assert HOLD not in {c.isin for c in got.result.checks}


def test_an_unreadable_open_interest_is_one_refusal_and_one_row(paths):
    write_inputs(paths, bhav={"HOLDCO": [contract("HOLDCO", "")]})
    got = stage(paths)
    [gap] = got.result.not_computed
    assert (gap.symbol, gap.reason) == ("HOLDCO", UNREADABLE_OPEN_INTEREST)
    assert got.refusals == (Refusal(D13, FUTEQ, HOLD, UNREADABLE_OPEN_INTEREST),)


def test_a_combineoi_stock_missing_from_the_bhavcopy_is_one_refusal_and_one_row(paths):
    write_inputs(paths, skip=("HOLDCO",))
    got = stage(paths)
    [gap] = got.result.not_computed
    assert (gap.symbol, gap.isin, gap.reason) == ("HOLDCO", HOLD, NOT_IN_BHAVCOPY)
    assert got.refusals == (Refusal(D13, FUTEQ, HOLD, NOT_IN_BHAVCOPY),)


def test_a_bhavcopy_stock_missing_from_combineoi_is_listed_with_no_isin_and_no_refusal(paths):
    write_inputs(paths, bhav={"LONERCO": [contract("LONERCO", 1000)]},
                 deltas={"LONERCO": [delta_line("LONERCO")]})
    got = stage(paths)
    [gap] = got.result.not_computed
    assert (gap.symbol, gap.isin, gap.reason) == ("LONERCO", "", NOT_IN_COMBINEOI)
    assert got.refusals == ()
    assert len(got.result.checks) == 7


# ---------------------------------------------------------------- the wiring (Claude's, after the stage)

def test_the_run_stores_the_stage_and_its_marker(paths):
    write_inputs(paths)
    expected = stage(paths)
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED
    with open_store(paths) as store:
        assert store.stages_ran(D13)[FUTEQ] is StageStatus.CHECKED
        stored = store.futeq_result(D13)
    # The store reads back in symbol order; the stage keeps combineoi's order.
    by_symbol = lambda rows: sorted(rows, key=lambda r: r.symbol)  # noqa: E731
    assert by_symbol(stored.checks) == by_symbol(expected.result.checks)
    assert by_symbol(stored.not_computed) == by_symbol(expected.result.not_computed)
    assert (stored.allowance, stored.bhavcopy_sha256, stored.delta_sha256) == (
        expected.result.allowance, expected.result.bhavcopy_sha256, expected.result.delta_sha256)


def test_a_refused_stage_leaves_the_run_completed_with_one_whole_stage_refusal(paths):
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED
    with open_store(paths) as store:
        assert store.stages_ran(D13)[FUTEQ] is StageStatus.REFUSED
        assert [(r.subject, r.reason) for r in store.refusals(D13) if r.stage is FUTEQ] == [
            ("", inputs_missing([BHAVCOPY, CONTRACT_DELTA]))]
        assert store.futeq_result(D13) is None


def test_a_not_computed_stock_is_stored_in_both_places(paths):
    write_inputs(paths, deltas={"HOLDCO": None})
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED
    with open_store(paths) as store:
        assert [(r.subject, r.reason) for r in store.refusals(D13) if r.stage is FUTEQ] == [
            (HOLD, MISSING_DELTA)]
        assert [g.symbol for g in store.futeq_result(D13).not_computed] == ["HOLDCO"]


def test_a_rerun_with_the_same_inputs_changes_nothing(paths):
    write_inputs(paths)
    runner.run_day(D13, paths)
    with open_store(paths) as store:
        first = store.futeq_result(D13)
    assert runner.run_day(D13, paths) is RunOutcome.COMPLETED
    with open_store(paths) as store:
        assert store.futeq_result(D13) == first
