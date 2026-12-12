"""Tests for shapley_shares(value, switches) (DECISIONS.md #024 item 8).

Written by Claude before the function, which is Chintamani's.

`value` takes a frozenset of the switches turned on and returns a number; `switches` names
them. Each switch's share is its effect when turned on - value after minus value before -
averaged over every order of turning all the switches on one at a time.

Most cases use small made-up value functions whose shares can be worked out by hand. The last
ones use the real corner function from delta_score.py.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from sentinel.delta_shapley import shapley_shares


def table(values: dict[str, float]):
    """A value function from a table keyed by the switches' letters: "" is none, "ab" is a and
    b. It refuses anything that is not a frozenset of known switches, so a test fails if
    shapley_shares() asks about a corner that does not exist."""
    def value(on):
        assert isinstance(on, frozenset), f"value() was given a {type(on).__name__}"
        name = "".join(sorted(on))
        assert name in values, f"value() was asked about {sorted(on)}"
        return values[name]
    return value


def all_subsets(names):
    return ["".join(c) for r in range(len(names) + 1) for c in itertools.combinations(names, r)]


# ---------------------------------------------------------------------------
# Worked by hand
# ---------------------------------------------------------------------------

def test_two_switches_by_hand():
    """Order a-then-b: a adds 1, b adds 5. Order b-then-a: b adds 2, a adds 4.
    a: (1 + 4) / 2 = 2.5.  b: (5 + 2) / 2 = 3.5.  Together 6, the whole gap."""
    v = table({"": 0.0, "a": 1.0, "b": 2.0, "ab": 6.0})
    assert shapley_shares(v, ("a", "b")) == pytest.approx({"a": 2.5, "b": 3.5}, abs=1e-15)


def test_not_one_order_only():
    """Turning a on first and then b would give a 1 and b 5. Shapley averages both orders."""
    v = table({"": 0.0, "a": 1.0, "b": 2.0, "ab": 6.0})
    assert shapley_shares(v, ("a", "b"))["a"] == pytest.approx(2.5, abs=1e-15)


def test_an_effect_that_needs_two_switches_is_shared_between_them():
    """v = 1 when a and b are both on, plus 2 whenever c is on. Alone, a and b do nothing - their
    solo effects are 0 - but together they make 1, and Shapley splits it 0.5 and 0.5."""
    values = {s: (1.0 if {"a", "b"} <= set(s) else 0.0) + (2.0 if "c" in s else 0.0)
              for s in all_subsets("abc")}
    assert shapley_shares(table(values), ("a", "b", "c")) == pytest.approx(
        {"a": 0.5, "b": 0.5, "c": 2.0}, abs=1e-15)


def test_an_additive_value_gives_each_switch_its_own_weight():
    weights = {"a": 0.25, "b": -1.5, "c": 3.0}
    values = {s: sum(weights[x] for x in s) for s in all_subsets("abc")}
    got = shapley_shares(table(values), ("a", "b", "c"))
    assert got == pytest.approx(weights, abs=1e-15)


def test_switches_that_play_the_same_part_get_the_same_share():
    values = {s: float(len(s) ** 2) for s in all_subsets("abc")}         # 0, 1, 4, 9
    assert shapley_shares(table(values), ("a", "b", "c")) == pytest.approx(
        {"a": 3.0, "b": 3.0, "c": 3.0}, abs=1e-15)


def test_a_switch_that_never_changes_anything_gets_exactly_zero():
    values = {s: (2.0 if "a" in s else 0.0) * (3.0 if "b" in s else 1.0) for s in all_subsets("abc")}
    got = shapley_shares(table(values), ("a", "b", "c"))
    assert got["c"] == 0.0


# ---------------------------------------------------------------------------
# What must hold for any value function
# ---------------------------------------------------------------------------

values_for_three = st.fixed_dictionaries(
    {s: st.floats(min_value=-1.0, max_value=1.0) for s in all_subsets("abc")})


@given(values_for_three)
def test_the_shares_add_up_to_the_whole_gap(values):
    got = shapley_shares(table(values), ("a", "b", "c"))
    assert sum(got.values()) == pytest.approx(values["abc"] - values[""], abs=1e-12)


@given(values_for_three)
def test_the_order_the_switches_are_named_in_does_not_matter(values):
    v = table(values)
    first = shapley_shares(v, ("a", "b", "c"))
    for order in itertools.permutations("abc"):
        assert shapley_shares(v, order) == pytest.approx(first, abs=1e-12)


def test_it_returns_one_float_per_switch_and_nothing_else():
    v = table({s: float(len(s)) for s in all_subsets("abc")})
    got = shapley_shares(v, ("a", "b", "c"))
    assert set(got) == {"a", "b", "c"}
    assert all(type(x) is float for x in got.values())


def test_one_switch_gets_the_whole_gap():
    assert shapley_shares(table({"": 0.4, "a": 0.9}), ("a",)) == {"a": pytest.approx(0.5)}


def test_four_switches_work_as_well_as_three():
    """The function must not assume three switches: that is the caller's choice."""
    weights = {"a": 1.0, "b": 2.0, "c": 4.0, "d": 8.0}
    values = {s: sum(weights[x] for x in s) + (1.0 if {"a", "d"} <= set(s) else 0.0)
              for s in all_subsets("abcd")}
    got = shapley_shares(table(values), ("a", "b", "c", "d"))
    assert got == pytest.approx({"a": 1.5, "b": 2.0, "c": 4.0, "d": 8.5}, abs=1e-12)


