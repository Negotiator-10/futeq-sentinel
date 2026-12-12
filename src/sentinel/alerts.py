"""The evening alert (Automation 3, DECISIONS.md #033 items 8 to 12): which stored results for
trading day D become an alert line, in which order.

One plain-text message per run, "nothing to alert" included (#033 C). The lines come from
`alert_conditions()`, Chintamani's; everything else here is plumbing: the inputs, read from the
store and the circular log after the run's outcome is written, and (later in this module) the
message, the duplicate check and the sender.

What #033 and its E1 to E8 fixed, so the function does not have to decide it:

* **Alerts on** (item 8): changes to the forecast ban list (entries and exits); disagreement
  with NSE's ban list, both kinds (E2): yesterday's forecast for D against D's official list,
  and NSE's flag for D+1 against the forecast for D+1; row 6 breaches; row 7 breaches with
  cause and penalty; whole-stage refusals (E3); monitor REFUSEs and ALERTs; a run REFUSED,
  FAILED or ABANDONED; a stale circular check (E8).
* **Counted, never listed:** NOTICEs and per-stock refusals (E3). The message builder counts
  them; `alert_conditions()` ignores them.
* **Dropped on purpose:** breaks older than 2 days, late files (item 8).
* **Order, worst first** (E4): `KIND_ORDER`. Within a kind, lines are sorted by their text, so
  the same results always give the same message, and the same hash (item 9).

The types are plumbing (Claude, 19 Nov 2026). `alert_conditions()` is Chintamani's.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from urllib.parse import quote

from sentinel.circulars import StalenessStatus
from sentinel.engine import EntityLimitCheck, ReductionCheck
from sentinel.monitor_types import Finding, Level
from sentinel.penalty import CAUSE_PRECEDENCE, PenaltyResult
from sentinel.store import Refusal, RunOutcome

__all__ = [
    "AlertKind", "KIND_ORDER", "Alert", "CircularState", "FlagDisagreement", "AlertInputs",
    "alert_conditions",
    "AlertSendError", "AlertStatus", "AlertOutcome", "AlertSettings", "TelegramConfig",
    "load_alert_settings", "load_telegram", "scrub", "requests_transport", "send_telegram",
    "build_message", "message_sha256", "alert_inputs", "send_for_day", "main",
]


class AlertKind(Enum):
    """What an alert line is about. Declared in #033 E4's order, worst first."""

    RUN = "run"                          # a run REFUSED or FAILED, or an earlier one ABANDONED
    NSE_DISAGREEMENT = "nse_disagreement"
    ROW7_BREACH = "row7_breach"          # one line per (holder, stock), with its penalty
    ROW6_BREACH = "row6_breach"
    STAGE_REFUSED = "stage_refused"      # whole-stage refusals only (E3)
    MONITOR_REFUSE = "monitor_refuse"
    MONITOR_ALERT = "monitor_alert"
    FORECAST_CHANGE = "forecast_change"
    CIRCULARS_STALE = "circulars_stale"


#: #033 E4: the order of the message's lines, worst first.
KIND_ORDER: tuple[AlertKind, ...] = tuple(AlertKind)


@dataclass(frozen=True)
class Alert:
    """One line of the message."""

    kind: AlertKind
    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.kind, AlertKind):
            raise TypeError(f"kind must be an AlertKind, not {type(self.kind).__name__}")
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError(f"{self.kind.value}: an alert line with no text")
        if "\n" in self.text:
            raise ValueError(f"{self.kind.value}: one line per alert, got {self.text!r}")


@dataclass(frozen=True)
class CircularState:
    """One source's circular check as of D (#031 item 5): its status and the report header's
    own line for it (E8). An unreadable or unjudgeable log is one STALE state per source,
    carrying the header's line, so it is never read as "fine"."""

    source: str                  # "NSE", "NSE Clearing" or "SEBI"
    status: StalenessStatus
    line: str


@dataclass(frozen=True)
class FlagDisagreement:
    """NSE's "No Fresh Positions" flag on D's row against the run's forecast for D+1."""

    isin: str
    nse_flag: bool
    forecast: bool


