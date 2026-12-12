"""The pipeline runner: one command that runs trading day D end to end.

Follows DECISIONS #019:
  - Whole-run refusal when D is a holiday, unknown, or a special session that
    is excluded or unverified; when combineoi_D is missing; or when a banned
    symbol can't be resolved to an ISIN (matching ingest, #011 Q2). The reason
    goes in the run log; no day transaction opens.
  - Every other gap refuses only the consumers that need it:
      missing fo_secban_D     -> official state, D-1's score, in-band
                                 forecasts, row 6
      next day unverified     -> the forecast stage
      previous day unverified,
      or missing book/factors -> row 6
  - Results are computed in memory, then written in one day_transaction.
    A crash rolls the day back; the run log records FAILED.
  - Another run holding the lock is a refusal, not a crash (#019 decision 6).
  - No retries: there is no downloader (#010, #019 item 12).

Usage:  python -m sentinel.runner 2026-11-04
Exit codes: 0 COMPLETED, 2 REFUSED, 1 FAILED.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import subprocess
import sys
import zipfile
import zlib
from collections import Counter
from decimal import Decimal
from dataclasses import dataclass, field
from pathlib import Path

from sentinel.book import (
    DEFAULT_BOOK_CONFIG_PATH, BookError, NoPriorDay, load_book_start, load_books,
    load_delta_factors,
)
from sentinel.circulars import DEFAULT_CIRCULARS_DIR, DEFAULT_READING_PATH, under_review_now
from sentinel.calendar import (
    ChainUnverifiedError, DayKind, UnknownDateError, load_calendar,
)
from sentinel.engine import (
    NO_MWPL_REASON, EntityLimitResult, ReductionCheck, check_ban_period_reduction,
    check_entity_limit, is_in_ban, reconcile,
)
from sentinel.delta_types import NotComputable
from sentinel.entities import ReferenceDataError, load_reference
from sentinel.futeq import score_stock_day, side_sums
from sentinel.futeq_join import rounding_allowance, stock_contracts
from sentinel.futeq_result import (
    BHAVCOPY, BHAVCOPY_UNREADABLE, CONTRACT_DELTA, DELTA_UNREADABLE, DIFFERENT_DAYS,
    NOT_IN_BHAVCOPY, NOT_IN_COMBINEOI, FutEqCheck, FutEqNotComputed, FutEqResult,
    inputs_missing,
)
from sentinel.monitor_config import DEFAULT_MONITOR_CONFIG_PATH, MonitorConfig, load_monitor_config
from sentinel.monitor_inputs import (
    COMBINEOI_REFUSED, DEFAULT_EXPIRIES_PATH, EXPIRY_NOT_COVERED, HISTORY_UNREADABLE,
    PREVIOUS_MISSING, PREVIOUS_REFUSED, PREVIOUS_UNREADABLE, PREVIOUS_UNSETTLED,
    ExpiryCalendar, ExpiryCalendarError, load_expiries, read_session, seen_before,
)
from sentinel.monitor_types import Finding, Level, MonitorInputs
from sentinel.monitors import (
    fo_list, futeq_jump, impossible_values, mwpl_other_day, reset_mwpl, row_count, spike_revert,
)
from sentinel import alerts
from sentinel.parsers import (
    closes_by_isin, parse_ban_list, parse_cm_bhavcopy, parse_fo_bhavcopy, parse_mwpl_file,
)
from sentinel.penalty import (
    CAP_KEY, CHARGED_PER, CHARGED_PER_KEY, FLOOR_KEY, PENALTY_BLOCK, PRICE_BASIS, PRICE_BASIS_KEY,
    PenaltyResult, Row6Base, ban_period_excess, price_entity_limit_breaches,
)
from sentinel.rules import load_rules
from sentinel.runlock import RunInProgressError, RunLock
from sentinel.store import BanStateStore, Refusal, RefusalStage, RunOutcome, StageStatus

# Anchored to the repo, like DEFAULT_CALENDAR_PATH, so the runner works from
# any working directory. runner.py lives at src/sentinel/runner.py.
REPO_ROOT = Path(__file__).resolve().parents[2]

CALENDAR_ERRORS = (UnknownDateError, ChainUnverifiedError)


# ---------------------------------------------------------------- paths

def _stamp(day: dt.date) -> str:
    """NSE file names use ddmmyyyy."""
    return day.strftime("%d%m%Y")


@dataclass(frozen=True)
class RunPaths:
    """Where one run reads and writes. Passed in so tests can point it at a
    temporary data folder built from synthetic fixtures."""

    data: Path
    rules: Path
    calendar: Path
    store: Path
    lock: Path
    book: Path
    # The declared book start (#016 addendum 2). A default, so existing callers keep working;
    # a test declares its own start by pointing this at its own file.
    book_config: Path = DEFAULT_BOOK_CONFIG_PATH
    # The data-quality monitors' thresholds and expiry days (#030). Defaults, like book_config.
    monitors_config: Path = DEFAULT_MONITOR_CONFIG_PATH
    expiries: Path = DEFAULT_EXPIRIES_PATH
    # The circular watcher's check log and the reading list its resolutions are checked
    # against (#031 and its addendum). Defaults, like the monitors' config.
    circulars: Path = DEFAULT_CIRCULARS_DIR
    reading: Path = DEFAULT_READING_PATH
    # The bot token and chat id (#033 item 10). None by default, unlike the configs above, so a
    # test's RunPaths can never read the real .env and send a real message; default() sets it.
    env_file: Path | None = None

    @classmethod
    def default(cls) -> RunPaths:
        data = REPO_ROOT / "data"
        config = REPO_ROOT / "config"
        return cls(
            data=data,
            rules=config / "rules.yaml",
            calendar=config / "calendar_2026.csv",
            store=data / "store" / "sentinel.sqlite",
            lock=data / "store" / "runner.lock",
            book=data / "book" / "positions.csv",
            book_config=config / "book.yaml",
            monitors_config=config / "monitors.yaml",
            expiries=config / "expiries.csv",
            circulars=REPO_ROOT / "docs" / "circulars",
            reading=REPO_ROOT / "docs" / "READING.md",
            env_file=REPO_ROOT / ".env",
        )

    def combineoi(self, day: dt.date) -> Path:
        return self.data / f"combineoi_{_stamp(day)}.zip"

    def ban_list(self, day: dt.date) -> Path:
        return self.data / f"fo_secban_{_stamp(day)}.csv"

    def delta(self, day: dt.date) -> Path:
        return self.data / f"Contract_Delta_{_stamp(day)}.csv"

    def fo_bhavcopy(self, day: dt.date) -> Path:
        """D's NSE F&O bhavcopy, which the FutEq OI stage reads for open interest (#027)."""
        return self.data / f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"

    def cm_bhavcopy(self, day: dt.date) -> Path:
        """D's NSE CM bhavcopy, whose EQ close prices a breach (#033 item 5)."""
        return self.data / f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"

    # Row 7's reference tables (#016 addendum A) sit beside the positions file. Built from
    # `book`'s folder rather than given defaults like `book_config`: a default would point a
    # test's RunPaths at the real data/ folder, and the test would read real files unawares.
    def holders(self) -> Path:
        return self.book.parent / "holders.csv"

    def accounts(self) -> Path:
        return self.book.parent / "accounts.csv"


# ---------------------------------------------------------------- outcomes

class RunRefused(Exception):
    """The whole run cannot proceed. Carries the reason for the run log and, when the monitors
    ran before the refusal, their outcome, which run_day() stores first (#030 addendum)."""

    def __init__(self, reason: str, monitors: MonitorsOutcome | None = None) -> None:
        super().__init__(reason)
        self.monitors = monitors


# StageStatus (CHECKED, FLAT, REFUSED) lives in sentinel.store beside RefusalStage, because
# the stage_ran marker's table holds its values (#023). Imported above, so runner.StageStatus works.


