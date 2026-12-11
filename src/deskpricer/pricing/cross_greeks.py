"""Vanna and volga: closed form for European options, a finite-difference grid for American ones."""

import logging
import math
from datetime import date

import QuantLib as ql

from deskpricer.errors import InvalidInputError
from deskpricer.pricing.bsm_fast import _BSMCache
from deskpricer.pricing.constants import (
    CROSS_GREEKS_GRID,
    CROSS_GREEKS_VOL_BUMP,
    VOL_BUMP_CAP_FACTOR,
)
from deskpricer.pricing.conventions import (
    DEFAULT_CALENDAR,
    CalendarLiteral,
    default_day_count,
    expiry_from_t,
    get_calendar,
    ql_date_from_iso,
)
from deskpricer.pricing.equivalence import american_is_european_equivalent


def compute_cross_greeks(
    s: float,
    k: float,
    t: float,
    r: float,
    q: float,
    v: float,
    option_type: str,
    style: str,
    valuation_date: date,
    b: float = 0.0,
    calendar_name: CalendarLiteral = DEFAULT_CALENDAR,
) -> tuple[float, float]:
    """Compute vanna and volga for a single market state.

    Unit conventions
    ----------------
    Vanna is returned as ∂²V / ∂S ∂σ  per **$1 absolute move in spot** per
    **1 vol-point** (1% absolute).  Volga is returned as ∂²V / ∂σ²  per
    **(1 vol-point)²**.  Both denominators use the same vol-point unit system,
    so the two Greeks are dimensionally consistent when combined in a
    vanna-volga PnL expansion:
        vanna_pnl = vanna * ΔS_dollars * Δσ_points
        volga_pnl = 0.5 * volga * (Δσ_points)²

    Estimators
    ----------
    European options, and Americans whose early-exercise right is worthless, use the closed form.
    Other Americans are priced on a finite-difference grid, which has no lattice nodes whose alignment
    could leak into a second difference.  Vanna is the change in the solver's own delta across a vol
    bump of ``CROSS_GREEKS_VOL_BUMP``; volga is the second difference of its prices over twice that,
    wide enough to keep the solver's price noise out of the result.
    """
    if s <= 0:
        raise InvalidInputError("spot price must be positive", field="s")
    if v <= 0:
        raise InvalidInputError("volatility must be positive", field="v")
    ql_date = ql_date_from_iso(valuation_date)
    calendar = get_calendar(calendar_name)
    expiry_date = expiry_from_t(ql_date, t, calendar)

    if style == "european" or american_is_european_equivalent(option_type, r, q, b):
        c = _BSMCache(s, k, default_day_count().yearFraction(ql_date, expiry_date), r, q + b, v)
        return (
            -c.exp_q_t * c.pdf_d1 * c.d2 / v / 100.0,
            s * c.exp_q_t * c.pdf_d1 * c.sqrt_t * c.d1 * c.d2 / v / 1e4,
        )

    payoff = ql.PlainVanillaPayoff(ql.Option.Call if option_type == "call" else ql.Option.Put, k)
    exercise = ql.AmericanExercise(ql_date, expiry_date)
    day_count = default_day_count()

    def value(vol: float) -> tuple[float, float]:
        """``(price, delta)`` on the cross-greeks grid at volatility ``vol``."""
        process = ql.BlackScholesMertonProcess(
            ql.QuoteHandle(ql.SimpleQuote(s)),
            ql.YieldTermStructureHandle(ql.FlatForward(ql_date, q + b, day_count)),
            ql.YieldTermStructureHandle(ql.FlatForward(ql_date, r, day_count)),
            ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_date, calendar, vol, day_count)),
        )
        option = ql.VanillaOption(payoff, exercise)
        option.setPricingEngine(
            ql.FdBlackScholesVanillaEngine(
                process, *CROSS_GREEKS_GRID, ql.FdmSchemeDesc.CrankNicolson()
            )
        )
        try:
            return float(option.NPV()), float(option.delta())
        except RuntimeError as exc:  # known-bad inputs reach the solver as QuantLib errors
            logging.getLogger("deskpricer").warning(
                "Cross-greeks pricing failed", extra={"error": str(exc)}
            )
            raise InvalidInputError("Pricing failed for the given inputs") from exc

    h = min(
        CROSS_GREEKS_VOL_BUMP, 0.5 * v * VOL_BUMP_CAP_FACTOR
    )  # keeps the wide stencil inside (0, v)
    price = value(v)[0]
    _, delta_up = value(v + h)
    _, delta_down = value(v - h)
    vanna = (delta_up - delta_down) / (2.0 * h) / 100.0
    volga = (value(v + 2 * h)[0] - 2.0 * price + value(v - 2 * h)[0]) / (200.0 * h) ** 2
    if not math.isfinite(vanna) or not math.isfinite(volga):
        raise InvalidInputError(
            "Cross-greeks computation produced non-finite result; "
            "inputs may be at numerical limits",
            field="v",
        )
    return vanna, volga
