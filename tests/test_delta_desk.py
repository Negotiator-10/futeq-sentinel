"""The desk run's bookkeeping (DECISIONS.md #024 items 4, 5, 8 and 13): which contracts the desk
is scored on, how often the two traded prices differ, and how the attribution is summarised.

Synthetic inputs only. The figures on NSE's files come from `scripts/delta_run.py desk` and
`... attribute`, never from here.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from types import MappingProxyType

import pytest

from sentinel.book import Instrument
from sentinel.delta_desk import (
    describe, desk_population, forward_spread, settlement_differs, summarise,
)
from sentinel.delta_inputs import UNTRADED, DeltaInput, ForwardSource, Group, Listing
from sentinel.delta_score import SWITCHES, Attribution, DeskInputs
from sentinel.delta_types import NotComputable

D = dt.date(2026, 11, 3)
EXP = dt.date(2026, 11, 24)


def make(symbol="ALPHA", instrument=Instrument.CE, strike="100", *, group=Group.STOCK,
         close=5.10, settlement=5.15, listing=Listing.NSE_LISTED):
    future = instrument is Instrument.FUT
    return DeltaInput(
        trade_date=D, symbol=symbol, instrument=instrument, expiry=EXP,
        strike=Decimal(0) if future else Decimal(strike), nse_factor=1.0 if future else 0.5,
        group=group, spots=MappingProxyType({"fovolt_a": 101.2}), vol_f=0.30, vol_n=0.32,
        vol_rule="N", expiry_day_end=dt.time(15, 40), rate=0.055,
        option_close=None if future else close, option_settlement=None if future else settlement,
        forward_source=None if future else ForwardSource.FUTURE,
        futures_close=None if future else 101.9, listing=listing)


# ---------------------------------------------------------------------------
# desk_population(): the traded NSE-listed options, NSE indices and stocks (#024 item 13)
# ---------------------------------------------------------------------------

def test_the_traded_nse_listed_options_of_nse_indices_and_stocks_are_kept():
    keep = [make("ALPHA"), make("ALPHA", Instrument.PE), make("NIFTY", group=Group.NSE_INDEX)]
    chosen, excluded = desk_population(keep)
    assert chosen == keep
    assert excluded == {}


@pytest.mark.parametrize("inp, reason", [
    (make(instrument=Instrument.FUT), "future: 1 by both methods"),
    (make("SENSEX", group=Group.BSE_INDEX), "BSE index: no NSE prices"),
    (make(listing=Listing.NSE_EXPIRY_UNLISTED_STRIKE), "not NSE-listed"),
    (make(listing=Listing.OTHER_EXPIRY), "not NSE-listed"),
    (make(close=NotComputable(UNTRADED), settlement=NotComputable(UNTRADED)), "untraded: volume 0"),
    (make(group=NotComputable("underlying type unknown")), "group unknown"),
], ids=["future", "bse", "unlisted strike", "other expiry", "untraded", "no group"])
def test_everything_else_is_left_out_and_counted_by_reason(inp, reason):
    chosen, excluded = desk_population([make("KEEP"), inp])
    assert [i.symbol for i in chosen] == ["KEEP"]
    assert excluded == {reason: 1}


def test_a_traded_row_whose_price_cannot_be_read_stays_in():
    """Its volume is above zero, so it is in the desk's population; the score counts it as not
    computable with the reader's reason, rather than the population hiding it."""
    unreadable = make(close=NotComputable("ClsPric unreadable"), settlement=5.15)
    unknown_volume = make(close=NotComputable("TtlTradgVol unreadable"),
                          settlement=NotComputable("TtlTradgVol unreadable"))
    chosen, excluded = desk_population([unreadable, unknown_volume])
    assert chosen == [unreadable, unknown_volume]
    assert excluded == {}


def test_a_future_is_left_out_before_its_group_is_read():
    """A BSE future is a future first: one reason per row, the first that applies."""
    _, excluded = desk_population([make("SENSEX", Instrument.FUT, group=Group.BSE_INDEX)])
    assert excluded == {"future: 1 by both methods": 1}


