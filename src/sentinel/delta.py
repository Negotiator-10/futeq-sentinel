"""Option deltas two ways (DECISIONS.md #024). Written by Chintamani.
Rewrite from memory dropped by Chintamani's decision, 16 Nov 2026 (#025).

nse_delta()  reproduces NSE's own method, SURV70553 Annexure 2: Black-Scholes N(d1) on the
             spot price, T-1 historical vol, the RBI repo rate. Call N(d1), put N(d1) - 1,
             future 1.
desk_delta() is a desk's Black-76 on the forward, with the discount factor e^(-rT) as a
             switch, so the harness can attribute the gap between the two one input at a time.
implied_vol() inverts Black-76 for the vol a traded option price implies.

time_to_expiry() turns a valuation moment into NSE's T: whole minutes on a calendar-day basis,
over the minutes in a year. The end time and the divisor are arguments, never constants, so the
worked examples can pass 15:30 and the harness passes the rules.yaml values.

Two kinds of refusal (delta_types.py):
  ValueError     an input that can only arrive through a bug upstream: no time left, a vol of
                 zero or below, a rate given as a percentage, a future sent to implied_vol().
  NotComputable  a fact about the market: an option price no vol can produce.
"""

from __future__ import annotations

import datetime as dt
import math

from sentinel.book import Instrument
from sentinel.delta_types import NotComputable

# Bisection range for implied vol: 0.0001% to 500% annualised. Any real option sits inside.
_IV_LOW, _IV_HIGH = 1e-6, 5.0
_IV_TOLERANCE = 1e-12
_IV_MAX_STEPS = 200


# ---------------------------------------------------------------- time to expiry

def time_to_expiry(valuation: dt.datetime, expiry: dt.date, *,
                   expiry_day_end: dt.time, minutes_in_year: int) -> float:
    """T in years: whole minutes from `valuation` to `expiry_day_end` on the expiry date,
    divided by `minutes_in_year` (SURV70553 Annexure 2).

    The seconds are dropped first, never rounded: a snapshot at 15:00:59 counts from 15:00.
    NSE counts calendar days from midnight to midnight, which is the same as a plain difference
    of the two moments: Example 1, 15:00 on 24 Sep to 15:30 on 30 Sep, is 6 days and 30 minutes,
    8,670 minutes, exactly NSE's figure.
    """
    # Say what is allowed, so NaN, infinity, zero and negatives all fail: a year has a finite,
    # positive number of minutes. Checked first, before it can divide anything.
    if not (math.isfinite(minutes_in_year) and minutes_in_year > 0):
        raise ValueError(f"minutes_in_year = {minutes_in_year}: must be a number above zero")

    start = valuation.replace(second=0, microsecond=0)        # truncate to the whole minute
    end = dt.datetime.combine(expiry, expiry_day_end)
    minutes = (end - start).total_seconds() / 60

    if minutes <= 0:
        # NSE's end-of-day file leaves out its own day's expiries, so a contract with no time
        # left can only arrive through a bug upstream. Never return a T of zero or below.
        raise ValueError(
            f"no time left: valuation {valuation} is at or after the expiry-day end {end}")
    return minutes / minutes_in_year


# ---------------------------------------------------------------- shared checks and maths

def _check_time_and_rate(t: float, rate: float) -> None:
    # Each guard says what is allowed and refuses everything else, so NaN and infinity
    # fail it: any comparison with NaN is False.
    if not (math.isfinite(t) and t > 0):
        raise ValueError(f"t = {t}: an option with no time left cannot reach a delta function")
    if not (math.isfinite(rate) and -1 < rate < 1):
        # config/repo_rate.csv stores 5.50 (per cent); d1 needs 0.055. Passed through
        # unconverted, 5.5 would still run and shift every delta, so it is refused loudly.
        raise ValueError(f"rate = {rate}: give it as a fraction (0.055), not a percentage (5.5)")


def _check_vol(vol: float) -> None:
    if not (math.isfinite(vol) and vol > 0):
        raise ValueError(f"vol = {vol}: volatility must be a number above zero")


def _check_positive(**prices: float) -> None:
    for name, value in prices.items():
        if not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} = {value}: must be a number above zero")


def _norm_cdf(x: float) -> float:
    """N(x), the standard normal cumulative distribution. erfc keeps the far tails accurate,
    where 0.5 * (1 + erf(x)) would lose digits."""
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def _black76_d1(forward: float, strike: float, t: float, vol: float) -> float:
    """Black-76's d1 on the forward: no rT term, because the forward already carries it."""
    return (math.log(forward / strike) + 0.5 * vol * vol * t) / (vol * math.sqrt(t))


# ---------------------------------------------------------------- NSE's method

