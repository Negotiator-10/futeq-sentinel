"""The project's headline result, on NSE's real files.

These tests need NSE's files in `data/`, which are downloaded by hand and never committed
(`DECISIONS.md` #010 addendum). `tests/conftest.py` builds the fixtures from them with
`scripts/build_nse_fixtures.py` and checks each against a recorded hash; without the files every
test here skips. CI runs the same rule on synthetic files instead, in `test_synthetic_window.py`.

These tests score `is_in_ban()` against NSE's own published ban lists on the five scrips that
transitioned between 12 Oct and 2 Nov 2026, plus three controls. For each measurement day the
chain is:

    seed   = THAT day's published ban list, resolved to ISINs through that day's combineoi rows
    input  = that day's utilisation, from MWPL and FutEq OI as published
    answer = the NEXT day's published ban list

Nothing reads the `no_fresh_positions` flag, which is NSE's own T+1 declaration and therefore
the answer. A chain that used it would be predicting the answer from itself - see
`DECISIONS.md` #012 decision 5, and the 7 Nov entry in `LEARNING.md` (in the private repository).

The fixture holds selected rows, not whole files; `tests/fixtures/transitions/SOURCES.md`
records which file each row comes from and its checksum. The full 1502-row figure needs the
gitignored files in `data/` and is reproduced by `scripts/score_bans.py`.
"""

from __future__ import annotations

import csv
import datetime as dt
from decimal import Decimal
import hashlib
import re
from pathlib import Path

import pytest

from sentinel.calendar import load_calendar
from sentinel.engine import is_in_ban, utilisation
from sentinel.parsers import MwplRow, parse_ban_list
from sentinel.rules import load_rules

SOURCES_DIR = Path(__file__).parent / "fixtures" / "transitions"   # provenance only

#: The five that transition, the two in-band controls that never do, and one quiet scrip.
TRANSITION_SCRIPS = {"KAYNES", "SAIL", "BANDHANBNK", "LICHSGFIN", "AMBUJACEM"}
BAND_CONTROLS = {"MANAPPURAM", "INOXWIND"}
QUIET_CONTROL = "KARURVYSYA"


@pytest.fixture(scope="module")
def rules():
    return load_rules(warn=False)


@pytest.fixture(scope="module")
def fixtures(nse_built) -> Path:
    return nse_built / "transitions"


@pytest.fixture(scope="module")
def rows_by_day(fixtures) -> dict[dt.date, dict[str, MwplRow]]:
    return read_rows(fixtures / "combineoi_rows.csv")


def read_rows(path: Path) -> dict[dt.date, dict[str, MwplRow]]:
    """The fixture rows, as real `MwplRow` objects so their invariants are exercised too.

    Read with the `csv` module rather than pandas on purpose: pandas' default missing-value
    list includes the literal string "NA", which is what NSE writes for an index ISIN, and that
    silently disarmed the index guard once already.
    """
    out: dict[dt.date, dict[str, MwplRow]] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh):
            row = MwplRow(
                trade_date=dt.date.fromisoformat(rec["trade_date"]),
                isin=rec["isin"],
                scrip_name=rec["scrip_name"],
                symbol=rec["symbol"],
                mwpl=int(rec["mwpl"]),
                notional_oi=int(rec["notional_oi"]),
                futeq_oi=Decimal(rec["futeq_oi"]),
                no_fresh_positions=rec["no_fresh_positions"] == "True",
                headroom_shares=None if rec["headroom_shares"] == "" else int(rec["headroom_shares"]),
            )
            out.setdefault(row.trade_date, {})[row.symbol] = row
    return out


@pytest.fixture(scope="module")
def bans(fixtures) -> dict[dt.date, frozenset[str]]:
    return read_bans(fixtures)


def read_bans(directory: Path) -> dict[dt.date, frozenset[str]]:
    out = {}
    for p in sorted(directory.glob("fo_secban_*.csv")):
        bl = parse_ban_list(p)
        out[bl.trade_date] = bl.symbols
    return out


