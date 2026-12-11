"""Implied volatility solver via QuantLib."""

import logging
import math
from datetime import date

import QuantLib as ql

from deskpricer.errors import InvalidInputError, UnsupportedCombinationError
from deskpricer.pricing.american import _grid_steps
from deskpricer.pricing.constants import (
    DEFAULT_BUMP_VOL_ABS,
    DEFAULT_STEPS,
    IV_HIGH_VOL_WARNING_THRESHOLD,
    IV_LATTICE_BOUND_SLACK,
    IV_LATTICE_MAX_JUMP,
    IV_LATTICE_MIN_VOL_MARGIN,
    IV_LOW_VEGA_WARNING_THRESHOLD,
    IV_REPRICE_RELATIVE_TOLERANCE,
    IV_SOLVER_DEFAULT_ACCURACY,
    IV_SOLVER_MAX_ITERATIONS,
    IV_SOLVER_VOL_HI,
    IV_SOLVER_VOL_HI_RETRY,
    IV_SOLVER_VOL_LO,
    IV_SOLVER_VOL_LO_RETRY,
    IV_TOLERANCE_MULTIPLIER_ANALYTIC,
    IV_TOLERANCE_MULTIPLIER_TREE,
    MIN_T_YEARS,
)
from deskpricer.pricing.conventions import (
    DEFAULT_CALENDAR,
    CalendarLiteral,
    default_day_count,
    expiry_from_t,
    get_calendar,
    ql_date_from_iso,
)
from deskpricer.pricing.engine import ENGINE_MAP
from deskpricer.pricing.equivalence import american_is_european_equivalent
from deskpricer.schemas import EngineLiteral, ImpliedVolOutput

_INV_SQRT_2PI = 1.0 / math.sqrt(2.0 * math.pi)

assert IV_SOLVER_VOL_LO < IV_SOLVER_VOL_HI, "IV solver primary bounds must form a bracket"
assert IV_SOLVER_VOL_LO_RETRY < IV_SOLVER_VOL_HI_RETRY, "IV solver retry bounds must form a bracket"

_LATTICE_UNDEFINED = ("Binomial lattice is undefined across the solver range for these inputs; "
                      "try more steps or engine=binomial_jr")
_BELOW_LATTICE_MIN = ("Target price {price:.6f} implies a volatility below the lattice minimum {lo:.4g} "
                      "at {n} steps (the option sits at its no-arbitrage floor); raise steps for finer resolution")


