"""The delta harness's scorer (DECISIONS.md #024 items 5 and 8): one delta per contract and
setting, the score's bookkeeping, the valuation-time fit, and the attribution's checks.

The maths is Chintamani's (delta.py, delta_buckets.py, delta_shapley.py). These tests check
the wiring around it: that each input reaches the right argument, that a NotComputable is
passed on and never computed through, and that the score counts everything it was given.
Expected values are computed by calling his functions directly with the inputs written out.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from types import MappingProxyType

import pytest

from sentinel.book import Instrument
from sentinel.delta import desk_delta, implied_vol, nse_delta
from sentinel.delta_inputs import DeltaInput, ForwardSource, Group, Listing, load_delta_config
from sentinel.delta_score import (
    SWITCHES, Row, Setting, attribute, corner, desk_for, desk_inputs, fit_valuation_time,
    nse_for, score, score_nse, time_for,
)
from sentinel.delta_types import NotComputable

MIY = 525_600
D = dt.date(2026, 11, 3)
EXP = dt.date(2026, 11, 24)                 # 21 days after D
T21 = 21 * 1440 / MIY                       # valuation 15:40 on D, end 15:40 on EXP
AT_1540 = Setting(dt.time(15, 40))
CONFIG = load_delta_config()


def make(symbol="ALPHA", instrument=Instrument.CE, strike="100", *, expiry=EXP, factor=0.5,
         group=Group.STOCK, spots=None, vol_f=0.30, vol_n=0.32, vol_rule="F",
         end=dt.time(15, 40), rate=0.055, close=5.10, settlement=5.15,
         forward_source=ForwardSource.FUTURE, futures_close=101.9,
         listing=Listing.NSE_LISTED):
    if spots is None:
        spots = {"fovolt_a": 101.2, "undrlyg_pric": 101.2}
    future = instrument is Instrument.FUT
    if future:
        close = settlement = forward_source = futures_close = None
    elif forward_source is not ForwardSource.FUTURE:
        futures_close = None
    return DeltaInput(
        trade_date=D, symbol=symbol, instrument=instrument, expiry=expiry,
        strike=Decimal(0) if future else Decimal(strike), nse_factor=factor, group=group,
        spots=MappingProxyType(spots), vol_f=vol_f, vol_n=vol_n, vol_rule=vol_rule,
        expiry_day_end=end, rate=rate, option_close=close, option_settlement=settlement,
        forward_source=forward_source, futures_close=futures_close, listing=listing)


# ---------------------------------------------------------------------------
# T
# ---------------------------------------------------------------------------

def test_t_runs_from_the_valuation_time_on_the_trade_date_to_the_end_time_on_expiry():
    assert time_for(make(), AT_1540, minutes_in_year=MIY) == T21
    assert time_for(make(), Setting(dt.time(15, 30)), minutes_in_year=MIY) == (21 * 1440 + 10) / MIY


def test_the_settings_end_time_overrides_the_inputs():
    """How the stock end time is tested: the setting supplies it."""
    got = time_for(make(end=dt.time(15, 40)), Setting(dt.time(15, 40), end_time=dt.time(15, 30)),
                   minutes_in_year=MIY)
    assert got == (21 * 1440 - 10) / MIY


def test_t_uses_the_divisor_it_is_given():
    assert time_for(make(), AT_1540, minutes_in_year=1440) == 21.0


# ---------------------------------------------------------------------------
# nse_for
# ---------------------------------------------------------------------------

def test_nse_for_passes_each_input_to_nse_delta():
    expected = nse_delta(Instrument.CE, spot=101.2, strike=100.0, t=T21, rate=0.055, vol=0.30)
    assert nse_for(make(), AT_1540, minutes_in_year=MIY) == expected


def test_nse_for_uses_the_settings_spot_candidate():
    inp = make(spots={"fovolt_a": 101.2, "undrlyg_pric": 101.2, "cm_close": 101.25})
    expected = nse_delta(Instrument.CE, spot=101.25, strike=100.0, t=T21, rate=0.055, vol=0.30)
    assert nse_for(inp, Setting(dt.time(15, 40), spot="cm_close"), minutes_in_year=MIY) == expected


@pytest.mark.parametrize("rule, setting_vol, vol", [
    ("F", "rule", 0.30), ("N", "rule", 0.32), ("F", "N", 0.32), ("N", "F", 0.30)])
def test_nse_for_takes_the_vol_the_rule_or_the_setting_names(rule, setting_vol, vol):
    expected = nse_delta(Instrument.PE, spot=101.2, strike=100.0, t=T21, rate=0.055, vol=vol)
    got = nse_for(make(instrument=Instrument.PE, vol_rule=rule),
                  Setting(dt.time(15, 40), vol=setting_vol), minutes_in_year=MIY)
    assert got == expected


def test_an_unknown_vol_setting_is_refused():
    with pytest.raises(ValueError, match="vol"):
        nse_for(make(), Setting(dt.time(15, 40), vol="L"), minutes_in_year=MIY)


def test_a_spot_candidate_the_contract_does_not_have_is_not_computable():
    got = nse_for(make(), Setting(dt.time(15, 40), spot="cm_close"), minutes_in_year=MIY)
    assert isinstance(got, NotComputable) and "no spot candidate cm_close" in got.reason


@pytest.mark.parametrize("field", ["group", "spot", "vol_f"])
def test_a_not_computable_input_is_passed_on_not_computed_through(field):
    bad = NotComputable(f"{field} missing", detail="test")
    over = {"group": dict(group=bad, vol_rule=None, end=None),
            "spot": dict(spots={"fovolt_a": bad}),
            "vol_f": dict(vol_f=bad)}[field]
    assert nse_for(make(**over), AT_1540, minutes_in_year=MIY) is bad


def test_a_future_is_one_whatever_its_spot_and_vol():
    bad = NotComputable("no FOVOLT row", detail="test")
    fut = make(instrument=Instrument.FUT, spots={"fovolt_a": bad}, vol_f=bad, vol_n=bad)
    assert nse_for(fut, AT_1540, minutes_in_year=MIY) == 1.0
    assert desk_for(fut, AT_1540, minutes_in_year=MIY) == 1.0


def test_a_future_with_no_group_is_not_computable():
    bad = NotComputable("underlying type unknown", detail="test")
    fut = make(instrument=Instrument.FUT, group=bad, vol_rule=None, end=None)
    assert nse_for(fut, AT_1540, minutes_in_year=MIY) is bad


# ---------------------------------------------------------------------------
# desk_inputs, desk_for and the corners
# ---------------------------------------------------------------------------

def _expected_iv(price=5.10, forward=101.9, kind=Instrument.CE):
    return implied_vol(kind, price=price, forward=forward, strike=100.0, t=T21, rate=0.055)


def test_a_traded_future_is_the_market_forward_and_the_vol_is_solved_with_it():
    d = desk_inputs(make(), AT_1540, minutes_in_year=MIY)
    assert d.market_forward == 101.9
    assert d.carry_forward == 101.2 * math.exp(0.055 * T21)
    assert d.implied_vol == _expected_iv(forward=101.9)
    assert (d.spot, d.hist_vol, d.t, d.rate, d.strike) == (101.2, 0.30, T21, 0.055, 100.0)
    assert d.forward_source is ForwardSource.FUTURE


@pytest.mark.parametrize("source", [ForwardSource.CARRY_NO_FUTURE, ForwardSource.CARRY_FUTURE_UNTRADED])
def test_without_a_traded_future_the_forward_is_carry(source):
    d = desk_inputs(make(forward_source=source), AT_1540, minutes_in_year=MIY)
    carry = 101.2 * math.exp(0.055 * T21)
    assert d.market_forward == d.carry_forward == carry
    assert d.implied_vol == _expected_iv(forward=carry)
    assert d.forward_source is source


def test_desk_for_is_the_discounted_black_76_at_the_implied_vol():
    expected = desk_delta(Instrument.CE, forward=101.9, strike=100.0, t=T21, rate=0.055,
                          vol=_expected_iv(), discounted=True)
    assert desk_for(make(), AT_1540, minutes_in_year=MIY) == expected


def test_the_settlement_price_can_be_inverted_instead():
    d = desk_inputs(make(), AT_1540, minutes_in_year=MIY, price="settlement")
    assert d.implied_vol == _expected_iv(price=5.15)


def test_an_unknown_price_is_refused():
    with pytest.raises(ValueError, match="price"):
        desk_inputs(make(), AT_1540, minutes_in_year=MIY, price="last")


@pytest.mark.parametrize("field", ["close", "forward_source", "spot", "vol_f", "group"])
def test_a_not_computable_desk_input_is_passed_on(field):
    bad = NotComputable(f"{field} missing", detail="test")
    over = {"close": dict(close=bad), "forward_source": dict(forward_source=bad),
            "spot": dict(spots={"fovolt_a": bad}), "vol_f": dict(vol_f=bad),
            "group": dict(group=bad, vol_rule=None, end=None)}[field]
    assert desk_inputs(make(**over), AT_1540, minutes_in_year=MIY) is bad
    assert desk_for(make(**over), AT_1540, minutes_in_year=MIY) is bad


def test_a_price_no_vol_can_produce_is_not_computable_with_implied_vols_reason():
    got = desk_for(make(close=0.5), AT_1540, minutes_in_year=MIY)      # below intrinsic ~1.9
    assert isinstance(got, NotComputable) and "intrinsic" in got.reason


def test_the_all_off_corner_is_nses_method():
    """The anchor (#024 item 8): undiscounted, at S e^(rT) and the historical vol."""
    d = desk_inputs(make(), AT_1540, minutes_in_year=MIY)
    assert corner(d, frozenset()) == pytest.approx(nse_for(make(), AT_1540, minutes_in_year=MIY),
                                                   abs=1e-15)


def test_the_all_on_corner_is_the_desks_method():
    d = desk_inputs(make(), AT_1540, minutes_in_year=MIY)
    assert corner(d, frozenset(SWITCHES)) == desk_for(make(), AT_1540, minutes_in_year=MIY)


def test_each_switch_changes_only_its_own_input():
    d = desk_inputs(make(), AT_1540, minutes_in_year=MIY)
    kw = dict(strike=100.0, t=T21, rate=0.055)
    assert corner(d, frozenset({"forward"})) == desk_delta(
        Instrument.CE, forward=101.9, vol=0.30, discounted=False, **kw)
    assert corner(d, frozenset({"vol"})) == desk_delta(
        Instrument.CE, forward=d.carry_forward, vol=d.implied_vol, discounted=False, **kw)
    assert corner(d, frozenset({"discount"})) == desk_delta(
        Instrument.CE, forward=d.carry_forward, vol=0.30, discounted=True, **kw)


def test_with_carry_the_forward_switch_does_nothing():
    d = desk_inputs(make(forward_source=ForwardSource.CARRY_NO_FUTURE), AT_1540, minutes_in_year=MIY)
    for on in (frozenset(), frozenset({"vol"}), frozenset({"discount"})):
        assert corner(d, on | {"forward"}) == corner(d, on)


def test_an_unknown_switch_is_refused():
    d = desk_inputs(make(), AT_1540, minutes_in_year=MIY)
    with pytest.raises(ValueError, match="rate"):
        corner(d, frozenset({"rate"}))


# ---------------------------------------------------------------------------
# score
# ---------------------------------------------------------------------------

TOL = 2.0 ** -20            # a power of two, so an error of exactly TOL is exact in binary
BANDS = (2.0 ** -20, 2.0 ** -10, 2.0 ** -4)


def run_score(rows, missing=0):
    return score(rows, tolerance=TOL, bands=BANDS, moneyness_edges=CONFIG.moneyness_edges,
                 days_edges=CONFIG.days_to_expiry_edges, missing=missing)


def test_an_error_of_exactly_the_tolerance_is_matched_and_one_more_is_not():
    rows = [Row(make(strike="100"), 0.5 + TOL, 0.5, 101.2),
            Row(make(strike="101"), 0.5 + 2 * TOL, 0.5, 101.2)]
    s = run_score(rows)
    assert (s.compared, s.matched, s.mismatched) == (2, 1, 1)
    assert s.tolerance == TOL


def test_not_computable_rows_are_counted_by_side_and_reason_and_not_compared():
    a = NotComputable("no traded price: volume 0", detail="x")
    b = NotComputable("no traded price: volume 0", detail="y")
    c = NotComputable("no FOVOLT row for 2026-11-02", detail="z")
    rows = [Row(make(strike="100"), a, 0.5, 101.2), Row(make(strike="101"), b, 0.5, 101.2),
            Row(make(strike="102"), 0.4, c, 101.2), Row(make(strike="103"), 0.5, 0.5, 101.2)]
    s = run_score(rows)
    assert s.compared == 1
    assert dict(s.not_computable) == {("computed", "no traded price: volume 0"): 2,
                                      ("reference", "no FOVOLT row for 2026-11-02"): 1}


def test_a_row_with_both_sides_not_computable_is_counted_once_on_the_computed_side():
    a, b = NotComputable("spot missing"), NotComputable("spot missing")
    s = run_score([Row(make(), a, b, None)])
    assert dict(s.not_computable) == {("computed", "spot missing"): 1}


def test_the_missing_count_is_reported():
    assert run_score([], missing=246).missing == 246


def test_the_largest_error_names_its_contract():
    rows = [Row(make(strike="100"), 0.50, 0.5, 101.2), Row(make(strike="105"), 0.30, 0.5, 101.2),
            Row(make(strike="110"), 0.45, 0.5, 101.2)]
    s = run_score(rows)
    assert s.largest == (pytest.approx(0.2), make(strike="105").key)


def test_the_bands_count_every_error_within_each():
    errors = [0.0, TOL, 2 * TOL, 2.0 ** -10, 0.01, 0.5]
    rows = [Row(make(strike=str(100 + i)), 0.25 + e, 0.25, 101.2) for i, e in enumerate(errors)]
    s = run_score(rows)
    assert dict(s.within) == {2.0 ** -20: 2, 2.0 ** -10: 4, 2.0 ** -4: 5}


def test_the_groups_are_reported_apart_with_futures_on_their_own():
    rows = [Row(make("ALPHA"), 0.5, 0.5, 101.2),
            Row(make("IDXA", group=Group.NSE_INDEX, vol_rule="N"), 0.6, 0.5, 101.2),
            Row(make("SENSEX", group=Group.BSE_INDEX, vol_rule="N"), 0.5, 0.5, 101.2),
            Row(make("ALPHA", instrument=Instrument.FUT), 1.0, 1.0, None)]
    s = run_score(rows)
    assert set(s.by_group) == {"stock", "nse_index", "bse_index", "futures"}
    assert (s.by_group["nse_index"].n, s.by_group["nse_index"].matched) == (1, 0)
    assert s.by_group["nse_index"].max_abs == pytest.approx(0.1)
    assert s.by_group["futures"].n == 1


def test_moneyness_is_by_option_type_and_the_rows_spot():
    rows = [Row(make(strike="100"), 0.5, 0.5, 101.2),                         # K/S 0.988 -> 2
            Row(make(instrument=Instrument.PE, strike="100"), -0.5, -0.5, 101.2),
            Row(make(strike="111.32"), 0.1, 0.1, 101.2),                      # K/S 1.10 -> 4
            Row(make(instrument=Instrument.FUT), 1.0, 1.0, 101.2)]            # a future: none
    s = run_score(rows)
    assert set(s.by_moneyness) == {("CE", 2), ("PE", 2), ("CE", 4)}


def test_days_are_calendar_days_to_expiry_for_options_only():
    rows = [Row(make(expiry=dt.date(2026, 11, 10)), 0.5, 0.5, 101.2),         # 7 days -> 0
            Row(make(expiry=dt.date(2026, 11, 11)), 0.5, 0.5, 101.2),         # 8 days -> 1
            Row(make(expiry=EXP), 0.5, 0.5, 101.2),                           # 21 days -> 1
            Row(make(instrument=Instrument.FUT, expiry=dt.date(2026, 11, 10)), 1.0, 1.0, None)]
    s = run_score(rows)
    assert {k: v.n for k, v in s.by_days.items()} == {0: 1, 1: 2}


def test_a_score_of_nothing_says_so_and_has_no_pass_mark():
    s = run_score([])
    assert (s.compared, s.matched, s.mismatched, s.largest) == (0, 0, 0, None)
    assert not any(hasattr(s, name) for name in ("ok", "passed", "is_ok"))


def test_a_non_finite_delta_is_refused():
    with pytest.raises(ValueError, match="finite"):
        run_score([Row(make(), math.nan, 0.5, 101.2)])


# ---------------------------------------------------------------------------
# The valuation-time fit
# ---------------------------------------------------------------------------

def test_the_fit_scores_nse_index_options_only_and_finds_the_time_that_made_them():
    near = dt.date(2026, 11, 5)
    t = time_for(make(expiry=near), AT_1540, minutes_in_year=MIY)
    index = [make("IDXA", strike=str(k), expiry=near, group=Group.NSE_INDEX, vol_rule="N",
                  spots={"fovolt_a": 100.0},
                  factor=nse_delta(Instrument.CE, spot=100.0, strike=float(k), t=t, rate=0.055,
                                   vol=0.32))
             for k in (98, 100, 102)]
    others = [make("ALPHA", factor=0.0), make("SENSEX", group=Group.BSE_INDEX, vol_rule="N"),
              make("IDXA", instrument=Instrument.FUT, group=Group.NSE_INDEX, vol_rule="N")]
    fit = fit_valuation_time(index + others, (dt.time(15, 40), dt.time(15, 30)), config=CONFIG,
                             minutes_in_year=MIY)
    assert list(fit) == [dt.time(15, 40), dt.time(15, 30)]
    assert (fit[dt.time(15, 40)].compared, fit[dt.time(15, 40)].matched) == (3, 3)
    assert fit[dt.time(15, 30)].compared == 3 and fit[dt.time(15, 30)].matched < 3


def test_score_nse_scores_every_input_it_is_given_under_the_settings_spot_vol_and_end():
    """The stock run (#024 item 11) scores chosen inputs under each of 8 settings."""
    spots = {"fovolt_a": 101.20, "undrlyg_pric": 101.20, "cm_close": 101.25}
    setting = Setting(dt.time(15, 40), spot="cm_close", vol="N", end_time=dt.time(15, 30))
    t = (21 * 1440 - 10) / MIY
    want = nse_delta(Instrument.CE, spot=101.25, strike=100.0, t=t, rate=0.055, vol=0.32)
    inputs = [make(spots=spots, factor=want), make(strike="104.25", spots=spots, factor=0.0)]
    got = score_nse(inputs, setting, config=CONFIG, minutes_in_year=MIY)
    assert (got.compared, got.matched, got.mismatched) == (2, 1, 1)
    assert got.largest[1] == inputs[1].key
    # the moneyness bucket uses the setting's spot: 104.25 / 101.25 = 1.0296 is in
    # [0.97, 1.03), where 104.25 / 101.20 = 1.0301 would be in [1.03, 1.10)
    assert got.by_moneyness[("CE", 2)].n == 2 and ("CE", 3) not in got.by_moneyness
    at_rule = score_nse(inputs[:1], AT_1540, config=CONFIG, minutes_in_year=MIY)
    assert at_rule.matched == 0


def test_score_nse_counts_a_missing_spot_candidate_and_does_not_filter():
    inputs = [make(spots={"fovolt_a": 101.2}), make(instrument=Instrument.FUT, factor=1.0)]
    got = score_nse(inputs, Setting(dt.time(15, 40), spot="cm_close"), config=CONFIG,
                    minutes_in_year=MIY)
    assert got.compared == 1 and got.by_group["futures"].matched == 1
    assert dict(got.not_computable) == {("computed", "no spot candidate cm_close for this contract"): 1}


def test_the_fit_is_score_nse_on_the_chosen_groups_options():
    index = [make("IDXA", group=Group.NSE_INDEX, vol_rule="N", factor=0.6)]
    others = [make("ALPHA"), make("IDXA", instrument=Instrument.FUT, group=Group.NSE_INDEX)]
    fit = fit_valuation_time(index + others, (dt.time(15, 40),), config=CONFIG,
                             minutes_in_year=MIY)
    assert fit[dt.time(15, 40)] == score_nse(index, AT_1540, config=CONFIG, minutes_in_year=MIY)


# ---------------------------------------------------------------------------
# The attribution's checks (the shares themselves are Chintamani's shapley_shares())
# ---------------------------------------------------------------------------

def _d():
    return desk_inputs(make(), AT_1540, minutes_in_year=MIY)


def _even_split(value, switches):
    """A stand-in for shapley_shares(): the gap shared equally. Not Shapley, but it adds up."""
    switches = tuple(switches)
    gap = value(frozenset(switches)) - value(frozenset())
    return {s: gap / len(switches) for s in switches}


def test_the_gap_is_desk_minus_nse_and_the_solo_effects_and_interaction_are_reported():
    d = _d()
    a = attribute(("K",), d, shares_fn=_even_split)
    v = lambda on: corner(d, frozenset(on))
    assert a.gap == v(SWITCHES) - v(())
    assert a.solo == {s: v({s}) - v(()) for s in SWITCHES}
    assert a.interaction == pytest.approx(a.gap - sum(a.solo.values()), abs=1e-15)
    assert sum(a.shares.values()) == pytest.approx(a.gap, abs=1e-15)
    assert a.key == ("K",) and a.forward_source is ForwardSource.FUTURE


def test_shares_that_do_not_add_up_to_the_gap_are_refused():
    def short(value, switches):
        return {s: 0.0 for s in switches}
    with pytest.raises(ValueError, match="add up"):
        attribute(("K",), _d(), shares_fn=short)


def test_shares_for_the_wrong_switches_are_refused():
    def wrong(value, switches):
        gap = value(frozenset(SWITCHES)) - value(frozenset())
        return {"forward": gap, "rate": 0.0}
    with pytest.raises(ValueError, match="switches"):
        attribute(("K",), _d(), shares_fn=wrong)


def test_the_shares_function_sees_only_the_three_switches_and_frozensets():
    seen = []
    def spy(value, switches):
        seen.append(tuple(switches))
        assert value(frozenset()) is not None
        with pytest.raises((TypeError, ValueError)):
            value({"forward"})                       # a plain set is refused: corners are frozen
        return _even_split(value, switches)
    attribute(("K",), _d(), shares_fn=spy)
    assert seen == [SWITCHES]


def test_by_default_the_attribution_uses_shapley_shares(monkeypatch):
    import sentinel.delta_score as module
    calls = []
    monkeypatch.setattr(module, "shapley_shares", lambda v, s: calls.append(1) or _even_split(v, s))
    attribute(("K",), _d())
    assert calls == [1]


# ---------------------------------------------------------------------------
# The real files (skipped without data/): the 16 Nov finding, pinned
# ---------------------------------------------------------------------------

_DATA = __import__("pathlib").Path(__file__).resolve().parents[1] / "data"
_FILES = {dt.date(2026, 10, 30): ("Contract_Delta_30102026.csv", "BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip",
                                  "FOVOLT_30102026.csv"),
          dt.date(2026, 11, 3): ("Contract_Delta_03112026.csv", "BhavCopy_NSE_FO_0_0_0_20261103_F_0000.csv.zip",
                                 "FOVOLT_03112026.csv")}


@pytest.mark.parametrize("day, n", [(dt.date(2026, 10, 30), 12_189), (dt.date(2026, 11, 3), 11_841)])
def test_every_nse_index_option_matches_nse_at_1540_and_not_at_1530(day, n):
    """#024, 16 Nov 2026: with the trade date's column N, the spot in column A and the repo rate,
    nse_delta() reproduces NSE's file on every NSE index option at 15:40, within 4.6e-8. At
    15:30 it does not: the minimum is sharp once the vol is right."""
    from sentinel.delta_inputs import load_day
    missing = [f for f in _FILES[day] if not (_DATA / f).is_file()]
    if missing:
        pytest.skip(f"needs NSE's files in data/ (never committed): {missing}")
    fit = fit_valuation_time(load_day(day, data_dir=_DATA), (dt.time(15, 40), dt.time(15, 30)),
                             config=CONFIG, minutes_in_year=MIY)
    at_1540, at_1530 = fit[dt.time(15, 40)], fit[dt.time(15, 30)]
    assert (at_1540.compared, at_1540.matched) == (n, n)
    assert at_1540.largest[0] < 5e-8
    assert dict(at_1540.not_computable) == {}
    assert at_1530.compared == n and at_1530.matched < n / 2


@pytest.mark.parametrize("day, n, deciding", [(dt.date(2026, 10, 30), 27_920, 7_689),
                                              (dt.date(2026, 11, 3), 29_383, 7_795)])
def test_every_nse_listed_stock_option_matches_nse_with_column_n_and_not_with_f(day, n, deciding):
    """#024 item 12, 16 Nov 2026: with the trade date's column N (not F), the spot in column A,
    the end time 15:40 and a 15:40 valuation, nse_delta() reproduces NSE's file on every
    NSE-listed stock option, within 4.7e-8. Column F misses exactly the contracts the vol
    decides (F != N and moved by more than 1e-6), and nothing else. An end time of 15:30 misses
    almost every contract. The spot candidates cannot be told apart on 3 Nov."""
    from sentinel.delta_inputs import Listing, load_day
    missing = [f for f in _FILES[day] if not (_DATA / f).is_file()]
    if missing:
        pytest.skip(f"needs NSE's files in data/ (never committed): {missing}")
    listed = [i for i in load_day(day, data_dir=_DATA) if i.group is Group.STOCK
              and i.instrument is not Instrument.FUT and i.listing is Listing.NSE_LISTED]

    def run(**kw):
        return score_nse(listed, Setting(dt.time(15, 40), **kw), config=CONFIG, minutes_in_year=MIY)

    with_n, with_f, end_1530 = run(vol="N"), run(vol="F"), run(vol="N", end_time=dt.time(15, 30))
    # #024 item 13: rules.yaml's end-of-day column gives N, so "rule" needs nothing passed.
    with_rule = run()
    assert (with_rule.compared, with_rule.matched) == (n, n)
    assert (with_n.compared, with_n.matched) == (n, n)
    assert with_n.largest[0] < 5e-8
    assert dict(with_n.not_computable) == {}
    assert (with_f.compared, with_f.matched) == (n, n - deciding)
    assert end_1530.compared == n and end_1530.matched < n / 10


def test_on_30_oct_the_cm_close_misses_every_stock_option_the_spot_moves():
    """#024 item 12: column A (= UndrlygPric), not the CM close. The CM close differs on 97 of
    218 stocks by 1 to 61 paise, and misses all 12,280 NSE-listed options it moves by more than
    1e-6 at column N (12,277 measured at F, before the vol was decided). Gamma times the
    difference is about 3e-5 at the median. 30 Oct is the one CM file."""
    from sentinel.delta_inputs import Listing, load_day
    day = dt.date(2026, 10, 30)
    cm = "BhavCopy_NSE_CM_0_0_0_20261030_F_0000.csv.zip"
    missing = [f for f in (*_FILES[day], cm) if not (_DATA / f).is_file()]
    if missing:
        pytest.skip(f"needs NSE's files in data/ (never committed): {missing}")
    listed = [i for i in load_day(day, data_dir=_DATA) if i.group is Group.STOCK
              and i.instrument is not Instrument.FUT and i.listing is Listing.NSE_LISTED]
    a, c = Setting(dt.time(15, 40), vol="N"), Setting(dt.time(15, 40), spot="cm_close", vol="N")
    moved = [i for i in listed
             if abs(nse_for(i, a, minutes_in_year=MIY) - nse_for(i, c, minutes_in_year=MIY)) > 1e-6]
    assert len(moved) == 12_280 and len({i.symbol for i in moved}) == 97
    with_a = score_nse(moved, a, config=CONFIG, minutes_in_year=MIY)
    with_cm = score_nse(moved, c, config=CONFIG, minutes_in_year=MIY)
    assert (with_a.matched, with_cm.matched) == (12_280, 0)