@dataclass(frozen=True)
class Row6Outcome:
    """The row 6 stage's outcome for one day, carrying its own refusal (#023 item 5).

    Differs from Row7Outcome where the stages differ: the result is a tuple of ReductionCheck,
    CHECKED may be empty (no banned scrip, or none held, is an ordinary day), and row 6 has no
    per-scrip refusals. FLAT means both books were flat, because row 6 checks the change
    between them. It carries its date because a FLAT or empty CHECKED outcome has nothing else
    in it that says which day it is for (#015).
    """

    trade_date: dt.date
    status: StageStatus
    checks: tuple[ReductionCheck, ...] | None
    refusals: tuple[Refusal, ...] = ()

    def __post_init__(self) -> None:
        day = self.trade_date
        where = f"row 6 outcome for {day} ({getattr(self.status, 'value', self.status)})"

        # 1. Types. A list inside a frozen dataclass could still be changed.
        if not isinstance(self.status, StageStatus):
            raise TypeError(f"{where}: status must be a StageStatus, not {type(self.status).__name__}")
        if not isinstance(self.refusals, tuple):
            raise TypeError(f"{where}: refusals must be a tuple, not {type(self.refusals).__name__}")
        for r in self.refusals:
            if not isinstance(r, Refusal):
                raise TypeError(f"{where}: refusals holds a {type(r).__name__}, not a Refusal")
        if self.checks is not None:
            if not isinstance(self.checks, tuple):
                raise TypeError(f"{where}: checks must be a tuple or None, "
                                f"not {type(self.checks).__name__}")
            for c in self.checks:
                if not isinstance(c, ReductionCheck):
                    raise TypeError(f"{where}: checks holds a {type(c).__name__}, "
                                    f"not a ReductionCheck")

        # 2. Every refusal belongs to row 6 and to this day.
        for r in self.refusals:
            if r.stage is not RefusalStage.ROW6:
                raise ValueError(f"{where}: a {r.stage.value} refusal does not belong to row 6")
            if r.trade_date != day:
                raise ValueError(f"{where}: a refusal is dated {r.trade_date}")

        # 3. Every check is for this day.
        if self.checks is not None:
            dates = {c.trade_date for c in self.checks}
            if dates - {day}:
                raise ValueError(f"{where}: checks are dated {sorted(dates)}")

        # 4. REFUSED: no checks at all, and exactly one whole-stage refusal.
        if self.status is StageStatus.REFUSED:
            if self.checks is not None:
                raise ValueError(f"{where}: a refused stage has no checks, not even an empty tuple")
            if len(self.refusals) != 1 or self.refusals[0].subject != "":
                raise ValueError(
                    f"{where}: needs exactly one whole-stage refusal (subject \"\"), "
                    f"got {[r.subject for r in self.refusals]}")

        # 5. FLAT: an empty tuple of checks and no refusals. Both books held nothing.
        elif self.status is StageStatus.FLAT:
            if self.checks is None:
                raise ValueError(f"{where}: a flat stage ran its check; its checks are (), not None")
            if self.checks:
                raise ValueError(f"{where}: a flat day has {len(self.checks)} check(s); "
                                 f"it must have none")
            if self.refusals:
                raise ValueError(f"{where}: a flat day has {len(self.refusals)} refusal(s)")

        # 6. CHECKED: a tuple, empty allowed (#023 item 4), and no refusals: row 6 has no
        #    per-scrip refusals, and a whole-stage refusal is REFUSED.
        else:
            if self.checks is None:
                raise ValueError(f"{where}: a checked stage needs its checks, even if ()")
            if self.refusals:
                raise ValueError(f"{where}: a checked stage carries no refusals, "
                                 f"got {[r.subject for r in self.refusals]}")


@dataclass(frozen=True)
class Row7Outcome:
    """The row 7 stage's outcome for one day, carrying its own refusals.

    write_day() reads everything it needs from this one value: whether to call record_row7(),
    which refusals to store, and (#023) which stage_ran marker to write. It carries its date
    because a FLAT outcome has nothing else in it that says which day it is for (#015).
    """

    trade_date: dt.date
    status: StageStatus
    result: EntityLimitResult | None
    refusals: tuple[Refusal, ...] = ()

    def __post_init__(self) -> None:
        day = self.trade_date
        where = f"row 7 outcome for {day} ({getattr(self.status, 'value', self.status)})"

        # 1. Types. A list inside a frozen dataclass could still be changed.
        if not isinstance(self.status, StageStatus):
            raise TypeError(f"{where}: status must be a StageStatus, not {type(self.status).__name__}")
        if not isinstance(self.refusals, tuple):
            raise TypeError(f"{where}: refusals must be a tuple, not {type(self.refusals).__name__}")
        for r in self.refusals:
            if not isinstance(r, Refusal):
                raise TypeError(f"{where}: refusals holds a {type(r).__name__}, not a Refusal")
        if self.result is not None and not isinstance(self.result, EntityLimitResult):
            raise TypeError(
                f"{where}: result must be an EntityLimitResult or None, "
                f"not {type(self.result).__name__}")

        # 2. Every refusal belongs to row 7 and to this day.
        for r in self.refusals:
            if r.stage is not RefusalStage.ROW7:
                raise ValueError(f"{where}: a {r.stage.value} refusal does not belong to row 7")
            if r.trade_date != day:
                raise ValueError(f"{where}: a refusal is dated {r.trade_date}")

        # 3. Every entry is for this day. EntityLimitResult already refuses a mix of dates,
        #    so whatever single date it holds must be this one.
        if self.result is not None:
            dates = {e.trade_date for e in (*self.result.checks, *self.result.not_checked)}
            if dates - {day}:
                raise ValueError(f"{where}: the result is for {sorted(dates)}")

        whole_stage = [r for r in self.refusals if r.subject == ""]

        # 4. REFUSED: exactly one whole-stage refusal, and no result.
        if self.status is StageStatus.REFUSED:
            if self.result is not None:
                raise ValueError(f"{where}: a refused stage has no result")
            if len(self.refusals) != 1 or len(whole_stage) != 1:
                raise ValueError(
                    f"{where}: needs exactly one whole-stage refusal (subject \"\"), "
                    f"got {len(self.refusals)} refusal(s), {len(whole_stage)} whole-stage")

        # 5. FLAT: an empty result and no refusals. Nothing was held, so nothing was refused.
        elif self.status is StageStatus.FLAT:
            if self.result is None:
                raise ValueError(f"{where}: a flat day still has a result, an empty one")
            if self.result.checks or self.result.not_checked:
                raise ValueError(
                    f"{where}: a flat day has {len(self.result.checks)} check(s) and "
                    f"{len(self.result.not_checked)} not-checked; it must have none")
            if self.refusals:
                raise ValueError(f"{where}: a flat day has {len(self.refusals)} refusal(s)")

        # 6. CHECKED: a non-empty result, and one refusal per no-MWPL scrip, both directions.
        else:
            if self.result is None:
                raise ValueError(f"{where}: a checked stage needs its result")
            if not self.result.checks and not self.result.not_checked:
                raise ValueError(
                    f"{where}: the result is empty; an empty result is FLAT, and only a "
                    f"flat book can give one")
            if whole_stage:
                raise ValueError(f"{where}: a checked stage cannot carry a whole-stage refusal")
            subjects = [r.subject for r in self.refusals]
            if len(set(subjects)) != len(subjects):
                raise ValueError(f"{where}: one refusal per scrip; got duplicates in {sorted(subjects)}")
            not_checked_isins = {nc.isin for nc in self.result.not_checked}
            no_refusal = not_checked_isins - set(subjects)
            no_entries = set(subjects) - not_checked_isins
            if no_refusal or no_entries:
                raise ValueError(
                    f"{where}: refusals and not-checked scrips must match. "
                    f"Not checked but not refused: {sorted(no_refusal)}. "
                    f"Refused but nothing not checked: {sorted(no_entries)}.")


