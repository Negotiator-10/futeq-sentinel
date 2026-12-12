"""Tests for `sentinel.delta`, written before the functions (`DECISIONS.md` #024).

Grouped by what each one defends:

* **time to expiry** - NSE's three worked examples in SURV70553 Annexure 2, the truncation to the
  whole minute, and that the end time and the divisor are arguments, never constants;
* **nse_delta()** - Annexure 2's call, put and future, checked against a textbook figure and
  against properties that hold for every input;
* **desk_delta()** - the anchor: at S*e^(rT), historical vol and no discount it must equal
  nse_delta() (the spot-to-forward puzzle, 13 Nov), and the discount switch is exactly e^(-rT);
* **implied_vol()** - a textbook figure, put-call agreement, and NotComputable for prices no
  vol can produce;
* **what each refuses** - t <= 0 and vol <= 0 raise ValueError (an upstream bug, not an
  illiquid contract), a rate given as a percentage raises, and every argument after `kind` is
  keyword-only.

No NSE row is used here: the reference numbers are NSE's published worked examples and two
figures from Hull's *Options, Futures, and Other Derivatives*, Black-Scholes-Merton chapter.
Scoring against NSE's real `Contract_Delta` rows is the harness's job, on data in `data/`.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sentinel.book import Instrument
from sentinel.delta import desk_delta, implied_vol, nse_delta, time_to_expiry
from sentinel.delta_types import NotComputable
from sentinel.rules import load_rules

CE, PE, FUT = Instrument.CE, Instrument.PE, Instrument.FUT

#: Before SURV75524 (31 Jul 2026) the expiry day ended at 15:30, and NSE's worked examples use
#: that. They are tests of the counting, so they pass the old end time explicitly.
END_1530 = dt.time(15, 30)


@pytest.fixture(scope="module")
def rules():
    return load_rules(warn=False)


@pytest.fixture(scope="module")
def minutes_in_year(rules) -> int:
    return rules.value("mechanics.delta.minutes_in_year")


def _hhmm(text: str) -> dt.time:
    return dt.datetime.strptime(text, "%H:%M").time()


def _number(x: object) -> float:
    """A finite float, or the test fails. Two functions that both return None agree under
    `pytest.approx(None)`, so every test comparing two results checks this first: agreement
    between two non-answers is not a match (reconcile()'s lesson, 6 Nov)."""
    assert isinstance(x, float) and math.isfinite(x), f"expected a finite float, got {x!r}"
    return x


# ---------------------------------------------------------------------------
# time to expiry
# ---------------------------------------------------------------------------


def test_nse_example_1_six_days_out(minutes_in_year):
    """SURV70553 Annexure 2, Example 1: 15:00:05 on 24 Sep 2025 for a 30 Sep 2025 expiry.
    540 (9 hours left) + 7,200 (25 to 29 Sep) + 930 (midnight to 15:30) = 8,670 minutes."""
    t = time_to_expiry(dt.datetime(2025, 9, 24, 15, 0, 5), dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=minutes_in_year)
    assert t == pytest.approx(8_670 / 525_600, rel=1e-12, abs=0)
    assert round(t, 4) == 0.0165


def test_nse_example_2_on_expiry_day(minutes_in_year):
    """Example 2: 15:00:33 on the expiry day itself, so 15:00 to 15:30 = 30 minutes."""
    t = time_to_expiry(dt.datetime(2025, 9, 30, 15, 0, 33), dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=minutes_in_year)
    assert t == pytest.approx(30 / 525_600, rel=1e-12, abs=0)
    assert round(t, 4) == 0.0001


def test_nse_example_3_across_the_hour(minutes_in_year):
    """Example 3: 14:29:31 on the expiry day. 14:29 to 15:30 = 61 minutes, not 60: the seconds
    are dropped before counting, so the snapshot counts from 14:29."""
    t = time_to_expiry(dt.datetime(2025, 9, 30, 14, 29, 31), dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=minutes_in_year)
    assert t == pytest.approx(61 / 525_600, rel=1e-12, abs=0)


def test_seconds_are_truncated_not_rounded(minutes_in_year):
    """15:00:00, 15:00:05 and 15:00:59 are all 15:00. 15:01:00 is one whole minute less.
    Rounding would put 15:00:59 at 15:01."""
    def t(h, m, s):
        return time_to_expiry(dt.datetime(2025, 9, 24, h, m, s), dt.date(2025, 9, 30),
                              expiry_day_end=END_1530, minutes_in_year=minutes_in_year)
    assert t(15, 0, 0) == t(15, 0, 5) == t(15, 0, 59)
    assert t(15, 0, 59) - t(15, 1, 0) == pytest.approx(1 / 525_600, rel=1e-9, abs=0)


def test_my_example_with_the_index_end_time(rules, minutes_in_year):
    """My read-back's example, with today's index rule from rules.yaml: valued at 15:30, expiry
    three days later at 15:40. 510 + 2 x 1,440 + 940 = 4,330 minutes, T = 0.00824."""
    end = _hhmm(rules.value("mechanics.delta.expiry_day_end_time_index"))
    assert end == dt.time(15, 40)
    t = time_to_expiry(dt.datetime(2026, 10, 30, 15, 30), dt.date(2026, 11, 2),
                       expiry_day_end=end, minutes_in_year=minutes_in_year)
    assert t == pytest.approx(4_330 / 525_600, rel=1e-12, abs=0)
    assert round(t, 5) == 0.00824


def test_the_end_time_moves_every_contracts_t_not_only_expiry_days(minutes_in_year):
    """Example 1 again, with 15:40 instead of 15:30: 8,680 minutes. Every option's T carries the
    expiry-day minutes, which is why the end time and the valuation time cannot be told apart
    in an end-of-day file (#024 item 3)."""
    t = time_to_expiry(dt.datetime(2025, 9, 24, 15, 0, 5), dt.date(2025, 9, 30),
                       expiry_day_end=dt.time(15, 40), minutes_in_year=minutes_in_year)
    assert t == pytest.approx(8_680 / 525_600, rel=1e-12, abs=0)


def test_the_divisor_is_the_argument_not_a_constant():
    """Passing 1,440 makes T a count of days. A function with 525,600 written into it fails."""
    t = time_to_expiry(dt.datetime(2025, 9, 24, 15, 0, 5), dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=1_440)
    assert t == pytest.approx(8_670 / 1_440, rel=1e-12, abs=0)


def test_the_config_divisor_is_365_days_of_minutes(minutes_in_year):
    """Not 8,670, the worked example's numerator, which once sat here (rules.yaml note)."""
    assert minutes_in_year == 365 * 24 * 60 == 525_600


@pytest.mark.parametrize("valuation", [
    dt.datetime(2025, 9, 30, 15, 30, 0),    # exactly at the end: T = 0
    dt.datetime(2025, 9, 30, 15, 30, 59),   # truncates to 15:30: still T = 0
    dt.datetime(2025, 9, 30, 16, 0, 0),     # after the end on expiry day
    dt.datetime(2025, 10, 1, 9, 15, 0),     # the day after expiry
])
def test_an_expired_contract_raises(valuation, minutes_in_year):
    """NSE's end-of-day file leaves out its own day's expiries, so a contract with no time left
    can only arrive through a bug upstream. ValueError, never a T of zero or below."""
    with pytest.raises(ValueError):
        time_to_expiry(valuation, dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=minutes_in_year)


def test_one_minute_before_the_end_is_one_minute(minutes_in_year):
    t = time_to_expiry(dt.datetime(2025, 9, 30, 15, 29, 59), dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=minutes_in_year)
    assert t == pytest.approx(1 / 525_600, rel=1e-12, abs=0)


def test_time_to_expiry_arguments_are_keyword_only():
    with pytest.raises(TypeError):
        time_to_expiry(dt.datetime(2025, 9, 24, 15, 0), dt.date(2025, 9, 30),  # type: ignore[misc]
                       END_1530, 525_600)


# ---------------------------------------------------------------------------
# inputs for the property tests
# ---------------------------------------------------------------------------
# Ranges a real contract can have. T starts at one day: the shortest contract in an end-of-day
# file expires the next calendar day (15:40 to 15:40 is 1,440 minutes).

spots = st.floats(min_value=10.0, max_value=50_000.0)
moneyness = st.floats(min_value=0.5, max_value=1.5)
times = st.floats(min_value=1_440 / 525_600, max_value=2.0)
rates = st.floats(min_value=0.0, max_value=0.15)
vols = st.floats(min_value=0.05, max_value=1.5)
option_kinds = st.sampled_from([CE, PE])
PROPERTY = settings(max_examples=300, deadline=None)

#: Hull, Black-Scholes-Merton chapter, worked example: S0 = 42, K = 40, r = 10%, sigma = 20%,
#: T = 0.5 gives d1 = 0.7693, so the call delta N(d1) = 0.7791 to four places.
HULL = dict(spot=42.0, strike=40.0, t=0.5, rate=0.10, vol=0.20)


# ---------------------------------------------------------------------------
# nse_delta()
# ---------------------------------------------------------------------------


def test_futures_delta_is_exactly_one():
    """Annexure 2 para 1.6. Not a computed number, so no tolerance."""
    assert nse_delta(FUT, **HULL) == 1


def test_textbook_call_delta():
    assert nse_delta(CE, **HULL) == pytest.approx(0.7791, abs=5e-5)


def test_textbook_put_delta():
    assert nse_delta(PE, **HULL) == pytest.approx(0.7791 - 1, abs=5e-5)


@PROPERTY
@given(spots, moneyness, times, rates, vols)
def test_call_minus_put_is_one(s, m, t, r, v):
    """Put-call parity: a call less a put on one strike is the stock, whose delta is 1."""
    args = dict(spot=s, strike=s * m, t=t, rate=r, vol=v)
    assert nse_delta(CE, **args) - nse_delta(PE, **args) == pytest.approx(1.0, abs=1e-12)


@PROPERTY
@given(spots, moneyness, times, rates, vols)
def test_deltas_stay_in_their_ranges(s, m, t, r, v):
    args = dict(spot=s, strike=s * m, t=t, rate=r, vol=v)
    assert 0.0 <= nse_delta(CE, **args) <= 1.0
    assert -1.0 <= nse_delta(PE, **args) <= 0.0


@PROPERTY
@given(spots, moneyness, times, rates, vols, st.floats(min_value=1e-6, max_value=0.5))
def test_call_delta_never_falls_as_spot_rises(s, m, t, r, v, bump):
    k = s * m
    lower = nse_delta(CE, spot=s, strike=k, t=t, rate=r, vol=v)
    higher = nse_delta(CE, spot=s * (1 + bump), strike=k, t=t, rate=r, vol=v)
    assert higher >= lower


def test_deep_in_and_out_of_the_money():
    deep_in = dict(spot=1_000.0, strike=100.0, t=0.05, rate=0.055, vol=0.3)
    deep_out = dict(spot=100.0, strike=1_000.0, t=0.05, rate=0.055, vol=0.3)
    assert nse_delta(CE, **deep_in) == pytest.approx(1.0, abs=1e-9)
    assert nse_delta(CE, **deep_out) == pytest.approx(0.0, abs=1e-9)
    assert nse_delta(PE, **deep_in) == pytest.approx(0.0, abs=1e-9)
    assert nse_delta(PE, **deep_out) == pytest.approx(-1.0, abs=1e-9)


# ---------------------------------------------------------------------------
# desk_delta()
# ---------------------------------------------------------------------------


@PROPERTY
@given(option_kinds, spots, moneyness, times, rates, vols)
def test_anchor_forward_at_carry_equals_nse_delta(kind, s, m, t, r, v):
    """The spot-to-forward puzzle, 13 Nov. With F = S*e^(rT), ln(F/K) = ln(S/K) + rT, so
    Black-76's d1 is NSE's d1. Undiscounted, at the same vol, the two deltas agree to rounding.
    1e-12, not equality: ln(S*e^(rT)/K) and ln(S/K) + rT differ in the last bits."""
    k = s * m
    nse = _number(nse_delta(kind, spot=s, strike=k, t=t, rate=r, vol=v))
    desk = _number(desk_delta(kind, forward=s * math.exp(r * t), strike=k, t=t, rate=r, vol=v,
                              discounted=False))
    assert desk == pytest.approx(nse, abs=1e-12)


@PROPERTY
@given(option_kinds, spots, moneyness, times, rates, vols)
def test_the_discount_switch_is_exactly_the_discount_factor(kind, s, m, t, r, v):
    """#024 item 8's third switch: discounting multiplies the delta by e^(-rT), and does nothing
    else. Puts included: e^(-rT) x (N(d1) - 1)."""
    args = dict(forward=s, strike=s * m, t=t, rate=r, vol=v)
    on = _number(desk_delta(kind, discounted=True, **args))
    off = _number(desk_delta(kind, discounted=False, **args))
    assert on == pytest.approx(math.exp(-r * t) * off, abs=1e-12)


@pytest.mark.parametrize("discounted", [False, True])
def test_a_futures_desk_delta_is_one_like_nses(discounted):
    """My decision, 13 Nov: both methods count a future as 1, so only options differ. Against
    spot it would be e^(rT); the docstring says so."""
    assert desk_delta(FUT, forward=42.0, strike=40.0, t=0.5, rate=0.10, vol=0.20,
                      discounted=discounted) == 1


# ---------------------------------------------------------------------------
# implied_vol()
# ---------------------------------------------------------------------------

#: Hull, Black-Scholes-Merton chapter, implied volatility: a European call with S0 = 21,
#: K = 20, r = 10%, T = 0.25 priced at 1.875 has an implied volatility of about 0.235. On the
#: forward F = S0*e^(rT) Black-76 prices it identically (the puzzle again), so the same vol
#: comes back. 0.2345 is that vol to four places, checked independently on 13 Nov 2026.
HULL_IV_ARGS = dict(forward=21.0 * math.exp(0.10 * 0.25), strike=20.0, t=0.25, rate=0.10)
HULL_CALL_PRICE = 1.875
#: The put on the same strike, by parity: p = c - S0 + K*e^(-rT).
HULL_PUT_PRICE = 1.875 - 21.0 + 20.0 * math.exp(-0.10 * 0.25)


def test_textbook_implied_vol():
    assert implied_vol(CE, price=HULL_CALL_PRICE, **HULL_IV_ARGS) == pytest.approx(
        0.2345, abs=5e-5)


def test_a_call_and_its_parity_put_give_the_same_vol():
    call_vol = _number(implied_vol(CE, price=HULL_CALL_PRICE, **HULL_IV_ARGS))
    put_vol = _number(implied_vol(PE, price=HULL_PUT_PRICE, **HULL_IV_ARGS))
    assert put_vol == pytest.approx(call_vol, abs=1e-6)


@pytest.mark.parametrize("kind, price, why", [
    (CE, 0.0, "a zero price"),
    (CE, -0.5, "a negative price"),
    # Discounted intrinsic of the call is e^(-rT) x (F - K), about 1.494. At or below it, no
    # positive vol fits.
    (CE, 1.0, "below the call's discounted intrinsic"),
    # A call can never be worth the discounted forward or more.
    (CE, 21.0, "at or above the call's upper bound"),
    # A put can never be worth the discounted strike or more.
    (PE, 20.0, "at or above the put's upper bound"),
])
def test_prices_no_vol_can_produce_are_not_computable(kind, price, why):
    """Not ValueError: an illiquid or stale price is a fact about the market, counted by reason
    in the score (#024 item 4), not a bug."""
    with pytest.raises(NotComputable) as caught:
        implied_vol(kind, price=price, **HULL_IV_ARGS)
    assert caught.value.reason.strip(), why


#: At the money (F = K), intrinsic is 0 and Black-76 at the search floor, vol 1e-6, still prices
#: the call near e^(-rT) F x 0.4 x 1e-6 x sqrt(T), about 3.9e-6. A positive price below that is
#: inside the no-arbitrage bounds but needs a vol below the search range.
ATM_IV_ARGS = dict(forward=20.0, strike=20.0, t=0.25, rate=0.10)

#: Each refusal branch, with two different prices that both land in it. At vol 5 (500%) the
#: Hull call is worth about 16.7, under its upper bound e^(-rT) F = 21.0, so 20.0 and 20.5 need
#: a vol above the range.
_REFUSALS = {
    "at or below intrinsic": (CE, (1.0, 1.2), HULL_IV_ARGS),
    "at or above upper bound": (CE, (21.0, 25.0), HULL_IV_ARGS),
    "needs a vol above the range": (CE, (20.0, 20.5), HULL_IV_ARGS),
    "needs a vol below the range": (CE, (1e-6, 2e-6), ATM_IV_ARGS),
}


def _refusal(kind, price, args) -> NotComputable:
    with pytest.raises(NotComputable) as caught:
        implied_vol(kind, price=price, **args)
    return caught.value


@pytest.mark.parametrize("branch", list(_REFUSALS))
def test_each_refusal_reason_is_a_fixed_category_with_the_numbers_in_detail(branch):
    """score() counts NotComputable by reason (#024 item 5). A reason carrying the contract's
    price would make every refused contract its own group of one, so the implied-vol refusals
    could not be counted by their reasons. The numbers belong in `detail`."""
    kind, (p1, p2), args = _REFUSALS[branch]
    first, second = _refusal(kind, p1, args), _refusal(kind, p2, args)
    assert first.reason == second.reason, branch
    assert not any(ch.isdigit() for ch in first.reason), first.reason
    assert first.detail is not None and str(p1) in first.detail, first.detail
    assert second.detail is not None and str(p2) in second.detail, second.detail


def test_the_four_refusals_have_four_different_reasons():
    """One category per cause, so the score can tell a stale wing price from a search limit."""
    reasons = {_refusal(kind, prices[0], args).reason
               for kind, prices, args in _REFUSALS.values()}
    assert len(reasons) == 4, reasons


def test_a_price_just_above_the_discounted_intrinsic_has_a_vol():
    """1.51 sits between the call's discounted intrinsic, e^(-rT) x (F - K) = 1.4938, and the
    undiscounted F - K = 1.5316. A real, small vol fits it. A bound that forgets the discount
    would refuse a computable price, and the score would count it as not computable."""
    vol = _number(implied_vol(CE, price=1.51, **HULL_IV_ARGS))
    assert 0.0 < vol < 0.2345


def test_a_future_has_no_implied_vol():
    """A future reaching implied_vol() is an upstream bug, like an expired contract."""
    with pytest.raises(ValueError):
        implied_vol(FUT, price=21.0, **HULL_IV_ARGS)


# ---------------------------------------------------------------------------
# what each refuses
# ---------------------------------------------------------------------------

GOOD = dict(strike=40.0, t=0.5, rate=0.10, vol=0.20)


def _nse(**over):
    return nse_delta(CE, **{"spot": 42.0, **GOOD, **over})


def _desk(**over):
    return desk_delta(CE, **{"forward": 42.0, **GOOD, "discounted": True, **over})


def _iv(**over):
    args = {"price": HULL_CALL_PRICE, **HULL_IV_ARGS, **over}
    return implied_vol(CE, **args)


@pytest.mark.parametrize("call", [_nse, _desk, _iv], ids=["nse", "desk", "iv"])
@pytest.mark.parametrize("t", [0.0, -1 / 525_600])
def test_no_time_left_raises(call, t):
    with pytest.raises(ValueError):
        call(t=t)


@pytest.mark.parametrize("call", [_nse, _desk], ids=["nse", "desk"])
@pytest.mark.parametrize("vol", [0.0, -0.2])
def test_a_vol_of_zero_or_below_raises(call, vol):
    with pytest.raises(ValueError):
        call(vol=vol)


@pytest.mark.parametrize("call", [_nse, _desk, _iv], ids=["nse", "desk", "iv"])
def test_a_rate_given_as_a_percentage_raises(call):
    """config/repo_rate.csv says 5.50; d1 needs 0.055. Passed through unconverted, 5.5 runs and
    shifts every delta - the same family as 8,670 in minutes_in_year. A rate of 1 (100%) or
    more is refused, so the slip is loud."""
    with pytest.raises(ValueError):
        call(rate=5.5)
    with pytest.raises(ValueError):
        call(rate=1.0)


@pytest.mark.parametrize("call", [_nse, _desk, _iv], ids=["nse", "desk", "iv"])
def test_a_rate_of_zero_is_allowed(call):
    """Allowed means a real answer, not merely no exception."""
    _number(call(rate=0.0))


# NaN and infinity, for every numeric argument of every function (my decision, 13 Nov): all are
# ValueError, the price included. A blank cell is turned into NotComputable with its reason by
# the harness's reader, before any call; a NaN or an infinity that still reaches a function is
# a reader bug. Any comparison with NaN is False, so a guard written as "refuse if x <= 0"
# lets NaN through; each guard must say what is allowed and refuse everything else.

NOT_FINITE = [float("nan"), float("inf"), float("-inf")]


def _put_nse(**over):
    return nse_delta(PE, **{"spot": 42.0, **GOOD, **over})


def _put_desk(**over):
    return desk_delta(PE, **{"forward": 42.0, **GOOD, "discounted": True, **over})


def _put_iv(**over):
    return implied_vol(PE, **{"price": HULL_PUT_PRICE, **HULL_IV_ARGS, **over})


NUMERIC_ARGUMENTS = [
    (_nse, "spot"), (_nse, "strike"), (_nse, "t"), (_nse, "rate"), (_nse, "vol"),
    (_put_nse, "spot"), (_put_nse, "vol"),
    (_desk, "forward"), (_desk, "strike"), (_desk, "t"), (_desk, "rate"), (_desk, "vol"),
    (_put_desk, "forward"), (_put_desk, "vol"),
    (_iv, "price"), (_iv, "forward"), (_iv, "strike"), (_iv, "t"), (_iv, "rate"),
    (_put_iv, "price"),
]


@pytest.mark.parametrize("value", NOT_FINITE, ids=["nan", "inf", "-inf"])
@pytest.mark.parametrize("call, argument", NUMERIC_ARGUMENTS,
                         ids=[f"{c.__name__.strip('_')}-{a}" for c, a in NUMERIC_ARGUMENTS])
def test_a_value_that_is_not_a_finite_number_raises(call, argument, value):
    """ValueError, never a NaN delta, a fake vol of 1e-06, or NotComputable."""
    with pytest.raises(ValueError):
        call(**{argument: value})


@pytest.mark.parametrize("value", NOT_FINITE, ids=["nan", "inf", "-inf"])
def test_time_to_expiry_refuses_a_divisor_that_is_not_a_finite_number(value, minutes_in_year):
    """The datetimes cannot be NaN, but the divisor can. Divided by NaN, T is NaN; divided by
    infinity, T is 0.0 - a contract with no time left, produced without an error."""
    with pytest.raises(ValueError):
        time_to_expiry(dt.datetime(2025, 9, 24, 15, 0, 5), dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=value)


@pytest.mark.parametrize("divisor", [0, -525_600])
def test_time_to_expiry_refuses_a_divisor_of_zero_or_below(divisor):
    with pytest.raises(ValueError):
        time_to_expiry(dt.datetime(2025, 9, 24, 15, 0, 5), dt.date(2025, 9, 30),
                       expiry_day_end=END_1530, minutes_in_year=divisor)


def test_delta_arguments_are_keyword_only():
    """A positional (42, 40, 0.5, 0.1, 0.2) cannot show which number is the spot and which the
    strike; swapping them still returns a delta. Keyword-only makes the call site say."""
    with pytest.raises(TypeError):
        nse_delta(CE, 42.0, 40.0, 0.5, 0.10, 0.20)  # type: ignore[misc]
    with pytest.raises(TypeError):
        desk_delta(CE, 42.0, 40.0, 0.5, 0.10, 0.20, True)  # type: ignore[misc]
    with pytest.raises(TypeError):
        implied_vol(CE, 1.875, 21.5, 20.0, 0.25, 0.10)  # type: ignore[misc]


# ---------------------------------------------------------------------------
# NotComputable itself
# ---------------------------------------------------------------------------


def test_not_computable_carries_its_reason():
    exc = NotComputable("no traded price")
    assert exc.reason == "no traded price"
    assert str(exc) == "no traded price"


@pytest.mark.parametrize("reason", ["", "   "])
def test_not_computable_refuses_an_empty_reason(reason):
    with pytest.raises(ValueError):
        NotComputable(reason)
