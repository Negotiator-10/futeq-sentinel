"""The penalty calculator (DECISIONS.md #033 items 3 to 6): tests written first, by Claude, for
Chintamani's `entity_limit_penalty()` and `price_entity_limit_breaches()`.

FAQ 16's figures are read from the real config/rules.yaml, so these also check the values
written there: 1%, Rs 1,00,000 and Rs 5,000. One test builds its own Rules with other figures,
so a literal in the code cannot pass.

Every value is synthetic; the ISINs use the INE000 block that no real issuer has.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from sentinel.delta_types import NotComputable
from sentinel.engine import EntityLimitCheck, EntityLimitResult, LimitCause, ReductionCheck
from sentinel.entities import TM_COMBINED_LIMIT_KEY, Category
from sentinel.penalty import (
    CAP_KEY, CAUSE_PRECEDENCE, FLOOR_KEY, RATE_KEY, Bound, EntityPenalty, NotPriced, PenaltyAmount,
    PenaltyResult, Row6Base, ban_period_excess, entity_limit_penalty, price_entity_limit_breaches,
)
from sentinel.rules import Rules, Threshold, load_rules

D = dt.date(2026, 10, 30)
X, Y = "INE000X01010", "INE000Y01018"
CLIENT = Category.CLIENT_NRI.limit_key
TM20 = Category.TM_PROPRIETARY.limit_key
TM30 = TM_COMBINED_LIMIT_KEY
SHARE = {CLIENT: Decimal("0.10"), TM20: Decimal("0.20"), TM30: Decimal("0.30")}
MWPL = 1_000_000

A, P, U = LimitCause.ACTIVE, LimitCause.PASSIVE, LimitCause.UNKNOWN


@pytest.fixture(scope="module")
def rules():
    return load_rules(warn=False)


def breach(holder, isin, limit_key, excess, cause=A):
    limit = MWPL * SHARE[limit_key]
    excess = Decimal(excess)
    return EntityLimitCheck(D, holder, isin, limit_key, (("SYNTM", holder),), limit + excess, MWPL,
                            limit, excess, False, cause, "synthetic breach")


def passed(holder, isin, limit_key):
    limit = MWPL * SHARE[limit_key]
    return EntityLimitCheck(D, holder, isin, limit_key, (("SYNTM", holder),), limit, MWPL, limit,
                            Decimal(0), True, None, "synthetic pass")


def own_rules(rate, cap, floor) -> Rules:
    """A Rules holding only the three figures, at values no real config has."""
    src = "ASSUMPTION: test figures"
    t = {k: Threshold(k, v, src, None, assumed=True)
         for k, v in ((RATE_KEY, rate), (CAP_KEY, cap), (FLOOR_KEY, floor))}
    return Rules(t, (), {}, Path("test.yaml"))


# -- entity_limit_penalty(): FAQ 16's formula --------------------------------------------------


def test_between_the_floor_and_the_cap_it_is_one_percent_of_the_value(rules):
    # 10,000 shares x Rs 100 = Rs 10,00,000; 1% = Rs 10,000.
    amt = entity_limit_penalty(Decimal(10_000), Decimal(100), rules)
    assert amt == PenaltyAmount(Decimal(1_000_000), Decimal(10_000), Decimal(10_000), Bound.NONE)


def test_below_the_minimum_the_floor_binds(rules):
    # 1,000 x 100 = 1,00,000; 1% = 1,000, raised to the Rs 5,000 minimum.
    amt = entity_limit_penalty(Decimal(1_000), Decimal(100), rules)
    assert (amt.one_percent, amt.penalty, amt.bound) == (Decimal(1_000), Decimal(5_000), Bound.FLOOR)


def test_a_tiny_delta_adjusted_excess_still_costs_the_minimum(rules):
    """#033 item 3: 0.3 of a FutEq share is worth Rs 159.06 and still costs Rs 5,000."""
    amt = entity_limit_penalty(Decimal("0.3"), Decimal("530.2"), rules)
    assert amt.value == Decimal("159.06")
    assert amt.one_percent == Decimal("1.5906")
    assert (amt.penalty, amt.bound) == (Decimal(5_000), Bound.FLOOR)


def test_above_one_lakh_the_cap_binds(rules):
    # 2,00,000 x 100 = Rs 2 crore; 1% = 2,00,000, cut to Rs 1,00,000.
    amt = entity_limit_penalty(Decimal(200_000), Decimal(100), rules)
    assert (amt.one_percent, amt.penalty, amt.bound) == (Decimal(200_000), Decimal(100_000), Bound.CAP)


