"""Diagnostics for the delta harness (DECISIONS.md #024 items 10 and 11).

  vol_from_delta()  the vol at which Chintamani's nse_delta() gives NSE's published delta, by
                    bisection. No delta is computed another way: every step calls nse_delta().
  vol_by_symbol()   that vol summarised per symbol: count, median, min, max.

Why it works as a test. If every other input is right, the vol implied by NSE's delta is one
number per symbol across every strike and expiry, and it equals a published FOVOLT column. If
another input is wrong, the vol absorbs it and the number spreads, or settles somewhere no file
publishes (#024 item 10, and the 16 Nov interview refinement).

Only strikes above the carry forward S e^(rT) are inverted. With a = ln(S/K) + rT,
d1 = a / (vol sqrt(T)) + vol sqrt(T) / 2. For a < 0 both terms rise with the vol, so each delta
has exactly one vol. For a >= 0, d1 falls and then rises, so a delta can have two vols or none.
"""

from __future__ import annotations

import math
import statistics
from typing import Iterable

from sentinel.book import Instrument
from sentinel.delta import nse_delta
from sentinel.delta_types import NotComputable

__all__ = ["vol_from_delta", "vol_by_symbol"]

_LOW, _HIGH = 1e-4, 5.0         # the search, as annual vols: 0.01% to 500%
_STEPS = 200                    # bisection halves the bracket each step; 200 is far past 1e-15


def vol_from_delta(kind: Instrument, *, delta: float, spot: float, strike: float, t: float,
                   rate: float) -> float:
    """The vol at which nse_delta() gives `delta` for this option.

    NotComputable: a strike not above S e^(rT) (no single answer), a delta at its bound (NSE
    clamps calls to exactly 0 and 1, which no finite vol gives), or a delta that needs a vol
    outside 0.01% to 500%. ValueError: a future, or a delta outside its instrument's range.
    """
    if kind not in (Instrument.CE, Instrument.PE):
        raise ValueError(f"{kind!r} has no vol from delta: only options do")
    low_bound, high_bound = (0.0, 1.0) if kind is Instrument.CE else (-1.0, 0.0)
    if not (math.isfinite(delta) and low_bound <= delta <= high_bound):
        raise ValueError(f"a {kind.value} delta of {delta!r} is outside [{low_bound}, {high_bound}]")
    if delta in (low_bound, high_bound):
        raise NotComputable("delta at its bound", detail=f"{kind.value} {delta}")
    carry = spot * math.exp(rate * t)
    if not strike > carry:
        raise NotComputable("strike not above the carry forward",
                            detail=f"K {strike} <= S e^(rT) {carry:.6f}")

    def at(vol: float) -> float:
        return nse_delta(kind, spot=spot, strike=strike, t=t, rate=rate, vol=vol)

    # Above the carry forward the delta rises with the vol, for calls and puts alike.
    if not at(_LOW) <= delta <= at(_HIGH):
        raise NotComputable(f"needs a vol outside [{_LOW}, {_HIGH}]",
                            detail=f"{kind.value} K {strike} delta {delta}")
    low, high = _LOW, _HIGH
    for _ in range(_STEPS):
        mid = 0.5 * (low + high)
        if at(mid) < delta:
            low = mid
        else:
            high = mid
        if high - low < 1e-15:
            break
    return 0.5 * (low + high)


def vol_by_symbol(pairs: Iterable[tuple[str, float]]
                  ) -> dict[str, tuple[int, float, float, float]]:
    """(symbol, vol) pairs to {symbol: (count, median, min, max)}, symbols in sorted order."""
    by: dict[str, list[float]] = {}
    for symbol, vol in pairs:
        by.setdefault(symbol, []).append(vol)
    return {s: (len(v), statistics.median(v), min(v), max(v)) for s, v in sorted(by.items())}