def compute_implied_vol(
    s: float,
    k: float,
    t: float,
    r: float,
    q: float,
    target_price: float,
    option_type: str,
    style: str,
    engine: EngineLiteral,
    valuation_date: date,
    b: float = 0.0,
    steps: int = DEFAULT_STEPS,
    accuracy: float = IV_SOLVER_DEFAULT_ACCURACY,
    max_iterations: int = IV_SOLVER_MAX_ITERATIONS,
    calendar_name: CalendarLiteral = DEFAULT_CALENDAR,
    verify_reprice: bool = True,
    european_fallback: bool = False,
) -> ImpliedVolOutput:
    """Solve for implied volatility on the engine that prices the option (CONVENTIONS.md §4.2)."""
    if not math.isfinite(t):
        raise InvalidInputError("time to expiry must be a finite number", field="t")
    effective_t = max(t, MIN_T_YEARS)
    ql_date = ql_date_from_iso(valuation_date)
    calendar = get_calendar(calendar_name)
    expiry_date = expiry_from_t(ql_date, effective_t, calendar)
    day_count = default_day_count()

    spot_handle = ql.QuoteHandle(ql.SimpleQuote(s))
    div_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_date, q + b, day_count))
    rf_ts = ql.YieldTermStructureHandle(ql.FlatForward(ql_date, r, day_count))

    if option_type not in ("call", "put"):
        raise InvalidInputError(
            f"option_type must be 'call' or 'put'; got {option_type}", field="type")

    payoff = ql.PlainVanillaPayoff(ql.Option.Call if option_type == "call" else ql.Option.Put, k)

    # Pre-check no-arbitrage bounds, discounted at the solver's whole-day T (the raw t lets deep-ITM
    # targets in the half-day gap through): Europeans get the discounted asset/strike bounds; Americans
    # also carry the immediate-exercise right, tightening them to max(intrinsic, European floor).
    eff_t_grid = day_count.yearFraction(ql_date, expiry_date)
    df_r = math.exp(-r * eff_t_grid)
    df_qb = math.exp(-(q + b) * eff_t_grid)
    if option_type == "call":
        lower_bound, upper_bound = max(0.0, s * df_qb - k * df_r), s * df_qb
    else:
        lower_bound, upper_bound = max(0.0, k * df_r - s * df_qb), k * df_r
    eu_lower = lower_bound
    intrinsic = 0.0
    if style == "american":
        intrinsic, ceiling = (s - k, s) if option_type == "call" else (k - s, k)
        lower_bound, upper_bound = max(intrinsic, lower_bound), max(ceiling, upper_bound)
    # A price only a European can have (e.g. a stale settlement print below immediate-
    # exercise value): reject it with the remedy, unless the labelled fallback is requested.
    fallback = style == "american" and european_fallback and eu_lower <= target_price < lower_bound
    lower_bound = eu_lower if fallback else lower_bound

    # A lattice-solved American can sit a discretisation error below the European floor, as /greeks prices an
    # option whose time value is smaller than that error: tolerate that much, so /impliedvol takes its own price.
    # CRR matches the drift only to first order, which adds (r - q - b)^2 T^2 / 2 of spot over steps.  Below the
    # exercise value, and on the closed form, the floor is exact.
    lattice_slack = (
        (IV_LATTICE_BOUND_SLACK + 0.5 * ((r - q - b) * eff_t_grid) ** 2) * s / steps
        if style == "american" and not fallback and lower_bound > intrinsic
        and not american_is_european_equivalent(option_type, r, q, b)
        else 0.0
    )

    below_floor = (f"Target price {target_price:.6f} is below the no-arbitrage lower bound "
                   f"{lower_bound:.6f} (S={s}, K={k}, r={r}, q={q}, b={b}, T={eff_t_grid:.6f})")
    under_floor = target_price < lower_bound  # only the lattice slack lets a price through here
    if target_price < lower_bound - lattice_slack:
        hint = ("; valid for a European option: pass european_fallback=true to solve it as one"
                if eu_lower <= target_price < lower_bound else "")
        raise InvalidInputError(below_floor + hint, field="price")
    if target_price > upper_bound:
        raise InvalidInputError(
            f"Target price {target_price:.6f} is above the no-arbitrage upper bound {upper_bound:.6f} "
            f"(S={s}, K={k}, r={r}, q={q}, b={b}, T={eff_t_grid:.6f})", field="price",
        )
    if target_price == 0.0:  # unreachable for sigma > 0: the boundary solution is sigma -> 0
        return ImpliedVolOutput(implied_vol=0.0, npv_at_iv=0.0, vega_at_iv=0.0)

    # Live-quote vol surface so the solver can move it; the initial value is never read.
    vol_quote = ql.SimpleQuote(0.0)
    vol_ts = ql.BlackVolTermStructureHandle(
        ql.BlackConstantVol(ql_date, calendar, ql.QuoteHandle(vol_quote), day_count)
    )
    process = ql.BlackScholesMertonProcess(spot_handle, div_ts, rf_ts, vol_ts)

    if style == "european":
        if engine != "analytic":
            raise UnsupportedCombinationError(
                f"European implied vol only supports analytic engine; got {engine}", field="engine")
        exercise = ql.EuropeanExercise(expiry_date)
        engine_cls = ql.AnalyticEuropeanEngine
        ql_engine = None

    elif style == "american":
        if engine == "analytic":
            raise UnsupportedCombinationError(
                "American style does not support analytic engine", field="engine")
        ql_engine = ENGINE_MAP.get(engine)
        if ql_engine is None:
            raise UnsupportedCombinationError(
                f"Unknown engine {engine} for american style", field="engine")
        exercise = ql.AmericanExercise(ql_date, expiry_date)
        engine_cls = None
        # Closed form when early exercise is provably worthless (as /greeks prices it), or on fallback.
        if fallback or american_is_european_equivalent(option_type, r, q, b):
            exercise, engine_cls = ql.EuropeanExercise(expiry_date), ql.AnalyticEuropeanEngine

    else:
        raise UnsupportedCombinationError(f"Unknown style: {style}", field="style")

    option = ql.VanillaOption(payoff, exercise)
    if engine_cls is not None:
        option.setPricingEngine(engine_cls(process))
    else:
        # The solve inverts this lattice directly, so steps sets its accuracy and cost (~15 tree
        # builds) — the very lattice /greeks builds for the same request, guard included.
        lattice_steps = _grid_steps(eff_t_grid, steps)
        option.setPricingEngine(ql.BinomialVanillaEngine(process, ql_engine, lattice_steps))

    def price_error(vol: float) -> float:
        """NPV(vol) - target; never raises (a C++ solver callback must not leak): undefined -> NaN, overflow -> inf."""
        vol_quote.setValue(vol)
        try:
            npv = float(option.NPV())
        except RuntimeError:  # "negative probability": lattice undefined at this vol
            return math.nan
        return npv - target_price if math.isfinite(npv) else math.inf

    def lattice_vega(vol: float) -> float:
        """Central vol difference per 1 vol-point; forward where the down-bump is below the lattice minimum."""
        h = min(DEFAULT_BUMP_VOL_ABS, 0.5 * vol)
        up, down = price_error(vol + h), price_error(vol - h)
        if math.isnan(up):
            return math.nan
        return (up - down) / (200.0 * h) if not math.isnan(down) else (up - npv_at_iv + target_price) / (100.0 * h)

    bracket: dict[str, float] = {}  # the lattice's effective vol window, for error messages

    def solve(vol_lo: float, vol_hi: float) -> float:
        if engine_cls is not None:
            return float(option.impliedVolatility(
                target_price, process, accuracy, max_iterations, vol_lo, vol_hi))
        # QuantLib's impliedVolatility() would substitute its own built-in FD engine for American
        # exercise, so invert the requested lattice directly.  A lattice is only trustworthy while
        # its per-step jump sigma*sqrt(dt) is small, and undefined ("negative probability") below
        # ~|carry drift|*sqrt(dt) or above a jump of ~2: clamp/walk both ends in, then let Brent work.
        dt = eff_t_grid / lattice_steps
        vol_lo = max(vol_lo, IV_LATTICE_MIN_VOL_MARGIN * abs(r - (q + b)) * math.sqrt(dt))
        vol_hi = min(vol_hi, IV_LATTICE_MAX_JUMP / math.sqrt(dt))
        while True:
            if vol_lo >= vol_hi:  # the trustworthy window is empty for these inputs
                raise InvalidInputError(_LATTICE_UNDEFINED, field="price")
            lo_err, hi_err = price_error(vol_lo), price_error(vol_hi)
            if not (math.isnan(lo_err) or math.isnan(hi_err)):
                break
            vol_lo, vol_hi = vol_lo * (1.5 if math.isnan(lo_err) else 1.0), (
                vol_hi / 1.5 if math.isnan(hi_err) else vol_hi)
        bracket.update(lo=vol_lo, hi=vol_hi)
        if lo_err > 0.0:  # above target even at the lattice's lowest vol: not even the lattice's error covers it
            raise InvalidInputError(
                below_floor if under_floor else _BELOW_LATTICE_MIN.format(price=target_price, lo=vol_lo, n=steps),
                field="price")
        solver = ql.Brent()
        solver.setMaxEvaluations(max_iterations)
        root = float(solver.solve(price_error, accuracy, 0.5 * (vol_lo + vol_hi), vol_lo, vol_hi))
        err = price_error(root)  # a non-finite objective inside the bracket can derail Brent
        if not math.isfinite(err) or abs(err) > 0.05 * abs(target_price):
            raise RuntimeError("lattice solve did not converge to a root")
        return root

    try:
        implied_vol = solve(IV_SOLVER_VOL_LO, IV_SOLVER_VOL_HI)
    except RuntimeError as exc:
        # Analytic: only a bracketing failure is a known-bad price; anything else is unexpected
        # and must surface as a 500.  Lattice: any solver failure means this price has no root.
        if engine_cls is not None and "root not bracketed" not in str(exc).lower():
            raise
        logging.getLogger("deskpricer").warning(
            "IV solver root not bracketed with bounds [%.0e, %.1f]; retrying with "
            "[%.0e, %.1f] for target_price=%.6f s=%.2f k=%.2f t=%.6f",
            IV_SOLVER_VOL_LO, IV_SOLVER_VOL_HI, IV_SOLVER_VOL_LO_RETRY, IV_SOLVER_VOL_HI_RETRY,
            target_price, s, k, t,
        )
        try:
            implied_vol = solve(IV_SOLVER_VOL_LO_RETRY, IV_SOLVER_VOL_HI_RETRY)
        except RuntimeError as exc2:
            hint = f"; this lattice resolves [{bracket['lo']:.4g}, {bracket['hi']:.4g}] at {steps} steps, raise steps to widen it" if bracket else ""
            raise InvalidInputError(
                f"Target price implies volatility outside solver bounds "
                f"[{IV_SOLVER_VOL_LO}, {IV_SOLVER_VOL_HI}]{hint}", field="price",
            ) from exc2

    # NPV at the solved vol on the very engine that was inverted: npv_at_iv is a true residual.
    try:
        vol_quote.setValue(implied_vol)
        npv_at_iv = float(option.NPV())
    except RuntimeError as exc:
        raise InvalidInputError("Pricing failed at solved implied volatility", field="price") from exc

    if not math.isfinite(implied_vol) or not math.isfinite(npv_at_iv):
        raise InvalidInputError("Solver returned non-finite implied volatility", field="price")

    if implied_vol > IV_HIGH_VOL_WARNING_THRESHOLD:
        logging.getLogger("deskpricer").warning(
            "Solved implied volatility %.2f%% exceeds %.0f%%. Target price=%.4f, s=%.2f, k=%.2f, "
            "t=%.6f. This usually indicates a data-quality issue.",
            implied_vol * 100, IV_HIGH_VOL_WARNING_THRESHOLD * 100, target_price, s, k, t,
        )

    # Conditioning measure: IV error scales as 1/vega (measured: 1 cent of price noise > 1 vol-point
    # once vega/1% < 0.01).  The lattice reports its own vega: a BSM estimate would call an option
    # pinned at its exercise value (true vega 0) well-conditioned.
    if engine_cls is None:
        vega_at_iv = lattice_vega(implied_vol)
    else:
        d1_iv = (math.log(s) - math.log(k) + (r - (q + b) + 0.5 * implied_vol * implied_vol) * eff_t_grid) / (
            implied_vol * math.sqrt(eff_t_grid)
        )
        vega_at_iv = (s * math.exp(-(q + b) * eff_t_grid) * _INV_SQRT_2PI * math.exp(-0.5 * d1_iv * d1_iv)
                      * math.sqrt(eff_t_grid) / 100.0)  # log(s) - log(k): s / k can underflow
    if vega_at_iv < IV_LOW_VEGA_WARNING_THRESHOLD:
        logging.getLogger("deskpricer").warning(
            "Solved IV is ill-conditioned: vega %.5f per 1 vol-point is below %.2f, "
            "so ~0.01 of price noise maps to >1 vol-point of IV error. Target price=%.4f, "
            "s=%.2f, k=%.2f, t=%.6f, iv=%.4f. Deep-ITM/OTM IVs carry no vol information; "
            "exclude from calibration.",
            vega_at_iv, IV_LOW_VEGA_WARNING_THRESHOLD, target_price, s, k, t, implied_vol,
        )

    # Tighter multiplier for the smooth analytic objective; the lattice price is only
    # piecewise-smooth in vol, so Brent may stop further from its root.  The relative
    # floor (0.1% of price) prevents over-tight rejection on high-nominal underlyings.
    tolerance_multiplier = (
        IV_TOLERANCE_MULTIPLIER_TREE if engine_cls is None else IV_TOLERANCE_MULTIPLIER_ANALYTIC
    )
    effective_tolerance = max(tolerance_multiplier * accuracy, IV_REPRICE_RELATIVE_TOLERANCE * target_price)
    if verify_reprice and abs(npv_at_iv - target_price) > effective_tolerance:
        raise InvalidInputError(
            f"Solved NPV {npv_at_iv:.6f} deviates from target {target_price:.6f} by more than "
            f"tolerance {effective_tolerance:.6f}", field="price",
        )

    return ImpliedVolOutput(
        implied_vol=float(implied_vol), npv_at_iv=npv_at_iv,
        vega_at_iv=vega_at_iv if math.isfinite(vega_at_iv) else None,
        fallback="european" if fallback else None,
    )
