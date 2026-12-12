"""The delta harness's scorer (DECISIONS.md #024 items 5 and 8).

Three layers:

  one contract, one setting, one delta
      nse_for()      nse_delta() for a setting: valuation time, spot candidate, vol column,
                     end time.
      desk_inputs()  desk_delta()'s inputs: the forward (traded future, or S e^(rT)) and the
                     implied vol, solved ONCE with that forward and held in every corner.
      corner()       desk_delta() at one corner of the three switches; desk_for() is all on.
  the score
      score()        pure bookkeeping over (input, computed, reference) rows, for any of the
                     three comparisons: counts, NotComputable by side and reason, missing, the
                     largest error and its contract, the bands, and the groupings.
  the fit and the attribution
      score_nse()           nse_delta() against NSE's file, for the inputs given, at one setting.
      fit_valuation_time()  score_nse() on NSE index options only, per time.
      attribute()           the gap between the methods, split by Chintamani's
                            shapley_shares(), checked here to add up, with the solo effects
                            and the interaction beside it.

The maths is Chintamani's: delta.py, delta_buckets.py, delta_shapley.py. Nothing here computes
a delta another way. A NotComputable input is returned as it is, never computed through.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from types import MappingProxyType
from typing import Callable, Iterable, Mapping

from sentinel.book import Instrument
from sentinel.delta import desk_delta, implied_vol, nse_delta, time_to_expiry
from sentinel.delta_buckets import days_bucket, moneyness_bucket
from sentinel.delta_inputs import DeltaConfig, DeltaInput, ForwardSource, Group
from sentinel.delta_shapley import shapley_shares
from sentinel.delta_types import NotComputable

#: The three switches that take nse_delta()'s inputs to desk_delta()'s (#024 item 8).
SWITCHES = ("forward", "vol", "discount")

_VOL_SETTINGS = ("rule", "F", "N")
_PRICES = ("close", "settlement")

#: How far the shares may sum from the gap. Floating point, not a modelling choice: the gap and
#: every share are differences of deltas below 1 in size, so honest rounding stays near 1e-16.
_SUM_TOLERANCE = 1e-12


# ================================================================ one contract, one setting

@dataclass(frozen=True)
class Setting:
    """What a run of the harness is testing.

    valuation  the time on the trade date T is counted from (#024 item 3).
    spot       which spot candidate: "fovolt_a", "undrlyg_pric" or "cm_close" (#024 item 9).
    vol        "rule" for rules.yaml's column per group, or "F" or "N" for every contract.
    end_time   None for rules.yaml's expiry-day end per group; a time to test another.
    """

    valuation: dt.time
    spot: str = "fovolt_a"
    vol: str = "rule"
    end_time: dt.time | None = None


def time_for(inp: DeltaInput, setting: Setting, *, minutes_in_year: int) -> float:
    """T for this contract under this setting, by Chintamani's time_to_expiry()."""
    end = setting.end_time if setting.end_time is not None else inp.expiry_day_end
    return time_to_expiry(dt.datetime.combine(inp.trade_date, setting.valuation), inp.expiry,
                          expiry_day_end=end, minutes_in_year=minutes_in_year)


def _spot_and_vol(inp: DeltaInput, setting: Setting):
    """The setting's spot and historical vol, or the first NotComputable among them."""
    if setting.spot not in inp.spots:
        return NotComputable(f"no spot candidate {setting.spot} for this contract")
    spot = inp.spots[setting.spot]
    if isinstance(spot, NotComputable):
        return spot
    column = inp.vol_rule if setting.vol == "rule" else setting.vol
    vol = inp.vol_f if column == "F" else inp.vol_n
    if isinstance(vol, NotComputable):
        return vol
    return spot, vol


def _check_setting(setting: Setting) -> None:
    if setting.vol not in _VOL_SETTINGS:
        raise ValueError(f"vol setting {setting.vol!r}: expected one of {_VOL_SETTINGS}")


def nse_for(inp: DeltaInput, setting: Setting, *, minutes_in_year: int) -> float | NotComputable:
    """nse_delta() for one contract under one setting."""
    _check_setting(setting)
    if isinstance(inp.group, NotComputable):
        return inp.group
    t = time_for(inp, setting, minutes_in_year=minutes_in_year)
    if inp.instrument is Instrument.FUT:
        # Annexure 2 para 1.6: a future is exactly 1. nse_delta() still checks T and the rate;
        # it reads neither spot nor vol for a future, so none is needed here.
        return nse_delta(Instrument.FUT, spot=1.0, strike=1.0, t=t, rate=inp.rate, vol=1.0)
    found = _spot_and_vol(inp, setting)
    if isinstance(found, NotComputable):
        return found
    spot, vol = found
    return nse_delta(inp.instrument, spot=spot, strike=float(inp.strike), t=t, rate=inp.rate,
                     vol=vol)


@dataclass(frozen=True)
class DeskInputs:
    """One option's inputs to every corner of the attribution (#024 item 8)."""

    kind: Instrument
    strike: float
    t: float
    rate: float
    spot: float
    hist_vol: float
    carry_forward: float           # S e^(rT): NSE's method, in Black-76's terms
    market_forward: float          # the traded future's close, or carry when there is none
    implied_vol: float             # solved once, with market_forward, held in every corner
    forward_source: ForwardSource


def desk_inputs(inp: DeltaInput, setting: Setting, *, minutes_in_year: int,
                price: str = "close") -> DeskInputs | NotComputable:
    """desk_delta()'s inputs for one option, or the first NotComputable met on the way: the
    group, the spot, the vol, the traded price, the forward, then implied_vol()'s own refusal."""
    _check_setting(setting)
    if price not in _PRICES:
        raise ValueError(f"price {price!r}: expected one of {_PRICES}")
    if inp.instrument is Instrument.FUT:
        raise ValueError("a future has no desk inputs: its delta is 1 by both methods")
    if isinstance(inp.group, NotComputable):
        return inp.group
    found = _spot_and_vol(inp, setting)
    if isinstance(found, NotComputable):
        return found
    spot, hist_vol = found
    traded = inp.option_close if price == "close" else inp.option_settlement
    if isinstance(traded, NotComputable):
        return traded
    if isinstance(inp.forward_source, NotComputable):
        return inp.forward_source

    t = time_for(inp, setting, minutes_in_year=minutes_in_year)
    strike = float(inp.strike)
    carry = spot * math.exp(inp.rate * t)
    market = inp.futures_close if inp.forward_source is ForwardSource.FUTURE else carry
    try:
        iv = implied_vol(inp.instrument, price=traded, forward=market, strike=strike, t=t,
                         rate=inp.rate)
    except NotComputable as refused:
        return refused
    return DeskInputs(kind=inp.instrument, strike=strike, t=t, rate=inp.rate, spot=spot,
                      hist_vol=hist_vol, carry_forward=carry, market_forward=market,
                      implied_vol=iv, forward_source=inp.forward_source)


def corner(d: DeskInputs, on: frozenset[str]) -> float:
    """desk_delta() with the switches in `on` turned on. A frozenset, so a corner can be a key."""
    if not isinstance(on, frozenset):
        raise TypeError(f"a corner is a frozenset of switches, got {type(on).__name__}")
    unknown = on - set(SWITCHES)
    if unknown:
        raise ValueError(f"unknown switch(es) {sorted(unknown)}; the switches are {SWITCHES}")
    return desk_delta(
        d.kind, strike=d.strike, t=d.t, rate=d.rate,
        forward=d.market_forward if "forward" in on else d.carry_forward,
        vol=d.implied_vol if "vol" in on else d.hist_vol,
        discounted="discount" in on,
    )


def desk_for(inp: DeltaInput, setting: Setting, *, minutes_in_year: int,
             price: str = "close") -> float | NotComputable:
    """desk_delta() for one contract: every switch on. A future is 1, as NSE counts it."""
    if inp.instrument is Instrument.FUT:
        if isinstance(inp.group, NotComputable):
            return inp.group
        t = time_for(inp, setting, minutes_in_year=minutes_in_year)
        return desk_delta(Instrument.FUT, forward=1.0, strike=1.0, t=t, rate=inp.rate, vol=1.0,
                          discounted=True)
    d = desk_inputs(inp, setting, minutes_in_year=minutes_in_year, price=price)
    if isinstance(d, NotComputable):
        return d
    return corner(d, frozenset(SWITCHES))


# ================================================================ the score

@dataclass(frozen=True)
class Row:
    """One contract in one comparison. `spot` is the setting's, for the moneyness bucket."""

    input: DeltaInput
    computed: float | NotComputable
    reference: float | NotComputable
    spot: float | NotComputable | None = None


@dataclass(frozen=True)
class Stats:
    n: int
    matched: int
    max_abs: float
    mean_abs: float


@dataclass(frozen=True)
class Score:
    """What one comparison found (#024 item 5). There is no pass mark on purpose: a reader has
    to look at the counts, and a comparison of nothing shows `compared == 0`."""

    tolerance: float
    compared: int
    matched: int
    mismatched: int
    not_computable: Mapping[tuple[str, str], int]   # (side, reason) -> count
    missing: int
    largest: tuple[float, tuple] | None             # (|error|, contract key)
    within: Mapping[float, int]                     # band -> count with |error| <= band
    by_group: Mapping[str, Stats]                   # "nse_index", "bse_index", "stock", "futures"
    by_moneyness: Mapping[tuple[str, int], Stats]   # (CE or PE, bucket) -> stats, options only
    by_days: Mapping[int, Stats]                    # bucket -> stats, options only


def _stats(errors: list[float], tolerance: float) -> Stats:
    return Stats(n=len(errors), matched=sum(1 for e in errors if e <= tolerance),
                 max_abs=max(errors), mean_abs=sum(errors) / len(errors))


def score(rows: Iterable[Row], *, tolerance: float, bands: Iterable[float],
          moneyness_edges: tuple[float, ...], days_edges: tuple[float, ...],
          missing: int = 0) -> Score:
    """Score computed deltas against their reference.

    A row with a NotComputable on either side is counted by side and reason, not compared; when
    both sides are NotComputable it is counted once, on the computed side. `missing` is the
    count of contracts on one side only, which the caller knows and the rows cannot show.
    """
    bands = tuple(bands)
    not_computable: dict[tuple[str, str], int] = {}
    errors: list[tuple[float, DeltaInput, Row]] = []
    for row in rows:
        for side, value in (("computed", row.computed), ("reference", row.reference)):
            if isinstance(value, NotComputable):
                key = (side, value.reason)
                not_computable[key] = not_computable.get(key, 0) + 1
                break
        else:
            if not (math.isfinite(row.computed) and math.isfinite(row.reference)):
                raise ValueError(f"{row.input.key}: a delta that is not a finite number "
                                 f"({row.computed!r} against {row.reference!r}) reached the score")
            errors.append((abs(row.computed - row.reference), row.input, row))

    groups: dict[str, list[float]] = {}
    moneyness: dict[tuple[str, int], list[float]] = {}
    days: dict[int, list[float]] = {}
    for error, inp, row in errors:
        future = inp.instrument is Instrument.FUT
        name = "futures" if future else (inp.group.value if isinstance(inp.group, Group)
                                         else "unknown")
        groups.setdefault(name, []).append(error)
        if future:
            continue
        if row.spot is not None and not isinstance(row.spot, NotComputable):
            bucket = moneyness_bucket(inp.strike, row.spot, moneyness_edges)
            moneyness.setdefault((inp.instrument.value, bucket), []).append(error)
        days.setdefault(days_bucket((inp.expiry - inp.trade_date).days, days_edges), []).append(error)

    largest = None
    if errors:
        error, inp, _ = max(errors, key=lambda e: e[0])
        largest = (error, inp.key)
    matched = sum(1 for e, _, _ in errors if e <= tolerance)
    return Score(
        tolerance=tolerance, compared=len(errors), matched=matched,
        mismatched=len(errors) - matched,
        not_computable=MappingProxyType(dict(sorted(not_computable.items(),
                                                    key=lambda kv: (-kv[1], kv[0])))),
        missing=missing, largest=largest,
        within=MappingProxyType({b: sum(1 for e, _, _ in errors if e <= b) for b in bands}),
        by_group=MappingProxyType({k: _stats(v, tolerance) for k, v in sorted(groups.items())}),
        by_moneyness=MappingProxyType({k: _stats(v, tolerance)
                                       for k, v in sorted(moneyness.items())}),
        by_days=MappingProxyType({k: _stats(v, tolerance) for k, v in sorted(days.items())}),
    )


# ================================================================ the fit and the attribution

def score_nse(inputs: Iterable[DeltaInput], setting: Setting, *, config: DeltaConfig,
              minutes_in_year: int) -> Score:
    """nse_delta() against NSE's file for every input given, under one setting. The caller
    chooses the inputs; nothing is filtered here, so the score counts all of them."""
    rows = [Row(i, nse_for(i, setting, minutes_in_year=minutes_in_year), i.nse_factor,
                i.spots.get(setting.spot)) for i in inputs]
    return score(rows, tolerance=config.tolerance, bands=config.bands,
                 moneyness_edges=config.moneyness_edges, days_edges=config.days_to_expiry_edges)


def fit_valuation_time(inputs: Iterable[DeltaInput], times: Iterable[dt.time], *,
                       config: DeltaConfig, minutes_in_year: int,
                       groups: frozenset[Group] = frozenset({Group.NSE_INDEX}),
                       ) -> dict[dt.time, Score]:
    """nse_delta() against NSE's file at each valuation time, on options in `groups` only.

    NSE's index options by default: their vol rule and end time are verified, so the time is
    the only unknown (#024 item 3). Futures are 1 at any time and would only dilute the score.
    """
    chosen = [i for i in inputs if i.instrument is not Instrument.FUT and i.group in groups]
    return {time: score_nse(chosen, Setting(time), config=config,
                            minutes_in_year=minutes_in_year) for time in times}


@dataclass(frozen=True)
class Attribution:
    """The gap desk_delta() - nse_delta() for one option, split three ways (#024 item 8).

    shares       each switch's Shapley share; they add up to `gap`, checked.
    solo         each switch's effect alone, from NSE's inputs.
    interaction  gap - sum(solo): what no switch explains alone.
    """

    key: tuple
    gap: float
    shares: Mapping[str, float]
    solo: Mapping[str, float]
    interaction: float
    forward_source: ForwardSource


def attribute(key: tuple, d: DeskInputs, *,
              shares_fn: Callable[[Callable[[frozenset[str]], float], tuple[str, ...]],
                                  Mapping[str, float]] | None = None) -> Attribution:
    """Split one option's gap. `shares_fn` is shapley_shares() unless a test passes another."""
    split = shares_fn if shares_fn is not None else shapley_shares

    def value(on: frozenset[str]) -> float:
        return corner(d, on)

    nse, desk = value(frozenset()), value(frozenset(SWITCHES))
    gap = desk - nse
    shares = dict(split(value, SWITCHES))
    if set(shares) != set(SWITCHES):
        raise ValueError(f"{key}: shares are for switches {sorted(shares)}, expected "
                         f"{sorted(SWITCHES)}")
    total = sum(shares.values())
    if not abs(total - gap) <= _SUM_TOLERANCE:
        raise ValueError(f"{key}: the shares add up to {total!r}, but the gap is {gap!r}; they "
                         f"must add up to it")
    solo = {s: value(frozenset({s})) - nse for s in SWITCHES}
    return Attribution(key=key, gap=gap, shares=MappingProxyType(shares),
                       solo=MappingProxyType(solo), interaction=gap - sum(solo.values()),
                       forward_source=d.forward_source)
