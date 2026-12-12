"""Types for the data-quality monitors (DECISIONS.md #029). Claude's plumbing.

The monitor conditions themselves are in `monitors.py` and are Chintamani's. This module only
says what they read (`Session`, `MonitorInputs`) and what they return (`Finding`).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Mapping

from sentinel.parsers import MwplRow

__all__ = ["Level", "Monitor", "Finding", "Session", "MonitorInputs"]


class Level(Enum):
    """What a finding asks for, weakest first (#029's principle: refuse only a broken file)."""

    NOTICE = "notice"   # recorded for a person to read; nothing waits on it
    ALERT = "alert"     # a person should look today; the stock is still forecast on NSE's figure
    REFUSE = "refuse"   # the file is clearly broken and is not used


class Monitor(Enum):
    """One per #029 item; the value is the item number."""

    FUTEQ_JUMP = 2
    SPIKE_REVERT = 3
    ROW_COUNT = 4
    RESET_MWPL = 5
    MWPL_OTHER_DAY = 6
    FO_LIST = 7
    IMPOSSIBLE_VALUE = 8


@dataclass(frozen=True)
class Finding:
    """One monitor's verdict on one stock, or on the file when `isin` is None."""

    monitor: Monitor
    level: Level
    isin: str | None
    symbol: str | None
    reason: str
    #: The signed utilisation points, for items 2 and 3; None elsewhere.
    points: Decimal | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.monitor, Monitor) or not isinstance(self.level, Level):
            raise TypeError("monitor and level must be Monitor and Level members")
        if not self.reason or not self.reason.strip():
            raise ValueError(f"{self.monitor.name}: a finding needs a reason a person can read")
        if self.points is not None and not isinstance(self.points, Decimal):
            raise TypeError(f"{self.monitor.name}: points must be a Decimal, not "
                            f"{type(self.points).__name__}")
        if self.level is Level.REFUSE and self.isin is not None:
            raise ValueError("REFUSE is for a broken file, so it names no stock")


@dataclass(frozen=True)
class Session:
    """One session's `combineoi`, keyed by ISIN, with what the calendar says about the day."""

    date: dt.date
    rows: Mapping[str, MwplRow]
    #: A monthly expiry day: combineoi already excludes the contracts expiring today.
    is_expiry: bool
    #: The first session of a reset month (rules.yaml's reset_calendar).
    is_reset: bool

    def __post_init__(self) -> None:
        for isin, row in self.rows.items():
            if row.isin != isin or row.trade_date != self.date:
                raise ValueError(f"{self.date}: row {row.symbol} is keyed or dated wrongly "
                                 f"({isin!r}, {row.trade_date})")


@dataclass(frozen=True)
class MonitorInputs:
    """Today and the sessions before it, newest first, and every ISIN and symbol seen earlier.

    `sessions[0]` is today, `sessions[1]` the previous session, and so on. Most monitors read
    only the last two; item 3 reads three, and item 7's zero-sessions rule reads
    `zero_sessions_before_exit + 1` (a stock with fewer sessions behind it has not had them at
    zero). `seen_isins`
    and `seen_symbols` cover every session before today in the store's history, not only the
    ones in `sessions`, so item 7 can tell a new stock from a return.
    """

    sessions: tuple[Session, ...]
    seen_isins: frozenset[str]
    seen_symbols: frozenset[str]

    def __post_init__(self) -> None:
        if len(self.sessions) < 2:
            raise ValueError("the monitors compare today with the previous session; "
                             "give at least two sessions")
        dates = [s.date for s in self.sessions]
        if any(a <= b for a, b in zip(dates, dates[1:])):
            raise ValueError(f"sessions must be newest first, one per date: {dates}")
        earlier_isins = {i for s in self.sessions[1:] for i in s.rows}
        earlier_symbols = {r.symbol for s in self.sessions[1:] for r in s.rows.values()}
        if not earlier_isins <= self.seen_isins or not earlier_symbols <= self.seen_symbols:
            raise ValueError("seen_isins and seen_symbols must include every earlier session given")

    @property
    def today(self) -> Session:
        return self.sessions[0]

    @property
    def yesterday(self) -> Session:
        return self.sessions[1]