def forecast(day, rows_by_day, bans, rules) -> set[str]:
    """What the engine says about the next day, for the scrips in the fixture."""
    rows = rows_by_day[day]
    seed_isins = {rows[s].isin for s in bans[day] if s in rows}
    return {
        sym for sym, r in rows.items()
        if is_in_ban(r.futeq_oi, r.mwpl, was_in_ban_yesterday=r.isin in seed_isins, rules=rules)
    }


def next_ban_day(day, bans):
    later = sorted(d for d in bans if d > day)
    return later[0] if later else None


# -- the score ----------------------------------------------------------------------------


def test_every_measurement_day_agrees_with_nse(rows_by_day, bans, rules):
    """The whole result in one test: no scrip-day disagrees, on any of the seven days."""
    checked = 0
    for day in sorted(rows_by_day):
        nxt = next_ban_day(day, bans)
        assert nxt is not None, day
        got = forecast(day, rows_by_day, bans, rules)
        want = bans[nxt] & set(rows_by_day[day])
        assert got == set(want), (
            f"{day} -> {nxt}: forecast {sorted(got)} but NSE published {sorted(want)}"
        )
        checked += len(rows_by_day[day])
    assert checked == 51, f"expected 51 scrip-days in the fixture, got {checked}"


def test_all_seven_transitions_are_forecast_correctly(rows_by_day, bans, rules):
    """Three entries and four releases, each identified by date, symbol and direction."""
    expected = {
        (dt.date(2026, 10, 13), "KAYNES", "entry"),
        (dt.date(2026, 10, 14), "BANDHANBNK", "release"),
        (dt.date(2026, 10, 14), "LICHSGFIN", "release"),
        (dt.date(2026, 10, 15), "SAIL", "entry"),
        (dt.date(2026, 10, 28), "AMBUJACEM", "release"),
        (dt.date(2026, 10, 28), "KAYNES", "release"),
        (dt.date(2026, 10, 29), "KAYNES", "entry"),
    }

    seen = set()
    for day in sorted(rows_by_day):
        nxt = next_ban_day(day, bans)
        got = forecast(day, rows_by_day, bans, rules)
        for sym in set(rows_by_day[day]):
            was, will = sym in bans[day], sym in bans[nxt]
            if was == will:
                continue
            direction = "entry" if will else "release"
            seen.add((nxt, sym, direction))
            assert (sym in got) == will, f"{nxt} {sym} {direction} forecast wrongly"

    assert seen == expected, (
        f"missing {sorted(expected - seen)}, unexpected {sorted(seen - expected)}"
    )


def rounded(r: MwplRow) -> str:
    """Utilisation to four places, as text, the form `data/local_expected.json` records."""
    return f"{round(utilisation(r.futeq_oi, r.mwpl), 4):.4f}"


@pytest.mark.parametrize(
    "day,symbol",
    [
        (dt.date(2026, 10, 12), "KAYNES"),
        (dt.date(2026, 10, 13), "BANDHANBNK"),
        (dt.date(2026, 10, 13), "LICHSGFIN"),
        (dt.date(2026, 10, 14), "SAIL"),
        (dt.date(2026, 10, 27), "AMBUJACEM"),
        (dt.date(2026, 10, 27), "KAYNES"),
        (dt.date(2026, 10, 28), "KAYNES"),
    ],
)
def test_the_utilisation_behind_each_transition(rows_by_day, rules, expect, day, symbol):
    """Entries above 95%, releases at or below 80%, and nothing in between.

    Locking the measured value, not just the verdict: if a future change to the FutEq basis
    moved these, the verdict could stay right for the wrong reason. The values are in
    `data/local_expected.json` (#037 item 5).
    """
    r = rows_by_day[day][symbol]
    assert rounded(r) == expect(f"transitions.utilisation.{day}.{symbol}")
    u = utilisation(r.futeq_oi, r.mwpl)
    assert (rules.compare("single_stock.ban.entry_utilisation", u)
            or rules.compare("single_stock.ban.exit_utilisation", u)), f"{symbol} {day} in the band"


# -- both kinds of in-band row, on every day ----------------------------------------------