@dataclass(frozen=True)
class AlertInputs:
    """Everything an alert for D can say, read from the store after the run's outcome is
    written. On a run that is not COMPLETED, only `outcome`, `reason`, `abandoned` and
    `circulars` are filled; the rest is empty (E5)."""

    day: dt.date
    outcome: RunOutcome                  # the run just finished: COMPLETED, REFUSED or FAILED
    reason: str = ""                     # the run log's reason, empty on COMPLETED
    abandoned: int = 0                   # ABANDONED runs for D in the run log (E6)
    symbol_of: Mapping[str, str] = field(default_factory=dict)   # D's ISIN -> symbol
    official: Mapping[str, bool] | None = None    # ISIN -> in ban on D; None = D's state missing
    forecast: Mapping[str, bool] | None = None    # ISIN -> banned on D+1; None = no forecast
    scored: tuple[tuple[str, bool, bool], ...] = ()   # (ISIN, D-1's forecast for D, D's official)
    flags: tuple[FlagDisagreement, ...] = ()
    row6_breaches: tuple[ReductionCheck, ...] = ()
    row7_breaches: tuple[EntityLimitCheck, ...] = ()
    penalties: PenaltyResult = PenaltyResult(())
    penalty_refused: str | None = None   # the penalty stage's whole-stage reason, if it refused
    whole_stage_refusals: tuple[Refusal, ...] = ()
    per_stock_refusals: tuple[Refusal, ...] = ()
    findings: tuple[Finding, ...] = ()
    circulars: tuple[CircularState, ...] = ()

    def __post_init__(self) -> None:
        if self.outcome not in (RunOutcome.COMPLETED, RunOutcome.REFUSED, RunOutcome.FAILED):
            raise ValueError(f"{self.day}: an alert is for a finished run, not {self.outcome.value}")
        if (self.outcome is RunOutcome.COMPLETED) != (not self.reason):
            raise ValueError(f"{self.day}: a reason exactly when the run did not complete")
        if self.abandoned < 0:
            raise ValueError(f"{self.day}: abandoned is {self.abandoned}")
        for r in self.whole_stage_refusals:
            if r.subject != "":
                raise ValueError(f"{self.day}: {r.stage.value} {r.subject} is not a whole-stage refusal")
        for r in self.per_stock_refusals:
            if r.subject == "":
                raise ValueError(f"{self.day}: {r.stage.value} is a whole-stage refusal, not per stock")
        for c in (*self.row6_breaches, *self.row7_breaches):
            if c.permitted:
                raise ValueError(f"{self.day}: a permitted check is not a breach")


# ===========================================================================================
# YOURS TO WRITE: the alert conditions (#033 item 8, E1 to E8). Tests: tests/test_alerts.py.
# ===========================================================================================