@dataclass(frozen=True)
class FutEqOutcome:
    """The FutEq OI stage's outcome for one day, carrying its own refusals (#027).

    Like Row7Outcome, write_day() reads everything it needs from this one value. CHECKED or
    REFUSED only: the stage has no flat day. The checks are Chintamani's (#027 item 5),
    written against tests/test_runner_futeq.py; the fields are Claude's.
    """

    trade_date: dt.date
    status: StageStatus
    result: FutEqResult | None
    refusals: tuple[Refusal, ...] = ()

    def __post_init__(self) -> None:
        day = self.trade_date
        where = f"FutEq outcome for {day} ({getattr(self.status, 'value', self.status)})"

        # 1. Types. A list inside a frozen dataclass could still be changed.
        if not isinstance(self.status, StageStatus):
            raise TypeError(f"{where}: status must be a StageStatus, "
                            f"not {type(self.status).__name__}")
        if not isinstance(self.refusals, tuple):
            raise TypeError(f"{where}: refusals must be a tuple, "
                            f"not {type(self.refusals).__name__}")
        for r in self.refusals:
            if not isinstance(r, Refusal):
                raise TypeError(f"{where}: refusals holds a {type(r).__name__}, not a Refusal")
        if self.result is not None and not isinstance(self.result, FutEqResult):
            raise TypeError(f"{where}: result must be a FutEqResult or None, "
                            f"not {type(self.result).__name__}")

        # 2. Every refusal is this stage's, and today's; so is the result.
        for r in self.refusals:
            if r.stage is not RefusalStage.FUTEQ:
                raise ValueError(f"{where}: a {r.stage.value} refusal does not belong to the "
                                 f"FutEq OI stage")
            if r.trade_date != day:
                raise ValueError(f"{where}: a refusal is dated {r.trade_date}")
        if self.result is not None and self.result.trade_date != day:
            raise ValueError(f"{where}: the result is for {self.result.trade_date}")

        whole_stage = [r for r in self.refusals if r.subject == ""]

        # 3. FLAT: this stage reads files, not a book, so it has no flat day.
        if self.status is StageStatus.FLAT:
            raise ValueError(f"{where}: the FutEq OI stage has no flat day")

        # 4. REFUSED: exactly one whole-stage refusal, and no result.
        if self.status is StageStatus.REFUSED:
            if self.result is not None:
                raise ValueError(f"{where}: a refused stage has no result")
            if len(self.refusals) != 1 or len(whole_stage) != 1:
                raise ValueError(
                    f"{where}: needs exactly one whole-stage refusal (subject \"\"), got "
                    f"{len(self.refusals)} refusal(s), {len(whole_stage)} whole-stage")
            return

        # 5. CHECKED: its result, no whole-stage refusal, and one refusal per not-computed
        #    stock with an ISIN, both directions. A bhavcopy-only stock has no ISIN, so it
        #    needs no refusal (#027 item 7).
        if self.result is None:
            raise ValueError(f"{where}: a checked stage needs its result")
        if whole_stage:
            raise ValueError(f"{where}: a checked stage cannot carry a whole-stage refusal")
        subjects = [r.subject for r in self.refusals]
        if len(set(subjects)) != len(subjects):
            raise ValueError(f"{where}: one refusal per stock; got duplicates in "
                             f"{sorted(subjects)}")
        not_computed = {n.isin for n in self.result.not_computed if n.isin}
        no_refusal = not_computed - set(subjects)
        no_entry = set(subjects) - not_computed
        if no_refusal or no_entry:
            raise ValueError(
                f"{where}: refusals and not-computed stocks must match. "
                f"Not computed but not refused: {sorted(no_refusal)}. "
                f"Refused but nothing not computed: {sorted(no_entry)}.")


@dataclass(frozen=True)
class PenaltyOutcome:
    """The penalty stage's outcome for one day (#033 item 7 and addendum 2). Plumbing.

    CHECKED or REFUSED; no flat day (a flat book is CHECKED with nothing priced). On CHECKED,
    one refusal per stock with no usable close, and only for those: the stocks of `result`'s
    not-priced entries and of `bases_not_valued`, which is held in memory for this check and
    counted in the refusal's reason.
    """

    trade_date: dt.date
    status: StageStatus
    result: PenaltyResult | None
    bases: tuple[Row6Base, ...] | None
    refusals: tuple[Refusal, ...] = ()
    bases_not_valued: tuple[tuple[str, str, str], ...] = ()     # (tm, ucc, isin)

    def __post_init__(self) -> None:
        day = self.trade_date
        where = f"penalty outcome for {day} ({getattr(self.status, 'value', self.status)})"
        if not isinstance(self.status, StageStatus):
            raise TypeError(f"{where}: status must be a StageStatus")
        if not isinstance(self.refusals, tuple) or not all(isinstance(r, Refusal) for r in self.refusals):
            raise TypeError(f"{where}: refusals must be a tuple of Refusal")
        if self.result is not None and not isinstance(self.result, PenaltyResult):
            raise TypeError(f"{where}: result must be a PenaltyResult or None")
        if self.bases is not None and (not isinstance(self.bases, tuple)
                                       or not all(isinstance(b, Row6Base) for b in self.bases)):
            raise TypeError(f"{where}: bases must be a tuple of Row6Base or None")
        for r in self.refusals:
            if r.stage is not RefusalStage.PENALTY:
                raise ValueError(f"{where}: a {r.stage.value} refusal does not belong to the "
                                 f"penalty stage")
            if r.trade_date != day:
                raise ValueError(f"{where}: a refusal is dated {r.trade_date}")
        whole = [r for r in self.refusals if r.subject == ""]

        if self.status is StageStatus.FLAT:
            raise ValueError(f"{where}: the penalty stage has no flat day")
        if self.status is StageStatus.REFUSED:
            if self.result is not None or self.bases is not None or self.bases_not_valued:
                raise ValueError(f"{where}: a refused stage has no result and no bases")
            if len(self.refusals) != 1 or len(whole) != 1:
                raise ValueError(f"{where}: needs exactly one whole-stage refusal (subject \"\")")
            return

        if self.result is None or self.bases is None:
            raise ValueError(f"{where}: a checked stage needs its result and bases, even if empty")
        if whole:
            raise ValueError(f"{where}: a checked stage cannot carry a whole-stage refusal")
        dates = {e.trade_date for e in (*self.result.penalties, *self.result.not_priced,
                                        *self.bases)}
        if dates - {day}:
            raise ValueError(f"{where}: entries are dated {sorted(dates)}")
        subjects = [r.subject for r in self.refusals]
        if len(set(subjects)) != len(subjects):
            raise ValueError(f"{where}: one refusal per stock; got {sorted(subjects)}")
        unpriced = {n.isin for n in self.result.not_priced} | {i for _, _, i in self.bases_not_valued}
        if set(subjects) != unpriced:
            raise ValueError(f"{where}: refusals and stocks with no close must match. No close "
                             f"but not refused: {sorted(unpriced - set(subjects))}. Refused but "
                             f"priced: {sorted(set(subjects) - unpriced)}.")


ROW7_NOT_CHECKED = "row 7 not checked; nothing priced"
CM_UNREADABLE = "CM bhavcopy unreadable"


def _penalty_config_fault(rules) -> str | None:
    """#033 addendum 2: the two descriptive keys must be what the code implements, and the
    floor must not be above the cap. A fault is a reason; None is a config the stage can use."""
    for key, implemented in ((PRICE_BASIS_KEY, PRICE_BASIS), (CHARGED_PER_KEY, CHARGED_PER)):
        value = rules.value(key)
        if value != implemented:
            return f"rules.yaml {key} is {value!r}; the code implements {implemented!r}"
    floor, cap = rules.value(FLOOR_KEY), rules.value(CAP_KEY)
    if Decimal(str(floor)) > Decimal(str(cap)):
        return f"rules.yaml {PENALTY_BLOCK}: floor_rupees {floor} is above cap_rupees {cap}"
    return None


def _no_close_reason(n_penalties: int, n_bases: int) -> str:
    parts = []
    if n_penalties:
        parts.append(f"{n_penalties} penalt{'y' if n_penalties == 1 else 'ies'} not priced")
    if n_bases:
        parts.append(f"{n_bases} row 6 base{'' if n_bases == 1 else 's'} not valued")
    return "no CM close for this stock; " + ", ".join(parts)


