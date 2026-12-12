"""Tests for futeq_result.py, the FutEq OI stage's stored rows and fixed reasons (#027).
Plumbing; written by Claude before the code. Every symbol, ISIN and number is made up.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal as D

import pytest

from sentinel.futeq import CAUSE_ABOVE_UPPER, SideSums, score_stock_day
from sentinel.futeq_join import MISSING_DELTA
from sentinel.futeq_result import (
    BHAVCOPY, CONTRACT_DELTA, NOT_IN_BHAVCOPY, NOT_IN_COMBINEOI, FutEqCheck, FutEqNotComputed,
    FutEqResult, inputs_missing,
)

DAY = dt.date(2026, 10, 13)
SHA_A, SHA_B = "a" * 64, "b" * 64


def a_check(**over):
    base = dict(trade_date=DAY, isin="INE000A01010", symbol="ALPHA", published=D("150"),
                signed=D("100"), absolute=D("100"), open_interest=100, published_oi=100, extra=0,
                upper=D("200"), inside=True, netting_share=D("0.25"), above_one_side=True,
                first_cause=None)
    base.update(over)
    return FutEqCheck(**base)


def a_gap(**over):
    base = dict(trade_date=DAY, symbol="BETA", isin="INE000B01010", reason=MISSING_DELTA,
                detail="BETA: 0 contract(s) ..., 1 contract(s) ...")
    base.update(over)
    return FutEqNotComputed(**base)


# ---------------------------------------------------------------- inputs_missing()

@pytest.mark.parametrize("kinds, text", [
    ([BHAVCOPY], "inputs missing: F&O bhavcopy"),
    ([CONTRACT_DELTA], "inputs missing: Contract_Delta"),
    ([BHAVCOPY, CONTRACT_DELTA], "inputs missing: F&O bhavcopy, Contract_Delta"),
    ([CONTRACT_DELTA, BHAVCOPY], "inputs missing: F&O bhavcopy, Contract_Delta"),
])
def test_the_missing_inputs_reason_names_kinds_in_one_order(kinds, text):
    assert inputs_missing(kinds) == text


@pytest.mark.parametrize("kinds", [[], ["Contract_Delta_13102026.csv"], [BHAVCOPY, BHAVCOPY]])
def test_a_missing_inputs_reason_needs_known_kinds_once_each(kinds):
    with pytest.raises(ValueError):
        inputs_missing(kinds)


# ---------------------------------------------------------------- FutEqCheck

def test_a_consistent_check_constructs():
    a_check()
    a_check(published=D("250"), inside=False, first_cause=CAUSE_ABOVE_UPPER,
            netting_share=D("-0.25"))
    a_check(absolute=D(0), signed=D(0), published=D(0), upper=D(0), netting_share=None,
            above_one_side=False)


@pytest.mark.parametrize("over, match", [
    (dict(extra=1), "extra"),
    (dict(netting_share=None), "netting share"),
    (dict(absolute=D(0), signed=D(0)), "netting share"),
    (dict(inside=False), "first cause"),
    (dict(first_cause=CAUSE_ABOVE_UPPER), "first cause"),
    (dict(inside=False, first_cause="some other cause"), "first cause"),
    (dict(published=150.0), "Decimal"),
    (dict(upper=200), "Decimal"),
    (dict(open_interest=True), "int"),
    (dict(isin=""), "ISIN"),
    (dict(symbol=""), "symbol"),
])
def test_a_check_that_disagrees_with_itself_is_refused(over, match):
    with pytest.raises(ValueError, match=match):
        a_check(**over)


def test_a_check_is_built_from_the_score_with_nothing_recomputed():
    sums = SideSums(signed=D("40"), absolute=D("100"), open_interest=100)
    score = score_stock_day(D("150"), sums, published_oi=110, allowance=D(0))
    got = FutEqCheck.from_score(DAY, "INE000A01010", "ALPHA", sums, 110, score)
    assert got == a_check(signed=D("40"), published_oi=110, extra=10, upper=D("220"),
                          netting_share=D("0.25"))


def test_nothing_to_net_is_stored_as_no_netting_share():
    sums = SideSums(signed=D(0), absolute=D(0), open_interest=0)
    score = score_stock_day(D(0), sums, published_oi=0, allowance=D(0))
    got = FutEqCheck.from_score(DAY, "INE000A01010", "ALPHA", sums, 0, score)
    assert got.netting_share is None and got.inside


# ---------------------------------------------------------------- FutEqNotComputed

def test_a_consistent_not_computed_constructs():
    a_gap()
    a_gap(reason=NOT_IN_BHAVCOPY, detail="")
    a_gap(isin="", reason=NOT_IN_COMBINEOI, detail="")


@pytest.mark.parametrize("over, match", [
    (dict(reason="something else"), "reason"),
    (dict(isin=""), "ISIN"),                                   # only NOT_IN_COMBINEOI has none
    (dict(reason=NOT_IN_COMBINEOI), "ISIN"),                   # and it never has one
    (dict(symbol=""), "symbol"),
])
def test_a_not_computed_that_disagrees_with_itself_is_refused(over, match):
    with pytest.raises(ValueError, match=match):
        a_gap(**over)


# ---------------------------------------------------------------- FutEqResult

def test_a_result_holds_one_day():
    got = FutEqResult(D("5e-9"), SHA_A, SHA_B, (a_check(),), (a_gap(),))
    assert got.trade_date == DAY


def test_a_result_of_not_computed_stock_days_only_is_still_a_result():
    assert FutEqResult(D("5e-9"), SHA_A, SHA_B, (), (a_gap(),)).trade_date == DAY


@pytest.mark.parametrize("make, match", [
    (lambda: FutEqResult(D("5e-9"), SHA_A, SHA_B), "empty"),
    (lambda: FutEqResult(D("5e-9"), SHA_A, SHA_B,
                         (a_check(), a_check(symbol="OTHER"))), "INE000A01010"),
    (lambda: FutEqResult(D("5e-9"), SHA_A, SHA_B, (a_check(),),
                         (a_gap(symbol="ALPHA", isin="INE000Z01010"),)), "ALPHA"),
    (lambda: FutEqResult(D("5e-9"), SHA_A, SHA_B, (a_check(),),
                         (a_gap(trade_date=dt.date(2026, 10, 12)),)), "dates"),
    (lambda: FutEqResult(D(0), SHA_A, SHA_B, (a_check(),)), "allowance"),
    (lambda: FutEqResult(5e-9, SHA_A, SHA_B, (a_check(),)), "allowance"),
    (lambda: FutEqResult(D("5e-9"), "abc", SHA_B, (a_check(),)), "sha256"),
    (lambda: FutEqResult(D("5e-9"), SHA_A, SHA_B, [a_check()]), "tuple"),
])
def test_a_result_that_disagrees_with_itself_is_refused(make, match):
    with pytest.raises(ValueError, match=match):
        make()


def test_two_bhavcopy_only_stocks_both_have_no_isin_and_are_still_two_rows():
    gaps = (a_gap(symbol="X", isin="", reason=NOT_IN_COMBINEOI, detail=""),
            a_gap(symbol="Y", isin="", reason=NOT_IN_COMBINEOI, detail=""))
    assert len(FutEqResult(D("5e-9"), SHA_A, SHA_B, (a_check(),), gaps).not_computed) == 2


def test_the_rows_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        a_check().inside = False
