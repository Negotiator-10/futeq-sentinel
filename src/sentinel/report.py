"""The daily report for trading day D, rendered from the store and the run log only (#019 item 8).

Nothing here recomputes a run. Every figure comes from what the run for D stored, so the same
store always renders the same report, and a crash after the run committed costs nothing. The
two judgements the report makes - which scrips disagree with NSE's flag, and how far each
in-band scrip is from the line that applies to it - are rule logic and Chintamani wrote them:
`flag_disagreements()` and `watchlist()` below. Everything else is layout.

Sections, in #019's order:

    1. Refusals            every refusal record for D, by stage
    2. Flag disagreements  NSE's T+1 flag on D's rows against the run's forecast for D+1
    3. Row 6 breaches      accounts that increased FutEq delta in a banned scrip, with each
                           breach's base valued at D's CM close, never a penalty (#033)
    4. Row 7               entity limits: breaches with cause and excess, scrips not checked
                           and the holders they affected (added 12 Nov 2026, #022); the
                           FAQ 16 penalties and their totals by cause (#033)
    5. Tomorrow's ban      the forecast for the next trading day
    6. Watchlist           the 80-95% band, with distance to the line that applies (item 9)
    7. Checks passed       reconciliation: the residual count, not the range (item 10)
    8. FutEq OI            NSE's published FutEq OI against the bound from public data: inside
                           n of N, the one-side count, the netting share's spread, every break
                           with its first cause (added 17 Nov 2026, #027)
    9. Data-quality        every monitor finding, grouped REFUSE, ALERT, NOTICE, with its
       monitors            monitor, stock and reason (added 18 Nov 2026, #029, #030)
       Audit footer        the run log: code, checksums, rules status, inputs, times

A refused section says "Refused:" and why. It is never left out and never shown as zero: row 6
or row 7 refused for want of a book is not "0 breaches".

Rows 6 and 7 and the FutEq OI stage are read through their stage markers (#023). No marker and no rows is "Not run".
A marker's rows are rebuilt into the stage's outcome type, `Row6Outcome` or `Row7Outcome`, and
if it refuses them, or there are rows with no marker, the section says "Inconsistent:" with the
reason, section 1 lists it, and the rest of the report still renders.

The same blocks are written two ways (#034): Markdown, and one self-contained HTML page with a
one-screen summary and a contents list above the sections, every missing result boxed.

Usage:  python -m sentinel.report 2026-11-04        writes reports/2026-11-04.md and .html
Exit codes: 0 written, 2 refused (D not run, or its run did not complete), 1 error.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from pathlib import Path

from sentinel.calendar import ChainUnverifiedError, UnknownDateError, load_calendar
from sentinel.circulars import header_lines, review_lines
from sentinel.engine import headroom_shares, utilisation
from sentinel.monitor_config import MonitorConfigError, load_monitor_config
from sentinel.monitor_types import Level, Monitor
from sentinel.parsers import MwplRow
from sentinel.report_doc import (
    ASSUMED_ANCHOR, Blank, Heading, Item, Line, Missing, Page, Rule, Section, State, SummaryRow,
    Table, html_page, markdown, markdown_lines,
)
from sentinel.rules import Rules, load_rules
from sentinel.engine import LimitCause
from sentinel.runner import (
    REPO_ROOT, FutEqOutcome, MonitorsOutcome, PenaltyOutcome, Row6Outcome, Row7Outcome, RunPaths,
)
from sentinel.store import (
    BanStateStore, Refusal, RefusalStage, RunOutcome, RunRecord, StageStatus,
)

__all__ = [
    "FlagComparison", "Disagreement", "NotCompared", "flag_disagreements",
    "WatchState", "WatchEntry", "watchlist",
    "ReportRefused", "render", "write_report", "main", "rupees",
]


def rupees(amount: Decimal) -> str:
    """Rupees and paise in Indian grouping: Rs 1,23,45,678.91. The store keeps the exact figure;
    only the display is rounded to the paisa, half up (#033 item 3)."""
    paise = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole, frac = f"{paise:.2f}".split(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"Rs {sign}{whole}.{frac}"

GOVERNS = "NSE's determination governs; the engine's figure is under investigation."
NOT_REPRODUCIBLE = "uncommitted changes when it ran, so this report is not reproducible"


# == The two judgements: Chintamani's ======================================================


@dataclass(frozen=True)
class Disagreement:
    isin: str
    symbol: str
    nse_flag: bool        # NSE's "No Fresh Positions" on D's row: its declaration for D+1
    forecast: bool        # the run's forecast for D+1


@dataclass(frozen=True)
class NotCompared:
    isin: str
    symbol: str
    why: str              # e.g. "forecast refused", "no row in D's combineoi"


@dataclass(frozen=True)
class FlagComparison:
    disagreements: tuple[Disagreement, ...]
    not_compared: tuple[NotCompared, ...]
    agreed: int


def flag_disagreements(
    rows: tuple[MwplRow, ...],
    forecasts: Mapping[str, tuple[str, bool | None]],
) -> FlagComparison:
    """Compare NSE's own next-day declaration with our stored forecast.

    For each scrip, NSE's `no_fresh_positions` flag in D's combineoi is its
    declaration for D+1; the runner's forecast for D+1 is ours. The engine
    never reads the flag to compute anything, so the comparison is clean.

    "Not compared", never counted as agreeing:
      - a refused forecast: the ISIN is missing from `forecasts`, or its
        stored forecast is None;
      - a forecast with no row in D's combineoi.

    Output is in symbol order, for the reader.
    """
    nse_flag = {r.isin: (r.symbol, r.no_fresh_positions) for r in rows}

    agreed = 0
    disagreements = []
    not_compared = []

    def symbol_of(isin: str) -> str:
        if isin in nse_flag:
            return nse_flag[isin][0]
        return forecasts[isin][0]

    for isin in sorted(set(nse_flag) | set(forecasts), key=symbol_of):
        ours = forecasts.get(isin)            # always (symbol, forecast) when present
        if ours is None or ours[1] is None:
            # A refused forecast: absence is stated, never counted as agreement.
            not_compared.append(NotCompared(isin, symbol_of(isin), "forecast refused"))
            continue
        if isin not in nse_flag:
            not_compared.append(
                NotCompared(isin, symbol_of(isin), "no row in D's combineoi"))
            continue

        symbol, nse_banned = nse_flag[isin]
        if ours[1] == nse_banned:
            agreed += 1
        else:
            disagreements.append(Disagreement(
                isin=isin, symbol=symbol, nse_flag=nse_banned, forecast=ours[1]))

    return FlagComparison(
        disagreements=tuple(disagreements),
        not_compared=tuple(not_compared),
        agreed=agreed,
    )


class WatchState(Enum):
    BANNED = "banned"     # in ban on D: the 80% exit applies
    FREE = "free"         # not in ban on D: the 95% entry applies
    UNKNOWN = "unknown"   # D's official state missing: both lines shown, neither assumed


@dataclass(frozen=True)
class WatchEntry:
    isin: str
    symbol: str
    utilisation: float              # a fraction: 0.8051, not 80.51
    state: WatchState
    points_to_exit: float | None    # BANNED or UNKNOWN: percentage points above the 80% exit
    must_fall_by: float | None      # BANNED or UNKNOWN: shares OI must fall to reach the exit
    points_to_entry: float | None   # FREE or UNKNOWN: percentage points below the 95% entry
    headroom: float | None          # FREE or UNKNOWN: our exact headroom to the entry, shares
    nse_headroom: int | None        # NSE's published headroom for the row, if it has one


ENTRY_KEY = "single_stock.ban.entry_utilisation"
EXIT_KEY = "single_stock.ban.exit_utilisation"


def watchlist(
    rows: tuple[MwplRow, ...],
    official: Mapping[str, bool] | None,
    rules: Rules,
) -> tuple[WatchEntry, ...]:
    """Every scrip in the band where yesterday's state decides tomorrow:
    above the exit line and not above the entry line.

    Each entry gives the distance to the line that applies to it:
      - BANNED: to the exit, as how much OI must fall ("must fall by").
        Falling by exactly that lands on the exit line, which releases,
        because exit is "at or below".
      - FREE: to the entry, as our exact headroom, the figure the
        reconciliation compares with NSE's truncated one.
      - UNKNOWN (D's ban list missing, or no official value for the
        scrip): both distances, rather than guessing a line.

    Thresholds and their directions come from rules.yaml, never literals.
    """
    entry = Decimal(str(rules.value(ENTRY_KEY)))
    exit_ = Decimal(str(rules.value(EXIT_KEY)))
    entries = []

    for r in sorted(rows, key=lambda r: r.symbol):
        u = utilisation(r.futeq_oi, r.mwpl)
        if rules.compare(ENTRY_KEY, u) or rules.compare(EXIT_KEY, u):
            continue                       # outside the band: tomorrow is already decided

        in_ban = None if official is None else official.get(r.isin)
        if in_ban is None:
            state = WatchState.UNKNOWN
        elif in_ban:
            state = WatchState.BANNED
        else:
            state = WatchState.FREE

        to_exit = state is not WatchState.FREE      # banned or unknown
        to_entry = state is not WatchState.BANNED   # free or unknown

        entries.append(WatchEntry(
            isin=r.isin,
            symbol=r.symbol,
            utilisation=u,
            state=state,
            points_to_exit=(u - exit_) * 100 if to_exit else None,
            must_fall_by=r.futeq_oi - exit_ * r.mwpl if to_exit else None,
            points_to_entry=(entry - u) * 100 if to_entry else None,
            headroom=headroom_shares(r, rules) if to_entry else None,
            nse_headroom=r.headroom_shares,          # None for a barred row
        ))

    return tuple(entries)


# == Layout =================================================================================


class ReportRefused(Exception):
    """No report for D: it was not run, or its latest run neither completed nor refused."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pct(fraction: float) -> str:
    return f"{fraction * 100:.2f}%"


def _shares(x: float) -> str:
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.4f}"


def _whole_stage(refusals: tuple[Refusal, ...], stage: RefusalStage) -> Refusal | None:
    return next((r for r in refusals if r.stage is stage and r.subject == ""), None)


def _report_run(store: BanStateStore, day: dt.date) -> RunRecord:
    """The run the report describes: the latest COMPLETED one, else a REFUSED one."""
    completed = store.last_completed_run(day)
    if completed is not None:
        return completed
    runs = store.runs_for(day)
    if not runs:
        raise ReportRefused(f"{day} has not been run: there is no run for it in the run log")
    latest = runs[-1]
    if latest.outcome is RunOutcome.REFUSED:
        return latest
    raise ReportRefused(
        f"{day} has no completed run; its latest run {latest.run_id[:8]} is "
        f"{latest.outcome.value}{': ' + latest.reason if latest.reason else ''}"
    )


NOT_RUN = "Not run: no record that this stage ran."
ROW6_FLAT = "Nothing held: the book was flat yesterday and today."
ROW7_FLAT = "Nothing held: the book was flat today."
ROW6_NONE_HELD = ("None: no account held a banned scrip yesterday or today, so there was "
                  "nothing to check.")


@dataclass(frozen=True)
class StageView:
    """What the store says about one marked stage on D (#023). Exactly one of three:
    `outcome` set (the stage ran and its rows agree with its marker), `inconsistent` set (they
    do not, or there are rows with no marker), or neither (not run)."""

    stage: RefusalStage
    outcome: Row6Outcome | Row7Outcome | FutEqOutcome | MonitorsOutcome | None = None
    inconsistent: str = ""


def _rebuild(day: dt.date, stage: RefusalStage, status: StageStatus | None, rows,
             refusals: tuple[Refusal, ...]) -> StageView:
    """Rebuild a stage's outcome from its marker, its rows and its own refusals (#023 item 8).

    `rows` is row 6's tuple of ReductionCheck or row 7's EntityLimitResult, as the store reads
    them back. They are passed as they are, except that a REFUSED marker with no rows passes
    None, which is what a refused outcome holds. Whatever the outcome type refuses is the
    "Inconsistent:" text, so the invariants live in one place and the report cannot drift from
    them. The report never picks a side: an inconsistent stage shows none of its rows."""
    mine = tuple(r for r in refusals if r.stage is stage)
    if stage is RefusalStage.PENALTY:
        # rows is (PenaltyResult, bases, not valued), as the store reads them back (#033).
        result, bases, not_valued = rows
        count = (len(result.penalties) + len(result.not_priced) + len(bases) + len(not_valued))
        if status is None:
            if count or mine:
                return StageView(stage, inconsistent=(
                    f"no stage_ran marker, but {count} row(s) and {len(mine)} refusal(s) "
                    f"are stored"))
            return StageView(stage)
        try:
            if status is StageStatus.REFUSED and not count:
                outcome = PenaltyOutcome(day, status, None, None, mine)
            else:
                outcome = PenaltyOutcome(day, status, result, bases, mine, not_valued)
            return StageView(stage, outcome=outcome)
        except (TypeError, ValueError) as err:
            return StageView(stage, inconsistent=str(err))
    if stage is RefusalStage.ROW6:
        count, outcome_type = len(rows), Row6Outcome
    elif stage is RefusalStage.MONITORS:
        count, outcome_type = len(rows), MonitorsOutcome
    elif stage is RefusalStage.FUTEQ:
        count = 0 if rows is None else len(rows.checks) + len(rows.not_computed)
        outcome_type = FutEqOutcome
    else:
        count, outcome_type = len(rows.checks) + len(rows.not_checked), Row7Outcome
    if status is None:
        if count or mine:
            return StageView(stage, inconsistent=(
                f"no stage_ran marker, but {count} check row(s) and {len(mine)} refusal(s) "
                f"are stored"))
        return StageView(stage)
    held = None if status is StageStatus.REFUSED and not count else rows
    try:
        return StageView(stage, outcome=outcome_type(day, status, held, mine))
    except (TypeError, ValueError) as err:
        return StageView(stage, inconsistent=str(err))


def _unsettled(view: StageView) -> tuple[State, str] | None:
    """The state and the line for a stage that did not reach a result to show, else None."""
    if view.inconsistent:
        return State.INCONSISTENT, f"Inconsistent: {view.inconsistent}."
    if view.outcome is None:
        return State.NOT_RUN, NOT_RUN
    if view.outcome.status is StageStatus.REFUSED:
        return State.REFUSED, f"Refused: {view.outcome.refusals[0].reason}."
    return None


def _missing_section(number: int, title: str, view: StageView) -> Section | None:
    """A whole section whose stage did not reach a result: its one line, boxed."""
    unsettled = _unsettled(view)
    if unsettled is None:
        return None
    state, line = unsettled
    return Section(number, title, state, (Blank(), Missing(state.value, (Line(line),)), Blank()),
                   line)


def render(day: dt.date, paths: RunPaths | None = None) -> str:
    """The report for D, as Markdown. Raises ReportRefused when there is nothing to report."""
    return markdown(build(day, paths))


def render_html(day: dt.date, paths: RunPaths | None = None, *, note: str = "") -> str:
    """The report for D as one self-contained HTML page (#034): the same blocks as the
    Markdown, with the summary and the contents above them. `note` is a boxed line at the top,
    for the synthetic samples only. Raises ReportRefused when there is nothing to report."""
    return html_page(build_page(day, paths, note=note))


def build(day: dt.date, paths: RunPaths | None = None) -> tuple:
    """The report for D as one document structure (#034 item 8), which every writer is given.
    Raises ReportRefused when there is nothing to report."""
    head, body, _summary, _title = _assemble(day, paths)
    return tuple(head + body)


def build_page(day: dt.date, paths: RunPaths | None = None, *, note: str = "") -> Page:
    """The HTML page's parts: the same head and body blocks as `build()`, and the summary."""
    head, body, summary, title = _assemble(day, paths)
    return Page(title=title, summary=summary, blocks=tuple(body), head=tuple(head), note=note)


def _assemble(day: dt.date, paths: RunPaths | None):
    """(head blocks, body blocks, summary rows, title) for D, from the store and run log."""
    paths = paths or RunPaths.default()
    calendar = load_calendar(paths.calendar)
    rules = load_rules(paths.rules, warn=False)
    title = f"FutEq Sentinel report: {day}"
    with BanStateStore(paths.store, calendar) as store:
        run = _report_run(store, day)
        runs = store.runs_for(day)
        circulars = _circulars(day, run, paths, calendar, rules)
        boxed, circulars_row = _circular_judgement(day, paths, calendar, rules, circulars)
        if run.outcome is RunOutcome.REFUSED:
            status = store.stages_ran(day).get(RefusalStage.MONITORS)
            refused = Line(f"**The run for {day} was refused:** {run.reason}")
            sections: dict[int, Section] = {}
            if status is None:
                body = [Missing("refused", (refused, Blank(),
                                            Line("Nothing was computed or stored for this date.")))]
            else:
                # Refused by item 4 (#030 item 1): the monitors' findings are all that was kept.
                view = _rebuild(day, RefusalStage.MONITORS, status, store.monitor_findings(day),
                                store.refusals(day))
                sections[9] = _monitors_section(view)
                body = [Missing("refused", (refused, Blank(), Line(
                            "Nothing else was computed or stored for this date."))),
                        Blank(), sections[9]]
            head = _header(day, run, None, circulars, boxed)
            body += [Blank()] + _footer(run, runs, paths, None, store.alert_records(day))
            summary = _summary_rows(run, None, circulars_row, sections, None)
            return head, body, summary, title

        try:
            next_day: dt.date | None = calendar.next_trading_day(day)
        except (UnknownDateError, ChainUnverifiedError):
            next_day = None
        rows = store.measurements(day)
        refusals = store.refusals(day)
        official_d = {i: o for i, _s, _f, o in store.scored_forecasts(day) if o is not None}
        official = official_d if _whole_stage(refusals, RefusalStage.OFFICIAL_STATE) is None else None
        forecasts = ({} if next_day is None else
                     {i: (s, f) for i, s, f, _o in store.scored_forecasts(next_day)})
        symbol_of = {r.isin: r.symbol for r in rows}

        ran = store.stages_ran(day)
        views = {
            RefusalStage.ROW6: _rebuild(day, RefusalStage.ROW6, ran.get(RefusalStage.ROW6),
                                        store.row6_checks(day), refusals),
            RefusalStage.ROW7: _rebuild(day, RefusalStage.ROW7, ran.get(RefusalStage.ROW7),
                                        store.row7_result(day), refusals),
            RefusalStage.FUTEQ: _rebuild(day, RefusalStage.FUTEQ, ran.get(RefusalStage.FUTEQ),
                                         store.futeq_result(day), refusals),
            RefusalStage.MONITORS: _rebuild(day, RefusalStage.MONITORS,
                                            ran.get(RefusalStage.MONITORS),
                                            store.monitor_findings(day), refusals),
            RefusalStage.PENALTY: _rebuild(day, RefusalStage.PENALTY,
                                           ran.get(RefusalStage.PENALTY),
                                           (store.penalty_result(day), store.row6_bases(day),
                                            store.row6_not_valued(day)), refusals),
        }

        head = _header(day, run, next_day, circulars, boxed)
        sections = {s.number: s for s in (
            _refusals(refusals, symbol_of, views),
            _flags(rows, forecasts, refusals),
            _row6_section(views[RefusalStage.ROW6], symbol_of, views[RefusalStage.PENALTY]),
            _row7_section(views[RefusalStage.ROW7], symbol_of, views[RefusalStage.PENALTY]),
            _tomorrow(next_day, forecasts, refusals, symbol_of),
            _watch(rows, official, rules),
            _checks(store.reconciliation(day)),
            _futeq_section(views[RefusalStage.FUTEQ], symbol_of),
            _monitors_section(views[RefusalStage.MONITORS]),
        )}
        body = [sections[n] for n in sorted(sections)]          # #019's order is the numbers'
        body += _footer(run, runs, paths, next_day, store.alert_records(day))
        summary = _summary_rows(run, next_day, circulars_row, sections,
                                views[RefusalStage.PENALTY])
    return head, body, summary, title


def _target(run: RunRecord, next_day: dt.date | None) -> str:
    return (f"forecast for {next_day}" if next_day else "no forecast date"
            ) if run.outcome is RunOutcome.COMPLETED else "nothing forecast"


def _header(day: dt.date, run: RunRecord, next_day: dt.date | None,
            circulars: list[str], boxed: Mapping[str, str] = {}) -> list:
    out = [Heading(1, f"FutEq Sentinel report: {day}"), Blank(),
           Line(f"Run `{run.run_id[:8]}` {run.outcome.value}, {_target(run, next_day)}."),
           Blank()]
    # The circular watcher's lines, on every page, before any section (#031 item 5). A stale
    # source and an unknown review are boxed in HTML, above the summary (#034 item 5 (d)).
    for line in circulars:
        block = Line(line)
        out += [Missing(boxed[line], (block,)) if line in boxed else block, Blank()]
    return out


UNKNOWN_REVIEW = "**Under review in this run: unknown**"


def _plain(text: str) -> str:
    return text.replace("**", "").replace("`", "")


def _circular_judgement(day: dt.date, paths: RunPaths, calendar, rules,
                        lines: list[str]) -> tuple[dict[str, str], SummaryRow]:
    """Which header lines are boxed, and the summary's circulars row (#034 item 5 (d)).

    A line is "stale" when the alert treats its source as STALE (#033 E8), which includes an
    unreadable or unjudgeable check log; "unknown" when the run could not read what was under
    review. Both come from the same states the alert uses, so the two never disagree."""
    from sentinel.alerts import _circular_states
    from sentinel.circulars import StalenessStatus
    boxed = {line: "unknown" for line in lines if line.startswith(UNKNOWN_REVIEW)}
    header = [line for line in lines if not _plain(line).startswith("Under review in this run")]
    unknown = "; under review: unknown" if boxed else ""
    try:
        states = _circular_states(day, paths, calendar, rules)
    except MonitorConfigError:
        boxed.update({line: "stale" for line in header})       # not judged is never fine
        return boxed, SummaryRow("Circulars", "stale", _plain(" ".join(header)) + unknown)
    stale = [s for s in states if s.status is StalenessStatus.STALE]
    boxed.update({s.line: "stale" for s in stale if s.line in lines})
    if stale:
        names = [s.source for s in stale]
        detail = (f"not checked: {', '.join(names)}" if "circular log" not in names
                  else _plain(stale[0].line))
        return boxed, SummaryRow("Circulars", "stale", detail + unknown)
    if all(s.status is StalenessStatus.NOT_TRACKED for s in states):
        return boxed, SummaryRow("Circulars", "not tracked", _plain(header[0]) + unknown)
    return boxed, SummaryRow("Circulars", "current", _plain(" ".join(header)) + unknown)


SUMMARY_FROM_SECTIONS = (("NSE's ban list", 2), ("Tomorrow's ban", 5), ("Row 6 breaches", 3),
                         ("Row 7 breaches", 4))


def _summary_rows(run: RunRecord, next_day: dt.date | None, circulars: SummaryRow,
                  sections: Mapping[int, Section], penalty: StageView | None
                  ) -> tuple[SummaryRow, ...]:
    """The one-screen summary (#034 item 3 and the addendum). Each row's state is its section's
    own state and its detail the section's own line, never a count of its own; a row whose
    section is not there says "not run" and why."""
    refused_run = run.outcome is RunOutcome.REFUSED
    why_not = "the run was refused" if refused_run else "no section was built"

    def from_section(item: str, number: int) -> SummaryRow:
        s = sections.get(number)
        if s is None:
            return SummaryRow(item, State.NOT_RUN.value, why_not)
        return SummaryRow(item, s.state.value, s.detail)

    rows = [SummaryRow("Run", run.outcome.value.lower(),
                       (run.reason or "no reason recorded") if refused_run
                       else _target(run, next_day)),
            circulars]
    rows += [from_section(item, n) for item, n in SUMMARY_FROM_SECTIONS]
    rows.append(_penalty_summary(penalty, why_not))
    rows += [from_section("Refusals", 1), from_section("Data-quality monitors", 9)]
    return tuple(rows)


def _penalty_summary(view: StageView | None, why_not: str) -> SummaryRow:
    """The penalties' row: the totals by cause, marked ASSUMED (#034 item 5 (c))."""
    item = "Penalties"
    if view is None:
        return SummaryRow(item, State.NOT_RUN.value, why_not)
    unsettled = _unsettled(view)
    if unsettled is not None:
        state, line = unsettled
        return SummaryRow(item, state.value, line)
    result = view.outcome.result
    if not result.penalties and not result.not_priced:
        return SummaryRow(item, State.NOTHING_FOUND.value, "nothing priced")
    detail = (f"active {rupees(result.total(LimitCause.ACTIVE))}; passive "
              f"{rupees(result.total(LimitCause.PASSIVE))}; unknown "
              f"{rupees(result.total(LimitCause.UNKNOWN))}")
    if result.not_priced:
        detail += f"; not priced: {len(result.not_priced)}"
    return SummaryRow(item, State.SHOWN.value, detail, mark=True)


def _circulars(day: dt.date, run: RunRecord, paths: RunPaths, calendar, rules) -> list[str]:
    """Each source's staleness as of D, from the check log now (#031 item 5), and what the run
    recorded as under review when it started (#031 addendum item 3)."""
    rule_paths = tuple(rules)
    try:
        cfg = load_monitor_config(paths.monitors_config)
        lines = header_lines(day, calendar, paths.circulars, rule_paths=rule_paths,
                             tracked_from=cfg.value("circulars.tracked_from"),
                             warn_after=cfg.value("circulars.warn_after_sessions"))
    except MonitorConfigError as err:
        lines = [f"Circulars: not judged ({err})."]
    return lines + review_lines(run.rules_status.get("under_review", ()), paths.circulars,
                                rule_paths)


def _refusals(refusals: tuple[Refusal, ...], symbol_of: Mapping[str, str],
              views: Mapping[RefusalStage, StageView]) -> Section:
    """Every refusal for D, by stage. A marked stage that is inconsistent comes first, since
    the store contradicts itself there (#023 item 8), and one that did not run comes last."""
    title = "Refusals"
    inconsistent = [v for v in views.values() if v.inconsistent]
    not_run = [v for v in views.values() if not v.inconsistent and v.outcome is None]
    if not refusals and not inconsistent and not not_run:
        return Section(1, title, State.NOTHING_FOUND,
                       (Blank(), Line("None. Every stage ran."), Blank()), "None. Every stage ran.")
    items = []
    named = {"inconsistent": [v.stage.value for v in inconsistent], "refused": [],
             "not run": [v.stage.value for v in not_run]}
    for v in inconsistent:
        items.append(Item(f"**{v.stage.value}** inconsistent: {v.inconsistent}"))
    for stage in RefusalStage:
        mine = [r for r in refusals if r.stage is stage]
        whole = [r for r in mine if r.subject == ""]
        each = [r for r in mine if r.subject != ""]
        for r in whole:
            items.append(Item(f"**{stage.value}** refused: {r.reason}"))
            named["refused"].append(stage.value)
        if each:
            names = ", ".join(sorted(symbol_of.get(r.subject, r.subject) for r in each))
            reasons = sorted({r.reason for r in each})
            items.append(Item(f"**{stage.value}** refused for {len(each)} scrip(s): {names} "
                              f"({'; '.join(reasons)})"))
            named["refused"].append(f"{stage.value} ({len(each)} scrip(s))")
    for v in not_run:
        items.append(Item(f"**{v.stage.value}** not run: no record that this stage ran."))
    detail = "; ".join(f"{kind}: {', '.join(stages)}" for kind, stages in named.items() if stages)
    return Section(1, title, State.SHOWN, (Blank(), *items, Blank()), detail)


def _flags(rows, forecasts, refusals) -> Section:
    title = "Flag disagreements with NSE"
    stage = _whole_stage(refusals, RefusalStage.FORECAST)
    if stage is not None:
        line = f"Refused: nothing to compare, the forecast was refused ({stage.reason})."
        return Section(2, title, State.REFUSED,
                       (Blank(), Missing("refused", (Line(line),)), Blank()), line)
    comparison = flag_disagreements(rows, forecasts)
    out: list = [Blank()]
    if comparison.disagreements:
        out += [Line(f"**{len(comparison.disagreements)} disagreement(s).** {GOVERNS}"), Blank(),
                Table(("scrip", "NSE's flag for D+1", "engine's forecast"), tuple(
                    (d.symbol, "no fresh positions" if d.nse_flag else "free",
                     "banned" if d.forecast else "free") for d in comparison.disagreements)),
                Blank()]
    else:
        out.append(Line("None."))
    out.append(Line(f"{comparison.agreed} agreed; {len(comparison.not_compared)} not compared."))
    if comparison.not_compared:
        out += [Blank(), Missing("not compared", tuple(
            Item(f"not compared: {n.symbol} ({n.why})") for n in comparison.not_compared))]
    # The not-compared count always stands beside "agreed", so a skipped comparison never reads
    # as agreement (#034 addendum).
    counts = f"agreed: {comparison.agreed}; not compared: {len(comparison.not_compared)}"
    if comparison.disagreements:
        state = State.SHOWN
        detail = f"{len(comparison.disagreements)} disagreement(s); {counts}"
    else:
        state, detail = State.NOTHING_FOUND, counts
    return Section(2, title, state, (*out, Blank()), detail)


PASSIVE_OPEN = "whether a passive breach escapes the penalty is open, doubts entry 9"


def _penalty_missing(view: StageView | None, label: str) -> Missing | None:
    """"Penalties: Refused: ..." and the like when the penalty stage reached nothing to show."""
    if view is None:
        return None
    unsettled = _unsettled(view)
    if unsettled is None:
        return None
    state, line = unsettled
    return Missing(state.value, (Line(f"{label}: {line}"),))


def _row6_bases(breaches, symbol_of, view: StageView | None) -> list:
    """Row 6's base under its breaches (#033 item 1): never a rupee penalty."""
    if view is None:
        return []
    missing_line = _penalty_missing(view, "Base")
    if missing_line is not None:
        return [Blank(), missing_line]
    outcome = view.outcome
    valued = {(b.tm, b.ucc, b.isin): b for b in outcome.bases}
    missing = set(outcome.bases_not_valued)
    why = {r.subject: r.reason for r in outcome.refusals}
    intro = Line("Base, valued at D's CM close (not a penalty: row 6 is per UCC and uses "
                 "end-of-day factors, #033):")
    rows, notes = [], []
    for c in breaches:
        k = (c.tm, c.ucc, c.isin)
        if k in valued:
            b = valued[k]
            rows.append((f"{c.tm}/{c.ucc}", symbol_of.get(c.isin, c.isin), _qty(b.excess_shares),
                         rupees(b.close), rupees(b.value)))
        elif k in missing:
            notes.append(Item(f"{c.tm}/{c.ucc} {symbol_of.get(c.isin, c.isin)}: not valued: "
                              f"{why.get(c.isin, 'no CM close')}."))
    out: list = [Blank(), intro]
    if rows:
        out += [Blank(), Table(("account", "scrip", "base (shares)", "close", "value"),
                               tuple(rows))]
    if notes:
        out += [Blank(), Missing("not valued", tuple(notes))]
    return out


PENALTY_COLUMNS = ("holder", "scrip", "limits breached", "limit used", "excess", "close", "value",
                   "1%", "penalty", "bound", "cause")


def _row7_penalties(view: StageView | None, symbol_of) -> list:
    """Row 7's penalties under its breaches (#033 items 4 to 6)."""
    missing_line = _penalty_missing(view, "Penalties")
    if missing_line is not None:
        return [Blank(), missing_line]
    if view is None:
        return []
    result = view.outcome.result
    out: list = [Blank(), Line(
        "Penalties (NSE Clearing FAQ 16; the figures are assumed, #033). One per entity, "
        "stock and day, on the larger excess; NCL charges the clearing member, and each is "
        "shown against the holder whose limit it is."), Blank()]
    if result.penalties:
        out += [Table(PENALTY_COLUMNS, tuple(
            (p.holder_id, symbol_of.get(p.isin, p.isin),
             ", ".join(k.rsplit(".", 1)[-1] for k in p.limits_breached),
             p.limit_key.rsplit(".", 1)[-1], _qty(p.excess_shares), rupees(p.close),
             rupees(p.amount.value), rupees(p.amount.one_percent), rupees(p.amount.penalty),
             p.amount.bound.value, p.cause.value)
            for p in result.penalties), marked=(PENALTY_COLUMNS.index("penalty"),)), Blank()]
    # Every penalty figure is marked ASSUMED in HTML, tied to the footer (#034 item 5 (c)).
    out.append(Line(f"Totals by cause: active {rupees(result.total(LimitCause.ACTIVE))}; passive "
                    f"{rupees(result.total(LimitCause.PASSIVE))} ({PASSIVE_OPEN}); unknown "
                    f"{rupees(result.total(LimitCause.UNKNOWN))}.", mark=True))
    if result.not_priced:
        out += [Blank(), Missing("not priced", tuple(
            Item(f"{n.holder_id} {symbol_of.get(n.isin, n.isin)}: not priced: {n.reason}.")
            for n in result.not_priced))]
    return out


ROW6_TITLE = "Row 6 breaches"


def _row6_section(view: StageView, symbol_of, penalty: StageView | None = None) -> Section:
    """Row 6 (SPEC row 6). Not run, inconsistent, refused, flat, or checked (#023)."""
    missing = _missing_section(3, ROW6_TITLE, view)
    if missing is not None:
        return missing
    if view.outcome.status is StageStatus.FLAT:
        return Section(3, ROW6_TITLE, State.NOTHING_HELD, (Blank(), Line(ROW6_FLAT), Blank()),
                       ROW6_FLAT)
    checks = view.outcome.checks
    if not checks:
        return Section(3, ROW6_TITLE, State.NOTHING_FOUND,
                       (Blank(), Line(ROW6_NONE_HELD), Blank()), ROW6_NONE_HELD)
    breaches = [c for c in checks if not c.permitted]
    if not breaches:
        line = f"None: {len(checks)} account-scrip check(s), every one permitted."
        return Section(3, ROW6_TITLE, State.NOTHING_FOUND, (Blank(), Line(line), Blank()), line)
    out: list = [Blank(), Table(("account", "scrip", "baseline", "today", "reason"), tuple(
        (f"{c.tm}/{c.ucc}", symbol_of.get(c.isin, c.isin), str(c.baseline), str(c.today_delta),
         c.reason) for c in breaches))]
    count = f"{len(breaches)} of {len(checks)} check(s) breached"
    out += [Blank(), Line(f"{count}.")]
    return Section(3, ROW6_TITLE, State.SHOWN,
                   (*out, *_row6_bases(breaches, symbol_of, penalty), Blank()), count)


def _row6(view: StageView, symbol_of, penalty: StageView | None = None) -> list[str]:
    """Section 3 as Markdown lines."""
    return markdown_lines([_row6_section(view, symbol_of, penalty)])


def _qty(d: Decimal) -> str:
    """A Decimal as the engine writes it in its reasons: no exponent, no trailing zeros."""
    return f"{d.normalize():f}"


ROW7_TITLE = "Row 7: entity limits"


def _row7_section(view: StageView, symbol_of, penalty: StageView | None = None) -> Section:
    """Entity limits (SPEC row 7). Not run, inconsistent, refused, flat, or checked, never
    merged. A flat book and a run that never reached row 7 used to look the same; the marker
    tells them apart now (#023, settling #022's follow-up 4a)."""
    missing = _missing_section(4, ROW7_TITLE, view)
    if missing is not None:
        return missing
    if view.outcome.status is StageStatus.FLAT:
        return Section(4, ROW7_TITLE, State.NOTHING_HELD, (Blank(), Line(ROW7_FLAT), Blank()),
                       ROW7_FLAT)
    # CHECKED: Row7Outcome guarantees a non-empty result and one refusal per no-MWPL scrip.
    result = view.outcome.result
    per_scrip = {r.subject: r.reason for r in view.outcome.refusals}
    checks, not_checked = result.checks, result.not_checked

    out: list = [Blank()]
    breaches = result.breaches
    if breaches:
        state = State.SHOWN
        out += [Line(f"**{len(breaches)} breach(es).**"), Blank(),
                Table(("holder", "scrip", "limit", "gross FutEq", "limit (shares)", "excess",
                       "cause", "reason"), tuple(
                    (c.holder_id, symbol_of.get(c.isin, c.isin), c.limit_key.rsplit(".", 1)[-1],
                     _qty(c.gross_futeq), _qty(c.limit_shares), _qty(c.excess_shares),
                     c.cause.value, c.reason) for c in breaches))]
        detail = f"{len(breaches)} of {len(checks)} check(s) breached"
        out += [Blank(), Line(f"{detail}.")]
        out += _row7_penalties(penalty, symbol_of)
    elif checks:
        state = State.NOTHING_FOUND
        detail = f"None: {len(checks)} check(s), every one permitted."
        out.append(Line(detail))
    else:
        state = State.REFUSED
        detail = "No check could be made."
        out.append(Missing("not checked", (Line(detail),)))

    # A scrip refused for want of an MWPL: the refusal says why, row 7's table says who.
    affected: dict[str, list[str]] = {}
    for n in not_checked:
        affected.setdefault(n.isin, []).append(
            f"{n.holder_id} ({n.limit_key.rsplit('.', 1)[-1]})")
    isins = sorted(set(affected) | set(per_scrip), key=lambda i: symbol_of.get(i, i))
    if isins:
        items = []
        for isin in isins:
            why = per_scrip.get(isin) or "; ".join(
                sorted({n.reason for n in not_checked if n.isin == isin}))
            who = ", ".join(sorted(affected.get(isin, []))) or "no holder recorded"
            items.append(Item(f"{symbol_of.get(isin, isin)}: {why}. Holders: {who}."))
        out += [Blank(), Missing("not checked", (Line("Not checked:"), Blank(), *items))]
        detail += f"; not checked: {len(isins)} scrip(s)"
    return Section(4, ROW7_TITLE, state, (*out, Blank()), detail)


def _row7(view: StageView, symbol_of, penalty: StageView | None = None) -> list[str]:
    """Section 4 as Markdown lines."""
    return markdown_lines([_row7_section(view, symbol_of, penalty)])


def _share(d: Decimal) -> str:
    return f"{d:.4f}"


FUTEQ_TITLE = "FutEq OI from public data"


def _futeq_section(view: StageView, symbol_of) -> Section:
    """FutEq OI from public data (#026, #027 item 3). Not run, inconsistent, refused, or
    checked. A refused day says "Refused:" and why, never "Not run" and never "0 breaks"
    (#027 item 6 (a)). The full per-stock table stays in the store."""
    missing = _missing_section(8, FUTEQ_TITLE, view)
    if missing is not None:
        return missing
    result = view.outcome.result
    checks, gaps = result.checks, result.not_computed
    out: list = [Blank(), Line(
        f"Scored against the bound [0, 2 x sum(OI x |delta|) + 2 x the extra] (#026). "
        f"Rounding allowance {result.allowance} per share a side."), Blank()]
    if checks:
        inside = sum(c.inside for c in checks)
        above = sum(c.above_one_side for c in checks)
        out += [Line(f"**Inside the bound: {inside} of {len(checks)}.**"),
                Line(f"Above the one-side line: {above} of {len(checks)}.")]
        breaks = [c for c in checks if not c.inside]
        if breaks:
            state = State.SHOWN
            by_cause = Counter(c.first_cause for c in breaks)
            out += [Line("Breaks, by first cause: "
                         + "; ".join(f"{cause} {n}" for cause, n in sorted(by_cause.items()))
                         + "."), Blank(),
                    Table(("scrip", "published", "top", "extra", "netting share", "first cause"),
                          tuple((c.symbol, str(c.published), str(c.upper), str(c.extra),
                                 "-" if c.netting_share is None else _share(c.netting_share),
                                 c.first_cause) for c in breaks)),
                    Blank()]
        else:
            state = State.NOTHING_FOUND
            out.append(Line("Breaks: none."))
        ranked = sorted((c.netting_share, c.symbol) for c in checks
                        if c.netting_share is not None)
        if ranked:
            values = [v for v, _ in ranked]
            out += [Line(f"Netting share, 1 - published / (2 x sum(OI x |delta|)): min "
                         f"{_share(values[0])}, median {_share(values[(len(values) - 1) // 2])}, "
                         f"max {_share(values[-1])} ({len(values)} stock-days; "
                         f"{len(checks) - len(values)} with nothing to net)."),
                    Line("Lowest five netting shares: "
                         + ", ".join(f"{s} {_share(v)}" for v, s in ranked[:5]) + "."),
                    Line("Highest five netting shares: "
                         + ", ".join(f"{s} {_share(v)}" for v, s in ranked[-5:][::-1]) + ".")]
    else:
        state = State.REFUSED
        out.append(Missing("not computed", (Line("No stock could be scored."),)))
    detail = (f"inside the bound: {sum(c.inside for c in checks)} of {len(checks)}" if checks
              else "No stock could be scored.")
    if gaps:
        out += [Blank(), Missing("not computed", (
            Line(f"Not computed: {len(gaps)} stock(s)."), Blank(),
            *(Item(f"{g.symbol}: {g.reason}.") for g in gaps)))]
        detail += f"; not computed: {len(gaps)} stock(s)"
    return Section(8, FUTEQ_TITLE, state, (*out, Blank()), detail)


def _futeq(view: StageView, symbol_of) -> list[str]:
    """Section 8 as Markdown lines."""
    return markdown_lines([_futeq_section(view, symbol_of)])


MONITOR_NAMES = {
    Monitor.FUTEQ_JUMP: "item 2, FutEq OI jump",
    Monitor.SPIKE_REVERT: "item 3, spike and revert",
    Monitor.ROW_COUNT: "item 4, row count",
    Monitor.RESET_MWPL: "item 5, MWPL at a reset",
    Monitor.MWPL_OTHER_DAY: "item 6, MWPL on another day",
    Monitor.FO_LIST: "item 7, F&O list",
    Monitor.IMPOSSIBLE_VALUE: "item 8, impossible value",
}
MONITORS_TITLE = "Data-quality monitors"
MONITORS_HEADING = f"## 9. {MONITORS_TITLE}"
NO_FINDINGS = "No findings: every monitor looked and found nothing."


def _monitors_section(view: StageView) -> Section:
    """The data-quality monitors (#029, #030 item 5): not run, inconsistent, refused, or every
    finding, grouped REFUSE, ALERT, NOTICE, each with its monitor, stock and reason. A refused
    stage says "Refused:" and why, never "No findings"."""
    missing = _missing_section(9, MONITORS_TITLE, view)
    if missing is not None:
        return missing
    findings = view.outcome.findings
    if not findings:
        return Section(9, MONITORS_TITLE, State.NOTHING_FOUND,
                       (Blank(), Line(NO_FINDINGS), Blank()), NO_FINDINGS)
    counts = Counter(f.level for f in findings)
    detail = ", ".join(f"{level.value} {counts[level]}"
                       for level in (Level.REFUSE, Level.ALERT, Level.NOTICE))
    out: list = [Blank(), Line(f"Findings: {detail}."), Blank()]
    for level in (Level.REFUSE, Level.ALERT, Level.NOTICE):
        mine = [f for f in findings if f.level is level]
        if not mine:
            continue
        out += [Line(f"**{level.value.capitalize()}**"), Blank(),
                Table(("monitor", "stock", "reason"), tuple(
                    (MONITOR_NAMES[f.monitor], f.symbol or "the file", f.reason) for f in mine)),
                Blank()]
    return Section(9, MONITORS_TITLE, State.SHOWN, tuple(out), detail)


def _monitors(view: StageView) -> list[str]:
    """Section 9 as Markdown lines."""
    return markdown_lines([_monitors_section(view)])


TOMORROW_TITLE = "Tomorrow's ban"


def _tomorrow(next_day, forecasts, refusals, symbol_of) -> Section:
    stage = _whole_stage(refusals, RefusalStage.FORECAST)
    if stage is not None or next_day is None:
        why = stage.reason if stage is not None else "the next trading day is not settled"
        line = f"Refused: {why}."
        return Section(5, TOMORROW_TITLE, State.REFUSED, (
            Blank(), Missing("refused", (Line(line),)), Blank()), line)
    banned = sorted(s for s, f in forecasts.values() if f)
    detail = f"{next_day}: " + (", ".join(banned) if banned else "no scrip in ban")
    out: list = [Blank(), Line(f"Forecast for {next_day}: "
                               + (", ".join(banned) if banned else "no scrip in ban") + ".")]
    unforecast = [r for r in refusals if r.stage is RefusalStage.FORECAST and r.subject]
    if unforecast:
        names = ", ".join(sorted(symbol_of.get(r.subject, r.subject) for r in unforecast))
        out.append(Missing("not forecast", (Line(
            f"Not forecast: {names} - in the band with no official state for today."),)))
        detail += f"; not forecast: {len(unforecast)} scrip(s)"
    state = State.SHOWN if banned else State.NOTHING_FOUND
    return Section(5, TOMORROW_TITLE, state, (*out, Blank()), detail)


WATCH_TITLE = "Watchlist: the 80-95% band"


def _watch(rows, official, rules) -> Section:
    entries = watchlist(rows, official, rules)
    if not entries:
        return Section(6, WATCH_TITLE, State.NOTHING_FOUND,
                       (Blank(), Line("No scrip in the band."), Blank()), "No scrip in the band.")
    return Section(6, WATCH_TITLE, State.SHOWN, (Blank(), Table(
        ("scrip", "utilisation", "state", "distance"),
        tuple((e.symbol, _pct(e.utilisation), e.state.value, _distance(e)) for e in entries)),
        Blank()), f"{len(entries)} scrip(s) in the band")


def _distance(e: WatchEntry) -> str:
    parts = []
    if e.points_to_exit is not None:
        part = f"{e.points_to_exit:.2f} pts above the exit"
        if e.must_fall_by is not None:
            part += f"; must fall by {_shares(e.must_fall_by)} shares"
        parts.append(part)
    if e.points_to_entry is not None:
        part = f"{e.points_to_entry:.2f} pts below the entry"
        if e.headroom is not None:
            part += f"; headroom {_shares(e.headroom)} shares"
            if e.nse_headroom is not None:
                gap = e.headroom - e.nse_headroom
                part += (f" (NSE: {e.nse_headroom:,}, within [0, 1))" if 0 <= gap < 1 else
                         f" (NSE: {e.nse_headroom:,}, differs by {gap:.4f})")
        parts.append(part)
    return " / ".join(parts) if parts else "-"


CHECKS_TITLE = "Checks passed"


def _checks(rec) -> Section:
    if rec is None:
        line = "Refused: no reconciliation was stored for this date."
        return Section(7, CHECKS_TITLE, State.REFUSED,
                       (Blank(), Missing("refused", (Line(line),)), Blank()), line)
    head = "Reconciliation against NSE's published headroom: "
    verdict = "passed." if rec.ok else f"**FAILED** ({len(rec.failures)} failure(s))."
    out: list = [Blank(), Line(head + verdict)]
    out.append(Item(f"{rec.rows_total} rows; {rec.residual_count} headroom residual(s) checked "
                    f"in [0, 1); {rec.barred_count} barred row(s), {rec.barred_held} held above "
                    f"the exit."))
    out += [Item(f"failure: {f}") for f in rec.failures]
    state = State.NOTHING_FOUND if rec.ok else State.SHOWN
    return Section(7, CHECKS_TITLE, state, (*out, Blank()), _plain(head + verdict))


def _alert_text(records) -> str:
    """How D's evening alert went, from its latest attempt (#033 item 9)."""
    if not records:
        return "alert: none recorded"
    last = records[-1]
    if last.status == "sent":
        return f"alert: sent {last.recorded_at}"
    if last.status == "not_configured":
        return f"alert: not configured ({last.reason})"
    return f"alert: not sent ({last.reason})"


def _footer(run: RunRecord, runs, paths: RunPaths, next_day: dt.date | None,
            alert_records=()) -> list:
    out: list = [Rule(), Blank(), Heading(3, "Audit"), Blank()]
    out.append(Item(f"run `{run.run_id}`, {run.outcome.value}; trade date {run.trade_date}; "
                    f"forecast date {next_day if next_day else 'none'}"))
    out.append(Item(f"started {run.started_at}, finished {run.finished_at or 'not finished'}"))
    out.append(Item(f"code `{run.code_version}`"
                    + (f", **{NOT_REPRODUCIBLE}**" if run.dirty else ", clean")))
    rules_now = _sha256(paths.rules)
    out.append(Item(f"rules `{run.rules_checksum}`"
                    + ("" if rules_now == run.rules_checksum else
                       f" (**rules.yaml has changed since this run**: now `{rules_now}`)")))
    out.append(Item(f"calendar `{run.calendar_checksum}`"))
    assumed = run.rules_status.get("assumed", ())
    unverified = run.rules_status.get("unverified", ())
    out.append(Item(f"assumed rules, used without a citation: "
                    f"{', '.join(assumed) if assumed else 'none'}", anchor=ASSUMED_ANCHOR))
    out.append(Item(f"unverified rules, refused: {', '.join(unverified) if unverified else 'none'}"))
    review = run.rules_status.get("under_review", ())
    out.append(Item(f"rules under review, a logged circular open: "
                    f"{', '.join(review) if review else 'none'}"))
    out.append(Item(_alert_text(alert_records)))
    if run.input_checksums:
        out.append(Item("inputs:"))
        out += [Item(f"`{name}` `{sha}`", depth=1)
                for name, sha in sorted(run.input_checksums.items())]
    else:
        out.append(Item("inputs: none found"))
    others = [r for r in runs if r.run_id != run.run_id]
    if others:
        out.append(Item("other runs for this date: " + "; ".join(
            f"`{r.run_id[:8]}` {r.outcome.value} {r.started_at}" for r in others)))
    return out


def write_report(day: dt.date, paths: RunPaths | None = None, out_dir: Path | None = None) -> Path:
    """reports/D.md and, beside it, reports/D.html (#034 item 6). Returns the Markdown's path."""
    out_dir = out_dir or REPO_ROOT / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{day.isoformat()}.md"
    out.write_text(render(day, paths), encoding="utf-8", newline="\n")
    out.with_suffix(".html").write_bytes(render_html(day, paths).encode("utf-8"))
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m sentinel.report YYYY-MM-DD", file=sys.stderr)
        return 1
    day = dt.date.fromisoformat(argv[1])
    try:
        out = write_report(day)
    except ReportRefused as refused:
        print(f"REFUSED {day}: {refused}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"FAILED {day}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(out)
    print(out.with_suffix(".html"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