def nse_delta(kind: Instrument, *, spot: float, strike: float,
              t: float, rate: float, vol: float) -> float:
    """NSE's FutEq delta: SURV70553 Annexure 2 for index options, SURV71090 Annexure 2 for
    single stocks (the same formula, with underlying vol only).

        d1 = [ln(S/K) + (Rf + 0.5 * vol^2) * T] / (vol * sqrt(T))
        call = N(d1), put = N(d1) - 1, future = 1

    `vol` is the annualised vol from FOVOLT. NSE's end-of-day Contract_Delta file uses the
    trade date's column N, for indices and stocks alike (rules.yaml
    contract_delta_file_vol_day and contract_delta_file_vol_column, #024 items 10 and 12).
    The SOPs' intraday reading is T-1, column N for an index and column F for a stock.
    `rate` is the repo rate as a fraction.
    """
    _check_time_and_rate(t, rate)
    if kind is Instrument.FUT:
        return 1.0                                  # Annexure 2 para 1.6: exactly 1
    _check_vol(vol)
    _check_positive(spot=spot, strike=strike)

    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * t) / (vol * math.sqrt(t))
    if kind is Instrument.CE:
        return _norm_cdf(d1)
    if kind is Instrument.PE:
        return _norm_cdf(d1) - 1.0
    raise ValueError(f"unknown instrument {kind!r}")


# ---------------------------------------------------------------- the desk's method

def desk_delta(kind: Instrument, *, forward: float, strike: float,
               t: float, rate: float, vol: float, discounted: bool) -> float:
    """A desk's Black-76 delta on the forward.

        d1 = [ln(F/K) + 0.5 * vol^2 * T] / (vol * sqrt(T))
        call = N(d1), put = N(d1) - 1, each times e^(-rT) when `discounted`

    With F = S * e^(rT), ln(F/K) = ln(S/K) + rT, so d1 equals NSE's exactly: undiscounted and
    at the same vol, desk_delta() equals nse_delta() (the spot-to-forward puzzle, 13 Nov). The
    harness's anchor test checks that on every contract.

    A future is 1, as NSE counts it, so both methods differ only on options (my decision,
    13 Nov). Measured against spot rather than the futures price it would be e^(rT).
    """
    _check_time_and_rate(t, rate)
    if kind is Instrument.FUT:
        return 1.0
    _check_vol(vol)
    _check_positive(forward=forward, strike=strike)

    n_d1 = _norm_cdf(_black76_d1(forward, strike, t, vol))
    if kind is Instrument.CE:
        delta = n_d1
    elif kind is Instrument.PE:
        delta = n_d1 - 1.0
    else:
        raise ValueError(f"unknown instrument {kind!r}")
    return math.exp(-rate * t) * delta if discounted else delta


# ---------------------------------------------------------------- implied vol

def _black76_price(kind: Instrument, forward: float, strike: float,
                   t: float, rate: float, vol: float) -> float:
    """Black-76 price of a European option on the forward, discounted at e^(-rT)."""
    d1 = _black76_d1(forward, strike, t, vol)
    d2 = d1 - vol * math.sqrt(t)
    discount = math.exp(-rate * t)
    if kind is Instrument.CE:
        return discount * (forward * _norm_cdf(d1) - strike * _norm_cdf(d2))
    return discount * (strike * _norm_cdf(-d2) - forward * _norm_cdf(-d1))


def implied_vol(kind: Instrument, *, price: float, forward: float,
                strike: float, t: float, rate: float) -> float:
    """The vol at which Black-76 gives `price`, found by bisection.

    A price outside the no-arbitrage bounds has no vol, and raises NotComputable: a stale or
    illiquid price is a fact about the market, counted by reason in the score (#024 item 4),
    not a bug. Each reason is a fixed category so the score can count it; the contract's own
    numbers go in `detail`.
        call: discounted intrinsic < price < discounted forward
        put:  discounted intrinsic < price < discounted strike
    """
    if kind is Instrument.FUT:
        raise ValueError("a future has no implied vol: it cannot reach implied_vol()")
    if kind not in (Instrument.CE, Instrument.PE):
        raise ValueError(f"unknown instrument {kind!r}")
    _check_time_and_rate(t, rate)
    _check_positive(forward=forward, strike=strike)
    if not math.isfinite(price):
        # A missing price is filtered upstream as NotComputable("no traded price"); a NaN
        # reaching here is a reader bug. Zero or negative prices stay NotComputable below.
        raise ValueError(f"price = {price}: not a number")

    discount = math.exp(-rate * t)
    if kind is Instrument.CE:
        lower, upper = discount * max(forward - strike, 0.0), discount * forward
    else:
        lower, upper = discount * max(strike - forward, 0.0), discount * strike

    if price <= lower:
        raise NotComputable("implied vol: price at or below the discounted intrinsic",
                            detail=f"price {price}, discounted intrinsic {lower:.6f}")
    if price >= upper:
        raise NotComputable("implied vol: price at or above the upper bound",
                            detail=f"price {price}, upper bound {upper:.6f}")

    # Price rises with vol, so bisect between the two ends of the range.
    low, high = _IV_LOW, _IV_HIGH
    if _black76_price(kind, forward, strike, t, rate, high) < price:
        raise NotComputable("implied vol: needs a vol above the search range",
                            detail=f"price {price}, range top {_IV_HIGH}")
    if _black76_price(kind, forward, strike, t, rate, low) > price:
        raise NotComputable("implied vol: needs a vol below the search range",
                            detail=f"price {price}, range bottom {_IV_LOW}")

    for _ in range(_IV_MAX_STEPS):
        mid = 0.5 * (low + high)
        if _black76_price(kind, forward, strike, t, rate, mid) < price:
            low = mid
        else:
            high = mid
        if high - low < _IV_TOLERANCE:
            break
    return 0.5 * (low + high)
