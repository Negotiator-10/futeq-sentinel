"""The circular watcher (Automation 7): a manual, daily control (#021 item 7, #031 and its
addendum).

Each trading evening I look at three circular pages by hand: NSE's, NSE Clearing's and SEBI's.
The check log records that I looked and the newest circular I saw on each. A relevant circular
is logged against the rules it affects, and its targets stay under review until it is resolved.
The report says, per source, whether any session went by without a check.

The record is three committed, append-only CSVs in `docs/circulars/` (#031 item 6, amended):
`checks.csv`, `logged.csv` and `resolved.csv`.

Authorship. The types, constants, loaders and CLI are Claude's plumbing. `staleness()` and
`review_state()` are Chintamani's (#027 item 5's split), written against
tests/test_circular_rules.py, which Claude wrote first.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from sentinel.calendar import ChainUnverifiedError, TradingCalendar, UnknownDateError

__all__ = [
    "Source", "StalenessStatus", "Staleness", "LoggedCircular", "ResolutionKind", "Resolution",
    "ReviewState", "NOT_IN_READING", "NEVER_LOGGED", "staleness", "review_state",
]


# ---------------------------------------------------------------- types

class Source(Enum):
    """The three circular pages a check looks at (#031 item 1)."""

    NSE = "nse"
    NSE_CLEARING = "nse_clearing"
    SEBI = "sebi"


class StalenessStatus(Enum):
    NOT_TRACKED = "not_tracked"   # D is before the log began, or it has not begun
    CURRENT = "current"           # fewer missed sessions than warn_after
    STALE = "stale"               # warn_after or more sessions missed


@dataclass(frozen=True)
class Staleness:
    """One source's staleness as of the report's day D.

    `last_covered` is the latest session covered by a check whose covered session is on or
    before D, or None when no check counts. `missed` is the number of sessions after it, up to
    and including D; with no check counting, the sessions from tracked_from to D inclusive.
    NOT_TRACKED is always (NOT_TRACKED, None, 0).
    """

    status: StalenessStatus
    last_covered: dt.date | None
    missed: int


@dataclass(frozen=True)
class LoggedCircular:
    """A relevant circular, logged at a check (#031 item 3). `number` is written exactly as
    docs/READING.md writes it (#031 addendum item 5). `targets` are rules.yaml dotted paths or
    one of calendar, expiries and file_formats; the loader checks them, not review_state()."""

    issuer: Source
    number: str
    circular_date: dt.date
    effective_date: dt.date | None    # None when the circular states none
    summary: str                      # one line, in my own words
    targets: tuple[str, ...]
    checked_at: dt.datetime           # the check it was logged at


class ResolutionKind(Enum):
    APPLIED = "applied"
    NO_CHANGE = "no_change"


@dataclass(frozen=True)
class Resolution:
    """How a logged circular was closed: applied, or no change with the reason (#031 item 3)."""

    number: str
    kind: ResolutionKind
    reason: str
    resolved_at: dt.datetime


@dataclass(frozen=True)
class ReviewState:
    """What the logged circulars do to the rules, at run time (#031 addendum item 3).

    `under_review`: every target of an open circular, sorted, each once.
    `open`: the circulars without an accepted resolution, in the order they were logged.
    `not_accepted`: each resolution refused, with its reason (one of the constants below), in
    the order the resolutions were written.
    """

    under_review: tuple[str, ...]
    open: tuple[LoggedCircular, ...]
    not_accepted: tuple[tuple[Resolution, str], ...]


#: Why a resolution is not accepted (#031 item 4).
NOT_IN_READING = "the circular's number is not in docs/READING.md"
NEVER_LOGGED = "no circular with this number is logged"


# ---------------------------------------------------------------- the two rules (Chintamani's)

def staleness(day: dt.date, checks: Iterable[dt.date], calendar: TradingCalendar,
              tracked_from: dt.date | None, warn_after: int) -> Staleness:
    """Chintamani's (#031 items 2 and 5). One source's staleness as of the report's day D.

    1. A check dated d covers the latest session on or before d; a special session (Muhurat)
       counts as a session. Time of day is not used.
    2. Only checks whose covered session is on or before D count, so a later check never
       erases a missed day.
    3. NOT_TRACKED when tracked_from is None or D is before it.
    4. `missed` counts the sessions after the last covered one, up to and including D; with
       no check counting, the sessions from tracked_from to D inclusive.
    5. STALE when missed >= warn_after, else CURRENT.
    6. Refuse (ValueError): warn_after below 1; a D with no session; a tracked_from with no
       session. A date outside the calendar raises the calendar's UnknownDateError: never
       guessed.

    `checks` may be any iterable, unordered, with repeats, and is read once.
    Walk with `calendar.has_session(d)`, not `previous_trading_day()`, which raises around an
    unverified special session: chaining is not the question here.
    """
    one_day = dt.timedelta(days=1)

    def covered_session(d: dt.date) -> dt.date:
        """The latest session on or before d. has_session raises on a date the calendar
        doesn't cover, so walking back never guesses."""
        while not calendar.has_session(d):
            d -= one_day
        return d

    def sessions_between(after: dt.date, up_to: dt.date) -> int:
        """Sessions strictly after `after`, up to and including `up_to`."""
        n, d = 0, after + one_day
        while d <= up_to:
            if calendar.has_session(d):
                n += 1
            d += one_day
        return n

    # Refusals first (rule 6). has_session raises UnknownDateError for a date outside.
    if warn_after < 1:
        raise ValueError(f"warn_after must be at least 1, not {warn_after}: zero would warn "
                         f"on every day, a current one included")
    if not calendar.has_session(day):
        raise ValueError(f"{day} has no session, so it has no report to judge")
    if tracked_from is not None and not calendar.has_session(tracked_from):
        raise ValueError(f"tracked_from {tracked_from} has no session; it must be the session "
                         f"the first check covers")

    # Rule 1, on every check: read the iterable once, and let an outside date raise.
    covered = {covered_session(d) for d in set(checks)}

    # Rule 3.
    if tracked_from is None or day < tracked_from:
        return Staleness(StalenessStatus.NOT_TRACKED, None, 0)

    # Rules 2 and 4. Count from whichever is later: the last covered session, or the day
    # before tracking began, so sessions before tracked_from are never counted as missed.
    counting = [c for c in covered if c <= day]
    last_covered = max(counting) if counting else None
    start = tracked_from - one_day
    if last_covered is not None and last_covered > start:
        start = last_covered
    missed = sessions_between(start, day)

    # Rule 5.
    status = StalenessStatus.STALE if missed >= warn_after else StalenessStatus.CURRENT
    return Staleness(status, last_covered, missed)


def review_state(circulars: Sequence[LoggedCircular], resolutions: Sequence[Resolution],
                 reading_text: str) -> ReviewState:
    """Chintamani's (#031 items 3 and 4). What the logged circulars do to the rules.

    1. A circular without an accepted resolution is open, and every target it names is under
       review. The rule stays in use; this only flags it.
    2. A resolution, APPLIED or NO_CHANGE, is accepted only when its number appears in
       `reading_text` (docs/READING.md) as a whole token: case-sensitive, and not part of a
       longer run of letters or digits ("2025/7" is not in "2025/79"). Otherwise it is not
       accepted, with NOT_IN_READING, and its circular stays open.
    3. A resolution whose number matches no logged circular is not accepted, with NEVER_LOGGED,
       whether or not the number is in `reading_text`: this is asked before rule 2.
    4. A resolution closes only its own circular; a target stays under review while any open
       circular names it.

    The loader has already checked each file's shape (one circular per number, the targets, a
    reason on NO_CHANGE), so this function does not re-check them.
    """
    def in_reading(number: str) -> bool:
        # Whole token: no letter or digit directly before or after. Punctuation, spaces,
        # brackets and backticks are fine; re.escape keeps "/" and "." literal.
        pattern = r"(?<![A-Za-z0-9])" + re.escape(number) + r"(?![A-Za-z0-9])"
        return re.search(pattern, reading_text) is not None

    logged = {c.number for c in circulars}
    closed: set[str] = set()
    not_accepted: list[tuple[Resolution, str]] = []

    for r in resolutions:                 # in the order they were written
        if r.number not in logged:        # rule 3, asked first
            not_accepted.append((r, NEVER_LOGGED))
        elif not in_reading(r.number):    # rule 2
            not_accepted.append((r, NOT_IN_READING))
        else:
            closed.add(r.number)          # rule 4: closes only its own circular

    open_circulars = tuple(c for c in circulars if c.number not in closed)   # logged order
    under_review = tuple(sorted({t for c in open_circulars for t in c.targets}))
    return ReviewState(under_review, open_circulars, tuple(not_accepted))


# ================================================================ plumbing (Claude's)
# The check log's three files, their loader, the CLI's writers, and what the run and the report
# take from them (#031 items 1, 5 and 6, and its addendum).

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CIRCULARS_DIR = REPO_ROOT / "docs" / "circulars"
DEFAULT_READING_PATH = REPO_ROOT / "docs" / "READING.md"

CHECKS_HEADER = ("checked_at", "source", "newest_seen", "result")
LOGGED_HEADER = ("checked_at", "issuer", "number", "circular_date", "effective_date", "targets",
                 "summary")
RESOLVED_HEADER = ("resolved_at", "number", "kind", "reason")
_FILES = (("checks.csv", CHECKS_HEADER), ("logged.csv", LOGGED_HEADER),
          ("resolved.csv", RESOLVED_HEADER))

#: Targets that are not rules.yaml paths (#031 item 3).
NON_RULE_TARGETS = ("calendar", "expiries", "file_formats")
#: What a run records as under review when the log cannot be read (#031 addendum item 4).
UNREADABLE = "circular_log_unreadable"
NOTHING_RELEVANT = "nothing relevant"
_SOURCE_NAMES = {Source.NSE: "NSE", Source.NSE_CLEARING: "NSE Clearing", Source.SEBI: "SEBI"}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_LOGGED_N = re.compile(r"([1-9][0-9]*) logged")

__all__ += [
    "IST", "DEFAULT_CIRCULARS_DIR", "DEFAULT_READING_PATH", "CHECKS_HEADER", "LOGGED_HEADER",
    "RESOLVED_HEADER", "NON_RULE_TARGETS", "UNREADABLE", "CircularLogError", "Check",
    "CircularLog", "NewCircular", "load_circular_log", "record_check", "record_resolution",
    "under_review_now", "header_lines", "review_lines", "main",
]


class CircularLogError(Exception):
    """The check log is missing, malformed, or contradicts itself."""


@dataclass(frozen=True)
class Check:
    """One source looked at in one check (#031 item 1). `logged` is how many circulars were
    logged from it at this check; 0 means "nothing relevant"."""

    checked_at: dt.datetime
    source: Source
    newest_seen: str
    logged: int

    @property
    def day(self) -> dt.date:
        """The check's date in India, which is the date staleness() is given."""
        return self.checked_at.astimezone(IST).date()


@dataclass(frozen=True)
class CircularLog:
    checks: tuple[Check, ...]
    circulars: tuple[LoggedCircular, ...]
    resolutions: tuple[Resolution, ...]

    def check_dates(self, source: Source) -> tuple[dt.date, ...]:
        return tuple(c.day for c in self.checks if c.source is source)


@dataclass(frozen=True)
class NewCircular:
    """A circular to log with a check, before it has the check's time."""

    issuer: Source
    number: str
    circular_date: dt.date
    effective_date: dt.date | None
    targets: tuple[str, ...]
    summary: str


# ---------------------------------------------------------------- reading

def _read_rows(folder: Path) -> dict[str, list[tuple[int, list[str]]]]:
    out: dict[str, list[tuple[int, list[str]]]] = {}
    for name, header in _FILES:
        path = folder / name
        if not path.exists():
            raise CircularLogError(f"{path}: missing. The check log is three files; "
                                   f"{name} must exist, with its header, even when empty.")
        with path.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        if not rows or tuple(rows[0]) != header:
            raise CircularLogError(f"{path}: the header must be exactly {','.join(header)}")
        body = []
        for line_no, row in enumerate(rows[1:], start=2):
            if not row:
                continue
            if len(row) != len(header):
                raise CircularLogError(f"{path} line {line_no}: {len(row)} fields, expected "
                                       f"{len(header)}. A row that does not match the header is "
                                       f"a broken file.")
            body.append((line_no, row))
        out[name] = body
    return out


def _time(text: str, field: str, where: str) -> dt.datetime:
    try:
        t = dt.datetime.fromisoformat(text.strip())
    except ValueError:
        raise CircularLogError(f"{where}: {field} {text!r} is not an ISO time") from None
    if t.utcoffset() != dt.timedelta(hours=5, minutes=30):
        raise CircularLogError(f"{where}: {field} {text!r} must carry +05:30 (India), so its "
                               f"date is the date in India")
    return t


def _date(text: str, field: str, where: str) -> dt.date:
    if not _DATE.fullmatch(text.strip()):
        raise CircularLogError(f"{where}: {field} {text!r} is not a date (YYYY-MM-DD)")
    try:
        return dt.date.fromisoformat(text.strip())
    except ValueError:
        raise CircularLogError(f"{where}: {field} {text!r} is not a date (YYYY-MM-DD)") from None


def _source(text: str, field: str, where: str) -> Source:
    try:
        return Source(text.strip())
    except ValueError:
        raise CircularLogError(f"{where}: {field} {text!r} is not one of "
                               f"{', '.join(s.value for s in Source)}") from None


def _in_order(times: list[tuple[dt.datetime, str]]) -> None:
    for (before, _), (after, where) in zip(times, times[1:]):
        if after < before:
            raise CircularLogError(f"{where}: out of time order; the log is append-only")


def _parse(rows, rule_paths: Iterable[str], now: dt.datetime) -> CircularLog:
    allowed = set(rule_paths) | set(NON_RULE_TARGETS)

    # checks.csv
    checks: list[Check] = []
    said: dict[tuple[dt.datetime, Source], tuple[int, str, str]] = {}
    times = []
    for line_no, (at, src, newest, result) in rows["checks.csv"]:
        where = f"checks.csv line {line_no}"
        t = _time(at, "checked_at", where)
        if t > now:
            raise CircularLogError(f"{where}: checked_at {at} is in the future; a check is "
                                   f"stamped when it is made")
        source = _source(src, "source", where)
        if not newest.strip():
            raise CircularLogError(f"{where}: newest_seen is empty; name the newest circular "
                                   f"on the page, so the check is evidence")
        if result == NOTHING_RELEVANT:
            n = 0
        elif (m := _LOGGED_N.fullmatch(result)):
            n = int(m.group(1))
        else:
            raise CircularLogError(f"{where}: result {result!r} must be "
                                   f"'{NOTHING_RELEVANT}' or 'N logged' with N at least 1")
        if (t, source) in said:
            raise CircularLogError(f"{where}: the check at {at} looks at {source.value} twice")
        said[(t, source)] = (n, result, where)
        times.append((t, where))
        checks.append(Check(t, source, newest.strip(), n))
    _in_order(times)

    # logged.csv
    circulars: list[LoggedCircular] = []
    seen_numbers: set[str] = set()
    check_times = {t for t, _ in said}
    times = []
    for line_no, (at, iss, number, cdate, edate, targets_text, summary) in rows["logged.csv"]:
        where = f"logged.csv line {line_no}"
        t = _time(at, "checked_at", where)
        issuer = _source(iss, "issuer", where)
        if t not in check_times:
            raise CircularLogError(f"{where}: logged at {at}, but there is no check at that time")
        if (t, issuer) not in said:
            raise CircularLogError(f"{where}: logged against the check at {at}, which did not "
                                   f"look at {issuer.value}")
        number = number.strip()
        if not number:
            raise CircularLogError(f"{where}: number is empty")
        if any(ch.isspace() for ch in number):
            raise CircularLogError(f"{where}: number {number!r} holds a space; write it as "
                                   f"docs/READING.md writes it")
        if number in seen_numbers:
            raise CircularLogError(f"{where}: number {number} is logged twice")
        seen_numbers.add(number)
        circular_date = _date(cdate, "circular_date", where)
        if circular_date > t.date():
            raise CircularLogError(f"{where}: circular_date {circular_date} is after the check it "
                                   f"was logged at ({t.date()})")
        effective = None if not edate.strip() else _date(edate, "effective_date", where)
        targets = [x.strip() for x in targets_text.split(";")] if targets_text.strip() else []
        if not targets or any(not x for x in targets):
            raise CircularLogError(f"{where}: no target, or an empty one; name the rules.yaml "
                                   f"paths or {', '.join(NON_RULE_TARGETS)} it affects")
        for x in targets:
            if x not in allowed:
                raise CircularLogError(f"{where}: target {x!r} is neither a rules.yaml path nor "
                                       f"one of {', '.join(NON_RULE_TARGETS)}")
        if len(set(targets)) != len(targets):
            raise CircularLogError(f"{where}: names a target twice")
        if not summary.strip():
            raise CircularLogError(f"{where}: summary is empty")
        times.append((t, where))
        circulars.append(LoggedCircular(issuer=issuer, number=number, circular_date=circular_date,
                                        effective_date=effective, summary=summary.strip(),
                                        targets=tuple(targets), checked_at=t))
    _in_order(times)

    for (t, source), (n, result, where) in said.items():
        have = sum(1 for c in circulars if c.checked_at == t and c.issuer is source)
        if have != n:
            raise CircularLogError(f"{where}: says '{result}' for {source.value}, but logged.csv "
                                   f"has {have} circular(s) from it at that check")

    # resolved.csv
    resolutions: list[Resolution] = []
    times = []
    for line_no, (at, number, kind_text, reason) in rows["resolved.csv"]:
        where = f"resolved.csv line {line_no}"
        t = _time(at, "resolved_at", where)
        if t > now:
            raise CircularLogError(f"{where}: resolved_at {at} is in the future")
        if not number.strip():
            raise CircularLogError(f"{where}: number is empty")
        try:
            kind = ResolutionKind(kind_text.strip())
        except ValueError:
            raise CircularLogError(f"{where}: kind {kind_text!r} must be applied or "
                                   f"no_change") from None
        if kind is ResolutionKind.NO_CHANGE and not reason.strip():
            raise CircularLogError(f"{where}: a no_change needs its reason (#031 item 3)")
        times.append((t, where))
        resolutions.append(Resolution(number.strip(), kind, reason.strip(), t))
    _in_order(times)

    return CircularLog(tuple(checks), tuple(circulars), tuple(resolutions))


def _now(now: dt.datetime | None) -> dt.datetime:
    return (dt.datetime.now(IST) if now is None else now).astimezone(IST)


def load_circular_log(directory: str | Path | None = None, *, rule_paths: Iterable[str],
                      now: dt.datetime | None = None) -> CircularLog:
    """Read and check the three files. Raises CircularLogError on anything broken."""
    folder = Path(DEFAULT_CIRCULARS_DIR if directory is None else directory)
    return _parse(_read_rows(folder), rule_paths, _now(now))


# ---------------------------------------------------------------- appending (the CLI's writers)

def _append(folder: Path, new: Mapping[str, list[list[str]]], rule_paths, now) -> None:
    """Check the log as it would be with the new rows, then append them. Nothing is written
    unless the whole result loads."""
    rows = _read_rows(folder)
    combined = {name: rows[name] + [(0, r) for r in new.get(name, [])] for name, _ in _FILES}
    try:
        _parse(combined, rule_paths, now)
    except CircularLogError as err:
        raise CircularLogError(str(err).replace(" line 0", " (the new row)")) from None
    for name, _ in _FILES:
        if new.get(name):
            with (folder / name).open("a", newline="", encoding="utf-8") as fh:
                csv.writer(fh, lineterminator="\n").writerows(new[name])


def record_check(directory: str | Path | None, sources: Mapping[Source, str],
                 circulars: Sequence[NewCircular], *, rule_paths: Iterable[str],
                 now: dt.datetime | None = None) -> dt.datetime:
    """Append one check, stamped now (no backdating, #031 item 1), with the circulars logged
    at it. Returns the stamp."""
    folder = Path(DEFAULT_CIRCULARS_DIR if directory is None else directory)
    if not sources:
        raise CircularLogError("a check needs at least one source looked at")
    stamp = _now(now).replace(microsecond=0)
    at = stamp.isoformat()
    check_rows = []
    for source in Source:
        if source in sources:
            n = sum(1 for c in circulars if c.issuer is source)
            check_rows.append([at, source.value, sources[source],
                               NOTHING_RELEVANT if n == 0 else f"{n} logged"])
    logged_rows = [[at, c.issuer.value, c.number, c.circular_date.isoformat(),
                    "" if c.effective_date is None else c.effective_date.isoformat(),
                    ";".join(c.targets), c.summary] for c in circulars]
    _append(folder, {"checks.csv": check_rows, "logged.csv": logged_rows}, rule_paths, stamp)
    return stamp


def record_resolution(directory: str | Path | None, number: str, kind: ResolutionKind,
                      reason: str, *, rule_paths: Iterable[str],
                      now: dt.datetime | None = None) -> dt.datetime:
    """Append one resolution, stamped now. Whether it is accepted is review_state()'s question."""
    folder = Path(DEFAULT_CIRCULARS_DIR if directory is None else directory)
    stamp = _now(now).replace(microsecond=0)
    _append(folder, {"resolved.csv": [[stamp.isoformat(), number, kind.value, reason]]},
            rule_paths, stamp)
    return stamp


# ---------------------------------------------------------------- the run and the report

def under_review_now(directory: str | Path | None, reading_path: str | Path | None,
                     rule_paths: Iterable[str], *, now: dt.datetime | None = None) -> tuple[str, ...]:
    """What a run records as under review (#031 addendum item 3). Never raises for a broken
    log: it returns (UNREADABLE,), because an empty tuple would say "nothing" (item 4)."""
    rule_paths = tuple(rule_paths)
    try:
        log = load_circular_log(directory, rule_paths=rule_paths, now=now)
        text = Path(DEFAULT_READING_PATH if reading_path is None else reading_path).read_text(
            encoding="utf-8")
    except (CircularLogError, OSError, UnicodeDecodeError):
        return (UNREADABLE,)
    return review_state(log.circulars, log.resolutions, text).under_review


def _plural(n: int) -> str:
    return f"{n} session{'' if n == 1 else 's'} missed"


def header_lines(day: dt.date, calendar: TradingCalendar, directory: str | Path | None, *,
                 rule_paths: Iterable[str], tracked_from: dt.date | None, warn_after: int,
                 now: dt.datetime | None = None) -> list[str]:
    """The report header's circulars lines for D (#031 item 5, addendum item 2): always at
    least one line, so a missing line never reads as "fine"."""
    if tracked_from is None:
        return ["Circulars: not tracked (circulars.tracked_from in config/monitors.yaml is not set)."]
    if day < tracked_from:
        return [f"Circulars: not tracked for this date (the check log begins on {tracked_from})."]
    try:
        log = load_circular_log(directory, rule_paths=rule_paths, now=now)
    except CircularLogError as err:
        return [f"**Circular check log unreadable:** {err}"]
    try:
        judged = {s: staleness(day, log.check_dates(s), calendar, tracked_from, warn_after)
                  for s in Source}
    except (ValueError, UnknownDateError, ChainUnverifiedError) as err:
        return [f"Circulars: not judged for {day} ({err})."]
    current = [_SOURCE_NAMES[s] for s, st in judged.items()
               if st.status is StalenessStatus.CURRENT and st.missed == 0]
    out = [f"Circulars: checked for this session ({', '.join(current)})."] if current else []
    for s, st in judged.items():
        if st.status is StalenessStatus.CURRENT and st.missed == 0:
            continue
        since = (f"since {st.last_covered}" if st.last_covered is not None
                 else f"since tracking began on {tracked_from}")
        if st.status is StalenessStatus.STALE:
            out.append(f"**{_SOURCE_NAMES[s]} circulars not checked {since}** ({_plural(st.missed)}).")
        else:
            out.append(f"{_SOURCE_NAMES[s]} circulars not checked {since} ({_plural(st.missed)}, "
                       f"below the warning threshold of {warn_after}).")
    return out


def review_lines(under_review: Sequence[str], directory: str | Path | None,
                 rule_paths: Iterable[str], *, now: dt.datetime | None = None) -> list[str]:
    """The header's line for what the run recorded as under review, with each target's
    circular and effective date where the log still names it."""
    if not under_review:
        return ["Under review in this run: nothing."]
    if UNREADABLE in under_review:
        return ["**Under review in this run: unknown**, the circular check log was unreadable "
                "when the run started."]
    try:
        log = load_circular_log(directory, rule_paths=rule_paths, now=now)
        resolved = {r.number for r in log.resolutions}
        circs = [c for c in log.circulars if c.number not in resolved]
    except CircularLogError:
        circs = []
    parts = []
    for target in under_review:
        naming = [f"{c.number}, " + (f"effective {c.effective_date}" if c.effective_date
                                     else "no effective date stated")
                  for c in circs if target in c.targets]
        parts.append(f"`{target}`" + (f" ({'; '.join(naming)})" if naming else ""))
    return ["**Under review in this run:** " + "; ".join(parts) + "."]


# ---------------------------------------------------------------- the CLI

_FROM_CONFIG = object()


def _first_covered(log: CircularLog, calendar: TradingCalendar) -> dt.date | None:
    if not log.checks:
        return None
    d = log.checks[0].day
    while not calendar.has_session(d):
        d -= dt.timedelta(days=1)
    return d


def main(argv: Sequence[str], *, directory: str | Path | None = None,
         now: dt.datetime | None = None, tracked_from: Any = _FROM_CONFIG,
         reading: str | Path | None = None, calendar: TradingCalendar | None = None) -> int:
    """python -m sentinel.circulars check | resolve | status. 0 done, 1 usage, 2 refused."""
    parser = argparse.ArgumentParser(prog="python -m sentinel.circulars")
    sub = parser.add_subparsers(dest="command", required=True)
    chk = sub.add_parser("check", help="record tonight's check, stamped now")
    for flag in ("--nse", "--nse-clearing", "--sebi"):
        chk.add_argument(flag, metavar="NEWEST", help="the newest circular number on the page")
    chk.add_argument("--circular", nargs=6, action="append", default=[],
                     metavar=("ISSUER", "NUMBER", "DATE", "EFFECTIVE", "TARGETS", "SUMMARY"),
                     help="log a relevant circular; EFFECTIVE '-' for none; TARGETS ';'-separated")
    res = sub.add_parser("resolve", help="close a logged circular")
    res.add_argument("number")
    res.add_argument("kind", choices=[k.value for k in ResolutionKind])
    res.add_argument("--reason", default="")
    st = sub.add_parser("status", help="each source's staleness and what is under review")
    st.add_argument("day", nargs="?")
    try:
        args = parser.parse_args(list(argv))
    except SystemExit:
        return 1

    from sentinel.calendar import load_calendar
    from sentinel.monitor_config import load_monitor_config
    from sentinel.rules import load_rules

    rule_paths = tuple(load_rules(warn=False))
    try:
        if args.command == "check":
            sources = {s: v for s, v in ((Source.NSE, args.nse),
                                         (Source.NSE_CLEARING, args.nse_clearing),
                                         (Source.SEBI, args.sebi)) if v is not None}
            new = []
            for issuer, number, cdate, edate, targets, summary in args.circular:
                new.append(NewCircular(
                    _source(issuer, "ISSUER", "--circular"), number,
                    _date(cdate, "DATE", "--circular"),
                    None if edate.strip() == "-" else _date(edate, "EFFECTIVE", "--circular"),
                    tuple(t.strip() for t in targets.split(";")), summary))
            stamp = record_check(directory, sources, new, rule_paths=rule_paths, now=now)
            print(f"Recorded the check at {stamp.isoformat()}: "
                  f"{', '.join(_SOURCE_NAMES[s] for s in Source if s in sources)}; "
                  f"{len(new)} circular(s) logged.")
        elif args.command == "resolve":
            stamp = record_resolution(directory, args.number, ResolutionKind(args.kind),
                                      args.reason, rule_paths=rule_paths, now=now)
            print(f"Recorded {args.kind} for {args.number} at {stamp.isoformat()}.")
        else:
            cal = calendar or load_calendar()
            cfg = load_monitor_config()
            start = (cfg.value("circulars.tracked_from") if tracked_from is _FROM_CONFIG
                     else tracked_from)
            day = dt.date.fromisoformat(args.day) if args.day else _now(now).date()
            for line in header_lines(day, cal, directory, rule_paths=rule_paths,
                                     tracked_from=start,
                                     warn_after=cfg.value("circulars.warn_after_sessions"),
                                     now=now):
                print(line)
            under = under_review_now(directory, reading, rule_paths, now=now)
            for line in review_lines(under, directory, rule_paths, now=now):
                print(line)
            try:
                log = load_circular_log(directory, rule_paths=rule_paths, now=now)
                text = Path(DEFAULT_READING_PATH if reading is None else reading).read_text(
                    encoding="utf-8")
            except (CircularLogError, OSError, UnicodeDecodeError):
                return 0
            for r, why in review_state(log.circulars, log.resolutions, text).not_accepted:
                print(f"Resolution of {r.number} ({r.kind.value}, {r.resolved_at}) not "
                      f"accepted: {why}.")
            first = _first_covered(log, cal)
            if start is None and first is not None:
                print(f"Reminder: set circulars.tracked_from in config/monitors.yaml to {first}, "
                      f"the session the first check covers.")
    except CircularLogError as err:
        print(f"REFUSED: {err}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