def _penalty_stage(paths: RunPaths, day: dt.date, rules, row6: Row6Outcome | None,
                   row7: Row7Outcome | None) -> PenaltyOutcome:
    """Price row 7's breaches by FAQ 16 and value row 6's bases at D's CM close (#033), or say
    why it can't. Never raises for a gap; only the CM reader's own refusals are caught."""
    def refuse(reason: str) -> PenaltyOutcome:
        return PenaltyOutcome(day, StageStatus.REFUSED, None, None,
                              (Refusal(day, RefusalStage.PENALTY, "", reason),))

    # 1. The config, every day: a broken one is worth seeing on a quiet day too.
    fault = _penalty_config_fault(rules)
    if fault is not None:
        return refuse(fault)

    # 2. Row 7 not checked: nothing can be priced, and no row 6 base either (addendum 2).
    if row7 is None or row7.status is StageStatus.REFUSED:
        return refuse(ROW7_NOT_CHECKED)
    row6_breaches = (tuple(c for c in row6.checks if not c.permitted)
                     if row6 is not None and row6.status is StageStatus.CHECKED else ())

    # 3. Nothing to value: CHECKED, and no CM file is needed.
    if not row7.result.breaches and not row6_breaches:
        return PenaltyOutcome(day, StageStatus.CHECKED, PenaltyResult(()), ())

    # 4. D's CM bhavcopy. Its parser checks its date against its filename.
    cm_path = paths.cm_bhavcopy(day)
    if not cm_path.exists():
        return refuse(f"missing: {cm_path.name}")
    try:
        closes = closes_by_isin(parse_cm_bhavcopy(cm_path))
    except (ValueError, zipfile.BadZipFile, zlib.error):
        return refuse(CM_UNREADABLE)

    # 5. Row 7's penalties (Chintamani's), and row 6's bases (his excess, at D's close).
    result = price_entity_limit_breaches(row7.result, closes, rules)
    bases, not_valued = [], []
    for c in row6_breaches:
        close = closes.get(c.isin)
        if not isinstance(close, Decimal):
            not_valued.append((c.tm, c.ucc, c.isin))
            continue
        excess = ban_period_excess(c)
        bases.append(Row6Base(day, c.tm, c.ucc, c.isin, excess, close, excess * close))

    # 6. One refusal per stock with no usable close, with what it stopped.
    pen = Counter(n.isin for n in result.not_priced)
    base = Counter(i for _, _, i in not_valued)
    refusals = tuple(Refusal(day, RefusalStage.PENALTY, isin, _no_close_reason(pen[isin], base[isin]))
                     for isin in sorted(set(pen) | set(base)))
    return PenaltyOutcome(day, StageStatus.CHECKED, result, tuple(bases), refusals,
                          tuple(not_valued))


def _futeq_stage(paths: RunPaths, day: dt.date, rows) -> FutEqOutcome:
    """Score D's published FutEq OI against the bound from D's F&O bhavcopy and Contract_Delta
    (#026, #027), or say why it can't. `rows` is D's combineoi. Only the parsers' refusals are
    caught; side_sums() and score_stock_day() are called by these names, so a test can replace
    one. Any other exception is a real failure, and the run ends FAILED, as for row 7."""
    def refuse(reason: str) -> FutEqOutcome:
        return FutEqOutcome(day, StageStatus.REFUSED, None,
                            (Refusal(day, RefusalStage.FUTEQ, "", reason),))

    # 1. Both files must exist; the reason names the kinds, never the dated files.
    bhav_path, delta_path = paths.fo_bhavcopy(day), paths.delta(day)
    missing = [kind for kind, path in ((BHAVCOPY, bhav_path), (CONTRACT_DELTA, delta_path))
               if not path.exists()]
    if missing:
        return refuse(inputs_missing(missing))

    # 2. Read them. Only the parsers' own refusals mean "unreadable"; a bhavcopy that is not
    #    a real zip raises BadZipFile from inside the parser.
    try:
        bhav = parse_fo_bhavcopy(bhav_path)
    except (ValueError, zipfile.BadZipFile, zlib.error):
        return refuse(BHAVCOPY_UNREADABLE)
    try:
        factors = load_delta_factors(delta_path)
    except (BookError, ValueError, csv.Error):
        return refuse(DELTA_UNREADABLE)
    # The bhavcopy parser already checks its date against its filename, which is D's.
    if factors.trade_date != day:
        return refuse(DIFFERENT_DAYS)

    # 3. Join per stock (bad cells become NotComputable there, #026 item 5), and take the
    #    rounding allowance from the delta file itself.
    contracts = stock_contracts(bhav, factors)
    allowance = rounding_allowance(factors)

    checks: list[FutEqCheck] = []
    not_computed: list[FutEqNotComputed] = []
    refusals: list[Refusal] = []

    # 4. Every combineoi stock: scored, or not computed with one refusal (subject its ISIN).
    combineoi_symbols = set()
    for r in rows:
        combineoi_symbols.add(r.symbol)
        found = contracts.get(r.symbol)
        if found is None:
            not_computed.append(FutEqNotComputed(day, r.symbol, r.isin, NOT_IN_BHAVCOPY))
            refusals.append(Refusal(day, RefusalStage.FUTEQ, r.isin, NOT_IN_BHAVCOPY))
            continue
        if isinstance(found, NotComputable):
            not_computed.append(FutEqNotComputed(day, r.symbol, r.isin, found.reason,
                                                 found.detail or ""))
            refusals.append(Refusal(day, RefusalStage.FUTEQ, r.isin, found.reason))
            continue
        sums = side_sums(found)
        score = score_stock_day(r.futeq_oi, sums, published_oi=r.notional_oi,
                                allowance=allowance)
        checks.append(FutEqCheck.from_score(day, r.isin, r.symbol, sums, r.notional_oi, score))

    # 5. A stock in the bhavcopy but not in combineoi: listed, with no ISIN and no refusal,
    #    because combineoi defines which stocks exist (#027 item 7).
    for symbol in sorted(set(contracts) - combineoi_symbols):
        not_computed.append(FutEqNotComputed(day, symbol, "", NOT_IN_COMBINEOI))

    result = FutEqResult(allowance=allowance, bhavcopy_sha256=_sha256(bhav_path),
                         delta_sha256=_sha256(delta_path), checks=tuple(checks),
                         not_computed=tuple(not_computed))
    return FutEqOutcome(day, StageStatus.CHECKED, result, tuple(refusals))