def test_the_switches_may_come_as_any_iterable_even_a_one_pass_generator():
    v = table({"": 0.0, "a": 1.0, "b": 2.0, "ab": 6.0})
    assert shapley_shares(v, (s for s in "ab")) == pytest.approx({"a": 2.5, "b": 3.5}, abs=1e-15)
    assert shapley_shares(v, ["a", "b"]) == pytest.approx({"a": 2.5, "b": 3.5}, abs=1e-15)


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_each_corner_is_priced_once(n):
    """n switches have 2^n corners, but n! orders visit them over and over. On the real data
    each visit is a desk_delta() call, for every option and every setting. Added 15 Nov after
    the mutation check, to hold shapley_shares() to its own comment."""
    names = "abcd"[:n]
    calls = []
    base = table({s: float(len(s)) for s in all_subsets(names)})

    def counted(on):
        calls.append(on)
        return base(on)

    shapley_shares(counted, tuple(names))
    assert len(calls) == len(set(calls)) == 2 ** n


def test_a_switch_named_twice_is_refused():
    v = table({"": 0.0, "a": 1.0})
    with pytest.raises(ValueError):
        shapley_shares(v, ("a", "a"))


# ---------------------------------------------------------------------------
# On the real corners
# ---------------------------------------------------------------------------

def _desk(forward_source):
    from decimal import Decimal
    from types import MappingProxyType

    from sentinel.book import Instrument
    from sentinel.delta_inputs import DeltaInput, Group, Listing
    from sentinel.delta_score import Setting, desk_inputs

    inp = DeltaInput(
        trade_date=dt.date(2026, 11, 3), symbol="ALPHA", instrument=Instrument.CE,
        expiry=dt.date(2026, 11, 24), strike=Decimal("100"), nse_factor=0.5, group=Group.STOCK,
        spots=MappingProxyType({"fovolt_a": 101.2}), vol_f=0.30, vol_n=0.32, vol_rule="F",
        expiry_day_end=dt.time(15, 40), rate=0.055, option_close=5.10, option_settlement=5.15,
        forward_source=forward_source,
        futures_close=101.9 if forward_source.value == "future" else None,
        listing=Listing.NSE_LISTED)
    return desk_inputs(inp, Setting(dt.time(15, 40)), minutes_in_year=525_600)


def test_on_the_real_corners_the_shares_add_up_to_desk_minus_nse():
    from sentinel.delta_inputs import ForwardSource
    from sentinel.delta_score import SWITCHES, corner

    d = _desk(ForwardSource.FUTURE)
    got = shapley_shares(lambda on: corner(d, on), SWITCHES)
    gap = corner(d, frozenset(SWITCHES)) - corner(d, frozenset())
    assert set(got) == set(SWITCHES)
    assert sum(got.values()) == pytest.approx(gap, abs=1e-14)
    assert all(math.isfinite(x) for x in got.values())


def test_with_no_traded_future_the_forwards_share_is_exactly_zero():
    """With carry, the forward switch changes nothing in any corner, so every one of its effects
    is exactly 0.0 - not 1e-17. Its share must be exactly zero too."""
    from sentinel.delta_inputs import ForwardSource
    from sentinel.delta_score import SWITCHES, corner

    d = _desk(ForwardSource.CARRY_NO_FUTURE)
    assert shapley_shares(lambda on: corner(d, on), SWITCHES)["forward"] == 0.0
