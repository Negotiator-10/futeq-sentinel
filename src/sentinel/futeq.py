"""FutEq OI from public data, scored as a bound, not a match (DECISIONS.md #026).

NSE nets each UCC's positions before adding the UCCs up (SEBI 2025/79 paras 5.1.1 and 5.1.2),
and the public files give open interest per contract, not per client. So the published FutEq
OI cannot be reproduced; what the contract-level data gives is a range it must sit in:

    0  <=  published  <=  2 x sum(OI x |delta|)  +  2 x the extra combineoi open interest

widened by the rounding allowance on NSE's 8-decimal delta factors (#026 item 4 (a)).

Everything is Decimal: OpnIntrst is an integer, and NSE's delta factors and published FutEq OI
are Decimals, so every sum and comparison is exact.

The types are Claude's. The two function bodies are Chintamani's (#026).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from sentinel.delta_types import NotComputable

# The causes a stock-day outside the bound is listed under. Fixed categories, so the report can
# count them; the numbers go in the score's own fields.
CAUSE_EXTRA_NEGATIVE = "combineoi open interest below NSE's bhavcopy"
CAUSE_BELOW_ZERO = "below zero"
CAUSE_ABOVE_UPPER = "above the upper bound"

# The reason the netting share cannot be worked out: there is nothing to net.
NOTHING_TO_NET = "sum(OI x |delta|) is zero"


@dataclass(frozen=True)
class SideSums:
    """One stock-day's contract-level sums, over NSE's bhavcopy stock futures and options."""

    signed: Decimal        # sum(OI x delta)
    absolute: Decimal      # sum(OI x |delta|): one side of every contract, no netting
    open_interest: int     # sum(OI), in shares


@dataclass(frozen=True)
class StockDayScore:
    """Where one published FutEq OI sits against its bound (#026 items 1 and 2)."""

    published: Decimal
    upper: Decimal                           # the bound's top, allowance and extra included
    inside: bool                             # 0 <= published <= upper, and the extra not negative
    netting_share: Decimal | NotComputable   # 1 - published / (2 x absolute)
    above_one_side: bool                     # published > the most any one-side count can be
    cause: str | None                        # one of the CAUSE_ constants; None when inside


def side_sums(contracts: Iterable[tuple[int, Decimal]]) -> SideSums:
    """Sum one stock-day's contracts, each given as (open interest in shares, NSE's delta).

    Refuses with ValueError: an open interest that is not a whole int (a bool is refused) or
    is negative; a delta that is not a Decimal, is not finite, or is above 1 or below -1.
    """
    signed = Decimal(0)
    absolute = Decimal(0)
    open_interest = 0
    for oi, delta in contracts:
        # type() rather than isinstance(): True is an int in Python.
        if type(oi) is not int or oi < 0:
            raise ValueError(f"open interest = {oi!r}: must be a whole number of shares, 0 or more")
        # A Decimal, finite, and within [-1, 1]. is_finite() first: comparing a NaN raises.
        if not isinstance(delta, Decimal) or not delta.is_finite() or not -1 <= delta <= 1:
            raise ValueError(f"delta = {delta!r}: must be a Decimal from -1 to 1")
        signed += oi * delta
        absolute += oi * abs(delta)
        open_interest += oi
    return SideSums(signed=signed, absolute=absolute, open_interest=open_interest)


def score_stock_day(published: Decimal, sums: SideSums, *, published_oi: int,
                    allowance: Decimal) -> StockDayScore:
    """Score one stock-day's published FutEq OI against its bound.

    `published_oi` is combineoi's Open Interest for the stock; the extra is it minus
    `sums.open_interest`. `allowance` is the most each printed |delta| can be below the true
    one, per share (5e-9 for 8 decimals). Only the first cause is reported, in this order:
    a negative extra, a figure below zero, a figure above the top.

    Refuses with ValueError: a `published` that is not a finite Decimal; a `published_oi`
    that is not a whole int; an `allowance` that is not a finite Decimal, 0 or more.
    """
    if not isinstance(published, Decimal) or not published.is_finite():
        raise ValueError(f"published = {published!r}: must be a finite Decimal")
    if type(published_oi) is not int:
        raise ValueError(f"published_oi = {published_oi!r}: must be a whole number of shares")
    if not isinstance(allowance, Decimal) or not allowance.is_finite() or allowance < 0:
        raise ValueError(f"allowance = {allowance!r}: must be a Decimal, 0 or more")

    # The extra combineoi open interest beyond NSE's bhavcopy, probably BSE contracts. Its
    # deltas are unknown but |delta| <= 1, so each extra share adds at most 1 per side.
    extra = published_oi - sums.open_interest
    widening = max(extra, 0)

    # The most any one-side count can be: every contract counted once at its true |delta|.
    # The rounding allowance is per share of NSE's bhavcopy open interest (#026 item 4 (a)).
    one_side_max = sums.absolute + allowance * sums.open_interest + widening
    # The bound's top: both sides of every contract, no netting at all (#026 item 1).
    upper = 2 * one_side_max

    # Which cause, if any. A negative extra comes first: it is never clipped (item 4 (c)).
    if extra < 0:
        cause = CAUSE_EXTRA_NEGATIVE
    elif published < 0:
        cause = CAUSE_BELOW_ZERO
    elif published > upper:
        cause = CAUSE_ABOVE_UPPER
    else:
        cause = None

    # The netting share's denominator is 2 x absolute alone (item 4 (b)). With nothing to net,
    # it cannot be worked out (item 4 (d)); outside the bound it is still reported.
    if sums.absolute == 0:
        netting_share: Decimal | NotComputable = NotComputable(NOTHING_TO_NET)
    else:
        netting_share = 1 - published / (2 * sums.absolute)

    return StockDayScore(
        published=published,
        upper=upper,
        inside=cause is None,
        netting_share=netting_share,
        above_one_side=published > one_side_max,
        cause=cause,
    )
