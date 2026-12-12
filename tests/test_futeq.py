"""Tests for futeq.py, the bound on FutEq OI from public data (DECISIONS.md #026).

Written by Claude before the functions, which are Chintamani's. Every number is made up. Tests
that rest on one of #026 item 4's defaults say which, so an answer there changes a test here.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from sentinel.delta_types import NotComputable
from sentinel.futeq import (
    CAUSE_ABOVE_UPPER, CAUSE_BELOW_ZERO, CAUSE_EXTRA_NEGATIVE, NOTHING_TO_NET, SideSums,
    score_stock_day, side_sums,
)

NO_ALLOWANCE = D(0)
EIGHT_DECIMALS = D("5e-9")     # half a unit in NSE's eighth decimal, #026 item 4 (a)


def sums(absolute, open_interest, signed=None):
    return SideSums(signed=D(signed if signed is not None else absolute),
                    absolute=D(absolute), open_interest=open_interest)


def score(published, s, *, published_oi=None, allowance=NO_ALLOWANCE):
    oi = s.open_interest if published_oi is None else published_oi
    return score_stock_day(D(published), s, published_oi=oi, allowance=allowance)


# ---------------------------------------------------------------------------
# side_sums()
# ---------------------------------------------------------------------------

def test_no_contracts_sum_to_zero():
    assert side_sums([]) == SideSums(signed=D(0), absolute=D(0), open_interest=0)


def test_a_put_lowers_the_signed_sum_and_raises_the_absolute_one():
    # A future, a call and a put: 100 x 1, 200 x 0.5, 300 x -0.4.
    got = side_sums([(100, D("1")), (200, D("0.5")), (300, D("-0.4"))])
    assert got.signed == D("80")          # 100 + 100 - 120
    assert got.absolute == D("320")       # 100 + 100 + 120
    assert got.open_interest == 600


def test_the_sums_are_exact_decimals():
    got = side_sums([(3, D("0.12345678")), (7, D("-0.87654321"))])
    assert type(got.signed) is D and type(got.absolute) is D and type(got.open_interest) is int
    assert got.signed == D("-5.76543213")          # 0.37037034 - 6.13580247
    assert got.absolute == D("6.50617281")


def test_a_contract_with_no_open_interest_adds_nothing():
    got = side_sums([(0, D("0.5")), (10, D("1"))])
    assert got == SideSums(signed=D(10), absolute=D(10), open_interest=10)


def test_a_float_delta_is_refused():
    with pytest.raises(ValueError):
        side_sums([(100, 0.5)])


@pytest.mark.parametrize("delta", ["1.00000001", "-1.00000001", "2"])
def test_a_delta_outside_minus_one_to_one_is_refused(delta):
    with pytest.raises(ValueError):
        side_sums([(100, D(delta))])


@pytest.mark.parametrize("delta", ["1", "-1", "0"])
def test_a_delta_of_exactly_one_minus_one_or_zero_is_kept(delta):
    assert side_sums([(100, D(delta))]).absolute == 100 * abs(D(delta))


def test_a_negative_open_interest_is_refused():
    with pytest.raises(ValueError):
        side_sums([(-100, D("0.5"))])


# ---------------------------------------------------------------------------
# score_stock_day(): the bound
# ---------------------------------------------------------------------------

def test_two_clients_one_long_one_short_a_future_reach_the_top_with_no_netting():
    # One contract, OI 100: one client long 100 futures, one short 100. FutEq OI is
    # |100| + |-100| = 200, twice the one-side sum. This is the bound reached.
    got = score(200, sums(100, 100))
    assert got.upper == D(200)
    assert got.inside and got.cause is None
    assert got.netting_share == D(0)
    assert got.above_one_side


def test_every_client_hedged_gives_zero_and_a_netting_share_of_one():
    got = score(0, sums(100, 100))
    assert got.inside and got.cause is None
    assert got.netting_share == D(1)
    assert not got.above_one_side


def test_the_netting_share_between_the_ends():
    got = score(900, sums(1000, 2800))
    assert got.inside
    assert got.netting_share == D("0.55")          # 1 - 900 / 2000
    assert not got.above_one_side                   # 900 <= 1000


def test_the_top_of_the_bound_is_inside_and_just_above_it_is_a_break():
    assert score(200, sums(100, 100)).inside
    got = score("200.00000001", sums(100, 100))
    assert not got.inside and got.cause == CAUSE_ABOVE_UPPER


def test_a_published_figure_below_zero_is_a_break():
    got = score("-0.00000001", sums(100, 100))
    assert not got.inside and got.cause == CAUSE_BELOW_ZERO


def test_the_extra_open_interest_widens_the_top_by_twice_itself():
    # combineoi holds 50 shares more than NSE's bhavcopy; their |delta| is at most 1, and each
    # has two holders.
    got = score(300, sums(100, 100), published_oi=150)
    assert got.upper == D(300) and got.inside
    assert not score("300.00000001", sums(100, 100), published_oi=150).inside


def test_a_negative_extra_is_a_break_never_clipped_to_zero():
    # #026 item 4 (c) default.
    got = score(100, sums(100, 100), published_oi=99)
    assert not got.inside and got.cause == CAUSE_EXTRA_NEGATIVE


# ---------------------------------------------------------------------------
# score_stock_day(): the rounding allowance, #026 item 4 (a) default
# ---------------------------------------------------------------------------

def test_the_allowance_widens_the_top_per_share_on_each_side():
    # A billion shares at 5e-9 is 5 shares a side: the top is 2 x (1000 + 5) = 2010.
    s = sums(1000, 1_000_000_000)
    got = score(2010, s, allowance=EIGHT_DECIMALS)
    assert got.upper == D(2010) and got.inside
    assert not score("2010.00000001", s, allowance=EIGHT_DECIMALS).inside


def test_the_one_side_test_allows_for_the_rounding_and_the_extra():
    # The most a one-side count can be: absolute + allowance x OI + extra = 1000 + 5 + 50.
    s = sums(1000, 1_000_000_000)
    oi = 1_000_000_050
    assert not score(1055, s, published_oi=oi, allowance=EIGHT_DECIMALS).above_one_side
    assert score("1055.00000001", s, published_oi=oi, allowance=EIGHT_DECIMALS).above_one_side


# ---------------------------------------------------------------------------
# score_stock_day(): the netting share and its edges
# ---------------------------------------------------------------------------

def test_the_netting_share_leaves_out_the_extra_and_the_allowance():
    # #026 item 4 (b) default: the denominator is 2 x absolute, as decided.
    got = score(150, sums(100, 1_000_000_000), published_oi=1_000_000_050,
                allowance=EIGHT_DECIMALS)
    assert got.netting_share == D("0.25")           # 1 - 150 / 200


def test_a_stock_with_nothing_to_net_is_inside_at_zero_but_has_no_netting_share():
    # #026 item 4 (d) default.
    got = score(0, sums(0, 0))
    assert got.inside and got.cause is None
    assert isinstance(got.netting_share, NotComputable)
    assert got.netting_share.reason == NOTHING_TO_NET


def test_open_interest_whose_deltas_are_all_zero_has_nothing_to_net_either():
    got = score(0, sums(0, 500))
    assert isinstance(got.netting_share, NotComputable)
    assert got.netting_share.reason == NOTHING_TO_NET


def test_with_nothing_to_net_and_no_open_interest_any_published_figure_above_zero_is_a_break():
    # #026 item 4 (d), my addition: the top is 0 here.
    got = score("0.00000001", sums(0, 0))
    assert not got.inside and got.cause == CAUSE_ABOVE_UPPER


def test_with_nothing_to_net_the_allowance_and_the_extra_still_set_the_top():
    # #026 item 4 (d), Claude's note: printed deltas all 0 on 500 shares leave a top of
    # 2 x 5e-9 x 500 = 0.000005, and 10 extra shares add 20.
    assert score("0.000005", sums(0, 500), allowance=EIGHT_DECIMALS).inside
    assert not score("0.00000501", sums(0, 500), allowance=EIGHT_DECIMALS).inside
    assert score(20, sums(0, 500), published_oi=510).inside


def test_the_netting_share_can_be_negative_only_outside_the_bound():
    # Above the top the share goes below 0. It is still reported; the break says why.
    got = score(250, sums(100, 100))
    assert not got.inside and got.netting_share == D("-0.25")


def test_the_score_keeps_the_published_figure_and_is_exact():
    # Made-up numbers with NSE's eight decimals. (The first version used a real combineoi row;
    # test_nse_local caught it, 17 Nov.)
    got = score("1234567.12345678", sums("1000000", 2_000_000))
    assert got.published == D("1234567.12345678")
    assert type(got.upper) is D and type(got.netting_share) is D


def test_a_float_published_figure_is_refused():
    with pytest.raises(ValueError):
        score_stock_day(200.0, sums(100, 100), published_oi=100, allowance=NO_ALLOWANCE)


# ---------------------------------------------------------------------------
# The guards Chintamani added beyond the spec, and his cause order. Written after his code,
# to close the mutation check's survivors (17 Nov).
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("oi", [True, 100.0, NotComputable("FO bhavcopy OpnIntrst: blank")])
def test_an_open_interest_that_is_not_a_plain_int_is_refused(oi):
    # True is an int in Python; a NotComputable cell from the parser must not be summed.
    with pytest.raises(ValueError):
        side_sums([(oi, D("0.5"))])


@pytest.mark.parametrize("delta", [D("NaN"), D("sNaN"), D("Infinity")])
def test_a_delta_that_is_not_finite_is_refused_with_a_value_error(delta):
    with pytest.raises(ValueError):
        side_sums([(100, delta)])


@pytest.mark.parametrize("published", [D("NaN"), D("Infinity"), D("-Infinity")])
def test_a_published_figure_that_is_not_finite_is_refused(published):
    with pytest.raises(ValueError):
        score_stock_day(published, sums(100, 100), published_oi=100, allowance=NO_ALLOWANCE)


@pytest.mark.parametrize("published_oi", [100.0, True, D(100)])
def test_a_published_open_interest_that_is_not_a_plain_int_is_refused(published_oi):
    with pytest.raises(ValueError):
        score_stock_day(D(200), sums(100, 100), published_oi=published_oi,
                        allowance=NO_ALLOWANCE)


@pytest.mark.parametrize("allowance", [5e-9, 0, D("NaN"), D("Infinity"), D("-5e-9")])
def test_an_allowance_that_is_not_a_finite_decimal_of_zero_or_more_is_refused(allowance):
    with pytest.raises(ValueError):
        score_stock_day(D(200), sums(100, 100), published_oi=100, allowance=allowance)


def test_a_negative_extra_does_not_lower_the_top():
    # The extra is clipped at 0 for the bound's value; the break is what reports it.
    got = score(100, sums(100, 100), published_oi=99)
    assert got.upper == D(200)
    assert not got.above_one_side


@pytest.mark.parametrize("published", ["-1", "201"])
def test_a_negative_extra_is_the_cause_whatever_else_is_wrong(published):
    # Chintamani's order: the extra first, since with it the inputs disagree.
    got = score(published, sums(100, 100), published_oi=99)
    assert got.cause == CAUSE_EXTRA_NEGATIVE