def alert_conditions(inputs: AlertInputs) -> tuple[Alert, ...]:
    """The day's alert lines, worst first: in KIND_ORDER, and sorted by text within a kind.

    Empty means nothing to alert; the message then says so (#033 C).

    * RUN: a run REFUSED or FAILED, with its outcome and reason; and, whatever the outcome, any
      ABANDONED run for D ("an earlier run for D crashed", E6). When the run did not complete,
      only RUN and CIRCULARS_STALE lines are given (E5), whatever else the inputs hold.
    * NSE_DISAGREEMENT (E2): each `scored` row where yesterday's forecast and D's official state
      differ, a missed ban (official in ban, forecast free) or a false ban (the other way); and
      each `flags` row.
    * ROW7_BREACH (E7): one line per (holder, stock) with any breach, naming the holder, the
      stock, every limit breached (its last path part, e.g. client_nri), the larger excess, the
      penalty's cause, and the penalty in rupees (`report.rupees`); or "not priced: <reason>"
      when the stock is in `penalties.not_priced`; or "penalties refused: <reason>" when
      `penalty_refused` is set.
    * ROW6_BREACH: each breach, with its account (tm/ucc), stock and reason.
    * STAGE_REFUSED: each whole-stage refusal, with its stage and reason (E3). Per-stock
      refusals are counted elsewhere, never listed here.
    * MONITOR_REFUSE and MONITOR_ALERT: each REFUSE and ALERT finding, with its stock (or "the
      file" when it names none) and reason. NOTICEs are counted elsewhere.
    * FORECAST_CHANGE: each stock entering the ban (free on D, banned on D+1) and each one
      leaving it (banned on D, free on D+1), using "enters" and "exits". With no official state
      for D (E1): one line saying the forecast changes were not judged because D's official
      ban state is missing, naming every stock forecast banned for D+1. With no forecast: none.
    * CIRCULARS_STALE (E8): each STALE source's line, as given. NOT_TRACKED and CURRENT: none.

    Stocks are named by symbol through `symbol_of`, falling back to the ISIN.
    """
    from sentinel.report import rupees   # local: report imports runner, which imports alerts

    day = inputs.day
    lines: list[Alert] = []

    def name(isin: str) -> str:
        return inputs.symbol_of.get(isin, isin)

    def add(kind: AlertKind, text: str) -> None:
        lines.append(Alert(kind, text))

    # RUN (E5, E6): the run's own outcome, and any earlier crash.
    if inputs.outcome is not RunOutcome.COMPLETED:
        add(AlertKind.RUN, f"run {inputs.outcome.value} for {day}: {inputs.reason}")
    if inputs.abandoned:
        add(AlertKind.RUN, f"an earlier run for {day} crashed ({inputs.abandoned} ABANDONED in "
                           f"the run log)")

    # CIRCULARS_STALE (E8): the report header's own line, stale sources only.
    for c in inputs.circulars:
        if c.status is StalenessStatus.STALE:
            add(AlertKind.CIRCULARS_STALE, c.line)

    # E5: a run that did not complete says only the run and the circulars.
    if inputs.outcome is RunOutcome.COMPLETED:

        # NSE_DISAGREEMENT (E2a): yesterday's forecast for D against D's official list.
        for isin, forecast, official in inputs.scored:
            if official and not forecast:
                add(AlertKind.NSE_DISAGREEMENT, f"missed ban: {name(isin)} is in NSE's ban on "
                                                f"{day}, but was forecast free")
            elif forecast and not official:
                add(AlertKind.NSE_DISAGREEMENT, f"false ban: {name(isin)} was forecast banned "
                                                f"on {day}, but NSE has it free")
        # NSE_DISAGREEMENT (E2b): NSE's flag for D+1 against our forecast for D+1.
        for f in inputs.flags:
            add(AlertKind.NSE_DISAGREEMENT,
                f"{name(f.isin)}: NSE's flag for the next day says "
                f"{'no fresh positions' if f.nse_flag else 'free'}, our forecast says "
                f"{'banned' if f.forecast else 'free'}")

        # ROW7_BREACH (E7): one line per (holder, stock).
        groups: dict[tuple[str, str], list[EntityLimitCheck]] = {}
        for check in inputs.row7_breaches:
            groups.setdefault((check.holder_id, check.isin), []).append(check)
        priced = {p.key: p for p in inputs.penalties.penalties}
        unpriced = {n.key: n for n in inputs.penalties.not_priced}
        for (holder, isin), checks in groups.items():
            limits = ", ".join(sorted(c.limit_key.split(".")[-1] for c in checks))
            excess = max(c.excess_shares for c in checks)
            p = priced.get((holder, isin))
            if p is not None:
                cause = p.cause
            else:
                causes = {c.cause for c in checks}
                cause = next(c for c in CAUSE_PRECEDENCE if c in causes)
            if inputs.penalty_refused is not None:
                money = f"penalties refused: {inputs.penalty_refused}"
            elif (holder, isin) in unpriced:
                money = f"not priced: {unpriced[(holder, isin)].reason}"
            elif p is not None:
                money = f"penalty {rupees(p.amount.penalty)}"
            else:
                money = "no penalty record"
            add(AlertKind.ROW7_BREACH, f"{holder} over {limits} in {name(isin)} by "
                                       f"{excess.normalize():f} shares, {cause.value}; {money}")

        # ROW6_BREACH: each account that broke the ban-period rule.
        for r in inputs.row6_breaches:
            add(AlertKind.ROW6_BREACH, f"ban period: {r.tm}/{r.ucc} in {name(r.isin)}: {r.reason}")

        # STAGE_REFUSED (E3): whole-stage refusals only.
        for r in inputs.whole_stage_refusals:
            add(AlertKind.STAGE_REFUSED, f"{r.stage.value} refused: {r.reason}")

        # MONITOR_REFUSE and MONITOR_ALERT: NOTICEs are counted elsewhere.
        for f in inputs.findings:
            what = "the file" if f.isin is None else (f.symbol or name(f.isin))
            if f.level is Level.REFUSE:
                add(AlertKind.MONITOR_REFUSE, f"monitor refused {what}: {f.reason}")
            elif f.level is Level.ALERT:
                add(AlertKind.MONITOR_ALERT, f"monitor alert on {what}: {f.reason}")

        # FORECAST_CHANGE (E1).
        if inputs.forecast is not None:
            if inputs.official is None:
                banned = sorted(name(i) for i, b in inputs.forecast.items() if b)
                add(AlertKind.FORECAST_CHANGE,
                    f"forecast changes not judged: {day}'s official ban state is missing; "
                    f"forecast banned for the next day: {', '.join(banned) or 'none'}")
            else:
                for isin, banned_next in inputs.forecast.items():
                    banned_today = inputs.official.get(isin, False)   # new stock: free today
                    if banned_next and not banned_today:
                        add(AlertKind.FORECAST_CHANGE, f"{name(isin)} enters the ban next day")
                    elif banned_today and not banned_next:
                        add(AlertKind.FORECAST_CHANGE, f"{name(isin)} exits the ban next day")

    # E4: worst kind first, then by text, so the same results always give the same message.
    return tuple(sorted(lines, key=lambda a: (KIND_ORDER.index(a.kind), a.text)))


