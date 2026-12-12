"""What the monitors stage reads (#030): the expiry calendar, the reset day, one session from a
file, and every ISIN and symbol seen before D. Claude's plumbing, tested first.
"""
from __future__ import annotations

import datetime as dt
import zipfile

import pytest

from sentinel.calendar import load_calendar
from sentinel.monitor_inputs import (
    DEFAULT_EXPIRIES_PATH,
    ExpiryCalendarError,
    is_reset_day,
    load_expiries,
    read_session,
    seen_before,
)
from sentinel.rules import load_rules
from tests.test_ingest import build_combineoi

CAL = load_calendar()
RULES = load_rules(warn=False)


def rows(*specs):
    """(isin, symbol, mwpl, oi, futeq) -> the builder's row dicts."""
    out = []
    for isin, sym, mwpl, oi, futeq in specs:
        room = int(0.95 * mwpl - futeq)
        out.append(dict(isin=isin, scrip_name=f"{sym} LTD", symbol=sym, mwpl=str(mwpl),
                        notional_oi=str(oi), futeq_oi=str(futeq),
                        no_fresh_positions=str(room < 0), headroom_shares="" if room < 0 else str(room)))
    return out


# ------------------------------------------------------------------ the expiry calendar


def test_the_real_expiry_calendar_loads_and_names_the_window_expiries():
    exp = load_expiries()
    for day in (dt.date(2025, 10, 28), dt.date(2026, 3, 30), dt.date(2026, 10, 27),
                dt.date(2026, 11, 23), dt.date(2027, 1, 25)):
        assert exp.is_expiry(day), day
    assert not exp.is_expiry(dt.date(2026, 10, 26))
    assert not exp.is_expiry(dt.date(2026, 3, 31))     # the holiday, not the expiry


def test_every_expiry_the_calendar_covers_is_a_trading_day():
    # 25 Jan and 23 Feb 2027 are beyond the 2026 trading calendar; a run on either is refused at
    # the date gate.
    exp = load_expiries()
    assert len(exp.expiries) == 17
    lo, hi = CAL.covered
    covered = [d for d in exp.expiries if lo <= d <= hi]
    assert len(covered) == 15
    for day in covered:
        assert CAL.is_trading_day(day), day


def test_a_day_outside_the_coverage_is_refused_not_guessed():
    exp = load_expiries()
    with pytest.raises(ExpiryCalendarError, match="2027-03-01"):
        exp.is_expiry(dt.date(2027, 3, 1))
    with pytest.raises(ExpiryCalendarError):
        exp.is_expiry(dt.date(2025, 9, 30))


def write_exp(tmp_path, body):
    p = tmp_path / "expiries.csv"
    p.write_text("date,kind,source\n" + body, encoding="utf-8")
    return p


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(ExpiryCalendarError, match="no expiry calendar"):
        load_expiries(tmp_path / "absent.csv")


def test_coverage_is_required(tmp_path):
    with pytest.raises(ExpiryCalendarError, match="covered_from"):
        load_expiries(write_exp(tmp_path, "2026-10-27,monthly_expiry,x\n"))


def test_an_expiry_outside_the_coverage_is_refused(tmp_path):
    body = ("covered_from,coverage,2026-10-01\ncovered_to,coverage,2026-10-31\n"
            "2026-11-23,monthly_expiry,x\n")
    with pytest.raises(ExpiryCalendarError, match="outside"):
        load_expiries(write_exp(tmp_path, body))


def test_an_expiry_without_a_source_is_refused(tmp_path):
    body = ("covered_from,coverage,2026-10-01\ncovered_to,coverage,2026-10-31\n"
            "2026-10-27,monthly_expiry,\n")
    with pytest.raises(ExpiryCalendarError, match="source"):
        load_expiries(write_exp(tmp_path, body))


def test_an_unknown_kind_is_refused(tmp_path):
    body = ("covered_from,coverage,2026-10-01\ncovered_to,coverage,2026-10-31\n"
            "2026-10-27,weekly_expiry,x\n")
    with pytest.raises(ExpiryCalendarError, match="weekly_expiry"):
        load_expiries(write_exp(tmp_path, body))


