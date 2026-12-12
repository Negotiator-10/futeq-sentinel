"""The circular watcher's two rules (#031 and its addendum): the staleness condition and what a
logged circular does to a rule. Written by Claude on 18 Nov 2026, before the functions exist, so
Chintamani writes `staleness()` and `review_state()` against them (#027 item 5's split).

Every check, circular and READING.md line is made up. The dates are real sessions in the
verified 2026 calendar:
    Mon 12 to Fri 16 Oct trading; Sat 17 and Sun 18 Oct no session; Mon 19 Oct trading;
    Tue 20 Oct a holiday (Dussehra); Fri 6 Nov trading; Sat 7 Nov no session;
    Sun 8 Nov the Muhurat special session; Mon 9 Nov trading; Tue 10 Nov a holiday;
    Wed 11 Nov trading.
The calendar ends 31 Dec 2026, so a 2027 date is outside it.
"""
from __future__ import annotations

import datetime as dt

import pytest

from sentinel.calendar import UnknownDateError, load_calendar
from sentinel.circulars import (
    NEVER_LOGGED, NOT_IN_READING, LoggedCircular, Resolution, ResolutionKind, ReviewState,
    Source, Staleness, StalenessStatus, review_state, staleness,
)

CAL = load_calendar()
d = dt.date
OCT12, OCT13, OCT14, OCT15, OCT16 = (d(2026, 10, x) for x in (12, 13, 14, 15, 16))
OCT17_SAT, OCT19, OCT20_HOLIDAY, OCT21 = d(2026, 10, 17), d(2026, 10, 19), d(2026, 10, 20), d(2026, 10, 21)
NOV6, NOV7_SAT, NOV8_MUHURAT, NOV9 = d(2026, 11, 6), d(2026, 11, 7), d(2026, 11, 8), d(2026, 11, 9)
NOV10_HOLIDAY, NOV11 = d(2026, 11, 10), d(2026, 11, 11)
OUTSIDE = d(2027, 3, 1)

CURRENT, STALE, NOT_TRACKED = StalenessStatus.CURRENT, StalenessStatus.STALE, StalenessStatus.NOT_TRACKED


def s(day, checks, tracked_from=OCT12, warn_after=1):
    return staleness(day, checks, CAL, tracked_from, warn_after)


# ================================================================ staleness(), #031 items 2 and 5

def test_a_check_on_d_is_current():
    assert s(OCT14, [OCT14]) == Staleness(CURRENT, OCT14, 0)


def test_the_last_check_on_d_minus_1_is_one_missed_session():
    assert s(OCT14, [OCT13]) == Staleness(STALE, OCT13, 1)


def test_missed_sessions_are_counted_up_to_and_including_d():
    assert s(OCT16, [OCT13]) == Staleness(STALE, OCT13, 3)      # 14, 15 and 16 Oct


def test_a_saturday_check_covers_friday():
    assert s(OCT16, [OCT17_SAT]) == Staleness(CURRENT, OCT16, 0)


def test_after_a_saturday_check_monday_is_one_missed():
    # The weekend has no session, so it is not a missed day.
    assert s(OCT19, [OCT17_SAT]) == Staleness(STALE, OCT16, 1)


def test_a_holiday_is_not_a_missed_session():
    # Checked Mon 19 Oct; Tue 20 Oct is Dussehra; Wed 21 Oct is the only session missed.
    assert s(OCT21, [OCT19]) == Staleness(STALE, OCT19, 1)


def test_a_check_on_a_holiday_covers_the_session_before_it():
    assert s(NOV11, [NOV10_HOLIDAY]) == Staleness(STALE, NOV9, 1)


def test_the_muhurat_sunday_counts_as_a_session():
    # Checked Fri 6 Nov: Sun 8 Nov (Muhurat) and Mon 9 Nov are both missed.
    assert s(NOV9, [NOV6]) == Staleness(STALE, NOV6, 2)


def test_a_check_on_the_muhurat_sunday_covers_it():
    assert s(NOV8_MUHURAT, [NOV8_MUHURAT]) == Staleness(CURRENT, NOV8_MUHURAT, 0)


def test_a_saturday_check_before_the_muhurat_sunday_covers_friday():
    assert s(NOV8_MUHURAT, [NOV7_SAT]) == Staleness(STALE, NOV6, 1)


def test_a_check_after_d_does_not_count_for_d():
    # The report for 13 Oct counts only checks covering sessions up to 13 Oct, so a later
    # check never erases a missed day (#031 item 5).
    assert s(OCT13, [OCT12, OCT15]) == Staleness(STALE, OCT12, 1)


def test_a_saturday_check_counts_for_friday_but_not_for_thursday():
    assert s(OCT15, [OCT12, OCT17_SAT]) == Staleness(STALE, OCT12, 3)


def test_the_latest_check_up_to_d_is_the_one_that_counts():
    assert s(OCT16, [OCT12, OCT15, OCT13]) == Staleness(STALE, OCT15, 1)