# ===========================================================================================
# Plumbing (Claude, 19 Nov 2026): the settings, the .env loader, the sender, the message, the
# inputs read from the store, and the run's call. #033 items 9 to 12.
# ===========================================================================================

TELEGRAM_API = "https://api.telegram.org"
TOKEN_MARK = "<token>"
NOT_CONFIGURED_REASON = "no bot token or chat id in .env"

Transport = Callable[[str, Mapping[str, str], tuple[float, float]], tuple[int, str]]


class AlertSendError(Exception):
    """A send that did not go through, its message already scrubbed of the token."""


class AlertStatus(Enum):
    SENT = "sent"
    FAILED = "failed"
    NOT_CONFIGURED = "not_configured"
    ALREADY_SENT = "already_sent"     # this exact message was sent for D before: nothing sent
    NOT_RUN = "not_run"               # no finished run for D: nothing to say


@dataclass(frozen=True)
class AlertOutcome:
    status: AlertStatus
    sha256: str = ""
    reason: str = ""
    text: str = ""


@dataclass(frozen=True)
class AlertSettings:
    """`config/monitors.yaml`'s alerts section (#033 items 9 and 11)."""

    connect_timeout_s: int
    read_timeout_s: int
    max_chars: int

    @property
    def timeout(self) -> tuple[int, int]:
        return (self.connect_timeout_s, self.read_timeout_s)


def load_alert_settings(monitors_config) -> AlertSettings:
    from sentinel.monitor_config import load_monitor_config
    cfg = load_monitor_config(monitors_config)
    return AlertSettings(cfg.value("alerts.connect_timeout_s"), cfg.value("alerts.read_timeout_s"),
                         cfg.value("alerts.max_message_chars"))


@dataclass(frozen=True)
class TelegramConfig:
    """The bot token and chat id, from .env only (#033 item 10). The token is never shown."""

    token: str = field(repr=False)
    chat_id: str = ""


def _env_values(env_file) -> dict[str, str]:
    """`.env`'s values through dotenv_values, which never touches os.environ. Missing: {}."""
    if env_file is None or not Path(env_file).is_file():
        return {}
    from dotenv import dotenv_values
    return {k: (v or "").strip() for k, v in dotenv_values(env_file).items()}


def load_telegram(env_file) -> TelegramConfig | None:
    """The config, or None when .env is missing or either value is blank: "not configured"."""
    values = _env_values(env_file)
    token, chat = values.get("TELEGRAM_BOT_TOKEN", ""), values.get("TELEGRAM_CHAT_ID", "")
    return TelegramConfig(token, chat) if token and chat else None


