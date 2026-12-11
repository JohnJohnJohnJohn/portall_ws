"""American option pricing on a binomial lattice: QuantLib's native delta and theta, a node-sharing gamma stencil."""

import logging
import math
from datetime import date

import QuantLib as ql

from deskpricer.errors import InvalidInputError
from deskpricer.pricing.constants import (
    DEFAULT_BUMP_RATE_ABS,
    DEFAULT_BUMP_SPOT_REL,
    DEFAULT_BUMP_VOL_ABS,
    GAMMA_STENCIL_TICKS,
    LATTICE_STEP_SEARCH,
    MIN_T_YEARS,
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
from deskpricer.schemas import GreeksOutput


def _grid_steps(t: float, steps: int) -> int:
    """Step count whose time grid reaches maturity ``t``.

    QuantLib lays out ``steps`` intervals of ``t / steps``.  When that division rounds down,
    ``steps * (t / steps)`` falls just short of ``t`` and the American engine, whose exercise test on
    the last step has no tolerance, prices the option one step short.  Walk up two at a time until the
    grid reaches ``t``.  The count's parity is kept because it fixes where the spot sits between the
    tree's nodes, which the gamma stencil relies on.  The widest gap over the whole API domain (steps
    10..5000, expiries to a century) is 18 steps, inside the 62 searched.
    """
    for n in range(steps, steps + LATTICE_STEP_SEARCH, 2):
        if n * (t / n) >= t:
            return n
    return steps


def _value(
    s: float,
    k: float,
    r: float,
    q: float,
    v: float,
    option_type: str,
    valuation_date: ql.Date,
    expiry_date: ql.Date,
    steps: int,
    engine_type: str,
    calendar: ql.Calendar,
    b: float = 0.0,
) -> tuple[float, float, float]:
    """Return ``(npv, delta, theta per calendar day)`` from one American lattice.

    Delta and theta are QuantLib's own, read off the first two steps of the tree.  They are
    differences of nodes of one lattice, so they carry none of the alignment error that a
    separately re-centred tree would.  Theta is instantaneous; ``price_american`` turns it into
    the one-day convention.

    ``valuation_date`` is used as the earliest exercise date
    (``ql.AmericanExercise(valuation_date, expiry_date)``), matching the
    standard listed-equity convention of immediate exercise.  Callers who
    need a T+1 earliest exercise date (e.g. options on futures) should pass
    ``valuation_date + 1`` as the start parameter.
    """
    if steps < 1:
        raise InvalidInputError("steps must be positive", field="steps")
    day_count = default_day_count()
    t = day_count.yearFraction(valuation_date, expiry_date)
    n = _grid_steps(t, steps)
    if n != steps:
        logging.getLogger("deskpricer").debug(
            "Lattice widened from %d to %d steps: QuantLib's time grid stops short of the maturity",
            steps,
            n,
        )

    spot_handle = ql.QuoteHandle(ql.SimpleQuote(s))
    div_ts = ql.YieldTermStructureHandle(ql.FlatForward(valuation_date, q + b, day_count))
    rf_ts = ql.YieldTermStructureHandle(ql.FlatForward(valuation_date, r, day_count))
    vol_ts = ql.BlackVolTermStructureHandle(
        ql.BlackConstantVol(valuation_date, calendar, v, day_count)
    )

    process = ql.BlackScholesMertonProcess(spot_handle, div_ts, rf_ts, vol_ts)
    payoff = ql.PlainVanillaPayoff(ql.Option.Call if option_type == "call" else ql.Option.Put, k)
    option = ql.VanillaOption(payoff, ql.AmericanExercise(valuation_date, expiry_date))
    option.setPricingEngine(ql.BinomialVanillaEngine(process, engine_type, n))

    try:
        return float(option.NPV()), float(option.delta()), float(option.theta()) / 365.0
    except RuntimeError as exc:
        if "negative probability" in str(
            exc
        ):  # CRR only: its up-probability leaves [0, 1] at low vol
            raise InvalidInputError(
                f"Volatility {v} is below what the {engine_type.upper()} lattice can price at {n} steps "
                f"(it needs more than about {abs(r - q - b) * math.sqrt(t / n):.4g} here); "
                "use engine=binomial_jr or raise steps",
                field="v",
            ) from exc
        logging.getLogger("deskpricer").warning(
            "American pricing failed", extra={"error": str(exc)}
        )
        raise InvalidInputError("Pricing failed for the given inputs") from exc


def price_american(
    s: float,
    k: float,
    t: float,
    r: float,
    q: float,
    v: float,
    option_type: str,
    valuation_date: date,
    steps: int,
    engine_type: str,
    b: float = 0.0,
    bump_spot_rel: float = DEFAULT_BUMP_SPOT_REL,
    bump_vol_abs: float = DEFAULT_BUMP_VOL_ABS,
    bump_rate_abs: float = DEFAULT_BUMP_RATE_ABS,
    calendar_name: CalendarLiteral = DEFAULT_CALENDAR,
) -> GreeksOutput:
    """Price an American option and return its Greeks.

    Early exercise is permitted from the valuation date onward
    (``ql.AmericanExercise(valuation_date, expiry_date)``), matching the
    standard listed-equity convention of immediate exercise.  Callers who
    need a T+1 earliest exercise date (e.g. options on futures) should pass
    ``valuation_date + 1`` as the start parameter.

    Delta and theta are QuantLib's own, read off the first two steps of the tree.  Gamma is the second
    difference over two lattices centred an even number of tree half-steps either side of the spot:
    they then share the base lattice's nodes, so the lattice's node-alignment error cancels.  Theta and
    charm are the one-calendar-day change, taken from this lattice and one with the expiry a day earlier.
    Vega and rho are central differences.  ``bump_spot_rel`` is accepted for compatibility but no
    longer used.
    """
    if s <= 0:
        raise InvalidInputError("spot price must be positive", field="s")
    if k <= 0:
        raise InvalidInputError("strike must be positive", field="k")
    if v <= 0:
        raise InvalidInputError("volatility must be positive", field="v")
    if bump_vol_abs <= 0:
        raise InvalidInputError("bump_vol_abs must be positive", field="bump_vol_abs")
    if bump_rate_abs <= 0:
        raise InvalidInputError("bump_rate_abs must be positive", field="bump_rate_abs")

    ql_date = ql_date_from_iso(valuation_date)
    calendar = get_calendar(calendar_name)
    expiry_date = expiry_from_t(ql_date, t, calendar)

    def value(
        spot: float, vol: float = v, rate: float = r, expiry: ql.Date = expiry_date
    ) -> tuple[float, float, float]:
        return _value(
            spot, k, rate, q, vol, option_type, ql_date, expiry, steps, engine_type, calendar, b=b
        )

    price, delta, theta_now = value(s)

    # --- Gamma ---
    # One tree half-step up is a wider spot move than one down, hence the uneven-spacing second difference.
    t_now = default_day_count().yearFraction(ql_date, expiry_date)
    step = math.exp(GAMMA_STENCIL_TICKS * v * math.sqrt(t_now / _grid_steps(t_now, steps)))
    up, down = s * (step - 1.0), s * (1.0 - 1.0 / step)
    gamma = (
        2.0
        * (down * value(s * step)[0] - (up + down) * price + up * value(s / step)[0])
        / (up * down * (up + down))
    )

    # --- Vega: central difference on vol, per 1% (vol-point) ---
    # Cap h_v at v*VOL_BUMP_CAP_FACTOR to keep v - h_v > 0; warn when capped.
    h_v = min(bump_vol_abs, v * VOL_BUMP_CAP_FACTOR)
    if h_v < bump_vol_abs:
        logging.getLogger("deskpricer").warning(
            "American vol bump auto-capped: bump_vol_abs=%.6f -> effective=%.6f (v=%.6f)",
            bump_vol_abs,
            h_v,
            v,
        )
    if h_v <= 0.0 or not math.isfinite(h_v):
        raise InvalidInputError(
            "Vol bump underflowed to zero; use larger vol or bump_vol_abs",
            field="bump_vol_abs",
        )
    try:
        vega = (value(s, v + h_v)[0] - value(s, v - h_v)[0]) / (2.0 * h_v) / 100.0
    except InvalidInputError as exc:  # at low vol it is the down-bumped lattice that fails first
        raise InvalidInputError(
            f"{exc.message} (that lattice was the vega's down bump, at volatility {v - h_v:g}; "
            "a smaller bump_vol_abs also avoids it)",
            field="v",
        ) from exc

    # --- Rho: central difference on rate, per 1% (rate-point) ---
    price_r_up, price_r_down = value(s, v, r + bump_rate_abs)[0], value(s, v, r - bump_rate_abs)[0]
    rho = (price_r_up - price_r_down) / (2.0 * bump_rate_abs) / 100.0

    # --- Theta: one calendar day passing; charm, the change in delta over that day ---
    # Away from early exercise both are the mean of the two lattices' native values, which reproduces the
    # one-day reprice without the price noise of two differently centred trees.  At the exercise boundary
    # the native theta breaks down (its gamma straddles the kink), so there the day's change in the lattice
    # prices and deltas is used instead: the test is time value within four lattice price-noise units of zero
    # (S sigma^2 dt per step) or either day's lattice pricing at the exercise value.
    # When expiry is valuation_date + 1 (t <= 1 day or the (1, 1.5]-day band) a zero-maturity tree prices at 0,
    # so fall back to intrinsic (the European path's rule) instead of a revalue.
    intrinsic = max(s - k, 0.0) if option_type == "call" else max(k - s, 0.0)
    # A lattice never prices below the exercise value.  An out-of-the-money option can be worth less than
    # that tolerance without being at its exercise boundary, so only in-the-money values count.
    def at_exercise_value(value: float) -> bool:
        return intrinsic > 0.0 and value - intrinsic <= 1e-9 * max(s, k)

    exercised = at_exercise_value(price)
    at_boundary = price - intrinsic <= 4.0 * s * v * v * t_now / _grid_steps(t_now, steps)
    if t <= MIN_T_YEARS or expiry_date <= ql_date + 1:
        theta, charm = intrinsic - price, 0.0
    else:
        price_t1, delta_t1, theta_t1 = value(s, v, expiry=expiry_date - 1)
        if at_boundary or at_exercise_value(price_t1):
            theta, charm = price_t1 - price, delta_t1 - delta
        else:
            theta, charm = 0.5 * (theta_now + theta_t1), delta_t1 - delta
    if exercised:
        # Exercising now is optimal, and stays optimal a day later: the value is the exercise value on both
        # dates, so there is no time value, no curvature and no rate or vol sensitivity left.
        delta, gamma, vega, rho, theta, charm = (
            (1.0 if option_type == "call" else -1.0),
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
        )

    return GreeksOutput(
        price=price,
        delta=delta,
        gamma=gamma,
        vega=vega,
        theta=theta,
        rho=rho,
        charm=charm,
    )