@dataclass(frozen=True)
class MonitorsOutcome:
    """The data-quality monitors stage's outcome for one day, carrying its own refusal (#030).

    CHECKED with its findings (possibly none), or REFUSED with exactly one whole-stage refusal
    and no findings. The fields and `refuses_combineoi` are Claude's; the checks in
    `__post_init__` are Chintamani's (#027 item 5's split), written against
    tests/test_runner_monitors.py.
    """

    trade_date: dt.date
    status: StageStatus
    findings: tuple[Finding, ...] | None
    refusals: tuple[Refusal, ...] = ()

    def __post_init__(self) -> None:
        """Chintamani's. Refuse (TypeError or ValueError) anything that cannot be true:
        1. Types: status a StageStatus; findings a tuple of Finding, or None; refusals a tuple
           of Refusal.
        2. Every refusal is the monitors stage's, and dated today.
        3. FLAT: the monitors read files, not a book, so they have no flat day.
        4. REFUSED: no findings (None), and exactly one refusal, whole-stage (subject "").
        5. CHECKED: findings a tuple (empty is allowed), no refusals, and at most one REFUSE
           finding (item 4 gives one, for the file).
        """
        day = self.trade_date
        where = f"Monitors outcome for {day} ({getattr(self.status, 'value', self.status)})"

        # 1. Types. A list inside a frozen dataclass could still be changed.
        if not isinstance(self.status, StageStatus):
            raise TypeError(f"{where}: status must be a StageStatus, "
                            f"not {type(self.status).__name__}")
        if self.findings is not None:
            if not isinstance(self.findings, tuple):
                raise TypeError(f"{where}: findings must be a tuple or None, "
                                f"not {type(self.findings).__name__}")
            for f in self.findings:
                if not isinstance(f, Finding):
                    raise TypeError(f"{where}: findings holds a {type(f).__name__}, "
                                    f"not a Finding")
        if not isinstance(self.refusals, tuple):
            raise TypeError(f"{where}: refusals must be a tuple, "
                            f"not {type(self.refusals).__name__}")
        for r in self.refusals:
            if not isinstance(r, Refusal):
                raise TypeError(f"{where}: refusals holds a {type(r).__name__}, not a Refusal")

        # 2. Every refusal is this stage's, and today's.
        for r in self.refusals:
            if r.stage is not RefusalStage.MONITORS:
                raise ValueError(f"{where}: a {r.stage.value} refusal does not belong to the "
                                 f"monitors stage")
            if r.trade_date != day:
                raise ValueError(f"{where}: a refusal is dated {r.trade_date}")

        # 3. FLAT: the monitors read files, not a book.
        if self.status is StageStatus.FLAT:
            raise ValueError(f"{where}: the monitors stage has no flat day")

        # 4. REFUSED: no findings, and exactly one whole-stage refusal.
        if self.status is StageStatus.REFUSED:
            if self.findings is not None:
                raise ValueError(f"{where}: a refused stage has no findings (None), "
                                 f"not {self.findings!r}")
            if len(self.refusals) != 1 or self.refusals[0].subject != "":
                raise ValueError(
                    f"{where}: needs exactly one whole-stage refusal (subject \"\"), got "
                    f"{[r.subject for r in self.refusals]}")
            return

        # 5. CHECKED: findings (possibly none), no refusals, at most one REFUSE.
        if self.findings is None:
            raise ValueError(f"{where}: a checked stage needs its findings (an empty tuple "
                             f"for a quiet day)")
        if self.refusals:
            raise ValueError(f"{where}: a checked stage carries no refusals")
        n_refuse = sum(1 for f in self.findings if f.level is Level.REFUSE)
        if n_refuse > 1:
            raise ValueError(f"{where}: at most one REFUSE finding (item 4, for the file), "
                             f"got {n_refuse}")

    @property
    def refuses_combineoi(self) -> bool:
        """True when item 4 refused D's combineoi: the whole run is refused (#030 item 1)."""
        return (self.status is StageStatus.CHECKED
                and any(f.level is Level.REFUSE for f in self.findings))


class CombineoiRefused(RunRefused):
    """Item 4 refused D's combineoi, so the whole run is refused (#030 item 1). Carries the
    monitors' outcome, which run_day() stores before it logs the refusal."""

    def __init__(self, monitors: MonitorsOutcome) -> None:
        super().__init__(COMBINEOI_REFUSED, monitors)


def _monitors_stage(paths: RunPaths, day: dt.date, calendar, rules, cfg: MonitorConfig,
                    expiries: ExpiryCalendar) -> MonitorsOutcome:
    """Chintamani's (#030 items 2 and 3). Run the nine #029 conditions on D, or say why not.

    The previous session (D-1) is `calendar.previous_trading_day(day)`, and D-2 the one before.
    The reasons are monitor_inputs.py's constants.
    1. D-1 not settled by the calendar: REFUSED, PREVIOUS_UNSETTLED.
    2. No combineoi for D-1: REFUSED, PREVIOUS_MISSING.
    3. D-1's file unreadable (the parser's ValueError, or zipfile.BadZipFile): REFUSED,
       PREVIOUS_UNREADABLE.
    4. D-2: read if its file exists, else left out (#030 item 3: pass only the sessions that
       exist; a missing D-2 never refuses). A D-2 that can't be used (unreadable, outside the
       expiry calendar, or its reset flag unsettled) is left out the same way. When D-2 is
       there and item 4 (`row_count`) would REFUSE D-1 against it, D-1 was refused: REFUSED,
       PREVIOUS_REFUSED.
    5. A session outside the expiry calendar (ExpiryCalendarError): REFUSED, EXPIRY_NOT_COVERED.
    6. D's own file is read with `read_session`; its errors are not caught (D's combineoi is
       the run's own input, and a broken one fails the run as before).
    7. The seen history is `seen_before(paths.data, day)`. A broken earlier file refuses the
       stage, HISTORY_UNREADABLE, rather than failing the run (#027 item 8).
    8. CHECKED, with every finding of the nine conditions on (D-1, D) and the inputs.
    """
    def refuse(reason: str) -> MonitorsOutcome:
        return MonitorsOutcome(day, StageStatus.REFUSED, None,
                               (Refusal(day, RefusalStage.MONITORS, "", reason),))

    # 1. D-1 from the calendar, never "the day before".
    prev = previous_day_or_none(calendar, day)
    if prev is None:
        return refuse(PREVIOUS_UNSETTLED)

    # 2-3. D-1's file must exist and be readable. Its reset flag needs D-2's date, so a
    #      calendar that can't settle that is "unsettled" too.
    prev_path = paths.combineoi(prev)
    if not prev_path.exists():
        return refuse(PREVIOUS_MISSING)
    try:
        yesterday = read_session(prev_path, prev, calendar, rules, expiries)
    except ExpiryCalendarError:
        return refuse(EXPIRY_NOT_COVERED)
    except CALENDAR_ERRORS:
        return refuse(PREVIOUS_UNSETTLED)
    except (ValueError, zipfile.BadZipFile, zlib.error):
        return refuse(PREVIOUS_UNREADABLE)

    # 4. D-2 only if it exists; if item 4 would have refused D-1 against it, D-1 was refused.
    #    A D-2 that can't be used (unreadable, outside the expiry calendar, or its reset flag
    #    unsettled) is left out, the same as a missing one (#030 item 3, #027 item 8).
    sessions_before = [yesterday]
    before = previous_day_or_none(calendar, prev)
    if before is not None and paths.combineoi(before).exists():
        try:
            d2 = read_session(paths.combineoi(before), before, calendar, rules, expiries)
        except (ExpiryCalendarError, *CALENDAR_ERRORS, ValueError, zipfile.BadZipFile,
                zlib.error):
            d2 = None
        if d2 is not None:
            if any(f.level is Level.REFUSE for f in row_count(d2, yesterday, cfg)):
                return refuse(PREVIOUS_REFUSED)
            sessions_before.append(d2)

    # 5-6. D's own file: only the expiry calendar's refusal is caught.
    try:
        today = read_session(paths.combineoi(day), day, calendar, rules, expiries)
    except ExpiryCalendarError:
        return refuse(EXPIRY_NOT_COVERED)

    # 7. Every ISIN and symbol in the earlier files. A broken earlier file refuses the stage
    #    rather than failing the run (#027 item 8); skipping it would make its stocks look new.
    try:
        seen_isins, seen_symbols = seen_before(paths.data, day)
    except (ValueError, zipfile.BadZipFile, zlib.error):
        return refuse(HISTORY_UNREADABLE)
    inputs = MonitorInputs((today, *sessions_before), seen_isins, seen_symbols)

    # 8. The nine conditions, on (D-1, D) and the inputs.
    findings = [
        *futeq_jump(yesterday, today, cfg),
        *spike_revert(inputs, cfg),
        *row_count(yesterday, today, cfg),
        *reset_mwpl(yesterday, today, cfg),
        *mwpl_other_day(yesterday, today, cfg),
        *fo_list(inputs, cfg),
        *impossible_values(yesterday, today, cfg),
    ]
    return MonitorsOutcome(day, StageStatus.CHECKED, tuple(findings))


