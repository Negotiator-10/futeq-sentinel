"""The delta harness's inputs (DECISIONS.md #024).

Three loaders and a builder:

  load_repo_rate()     config/repo_rate.csv, the RBI repo rate by effective date, as a fraction.
  load_delta_config()  config/deltas.yaml, the harness's own settings: tolerance, bands,
                       bucket edges, valuation times, the declared BSE indices.
  build_inputs()       one DeltaInput per contract in NSE's Contract_Delta file for day D:
                       everything nse_delta() and desk_delta() will need, gathered and checked.
  load_day()           the same, from the files in data/ by NSE's names.

The builder calls no delta function. It only gathers, and every value it cannot fill is a
NotComputable with its reason, never a default: the scorer counts them by reason (#024 item 5).

What it does NOT fix is T. The valuation time is what the harness fits (#024 item 3), so T is
worked out per candidate at scoring time, from `trade_date`, `expiry` and `expiry_day_end`.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

import yaml

from sentinel.book import DeltaFactors, Instrument, load_delta_factors
from sentinel.calendar import TradingCalendar, load_calendar
from sentinel.delta_types import NotComputable, Underlying
from sentinel.parsers import (
    CmRow, FoBhavRow, FovoltRow, parse_cm_bhavcopy, parse_fo_bhavcopy, parse_fovolt,
)
from sentinel.rules import Rules, load_rules

__all__ = [
    "UNTRADED", "DeltaConfig", "DeltaInput", "ForwardSource", "Group", "Listing", "RepoRates",
    "build_inputs", "load_day", "load_delta_config", "load_repo_rate",
]

#: The reason an option with volume 0 has no price to invert (#024 item 4). Named, so the desk's
#: population (delta_desk.py) leaves these out by the builder's own word, not a copy of it.
UNTRADED = "no traded price: volume 0"

_CONFIG = Path(__file__).resolve().parents[2] / "config"
DEFAULT_REPO_RATE_PATH = _CONFIG / "repo_rate.csv"
DEFAULT_DELTA_CONFIG_PATH = _CONFIG / "deltas.yaml"


# ================================================================ the repo rate

_RATE_COLUMNS = {"effective_from", "rate_percent", "source", "checked"}


@dataclass(frozen=True)
class RepoRates:
    """The repo rate by effective date: `(effective_from, percent, source)`, in date order."""

    rows: tuple[tuple[dt.date, Decimal, str], ...]
    path: Path

    def rate_on(self, day: dt.date) -> float:
        """The rate in force on `day`, as a fraction: 5.50 per cent is 0.055.

        "The latest RBI repo rate" (rules.yaml `risk_free_rate_source`) is read as the one whose
        effective date is the latest on or before `day`. A day before the first row is refused,
        not given the first rate: the file says nothing about it.
        """
        in_force = [row for row in self.rows if row[0] <= day]
        if not in_force:
            raise ValueError(f"{self.path}: {day} is before the first effective date, "
                             f"{self.rows[0][0]}, so no rate is known for it")
        # Divided as a Decimal, so 5.50 / 100 is exactly 0.055 before it becomes a float.
        return float(in_force[-1][1] / 100)


def load_repo_rate(path: str | Path | None = None) -> RepoRates:
    """Read `config/repo_rate.csv`. Refuses anything that would hand over a wrong rate quietly:
    a missing column, an unreadable date, a rate that is not a percentage above 0 and below 100,
    a blank source, a date listed twice or out of order, or no rows."""
    path = Path(DEFAULT_REPO_RATE_PATH if path is None else path)
    if not path.is_file():
        raise ValueError(f"{path}: no repo-rate file")
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = _RATE_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: missing column(s) {sorted(missing)}")
        rows = []
        for lineno, rec in enumerate(reader, start=2):
            where = f"{path.name} line {lineno}"
            text = (rec["effective_from"] or "").strip()
            try:
                day = dt.datetime.strptime(text, "%Y-%m-%d").date()
            except ValueError:
                raise ValueError(f"{where}: effective_from {text!r} is not a YYYY-MM-DD date") from None
            rows.append((day, _percent(rec["rate_percent"], where), _source(rec["source"], where)))
    if not rows:
        raise ValueError(f"{path}: no rates")
    days = [row[0] for row in rows]
    if len(set(days)) != len(days):
        raise ValueError(f"{path}: an effective date is listed twice")
    if days != sorted(days):
        raise ValueError(f"{path}: the effective dates are not in order")
    return RepoRates(tuple(rows), path)


def _percent(text: str | None, where: str) -> Decimal:
    value = (text or "").strip()
    try:
        if "_" in value:
            raise InvalidOperation(value)
        percent = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{where}: rate_percent {value!r} is not a number") from None
    if not (percent.is_finite() and 0 < percent < 100):
        raise ValueError(f"{where}: rate_percent {value!r} must be a percentage above 0 and "
                         f"below 100, such as 5.50")
    return percent


def _source(text: str | None, where: str) -> str:
    value = " ".join((text or "").split())
    if not value:
        raise ValueError(f"{where}: no source. Every rate says where it came from.")
    return value


# ================================================================ config/deltas.yaml

_CONFIG_KEYS = {"tolerance", "bands", "moneyness_edges", "days_to_expiry_edges",
                "valuation_time", "bse_indices"}
_ENTRY_KEYS = {"value", "reason"}
_BSE_KEYS = {"value", "verified", "reason"}
_VALUATION_KEYS = {"candidates", "sweep_from", "sweep_to"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_SYMBOL = re.compile(r"^[A-Z0-9&-]+$")


@dataclass(frozen=True)
class DeltaConfig:
    """config/deltas.yaml, checked. Project choices, each with its reason in the file."""

    tolerance: float
    bands: tuple[float, ...]
    moneyness_edges: tuple[float, ...]
    days_to_expiry_edges: tuple[float, ...]
    valuation_candidates: tuple[dt.time, ...]
    sweep_from: dt.time
    sweep_to: dt.time
    bse_indices: frozenset[str]
    path: Path


def load_delta_config(path: str | Path | None = None) -> DeltaConfig:
    """Read and check `config/deltas.yaml`.

    Refuses a missing or misspelt key, a blank reason, and any value that cannot be right: a
    number that YAML read as text (1e-6 without a dot), a time it read as a number (15:40
    unquoted is 940), a tolerance at or below zero, edges or bands not strictly increasing, a
    candidate time outside the sweep, a BSE symbol listed twice or not in capitals.
    """
    path = Path(DEFAULT_DELTA_CONFIG_PATH if path is None else path)
    if not path.is_file():
        raise ValueError(f"{path}: no delta config")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or set(raw) != _CONFIG_KEYS:
        found = set(raw) if isinstance(raw, dict) else set()
        raise ValueError(f"{path}: the top-level keys must be exactly {sorted(_CONFIG_KEYS)} "
                         f"(missing {sorted(_CONFIG_KEYS - found)}, unexpected "
                         f"{sorted(found - _CONFIG_KEYS)})")

    def entry(name: str, keys: set[str] = _ENTRY_KEYS):
        block = raw[name]
        if not isinstance(block, dict) or set(block) != keys:
            found = set(block) if isinstance(block, dict) else set()
            raise ValueError(f"{path}: {name} must have exactly the keys {sorted(keys)} "
                             f"(missing {sorted(keys - found)}, unexpected {sorted(found - keys)})")
        reason = block["reason"]
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"{path}: {name} has no reason. Say why it is what it is.")
        return block["value"]

    tolerance = entry("tolerance")
    if not (_is_number(tolerance) and tolerance > 0):
        raise ValueError(f"{path}: tolerance {tolerance!r} must be a number above zero, written "
                         f"with a dot in exponent form (1.0e-6, not 1e-6, which YAML reads as text)")

    bands = _increasing(entry("bands"), "bands", path, above_zero=True)
    moneyness = _increasing(entry("moneyness_edges"), "moneyness_edges", path, above_zero=True)
    days = _increasing(entry("days_to_expiry_edges"), "days_to_expiry_edges", path, above_zero=True)

    valuation = entry("valuation_time")
    if not isinstance(valuation, dict) or set(valuation) != _VALUATION_KEYS:
        raise ValueError(f"{path}: valuation_time's value must have exactly the keys "
                         f"{sorted(_VALUATION_KEYS)}")
    candidates_raw = valuation["candidates"]
    if not isinstance(candidates_raw, list) or not candidates_raw:
        raise ValueError(f"{path}: valuation_time candidates must be a non-empty list")
    candidates = tuple(_time(v, path) for v in candidates_raw)
    sweep_from, sweep_to = _time(valuation["sweep_from"], path), _time(valuation["sweep_to"], path)
    if not sweep_from < sweep_to:
        raise ValueError(f"{path}: valuation_time sweep_from {sweep_from} is not before "
                         f"sweep_to {sweep_to}")
    if len(set(candidates)) != len(candidates):
        raise ValueError(f"{path}: valuation_time lists a candidate twice")
    outside = [c for c in candidates if not sweep_from <= c <= sweep_to]
    if outside:
        raise ValueError(f"{path}: valuation_time candidates {outside} lie outside the sweep, so "
                         f"the diagnostic could not show them")

    bse = entry("bse_indices", _BSE_KEYS)
    verified = raw["bse_indices"]["verified"]
    if verified is not None and type(verified) is not dt.date:
        raise ValueError(f"{path}: bse_indices verified must be null or a bare date")
    if not isinstance(bse, list) or not bse:
        raise ValueError(f"{path}: bse_indices must be a non-empty list of symbols")
    if not all(isinstance(s, str) and _SYMBOL.match(s) for s in bse):
        raise ValueError(f"{path}: bse_indices must be symbols in capitals, as NSE writes "
                         f"them: {bse}")
    if len(set(bse)) != len(bse):
        raise ValueError(f"{path}: bse_indices lists a symbol twice: {bse}")

    return DeltaConfig(tolerance=float(tolerance), bands=bands, moneyness_edges=moneyness,
                       days_to_expiry_edges=days, valuation_candidates=candidates,
                       sweep_from=sweep_from, sweep_to=sweep_to, bse_indices=frozenset(bse),
                       path=path)


def _is_number(value) -> bool:
    # bool is a subclass of int in Python, so `true` would pass an isinstance check as 1.
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _increasing(value, name: str, path: Path, *, above_zero: bool) -> tuple[float, ...]:
    if not isinstance(value, list) or not value or not all(_is_number(v) for v in value):
        raise ValueError(f"{path}: {name} must be a non-empty list of numbers, got {value!r}")
    if above_zero and value[0] <= 0:
        raise ValueError(f"{path}: {name} must start above zero, got {value!r}")
    if any(b <= a for a, b in zip(value, value[1:])):
        raise ValueError(f"{path}: {name} must be strictly increasing, got {value!r}")
    return tuple(value)


def _time(value, path: Path) -> dt.time:
    if not isinstance(value, str) or not _HHMM.match(value):
        raise ValueError(f"{path}: valuation_time {value!r} must be a quoted 24-hour HH:MM "
                         f"(15:40 unquoted is read by YAML as the number 940)")
    hours, minutes = value.split(":")
    return dt.time(int(hours), int(minutes))


# ================================================================ the builder

class Group(Enum):
    """How a contract is reported. NSE's indices are the control group (#024 item 6); BSE's are
    declared in config/deltas.yaml, unverified, and kept apart (#024 item 9)."""

    NSE_INDEX = "nse_index"
    BSE_INDEX = "bse_index"
    STOCK = "stock"

    @property
    def underlying(self) -> Underlying:
        return Underlying.STOCK if self is Group.STOCK else Underlying.INDEX


class ForwardSource(Enum):
    """Where desk_delta()'s forward comes from (#024 item 9).

    A traded future's close; or S * e^(rT), worked out at scoring time, either because the
    expiry has no future or because its future did not trade - an untraded future's close is
    NSE's theoretical price, as an untraded option's is."""

    FUTURE = "future"
    CARRY_NO_FUTURE = "carry: no future"
    CARRY_FUTURE_UNTRADED = "carry: future untraded"


class Listing(Enum):
    """Where a contract sits against NSE's F&O bhavcopy for the day (#024 item 11).

    Two thirds of the stock options in Contract_Delta are not in the bhavcopy. They are scored
    and reported apart, never fitted: only NSE-listed contracts fit a stock rule.

    NSE_LISTED                  its key is in the bhavcopy.
    NSE_EXPIRY_UNLISTED_STRIKE  the bhavcopy lists its symbol on its expiry, but not this
                                contract: a wider strike, or the other option type.
    OTHER_EXPIRY                the bhavcopy does not list its symbol on that expiry. On the
                                real days these are Thursdays, probably BSE's (unverified); the
                                tag is from the bhavcopy, never the weekday.
    """

    NSE_LISTED = "nse listed"
    NSE_EXPIRY_UNLISTED_STRIKE = "nse expiry, strike not listed"
    OTHER_EXPIRY = "expiry not in the nse bhavcopy"


@dataclass(frozen=True)
class DeltaInput:
    """Everything the harness needs for one contract in NSE's Contract_Delta file.

    nse_factor       NSE's published delta, the answer being scored.
    group            NSE index, BSE index or stock; NotComputable when no file says.
    spots            the spot candidates by name, read-only: `fovolt_a` (FOVOLT column A on
                     day D) for every contract; for stocks also `undrlyg_pric` (the F&O
                     bhavcopy's) and, when a CM file is given, `cm_close`.
    vol_f, vol_n     FOVOLT columns F and N from the vol day's file: rules.yaml
                     contract_delta_file_vol_day, the trade date for NSE's end-of-day file.
    vol_rule         "F" or "N", from rules.yaml contract_delta_file_vol_column for the group
                     (the end-of-day file's column, not the SOP rows'); None if no group.
    expiry_day_end   rules.yaml's end time for the group; None if no group.
    rate             the repo rate on day D, as a fraction.
    option_close, option_settlement
                     the traded prices desk_delta() may invert, only with volume above zero;
                     None for a future.
    forward_source   where desk_delta()'s forward comes from; None for a future.
    futures_close    the traded future's close when forward_source is FUTURE, else None.
    listing          where it sits against the NSE bhavcopy (Listing).
    """

    trade_date: dt.date
    symbol: str
    instrument: Instrument
    expiry: dt.date
    strike: Decimal
    nse_factor: float
    group: Group | NotComputable
    spots: Mapping[str, float | NotComputable]
    vol_f: float | NotComputable
    vol_n: float | NotComputable
    vol_rule: str | None
    expiry_day_end: dt.time | None
    rate: float
    option_close: float | NotComputable | None
    option_settlement: float | NotComputable | None
    forward_source: ForwardSource | NotComputable | None
    futures_close: float | None
    listing: Listing

    @property
    def key(self) -> tuple:
        return (self.symbol, self.instrument, self.expiry, self.strike)


#: rules.yaml `contract_delta_file_vol_column`: the FOVOLT column NSE's end-of-day file uses,
#: per group (observed 16 Nov 2026, #024 items 12 and 13). The SOP rows, volatility_basis_index
#: and volatility_basis_stock, are the circulars' reading for intraday snapshots and are not read
#: here: for stocks they say F, which the end-of-day files contradict. A column or group not
#: listed here is refused: a reworded rule must be read by a person, not defaulted.
_VOL_COLUMNS = ("F", "N")
_VOL_COLUMN_GROUPS = {"index": Underlying.INDEX, "stock": Underlying.STOCK}

#: rules.yaml `contract_delta_file_vol_day`: which day's FOVOLT the end-of-day file's vol comes
#: from. The SOPs' "t_minus_1" is the intraday snapshots' day, and this key overrides it for the
#: end-of-day file (observed 16 Nov 2026, #024).
_VOL_DAYS = ("trade_date", "previous_trading_day")


def build_inputs(
    day: dt.date, *,
    contract_delta: DeltaFactors,
    fo_bhav: Mapping[tuple, FoBhavRow],
    fovolt_day: Mapping[str, FovoltRow],
    fovolt_prev: Mapping[str, FovoltRow] | None = None,
    cm: Mapping[str, CmRow] | None,
    rules: Rules,
    rates: RepoRates,
    config: DeltaConfig,
    calendar: TradingCalendar,
) -> tuple[DeltaInput, ...]:
    """One DeltaInput per contract in `contract_delta`, for trade date `day`.

    The vol comes from `fovolt_day` or `fovolt_prev`, as rules.yaml contract_delta_file_vol_day
    says; `fovolt_prev` is needed only when it says "previous_trading_day".

    Raises ValueError when the inputs disagree with one another: a file from another day (the
    previous-day file, when used, must be the previous trading day's), a missing previous-day
    file the rule needs, a symbol the bhavcopy lists as both index and stock, a declared BSE
    index that NSE's bhavcopy lists, or a vol day, vol basis or end time in rules.yaml that this
    builder does not know how to read.
    """
    _check_day("Contract_Delta", {contract_delta.trade_date}, day)
    _check_day("FOVOLT for the day", {r.trade_date for r in fovolt_day.values()}, day)
    if _vol_day(rules) == "trade_date":
        vol_rows, vol_day = fovolt_day, day
    else:
        vol_day = calendar.previous_trading_day(day)
        if fovolt_prev is None:
            raise ValueError(f"rules.yaml takes the vol from the previous trading day, {vol_day}, "
                             f"but no FOVOLT for it was given")
        _check_day("FOVOLT for the vol (the previous trading day)",
                   {r.trade_date for r in fovolt_prev.values()}, vol_day)
        vol_rows = fovolt_prev
    _check_day("F&O bhavcopy", {r.trade_date for r in fo_bhav.values()}, day)
    if cm is not None:
        _check_day("CM bhavcopy", {r.trade_date for r in cm.values()}, day)

    groups = _groups(fo_bhav, config)
    vol_rule = _vol_columns(rules)
    end_time = {Underlying.INDEX: _end_time(rules, "expiry_day_end_time_index"),
                Underlying.STOCK: _end_time(rules, "expiry_day_end_time_stock")}
    rate = rates.rate_on(day)
    underlying_price = _underlying_prices(fo_bhav)
    nse_expiries = {(row.symbol, row.expiry) for row in fo_bhav.values()}

    inputs = []
    for key, factor in contract_delta.items():
        symbol, instrument, expiry, strike = key
        group = groups.get(symbol)
        if group is None:
            group = NotComputable(
                "underlying type unknown: not in the NSE bhavcopy and not a declared BSE index")
        known = isinstance(group, Group)

        spots: dict[str, float | NotComputable] = {
            "fovolt_a": _fovolt(fovolt_day, symbol, "close", f"no FOVOLT row for {day}")}
        if group is Group.STOCK:
            price = underlying_price.get(symbol)
            spots["undrlyg_pric"] = (price if price is not None
                                     else NotComputable("symbol not in the NSE bhavcopy"))
            if cm is not None:
                row = cm.get(symbol)
                spots["cm_close"] = row.close if row else NotComputable("no CM EQ row")

        missing_vol = f"no FOVOLT row for {vol_day}"
        option_close = option_settlement = forward_source = None
        futures_close = None
        if instrument is not Instrument.FUT:
            option_close, option_settlement = _option_prices(fo_bhav.get(key))
            forward_source, futures_close = _forward(fo_bhav, key)

        inputs.append(DeltaInput(
            trade_date=day, symbol=symbol, instrument=instrument, expiry=expiry, strike=strike,
            nse_factor=float(factor), group=group, spots=MappingProxyType(spots),
            vol_f=_fovolt(vol_rows, symbol, "underlying_vol", missing_vol),
            vol_n=_fovolt(vol_rows, symbol, "applicable_vol", missing_vol),
            vol_rule=vol_rule[group.underlying] if known else None,
            expiry_day_end=end_time[group.underlying] if known else None,
            rate=rate, option_close=option_close, option_settlement=option_settlement,
            forward_source=forward_source, futures_close=futures_close,
            listing=(Listing.NSE_LISTED if key in fo_bhav
                     else Listing.NSE_EXPIRY_UNLISTED_STRIKE if (symbol, expiry) in nse_expiries
                     else Listing.OTHER_EXPIRY),
        ))
    return tuple(inputs)


def _check_day(what: str, dates: set[dt.date], want: dt.date) -> None:
    wrong = sorted(d for d in dates if d != want)
    if wrong:
        raise ValueError(f"{what} is for {', '.join(str(d) for d in wrong)}, expected {want}")


def _groups(fo_bhav: Mapping[tuple, FoBhavRow], config: DeltaConfig) -> dict[str, Group]:
    seen: dict[str, set[Underlying]] = {}
    for row in fo_bhav.values():
        seen.setdefault(row.symbol, set()).add(row.underlying)
    groups: dict[str, Group] = {}
    for symbol, kinds in seen.items():
        if len(kinds) > 1:
            raise ValueError(f"{symbol} is listed in the F&O bhavcopy as both an index and a "
                             f"stock, so its vol rule cannot be chosen")
        if symbol in config.bse_indices:
            raise ValueError(f"{symbol} is declared a BSE index in {config.path.name}, but NSE's "
                             f"F&O bhavcopy lists it, so the declaration is out of date")
        groups[symbol] = Group.STOCK if kinds == {Underlying.STOCK} else Group.NSE_INDEX
    for symbol in config.bse_indices:
        groups[symbol] = Group.BSE_INDEX
    return groups


def _vol_day(rules: Rules) -> str:
    value = rules.value("mechanics.delta.contract_delta_file_vol_day")
    if value not in _VOL_DAYS:
        raise ValueError(f"rules.yaml mechanics.delta.contract_delta_file_vol_day is {value!r}; "
                         f"expected one of {_VOL_DAYS}")
    return value


def _vol_columns(rules: Rules) -> dict[Underlying, str]:
    name = "mechanics.delta.contract_delta_file_vol_column"
    value = rules.value(name)
    if not isinstance(value, dict):
        raise ValueError(f"rules.yaml {name} is {value!r}; expected a map of exactly "
                         f"{sorted(_VOL_COLUMN_GROUPS)} to a FOVOLT column")
    if set(value) != set(_VOL_COLUMN_GROUPS):
        raise ValueError(f"rules.yaml {name} must map exactly {sorted(_VOL_COLUMN_GROUPS)} "
                         f"(missing {sorted(set(_VOL_COLUMN_GROUPS) - set(value))}, unexpected "
                         f"{sorted(set(value) - set(_VOL_COLUMN_GROUPS))})")
    for group, column in value.items():
        if column not in _VOL_COLUMNS:
            raise ValueError(f"rules.yaml {name}.{group} is {column!r}, which this builder does "
                             f"not know how to read; expected one of {_VOL_COLUMNS}")
    return {underlying: value[group] for group, underlying in _VOL_COLUMN_GROUPS.items()}


def _end_time(rules: Rules, name: str) -> dt.time:
    value = rules.value(f"mechanics.delta.{name}")
    if not isinstance(value, str) or not _HHMM.match(value):
        raise ValueError(f"rules.yaml mechanics.delta.{name} is {value!r}; expected a quoted "
                         f"HH:MM")
    hours, minutes = value.split(":")
    return dt.time(int(hours), int(minutes))


def _underlying_prices(fo_bhav: Mapping[tuple, FoBhavRow]) -> dict[str, float | NotComputable]:
    """One UndrlygPric per symbol, so a contract NSE did not list still has its symbol's."""
    by_symbol: dict[str, list] = {}
    for row in fo_bhav.values():
        by_symbol.setdefault(row.symbol, []).append(row.underlying_price)
    out: dict[str, float | NotComputable] = {}
    for symbol, values in by_symbol.items():
        numbers = {v for v in values if not isinstance(v, NotComputable)}
        unreadable = [v for v in values if isinstance(v, NotComputable)]
        if len(numbers) == 1 and not unreadable:
            out[symbol] = numbers.pop()
        elif not numbers:
            out[symbol] = unreadable[0]
        else:
            out[symbol] = NotComputable("UndrlygPric differs across the symbol's rows",
                                        detail=f"{symbol}: {sorted(numbers)}, "
                                               f"{len(unreadable)} unreadable")
    return out


def _fovolt(rows: Mapping[str, FovoltRow], symbol: str, field: str,
            missing: str) -> float | NotComputable:
    row = rows.get(symbol)
    return getattr(row, field) if row is not None else NotComputable(missing)


def _option_prices(row: FoBhavRow | None):
    """The close and settlement, only for an option that traded (#024 item 4)."""
    if row is None:
        absent = NotComputable("not in the NSE bhavcopy")
        return absent, absent
    if isinstance(row.volume, NotComputable):
        return row.volume, row.volume
    if row.volume == 0:
        untraded = NotComputable(UNTRADED)
        return untraded, untraded
    return row.close, row.settlement


def _forward(fo_bhav: Mapping[tuple, FoBhavRow], key: tuple):
    """The forward's source, and the futures close when a traded future sets it."""
    if key not in fo_bhav:
        return NotComputable("not in the NSE bhavcopy"), None
    symbol, _, expiry, _ = key
    future = fo_bhav.get((symbol, Instrument.FUT, expiry, Decimal(0)))
    if future is None:
        return ForwardSource.CARRY_NO_FUTURE, None
    if isinstance(future.volume, NotComputable):
        return future.volume, None
    if future.volume == 0:
        return ForwardSource.CARRY_FUTURE_UNTRADED, None
    if isinstance(future.close, NotComputable):
        return future.close, None
    return ForwardSource.FUTURE, future.close


# ================================================================ from the files

def load_day(
    day: dt.date, *, data_dir: str | Path,
    rules: Rules | None = None, rates: RepoRates | None = None,
    config: DeltaConfig | None = None, calendar: TradingCalendar | None = None,
) -> tuple[DeltaInput, ...]:
    """Build day D's inputs from the files in `data_dir`, found by NSE's names.

    Needs Contract_Delta_<D>, the F&O bhavcopy for D and FOVOLT for D, and FOVOLT for the
    previous trading day only when rules.yaml contract_delta_file_vol_day says the vol comes from
    it. The CM bhavcopy is used when it is there; without it, the CM spot candidate is simply not
    offered.
    """
    data_dir = Path(data_dir)
    calendar = calendar or load_calendar()
    rules = rules or load_rules(warn=False)
    names = {
        "contract_delta": f"Contract_Delta_{day:%d%m%Y}.csv",
        "fo_bhav": f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip",
        "fovolt_day": f"FOVOLT_{day:%d%m%Y}.csv",
    }
    if _vol_day(rules) == "previous_trading_day":
        names["fovolt_prev"] = f"FOVOLT_{calendar.previous_trading_day(day):%d%m%Y}.csv"
    for name in names.values():
        if not (data_dir / name).is_file():
            raise ValueError(f"{data_dir / name}: needed to build the delta inputs for {day}")
    cm_path = data_dir / f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"

    return build_inputs(
        day,
        contract_delta=load_delta_factors(data_dir / names["contract_delta"]),
        fo_bhav=parse_fo_bhavcopy(data_dir / names["fo_bhav"]),
        fovolt_day=parse_fovolt(data_dir / names["fovolt_day"]),
        fovolt_prev=(parse_fovolt(data_dir / names["fovolt_prev"]) if "fovolt_prev" in names
                     else None),
        cm=parse_cm_bhavcopy(cm_path) if cm_path.is_file() else None,
        rules=rules,
        rates=rates or load_repo_rate(),
        config=config or load_delta_config(),
        calendar=calendar,
    )
