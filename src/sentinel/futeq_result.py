"""What the FutEq OI stage stores for one day, and the fixed reasons it gives (DECISIONS.md #027).

Plumbing, written by Claude. The store reads and writes these; the runner's `FutEqOutcome` and
`_futeq_stage()` (Chintamani's) build them. They live here, not in the runner, because the
store cannot import the runner.

    FutEqCheck        one stock-day scored against its bound (#027 item 2)
    FutEqNotComputed  one stock-day that could not be scored, and why (#026 item 5, #027 item 7)
    FutEqResult       one day's checks and not-computed stock-days, with the rounding allowance
                      and the checksums of the two files read
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal

from sentinel.delta_types import NotComputable
from sentinel.futeq import (
    CAUSE_ABOVE_UPPER, CAUSE_BELOW_ZERO, CAUSE_EXTRA_NEGATIVE, SideSums, StockDayScore,
)
from sentinel.futeq_join import MISSING_DELTA, UNREADABLE_OPEN_INTEREST

# ---------------------------------------------------------------- the stage's fixed reasons

# The two input kinds, in the order a missing-inputs reason names them (#027 item 6 (b)).
BHAVCOPY = "F&O bhavcopy"
CONTRACT_DELTA = "Contract_Delta"
INPUT_KINDS = (BHAVCOPY, CONTRACT_DELTA)

BHAVCOPY_UNREADABLE = "F&O bhavcopy unreadable"
DELTA_UNREADABLE = "Contract_Delta unreadable"
DIFFERENT_DAYS = "F&O bhavcopy and Contract_Delta from different days"

# A stock-day that cannot be scored. The first two come from the join (futeq_join.py).
NOT_IN_BHAVCOPY = "in combineoi, not in the F&O bhavcopy"
NOT_IN_COMBINEOI = "in the F&O bhavcopy, not in combineoi"
NOT_COMPUTED_REASONS = (UNREADABLE_OPEN_INTEREST, MISSING_DELTA, NOT_IN_BHAVCOPY,
                        NOT_IN_COMBINEOI)


def inputs_missing(kinds) -> str:
    """The whole-stage reason for missing files, naming kinds, never dated files (#027 item 6
    (b)), always in INPUT_KINDS's order, so the replay counts at most three such reasons."""
    kinds = list(kinds)
    if not kinds or len(set(kinds)) != len(kinds) or set(kinds) - set(INPUT_KINDS):
        raise ValueError(f"missing inputs {kinds!r}: name each of {INPUT_KINDS} at most once, "
                         f"and at least one")
    return "inputs missing: " + ", ".join(k for k in INPUT_KINDS if k in kinds)


