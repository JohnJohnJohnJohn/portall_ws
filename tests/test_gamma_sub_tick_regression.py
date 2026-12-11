"""Regression tests for American gamma.

Before 3.5.0, deep-OTM American calls priced with binomial_crr returned gamma near zero (e.g. 3.75e-07):
the three spot reprices of the second difference landed on the same locally-linear segment of the
piecewise-linear CRR lattice.  3.5.0 widened the bump to a lattice tick, which stopped the collapse but
left errors of several per cent.  Gamma is now the second difference over two lattices centred an even
number of half-steps either side of the spot; they share the base lattice's nodes, so its node-alignment
error cancels.

Two real-world cases, each checked against the right truth:
  - 'bad': S=29.74, K=47 (was returning gamma ≈ 3.75e-07).  r > q, so the call is never exercised early
    and its gamma is the Black-Scholes one.
  - 'control': S=26.52, K=42.  q > r, so early exercise is worth 0.5 % of the price and Black-Scholes is
    not the truth; the finite-difference solver is.

Measured at the 500-step default: within 0.15 % of the truth on both engines.
"""

from datetime import date

import pytest

from _bsm_ref import bs_gamma as _bsm_gamma
from _bsm_ref import sync_eval_date
from _ql_american_ref import _solve

from deskpricer.pricing.american import price_american
from deskpricer.pricing.conventions import expiry_from_t, get_calendar, ql_date_from_iso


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
GAMMA_REL_TOL = 0.01  # 1 % against the truth; measured 0.12 %


def _solver_gamma(case) -> float:
    ql_date = ql_date_from_iso(VALUATION_DATE)
    calendar = get_calendar("null")
    expiry = expiry_from_t(ql_date, case["t"], calendar)
    return _solve(
        case["s"], case["k"], case["r"], case["q"], case["v"], "call", ql_date, expiry, calendar, 0.0
    ).gamma()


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
def test_american_gamma_matches_the_truth(case, label, engine_type):
    result = price_american(
        **case,
        valuation_date=VALUATION_DATE,
        steps=500,
        engine_type=engine_type,
        calendar_name="null",
    )
    truth = _solver_gamma(case)
    assert truth > 1e-4  # the option has real curvature, so the comparison is not vacuous
    assert result.gamma == pytest.approx(truth, rel=GAMMA_REL_TOL), (
        f"[{label}/{engine_type}] gamma={result.gamma:.6f} vs finite differences {truth:.6f}"
    )


def test_bad_case_is_the_black_scholes_gamma():
    """r > q: this call is never exercised early, so the closed form is its truth too."""
    result = price_american(
        **BAD_CASE, valuation_date=VALUATION_DATE, steps=500, engine_type="crr", calendar_name="null"
    )
    bsm_ref = _bsm_gamma(
        BAD_CASE["s"], BAD_CASE["k"], BAD_CASE["t"], BAD_CASE["r"], BAD_CASE["q"], BAD_CASE["v"]
    )
    assert result.gamma == pytest.approx(bsm_ref, rel=GAMMA_REL_TOL)


def test_atm_gamma():
    """A short-dated at-the-money call, where gamma is largest."""
    s, k = 30.0, 30.0
    t, r, q, v = 0.5, 0.03, 0.01, 0.30
    result = price_american(
        s=s, k=k, t=t, r=r, q=q, v=v, option_type="call",
        valuation_date=VALUATION_DATE, steps=500, engine_type="crr", calendar_name="null",
    )
    bsm_ref = _bsm_gamma(s, k, t, r, q, v)
    assert result.gamma == pytest.approx(bsm_ref, rel=GAMMA_REL_TOL)  # measured 0.20 %
