"""What the data-quality monitors stage reads (#030). Claude's plumbing.

* `load_expiries()`: the monthly expiry days, from `config/expiries.csv`. Read, never computed:
  #014 item 4 forbids computing an expiry date ("last Tuesday" is wrong twice in three months),
  so each date carries its source, and a day outside the file's coverage is refused.
* `is_reset_day()`: the first session of a month in rules.yaml's `reset_calendar`.
* `read_session()`: one `combineoi` file as a `Session`, with the day's two flags.
* `seen_before()`: every ISIN and symbol in the `combineoi` files dated before D (#030 item 2).
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

from sentinel.monitor_types import Session
from sentinel.parsers import parse_mwpl_file

__all__ = ["COMBINEOI_REFUSED", "PREVIOUS_UNSETTLED", "PREVIOUS_MISSING", "PREVIOUS_UNREADABLE",
           "PREVIOUS_REFUSED", "EXPIRY_NOT_COVERED", "HISTORY_UNREADABLE",
           "DEFAULT_EXPIRIES_PATH", "ExpiryCalendar", "ExpiryCalendarError", "load_expiries",
           "is_reset_day", "read_session", "seen_before"]

DEFAULT_EXPIRIES_PATH = Path(__file__).resolve().parents[2] / "config" / "expiries.csv"

# The run's and the stage's reasons (#030), as text in one place: tests assert them as these
# constants, so a reason is changed here and nowhere else.
COMBINEOI_REFUSED = "combineoi refused by the data-quality monitors"
PREVIOUS_UNSETTLED = "the previous session is not settled by the calendar"
PREVIOUS_MISSING = "inputs missing: combineoi for the previous session"
PREVIOUS_UNREADABLE = "the previous session's combineoi is unreadable"
PREVIOUS_REFUSED = "the previous session's combineoi was refused by the data-quality monitors"
EXPIRY_NOT_COVERED = "the expiry calendar does not cover the sessions compared"
# Refusal has no detail field (#027 item 6 (b)), so the file is not named here.
HISTORY_UNREADABLE = "an earlier combineoi is unreadable"
_COMBINEOI = re.compile(r"^combineoi_(\d{2})(\d{2})(\d{4})\.zip$")


class ExpiryCalendarError(Exception):
    """`config/expiries.csv` is missing or malformed, or a day lies outside its coverage."""


@dataclass(frozen=True)
class ExpiryCalendar:
    covered_from: dt.date
    covered_to: dt.date
    expiries: frozenset[dt.date]
    path: Path

    def is_expiry(self, day: dt.date) -> bool:
        """Whether `day` is a monthly expiry day. Refuses a day outside the coverage."""
        if not self.covered_from <= day <= self.covered_to:
            raise ExpiryCalendarError(
                f"{day} is outside the expiry calendar ({self.covered_from} to "
                f"{self.covered_to}, {self.path.name}). Add the month's expiry from the "
                f"contracts' own expiry field; do not compute it (#014 item 4).")
        return day in self.expiries


def load_expiries(path: str | Path | None = None) -> ExpiryCalendar:
    path = Path(DEFAULT_EXPIRIES_PATH if path is None else path)
    if not path.exists():
        raise ExpiryCalendarError(f"{path}: no expiry calendar. The monitors read expiry days "
                                  f"from it rather than computing them (#014 item 4).")
    coverage: dict[str, dt.date] = {}
    expiries: set[dt.date] = set()
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != ["date", "kind", "source"]:
            raise ExpiryCalendarError(f"{path}: header must be date,kind,source")
        for lineno, rec in enumerate(reader, start=2):
            where = f"{path} line {lineno}"
            kind, date, source = rec["kind"], rec["date"], (rec["source"] or "").strip()
            if kind == "coverage":
                if date not in ("covered_from", "covered_to") or date in coverage:
                    raise ExpiryCalendarError(f"{where}: coverage rows are covered_from and "
                                              f"covered_to, once each")
                coverage[date] = _iso(source, where)
            elif kind == "monthly_expiry":
                day = _iso(date, where)
                if not source:
                    raise ExpiryCalendarError(f"{where}: {day} has no source")
                if day in expiries:
                    raise ExpiryCalendarError(f"{where}: {day} is listed twice")
                expiries.add(day)
            else:
                raise ExpiryCalendarError(f"{where}: unknown kind {kind!r}")
    for key in ("covered_from", "covered_to"):
        if key not in coverage:
            raise ExpiryCalendarError(f"{path}: no {key} row, so its coverage is unknown")
    lo, hi = coverage["covered_from"], coverage["covered_to"]
    outside = sorted(d for d in expiries if not lo <= d <= hi)
    if outside:
        raise ExpiryCalendarError(f"{path}: expiries outside the coverage {lo} to {hi}: {outside}")
    return ExpiryCalendar(lo, hi, frozenset(expiries), path)


def _iso(text: str, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text.strip())
    except (ValueError, AttributeError) as exc:
        raise ExpiryCalendarError(f"{where}: {text!r} is not an ISO date") from exc


def is_reset_day(calendar, rules, day: dt.date) -> bool:
    """The first session of a month listed in `single_stock.mwpl.reset_calendar`.

    Raises the calendar's own error when D's previous session is not settled."""
    if day.month not in rules.value("single_stock.mwpl.reset_calendar"):
        return False
    prev = calendar.previous_trading_day(day)
    return (prev.year, prev.month) != (day.year, day.month)


def read_session(path: Path, day: dt.date, calendar, rules, expiries: ExpiryCalendar) -> Session:
    """`combineoi` for `day` as a Session. The parser's own refusals (ValueError) pass through,
    and so does a file dated another day."""
    rows = parse_mwpl_file(path)
    dates = {r.trade_date for r in rows}
    if dates != {day}:
        raise ValueError(f"{path.name}: dated {sorted(dates)}, expected {day}")
    return Session(day, {r.isin: r for r in rows}, is_expiry=expiries.is_expiry(day),
                   is_reset=is_reset_day(calendar, rules, day))


def seen_before(data: Path, day: dt.date) -> tuple[frozenset[str], frozenset[str]]:
    """Every ISIN and symbol in the `combineoi_<ddmmyyyy>.zip` files in `data` dated before
    `day`. A broken file raises: skipping it would make every stock it held look new."""
    isins: set[str] = set()
    symbols: set[str] = set()
    for p in sorted(Path(data).iterdir()):
        m = _COMBINEOI.match(p.name)
        if not m or dt.date(int(m[3]), int(m[2]), int(m[1])) >= day:
            continue
        for r in parse_mwpl_file(p):
            isins.add(r.isin)
            symbols.add(r.symbol)
    return frozenset(isins), frozenset(symbols)
