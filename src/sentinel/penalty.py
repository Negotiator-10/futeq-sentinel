"""The penalty calculator: row 7's breaches priced by NSE Clearing FAQ 16 (DECISIONS.md #033).

FAQ 16 (page 7 of `data/nse_clearing_faq.pdf`, updated 13 Oct 2025): charged to the clearing
member for every day of violation, on the excess quantity over the allowed quantity, valued at
the security's close in the CM segment's normal market; 1% of that value or Rs 1 lakh per entity
per stock, whichever is lower, with a minimum of Rs 5,000 per entity per stock. The figures are
in `config/rules.yaml` under `single_stock.entity_limits_penalty`, **assumed**: the circular
behind the FAQ is not on disk (#033 item 2).

What #033 fixed, so the functions below do not have to decide it:

* Row 7 only (item 1). Row 6's base is shown elsewhere, never a rupee amount.
* One penalty per (entity, stock, day), on the larger of the entity's breached excesses
  (item 4, an assumption). A trading member's 20% and 30% on one stock are one penalty; a
  client's 10% and its TM's 30% on one stock are two, because they are two entities.
* The price is day D's CM close, keyed by ISIN; the excess is already in FutEq shares, so the
  value is excess x close (item 5). A breach with no close is not priced, with its reason,
  never priced at 0.
* Every breach is priced, active, passive and unknown alike, and totalled by cause (item 6).
  A combined penalty's cause takes the precedence ACTIVE, then UNKNOWN, then PASSIVE (#033 B).
* Exact decimals: no rounding the source does not state (item 3).

The types are plumbing (Claude, 19 Nov 2026). The two functions marked YOURS TO WRITE are
Chintamani's.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from sentinel.delta_types import NotComputable
from sentinel.engine import ENTITY_LIMIT_KEYS, EntityLimitResult, LimitCause, ReductionCheck
from sentinel.rules import Rules

__all__ = [
    "PENALTY_BLOCK", "RATE_KEY", "CAP_KEY", "FLOOR_KEY", "PRICE_BASIS_KEY", "CHARGED_PER_KEY",
    "PRICE_BASIS", "CHARGED_PER", "CAUSE_PRECEDENCE",
    "Bound", "PenaltyAmount", "EntityPenalty", "NotPriced", "PenaltyResult", "Row6Base",
    "entity_limit_penalty", "price_entity_limit_breaches", "ban_period_excess",
]

PENALTY_BLOCK = "single_stock.entity_limits_penalty"
RATE_KEY = f"{PENALTY_BLOCK}.rate"
CAP_KEY = f"{PENALTY_BLOCK}.cap_rupees"
FLOOR_KEY = f"{PENALTY_BLOCK}.floor_rupees"
PRICE_BASIS_KEY = f"{PENALTY_BLOCK}.price_basis"
CHARGED_PER_KEY = f"{PENALTY_BLOCK}.charged_per"

#: What the code implements for the two descriptive keys. The stage refuses if the config says
#: anything else, so changing them in rules.yaml can never be silently ignored.
PRICE_BASIS = "cm_normal_market_close"
CHARGED_PER = "entity_stock_day"

#: #033 B: the cause of a penalty that combines several checks of one entity on one stock.
CAUSE_PRECEDENCE: tuple[LimitCause, ...] = (LimitCause.ACTIVE, LimitCause.UNKNOWN,
                                            LimitCause.PASSIVE)


class Bound(Enum):
    """Which of FAQ 16's bounds decided the amount. Exactly at a bound is NONE: it changed nothing."""

    NONE = "none"      # the 1% figure itself
    FLOOR = "floor"    # 1% was below the minimum, so the minimum
    CAP = "cap"        # 1% was above Rs 1 lakh, so Rs 1 lakh


def _decimal(name: str, x: object, where: str) -> Decimal:
    if not isinstance(x, Decimal):
        raise TypeError(f"{where}: {name} must be a Decimal, not {type(x).__name__}")
    if not x.is_finite():
        raise ValueError(f"{where}: {name} is {x}")
    return x


@dataclass(frozen=True)
class PenaltyAmount:
    """FAQ 16 applied to one excess at one close."""

    value: Decimal          # excess x close, in rupees
    one_percent: Decimal    # rate x value
    penalty: Decimal        # one_percent, bounded by the floor and the cap
    bound: Bound

    def __post_init__(self) -> None:
        for name in ("value", "one_percent", "penalty"):
            if _decimal(name, getattr(self, name), "PenaltyAmount") <= 0:
                raise ValueError(f"PenaltyAmount: {name} is {getattr(self, name)}; a priced "
                                 f"breach is never zero or negative")
        if (self.bound is Bound.NONE) != (self.penalty == self.one_percent):
            raise ValueError(f"PenaltyAmount: bound {self.bound.value} with penalty "
                             f"{self.penalty} and 1% {self.one_percent}")


