"""Tests for moneyness_bucket() and days_bucket() (DECISIONS.md #024 item 9).

Written by Claude before the functions, which are Chintamani's.

    moneyness_bucket(strike, spot, edges)   K/S, half-open [low, high)
    days_bucket(days, edges)                calendar days to expiry, half-open (low, high]

Both return the bucket's index: 0 below the first edge, len(edges) above the last. The edges are
config/deltas.yaml's, passed in.

"Exactly on an edge" means the published numbers' ratio is exactly the edge: strike 9.45 on a
spot of 10.50 is K/S = 0.90 exactly, and goes up into [0.90, 0.97). Several of the cases below
are ones where the obvious arithmetic does not see that.
"""

from __future__ import annotations

import math
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from sentinel.delta_buckets import days_bucket, moneyness_bucket
from sentinel.delta_inputs import load_delta_config

EDGES = (0.90, 0.97, 1.03, 1.10)        # config/deltas.yaml, written out so a change shows
DAYS = (7, 30, 90)


def test_the_edges_here_are_the_configs():
    config = load_delta_config()
    assert config.moneyness_edges == EDGES
    assert config.days_to_expiry_edges == DAYS


# ---------------------------------------------------------------------------
# moneyness_bucket
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("strike, spot, bucket", [
    ("50", 100.0, 0), ("89.95", 100.0, 0),
    ("90", 100.0, 1), ("95", 100.0, 1), ("96.95", 100.0, 1),
    ("97", 100.0, 2), ("100", 100.0, 2), ("102.95", 100.0, 2),
    ("103", 100.0, 3), ("109.95", 100.0, 3),
    ("110", 100.0, 4), ("300", 100.0, 4),
])
def test_each_bucket_on_a_round_spot(strike, spot, bucket):
    assert moneyness_bucket(Decimal(strike), spot, EDGES) == bucket


@pytest.mark.parametrize("strike, spot, bucket", [
    ("9.45", 10.5, 1), ("11.7", 13.0, 1),           # K/S = 0.90 exactly
    ("130.95", 135.0, 2), ("261.9", 270.0, 2),      # 0.97
    ("262.65", 255.0, 3), ("551.05", 535.0, 3),     # 1.03
    ("12.1", 11.0, 4), ("13.2", 12.0, 4),           # 1.10
])
def test_a_ratio_exactly_on_an_edge_goes_up(strike, spot, bucket):
    """Each of these is exactly on an edge in decimal, and each falls just below it in binary:
    try 9.45 / 10.5 in Python. The rule is about the published numbers, not their floats."""
    assert moneyness_bucket(Decimal(strike), spot, EDGES) == bucket


def test_a_spot_that_binary_cannot_hold_is_read_as_published():
    """Every exact-edge case above has a spot binary holds exactly (10.5, 135.0, ...): with
    strikes on a 0.05 grid and spots in paise, an exact edge forces the spot to a multiple of
    0.5. Strike 22.11 on 20.10 is 1.10 exactly, and 20.1 in binary is 20.10000000000000142...,
    so reading the spot's binary value puts it a bucket low. Added after the mutation check."""
    assert moneyness_bucket(Decimal("22.11"), 20.1, EDGES) == 4


def test_a_ratio_just_below_an_edge_stays_below():
    assert moneyness_bucket(Decimal("102.99"), 100.0, EDGES) == 2
    assert moneyness_bucket(Decimal("9.44"), 10.5, EDGES) == 0


def test_it_is_strike_over_spot_not_spot_over_strike():
    # K/S = 0.80 is the bottom bucket; S/K = 1.25 would be the top one.
    assert moneyness_bucket(Decimal("80"), 100.0, EDGES) == 0
    assert moneyness_bucket(Decimal("125"), 100.0, EDGES) == 4


def test_the_moneyness_edges_are_the_argument():
    assert moneyness_bucket(Decimal("99"), 100.0, (1.0,)) == 0
    assert moneyness_bucket(Decimal("100"), 100.0, (1.0,)) == 1
    assert moneyness_bucket(Decimal("100"), 100.0, (0.5, 2.0)) == 1