@pytest.mark.parametrize("value, penalty, bound", [
    (Decimal("499999"), Decimal(5_000), Bound.FLOOR),        # 1% = 4,999.99: one paisa under
    (Decimal("500000"), Decimal(5_000), Bound.NONE),         # 1% = 5,000 exactly: the floor changes nothing
    (Decimal("500001"), Decimal("5000.01"), Bound.NONE),
    (Decimal("9999999"), Decimal("99999.99"), Bound.NONE),
    (Decimal("10000000"), Decimal(100_000), Bound.NONE),     # 1% = 1,00,000 exactly
    (Decimal("10000001"), Decimal(100_000), Bound.CAP),      # 1% = 1,00,000.01: one paisa over
])
def test_both_bounds_on_both_sides(rules, value, penalty, bound):
    amt = entity_limit_penalty(value, Decimal(1), rules)     # close Rs 1, so value = excess
    assert (amt.penalty, amt.bound) == (penalty, bound)


def test_exact_decimals_with_no_float_noise(rules):
    """The rate is the float 0.01 in YAML. Decimal(0.01) is 0.01000000000000000020816..., which
    would leak into every amount; the rate must be taken as written."""
    amt = entity_limit_penalty(Decimal("4193.15"), Decimal("154.33"), rules)
    assert amt.value == Decimal("647128.8395")
    assert amt.one_percent == Decimal("6471.288395")
    assert amt.penalty == Decimal("6471.288395")


def test_the_figures_come_from_the_config_not_from_literals():
    amt = entity_limit_penalty(Decimal(1_000), Decimal(100), own_rules(0.02, 1_500, 1_000))
    assert (amt.one_percent, amt.penalty, amt.bound) == (Decimal(2_000), Decimal(1_500), Bound.CAP)
    amt = entity_limit_penalty(Decimal(10), Decimal(100), own_rules(0.02, 1_500, 1_000))
    assert (amt.one_percent, amt.penalty, amt.bound) == (Decimal(20), Decimal(1_000), Bound.FLOOR)


@pytest.mark.parametrize("excess, close, words", [
    (Decimal(0), Decimal(100), "excess_shares is"), (Decimal(-5), Decimal(100), "excess_shares is"),
    (Decimal(5), Decimal(0), "close is"), (Decimal(5), Decimal(-1), "close is"),
])
def test_a_zero_or_negative_excess_or_close_is_refused(rules, excess, close, words):
    """By the function's own guard, naming which input: PenaltyAmount would also refuse a value
    of 0, but saying "value is 0" hides whether the excess or the close was wrong (mutation
    check, 19 Nov)."""
    with pytest.raises(ValueError, match=f"^entity_limit_penalty: {words}"):
        entity_limit_penalty(excess, close, rules)


@pytest.mark.parametrize("excess, close", [(5.0, Decimal(100)), (Decimal(5), 100.0), (5, Decimal(1))])
def test_a_float_or_int_is_refused(rules, excess, close):
    with pytest.raises(TypeError):
        entity_limit_penalty(excess, close, rules)


# -- price_entity_limit_breaches(): one penalty per entity, stock and day ---------------------


def price(checks, closes, rules):
    return price_entity_limit_breaches(EntityLimitResult(tuple(checks)), closes, rules)


def test_permitted_checks_are_not_priced(rules):
    out = price([passed("C1", X, CLIENT), passed("SYNTM", X, TM20)], {X: Decimal(100)}, rules)
    assert out == PenaltyResult((), ())


def test_no_checks_at_all_gives_an_empty_result(rules):
    assert price([], {}, rules) == PenaltyResult((), ())


def test_one_client_breach_is_one_penalty(rules):
    out = price([breach("C1", X, CLIENT, 10_000, A)], {X: Decimal(100)}, rules)
    assert out.not_priced == ()
    (p,) = out.penalties
    assert (p.trade_date, p.holder_id, p.isin) == (D, "C1", X)
    assert (p.limits_breached, p.limit_key, p.excess_shares, p.close) == (
        (CLIENT,), CLIENT, Decimal(10_000), Decimal(100))
    assert p.amount == entity_limit_penalty(Decimal(10_000), Decimal(100), rules)
    assert p.cause is A


