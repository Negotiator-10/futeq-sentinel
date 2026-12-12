"""NSE's F&O bhavcopy open interest joined to its Contract_Delta factors, one stock-day at a
time, for futeq.py's bound (DECISIONS.md #026). Plumbing, written by Claude.

The data is validated here, where it enters (#026 item 5): a stock-day with an unreadable open
interest, or with open interest in a contract NSE published no delta for, is not computable,
with the counts, and never reaches side_sums().
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from sentinel.book import BookError, DeltaFactors
from sentinel.delta_types import NotComputable, Underlying
from sentinel.parsers import FoBhavRow

# The reasons a stock-day is not computable. Fixed categories, so a run can count them; the
# counts go in `detail`. An unreadable open interest is given first, since the data is wrong.
UNREADABLE_OPEN_INTEREST = "open interest not readable"
MISSING_DELTA = "no NSE delta for a contract with open interest"


def stock_contracts(fo_bhav: Mapping[tuple, FoBhavRow], factors: DeltaFactors
                    ) -> dict[str, tuple[tuple[int, Decimal], ...] | NotComputable]:
    """Each stock's (open interest in shares, NSE's delta) pairs, for side_sums().

    Index contracts are left out: combineoi lists stocks only. A contract with no open interest
    is left out too, delta or not, because it adds nothing to any sum. Refuses with ValueError
    a bhavcopy and a delta file from different days.
    """
    days = {r.trade_date for r in fo_bhav.values()}
    if days - {factors.trade_date}:
        raise ValueError(f"the bhavcopy is for {sorted(days)}, the delta file for "
                         f"{factors.trade_date}: a stock-day needs both from one day")

    pairs: dict[str, list[tuple[int, Decimal]]] = {}
    unreadable: dict[str, int] = {}
    missing: dict[str, int] = {}
    for key, r in fo_bhav.items():
        if r.underlying is not Underlying.STOCK:
            continue
        pairs.setdefault(r.symbol, [])
        if isinstance(r.open_interest, NotComputable):
            unreadable[r.symbol] = unreadable.get(r.symbol, 0) + 1
            continue
        if r.open_interest == 0:
            continue
        try:
            delta = factors.factor(*key)
        except BookError:
            missing[r.symbol] = missing.get(r.symbol, 0) + 1
            continue
        pairs[r.symbol].append((r.open_interest, delta))

    out: dict[str, tuple[tuple[int, Decimal], ...] | NotComputable] = {}
    for symbol, found in pairs.items():
        bad, absent = unreadable.get(symbol, 0), missing.get(symbol, 0)
        detail = (f"{symbol}: {bad} contract(s) with unreadable open interest, "
                  f"{absent} contract(s) with open interest and no delta")
        if bad:
            out[symbol] = NotComputable(UNREADABLE_OPEN_INTEREST, detail=detail)
        elif absent:
            out[symbol] = NotComputable(MISSING_DELTA, detail=detail)
        else:
            out[symbol] = tuple(found)
    return out


def rounding_allowance(factors: DeltaFactors) -> Decimal:
    """Half a unit in the coarsest decimal NSE printed that day: the most a printed |delta| can
    be below the true one (#026 item 4 (a)). 8 decimals everywhere gives 5e-9; one factor
    printed to 4 decimals gives 5e-5 for the whole day, since 5e-9 would be too tight for it.
    """
    exponents = [f.as_tuple().exponent for _, f in factors.items()]
    if not exponents:
        raise ValueError(f"{factors!r}: no delta factors, so no rounding allowance")
    return Decimal(5).scaleb(max(exponents) - 1)