@dataclass
class DayResults:
    """Everything computed for D, held in memory until the transaction."""
    combineoi_sha256: str = ""
    ban_list_sha256: str = ""
    measurements: tuple = ()
    reconciliation: object | None = None
    official: dict[str, tuple[str, bool]] | None = None    # ISIN -> (symbol, in_ban)
    next_day: dt.date | None = None                        # None = forecast refused
    forecasts: dict[str, tuple[str, bool]] = field(default_factory=dict)
    row6: Row6Outcome | None = None                        # None = not run (#023)
    refusals: list[Refusal] = field(default_factory=list)
    row7: Row7Outcome | None = None                        # None = not run
    futeq: FutEqOutcome | None = None                      # None = not run (#027)
    monitors: MonitorsOutcome | None = None                # None = not run (#030)
    penalty: PenaltyOutcome | None = None                  # None = not run (#033)


# ---------------------------------------------------------------- audit inputs

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True, cwd=REPO_ROOT,
    ).stdout.strip()


def code_version() -> tuple[str, bool]:
    """The current commit, and whether the working tree has uncommitted changes."""
    return _git("rev-parse", "HEAD"), bool(_git("status", "--porcelain"))


def previous_day_or_none(calendar, day: dt.date) -> dt.date | None:
    """D's previous trading day, or None if the calendar can't settle it."""
    try:
        return calendar.previous_trading_day(day)
    except CALENDAR_ERRORS:
        return None


def input_checksums(paths: RunPaths, day: dt.date, prev: dt.date | None,
                    before: dt.date | None = None) -> dict[str, str]:
    """Checksums of every input the run could read that exists. A missing file
    is left out, not recorded as None: in the run log a NULL means nothing
    (#019 item 5). Yesterday's delta file counts, because row 6 reads it.
    Yesterday's combineoi counts, because row 7 reads its MWPL to name a
    passive breach's mechanism in the stored reason. Row 7 also reads the
    declared book start and the two reference tables. The FutEq OI stage reads
    D's F&O bhavcopy (#027). The data-quality monitors (#030) read their thresholds, the
    expiry calendar, D-2's combineoi, and every earlier combineoi for the seen history, which
    is recorded as one digest over the files' names and checksums. The circular watcher (#031
    addendum item 1) reads its three CSVs and docs/READING.md, which decides acceptance. The
    penalty stage (#033) reads D's CM bhavcopy."""
    files = [paths.combineoi(day), paths.ban_list(day), paths.delta(day), paths.book,
             paths.holders(), paths.accounts(), paths.book_config, paths.fo_bhavcopy(day),
             paths.cm_bhavcopy(day),
             paths.monitors_config, paths.expiries,
             paths.circulars / "checks.csv", paths.circulars / "logged.csv",
             paths.circulars / "resolved.csv", paths.reading]
    if prev is not None:
        files += [paths.combineoi(prev), paths.delta(prev)]
    if before is not None:
        files.append(paths.combineoi(before))
    sums = {f.name: _sha256(f) for f in files if f.exists()}
    earlier = sorted(p for p in paths.data.glob("combineoi_*.zip")
                     if _combineoi_date(p) is not None and _combineoi_date(p) < day)
    if earlier:
        listing = "".join(f"{p.name}:{_sha256(p)}\n" for p in earlier)
        sums["combineoi_history"] = hashlib.sha256(listing.encode()).hexdigest()
    return sums


def _combineoi_date(p: Path) -> dt.date | None:
    stem = p.name[len("combineoi_"):-len(".zip")]
    try:
        return dt.datetime.strptime(stem, "%d%m%Y").date()
    except ValueError:
        return None


def rules_status_of(rules) -> dict[str, list[str]]:
    """The rule keys this run relies on without verification, as keys, not a
    warning sentence: rewording the warning must not change the record."""
    return {"assumed": list(rules.assumed), "unverified": list(rules.unverified)}


# ---------------------------------------------------------------- the date gate

def date_gate(calendar, day: dt.date) -> None:
    """Refuse the whole run unless D is a trading day or a verified, chaining
    special session. calendar.kind() never raises; it says what D is."""
    kind = calendar.kind(day)
    if kind is DayKind.HOLIDAY:
        raise RunRefused(f"{day} is a trading holiday")
    if kind is DayKind.UNKNOWN:
        raise RunRefused(f"{day} is not covered by a verified calendar")
    if kind is DayKind.SPECIAL_SESSION:
        if day in calendar.chaining_excluded:
            raise RunRefused(f"{day} is a special session verified not to chain")
        if day not in calendar.chaining_verified:
            raise RunRefused(f"{day} is a special session whose chaining is unverified")


# ---------------------------------------------------------------- computing the day

def compute_day(paths: RunPaths, day: dt.date, calendar, rules) -> DayResults:
    """Compute every result for D in memory. Writes nothing.

    Raises RunRefused for a missing combineoi_D, an item 4 refusal or an unresolved banned
    symbol. Every other gap becomes a Refusal and the rest of the day still runs. Any
    RunRefused raised after the monitors ran carries their outcome (#030 addendum).
    """
    results = DayResults()

    # 1. combineoi_D is required: the store keys on ISIN, and ban lists carry
    #    symbols resolved only through the same day's combineoi (#019 item 2).
    if not paths.combineoi(day).exists():
        raise RunRefused(f"{paths.combineoi(day).name} is missing")
    # 1b. The data-quality monitors, before anything uses the file (#030 item 6). An item 4
    #     REFUSE refuses the whole run, as a missing file does (#030 item 1); the findings
    #     travel in the exception so run_day() can store them first.
    monitors = _monitors_stage(paths, day, calendar, rules,
                               load_monitor_config(paths.monitors_config),
                               load_expiries(paths.expiries))
    if monitors.refuses_combineoi:
        raise CombineoiRefused(monitors)
    results.monitors = monitors
    # Every later refusal carries the monitors' outcome, so run_day() keeps their findings
    # whatever the reason (#030 addendum), including a refusal added here later.
    try:
        return _after_the_monitors(paths, day, calendar, rules, results)
    except RunRefused as refused:
        refused.monitors = monitors
        raise


def _after_the_monitors(paths: RunPaths, day: dt.date, calendar, rules,
                        results: DayResults) -> DayResults:
    """compute_day()'s steps 2 to 7, once the monitors have passed combineoi_D."""
    results.combineoi_sha256 = _sha256(paths.combineoi(day))
    rows = parse_mwpl_file(paths.combineoi(day))
    results.measurements = rows
    symbol_for_isin = {r.isin: r.symbol for r in rows}
    isin_for_symbol = {r.symbol: r.isin for r in rows}

    # 2. Reconciliation needs only combineoi_D.
    results.reconciliation = reconcile(rows, rules)

    # 3. D's official state, from fo_secban_D.
    official_banned: frozenset[str] | None = None
    if not paths.ban_list(day).exists():
        missing = f"{paths.ban_list(day).name} is missing"
        results.refusals.append(
            Refusal(day, RefusalStage.OFFICIAL_STATE, "", missing))
        results.refusals.append(
            Refusal(day, RefusalStage.SCORE, "", f"{missing}; D-1's forecast unscored"))
    else:
        results.ban_list_sha256 = _sha256(paths.ban_list(day))
        ban_list = parse_ban_list(paths.ban_list(day))
        unresolved = sorted(s for s in ban_list.symbols if s not in isin_for_symbol)
        if unresolved:
            # Matches ingest.load_official_day: under-reporting a ban is the
            # worst error to make quietly (#011 Q2), so the whole run stops.
            raise RunRefused(
                f"ban list symbols not in {paths.combineoi(day).name}: {unresolved}")
        official_banned = frozenset(isin_for_symbol[s] for s in ban_list.symbols)
        results.official = {
            r.isin: (r.symbol, r.isin in official_banned) for r in rows}

    # 4. Forecast for the next trading day. Only this stage depends on the
    #    next day being settled, so an unverified next day refuses only it.
    try:
        results.next_day = calendar.next_trading_day(day)
    except CALENDAR_ERRORS as err:
        results.refusals.append(
            Refusal(day, RefusalStage.FORECAST, "", f"next trading day unsettled: {err}"))
    if results.next_day is not None:
        for r in rows:
            if official_banned is not None:
                in_ban = is_in_ban(r.futeq_oi, r.mwpl,
                                   was_in_ban_yesterday=r.isin in official_banned,
                                   rules=rules)
                results.forecasts[r.isin] = (r.symbol, in_ban)
                continue
            # No official state: it only matters inside the band (#012).
            # Ask both ways; if the answers agree, yesterday doesn't matter.
            if_banned = is_in_ban(r.futeq_oi, r.mwpl, was_in_ban_yesterday=True, rules=rules)
            if_free = is_in_ban(r.futeq_oi, r.mwpl, was_in_ban_yesterday=False, rules=rules)
            if if_banned == if_free:
                results.forecasts[r.isin] = (r.symbol, if_banned)
            else:
                results.refusals.append(Refusal(
                    day, RefusalStage.FORECAST, r.isin,
                    "in-band scrip and D's official state is missing"))

    # 5. Row 6. Its refusal travels in its outcome, as row 7's do, not in results.refusals.
    results.row6 = _row6(paths, day, calendar, rules, official_banned, symbol_for_isin)

    # 6. Row 7.
    results.row7 = _entity_limit_stage(paths, day, calendar, rules, rows, symbol_for_isin)

    # 7. FutEq OI from public data (#027). Its refusals travel in its outcome, as row 7's do.
    results.futeq = _futeq_stage(paths, day, rows)

    # 8. The penalty stage (#033): row 7 priced, row 6's base valued, from their outcomes.
    results.penalty = _penalty_stage(paths, day, rules, results.row6, results.row7)
    return results