def scrub(text: str, token: str) -> str:
    """`text` with the token replaced by <token>, as written, URL-quoted, or its secret half
    alone. The API URL contains the token, so any error message can carry it (#033 item 10)."""
    if not token:
        return text
    for form in sorted({token, quote(token), quote(token, safe="")}, key=len, reverse=True):
        text = text.replace(form, TOKEN_MARK)
    secret = token.split(":", 1)[-1]
    if len(secret) >= 8:
        text = text.replace(secret, TOKEN_MARK)
    return text


def requests_transport(url: str, data: Mapping[str, str], timeout) -> tuple[int, str]:
    """The real transport: one POST, no retries (#033 item 11). Replaced in every test."""
    import requests
    response = requests.post(url, data=dict(data), timeout=timeout)
    return response.status_code, response.text


def _answer(body: str) -> dict | None:
    try:
        answer = json.loads(body)
    except ValueError:
        return None
    return answer if isinstance(answer, dict) else None


def send_telegram(text: str, cfg: TelegramConfig, *, transport: Transport, timeout) -> None:
    """Post `text` to the chat, as plain text. Raises AlertSendError, scrubbed, with no chained
    exception, so no traceback can carry the token."""
    url = f"{TELEGRAM_API}/bot{cfg.token}/sendMessage"
    problem = None
    try:
        status, body = transport(url, {"chat_id": cfg.chat_id, "text": text}, timeout)
    except Exception as exc:       # noqa: BLE001 - every transport failure is one send failure
        problem = f"{type(exc).__name__}: {exc}"
    if problem is None:
        answer = _answer(body)
        if status != 200:
            what = (answer or {}).get("description", "no description")
            problem = f"Telegram answered HTTP {status}: {what}"
        elif answer is None:
            problem = f"Telegram's answer was not JSON (HTTP {status})"
        elif answer.get("ok") is not True:
            problem = f"Telegram refused the message: {answer.get('description', 'no description')}"
    if problem is not None:
        raise AlertSendError(scrub(problem, cfg.token)) from None


def message_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _updated(day: dt.date) -> str:
    return f"Updated: replaces the earlier alert for {day}\n"


def build_message(inputs: AlertInputs, lines: tuple[Alert, ...], max_chars: int) -> str:
    """One plain-text message: the date and outcome, the counts (a completed run only), the
    lines in order or "Nothing to alert.", and the report's path. Cut on a line boundary, with
    how many lines are not shown, so it never exceeds `max_chars` (#033 item 9). No time or
    run id, so the same results always give the same text, and the same hash."""
    day = inputs.day
    head = [f"FutEq Sentinel {day}: {inputs.outcome.value}"]
    if inputs.outcome is RunOutcome.COMPLETED:
        notices = sum(1 for f in inputs.findings if f.level is Level.NOTICE)
        per = Counter(r.stage.value for r in inputs.per_stock_refusals)
        counts = (f"{len(lines)} alert line(s); {notices} NOTICE(s); "
                  f"{sum(per.values())} per-stock refusal(s)")
        if per:
            counts += " (" + ", ".join(f"{stage} {n}" for stage, n in sorted(per.items())) + ")"
        head.append(counts)
    body = [f"- {a.text}" for a in lines] or ["Nothing to alert."]
    text = "\n".join([*head, *body, f"Report: reports/{day}.md"])
    if len(text) <= max_chars:
        return text
    for shown in range(len(body) - 1, -1, -1):
        tail = (f"... {len(body) - shown} more line(s) not shown; see the report: "
                f"reports/{day}.md")
        text = "\n".join([*head, *body[:shown], tail])
        if len(text) <= max_chars:
            return text
    return text[:max_chars]