def test_unordered_and_repeated_checks_give_the_same_answer():
    assert s(OCT16, [OCT15, OCT12, OCT15, OCT12]) == s(OCT16, [OCT12, OCT15])


def test_checks_may_be_any_iterable_read_once():
    assert s(OCT16, iter([OCT12, OCT16])) == Staleness(CURRENT, OCT16, 0)


def test_no_checks_counts_from_tracked_from_inclusive():
    # A source never checked since tracking began: every session from tracked_from is missed.
    assert s(OCT15, [], tracked_from=OCT13) == Staleness(STALE, None, 3)   # 13, 14 and 15 Oct


def test_on_tracked_from_with_no_check_is_one_missed():
    assert s(OCT13, [], tracked_from=OCT13) == Staleness(STALE, None, 1)


def test_before_tracked_from_is_not_tracked():
    assert s(OCT12, [OCT12], tracked_from=OCT13) == Staleness(NOT_TRACKED, None, 0)


def test_no_tracked_from_is_not_tracked():
    assert s(OCT14, [OCT14], tracked_from=None) == Staleness(NOT_TRACKED, None, 0)


def test_warn_after_sets_when_missed_sessions_warn():
    assert s(OCT14, [OCT13], warn_after=2) == Staleness(CURRENT, OCT13, 1)
    assert s(OCT15, [OCT13], warn_after=2) == Staleness(STALE, OCT13, 2)


@pytest.mark.parametrize("warn_after", [0, -1])
def test_warn_after_below_one_is_refused(warn_after):
    # Zero would warn on every day, a current one included.
    with pytest.raises(ValueError):
        s(OCT14, [OCT14], warn_after=warn_after)


def test_a_report_day_with_no_session_is_refused():
    with pytest.raises(ValueError):
        s(OCT20_HOLIDAY, [OCT19])


def test_a_tracked_from_with_no_session_is_refused():
    # tracked_from is the session the first check covers (#031 addendum), so it is a session.
    with pytest.raises(ValueError):
        s(OCT19, [OCT19], tracked_from=OCT17_SAT)


def test_a_check_outside_the_calendar_is_not_guessed():
    with pytest.raises(UnknownDateError):
        s(OCT14, [OCT14, OUTSIDE])


def test_a_report_day_outside_the_calendar_is_not_guessed():
    with pytest.raises(UnknownDateError):
        s(OUTSIDE, [OCT14])


def test_the_result_is_a_staleness():
    got = s(OCT14, [OCT14])
    assert isinstance(got, Staleness) and isinstance(got.status, StalenessStatus)


# ================================================================ review_state(), #031 items 3 and 4

AT = dt.datetime(2026, 11, 18, 19, 30)


def circ(number, targets, issuer=Source.NSE):
    return LoggedCircular(issuer=issuer, number=number, circular_date=d(2026, 11, 18),
                          effective_date=d(2026, 12, 1), summary="made up",
                          targets=tuple(targets), checked_at=AT)


def res(number, kind=ResolutionKind.APPLIED, reason=""):
    return Resolution(number=number, kind=kind, reason=reason or "read and applied",
                      resolved_at=AT + dt.timedelta(days=1))


BAN = "single_stock.ban.entry_utilisation"
EXIT = "single_stock.ban.exit_utilisation"
READ = "- **NSE circular SURV99001 (18 Nov 2026):** made up. Local: 1,234 bytes, sha256 ...\n"


def test_no_circulars_puts_nothing_under_review():
    assert review_state([], [], READ) == ReviewState((), (), ())


def test_an_open_circular_puts_every_target_under_review_sorted():
    c = circ("SURV99001", [BAN, "calendar"])
    assert review_state([c], [], READ) == ReviewState(("calendar", BAN), (c,), ())


def test_an_applied_circular_in_reading_is_closed():
    assert review_state([circ("SURV99001", [BAN])], [res("SURV99001")], READ) == ReviewState((), (), ())


def test_a_no_change_circular_in_reading_is_closed():
    r = res("SURV99001", ResolutionKind.NO_CHANGE, "index options only; no single-stock rule")
    assert review_state([circ("SURV99001", [BAN])], [r], READ) == ReviewState((), (), ())


@pytest.mark.parametrize("kind", list(ResolutionKind))
def test_either_resolution_without_reading_stays_open_and_says_why(kind):
    # "I can't decide a circular doesn't affect me without reading it" (#031 item 4).
    c, r = circ("SURV99002", [BAN]), res("SURV99002", kind, "a reason")
    assert review_state([c], [r], READ) == ReviewState((BAN,), (c,), ((r, NOT_IN_READING),))


@pytest.mark.parametrize("number, text", [
    ("2025/7", "SEBI circular 2025/79 (29 May 2025)"),          # a prefix of a longer number
    ("SURV9900", READ),                                          # SURV99001 is longer
    ("URV99001", READ),                                          # a suffix of SURV99001
    ("SURV99001", "NSE circular SURV990012 (made up)"),          # digits run on after it
])
def test_the_number_is_matched_as_a_whole_token(number, text):
    c, r = circ(number, [BAN]), res(number)
    assert review_state([c], [r], text) == ReviewState((BAN,), (c,), ((r, NOT_IN_READING),))