@dataclass(frozen=True)
class EntityPenalty:
    """One entity's penalty on one stock for one day (#033 item 4)."""

    trade_date: dt.date
    holder_id: str                      # the holder whose limit it is: the TM for 20% and 30%
    isin: str
    limits_breached: tuple[str, ...]    # every limit this entity breached on this stock, sorted
    limit_key: str                      # the one whose excess was used: the larger
    excess_shares: Decimal
    close: Decimal                      # day D's CM close
    amount: PenaltyAmount
    cause: LimitCause                   # by CAUSE_PRECEDENCE over every breached check

    @property
    def key(self) -> tuple[str, str]:
        return (self.holder_id, self.isin)

    def __post_init__(self) -> None:
        where = f"{self.trade_date} {self.holder_id} {self.isin}"
        if not self.holder_id.strip() or not self.isin.strip():
            raise ValueError(f"{where}: blank holder or ISIN")
        if not self.limits_breached or tuple(sorted(set(self.limits_breached))) != self.limits_breached:
            raise ValueError(f"{where}: limits_breached {self.limits_breached} must be non-empty, "
                             f"sorted and without repeats")
        for k in self.limits_breached:
            if k not in ENTITY_LIMIT_KEYS:
                raise ValueError(f"{where}: {k!r} is not an entity limit")
        if self.limit_key not in self.limits_breached:
            raise ValueError(f"{where}: limit_key {self.limit_key} is not among {self.limits_breached}")
        if _decimal("excess_shares", self.excess_shares, where) <= 0:
            raise ValueError(f"{where}: excess_shares is {self.excess_shares}")
        if _decimal("close", self.close, where) <= 0:
            raise ValueError(f"{where}: close is {self.close}")
        if self.amount.value != self.excess_shares * self.close:
            raise ValueError(f"{where}: value {self.amount.value} is not excess x close "
                             f"({self.excess_shares} x {self.close})")
        if not isinstance(self.cause, LimitCause):
            raise TypeError(f"{where}: cause must be a LimitCause")


@dataclass(frozen=True)
class NotPriced:
    """A breach that could not be priced, and why: never a penalty of 0 (#033 item 5)."""

    trade_date: dt.date
    holder_id: str
    isin: str
    reason: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.holder_id, self.isin)

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError(f"{self.trade_date} {self.holder_id} {self.isin}: not priced, with "
                             f"no reason")


@dataclass(frozen=True)
class PenaltyResult:
    """Every priced and every unpriced breach for one day. An (entity, stock) appears once."""

    penalties: tuple[EntityPenalty, ...]
    not_priced: tuple[NotPriced, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.penalties, tuple) or not isinstance(self.not_priced, tuple):
            raise TypeError("penalties and not_priced must be tuples")
        everything = [*self.penalties, *self.not_priced]
        days = {e.trade_date for e in everything}
        if len(days) > 1:
            raise ValueError(f"one day at a time; got {sorted(days)}")
        seen: set[tuple[str, str]] = set()
        for e in everything:
            if e.key in seen:
                raise ValueError(f"{e.key} appears twice. FAQ 16 charges once per entity per "
                                 f"stock per day (#033 item 4).")
            seen.add(e.key)

    def total(self, cause: LimitCause) -> Decimal:
        """The day's penalties with this cause. Never one grand total (#033 item 6)."""
        return sum((p.amount.penalty for p in self.penalties if p.cause is cause), Decimal(0))


@dataclass(frozen=True)
class Row6Base:
    """Row 6's base for one breached account and stock: the excess and its value at D's close.
    Never a rupee penalty (#033 item 1): row 6 is per UCC, and uses end-of-day factors."""

    trade_date: dt.date
    tm: str
    ucc: str
    isin: str
    excess_shares: Decimal     # ban_period_excess() of the check
    close: Decimal
    value: Decimal             # excess x close

    def __post_init__(self) -> None:
        where = f"{self.trade_date} {self.tm}/{self.ucc} {self.isin}"
        if _decimal("excess_shares", self.excess_shares, where) <= 0:
            raise ValueError(f"{where}: excess_shares is {self.excess_shares}")
        if _decimal("close", self.close, where) <= 0:
            raise ValueError(f"{where}: close is {self.close}")
        if _decimal("value", self.value, where) != self.excess_shares * self.close:
            raise ValueError(f"{where}: value {self.value} is not excess x close")


# ===========================================================================================
# YOURS TO WRITE: FAQ 16's formula, and the one-penalty-per-entity rule (#033 items 3 to 6).
# The tests are in tests/test_penalty.py.
# ===========================================================================================