def _row6(paths, day, calendar, rules, official_banned, symbol_for_isin) -> Row6Outcome:
    """Run the row 6 check, or say why it can't (#023). Never raises for a gap.

    The inputs come first: a missing ban list refuses even on a flat day (item 3). FLAT is
    decided after the check runs, so its date checks (yesterday is the previous trading day,
    each book matches its factor file) still guard a flat day.
    """
    def refuse(reason: str) -> Row6Outcome:
        return Row6Outcome(day, StageStatus.REFUSED, None,
                           (Refusal(day, RefusalStage.ROW6, "", reason),))

    if official_banned is None:
        return refuse("D's official ban state is missing")
    try:
        prev = calendar.previous_trading_day(day)
    except CALENDAR_ERRORS as err:
        return refuse(f"previous trading day unsettled: {err}")

    missing = [p.name for p in (paths.delta(day), paths.delta(prev), paths.book)
               if not p.exists()]
    if missing:
        return refuse("missing: " + ", ".join(missing))

    books = load_books(paths.book)
    absent = [str(d) for d in (prev, day) if d not in books]
    if absent:
        # Never books.get(): a missing day must not pass as flat (#015).
        return refuse("no prop book for " + ", ".join(absent))
    today, yesterday = books[day], books[prev]

    checks = check_ban_period_reduction(
        today=today,
        yesterday=yesterday,
        factors_today=load_delta_factors(paths.delta(day)),
        factors_yesterday=load_delta_factors(paths.delta(prev)),
        symbol_for_isin=symbol_for_isin,
        banned_isins=official_banned,
        calendar=calendar,
        rules=rules,
    )

    # FLAT comes from the books, never from an empty result: row 6 checks the change between
    # yesterday and today, so both must be flat. A flat pair can hold no position in a banned
    # scrip, so any check returned is a bug: raise, and the run ends FAILED.
    if today.is_flat and yesterday.is_flat:
        if checks:
            raise RuntimeError(f"{day}: both books are flat, but row 6 returned "
                               f"{len(checks)} check(s)")
        return Row6Outcome(day, StageStatus.FLAT, ())

    # Not flat: CHECKED, and an empty tuple is an ordinary day (#023 item 4).
    return Row6Outcome(day, StageStatus.CHECKED, tuple(checks))


FIRST_DAY_REASON = "first day of the book"


def _entity_limit_stage(paths, day, calendar, rules, rows, symbol_for_isin) -> Row7Outcome:
    """Run the row 7 check, or say why it can't (#016 addendum 2). Never raises for a gap.

    Only ReferenceDataError is caught, at its two failure points, each with its own reason.
    Anything else is a real failure and ends the run FAILED. A gap returns REFUSED with one
    whole-stage refusal; a flat book returns FLAT; otherwise CHECKED, with one refusal per
    scrip that had no MWPL.
    """
    def refuse(reason: str) -> Row7Outcome:
        return Row7Outcome(day, StageStatus.REFUSED, None,
                           (Refusal(day, RefusalStage.ROW7, "", reason),))

    # 1. The declared start decides whether there is a yesterday (addendum 2, point 2).
    #    A malformed book.yaml raises BookError: a config fault, so the run fails loudly.
    start = load_book_start(paths.book_config, calendar=calendar).start_date
    if day < start:
        return refuse("before the book's start date")

    # 2. Files first: load_reference() would raise FileNotFoundError, which is not caught.
    missing = [p.name for p in (paths.book, paths.holders(), paths.accounts(), paths.delta(day))
               if not p.exists()]
    if missing:
        return refuse("missing: " + ", ".join(missing))

    # 3. Today's book, and yesterday's unless D is the declared start.
    prev = None
    if day > start:
        try:
            prev = calendar.previous_trading_day(day)
        except CALENDAR_ERRORS as err:
            return refuse(f"previous trading day unsettled: {err}")

    books = load_books(paths.book)
    absent = [str(d) for d in (prev, day) if d is not None and d not in books]
    if absent:
        # Never books.get(): a missing day must not pass as flat (#015).
        return refuse("no prop book for " + ", ".join(absent))
    today = books[day]
    yesterday = books[prev] if prev is not None else NoPriorDay(day, FIRST_DAY_REASON)

    # 4. Reference data. as_of() raises too, when the two tables disagree with each other:
    #    that is the data failing to load, not a position, so it carries the load reason.
    try:
        reference = load_reference(paths.holders(), paths.accounts())
        snapshot = reference.as_of(day)
    except ReferenceDataError as err:
        return refuse(f"reference data could not be loaded: {err}")

    # 5. MWPL. Yesterday's, read from combineoi(D-1) so the stored reason depends only on
    #    input files (#022). Missing, it is None: the reason gets vaguer, the cause does not.
    mwpl_today = {r.isin: r.mwpl for r in rows}
    mwpl_yesterday = None
    if prev is not None and paths.combineoi(prev).exists():
        mwpl_yesterday = {r.isin: r.mwpl for r in parse_mwpl_file(paths.combineoi(prev))}

    # 6. The check. Factors load first, outside the try: its only ReferenceDataError
    #    must be a position in an unknown account, so the reason stays honest.
    factors_today = load_delta_factors(paths.delta(day))
    try:
        result = check_entity_limit(
            today=today,
            yesterday=yesterday,
            factors_today=factors_today,
            reference=snapshot,
            mwpl_today=mwpl_today,
            mwpl_yesterday=mwpl_yesterday,
            symbol_for_isin=symbol_for_isin,
            calendar=calendar,
            rules=rules,
        )
    except ReferenceDataError as err:
        return refuse(f"position in unknown account: {err}")

    # 7. FLAT comes from the book, never from an empty result. Every position yields a check
    #    or a NotChecked, so a mismatch either way is a bug: raise, and the run ends FAILED.
    empty = not result.checks and not result.not_checked
    if today.is_flat:
        if not empty:
            raise RuntimeError(f"{day}: a flat book gave row 7 entries")
        return Row7Outcome(day, StageStatus.FLAT, result)
    if empty:
        raise RuntimeError(f"{day}: a book with positions gave row 7 no checks and no "
                           f"not-checked entries")

    # 8. One refusal per scrip with no MWPL, with the count (addendum 2, point 1). The
    #    holders it affected stay in row7_not_checked, beside the checks. Any other
    #    not-checked reason is one this stage has no wording for: fail, don't mislabel it.
    unknown = sorted({nc.reason for nc in result.not_checked} - {NO_MWPL_REASON})
    if unknown:
        raise RuntimeError(f"{day}: row 7 has no refusal wording for not-checked "
                           f"reason(s) {unknown}")
    per_scrip = Counter(nc.isin for nc in result.not_checked)
    refusals = tuple(
        Refusal(day, RefusalStage.ROW7, isin,
                f"no MWPL in today's combineoi; {n} check{'' if n == 1 else 's'} not made")
        for isin, n in sorted(per_scrip.items()))
    return Row7Outcome(day, StageStatus.CHECKED, result, refusals)