def test_a_tm_over_its_20_and_30_on_one_stock_pays_once_on_the_larger_excess(rules):
    """#033 item 4: the TM is one entity. 30% over by 5,000 beats 20% over by 3,000; both are
    listed, and the active one decides the cause although its excess is the smaller (#033 B)."""
    out = price([breach("SYNTM", X, TM20, 3_000, A), breach("SYNTM", X, TM30, 5_000, P)],
                {X: Decimal(100)}, rules)
    (p,) = out.penalties
    assert p.holder_id == "SYNTM"
    assert p.limits_breached == tuple(sorted((TM20, TM30)))
    assert (p.limit_key, p.excess_shares) == (TM30, Decimal(5_000))
    assert p.amount.penalty == Decimal(5_000)          # 5,00,000 x 1% = 5,000
    assert p.cause is A


def test_the_larger_excess_can_be_the_20(rules):
    out = price([breach("SYNTM", X, TM20, 7_000, P), breach("SYNTM", X, TM30, 2_000, P)],
                {X: Decimal(100)}, rules)
    (p,) = out.penalties
    assert (p.limit_key, p.excess_shares, p.cause) == (TM20, Decimal(7_000), P)


def test_only_the_30_breached_is_priced_on_the_30(rules):
    out = price([passed("SYNTM", X, TM20), breach("SYNTM", X, TM30, 2_500, A)], {X: Decimal(100)}, rules)
    (p,) = out.penalties
    assert (p.limits_breached, p.limit_key, p.excess_shares) == ((TM30,), TM30, Decimal(2_500))


@pytest.mark.parametrize("order", ["30_first", "20_first"])
def test_a_tie_on_the_excess_uses_the_limit_key_that_sorts_first(rules, order):
    """Both orders: tm_prop_plus_client sorts before tm_proprietary, so with one order alone
    "keep the first in the list" passes by luck (mutation check, 19 Nov)."""
    checks = [breach("SYNTM", X, TM30, 4_000, A), breach("SYNTM", X, TM20, 4_000, P)]
    if order == "20_first":
        checks.reverse()
    (p,) = price(checks, {X: Decimal(100)}, rules).penalties
    assert p.limit_key == min(TM20, TM30) == TM30
    assert p.cause is A


@pytest.mark.parametrize("causes, expected", [
    ((A, P), A), ((P, A), A), ((P, U), U), ((U, P), U), ((A, U), A), ((P, P), P), ((U, U), U),
])
def test_the_cause_precedence_is_active_then_unknown_then_passive(rules, causes, expected):
    assert CAUSE_PRECEDENCE == (A, U, P)
    out = price([breach("SYNTM", X, TM20, 1_000, causes[0]), breach("SYNTM", X, TM30, 2_000, causes[1])],
                {X: Decimal(100)}, rules)
    assert out.penalties[0].cause is expected


def test_a_client_and_its_tm_on_one_stock_are_two_entities_and_two_penalties(rules):
    out = price([breach("C1", X, CLIENT, 1_000, A), breach("SYNTM", X, TM30, 1_000, A)],
                {X: Decimal(100)}, rules)
    assert sorted(p.holder_id for p in out.penalties) == ["C1", "SYNTM"]
    assert all(p.amount.penalty == Decimal(5_000) for p in out.penalties)


def test_one_holder_on_two_stocks_is_two_penalties_at_each_stocks_close(rules):
    out = price([breach("C1", X, CLIENT, 1_000), breach("C1", Y, CLIENT, 1_000)],
                {X: Decimal(100), Y: Decimal(1_000)}, rules)
    by_isin = {p.isin: p for p in out.penalties}
    assert by_isin[X].amount.value == Decimal(100_000)
    assert by_isin[Y].amount.value == Decimal(1_000_000)


def test_a_breach_with_no_close_is_not_priced_and_the_others_still_are(rules):
    """#033 item 5: never priced at 0."""
    out = price([breach("C1", X, CLIENT, 1_000), breach("C2", Y, CLIENT, 1_000)], {X: Decimal(100)}, rules)
    assert [p.holder_id for p in out.penalties] == ["C1"]
    (n,) = out.not_priced
    assert (n.trade_date, n.holder_id, n.isin) == (D, "C2", Y)
    assert Y in n.reason


def test_a_not_computable_close_is_not_priced_and_keeps_its_reason(rules):
    out = price([breach("C1", X, CLIENT, 1_000)], {X: NotComputable("CM bhavcopy ClsPric: blank")}, rules)
    assert out.penalties == ()
    (n,) = out.not_priced
    assert "CM bhavcopy ClsPric: blank" in n.reason and X in n.reason


def test_a_tm_with_no_close_is_one_not_priced_not_two(rules):
    out = price([breach("SYNTM", Y, TM20, 1_000), breach("SYNTM", Y, TM30, 1_000)], {}, rules)
    assert len(out.not_priced) == 1 and out.penalties == ()


