"""Pydantic request/response models.

Unit-basis convention
---------------------
All pricing outputs from /greeks, /impliedvol, and /pnl are on a per-unit
basis (qty = 1).  The pricer prices one contract at a time and does not
model position sizing.  Quantity scaling is the caller's responsibility.
In the /portfolio endpoint, ``qty`` is a consumer-side scaling factor
applied only to the ``aggregate`` response block; each element of the
``legs`` array contains unscaled unit Greeks.
"""

import logging
from collections.abc import Mapping
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from deskpricer.pricing.constants import (
    DEFAULT_BORROW_COST,
    DEFAULT_BUMP_RATE_ABS,
    DEFAULT_BUMP_SPOT_REL,
    DEFAULT_BUMP_VOL_ABS,
    DEFAULT_STEPS,
    IV_SOLVER_DEFAULT_ACCURACY,
    IV_SOLVER_MAX_ITERATIONS,
    MIN_T_YEARS,
    SPOT_DIVERGENCE_THRESHOLD,
)
from deskpricer.pricing.conventions import (
    DEFAULT_CALENDAR,
    DAY_COUNT,
    CalendarLiteral,
)

EngineLiteral = Literal["analytic", "binomial_crr", "binomial_jr"]


def _drop_empty_optional_fields(cls: type[BaseModel], data: Any) -> Any:
    """Treat empty strings as absent for optional fields.

    Excel's WEBSERVICE renders empty cells as ``field=`` in the query string;
    without this, leaving any optional cell blank (b, valuation_date, steps,
    calendar, ...) 422s.  Required fields keep failing with a parse error,
    which is the correct outcome.  Accepts any Mapping because starlette's
    QueryParams is not a dict subclass.
    """
    if isinstance(data, Mapping):
        fields = cls.model_fields
        data = {
            k: v
            for k, v in data.items()
            if not (
                isinstance(v, str) and v == "" and k in fields and not fields[k].is_required()
            )
        }
    return data