def entity_limit_penalty(excess_shares: Decimal, close: Decimal, rules: Rules) -> PenaltyAmount:
    """FAQ 16 on one excess: value = excess x close; 1% of it, at most the cap, at least the floor.

    The rate, cap and floor come from `rules` (RATE_KEY, CAP_KEY, FLOOR_KEY), never from a
    literal. The rate is a float in the YAML: turn it into a Decimal without picking up binary
    float noise. Exact decimals throughout; no rounding.

    Raises TypeError if `excess_shares` or `close` is not a Decimal, and ValueError if either is
    zero or negative (a permitted check has no excess, so it never reaches here).
    """
    where = "entity_limit_penalty"
    if _decimal("excess_shares", excess_shares, where) <= 0:
        raise ValueError(f"{where}: excess_shares is {excess_shares}; a permitted check has no "
                         f"excess and is never priced")
    if _decimal("close", close, where) <= 0:
        raise ValueError(f"{where}: close is {close}; a price is never zero or negative")

    # str() first: Decimal(0.01) would carry the float's binary noise, Decimal("0.01") does not.
    rate = Decimal(str(rules.value(RATE_KEY)))
    cap = Decimal(str(rules.value(CAP_KEY)))
    floor = Decimal(str(rules.value(FLOOR_KEY)))

    value = excess_shares * close
    one_percent = rate * value
    if one_percent > cap:
        penalty, bound = cap, Bound.CAP
    elif one_percent < floor:
        penalty, bound = floor, Bound.FLOOR
    else:
        penalty, bound = one_percent, Bound.NONE      # exactly at a bound changes nothing
    return PenaltyAmount(value=value, one_percent=one_percent, penalty=penalty, bound=bound)


def price_entity_limit_breaches(result: EntityLimitResult, closes: Mapping[str, Decimal | NotComputable],
                                rules: Rules) -> PenaltyResult:
    """Price every row 7 breach of one day: one EntityPenalty per (holder, stock), or a NotPriced.

    `closes` maps ISIN to day D's CM close, or to the NotComputable the reader gave it. An ISIN
    missing from `closes`, or a NotComputable, makes that (holder, stock) a NotPriced with a
    reason naming the ISIN; the other breaches are still priced. Permitted checks are ignored.

    For one (holder, stock): the larger excess decides the amount (on a tie, the check whose
    limit_key sorts first); the cause is the first of CAUSE_PRECEDENCE among the causes of all
    its breached checks; `limits_breached` lists them all, sorted.
    """
    # 1. Group the breached checks by (holder, stock): FAQ 16 charges once per entity per stock.
    groups: dict[tuple[str, str], list] = {}
    for check in result.checks:
        if not check.permitted:
            groups.setdefault((check.holder_id, check.isin), []).append(check)

    penalties: list[EntityPenalty] = []
    not_priced: list[NotPriced] = []
    for (holder, isin), checks in sorted(groups.items()):
        day = checks[0].trade_date

        # 2. A missing or unreadable close: not priced, with its reason; never priced at 0.
        close = closes.get(isin)
        if close is None:
            not_priced.append(NotPriced(day, holder, isin,
                                        f"no CM close for {isin} on {day}"))
            continue
        if isinstance(close, NotComputable):
            not_priced.append(NotPriced(day, holder, isin,
                                        f"no usable CM close for {isin} on {day}: {close.reason}"))
            continue

        # 3. The larger excess decides; on a tie, the limit_key that sorts first.
        used = min(checks, key=lambda c: (-c.excess_shares, c.limit_key))

        # 4. The cause: the first of ACTIVE, UNKNOWN, PASSIVE among all its breaches (#033 B).
        causes = {c.cause for c in checks}
        cause = next(c for c in CAUSE_PRECEDENCE if c in causes)

        penalties.append(EntityPenalty(
            trade_date=day, holder_id=holder, isin=isin,
            limits_breached=tuple(sorted({c.limit_key for c in checks})),
            limit_key=used.limit_key, excess_shares=used.excess_shares, close=close,
            amount=entity_limit_penalty(used.excess_shares, close, rules), cause=cause))

    return PenaltyResult(tuple(penalties), tuple(not_priced))


def ban_period_excess(check: ReductionCheck) -> Decimal:
    """Row 6's base for one breached check (#033 addendum): the distance from today's FutEq
    delta to the permitted range between 0 and the baseline.

    Same side as the baseline: |today| - |baseline|. A fresh position (baseline 0): |today|.
    Crossed zero: |today|, because reducing to 0 was allowed. Uses `baseline` and `today_delta`
    only; `yesterday_delta` is the passive move, which the baseline already leaves out.

    Raises ValueError for a permitted check, and for a breached check whose today is inside the
    permitted range (a check that contradicts itself).
    """
    where = f"{check.trade_date} {check.tm}/{check.ucc} {check.isin}"
    if check.permitted:
        raise ValueError(f"{where}: a permitted check has no excess, so it has no base to value")

    # The permitted range runs from 0 to the baseline, whichever side of 0 the baseline is on.
    low = min(Decimal(0), check.baseline)
    high = max(Decimal(0), check.baseline)
    today = check.today_delta

    if today > high:
        excess = today - high          # grew beyond the baseline, or crossed zero upward
    elif today < low:
        excess = low - today           # grew beyond the baseline, or crossed zero downward
    else:
        raise ValueError(f"{where}: breached, but today's {today} is inside the permitted range "
                         f"[{low}, {high}]; the check contradicts itself")
    return excess
