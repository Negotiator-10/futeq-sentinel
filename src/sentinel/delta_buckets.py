"""The buckets the delta score is grouped by (DECISIONS.md #024 item 9).

The edges come from config/deltas.yaml and are passed in, never written here. Each function
returns the bucket's index: 0 is the bucket below the first edge, len(edges) the one above the
last.

Written by Chintamani with AI assistance in chat, given in chat and put in verbatim, against
Claude's tests (b892653).
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from decimal import Decimal


def _exact(x: float) -> Decimal:
    """The decimal a float was written as. repr() gives the shortest text that reads back as
    the same float, so 10.5 gives "10.5" and 0.97 gives "0.97", not the binary value
    0.96999999999999997335..."""
    return Decimal(repr(x))


def moneyness_bucket(strike: Decimal, spot: float, edges: tuple[float, ...]) -> int:
    """The K/S bucket, half-open [low, high): a ratio exactly on an edge goes up.

    K/S is computed in Decimal, on the numbers as NSE published them. In binary floats,
    9.45 / 10.5 is 0.8999999999999999, so a contract exactly at 0.90 would fall a bucket
    too low. The edges are converted the same way, because Decimal("1.03") < 1.03 is True:
    Python compares a Decimal with a float's exact binary value.
    """
    # Say what is allowed. is_finite() comes first: comparing a Decimal NaN raises.
    if not (isinstance(strike, Decimal) and strike.is_finite() and strike > 0):
        raise ValueError(f"strike = {strike!r}: must be a Decimal above zero")
    if isinstance(spot, bool) or not (math.isfinite(spot) and spot > 0):
        raise ValueError(f"spot = {spot!r}: must be a number above zero")

    ratio = strike / _exact(spot)
    # bisect_right puts a value equal to an edge to the right of it: [low, high).
    return bisect_right([_exact(e) for e in edges], ratio)


def days_bucket(days: int, edges: tuple[float, ...]) -> int:
    """The calendar-days-to-expiry bucket, half-open (low, high]: exactly 7 days stays in
    (0, 7], "within a week".

    `days` is (expiry - trade date).days, a whole int (#024 item 9). A float would be T x 365
    by mistake, which would move contracts between buckets as the valuation time changes.
    """
    # type() rather than isinstance(): True is an int in Python, and Decimal(7) is not one.
    if type(days) is not int:
        raise TypeError(f"days = {days!r}: must be whole calendar days, an int")
    if days <= 0:
        # Same-day expiries are not in NSE's end-of-day file, so 0 days can only be a bug.
        raise ValueError(f"days = {days}: a contract in the file has at least one day left")
    # bisect_left puts a value equal to an edge to the left of it: (low, high].
    return bisect_left(edges, days)
