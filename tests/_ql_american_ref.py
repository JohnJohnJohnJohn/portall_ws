"""Independent American reference for the tests: QuantLib's finite-difference solver, which has no lattice.

Reference oracle
----------------
The service prices Americans on a binomial lattice and reads most Greeks off that lattice, so a test that
compares it with a recorded copy of its own output proves only that nothing changed.  This oracle solves the
same pricing problem by a different method and returns the service's seven outputs in its units and
conventions (vega and rho per point, theta and charm as the one-calendar-day revalue).  Against a 1600 x 1000
grid the price agrees to about 1e-5, delta to 1e-4 and the one-day theta to 1e-6.  Delta and gamma lose
accuracy at the early-exercise boundary, where the true value is discontinuous, so tests should not pin them
there.  Not shipped in the package.
"""

import math
from datetime import date

import QuantLib as ql

from _bsm_ref import sync_eval_date
from deskpricer.pricing.conventions import (
    DEFAULT_CALENDAR,
    CalendarLiteral,
    default_day_count,
    expiry_from_t,
    get_calendar,
    ql_date_from_iso,
)
from deskpricer.pricing.constants import MIN_T_YEARS

GRID = (800, 400, 30)  # time steps, spot steps, damping steps
FINE_GRID = (1600, 1000, 40)
VOL_BUMP, RATE_BUMP = 0.005, 0.001


def _solve(
    s: float,
    k: float,
    r: float,
    q: float,
    v: float,
    option_type: str,
    ql_date: ql.Date,
    expiry: ql.Date,
    calendar: ql.Calendar,
    b: float,
    grid: tuple[int, int, int] = GRID,
) -> ql.VanillaOption:
    day_count = default_day_count()
    process = ql.BlackScholesMertonProcess(
        ql.QuoteHandle(ql.SimpleQuote(s)),
        ql.YieldTermStructureHandle(ql.FlatForward(ql_date, q + b, day_count)),
        ql.YieldTermStructureHandle(ql.FlatForward(ql_date, r, day_count)),
        ql.BlackVolTermStructureHandle(ql.BlackConstantVol(ql_date, calendar, v, day_count)),
    )
    option = ql.VanillaOption(
        ql.PlainVanillaPayoff(ql.Option.Call if option_type == "call" else ql.Option.Put, k),
        ql.AmericanExercise(ql_date, expiry),
    )
    option.setPricingEngine(
        ql.FdBlackScholesVanillaEngine(process, *grid, ql.FdmSchemeDesc.CrankNicolson())
    )
    return option


def price_american(
    s: float,
    k: float,
    t: float,
    r: float,
    q: float,
    v: float,
    option_type: str,
    valuation_date: date,
    b: float = 0.0,
    calendar_name: CalendarLiteral = DEFAULT_CALENDAR,
) -> dict[str, float]:
    """Price an American option and return price, delta, gamma, vega, rho, theta and charm."""
    with sync_eval_date(valuation_date):
        ql_date = ql_date_from_iso(valuation_date)
        calendar = get_calendar(calendar_name)
        expiry = expiry_from_t(ql_date, t, calendar)

        def solve(
            spot: float = s, vol: float = v, rate: float = r, matures: ql.Date = expiry
        ) -> ql.VanillaOption:
            return _solve(spot, k, rate, q, vol, option_type, ql_date, matures, calendar, b)

        now = solve()
        price, delta, gamma = float(now.NPV()), float(now.delta()), float(now.gamma())
        vega = (
            (solve(vol=v + VOL_BUMP).NPV() - solve(vol=v - VOL_BUMP).NPV()) / (2 * VOL_BUMP) / 100.0
        )
        rho = (
            (solve(rate=r + RATE_BUMP).NPV() - solve(rate=r - RATE_BUMP).NPV())
            / (2 * RATE_BUMP)
            / 100.0
        )
        if t <= MIN_T_YEARS or expiry <= ql_date + 1:
            intrinsic = max(s - k, 0.0) if option_type == "call" else max(k - s, 0.0)
            theta, charm = intrinsic - price, 0.0
        else:
            prev = solve(matures=expiry - 1)
            theta, charm = prev.NPV() - price, prev.delta() - delta
    return {
        "price": price,
        "delta": delta,
        "gamma": gamma,
        "vega": vega,
        "rho": rho,
        "theta": theta,
        "charm": charm,
    }


def cross_greeks(
    s: float,
    k: float,
    t: float,
    r: float,
    q: float,
    v: float,
    option_type: str,
    valuation_date: date,
) -> tuple[float, float]:
    """Vanna (per $1 of spot per vol-point) and volga (per vol-point squared) from a fine grid and narrow stencils."""
    spot_half, vol_half = min(0.02, 0.05 * v * math.sqrt(t)), 0.005
    with sync_eval_date(valuation_date):
        ql_date = ql_date_from_iso(valuation_date)
        calendar = get_calendar("null")
        expiry = expiry_from_t(ql_date, t, calendar)

        def npv(spot: float, vol: float) -> float:
            return _solve(
                spot, k, r, q, vol, option_type, ql_date, expiry, calendar, 0.0, FINE_GRID
            ).NPV()

        ds = s * spot_half
        return (
            (
                npv(s + ds, v + vol_half)
                - npv(s + ds, v - vol_half)
                - npv(s - ds, v + vol_half)
                + npv(s - ds, v - vol_half)
            )
            / (4 * ds * vol_half * 100.0),
            (npv(s, v + vol_half) - 2 * npv(s, v) + npv(s, v - vol_half)) / (100 * vol_half) ** 2,
        )