def test_every_day_has_a_banned_scrip_in_the_band_that_stays_banned(rows_by_day, bans, rules):
    """The exit threshold holding. Without this an engine could release everything."""
    for day in sorted(rows_by_day):
        nxt = next_ban_day(day, bans)
        held = [
            s for s, r in rows_by_day[day].items()
            if s in bans[day] and s in bans[nxt] and in_band(r, rules)
        ]
        assert held, f"{day} has no banned-and-held scrip in the band"
        got = forecast(day, rows_by_day, bans, rules)
        for s in held:
            assert s in got, f"{day}: {s} was banned and stayed banned, forecast says free"


def test_every_day_has_a_free_scrip_in_the_band_that_stays_free(rows_by_day, bans, rules):
    """The other half, and the one that matters more.

    Inside the band `is_in_ban()` returns yesterday's state, so an engine that simply answered
    "banned" for everything in the band would pass the test above and fail this one. Either
    half alone lets a lazy engine through.
    """
    for day in sorted(rows_by_day):
        nxt = next_ban_day(day, bans)
        free = [
            s for s, r in rows_by_day[day].items()
            if s not in bans[day] and s not in bans[nxt] and in_band(r, rules)
        ]
        assert free, f"{day} has no free-and-stayed-free scrip in the band"
        got = forecast(day, rows_by_day, bans, rules)
        for s in free:
            assert s not in got, f"{day}: {s} was free and stayed free, forecast says banned"


def in_band(row: MwplRow, rules) -> bool:
    """Above the exit threshold and at or below the entry one - where state decides."""
    u = utilisation(row.futeq_oi, row.mwpl)
    return not rules.compare("single_stock.ban.entry_utilisation", u) and not rules.compare(
        "single_stock.ban.exit_utilisation", u
    )


def test_the_tightest_pair_in_the_band_has_opposite_states(rows_by_day, bans, rules, expect):
    """12 Oct, same day, same file: the tightest pair in the window.

    SAIL was free and stayed free; AMBUJACEM was banned and stayed banned. Both in the band,
    close together, opposite answers. Their values are in `data/local_expected.json` (#037
    item 5).
    """
    day = dt.date(2026, 10, 12)
    sail = rows_by_day[day]["SAIL"]
    ambuja = rows_by_day[day]["AMBUJACEM"]

    assert rounded(sail) == expect(f"transitions.utilisation.{day}.SAIL")
    assert rounded(ambuja) == expect(f"transitions.utilisation.{day}.AMBUJACEM")
    assert in_band(sail, rules) and in_band(ambuja, rules)

    got = forecast(day, rows_by_day, bans, rules)
    assert "SAIL" not in got
    assert "AMBUJACEM" in got


def test_a_scrip_just_below_the_entry_line_stays_free(rows_by_day, bans, rules, expect):
    """13 Oct: SAIL, just below 95%, not banned. Any "high utilisation means banned" shortcut
    dies here."""
    day = dt.date(2026, 10, 13)
    r = rows_by_day[day]["SAIL"]
    assert rounded(r) == expect(f"transitions.utilisation.{day}.SAIL")
    assert in_band(r, rules)
    assert "SAIL" not in forecast(day, rows_by_day, bans, rules)


def test_a_scrip_just_above_the_exit_line_is_held(rows_by_day, bans, rules, expect):
    """26 Oct: KAYNES, just above the 80% release, stays banned."""
    day = dt.date(2026, 10, 26)
    r = rows_by_day[day]["KAYNES"]
    assert rounded(r) == expect(f"transitions.utilisation.{day}.KAYNES")
    assert in_band(r, rules)
    assert "KAYNES" in forecast(day, rows_by_day, bans, rules)


def test_the_quiet_control_is_never_banned(rows_by_day, bans, rules):
    for day in sorted(rows_by_day):
        if QUIET_CONTROL not in rows_by_day[day]:
            continue
        r = rows_by_day[day][QUIET_CONTROL]
        assert utilisation(r.futeq_oi, r.mwpl) < 0.80
        assert QUIET_CONTROL not in forecast(day, rows_by_day, bans, rules)


# -- the boundary row ---------------------------------------------------------------------