class _EngineDefaultsMixin(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _drop_empty_optionals(cls, data: Any) -> Any:
        return _drop_empty_optional_fields(cls, data)

    @model_validator(mode="after")
    def set_default_engine(self):
        if self.engine is None:
            self.engine = "analytic" if self.style == "european" else "binomial_crr"
        return self


class _VanillaOptionCoreBase(_EngineDefaultsMixin, BaseModel):
    """Shared core fields for single-leg option pricing requests (no bumps)."""

    s: float = Field(gt=0, allow_inf_nan=False, description="Spot price of underlying")
    k: float = Field(gt=0, allow_inf_nan=False, description="Strike")
    t: float = Field(
        ge=0,
        le=100,
        allow_inf_nan=False,
        description=f"Time to expiry in years ({DAY_COUNT}); values < {MIN_T_YEARS} are floored to 1 day",
    )
    r: float = Field(
        ge=-1.0, le=5.0, allow_inf_nan=False, description="Continuously compounded risk-free rate"
    )
    q: float = Field(
        ge=-1.0, le=5.0, allow_inf_nan=False, description="Continuously compounded dividend yield"
    )
    b: float = Field(
        default=DEFAULT_BORROW_COST,
        ge=-0.5,
        le=5.0,
        allow_inf_nan=False,
        description=(
            "Annualized continuously compounded stock borrow cost (decimal, not %). "
            "Reduces the effective cost-of-carry: carry = r - q - b. "
            "Default 0.0 (no borrow cost)."
        ),
    )
    type: Literal["call", "put"] = Field(description="Option type")
    style: Literal["european", "american"] = Field(description="Option style")
    engine: EngineLiteral | None = Field(default=None, description="Pricing engine")
    steps: int = Field(default=DEFAULT_STEPS, ge=10, le=5000, description="Tree/FD steps")
    calendar: CalendarLiteral = Field(
        default=DEFAULT_CALENDAR,
        description="QuantLib calendar identifier for holiday schedule and expiry rolling",
    )


class _BumpParamsMixin(BaseModel):
    """Bump parameters shared by Greeks/Leg and PnL attribution requests."""

    bump_spot_rel: float = Field(
        default=DEFAULT_BUMP_SPOT_REL,
        ge=1e-9,
        le=0.1,
        allow_inf_nan=False,
        description="Relative spot bump for Greeks",
    )
    bump_vol_abs: float = Field(
        default=DEFAULT_BUMP_VOL_ABS,
        ge=1e-9,
        le=0.01,
        allow_inf_nan=False,
        description="Absolute vol bump for Greeks",
    )
    bump_rate_abs: float = Field(
        default=DEFAULT_BUMP_RATE_ABS,
        ge=1e-9,
        le=0.01,
        allow_inf_nan=False,
        description="Absolute rate bump for Greeks",
    )


class _VanillaOptionBase(_VanillaOptionCoreBase, _BumpParamsMixin):
    """Shared fields for single-leg option pricing requests with bump parameters."""

    v: float = Field(gt=0, allow_inf_nan=False, description="Black volatility (decimal, not %)")


class GreeksRequest(_VanillaOptionBase):
    valuation_date: date | None = Field(default=None, description="Valuation date (ISO)")


class LegInput(_VanillaOptionBase):
    id: str = Field(min_length=1, max_length=32)
    underlying_id: str | None = Field(
        default=None,
        max_length=32,
        description="Optional underlying identifier. Used to group legs by "
        "underlying for spot-divergence warnings.",
    )
    qty: float = Field(
        allow_inf_nan=False,
        ge=-1e12,
        le=1e12,
        description="Consumer-side scaling factor for portfolio aggregation. "
        "Per-leg outputs in the portfolio response are unit Greeks (unscaled); "
        "only the aggregate block reflects qty-weighted sums.",
    )


class PortfolioRequest(BaseModel):
    """Portfolio-level Greek aggregation.

    Legs may reference different underlying spot prices.  In that case the
    ``aggregate`` block represents a first-order linear approximation across
    independent positions; it is the caller's responsibility to interpret
    the result sensibly.
    """

    valuation_date: date | None = Field(default=None)
    legs: list[LegInput] = Field(
        min_length=1,
        max_length=500,
        description="Individual legs.  Each leg may reference a different "
        "underlying spot price; aggregate Greeks are a linear sum.",
    )

    @model_validator(mode="before")
    @classmethod
    def _drop_empty_optionals(cls, data: Any) -> Any:
        return _drop_empty_optional_fields(cls, data)

    @model_validator(mode="after")
    def check_unique_ids(self):
        ids = [leg.id for leg in self.legs]
        if len(ids) != len(set(ids)):
            raise ValueError("leg ids must be unique within a portfolio")
        return self

    @model_validator(mode="after")
    def check_spot_divergence(self):
        from collections import defaultdict

        groups: dict[str | None, list[float]] = defaultdict(list)
        for leg in self.legs:
            groups[leg.underlying_id].append(leg.s)

        for uid, spots in groups.items():
            if uid is None or len(spots) <= 1:
                continue
            base = spots[0]
            for s in spots[1:]:
                if base > 0 and abs(s - base) / base > SPOT_DIVERGENCE_THRESHOLD:
                    logging.getLogger("deskpricer").warning(
                        "Portfolio legs for underlying '%s' have divergent spot prices (%.2f vs %.2f). "
                        "Aggregate Greeks represent a linear approximation across "
                        "independent positions.",
                        uid,
                        base,
                        s,
                    )
                    break
        return self


class GreeksOutput(BaseModel):
    """Per-unit option price and sensitivities (qty = 1 basis).

    All fields represent the value or sensitivity of a single option
    contract.  Position-level scaling is the caller's responsibility.
    """

    price: float
    delta: float
    gamma: float
    vega: float
    theta: float = Field(
        description="Change in option price per 1 calendar day shortening of "
        "time-to-expiry (ACT/365). Negative for a typical long option.",
    )
    rho: float
    charm: float = Field(
        description="Change in delta per 1 calendar day shortening of time-to-expiry (ACT/365).",
    )


class ImpliedVolRequest(_VanillaOptionCoreBase):
    price: float = Field(
        ge=0, allow_inf_nan=False, description="Observed market price of the option"
    )
    valuation_date: date | None = Field(default=None, description="Valuation date (ISO)")
    accuracy: float = Field(
        default=IV_SOLVER_DEFAULT_ACCURACY,
        gt=0,
        le=1e-2,
        allow_inf_nan=False,
        description="Brent solver accuracy",
    )
    max_iterations: int = Field(
        default=IV_SOLVER_MAX_ITERATIONS, ge=100, le=10000, description="Max solver iterations"
    )
    verify_reprice: bool = Field(
        default=True,
        description="If False, skip the post-solver NPV reprice verification. "
        "Useful for exotic or illiquid options where QuantLib round-trip noise exceeds tolerance.",
    )
    european_fallback: bool = Field(default=False, description=(
        "American style only: if the price is below the American no-arbitrage floor but valid for a "
        "European option (e.g. a stale settlement print), solve it as a European; meta.fallback=european."))


class ImpliedVolOutput(BaseModel):
    implied_vol: float
    npv_at_iv: float
    vega_at_iv: float | None = Field(description=(
        "Vega at the solved implied_vol per 1 vol-point (the greeks' vega unit). IV error scales as "
        "(price noise)/vega_at_iv: below ~0.01 one cent of price noise moves the IV by more than a "
        "vol-point, so it carries no vol information. None where it cannot be evaluated."))
    fallback: str | None = Field(
        default=None, description="Transport only: 'european' when the labelled fallback was used; moved to meta.")


class PnLAttributionGETRequest(_EngineDefaultsMixin, _BumpParamsMixin, BaseModel):
    s_t_minus_1: float = Field(gt=0, allow_inf_nan=False)
    s_t: float = Field(gt=0, allow_inf_nan=False)
    k: float = Field(gt=0, allow_inf_nan=False)
    t_t_minus_1: float = Field(
        ge=0,
        le=100,
        allow_inf_nan=False,
        description=f"Time to expiry in years ({DAY_COUNT}); values < {MIN_T_YEARS} are floored to 1 day",
    )
    t_t: float = Field(
        ge=0,
        le=100,
        allow_inf_nan=False,
        description=f"Time to expiry in years ({DAY_COUNT}); values < {MIN_T_YEARS} are floored to 1 day",
    )
    r_t_minus_1: float = Field(ge=-1.0, le=5.0, allow_inf_nan=False)
    r_t: float = Field(ge=-1.0, le=5.0, allow_inf_nan=False)
    q_t_minus_1: float = Field(ge=-1.0, le=5.0, allow_inf_nan=False)
    q_t: float = Field(ge=-1.0, le=5.0, allow_inf_nan=False)
    b_t_minus_1: float = Field(
        default=DEFAULT_BORROW_COST, ge=-0.5, le=5.0, allow_inf_nan=False,
        description="Borrow cost at t-1 (decimal)."
    )
    b_t: float = Field(
        default=DEFAULT_BORROW_COST, ge=-0.5, le=5.0, allow_inf_nan=False,
        description="Borrow cost at t (decimal)."
    )
    v_t_minus_1: float = Field(gt=0, allow_inf_nan=False)
    v_t: float = Field(gt=0, allow_inf_nan=False)
    type: Literal["call", "put"]
    style: Literal["european", "american"]
    engine: EngineLiteral | None = Field(default=None)
    steps: int = Field(default=DEFAULT_STEPS, ge=10, le=5000)
    qty: float = Field(default=1.0, allow_inf_nan=False, ge=-1e12, le=1e12)
    valuation_date_t_minus_1: date | None = Field(default=None)
    valuation_date_t: date | None = Field(default=None)
    method: Literal["backward", "average"] = Field(default="backward")
    cross_greeks: bool = Field(default=False)
    calendar: CalendarLiteral = Field(
        default=DEFAULT_CALENDAR,
        description="QuantLib calendar identifier for holiday schedule and expiry rolling",
    )

    @model_validator(mode="after")
    def check_date_order(self):
        if (
            self.valuation_date_t_minus_1 is not None
            and self.valuation_date_t is not None
            and self.valuation_date_t_minus_1 > self.valuation_date_t
        ):
            raise ValueError("valuation_date_t_minus_1 must not be after valuation_date_t")
        return self

    @model_validator(mode="after")
    def check_time_decay(self):
        if self.t_t > self.t_t_minus_1:
            raise ValueError("t_t must not be greater than t_t_minus_1")
        return self

    @model_validator(mode="after")
    def check_bump_size_vs_vol(self):
        if self.cross_greeks:
            for vol in (self.v_t_minus_1, self.v_t):
                if vol <= self.bump_vol_abs:
                    raise ValueError(
                        "volatility must be greater than bump_vol_abs for cross-greeks computation"
                    )
        return self