# ---------------------------------------------------------------- writing the day

def write_day(store: BanStateStore, day: dt.date, run_id: str,
              results: DayResults) -> None:
    """Write D's results in one transaction. A writer is called only when it
    has something: an empty write raises by design (#019 decision 5).

    Each stage's marker comes from its own outcome and is written only when the stage
    reached one (#023 item 2): a stage that did not run has outcome None and leaves no
    marker. Markers are written before the stages' rows, so a re-run that changed a stage's
    status fails on the marker, with its stage-and-status message, before anything else."""
    row6, row7, futeq, monitors = results.row6, results.row7, results.futeq, results.monitors
    penalty = results.penalty
    refusals = [*results.refusals,
                *(row6.refusals if row6 is not None else ()),
                *(row7.refusals if row7 is not None else ()),
                *(futeq.refusals if futeq is not None else ()),
                *(monitors.refusals if monitors is not None else ()),
                *(penalty.refusals if penalty is not None else ())]

    with store.day_transaction(day, run_id):
        # The markers first: a status that changed since the last run fails here, loudly.
        if monitors is not None:
            store.record_stage_ran(day, RefusalStage.MONITORS, monitors.status)
        if row6 is not None:
            store.record_stage_ran(day, RefusalStage.ROW6, row6.status)
        if row7 is not None:
            store.record_stage_ran(day, RefusalStage.ROW7, row7.status)
        if futeq is not None:
            store.record_stage_ran(day, RefusalStage.FUTEQ, futeq.status)
        if penalty is not None:
            store.record_stage_ran(day, RefusalStage.PENALTY, penalty.status)

        store.record_measurements(results.measurements,
                                  input_sha256=results.combineoi_sha256)
        store.record_reconciliation(results.reconciliation,
                                    input_sha256=results.combineoi_sha256)
        if results.official is not None:
            store.record_official(day, results.official,
                                  input_sha256=results.ban_list_sha256)
        if results.next_day is not None and results.forecasts:
            store.record_forecast(results.next_day, results.forecasts,
                                  input_sha256=results.combineoi_sha256)
        # Row 6: an empty CHECKED writes its marker and no rows; record_row6_checks()
        # refuses an empty tuple.
        if row6 is not None and row6.status is StageStatus.CHECKED and row6.checks:
            store.record_row6_checks(row6.checks)
        # Row 7: only CHECKED has a non-empty result; FLAT's is empty and record_row7()
        # refuses it.
        if row7 is not None and row7.status is StageStatus.CHECKED:
            store.record_row7(row7.result)
        # FutEq OI: only CHECKED has a result; REFUSED writes its marker and its refusal.
        if futeq is not None and futeq.status is StageStatus.CHECKED:
            store.record_futeq(futeq.result)
        if monitors is not None and monitors.status is StageStatus.CHECKED and monitors.findings:
            store.record_monitor_findings(day, monitors.findings)
        # The penalty stage: only CHECKED has entries; an empty write is refused by design.
        if penalty is not None and penalty.status is StageStatus.CHECKED:
            if penalty.result.penalties or penalty.result.not_priced:
                store.record_penalties(penalty.result)
            if penalty.bases:
                store.record_row6_bases(penalty.bases)
            if penalty.bases_not_valued:
                store.record_row6_not_valued(day, penalty.bases_not_valued)
        if refusals:
            store.record_refusals(refusals)


def write_monitors_only(store: BanStateStore, day: dt.date, run_id: str,
                        outcome: MonitorsOutcome) -> None:
    """A run refused after the monitors ran stores only their marker, findings and own
    refusal (#030 item 1 and its addendum), so the report can show what they saw. One
    transaction, like write_day()."""
    with store.day_transaction(day, run_id):
        store.record_stage_ran(day, RefusalStage.MONITORS, outcome.status)
        if outcome.refusals:
            store.record_refusals(outcome.refusals)
        if outcome.findings:
            store.record_monitor_findings(day, outcome.findings)


# ---------------------------------------------------------------- the run

def _alert(day: dt.date, paths: RunPaths) -> None:
    """D's evening alert, after the run's outcome is written (#033 item 9). It never fails or
    changes the run: send_for_day() records its own failures, and anything else is swallowed
    here, because the run's outcome is already in the run log."""
    try:
        alerts.send_for_day(day, paths)
    except Exception:          # noqa: BLE001 - an alert must never fail the run (#033 item 11)
        pass


def run_day(day: dt.date, paths: RunPaths | None = None) -> RunOutcome:
    """Run trading day D, then send its alert. Returns COMPLETED or REFUSED; logs FAILED, sends
    its alert and re-raises.

    Raises RunInProgressError, unlogged and with no alert, if another run holds the lock:
    start_run needs the lock, so main reports it as a refusal instead.
    """
    paths = paths or RunPaths.default()
    try:
        outcome = _run_day(day, paths)
    except RunInProgressError:
        raise
    except Exception:
        _alert(day, paths)
        raise
    _alert(day, paths)
    return outcome


def _run_day(day: dt.date, paths: RunPaths) -> RunOutcome:
    """run_day() without the alert: the run itself, as #019 describes it."""
    rules = load_rules(paths.rules, warn=False)
    calendar = load_calendar(paths.calendar)
    commit, dirty = code_version()

    prev = previous_day_or_none(calendar, day)
    before = previous_day_or_none(calendar, prev) if prev is not None else None
    with RunLock(paths.lock) as lock, BanStateStore(paths.store, calendar) as store:
        run = store.start_run(
            day, lock=lock,
            input_checksums=input_checksums(paths, day, prev, before),
            code_version=commit, dirty=dirty,
            rules_checksum=_sha256(paths.rules),
            calendar_checksum=_sha256(paths.calendar),
            rules_status={**rules_status_of(rules),
                          # At run time (#031 addendum item 3); never raises (item 4).
                          "under_review": list(under_review_now(paths.circulars, paths.reading,
                                                                tuple(rules)))},
        )
        try:
            date_gate(calendar, day)
            results = compute_day(paths, day, calendar, rules)   # in memory only
            write_day(store, day, run.run_id, results)
        except RunRefused as refused:
            # The monitors' outcome first, when they ran before the refusal, then the refusal
            # (#030 item 1 and its addendum). A failure storing it is a real failure, logged
            # as one.
            if refused.monitors is not None:
                try:
                    write_monitors_only(store, day, run.run_id, refused.monitors)
                except Exception as exc:
                    store.finish_run(run.run_id, RunOutcome.FAILED,
                                     f"{type(exc).__name__}: {exc}", lock=lock)
                    raise
            store.finish_run(run.run_id, RunOutcome.REFUSED, str(refused), lock=lock)
            return RunOutcome.REFUSED
        except Exception as exc:
            # The day transaction has rolled back. The run log survives.
            store.finish_run(run.run_id, RunOutcome.FAILED,
                             f"{type(exc).__name__}: {exc}", lock=lock)
            raise
        store.finish_run(run.run_id, RunOutcome.COMPLETED, "", lock=lock)
        return RunOutcome.COMPLETED


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m sentinel.runner YYYY-MM-DD", file=sys.stderr)
        return 1
    day = dt.date.fromisoformat(argv[1])
    try:
        outcome = run_day(day)
    except RunInProgressError:
        # A refusal, not a crash (#019 decision 6). Not logged: start_run
        # needs the lock, which another run holds.
        print(f"REFUSED {day}: another run in progress", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"FAILED {day}: {exc}", file=sys.stderr)
        return 1
    print(f"{outcome.name} {day}")
    return 0 if outcome is RunOutcome.COMPLETED else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
