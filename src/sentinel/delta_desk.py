"""The desk run's bookkeeping (DECISIONS.md #024 items 4, 5, 8 and 13).

  desk_population()    the contracts desk_delta() is scored on: NSE-listed options of NSE's
                       indices and stocks that traded, everything else counted by reason.
  settlement_differs() how many of them have a settlement price that is not their close.
  summarise()          one cell of the attribution: the gap, each switch's share and solo effect,
                       and the interaction, each as mean signed, mean absolute and median signed,
                       side by side; and size-based proportions.
  forward_spread()     a traded future against the carry forward S e^(rT): the relative spread,
                       and the carry rate it implies less the repo rate (reading 2, 16 Nov).
  describe()           count, count below zero, median, 10th and 90th percentiles, range.

No delta is computed here. The deltas and the split are Chintamani's (delta.py,
delta_shapley.py), reached through delta_score.py.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Iterable, Mapping

from sentinel.book import Instrument
from sentinel.delta_inputs import UNTRADED, DeltaInput, Group, Listing
from sentinel.delta_score import SWITCHES, Attribution, DeskInputs
from sentinel.delta_types import NotComputable

__all__ = ["Described", "ShareSummary", "describe", "desk_population", "forward_spread",
           "settlement_differs", "summarise"]

_DESK_GROUPS = (Group.NSE_INDEX, Group.STOCK)


# ================================================================ the population

def desk_population(inputs: Iterable[DeltaInput]) -> tuple[list[DeltaInput], dict[str, int]]:
    """The traded NSE-listed options of NSE indices and stocks, and what was left out, by reason.

    One reason per row, the first that applies: a future (1 by both methods), a BSE index (no
    NSE prices), no group, a contract not in the NSE bhavcopy, an option with volume 0. A traded
    row whose price could not be read stays in: the score counts it as not computable with the
    reader's reason, rather than the population hiding it.
    """
    chosen: list[DeltaInput] = []
    excluded: dict[str, int] = {}
    for inp in inputs:
        reason = _left_out(inp)
        if reason is None:
            chosen.append(inp)
        else:
            excluded[reason] = excluded.get(reason, 0) + 1
    return chosen, excluded


def _left_out(inp: DeltaInput) -> str | None:
    if inp.instrument is Instrument.FUT:
        return "future: 1 by both methods"
    if isinstance(inp.group, NotComputable):
        return "group unknown"
    if inp.group is Group.BSE_INDEX:
        return "BSE index: no NSE prices"
    if inp.group not in _DESK_GROUPS:
        raise ValueError(f"{inp.key}: group {inp.group!r} is not one the desk run knows")
    if inp.listing is not Listing.NSE_LISTED:
        return "not NSE-listed"
    if isinstance(inp.option_close, NotComputable) and inp.option_close.reason == UNTRADED:
        return "untraded: volume 0"
    return None


def settlement_differs(inputs: Iterable[DeltaInput]) -> tuple[int, int]:
    """(rows whose settlement is not their close, rows with both prices to compare)."""
    differs = compared = 0
    for inp in inputs:
        close, settlement = inp.option_close, inp.option_settlement
        if isinstance(close, float) and isinstance(settlement, float):
            compared += 1
            differs += close != settlement
    return differs, compared


# ================================================================ the summary

Triple = tuple[float, float, float]          # (mean signed, mean absolute, median signed)


@dataclass(frozen=True)
class ShareSummary:
    """One cell of the attribution (#024 item 13).

    Every Triple is (mean signed, mean absolute, median signed): signed means can cancel, so
    the three are read together. `proportions` is each switch's sum of |share| over the sum of
    them all: how much each switch moves the delta, not which way. None only when every share
    is zero, the one case its denominator is zero.
    """

    n: int
    gap: Triple
    shares: Mapping[str, Triple]
    solo: Mapping[str, Triple]
    interaction: Triple
    proportions: Mapping[str, float] | None


def _triple(values: list[float]) -> Triple:
    n = len(values)
    return (math.fsum(values) / n, math.fsum(abs(v) for v in values) / n,
            statistics.median(values))


def summarise(attributions: Iterable[Attribution]) -> ShareSummary:
    """Summarise one cell. The caller chooses the cell (group x option type, and so on)."""
    rows = list(attributions)
    if not rows:
        raise ValueError("nothing to summarise: a comparison of nothing is not a pass")
    sizes = {s: math.fsum(abs(a.shares[s]) for a in rows) for s in SWITCHES}
    total = math.fsum(sizes.values())
    return ShareSummary(
        n=len(rows),
        gap=_triple([a.gap for a in rows]),
        shares={s: _triple([a.shares[s] for a in rows]) for s in SWITCHES},
        solo={s: _triple([a.solo[s] for a in rows]) for s in SWITCHES},
        interaction=_triple([a.interaction for a in rows]),
        proportions={s: sizes[s] / total for s in SWITCHES} if total > 0 else None,
    )


# ================================================================ the checks behind the readings

def forward_spread(d: DeskInputs) -> tuple[float, float]:
    """(F / (S e^(rT)) - 1, ln(F / S) / T - r) for the forward the desk used.

    The first is the spread as a fraction of carry. The second is the same spread as a rate: a
    yield-like cause (dividends, a financing rate below repo) gives about the same rate gap at
    every expiry, while a fixed price offset (closes taken at different moments) gives a rate
    gap that shrinks as T grows. For a carry forward both are zero.
    """
    return (d.market_forward / d.carry_forward - 1.0,
            math.log(d.market_forward / d.spot) / d.t - d.rate)


@dataclass(frozen=True)
class Described:
    n: int
    below_zero: int
    median: float
    p10: float
    p90: float
    low: float
    high: float


def describe(values: Iterable[float]) -> Described:
    """The spread of a set of values, with how many are below zero."""
    v = sorted(values)
    if not v:
        raise ValueError("nothing to describe")
    if len(v) == 1:
        p10 = p90 = v[0]
    else:
        deciles = statistics.quantiles(v, n=10, method="inclusive")
        p10, p90 = deciles[0], deciles[-1]
    return Described(n=len(v), below_zero=sum(1 for x in v if x < 0),
                     median=statistics.median(v), p10=p10, p90=p90, low=v[0], high=v[-1])
