"""Tests for futeq_join.py: NSE's bhavcopy open interest joined to Contract_Delta, per stock-day
(DECISIONS.md #026 item 5). Written by Claude before the join. Every symbol and number is made up.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from sentinel.book import DeltaFactors, Instrument
from sentinel.delta_types import NotComputable, Underlying
from sentinel.futeq_join import (
    MISSING_DELTA, UNREADABLE_OPEN_INTEREST, rounding_allowance, stock_contracts,
)
from sentinel.parsers import FoBhavRow

DAY = dt.date(2026, 10, 30)
EXP = dt.date(2026, 11, 24)


def row(symbol="ALPHA", instrument=Instrument.CE, strike="100", oi=100, *,
        underlying=Underlying.STOCK, day=DAY):
    strike = D(0) if instrument is Instrument.FUT else D(strike)
    return FoBhavRow(day, symbol, instrument, EXP, strike, underlying, 5.0, 5.0, 100.0, 1, oi)


def bhav(*rows):
    return {r.key: r for r in rows}


def factors(*pairs, day=DAY):
    """(row, printed delta) pairs, as Contract_Delta would hold them."""
    return DeltaFactors(day, {r.key: D(text) for r, text in pairs})


def test_each_stock_gets_its_contracts_open_interest_and_delta():
    fut, call = row(instrument=Instrument.FUT, oi=300), row(oi=200)
    got = stock_contracts(bhav(fut, call), factors((fut, "1.00000000"), (call, "0.50000000")))
    assert sorted(got["ALPHA"]) == sorted([(300, D("1.00000000")), (200, D("0.50000000"))])


def test_stocks_are_kept_apart():
    a, b = row("ALPHA", oi=10), row("BETA", oi=20)
    got = stock_contracts(bhav(a, b), factors((a, "0.5"), (b, "-0.25")))
    assert got == {"ALPHA": ((10, D("0.5")),), "BETA": ((20, D("-0.25")),)}


def test_index_contracts_are_left_out():
    # combineoi lists stocks only; an index's FutEq OI is not scored here.
    s, i = row("ALPHA"), row("NIFTY", underlying=Underlying.INDEX)
    got = stock_contracts(bhav(s, i), factors((s, "0.5"), (i, "0.5")))
    assert set(got) == {"ALPHA"}


def test_a_contract_with_no_open_interest_is_left_out_even_without_a_delta():
    # It adds nothing to any sum, so a missing delta for it is not a reason to refuse the day.
    live, empty = row(oi=50), row(strike="200", oi=0)
    got = stock_contracts(bhav(live, empty), factors((live, "0.5")))
    assert got["ALPHA"] == ((50, D("0.5")),)


def test_a_stock_whose_contracts_all_have_no_open_interest_has_no_contracts():
    got = stock_contracts(bhav(row(oi=0)), factors())
    assert got["ALPHA"] == ()


def test_a_contract_with_open_interest_and_no_delta_makes_the_stock_day_not_computable():
    a, b, c = row(oi=50), row(strike="200", oi=60), row(strike="300", oi=70)
    got = stock_contracts(bhav(a, b, c), factors((a, "0.5")))["ALPHA"]
    assert isinstance(got, NotComputable)
    assert got.reason == MISSING_DELTA
    assert "2 contract" in got.detail


def test_an_unreadable_open_interest_makes_the_stock_day_not_computable_with_its_count():
    # #026 item 5: validated where it enters, before side_sums() sees it.
    bad = NotComputable("FO bhavcopy OpnIntrst: blank")
    a, b = row(oi=bad), row(strike="200", oi=40)
    got = stock_contracts(bhav(a, b), factors((a, "0.5"), (b, "0.5")))["ALPHA"]
    assert isinstance(got, NotComputable)
    assert got.reason == UNREADABLE_OPEN_INTEREST
    assert "1 contract" in got.detail


def test_an_unreadable_open_interest_is_the_reason_given_before_a_missing_delta():
    bad = NotComputable("FO bhavcopy OpnIntrst: blank")
    a, b = row(oi=bad), row(strike="200", oi=40)
    got = stock_contracts(bhav(a, b), factors())["ALPHA"]
    assert got.reason == UNREADABLE_OPEN_INTEREST
    assert "1 contract" in got.detail and "no delta" in got.detail


def test_one_stocks_refusal_does_not_touch_another():
    a, b = row("ALPHA", oi=50), row("BETA", oi=20)
    got = stock_contracts(bhav(a, b), factors((b, "0.5")))
    assert isinstance(got["ALPHA"], NotComputable)
    assert got["BETA"] == ((20, D("0.5")),)


def test_files_from_different_days_are_refused():
    a = row(oi=50)
    with pytest.raises(ValueError, match="2026-10-29"):
        stock_contracts(bhav(a), factors((a, "0.5"), day=dt.date(2026, 10, 29)))


# ---------------------------------------------------------------------------
# rounding_allowance(): half a unit in the coarsest printed decimal (#026 item 4 (a))
# ---------------------------------------------------------------------------

def test_eight_printed_decimals_give_five_e_minus_nine():
    a, b = row(oi=1), row(strike="200", oi=1)
    assert rounding_allowance(factors((a, "0.12345678"), (b, "1.00000000"))) == D("5e-9")


def test_one_coarser_factor_sets_the_allowance_for_the_day():
    # A factor printed to 4 decimals could be 5e-5 out, so 5e-9 would be too tight for it.
    a, b = row(oi=1), row(strike="200", oi=1)
    assert rounding_allowance(factors((a, "0.12345678"), (b, "0.1235"))) == D("5e-5")


def test_a_factor_printed_as_a_whole_number_gives_half():
    assert rounding_allowance(factors((row(oi=1), "1"))) == D("0.5")


def test_an_empty_delta_file_has_no_allowance():
    with pytest.raises(ValueError):
        rounding_allowance(factors())


# ---------------------------------------------------------------------------
# The first real run (#026 item 6), pinned. Reads NSE's files in data/; skips without them.
# ---------------------------------------------------------------------------

DATA = __import__("pathlib").Path(__file__).resolve().parents[1] / "data"


def _real_scores(ymd, dmy):
    from sentinel.book import load_delta_factors
    from sentinel.futeq import score_stock_day, side_sums
    from sentinel.parsers import parse_fo_bhavcopy, parse_mwpl_file
    names = (f"BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip", f"Contract_Delta_{dmy}.csv",
             f"combineoi_{dmy}.zip")
    missing = [n for n in names if not (DATA / n).is_file()]
    if missing:
        pytest.skip(f"needs NSE's files in data/ (never committed): {missing}")
    factors = load_delta_factors(DATA / names[1])
    allowance = rounding_allowance(factors)
    joined = stock_contracts(parse_fo_bhavcopy(DATA / names[0]), factors)
    published = {r.symbol: r for r in parse_mwpl_file(DATA / names[2])}
    sums = {s: side_sums(c) for s, c in joined.items() if not isinstance(c, NotComputable)}
    scores = {s: score_stock_day(published[s].futeq_oi, sums[s],
                                 published_oi=published[s].notional_oi, allowance=allowance)
              for s in sums}
    return allowance, joined, published, sums, scores


@pytest.mark.parametrize("ymd, dmy, extras", [
    ("20261030", "30102026", 14),
    ("20261103", "03112026", 18)])
def test_real_futeq_oi_sits_inside_the_bound_and_never_above_the_one_side_sum(
        ymd, dmy, extras, expect):
    """The lowest and highest netting shares, and their stocks, are in
    `data/local_expected.json` (#037 item 5)."""
    day = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:]))
    low_sym, low = expect(f"futeq_join.netting_low.{day}")
    top, high = expect(f"futeq_join.netting_high.{day}")
    allowance, joined, published, sums, scores = _real_scores(ymd, dmy)
    assert allowance == D("5e-9")
    assert set(joined) == set(published) and len(scores) == 218     # nothing not computable
    assert all(sc.inside and sc.cause is None for sc in scores.values())
    assert not any(sc.above_one_side for sc in scores.values())
    # Never above the one-side sum, even before the allowance and the extra.
    assert all(published[s].futeq_oi <= sums[s].absolute for s in scores)
    shares = {s: sc.netting_share for s, sc in scores.items()}
    assert round(min(shares.values()), 4) == D(low) and min(shares, key=shares.get) == low_sym
    assert round(max(shares.values()), 4) == D(high) and max(shares, key=shares.get) == top
    widened = [s for s in scores if published[s].notional_oi > sums[s].open_interest]
    assert len(widened) == extras
