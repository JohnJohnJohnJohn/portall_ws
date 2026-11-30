"""Regression tests for American gamma sub-tick bump fix.

Prior to the fix, deep-OTM American calls priced with binomial_crr and the
default bump_spot_rel=0.01 would return gamma values near zero (e.g. 3.75e-07)
because the three spot reprices used in the second-difference formula landed
on the same locally-linear segment of the piecewise-linear CRR lattice.

The fix widens the gamma bump to span at least GAMMA_MIN_TICKS CRR lattice
ticks, ensuring the second difference captures real curvature.

Two real-world cases are tested:
  - 'bad': S=29.74, K=47  (was returning gamma ≈ 3.75e-07)
  - 'control': S=26.52, K=42  (was already working; must remain correct)

Gamma is validated against the Black-Scholes analytic value with a relative
tolerance of 100%.  A wide tolerance is intentional: binomial gamma is noisy
and the goal is simply to confirm the result has not collapsed to numerical
noise rather than matching BSM to high precision.
"""

from datetime import date

import pytest

from deskpricer.pricing.american import price_american

from _bsm_ref import bs_gamma as _bsm_gamma
from _bsm_ref import sync_eval_date


# ── Test cases ───────────────────────────────────────────────────────────────

BAD_CASE = dict(
    s=29.74, k=47.0, t=0.556164383561644,
    r=0.03102028, q=0.01538865, v=0.4696272,
    option_type="call",
)

CONTROL_CASE = dict(
    s=26.52, k=42.0, t=0.556164383561644,
    r=0.03102028, q=0.04067940, v=0.4621498,
    option_type="call",
)

VALUATION_DATE = date(2026, 6, 10)
GAMMA_REL_TOL = 1.00  # 100% rel tolerance vs BSM — binomial gamma is noisy; collapse is the only thing we must catch
GAMMA_NOISE_FLOOR = 1e-4  # gamma below this is considered numerical noise


@pytest.fixture(autouse=True)
def _sync_eval_date():
    """price_american is called directly, so QuantLib's global evaluation date
    must be aligned to VALUATION_DATE (otherwise every reprice is an expired 0
    and gamma reads 0.0)."""
    with sync_eval_date(VALUATION_DATE):
        yield


@pytest.mark.parametrize("case,label", [
    (BAD_CASE, "bad_deep_otm"),
    (CONTROL_CASE, "control"),
])
@pytest.mark.parametrize("engine_type", ["crr", "jr"])
def test_american_gamma_not_noise(case, label, engine_type):
    """CRR and JR engines must both return a gamma above the noise floor and
    within tolerance of BSM (collapse to numerical noise is the failure mode)."""
    result = price_american(
        **case,
        valuation_date=VALUATION_DATE,
        steps=500,
        engine_type=engine_type,
    )
    bsm_ref = _bsm_gamma(
        case["s"], case["k"], case["t"], case["r"], case["q"], case["v"]
    )
    assert result.gamma > GAMMA_NOISE_FLOOR, (
        f"[{label}/{engine_type}] gamma={result.gamma:.2e} is below noise floor "
        f"{GAMMA_NOISE_FLOOR}; BSM reference={bsm_ref:.6f}"
    )
    rel_err = abs(result.gamma - bsm_ref) / bsm_ref
    assert rel_err < GAMMA_REL_TOL, (
        f"[{label}/{engine_type}] gamma={result.gamma:.6f} deviates {rel_err*100:.1f}% "
        f"from BSM reference={bsm_ref:.6f} (tolerance={GAMMA_REL_TOL*100:.0f}%)"
    )


def test_atm_gamma_unaffected_by_fix():
    """ATM option: gamma bump widening must not be triggered.

    With GAMMA_MIN_TICKS=1, the bump is widened only when h_s < crr_tick.
    For ATM at the default 1% spot bump with 500 steps, h_s >= crr_tick
    so no widening occurs.  Binomial gamma at 500 steps can deviate
    substantially from BSM; this test only verifies that gamma has not
    collapsed to numerical noise (i.e., the fix did not accidentally
    trigger and over-widen, nor did it fail to prevent collapse when
    it should not have triggered at all).
    """
    s, k = 30.0, 30.0
    t, r, q, v = 0.5, 0.03, 0.01, 0.30
    result = price_american(
        s=s, k=k, t=t, r=r, q=q, v=v,
        option_type="call",
        valuation_date=VALUATION_DATE,
        steps=500,
        engine_type="crr",
    )
    # The fix must not trigger for ATM: h_s (0.30) >= crr_tick (0.286).
    # Gamma should be well above the noise floor.
    assert result.gamma > GAMMA_NOISE_FLOOR, (
        f"ATM gamma={result.gamma:.2e} is below noise floor {GAMMA_NOISE_FLOOR}; "
        "the sub-tick fix may be incorrectly widening the ATM bump"
    )
    # Binomial gamma with 500 steps can deviate substantially from analytic
    # BSM; a 2× tolerance confirms it has not collapsed.
    bsm_ref = _bsm_gamma(s, k, t, r, q, v)
    rel_err = abs(result.gamma - bsm_ref) / bsm_ref
    assert rel_err < 2.0, (
        f"ATM gamma={result.gamma:.6f} deviates {rel_err*100:.1f}% from BSM={bsm_ref:.6f}; "
        "exceeds 2× tolerance — possible unintended widening"
    )