def test_the_population_reads_its_input_once():
    chosen, _ = desk_population(iter([make("A"), make("B", instrument=Instrument.FUT)]))
    assert [i.symbol for i in chosen] == ["A"]


# ---------------------------------------------------------------------------
# settlement_differs(): how often SttlmPric is not ClsPric (#024 item 13)
# ---------------------------------------------------------------------------

def test_settlement_differs_counts_rows_whose_two_prices_differ():
    rows = [make(close=5.10, settlement=5.15), make(close=5.10, settlement=5.10),
            make(close=2.00, settlement=1.95)]
    assert settlement_differs(rows) == (2, 3)


def test_a_row_without_both_prices_is_not_compared():
    rows = [make(close=NotComputable("ClsPric unreadable"), settlement=5.15),
            make(close=5.10, settlement=NotComputable("SttlmPric unreadable")),
            make(close=5.10, settlement=5.10)]
    assert settlement_differs(rows) == (0, 1)


# ---------------------------------------------------------------------------
# summarise(): three statistics side by side, and size-based proportions (#024 item 13)
# ---------------------------------------------------------------------------

def attr(forward=0.0, vol=0.0, discount=0.0, *, solo=None, interaction=0.0):
    shares = {"forward": forward, "vol": vol, "discount": discount}
    solo = solo if solo is not None else dict(shares)
    gap = forward + vol + discount
    return Attribution(key=("ALPHA", Instrument.CE, EXP, Decimal(100)), gap=gap,
                       shares=MappingProxyType(shares), solo=MappingProxyType(solo),
                       interaction=interaction, forward_source=ForwardSource.FUTURE)


def test_the_three_statistics_are_reported_side_by_side():
    """Signed vol shares +1e-3, -1e-3, +2e-3: the signed mean is pulled toward zero by the
    cancelling pair; the mean absolute is not; the median is the middle value."""
    s = summarise([attr(vol=1e-3), attr(vol=-1e-3), attr(vol=2e-3)])
    assert s.n == 3
    mean, mean_abs, median = s.shares["vol"]
    assert mean == pytest.approx(2e-3 / 3)
    assert mean_abs == pytest.approx(4e-3 / 3)
    assert median == pytest.approx(1e-3)


def test_signed_means_that_cancel_to_zero_still_show_their_size():
    s = summarise([attr(discount=-2e-3), attr(discount=2e-3)])
    mean, mean_abs, median = s.shares["discount"]
    assert mean == 0.0 and median == 0.0
    assert mean_abs == pytest.approx(2e-3)


def test_the_gap_each_solo_effect_and_the_interaction_are_summarised_the_same_way():
    s = summarise([attr(forward=1e-3, vol=4e-3, solo={"forward": 2e-3, "vol": 3e-3, "discount": 0.0},
                        interaction=0.0),
                   attr(forward=-4e-3, vol=2e-3, solo={"forward": -1e-3, "vol": 1e-3, "discount": 0.0},
                        interaction=1e-3)])
    # Gaps +5e-3 and -2e-3: signed mean 1.5e-3, mean absolute 3.5e-3, median 1.5e-3.
    assert s.gap == pytest.approx((1.5e-3, 3.5e-3, 1.5e-3))
    assert s.solo["forward"] == pytest.approx((0.5e-3, 1.5e-3, 0.5e-3))
    assert s.solo["vol"] == pytest.approx((2e-3, 2e-3, 2e-3))
    assert s.interaction == pytest.approx((0.5e-3, 0.5e-3, 0.5e-3))
    assert set(s.shares) == set(s.solo) == set(SWITCHES)