def test_an_expiry_listed_twice_is_refused(tmp_path):
    body = ("covered_from,coverage,2026-10-01\ncovered_to,coverage,2026-10-31\n"
            "2026-10-27,monthly_expiry,x\n2026-10-27,monthly_expiry,y\n")
    with pytest.raises(ExpiryCalendarError, match="twice"):
        load_expiries(write_exp(tmp_path, body))


def test_the_default_path_is_the_config_file():
    assert DEFAULT_EXPIRIES_PATH.name == "expiries.csv"
    assert DEFAULT_EXPIRIES_PATH.parent.name == "config"


# ------------------------------------------------------------------ the reset day


@pytest.mark.parametrize("day, expected", [
    (dt.date(2026, 1, 1), True),       # first session of January
    (dt.date(2026, 1, 2), False),
    (dt.date(2026, 4, 1), True),       # 31 Mar 2026 was a holiday; 1 Apr is still the first of April
    (dt.date(2026, 7, 1), True),
    (dt.date(2026, 10, 1), True),
    (dt.date(2026, 11, 2), False),     # first session of a month that is not a reset month
    (dt.date(2026, 10, 12), False),
])
def test_a_reset_day_is_the_first_session_of_a_reset_month(day, expected):
    assert is_reset_day(CAL, RULES, day) is expected


# ------------------------------------------------------------------ one session from a file


A, B = "INE000A01011", "INE000B01012"


def test_a_session_is_keyed_by_isin_and_carries_the_days_flags(tmp_path):
    day = dt.date(2026, 10, 27)
    path = build_combineoi(tmp_path, day, rows((A, "AAA", 10_000_000, 5_000_000, 3_000_000),
                                               (B, "BBB", 10_000_000, 5_000_000, 3_000_000)))
    s = read_session(path, day, CAL, RULES, load_expiries())
    assert s.date == day and set(s.rows) == {A, B}
    assert s.rows[A].symbol == "AAA"
    assert s.is_expiry is True and s.is_reset is False


def test_a_reset_session_is_flagged(tmp_path):
    day = dt.date(2026, 10, 1)
    path = build_combineoi(tmp_path, day, rows((A, "AAA", 10_000_000, 5_000_000, 3_000_000)))
    s = read_session(path, day, CAL, RULES, load_expiries())
    assert s.is_reset is True and s.is_expiry is False


def test_a_file_dated_another_day_is_refused(tmp_path):
    path = build_combineoi(tmp_path, dt.date(2026, 10, 26),
                           rows((A, "AAA", 10_000_000, 5_000_000, 3_000_000)))
    with pytest.raises(ValueError):
        read_session(path, dt.date(2026, 10, 27), CAL, RULES, load_expiries())


# ------------------------------------------------------------------ seen before D


def test_seen_before_covers_every_earlier_file_and_nothing_from_d_or_later(tmp_path):
    build_combineoi(tmp_path, dt.date(2026, 10, 20), rows((A, "AAA", 10_000_000, 5_000_000, 3_000_000)))
    build_combineoi(tmp_path, dt.date(2026, 10, 21), rows((B, "BBB", 10_000_000, 5_000_000, 3_000_000)))
    build_combineoi(tmp_path, dt.date(2026, 10, 22), rows(("INE000C01013", "CCC", 10_000_000, 5_000_000, 3_000_000)))
    isins, symbols = seen_before(tmp_path, dt.date(2026, 10, 22))
    assert isins == {A, B} and symbols == {"AAA", "BBB"}


def test_seen_before_ignores_other_files(tmp_path):
    build_combineoi(tmp_path, dt.date(2026, 10, 20), rows((A, "AAA", 10_000_000, 5_000_000, 3_000_000)))
    (tmp_path / "fo_secban_20102026.csv").write_text("x\n", encoding="utf-8")
    (tmp_path / "combineoi_deleq_30102026.csv").write_text("x\n", encoding="utf-8")
    assert seen_before(tmp_path, dt.date(2026, 10, 30)) == ({A}, {"AAA"})


def test_an_unreadable_earlier_file_is_an_error_not_a_silent_gap(tmp_path):
    # A broken file in the history would make every stock it held look new; refuse loudly.
    (tmp_path / "combineoi_20102026.zip").write_bytes(b"not a zip")
    with pytest.raises((ValueError, zipfile.BadZipFile)):
        seen_before(tmp_path, dt.date(2026, 10, 22))
