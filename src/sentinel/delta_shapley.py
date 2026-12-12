"""Shapley attribution of the delta gap (DECISIONS.md #024 item 8).

The gap desk_delta - nse_delta is split among the switches that turn NSE's inputs into the
desk's (forward, vol, discount). A switch's effect depends on which others are already on,
because d1 is not linear in its inputs, so no single order is fair. Shapley's rule: take every
order of turning the switches on, measure each switch's effect in each order (the corner just
after it went on, minus the corner just before), and average over all the orders.

In any one order the effects telescope: (v(A) - v(0)) + (v(AB) - v(A)) + ... = v(all) - v(0).
So every order's effects sum to the gap exactly, and so does their average.

Written by Chintamani with AI assistance in chat, given in chat and put in verbatim, against
Claude's tests (9a5310b).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from itertools import permutations


def shapley_shares(value: Callable[[frozenset[str]], float],
                   switches: Iterable[str]) -> dict[str, float]:
    """Each switch's Shapley share of value(all switches on) - value(none on).

    `value` takes the frozenset of switches turned on and returns the delta at that corner.
    `switches` is read exactly once, so a one-pass generator works. Works for any number of
    switches: the caller chooses them.
    """
    names = tuple(switches)                       # read the input once, and only once
    if len(set(names)) != len(names):
        raise ValueError(f"switches named more than once: {names}")

    # Each corner is priced once: n switches have 2^n corners, but n! orders visit them
    # many times over.
    corners: dict[frozenset[str], float] = {}

    def at(on: frozenset[str]) -> float:
        if on not in corners:
            corners[on] = value(on)
        return corners[on]

    totals = {name: 0.0 for name in names}
    orders = list(permutations(names))            # every order of turning them on
    for order in orders:
        on: frozenset[str] = frozenset()
        for name in order:
            after = on | {name}                   # still a frozenset
            totals[name] += at(after) - at(on)    # this switch's effect in this order
            on = after

    return {name: float(totals[name] / len(orders)) for name in names}