def test_sail_entered_by_a_hair_past_the_line(rows_by_day, rules, expect):
    """The row that earns para 5.2.6's "exceeds" and the strict `>` in the config.

    At the 14 Oct close SAIL's FutEq OI was a hair past 95% of its MWPL, and NSE banned it the
    next day. Had it closed a hair lower, "exceeds" says no ban and `>=` says ban, and this
    project would have been wrong. The shares past the line are in `data/local_expected.json`
    (#037 item 5).
    """
    day = dt.date(2026, 10, 14)
    r = rows_by_day[day]["SAIL"]
    entry = rules.value("single_stock.ban.entry_utilisation")

    past = r.futeq_oi - Decimal(str(entry)) * r.mwpl
    assert past > 0
    assert round(past) == expect(f"transitions.shares_past_entry.{day}.SAIL")

    assert utilisation(r.futeq_oi, r.mwpl) > entry
    assert is_in_ban(r.futeq_oi, r.mwpl, was_in_ban_yesterday=False, rules=rules) is True


# -- the flag is NSE's own T+1 declaration, and the chain above never reads it -------------


def test_the_no_fresh_positions_flag_is_a_next_day_declaration(rows_by_day, bans):
    """#012 decision 5, on the days where the two candidate dates differ.

    This is the finding that makes the chain above non-circular: the flag IS the answer, so a
    seed taken from it would predict the answer from itself.
    """
    discriminating = 0
    for day in sorted(rows_by_day):
        nxt = next_ban_day(day, bans)
        rows = rows_by_day[day]
        flagged = {s for s, r in rows.items() if r.no_fresh_positions}
        today = bans[day] & set(rows)
        tomorrow = bans[nxt] & set(rows)

        assert flagged == set(tomorrow), f"{day}: flag {sorted(flagged)} != {nxt} list {sorted(tomorrow)}"
        if set(today) != set(tomorrow):
            discriminating += 1

    assert discriminating >= 5, (
        f"only {discriminating} day(s) distinguish T from T+1; the finding needs several"
    )


# -- provenance ---------------------------------------------------------------------------


def test_the_ban_list_fixtures_match_their_recorded_checksums(fixtures):
    """A selected fixture without provenance is data with no origin.

    SOURCES.md records the sha256 of every input. The ban lists were copied byte-for-byte, so
    their recorded hash must still match - if one is edited by hand, this fails.
    """
    doc = (SOURCES_DIR / "SOURCES.md").read_text(encoding="utf-8")
    recorded = dict(re.findall(r"\| \`(fo_secban_\d+\.csv)\` \|[^|]*\|[^|]*\| \`([0-9a-f]{64})\` \|", doc))
    assert len(recorded) == 15, f"expected 15 ban lists in SOURCES.md, found {len(recorded)}"

    for name, digest in recorded.items():
        actual = hashlib.sha256((fixtures / name).read_bytes()).hexdigest()
        assert actual == digest, f"{name} does not match the hash in SOURCES.md"


def test_the_selected_rows_are_documented_as_selected():
    doc = (SOURCES_DIR / "SOURCES.md").read_text(encoding="utf-8")
    assert "rows selected" in doc
    assert "combineoi_rows.csv" in doc


# == SAIL's walk out of the ban, 2 to 6 Nov 2026 ===========================================
#
# A second window, in its own fixture directory so the first window's counts stay what they
# claim. One stock, five closes: held three times inside the band, released from just below the
# exit, then kept out inside the band at a HIGHER utilisation than one of the days it was held.
# Built by `scripts/build_nse_fixtures.py`; provenance in `fixtures/sail_release/SOURCES.md`.
#
# The next day comes from the calendar, not from "the next file in the folder": the 6 Nov close
# is answered by Sunday 8 Nov's list because the Muhurat session chains (#013 addendum).

SAIL_SOURCES = Path(__file__).parent / "fixtures" / "sail_release"   # provenance only


@pytest.fixture(scope="module")
def sail_rows(nse_built) -> dict[dt.date, MwplRow]:
    rows = read_rows(nse_built / "sail_release" / "combineoi_rows.csv")
    return {day: by_symbol["SAIL"] for day, by_symbol in rows.items()}


@pytest.fixture(scope="module")
def sail_bans(nse_built) -> dict[dt.date, frozenset[str]]:
    return read_bans(nse_built / "sail_release")


@pytest.fixture(scope="module")
def calendar():
    return load_calendar()