CAUSES = (CAUSE_EXTRA_NEGATIVE, CAUSE_BELOW_ZERO, CAUSE_ABOVE_UPPER)
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _decimal(value, name: str, where: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{where}: {name} = {value!r} must be a finite Decimal")


def _int(value, name: str, where: str) -> None:
    if type(value) is not int:
        raise ValueError(f"{where}: {name} = {value!r} must be an int")


# ---------------------------------------------------------------- the stored rows

@dataclass(frozen=True)
class FutEqCheck:
    """One stock-day scored against its bound. `netting_share` is None exactly when there is
    nothing to net (absolute 0, #026 item 4 (d)); `first_cause` is None exactly when inside."""

    trade_date: dt.date
    isin: str
    symbol: str
    published: Decimal         # combineoi's FutEq OI
    signed: Decimal            # sum(OI x delta)
    absolute: Decimal          # sum(OI x |delta|)
    open_interest: int         # the bhavcopy's, in shares
    published_oi: int          # combineoi's Open Interest
    extra: int                 # published_oi - open_interest
    upper: Decimal
    inside: bool
    netting_share: Decimal | None
    above_one_side: bool
    first_cause: str | None

    def __post_init__(self) -> None:
        where = f"FutEq check {self.trade_date} {self.symbol or '?'}"
        if not self.isin:
            raise ValueError(f"{where}: a scored stock needs its ISIN")
        if not self.symbol:
            raise ValueError(f"{where}: no symbol")
        for name in ("published", "signed", "absolute", "upper"):
            _decimal(getattr(self, name), name, where)
        for name in ("open_interest", "published_oi", "extra"):
            _int(getattr(self, name), name, where)
        if self.netting_share is not None:
            _decimal(self.netting_share, "netting_share", where)
        if self.extra != self.published_oi - self.open_interest:
            raise ValueError(f"{where}: extra {self.extra} is not published_oi "
                             f"{self.published_oi} - open_interest {self.open_interest}")
        if (self.netting_share is None) != (self.absolute == 0):
            raise ValueError(f"{where}: the netting share is None exactly when there is nothing "
                             f"to net; absolute {self.absolute}, share {self.netting_share}")
        if self.inside != (self.first_cause is None):
            raise ValueError(f"{where}: a first cause is given exactly when outside the bound; "
                             f"inside {self.inside}, first cause {self.first_cause!r}")
        if self.first_cause is not None and self.first_cause not in CAUSES:
            raise ValueError(f"{where}: unknown first cause {self.first_cause!r}")

    @classmethod
    def from_score(cls, trade_date: dt.date, isin: str, symbol: str, sums: SideSums,
                   published_oi: int, score: StockDayScore) -> FutEqCheck:
        """The stored row, copied from the score and its sums: nothing is recomputed here."""
        share = score.netting_share
        return cls(
            trade_date=trade_date, isin=isin, symbol=symbol, published=score.published,
            signed=sums.signed, absolute=sums.absolute, open_interest=sums.open_interest,
            published_oi=published_oi, extra=published_oi - sums.open_interest,
            upper=score.upper, inside=score.inside,
            netting_share=None if isinstance(share, NotComputable) else share,
            above_one_side=score.above_one_side, first_cause=score.cause,
        )


@dataclass(frozen=True)
class FutEqNotComputed:
    """One stock-day that could not be scored. `isin` is "" exactly for a stock in the F&O
    bhavcopy but not in combineoi, which has none (#027 item 7)."""

    trade_date: dt.date
    symbol: str
    isin: str
    reason: str
    detail: str = ""

    def __post_init__(self) -> None:
        where = f"FutEq not computed {self.trade_date} {self.symbol or '?'}"
        if not self.symbol:
            raise ValueError(f"{where}: no symbol")
        if self.reason not in NOT_COMPUTED_REASONS:
            raise ValueError(f"{where}: unknown reason {self.reason!r}")
        if (self.isin == "") != (self.reason == NOT_IN_COMBINEOI):
            raise ValueError(f"{where}: only a stock not in combineoi has no ISIN, and it never "
                             f"has one; ISIN {self.isin!r}, reason {self.reason!r}")


@dataclass(frozen=True)
class FutEqResult:
    """One day's FutEq OI checks and not-computed stock-days, as the stage built them and the
    store keeps them."""

    allowance: Decimal
    bhavcopy_sha256: str
    delta_sha256: str
    checks: tuple[FutEqCheck, ...] = ()
    not_computed: tuple[FutEqNotComputed, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.checks, tuple) or not isinstance(self.not_computed, tuple):
            raise ValueError("FutEqResult: checks and not_computed must each be a tuple")
        if not all(isinstance(c, FutEqCheck) for c in self.checks) or not all(
                isinstance(n, FutEqNotComputed) for n in self.not_computed):
            raise ValueError("FutEqResult: checks hold FutEqCheck, not_computed FutEqNotComputed")
        if not self.checks and not self.not_computed:
            raise ValueError("FutEqResult: empty; combineoi always lists stocks, so a day has at "
                             "least one check or not-computed stock")
        dates = {e.trade_date for e in (*self.checks, *self.not_computed)}
        if len(dates) != 1:
            raise ValueError(f"FutEqResult: more than one trade date, dates {sorted(dates)}")
        if not isinstance(self.allowance, Decimal) or not self.allowance.is_finite() or (
                self.allowance <= 0):
            raise ValueError(f"FutEqResult: allowance {self.allowance!r} must be a Decimal "
                             f"above 0")
        for name in ("bhavcopy_sha256", "delta_sha256"):
            value = getattr(self, name)
            if not isinstance(value, str) or not _SHA256.fullmatch(value):
                raise ValueError(f"FutEqResult: {name} {value!r} is not a sha256")
        isins = [c.isin for c in self.checks] + [n.isin for n in self.not_computed if n.isin]
        twice = sorted({i for i in isins if isins.count(i) > 1})
        if twice:
            raise ValueError(f"FutEqResult: ISIN(s) {twice} appear more than once")
        symbols = [c.symbol for c in self.checks] + [n.symbol for n in self.not_computed]
        twice = sorted({s for s in symbols if symbols.count(s) > 1})
        if twice:
            raise ValueError(f"FutEqResult: symbol(s) {twice} appear more than once; a stock "
                             f"is either scored or not computed, once")

    @property
    def trade_date(self) -> dt.date:
        return (self.checks or self.not_computed)[0].trade_date