def test_a_real_index_strike_on_the_money():
    assert moneyness_bucket(Decimal("25750"), 25000.0, EDGES) == 3     # 1.03 exactly
    assert moneyness_bucket(Decimal("25000"), 25010.5, EDGES) == 2


def test_the_moneyness_bucket_is_an_int():
    assert type(moneyness_bucket(Decimal("100"), 100.0, EDGES)) is int


@pytest.mark.parametrize("spot", [0.0, -100.0, math.nan, math.inf, True])
def test_a_spot_that_is_not_a_number_above_zero_raises(spot):
    with pytest.raises(ValueError):
        moneyness_bucket(Decimal("100"), spot, EDGES)


@pytest.mark.parametrize("strike", ["0", "-5", "NaN", "Infinity"])
def test_a_strike_that_is_not_a_number_above_zero_raises(strike):
    with pytest.raises(ValueError):
        moneyness_bucket(Decimal(strike), 100.0, EDGES)


@pytest.mark.parametrize("strike", [100.0, 100])
def test_a_strike_that_is_not_a_decimal_raises_a_value_error(strike):
    """The readers key strikes as Decimal. A float or int one is a bug upstream, and gets the
    function's own ValueError, not an AttributeError from inside it."""
    with pytest.raises(ValueError, match="Decimal"):
        moneyness_bucket(strike, 100.0, EDGES)


strikes = st.integers(min_value=1, max_value=2_000_000).map(lambda n: Decimal(n) / 20)  # 0.05 grid
spots = st.integers(min_value=100, max_value=10_000_000).map(lambda n: n / 100)          # paise


@given(strikes, spots)
def test_every_contract_gets_exactly_one_moneyness_bucket(strike, spot):
    assert moneyness_bucket(strike, spot, EDGES) in range(len(EDGES) + 1)


@given(strikes, strikes, spots)
def test_a_higher_strike_is_never_in_a_lower_bucket(a, b, spot):
    low, high = sorted((a, b))
    assert moneyness_bucket(low, spot, EDGES) <= moneyness_bucket(high, spot, EDGES)


# ---------------------------------------------------------------------------
# days_bucket
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("days, bucket", [
    (1, 0), (6, 0), (7, 0),
    (8, 1), (30, 1),
    (31, 2), (90, 2),
    (91, 3), (400, 3),
])
def test_each_days_bucket(days, bucket):
    assert days_bucket(days, DAYS) == bucket


def test_exactly_on_an_edge_stays_in_the_lower_bucket():
    """(low, high]: 7 days is "within a week"."""
    assert [days_bucket(d, DAYS) for d in (7, 30, 90)] == [0, 1, 2]


def test_the_days_edges_are_the_argument():
    assert days_bucket(10, (10,)) == 0
    assert days_bucket(11, (10,)) == 1


@pytest.mark.parametrize("days", [0, -1])
def test_no_day_left_raises(days):
    """Same-day expiries are not in NSE's end-of-day file, so 0 days can only be a bug."""
    with pytest.raises(ValueError):
        days_bucket(days, DAYS)


@pytest.mark.parametrize("days", [7.0, 7.5, True, Decimal(7)])
def test_days_must_be_whole_calendar_days(days):
    """(expiry - trade date).days, an int (#024 item 9). A float is T x 365 by mistake, which
    would move contracts between buckets with the valuation time. True is an int in Python."""
    with pytest.raises((TypeError, ValueError)):
        days_bucket(days, DAYS)


def test_the_days_bucket_is_an_int():
    assert type(days_bucket(7, DAYS)) is int


@given(st.integers(min_value=1, max_value=4000), st.integers(min_value=1, max_value=4000))
def test_every_contract_gets_exactly_one_days_bucket_and_later_is_never_lower(a, b):
    assert days_bucket(a, DAYS) in range(len(DAYS) + 1)
    low, high = sorted((a, b))
    assert days_bucket(low, DAYS) <= days_bucket(high, DAYS)