def sail_forecast(day, sail_rows, sail_bans, rules) -> bool:
    """Seed from that day's published list - never from the row's own T+1 flag."""
    r = sail_rows[day]
    return is_in_ban(r.futeq_oi, r.mwpl, was_in_ban_yesterday="SAIL" in sail_bans[day], rules=rules)


SAIL_WALK = [
    # close                 in ban that day  next session          next list has SAIL
    (dt.date(2026, 11, 2), True,  dt.date(2026, 11, 3), True),    # held
    (dt.date(2026, 11, 3), True,  dt.date(2026, 11, 4), True),    # held
    (dt.date(2026, 11, 4), True,  dt.date(2026, 11, 5), True),    # held, just above the exit
    (dt.date(2026, 11, 5), True,  dt.date(2026, 11, 6), False),   # released
    (dt.date(2026, 11, 6), False, dt.date(2026, 11, 8), False),   # stays out, in band
]


@pytest.mark.parametrize("day,was_banned,next_day,next_banned", SAIL_WALK,
                         ids=[d.strftime("%d%b") for d, *_ in SAIL_WALK])
def test_sail_each_close_is_forecast_as_nse_published(
        sail_rows, sail_bans, rules, calendar, expect, day, was_banned, next_day, next_banned):
    r = sail_rows[day]
    assert rounded(r) == expect(f"transitions.utilisation.{day}.SAIL")
    assert ("SAIL" in sail_bans[day]) is was_banned
    assert calendar.next_trading_day(day) == next_day
    assert ("SAIL" in sail_bans[next_day]) is next_banned, "the fixture's answer has changed"
    assert sail_forecast(day, sail_rows, sail_bans, rules) is next_banned


def test_sail_is_held_low_in_the_band_and_kept_out_higher_in_it(sail_rows, sail_bans, rules):
    """Both in-band cases on one stock in one week, and the higher one is the free one.

    Nothing about the 4 Nov and 6 Nov rows differs except yesterday's state. An engine with a
    single line anywhere from 80% to 95% gets exactly one of them wrong.
    """
    held, out = dt.date(2026, 11, 4), dt.date(2026, 11, 6)
    u_held = utilisation(sail_rows[held].futeq_oi, sail_rows[held].mwpl)
    u_out = utilisation(sail_rows[out].futeq_oi, sail_rows[out].mwpl)
    assert in_band(sail_rows[held], rules) and in_band(sail_rows[out], rules)
    assert u_out > u_held

    assert sail_forecast(held, sail_rows, sail_bans, rules) is True
    assert sail_forecast(out, sail_rows, sail_bans, rules) is False


def test_sail_has_exactly_one_transition_a_release_effective_6_nov(sail_rows, sail_bans, rules, calendar):
    seen = []
    for day in sorted(sail_rows):
        nxt = calendar.next_trading_day(day)
        was, will = "SAIL" in sail_bans[day], "SAIL" in sail_bans[nxt]
        if was != will:
            seen.append((nxt, "entry" if will else "release"))
            assert sail_forecast(day, sail_rows, sail_bans, rules) is will
    assert seen == [(dt.date(2026, 11, 6), "release")]


def test_the_sail_fixtures_match_their_sources_and_reading(nse_built):
    """Ban lists byte-exact against SOURCES.md; every SOURCES.md hash equals READING.md's."""
    doc = (SAIL_SOURCES / "SOURCES.md").read_text(encoding="utf-8")
    recorded = dict(re.findall(r"\| `((?:fo_secban|combineoi)_\d+\.(?:csv|zip))` \|[^|]*\|[^|]*\| `([0-9a-f]{64})` \|", doc))
    assert len(recorded) == 11, f"expected 6 ban lists and 5 combineoi in SOURCES.md, found {len(recorded)}"

    for name, digest in recorded.items():
        if name.startswith("fo_secban"):
            actual = hashlib.sha256((nse_built / "sail_release" / name).read_bytes()).hexdigest()
            assert actual == digest, f"{name} does not match the hash in SOURCES.md"

    reading = (Path(__file__).parents[1] / "docs" / "READING.md").read_text(encoding="utf-8")
    for name, digest in recorded.items():
        assert f"`{name}` |" in reading and digest in reading, f"{name}: READING.md disagrees"