def test_proportions_are_each_switchs_total_absolute_share_over_all_of_them():
    """Totals of |share|: forward 1e-3 + 1e-3 = 2e-3, vol 6e-3, discount 2e-3; sum 1e-2."""
    s = summarise([attr(forward=1e-3, vol=4e-3, discount=-1e-3),
                   attr(forward=-1e-3, vol=2e-3, discount=1e-3)])
    assert s.proportions == pytest.approx({"forward": 0.2, "vol": 0.6, "discount": 0.2})
    assert math.fsum(s.proportions.values()) == pytest.approx(1.0)


def test_proportions_are_by_size_so_offsetting_shares_still_count():
    """Two contracts whose discount shares cancel, and one whose shares cancel within itself (a
    zero gap): a signed total would give the discount nothing and divide by a zero gap."""
    s = summarise([attr(discount=-1e-3), attr(discount=1e-3), attr(forward=1e-3, vol=-1e-3)])
    assert s.proportions == pytest.approx({"forward": 0.25, "vol": 0.25, "discount": 0.5})


def test_with_every_share_zero_there_are_no_proportions():
    """The one case the denominator is zero. No proportion is invented for it."""
    assert summarise([attr(), attr()]).proportions is None


def test_a_summary_of_nothing_is_refused():
    """A comparison of nothing is not a pass (#024 item 5)."""
    with pytest.raises(ValueError, match="nothing"):
        summarise([])


# ---------------------------------------------------------------------------
# The two checks behind readings 2 and 3 (16 Nov): the future against carry, implied vol
# against N
# ---------------------------------------------------------------------------

def desk(spot=100.0, market=101.0, t=0.1, rate=0.055, iv=0.25, hist=0.30):
    return DeskInputs(kind=Instrument.CE, strike=100.0, t=t, rate=rate, spot=spot, hist_vol=hist,
                      carry_forward=spot * math.exp(rate * t), market_forward=market,
                      implied_vol=iv, forward_source=ForwardSource.FUTURE)


def test_the_forward_spread_is_the_future_over_carry_less_one():
    d = desk(spot=100.0, market=100.0, t=0.1, rate=0.055)
    relative, rate_gap = forward_spread(d)
    assert relative == pytest.approx(math.exp(-0.0055) - 1)      # a future at spot sits below carry
    assert rate_gap == pytest.approx(-0.055)                        # it implies a carry rate of zero


def test_a_future_at_carry_has_no_spread():
    d = desk(spot=100.0, market=100.0 * math.exp(0.055 * 0.25), t=0.25)
    relative, rate_gap = forward_spread(d)
    assert relative == pytest.approx(0.0, abs=1e-15)
    assert rate_gap == pytest.approx(0.0, abs=1e-12)


def test_the_implied_carry_rate_is_annualised_by_t():
    """The same 1% shortfall below spot is a far larger rate gap over 7 days than over 90."""
    near = forward_spread(desk(market=99.0, t=7 / 365))[1]
    far = forward_spread(desk(market=99.0, t=90 / 365))[1]
    assert near == pytest.approx(math.log(0.99) / (7 / 365) - 0.055)
    assert far == pytest.approx(math.log(0.99) / (90 / 365) - 0.055)
    assert near < far < 0


def test_describe_gives_the_count_below_zero_and_the_spread_of_values():
    got = describe([-3.0, -1.0, 0.0, 2.0, 7.0])
    assert (got.n, got.below_zero) == (5, 2)
    assert got.median == 0.0
    assert (got.low, got.high) == (-3.0, 7.0)
    # Inclusive deciles of 5 points: p10 = -3 + 0.4 x (-1 - -3) = -2.2, p90 = 2 + 0.6 x 5 = 5.0,
    # strictly inside the range, so neither is the minimum or the maximum by accident.
    assert got.p10 == pytest.approx(-2.2) and got.p90 == pytest.approx(5.0)


def test_describe_of_one_value_is_that_value_throughout():
    got = describe([0.5])
    assert (got.n, got.below_zero, got.median, got.p10, got.p90, got.low, got.high) == (
        1, 0, 0.5, 0.5, 0.5, 0.5, 0.5)


def test_describe_of_nothing_is_refused():
    with pytest.raises(ValueError, match="nothing"):
        describe([])
