"""Types shared by the delta functions and the harness that scores them (`DECISIONS.md` #024).

The delta maths lives in `sentinel.delta`, which is Chintamani's. This module holds only what
both sides need to agree on, so the harness can be written before the functions it scores.
"""

from __future__ import annotations

from enum import Enum


class Underlying(Enum):
    """What a contract is written on. It picks the vol rule (`rules.yaml`
    `volatility_basis_index` or `volatility_basis_stock`) and the expiry-day end time."""

    INDEX = "index"
    STOCK = "stock"


class NotComputable(Exception):
    """A contract whose delta cannot be computed, with the reason.

    Not an error in the code: an illiquid contract has no traded price, so no implied vol. #024
    item 5 counts these by reason rather than dropping them, so a score never hides how much of
    the file it did not cover. Distinct from `ValueError`, which is reserved for inputs that can
    only reach a function through a bug upstream - an expired contract, a non-positive vol.
    """

    def __init__(self, reason: str, *, detail: str | None = None) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("NotComputable needs a reason; an empty one cannot be grouped or read.")
        super().__init__(reason)
        self.reason = reason
        # Where and what: a file, a line and the raw text. Kept out of `reason` so that the
        # same fault on many lines is one group in the score, not one group per line.
        self.detail = detail