def _circular_states(day: dt.date, paths, calendar, rules) -> tuple[CircularState, ...]:
    """Each source's state as of D, with the report header's own line for it (E8)."""
    from sentinel.calendar import ChainUnverifiedError, UnknownDateError
    from sentinel.circulars import (
        _SOURCE_NAMES, CircularLogError, Source, header_lines, load_circular_log, staleness,
    )
    from sentinel.monitor_config import load_monitor_config
    cfg = load_monitor_config(paths.monitors_config)
    tracked_from = cfg.value("circulars.tracked_from")
    warn_after = cfg.value("circulars.warn_after_sessions")
    rule_paths = tuple(rules)
    lines = header_lines(day, calendar, paths.circulars, rule_paths=rule_paths,
                         tracked_from=tracked_from, warn_after=warn_after)
    if tracked_from is None or day < tracked_from:
        return tuple(CircularState(_SOURCE_NAMES[s], StalenessStatus.NOT_TRACKED, lines[0])
                     for s in Source)
    try:
        log = load_circular_log(paths.circulars, rule_paths=rule_paths)
        judged = {s: staleness(day, log.check_dates(s), calendar, tracked_from, warn_after)
                  for s in Source}
    except (CircularLogError, ValueError, UnknownDateError, ChainUnverifiedError):
        # Unreadable or unjudgeable: one STALE state with the header's line, never "fine".
        return (CircularState("circular log", StalenessStatus.STALE, lines[0]),)
    out = []
    for s, st in judged.items():
        name = _SOURCE_NAMES[s]
        line = next((l for l in lines if f"{name} circulars not checked" in l),
                    f"{name} circulars: checked for this session")
        out.append(CircularState(name, st.status, line))
    return tuple(out)


def alert_inputs(store, day: dt.date, paths) -> AlertInputs:
    """D's inputs from the store, the run log and the circular log. Raises LookupError when D
    has no finished run. A run that did not complete gets only its outcome, its reason, the
    abandoned count and the circulars (E5)."""
    from sentinel.calendar import ChainUnverifiedError, UnknownDateError
    from sentinel.report import flag_disagreements
    from sentinel.rules import load_rules
    from sentinel.store import RefusalStage

    runs = store.runs_for(day)
    finished = [r for r in runs if r.outcome in (RunOutcome.COMPLETED, RunOutcome.REFUSED,
                                                 RunOutcome.FAILED)]
    if not finished:
        raise LookupError(f"no finished run for {day}")
    run = finished[-1]
    abandoned = sum(1 for r in runs if r.outcome is RunOutcome.ABANDONED)
    calendar = store.calendar
    circulars = _circular_states(day, paths, calendar, load_rules(paths.rules, warn=False))
    if run.outcome is not RunOutcome.COMPLETED:
        return AlertInputs(day, run.outcome, run.reason, abandoned, circulars=circulars)

    rows = store.measurements(day)
    symbol_of = {r.isin: r.symbol for r in rows}
    refusals = store.refusals(day)
    whole = tuple(r for r in refusals if r.subject == "")
    per = tuple(r for r in refusals if r.subject != "")
    stages_refused = {r.stage for r in whole}

    scored_d = list(store.scored_forecasts(day))
    official = (None if RefusalStage.OFFICIAL_STATE in stages_refused else
                {i: bool(o) for i, _s, _f, o in scored_d if o is not None})
    scored = tuple((i, bool(f), bool(o)) for i, _s, f, o in scored_d
                   if f is not None and o is not None)
    try:
        next_day = calendar.next_trading_day(day)
    except (UnknownDateError, ChainUnverifiedError):
        next_day = None
    forecast, flags = None, ()
    if next_day is not None and RefusalStage.FORECAST not in stages_refused:
        ahead = {i: (s, bool(f)) for i, s, f, _o in store.scored_forecasts(next_day)
                 if f is not None}
        forecast = {i: f for i, (_s, f) in ahead.items()}
        flags = tuple(FlagDisagreement(d.isin, d.nse_flag, d.forecast)
                      for d in flag_disagreements(rows, ahead).disagreements)

    penalty_refused = next((r.reason for r in whole if r.stage is RefusalStage.PENALTY), None)
    return AlertInputs(
        day, run.outcome, "", abandoned, symbol_of=symbol_of, official=official,
        forecast=forecast, scored=scored, flags=flags,
        row6_breaches=tuple(c for c in store.row6_checks(day) if not c.permitted),
        row7_breaches=store.row7_result(day).breaches, penalties=store.penalty_result(day),
        penalty_refused=penalty_refused, whole_stage_refusals=whole, per_stock_refusals=per,
        findings=store.monitor_findings(day), circulars=circulars)


