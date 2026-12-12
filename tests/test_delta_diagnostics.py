"""The delta harness's diagnostics (DECISIONS.md #024 items 10 and 11).

vol_from_delta() inverts NSE's published delta for the vol that would give it, by bisection on
Chintamani's nse_delta(). It is how the 16 Nov run found that the end-of-day file uses day D's
vol: the implied number was one per index and equalled that day's column N. vol_by_symbol()
summarises it per symbol, so one number across every strike and expiry shows.
"""

from __future__ import annotations

import math

import pytest

from sentinel.book import Instrument
from sentinel.delta import nse_delta
from sentinel.delta_diagnostics import vol_by_symbol, vol_from_delta
from sentinel.delta_types import NotComputable

CE, PE = Instrument.CE, Instrument.PE
S, R = 100.0, 0.055


@pytest.mark.parametrize("kind", [CE, PE])
@pytest.mark.parametrize("strike, t, vol", [(105.0, 30 / 365, 0.25), (101.0, 3 / 365, 0.12),
                                            (130.0, 0.5, 0.60), (106.0, 1.0, 0.18)])
def test_it_gives_back_the_vol_that_made_the_delta(kind, strike, t, vol):
    delta = nse_delta(kind, spot=S, strike=strike, t=t, rate=R, vol=vol)
    got = vol_from_delta(kind, delta=delta, spot=S, strike=strike, t=t, rate=R)
    assert got == pytest.approx(vol, abs=1e-10)


@pytest.mark.parametrize("strike", [95.0, 100.0, S * math.exp(R * 0.1)])
def test_a_strike_at_or_below_the_carry_forward_is_not_computable(strike):
    """There ln(S/K) + rT >= 0, so d1 is not monotone in the vol: one delta can come from two
    vols, or from none. Only strikes above S e^(rT) have one answer."""
    with pytest.raises(NotComputable, match="not above the carry forward"):
        vol_from_delta(CE, delta=0.6, spot=S, strike=strike, t=0.1, rate=R)


@pytest.mark.parametrize("kind, delta", [(CE, 0.0), (CE, 1.0), (PE, -1.0), (PE, 0.0)])
def test_a_delta_at_its_bound_is_not_computable(kind, delta):
    """NSE publishes calls at exactly 0 and 1 (#024's 13 Nov evidence): no finite vol gives
    them."""
    with pytest.raises(NotComputable, match="at its bound"):
        vol_from_delta(kind, delta=delta, spot=S, strike=110.0, t=0.1, rate=R)


def test_a_delta_that_needs_a_vol_outside_the_search_is_not_computable():
    with pytest.raises(NotComputable, match="outside"):
        vol_from_delta(CE, delta=0.99, spot=S, strike=101.0, t=1 / 365, rate=R)


@pytest.mark.parametrize("kind, delta", [(CE, -0.2), (CE, 1.2), (PE, 0.3), (PE, -1.5),
                                         (CE, float("nan"))])
def test_a_delta_outside_its_range_is_a_bug_not_a_finding(kind, delta):
    with pytest.raises(ValueError):
        vol_from_delta(kind, delta=delta, spot=S, strike=110.0, t=0.1, rate=R)


def test_a_future_has_no_vol_from_delta():
    with pytest.raises(ValueError):
        vol_from_delta(Instrument.FUT, delta=1.0, spot=S, strike=110.0, t=0.1, rate=R)


def test_vol_by_symbol_gives_count_median_min_and_max_per_symbol():
    # the median, not the mean: one wild contract must not move the symbol's number
    got = vol_by_symbol([("BETA", 0.50), ("ALPHA", 0.30), ("ALPHA", 0.90), ("ALPHA", 0.31)])
    assert got == {"ALPHA": (3, 0.31, 0.30, 0.90), "BETA": (1, 0.50, 0.50, 0.50)}
    assert list(got) == ["ALPHA", "BETA"]


def test_vol_by_symbol_of_nothing_is_empty():
    assert vol_by_symbol([]) == {}