def test_totals_are_by_cause(rules):
    out = price([breach("C1", X, CLIENT, 10_000, A),      # 10,000
                 breach("C2", X, CLIENT, 1_000, P),       # 5,000 (floor)
                 breach("C3", X, CLIENT, 20_000, U)],     # 20,000
                {X: Decimal(100)}, rules)
    assert (out.total(A), out.total(P), out.total(U)) == (Decimal(10_000), Decimal(5_000), Decimal(20_000))


# -- the result types (plumbing) ---------------------------------------------------------------


def test_a_result_refuses_one_entity_and_stock_twice(rules):
    amt = entity_limit_penalty(Decimal(1_000), Decimal(100), rules)
    p = EntityPenalty(D, "C1", X, (CLIENT,), CLIENT, Decimal(1_000), Decimal(100), amt, A)
    with pytest.raises(ValueError, match="twice"):
        PenaltyResult((p, p))
    with pytest.raises(ValueError, match="twice"):
        PenaltyResult((p,), (NotPriced(D, "C1", X, "no close"),))


def test_a_penalty_whose_value_is_not_excess_times_close_is_refused(rules):
    amt = entity_limit_penalty(Decimal(1_000), Decimal(100), rules)
    with pytest.raises(ValueError, match="excess x close"):
        EntityPenalty(D, "C1", X, (CLIENT,), CLIENT, Decimal(999), Decimal(100), amt, A)


def test_a_penalty_amount_of_zero_is_refused():
    with pytest.raises(ValueError):
        PenaltyAmount(Decimal(0), Decimal(0), Decimal(0), Bound.NONE)


def test_a_bound_that_disagrees_with_the_amount_is_refused():
    with pytest.raises(ValueError):
        PenaltyAmount(Decimal(100), Decimal(1), Decimal(5_000), Bound.NONE)
    with pytest.raises(ValueError):
        PenaltyAmount(Decimal(1_000_000), Decimal(10_000), Decimal(10_000), Bound.FLOOR)


# -- ban_period_excess(): row 6's base (#033 addendum) -----------------------------------------


def row6(baseline, today, yesterday=None, permitted=False):
    baseline, today = Decimal(baseline), Decimal(today)
    yesterday = baseline if yesterday is None else Decimal(yesterday)
    return ReductionCheck(D, "SYNTM", "C1", X, yesterday, baseline, today, permitted, "synthetic")


@pytest.mark.parametrize("baseline, today, excess", [
    ("0", "500", "500"),            # fresh long
    ("0", "-500", "500"),           # fresh short
    ("1000", "1250", "250"),        # grew, long
    ("-1000", "-1300", "300"),      # grew, short
    ("2000", "-1000", "1000"),      # crossed zero: magnitude fell, still 1,000 beyond 0
    ("-2000", "500", "500"),        # crossed zero the other way
    ("2000", "-2500", "2500"),      # crossed and grew: all of it is beyond 0
    ("1000.5", "1250.25", "249.75"),  # exact decimals
])
def test_the_excess_is_the_distance_to_the_permitted_range(baseline, today, excess):
    assert ban_period_excess(row6(baseline, today)) == Decimal(excess)


def test_the_passive_move_does_not_change_the_excess():
    """The baseline is yesterday's live holdings at today's factors, so yesterday's delta (the
    passive move) is already outside the base."""
    assert ban_period_excess(row6("1000", "1250", yesterday="800")) == Decimal(250)
    assert ban_period_excess(row6("1000", "1250", yesterday="1200")) == Decimal(250)


def test_a_permitted_check_has_no_excess_and_is_refused():
    """By its own guard: "permitted" alone also matches the inside-the-range message, so the
    guard could be removed unnoticed (mutation check, 19 Nov)."""
    with pytest.raises(ValueError, match="a permitted check has no excess"):
        ban_period_excess(row6("1000", "800", permitted=True))


@pytest.mark.parametrize("baseline, today", [("1000", "800"), ("1000", "1000"), ("1000", "0"),
                                             ("-1000", "-400"), ("0", "0")])
def test_a_breach_inside_the_permitted_range_contradicts_itself_and_is_refused(baseline, today):
    with pytest.raises(ValueError):
        ban_period_excess(row6(baseline, today))


def test_a_row6_base_must_be_excess_times_close():
    Row6Base(D, "SYNTM", "C1", X, Decimal(250), Decimal(100), Decimal(25_000))
    with pytest.raises(ValueError, match="excess x close"):
        Row6Base(D, "SYNTM", "C1", X, Decimal(250), Decimal(100), Decimal(25_001))