def send_for_day(day: dt.date, paths=None, *, transport: Transport | None = None) -> AlertOutcome:
    """Build D's message from the store and send it once (#033 items 9 to 11). Never raises.

    The same results give the same message and hash, so a re-run sends nothing new. A different
    message for a day already sent starts "Updated:". At-least-once: the send comes before its
    record, so a crash between the two sends it again next time rather than losing it."""
    from sentinel.calendar import load_calendar
    from sentinel.runner import RunPaths
    from sentinel.store import BanStateStore

    paths = paths or RunPaths.default()
    transport = transport or requests_transport
    cfg = None
    try:
        cfg = load_telegram(paths.env_file)
        settings = load_alert_settings(paths.monitors_config)
        with BanStateStore(paths.store, load_calendar(paths.calendar)) as store:
            try:
                inputs = alert_inputs(store, day, paths)
            except LookupError as err:
                return AlertOutcome(AlertStatus.NOT_RUN, reason=str(err))
            # Room for "Updated:" is always kept, so the hash never depends on whether it is used.
            base = build_message(inputs, alert_conditions(inputs),
                                 settings.max_chars - len(_updated(day)))
            sha = message_sha256(base)
            if store.was_alert_sent(day, sha):
                return AlertOutcome(AlertStatus.ALREADY_SENT, sha, "", base)
            text = _updated(day) + base if store.was_alert_sent(day) else base
            if cfg is None:
                store.record_alert(day, sha, "not_configured", NOT_CONFIGURED_REASON)
                return AlertOutcome(AlertStatus.NOT_CONFIGURED, sha, NOT_CONFIGURED_REASON, text)
            try:
                send_telegram(text, cfg, transport=transport, timeout=settings.timeout)
            except AlertSendError as err:
                store.record_alert(day, sha, "failed", str(err))
                return AlertOutcome(AlertStatus.FAILED, sha, str(err), text)
            store.record_alert(day, sha, "sent", "")
            return AlertOutcome(AlertStatus.SENT, sha, "", text)
    except Exception as exc:       # noqa: BLE001 - an alert must never fail the run (#033 item 11)
        reason = f"{type(exc).__name__}: {exc}"
        return AlertOutcome(AlertStatus.FAILED, reason=scrub(reason, cfg.token) if cfg else reason)


def _chat_id(paths, transport: Transport | None) -> int:
    """Print the chat ids the bot has seen, never the token, for the user to paste into .env."""
    from sentinel.runner import RunPaths
    paths = paths or RunPaths.default()
    token = _env_values(paths.env_file).get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        print("No TELEGRAM_BOT_TOKEN in .env. Paste the token from BotFather there first.")
        return 1
    transport = transport or requests_transport
    try:
        status, body = transport(f"{TELEGRAM_API}/bot{token}/getUpdates", {}, (5, 10))
    except Exception as exc:       # noqa: BLE001
        print(scrub(f"Could not reach Telegram: {type(exc).__name__}: {exc}", token))
        return 1
    answer = _answer(body)
    if status != 200 or answer is None or answer.get("ok") is not True:
        print(scrub(f"Telegram refused getUpdates (HTTP {status}).", token))
        return 1
    ids = set()
    for update in answer.get("result", []):
        for key in ("message", "edited_message", "my_chat_member", "channel_post"):
            chat = (update.get(key) or {}).get("chat")
            if chat and "id" in chat:
                ids.add(str(chat["id"]))
    if not ids:
        print("No chats yet: open your bot in Telegram, press Start, send it any message, then "
              "run this again.")
        return 2
    for chat_id in sorted(ids):
        print(f"chat id: {chat_id}")
    print("Paste it into .env as TELEGRAM_CHAT_ID.")
    return 0


def main(argv: list[str], *, paths=None, transport: Transport | None = None) -> int:
    """`python -m sentinel.alerts YYYY-MM-DD` sends (or resends) D's alert;
    `python -m sentinel.alerts chat-id` prints the chat ids the bot has seen."""
    if len(argv) == 2 and argv[1] == "chat-id":
        return _chat_id(paths, transport)
    try:
        day = dt.date.fromisoformat(argv[1]) if len(argv) == 2 else None
    except ValueError:
        day = None
    if day is None:
        print("usage: python -m sentinel.alerts YYYY-MM-DD | chat-id", file=sys.stderr)
        return 1
    out = send_for_day(day, paths, transport=transport)
    print(f"{out.status.name} {day}" + (f": {out.reason}" if out.reason else ""))
    return 0 if out.status in (AlertStatus.SENT, AlertStatus.ALREADY_SENT) else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
