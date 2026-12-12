"""Tests for the data-quality monitor conditions (DECISIONS.md #029 items 2 to 8).

Written first, by Claude, from #029's wording; the conditions in `monitors.py` are Chintamani's.
Every number here is made up. The universe is a few synthetic stocks with an MWPL of
10,000,000 shares, so one utilisation point is 100,000 shares of FutEq OI.

Findings are compared as sets of (monitor, level, isin), so their order does not matter.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_DOWN, Decimal

import pytest

from sentinel.monitor_config import load_monitor_config
from sentinel.monitor_types import Finding, Level, Monitor, MonitorInputs, Session
from sentinel.monitors import (
    fo_list,
    futeq_jump,
    impossible_values,
    is_split,
    jump_points,
    mwpl_other_day,
    reset_mwpl,
    row_count,
    spike_revert,
)
from sentinel.parsers import MwplRow

CFG = load_monitor_config()
D1, D2, D3, D4 = (dt.date(2030, 1, d) for d in (7, 8, 9, 10))   # oldest to newest
MWPL = 10_000_000
A, B, C = "INE000A01011", "INE000B01012", "INE000C01013"


def row(day, isin, sym, *, mwpl=MWPL, oi=5_000_000, futeq="3000000") -> MwplRow:
    futeq = Decimal(str(futeq))
    room = Decimal("0.95") * mwpl - futeq
    barred = room < 0
    return MwplRow(day, isin, f"{sym} LTD", sym, mwpl, oi, futeq, barred,
                   None if barred else int(room.to_integral_value(rounding=ROUND_DOWN)))


def session(day, *rows, expiry=False, reset=False) -> Session:
    return Session(day, {r.isin: r for r in rows}, is_expiry=expiry, is_reset=reset)


def base(day, **over) -> list[MwplRow]:
    """Three steady stocks, AAA overridable: base(D2, futeq=...)."""
    return [row(day, A, "AAA", **over), row(day, B, "BBB"), row(day, C, "CCC")]


def keys(findings) -> set[tuple]:
    for f in findings:
        assert isinstance(f, Finding)
    return {(f.monitor, f.level, f.isin) for f in findings}


def many(day, n, *, prefix="S", **over) -> list[MwplRow]:
    return [row(day, f"INE{prefix}{i:05d}A01", f"{prefix}{i:03d}", **over) for i in range(n)]


# ============================================================ item 2: jump_points and is_split


def test_jump_points_is_the_change_against_todays_mwpl_in_decimal():
    p = jump_points(row(D1, A, "AAA", futeq="3000000.5"),
                    row(D2, A, "AAA", futeq="4200000.5"))
    assert p == Decimal("12")
    assert isinstance(p, Decimal)


def test_jump_points_is_signed():
    assert jump_points(row(D1, A, "AAA", futeq="3000000"),
                       row(D2, A, "AAA", futeq="1700000")) == Decimal("-13")


def test_jump_points_divides_by_todays_mwpl_not_yesterdays():
    # MWPL 10M -> 12M, FutEq +1,440,000: 12 pts of the new MWPL, 14.4 of the old.
    p = jump_points(row(D1, A, "AAA", futeq="3000000"),
                    row(D2, A, "AAA", mwpl=12_000_000, futeq="4440000"))
    assert p == Decimal("12")


@pytest.mark.parametrize("mwpl_x, oi_x, expected", [
    (5, Decimal("5"), True),          # a clean 5-for-1
    (Decimal("1.9"), Decimal("1.9"), True),     # exactly at x1.9
    (Decimal("1.89"), Decimal("1.89"), False),  # just under: never a split
    (2, Decimal("2.5"), True),        # OI ratio exactly 1.25 of the MWPL ratio
    (2, Decimal("2.52"), False),      # 1.26
    (2, Decimal("1.5"), True),        # exactly 0.75
    (2, Decimal("1.48"), False),      # 0.74
    (2, Decimal("1.25"), False),      # an expiry-day split, OI lost the expiring contracts
    (Decimal("1.5"), Decimal("1.5"), False),    # a reset at the band's top is not a split
])
def test_the_split_rule(mwpl_x, oi_x, expected):
    prev = row(D1, A, "AAA", mwpl=10_000_000, oi=4_000_000)
    today = row(D2, A, "AAA", mwpl=int(10_000_000 * Decimal(mwpl_x)),
                oi=int(4_000_000 * oi_x), futeq="3000000")
    assert is_split(prev, today, CFG) is expected


def test_no_open_interest_yesterday_is_not_a_split():
    prev = row(D1, A, "AAA", oi=0, futeq="0")
    today = row(D2, A, "AAA", mwpl=5 * MWPL, oi=1_000_000)
    assert is_split(prev, today, CFG) is False


# ============================================================ item 2: futeq_jump


def jump(prev_futeq, today_futeq, *, prev_expiry=False, today_expiry=False, **today_over):
    return futeq_jump(session(D1, *base(D1, futeq=prev_futeq), expiry=prev_expiry),
                      session(D2, *base(D2, futeq=today_futeq, **today_over), expiry=today_expiry),
                      CFG)


def test_exactly_12_points_is_not_an_alert():
    assert jump("3000000", "4200000") == []


def test_just_over_12_points_is_an_alert_with_its_points():
    found = jump("3000000", "4200010")
    assert keys(found) == {(Monitor.FUTEQ_JUMP, Level.ALERT, A)}
    assert found[0].points == Decimal("12.0001")


def test_a_fall_alerts_too():
    found = jump("3000000", "1700000")
    assert keys(found) == {(Monitor.FUTEQ_JUMP, Level.ALERT, A)}
    assert found[0].points == Decimal("-13")


@pytest.mark.parametrize("side", ["today_expiry", "prev_expiry"])
def test_pairs_into_or_out_of_expiry_use_21(side):
    assert jump("3000000", "4300000", **{side: True}) == []          # 13 pts: normal would alert
    assert jump("3000000", "5100000", **{side: True}) == []          # exactly 21
    assert keys(jump("3000000", "5100001", **{side: True})) == {(Monitor.FUTEQ_JUMP, Level.ALERT, A)}


def test_an_mwpl_change_is_still_checked_against_the_new_mwpl():
    # x1.2 MWPL (a reset), not a split: +1,560,000 is 13 pts of 12M -> alert. (Base 3,000,001,
    # not 3,000,000: the round sum turned up in a real combineoi file, and the scanner flags it.)
    assert keys(jump("3000001", "4560001", mwpl=12_000_000)) == {(Monitor.FUTEQ_JUMP, Level.ALERT, A)}
    # +1,440,000 is exactly 12 pts of 12M (14.4 of the old) -> no alert.
    assert jump("3000000", "4440000", mwpl=12_000_000) == []


def test_a_split_is_skipped():
    # x5 MWPL, x5 OI, x5 FutEq: 120 pts of the new MWPL in shares, no real change.
    assert jump("3000000", "15000000", mwpl=5 * MWPL, oi=25_000_000) == []


def test_a_big_mwpl_move_that_is_not_a_split_still_alerts():
    # x2 MWPL but OI only x1.25 (the expiry-day shape): not a split, so 15 pts alerts.
    assert keys(jump("3000000", "6000000", mwpl=2 * MWPL, oi=6_250_000)) == \
        {(Monitor.FUTEQ_JUMP, Level.ALERT, A)}


def test_a_stock_in_only_one_session_is_not_item_2s():
    found = futeq_jump(session(D1, *base(D1)), session(D2, row(D2, A, "AAA"), row(D2, B, "BBB")), CFG)
    assert found == []


def test_steady_stocks_find_nothing():
    assert jump("3000000", "3100000") == []


# ============================================================ item 3: spike_revert


def three(d1_futeq, d2_futeq, d3_futeq, *, d2_expiry=False, d3_over=None):
    d3_over = d3_over or {}
    return MonitorInputs(
        sessions=(session(D3, *base(D3, futeq=d3_futeq, **d3_over)),
                  session(D2, *base(D2, futeq=d2_futeq), expiry=d2_expiry),
                  session(D1, *base(D1, futeq=d1_futeq))),
        seen_isins=frozenset({A, B, C}), seen_symbols=frozenset({"AAA", "BBB", "CCC"}))


def test_a_jump_then_a_move_back_over_4_5_is_a_notice_with_todays_points():
    found = spike_revert(three("3000000", "4500000", "4000000"), CFG)   # +15, then -5
    assert keys(found) == {(Monitor.SPIKE_REVERT, Level.NOTICE, A)}
    assert found[0].points == Decimal("-5")


def test_a_move_back_of_exactly_4_5_is_not():
    assert spike_revert(three("3000000", "4500000", "4050000"), CFG) == []


def test_a_further_move_the_same_way_is_not_a_revert():
    assert spike_revert(three("3000000", "4500000", "5000000"), CFG) == []


def test_no_jump_yesterday_means_no_revert():
    assert spike_revert(three("3000000", "4100000", "3300000"), CFG) == []   # +11, then -8


def test_yesterdays_jump_uses_yesterdays_threshold():
    # Yesterday was an expiry day: +20 is under 21, so no jump and no revert.
    assert spike_revert(three("3000000", "5000000", "4400000", d2_expiry=True), CFG) == []
    # +22 into expiry is a jump; -5 the next session is a revert.
    assert keys(spike_revert(three("3000000", "5200000", "4700000", d2_expiry=True), CFG)) == \
        {(Monitor.SPIKE_REVERT, Level.NOTICE, A)}


def test_a_fall_then_a_rise_back_is_a_revert_too():
    assert keys(spike_revert(three("6000000", "4500000", "5000000"), CFG)) == \
        {(Monitor.SPIKE_REVERT, Level.NOTICE, A)}


def test_a_split_today_is_not_a_move_back():
    # Today x5 MWPL and x5 OI (a split); FutEq 4.5M -> 2M is -5 pts of the new MWPL, which
    # would be a move back after yesterday's +15 if the split were not exempt.
    inputs = three("3000000", "4500000", "2000000",
                   d3_over={"mwpl": 5 * MWPL, "oi": 25_000_000})
    assert spike_revert(inputs, CFG) == []


def test_two_sessions_give_nothing_to_find():
    inputs = MonitorInputs(sessions=(session(D2, *base(D2, futeq="2000000")), session(D1, *base(D1))),
                           seen_isins=frozenset({A, B, C}), seen_symbols=frozenset({"AAA", "BBB", "CCC"}))
    assert spike_revert(inputs, CFG) == []


# ============================================================ item 4: row_count


@pytest.mark.parametrize("today_n, expected", [
    (100, set()),
    (110, set()),                                         # a rise
    (96, set()),                                          # a drop of exactly 4
    (95, {(Monitor.ROW_COUNT, Level.NOTICE, None)}),      # 5
    (90, {(Monitor.ROW_COUNT, Level.NOTICE, None)}),      # exactly 10: still a notice
    (89, {(Monitor.ROW_COUNT, Level.REFUSE, None)}),      # 11: refuse, and only refuse
])
def test_the_row_count_drop(today_n, expected):
    prev = session(D1, *many(D1, 100))
    today = session(D2, *many(D2, today_n))
    assert keys(row_count(prev, today, CFG)) == expected


def test_the_drop_is_net_of_additions():
    # 6 gone and 2 new: a net drop of 4, which is not above 4.
    prev = session(D1, *many(D1, 100))
    today = session(D2, *many(D2, 94), *many(D2, 2, prefix="N"))
    assert row_count(prev, today, CFG) == []


# ============================================================ item 5: reset_mwpl


def reset_pair(old, new, *, reset=True, oi_old=4_000_000, oi_new=4_000_000):
    return (session(D1, row(D1, A, "AAA", mwpl=old, oi=oi_old)),
            session(D2, row(D2, A, "AAA", mwpl=new, oi=oi_new), reset=reset))


@pytest.mark.parametrize("old, new, notice", [
    (30_000_001, 20_000_000, False),    # 2/3 x old = 20,000,000.67: 0.67 under, inside 1 share
    (30_000_001, 19_999_999, True),     # 1.67 under
    (20_000_001, 30_000_002, False),    # 3/2 x old = 30,000,001.5: 0.5 over
    (20_000_001, 30_000_003, True),     # 1.5 over
    (20_000_000, 24_000_000, False),    # x1.2, inside
    (20_000_000, 30_008_000, True),     # x1.5004: just outside, a notice not an exemption
    (20_000_000, 31_748_000, True),     # x1.5874
])
def test_the_reset_band_is_exact_with_one_share_for_rounding(old, new, notice):
    found = reset_mwpl(*reset_pair(old, new), CFG)
    assert keys(found) == ({(Monitor.RESET_MWPL, Level.NOTICE, A)} if notice else set())


def test_a_split_on_a_reset_day_is_exempt():
    assert reset_mwpl(*reset_pair(10_000_000, 50_000_000, oi_new=21_000_000), CFG) == []


def test_a_x5_move_without_the_open_interest_is_a_notice():
    assert keys(reset_mwpl(*reset_pair(10_000_000, 50_000_000), CFG)) == \
        {(Monitor.RESET_MWPL, Level.NOTICE, A)}


def test_item_5_is_silent_on_other_days():
    assert reset_mwpl(*reset_pair(10_000_000, 30_000_000, reset=False), CFG) == []


def test_an_unchanged_mwpl_on_a_reset_day_is_nothing():
    assert reset_mwpl(*reset_pair(10_000_000, 10_000_000), CFG) == []


# ============================================================ item 6: mwpl_other_day


def other_day(n_changed, *, reset=False, split=False):
    prev = session(D1, *many(D1, 6))
    today_rows = []
    for i, r in enumerate(many(D2, 6)):
        if i < n_changed:
            today_rows.append(row(D2, r.isin, r.symbol, mwpl=(5 if split else 2) * MWPL,
                                  oi=25_000_000 if split else 5_000_000))
        else:
            today_rows.append(r)
    return mwpl_other_day(prev, session(D2, *today_rows, reset=reset), CFG)


def test_one_stock_is_a_notice():
    found = other_day(1)
    assert {(f.monitor, f.level) for f in found} == {(Monitor.MWPL_OTHER_DAY, Level.NOTICE)}
    assert len(found) == 1


def test_two_stocks_are_two_notices():
    found = other_day(2)
    assert [f.level for f in found] == [Level.NOTICE, Level.NOTICE]


def test_three_stocks_are_an_alert_for_each():
    found = other_day(3)
    assert len(found) == 3 and {f.level for f in found} == {Level.ALERT}
    assert {f.monitor for f in found} == {Monitor.MWPL_OTHER_DAY}


def test_a_split_on_another_day_is_still_a_notice_to_check():
    assert [f.level for f in other_day(1, split=True)] == [Level.NOTICE]


def test_item_6_is_silent_on_a_reset_day():
    assert other_day(5, reset=True) == []


def test_no_change_is_nothing():
    assert other_day(0) == []


# ============================================================ item 7: fo_list


def inputs(*sessions, seen_isins=(), seen_symbols=()):
    older = sessions[1:]
    return MonitorInputs(
        sessions=sessions,
        seen_isins=frozenset(seen_isins) | {i for s in older for i in s.rows},
        seen_symbols=frozenset(seen_symbols) | {r.symbol for s in older for r in s.rows.values()})


NEW = "INE999Z01019"


def test_an_addition_the_session_after_an_expiry_is_a_notice():
    found = fo_list(inputs(session(D2, *base(D2), row(D2, NEW, "ZZZ")),
                           session(D1, *base(D1), expiry=True)), CFG)
    assert keys(found) == {(Monitor.FO_LIST, Level.NOTICE, NEW)}


def test_an_addition_on_any_other_day_is_an_alert():
    found = fo_list(inputs(session(D2, *base(D2), row(D2, NEW, "ZZZ")), session(D1, *base(D1))), CFG)
    assert keys(found) == {(Monitor.FO_LIST, Level.ALERT, NEW)}


def test_an_isin_change_is_one_notice_on_the_new_isin():
    today = session(D2, row(D2, NEW, "AAA"), row(D2, B, "BBB"), row(D2, C, "CCC"))
    assert keys(fo_list(inputs(today, session(D1, *base(D1))), CFG)) == \
        {(Monitor.FO_LIST, Level.NOTICE, NEW)}


def test_a_return_under_a_seen_isin_is_a_notice_not_an_addition():
    found = fo_list(inputs(session(D2, *base(D2), row(D2, NEW, "ZZZ")), session(D1, *base(D1)),
                           seen_isins={NEW}, seen_symbols={"ZZZ"}), CFG)
    assert keys(found) == {(Monitor.FO_LIST, Level.NOTICE, NEW)}


def test_a_seen_symbol_under_a_new_isin_is_a_return_too():
    found = fo_list(inputs(session(D2, *base(D2), row(D2, NEW, "ZZZ")), session(D1, *base(D1)),
                           seen_symbols={"ZZZ"}), CFG)
    assert keys(found) == {(Monitor.FO_LIST, Level.NOTICE, NEW)}


def test_a_rename_is_a_notice():
    today = session(D2, row(D2, A, "AAA2"), row(D2, B, "BBB"), row(D2, C, "CCC"))
    assert keys(fo_list(inputs(today, session(D1, *base(D1))), CFG)) == \
        {(Monitor.FO_LIST, Level.NOTICE, A)}


def expiry_vanish(n_gone, *, n_isin_changes=0):
    prev = many(D1, 10)
    kept = many(D2, 10)[n_gone + n_isin_changes:]
    changed = [row(D2, f"INEX{i:05d}A01", r.symbol) for i, r in
               enumerate(prev[n_gone:n_gone + n_isin_changes])]
    return fo_list(inputs(session(D2, *kept, *changed, expiry=True), session(D1, *prev)), CFG)


def test_one_stock_vanishing_on_an_expiry_day_is_a_notice():
    assert [f.level for f in expiry_vanish(1)] == [Level.NOTICE]


def test_four_vanishing_on_an_expiry_day_are_four_notices():
    found = expiry_vanish(4)
    assert len(found) == 4 and {f.level for f in found} == {Level.NOTICE}


def test_five_vanishing_on_an_expiry_day_alert_for_all_five():
    found = expiry_vanish(5)
    assert len(found) == 5 and {f.level for f in found} == {Level.ALERT}


def test_isin_changes_do_not_count_towards_the_expiry_day_vanishings():
    found = expiry_vanish(4, n_isin_changes=1)
    assert len(found) == 5 and {f.level for f in found} == {Level.NOTICE}


def zero_exit(zero_d1, zero_d2, *, sessions=3):
    s1 = session(D1, *base(D1), row(D1, NEW, "ZZZ", oi=0 if zero_d1 else 100, futeq="0" if zero_d1 else "50"))
    s2 = session(D2, *base(D2), row(D2, NEW, "ZZZ", oi=0 if zero_d2 else 100, futeq="0" if zero_d2 else "50"))
    s3 = session(D3, *base(D3))
    chosen = (s3, s2, s1)[:sessions]
    return fo_list(inputs(*chosen), CFG)


def test_an_exit_after_two_sessions_at_zero_is_a_notice():
    assert keys(zero_exit(True, True)) == {(Monitor.FO_LIST, Level.NOTICE, NEW)}


def test_an_exit_after_one_session_at_zero_is_an_alert():
    assert keys(zero_exit(False, True)) == {(Monitor.FO_LIST, Level.ALERT, NEW)}


def test_two_zero_sessions_cannot_be_confirmed_from_one_session_on_hand():
    assert keys(zero_exit(True, True, sessions=2)) == {(Monitor.FO_LIST, Level.ALERT, NEW)}


def test_a_stock_with_open_interest_vanishing_on_a_normal_day_is_an_alert():
    # The one-session-absence shape: alert on day one (#029 item 7).
    today = session(D2, row(D2, B, "BBB"), row(D2, C, "CCC"))
    assert keys(fo_list(inputs(today, session(D1, *base(D1))), CFG)) == \
        {(Monitor.FO_LIST, Level.ALERT, A)}


def test_an_unchanged_list_is_nothing():
    assert fo_list(inputs(session(D2, *base(D2)), session(D1, *base(D1))), CFG) == []


# ============================================================ item 8: impossible_values


def values(today_row, *, prev_row=None, today_expiry=False, prev_expiry=False):
    prev = session(D1, *base(D1)[1:], prev_row or row(D1, A, "AAA"), expiry=prev_expiry)
    return impossible_values(prev, session(D2, *base(D2)[1:], today_row, expiry=today_expiry), CFG)


def test_futeq_above_open_interest_is_an_alert():
    assert keys(values(row(D2, A, "AAA", oi=1_000_000, futeq="1000000.5"))) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, A)}


def test_futeq_equal_to_open_interest_is_not():
    assert values(row(D2, A, "AAA", oi=1_000_000, futeq="1000000")) == []


def test_a_zero_on_an_expiry_day_is_an_exiting_notice():
    assert keys(values(row(D2, A, "AAA", oi=0, futeq="0"), today_expiry=True)) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.NOTICE, A)}


def test_still_zero_the_session_after_an_expiry_is_a_notice():
    assert keys(values(row(D2, A, "AAA", oi=0, futeq="0"),
                       prev_row=row(D1, A, "AAA", oi=0, futeq="0"), prev_expiry=True)) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.NOTICE, A)}


def test_zero_the_session_after_an_expiry_but_not_on_it_is_an_alert():
    assert keys(values(row(D2, A, "AAA", oi=0, futeq="0"), prev_expiry=True)) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, A)}


def test_a_zero_on_a_normal_day_is_an_alert():
    assert keys(values(row(D2, A, "AAA", oi=0, futeq="0"))) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, A)}


def test_zero_futeq_with_open_interest_is_an_alert_too():
    assert keys(values(row(D2, A, "AAA", oi=500_000, futeq="0"))) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, A)}


def test_ordinary_values_are_nothing():
    assert values(row(D2, A, "AAA")) == []


def test_zero_two_sessions_running_with_no_expiry_is_an_alert():
    # "Still zero" counts only the session after an expiry.
    assert keys(values(row(D2, A, "AAA", oi=0, futeq="0"),
                       prev_row=row(D1, A, "AAA", oi=0, futeq="0"))) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, A)}


def test_zero_oi_with_futeq_on_an_expiry_day_is_two_findings_and_the_alert_is_not_hidden():
    # Chintamani's choice, reviewed 17 Nov: one finding per check. Open Interest 0 with FutEq
    # OI above it on an expiry day is both an exiting zero (NOTICE) and FutEq above OI (ALERT);
    # a single finding would have to pick one level and could hide the alert.
    found = values(row(D2, A, "AAA", oi=0, futeq="50"), today_expiry=True)
    assert sorted(f.level.value for f in found) == ["alert", "notice"]
    assert {f.monitor for f in found} == {Monitor.IMPOSSIBLE_VALUE}


# Item 8 checks every stock in today's file, a stock new today included (#029, reading 7 does
# not apply to item 8). Found 17 Nov in review: the first version skipped new stocks.


def new_today(new_row, *, prev_expiry=False):
    return impossible_values(session(D1, *base(D1), expiry=prev_expiry),
                             session(D2, *base(D2), new_row), CFG)


def test_a_new_stock_with_futeq_above_open_interest_alerts():
    assert keys(new_today(row(D2, NEW, "ZZZ", oi=100, futeq="500"))) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, NEW)}


def test_a_new_stock_with_a_zero_alerts_because_it_is_not_exiting():
    assert keys(new_today(row(D2, NEW, "ZZZ", oi=0, futeq="0"))) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, NEW)}


def test_a_new_stock_with_a_zero_the_session_after_an_expiry_still_alerts():
    # It has no row yesterday, so it cannot be "still zero" after the expiry.
    assert keys(new_today(row(D2, NEW, "ZZZ", oi=0, futeq="0"), prev_expiry=True)) == \
        {(Monitor.IMPOSSIBLE_VALUE, Level.ALERT, NEW)}


# ============================================================ the conventions


def test_thresholds_come_from_the_config_not_literals(tmp_path):
    # Raise item 2's normal threshold to 20 in a copy of the config: 13 pts must stop alerting.
    import yaml
    from sentinel.monitor_config import DEFAULT_MONITOR_CONFIG_PATH
    raw = yaml.safe_load(DEFAULT_MONITOR_CONFIG_PATH.read_text(encoding="utf-8"))
    raw["futeq_jump"]["normal_pts"]["value"] = 20
    p = tmp_path / "m.yaml"
    p.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    cfg = load_monitor_config(p)
    found = futeq_jump(session(D1, *base(D1)), session(D2, *base(D2, futeq="4300000")), cfg)
    assert found == []