@pytest.mark.parametrize("text", [
    "SURV99001",                                     # the whole text
    "`SURV99001`, read 18 Nov",                      # in code quotes
    "(NSE SURV99001)",                               # in brackets
    "read SURV99001.",                               # before a full stop
    "| SURV99001 | para 2 |",                        # in a table cell
])
def test_the_number_matches_with_punctuation_around_it(text):
    assert review_state([circ("SURV99001", [BAN])], [res("SURV99001")], text) == ReviewState((), (), ())


def test_a_full_sebi_reference_matches_as_written():
    number = "SEBI/HO/MRD/TPD-1/P/CIR/2025/79"
    text = "- **SEBI circular 2025/79 (29 May 2025):** Full reference `SEBI/HO/MRD/TPD-1/P/CIR/2025/79`."
    c = circ(number, [BAN], issuer=Source.SEBI)
    assert review_state([c], [res(number)], text) == ReviewState((), (), ())


def test_the_match_is_case_sensitive():
    c, r = circ("SURV99001", [BAN]), res("SURV99001")
    assert review_state([c], [r], "surv99001") == ReviewState((BAN,), (c,), ((r, NOT_IN_READING),))


def test_a_target_stays_under_review_while_any_open_circular_names_it():
    closed, still_open = circ("SURV99001", [BAN, "calendar"]), circ("SURV99003", [BAN])
    got = review_state([closed, still_open], [res("SURV99001")], READ)
    assert got == ReviewState((BAN,), (still_open,), ())


def test_a_resolution_closes_only_its_own_circular():
    a, b = circ("SURV99001", [BAN]), circ("SURV99003", [EXIT])
    both = READ + "- SURV99003, also read.\n"
    assert review_state([a, b], [res("SURV99001")], both) == ReviewState((EXIT,), (b,), ())


def test_a_resolution_for_a_number_never_logged_is_not_accepted():
    c, r = circ("SURV99001", [BAN]), res("SURV99009")
    assert review_state([c], [r], READ + "SURV99009\n") == ReviewState(
        (BAN,), (c,), ((r, NEVER_LOGGED),))


def test_never_logged_is_asked_before_reading():
    c, r = circ("SURV99001", [BAN]), res("SURV99009")
    assert review_state([c], [r], READ) == ReviewState((BAN,), (c,), ((r, NEVER_LOGGED),))


def test_targets_shared_by_two_open_circulars_appear_once():
    a, b = circ("SURV99001", [BAN, "calendar"]), circ("SURV99003", [BAN, "expiries"])
    got = review_state([a, b], [], READ)
    assert got.under_review == ("calendar", "expiries", BAN)
    assert got.open == (a, b)


def test_open_circulars_keep_the_order_they_were_logged_in():
    a, b = circ("SURV99003", [EXIT]), circ("SURV99001", [BAN])
    assert review_state([a, b], [], READ).open == (a, b)


def test_not_accepted_resolutions_keep_the_order_they_were_written_in():
    a, b = circ("SURV99002", [BAN]), circ("SURV99004", [EXIT])
    ra, rb = res("SURV99004"), res("SURV99002")
    got = review_state([a, b], [ra, rb], READ)
    assert got.not_accepted == ((ra, NOT_IN_READING), (rb, NOT_IN_READING))


def test_the_result_is_made_of_tuples():
    got = review_state([circ("SURV99001", [BAN])], [], READ)
    assert isinstance(got.under_review, tuple) and isinstance(got.open, tuple)
    assert isinstance(got.not_accepted, tuple)


# ---------------------------------------------------------------- added 18 Nov, before the mutation check

def test_a_check_outside_the_calendar_is_refused_even_when_not_tracked():
    # Chintamani's choice: every check is validated, whatever the result (never guess).
    with pytest.raises(UnknownDateError):
        s(OCT14, [OUTSIDE], tracked_from=None)
    with pytest.raises(UnknownDateError):
        s(OCT12, [OUTSIDE], tracked_from=OCT13)


def test_a_dot_in_the_number_is_a_dot_not_any_character():
    # re.escape: "NSE/CML/2026.1" must not match "NSE/CML/2026X1".
    c, r = circ("NSE/CML/2026.1", [BAN]), res("NSE/CML/2026.1")
    assert review_state([c], [r], "read NSE/CML/2026X1") == ReviewState(
        (BAN,), (c,), ((r, NOT_IN_READING),))
    assert review_state([c], [r], "read NSE/CML/2026.1") == ReviewState((), (), ())


def test_sessions_before_tracked_from_are_never_counted_as_missed():
    # Found in review, 18 Nov: a check before tracking began must not make the sessions
    # before tracked_from count as missed. last_covered stays the real last check; only the
    # count starts at tracked_from. 13 and 14 Oct are the sessions missed.
    OCT1 = d(2026, 10, 1)
    assert s(OCT14, [OCT1], tracked_from=OCT13) == Staleness(STALE, OCT1, 2)
