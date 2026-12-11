"""American outputs against a reference that does not share the pricer's method.

The American goldens in ``test_financial_golden`` show only that the service's output stopped changing.
Here the same options are priced by QuantLib's finite-difference solver (``_ql_american_ref``), which has
no lattice, and the two are compared in the service's own units.  The bands are what the 500-step default
delivers, with roughly twice the headroom of the largest error measured at 3.6.0 (quoted per Greek).  A
band should be tightened, never loosened, when an estimator changes.

What the solver is good for: prices to about 1e-5, delta to 1e-4, the one-day theta to 1e-6.  On the
early-exercise boundary the true delta and gamma jump, so no pricer can be held to a band there; options
the service reports as worth their exercise value are checked against the exact exercise-region values.
"""

import math
from datetime import date

import QuantLib as ql
import pytest
from fastapi.testclient import TestClient

from _bsm_ref import (
    bs_vanna_per_dollar_per_point,
    bs_volga_per_point_sq,
    sync_eval_date,
)
from _ql_american_ref import _solve
from _ql_american_ref import cross_greeks as reference_cross_greeks
from _ql_american_ref import price_american as reference_price

from deskpricer.pricing.american import _grid_steps, _value, price_american
from deskpricer.pricing.conventions import (
    default_day_count,
    expiry_from_t,
    get_calendar,
    ql_date_from_iso,
)
from deskpricer.pricing.cross_greeks import compute_cross_greeks

VALUATION_DATE = date(2026, 10, 12)
JSON = {"Accept": "application/json"}
S, R = 100.0, 0.05
# (option type, dividend yield, strike / spot, volatility, days to expiry)
CASES = [
    (typ, q, m, v, days)
    for typ, q in (("put", 0.0), ("call", 0.03))
    for m in (0.85, 1.0, 1.15)
    for v in (0.10, 0.25, 0.50)
    for days in (30, 365)
] + [
    ("put", 0.0, 0.70, 0.25, 90),
    ("put", 0.0, 1.30, 0.25, 90),
    ("call", 0.03, 1.00, 0.25, 1825),
    ("put", 0.0, 1.00, 0.50, 1825),
]
GREEKS = ("price", "delta", "gamma", "vega", "rho", "theta", "charm")
# |service - reference| must be at most max(relative * |reference|, floor).
BANDS = {  # greek: (relative, floor) -- largest error measured at 3.6.0
    "price": (0.0, 0.012),  # 9.8e-3, the five-year at-the-money call
    "delta": (0.0, 5e-4),  # 2.4e-4
    "gamma": (0.01, 1e-3),  # 0.45 %
    "vega": (0.04, 1e-3),  # 1.8 %
    "rho": (0.04, 1e-3),  # 1.8 %
    "theta": (0.005, 2e-4),  # 1.6e-4 on a 30-day at-the-money put at 50 % vol
    "charm": (0.0, 1.5e-4),  # 1.0e-4
}
JR_BANDS = {  # the JR tree's nodes drift with the carry, so its differences are a little coarser
    **BANDS,
    "delta": (0.0, 1e-3),
    "vega": (0.05, 1e-3),
    "rho": (0.08, 1e-3),
    "theta": (0.015, 2e-4),
    "charm": (0.0, 3e-4),
}


def _case_id(case) -> str:
    typ, q, m, v, days = case
    return f"{typ}_q{q}_KS{m}_v{v}_{days}d"


def _intrinsic(option_type: str, s: float, k: float) -> float:
    return max(s - k, 0.0) if option_type == "call" else max(k - s, 0.0)


def _greeks(client: TestClient, case, **extra) -> dict:
    typ, q, m, v, days = case
    resp = client.get(
        "/v1/greeks",
        params=dict(
            s=S,
            k=S * m,
            t=days / 365,
            r=R,
            q=q,
            v=v,
            type=typ,
            style="american",
            calendar="null",
            valuation_date=VALUATION_DATE.isoformat(),
            **extra,
        ),
        headers=JSON,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["greeks"]["outputs"]


def _assert_within_band(out: dict, ref: dict, bands: dict) -> None:
    for greek in GREEKS:
        assert abs(out[greek] - ref[greek]) <= max(
            bands[greek][0] * abs(ref[greek]), bands[greek][1]
        ), f"{greek}: service {out[greek]!r}, finite differences {ref[greek]!r}"


@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_greeks_match_the_finite_difference_solver(client: TestClient, case):
    typ, q, m, v, days = case
    out = _greeks(client, case)
    ref = reference_price(S, S * m, days / 365, R, q, v, typ, VALUATION_DATE, calendar_name="null")
    intrinsic = _intrinsic(typ, S, S * m)
    if intrinsic > 0.0 and out["price"] - intrinsic <= 1e-9 * S * m:
        # Exercising now is optimal and stays optimal: the value is the exercise value today and tomorrow.
        assert abs(out["price"] - intrinsic) <= 1e-9 * S * m
        assert abs(out["price"] - ref["price"]) <= 1e-6
        assert out["delta"] == (1.0 if typ == "call" else -1.0)
        assert [out[g] for g in GREEKS[2:]] == [0.0] * 5
        return
    _assert_within_band(out, ref, BANDS)


@pytest.mark.parametrize(
    "case", [c for c in CASES if c[3] == 0.25 and c[4] in (30, 365)], ids=_case_id
)
def test_jr_engine_matches_the_finite_difference_solver(client: TestClient, case):
    typ, q, m, v, days = case
    out = _greeks(client, case, engine="binomial_jr")
    ref = reference_price(S, S * m, days / 365, R, q, v, typ, VALUATION_DATE, calendar_name="null")
    _assert_within_band(out, ref, JR_BANDS)


@pytest.mark.parametrize("days", [357, 359, 362, 364])
@pytest.mark.parametrize("m, v, q", [(0.70, 0.25, 0.03), (1.15, 0.50, 0.0)])
def test_theta_on_the_days_whose_time_grid_stopped_short(client: TestClient, days, m, v, q):
    """At 500 steps these four expiry days used to be priced a step short of maturity (days 91, 181, 182 and
    714 likewise), which showed as a one-off error in every Greek that compares two maturities: theta came
    out -0.0066 and +0.0006 on adjacent days where the reference is -0.0032."""
    case = ("put", q, m, v, days)
    out = _greeks(client, case)
    ref = reference_price(
        S, S * m, days / 365, R, q, v, "put", VALUATION_DATE, calendar_name="null"
    )
    assert abs(out["theta"] - ref["theta"]) <= max(
        2e-4, 0.002 * abs(ref["theta"])
    )  # measured 0.2 %
    assert abs(out["charm"] - ref["charm"]) <= 1e-4
    assert abs(out["price"] - ref["price"]) <= 6e-3


def _european_on_the_lattice(k, r, q, v, ql_date, expiry, steps) -> float:
    day_count = default_day_count()
    process = ql.BlackScholesMertonProcess(
        ql.QuoteHandle(ql.SimpleQuote(S)),
        ql.YieldTermStructureHandle(ql.FlatForward(ql_date, q, day_count)),
        ql.YieldTermStructureHandle(ql.FlatForward(ql_date, r, day_count)),
        ql.BlackVolTermStructureHandle(
            ql.BlackConstantVol(ql_date, get_calendar("null"), v, day_count)
        ),
    )
    option = ql.VanillaOption(ql.PlainVanillaPayoff(ql.Option.Call, k), ql.EuropeanExercise(expiry))
    option.setPricingEngine(ql.BinomialVanillaEngine(process, "crr", steps))
    return float(option.NPV())


@pytest.mark.parametrize("steps", [100, 500, 2000])
def test_american_never_below_the_european_on_its_own_lattice(steps):
    """A call with no dividends is never exercised early, so on one lattice its American and European values
    must coincide.  QuantLib lays out ``steps`` intervals of ``t / steps``; when that rounding leaves the last
    node short of maturity the American engine skips its exercise test there and prices the option a step
    short -- below the European, by up to 4 % of spot.  The service now widens the lattice past such grids."""
    with sync_eval_date(VALUATION_DATE):
        ql_date = ql_date_from_iso(VALUATION_DATE)
        calendar = get_calendar("null")
        k, r, q, v = 115.0, 0.05, 0.03, 0.10
        short = 0
        for days in range(1, 731):
            expiry = expiry_from_t(ql_date, days / 365, calendar)
            t = default_day_count().yearFraction(ql_date, expiry)
            if steps * (t / steps) >= t:  # the grid as QuantLib would lay it out reaches maturity
                continue
            short += 1
            n = _grid_steps(t, steps)
            assert n * (t / n) >= t and (n - steps) % 2 == 0
            american = _value(S, k, r, q, v, "call", ql_date, expiry, steps, "crr", calendar)[0]
            european = _european_on_the_lattice(k, r, q, v, ql_date, expiry, n)
            assert american >= european - 1e-10, (
                f"steps={steps}, {days} days: {american} < {european}"
            )
        assert short > 0, "no short grid in the range: the test no longer exercises the guard"


def test_grid_steps_covers_the_api_domain():
    """(offset, parity, reaches maturity) over a sample of the step counts and every expiry to ten years.
    The widest gap over the whole domain (steps 10..5000, expiries to a century) is 18."""
    worst = 0
    for steps in (10, 11, 99, 100, 101, 127, 255, 500, 501, 777, 1000, 1023, 2000, 4095, 5000):
        for days in range(1, 3651):
            t = days / 365
            n = _grid_steps(t, steps)
            assert steps <= n and (n - steps) % 2 == 0
            assert n * (t / n) >= t
            if steps * (t / steps) >= t:
                assert n == steps  # a grid that already reaches maturity is left alone
            worst = max(worst, n - steps)
    assert worst <= 18


@pytest.mark.parametrize(
    "days, expected", [(357, 502), (359, 502), (362, 502), (364, 504), (91, 504), (365, 500)]
)
def test_grid_steps_known_offsets(days, expected):
    assert _grid_steps(days / 365, 500) == expected


@pytest.mark.parametrize("m, v", [(1.0, 0.25), (1.15, 0.25), (0.85, 0.25), (1.0, 0.50)])
def test_gamma_does_not_depend_on_where_the_spot_sits_between_the_nodes(client: TestClient, m, v):
    """A lattice price ripples with the spot's position between its nodes, so a second difference of three
    separately centred lattices moved with the spot: up to 10 % error on this very option.  The side
    lattices now share the base lattice's nodes."""
    with sync_eval_date(VALUATION_DATE):
        ql_date = ql_date_from_iso(VALUATION_DATE)
        calendar = get_calendar("null")
        expiry = expiry_from_t(ql_date, 1.0, calendar)
        t = default_day_count().yearFraction(ql_date, expiry)
        spacing = (
            2.0 * v * math.sqrt(t / 500)
        )  # neighbouring nodes of the 500-step tree, in log spot
        for quarter in range(-4, 5):
            s = S * math.exp(quarter * spacing / 4)
            resp = client.get(
                "/v1/greeks",
                params=dict(
                    s=s,
                    k=S * m,
                    t=1.0,
                    r=R,
                    q=0.0,
                    v=v,
                    type="put",
                    style="american",
                    calendar="null",
                    valuation_date=VALUATION_DATE.isoformat(),
                ),
                headers=JSON,
            )
            assert resp.status_code == 200, resp.text
            gamma = resp.json()["greeks"]["outputs"]["gamma"]
            ref = _solve(s, S * m, R, 0.0, v, "put", ql_date, expiry, calendar, 0.0).gamma()
            assert abs(gamma - ref) <= max(0.01 * abs(ref), 1e-3), f"spot {s:.4f}: {gamma} vs {ref}"


def test_outputs_do_not_depend_on_bump_spot_rel():
    """``bump_spot_rel`` is accepted for compatibility and no longer used."""
    with sync_eval_date(VALUATION_DATE):
        outputs = [
            price_american(
                S,
                110.0,
                1.0,
                R,
                0.0,
                0.25,
                "put",
                VALUATION_DATE,
                500,
                "crr",
                bump_spot_rel=bump,
                calendar_name="null",
            ).model_dump()
            for bump in (0.001, 0.01, 0.05)
        ]
    assert outputs[0] == outputs[1] == outputs[2]


@pytest.mark.parametrize(
    "m, v, days", [(0.85, 0.25, 90), (1.00, 0.25, 365), (1.15, 0.25, 365), (1.00, 0.25, 1825)]
)
def test_american_cross_greeks_match_a_fine_grid(m, v, days):
    """Vanna and volga of an American put with an early-exercise premium, against a 1600 x 1000 grid.
    Measured: vanna within 2.1 %, volga within 0.3 %."""
    t = days / 365
    vanna, volga = compute_cross_greeks(
        S, S * m, t, R, 0.0, v, "put", "american", VALUATION_DATE, calendar_name="null"
    )
    ref_vanna, ref_volga = reference_cross_greeks(S, S * m, t, R, 0.0, v, "put", VALUATION_DATE)
    assert abs(vanna - ref_vanna) <= max(0.03 * abs(ref_vanna), 2e-5), f"{vanna} vs {ref_vanna}"
    assert abs(volga - ref_volga) <= max(0.01 * abs(ref_volga), 2e-5), f"{volga} vs {ref_volga}"


@pytest.mark.parametrize("v", [0.10, 0.30, 0.60])
def test_cross_greeks_of_a_never_exercised_american_call_are_the_closed_form(v):
    t = 91 / 365
    vanna, volga = compute_cross_greeks(
        S, 105.0, t, R, 0.0, v, "call", "american", VALUATION_DATE, calendar_name="null"
    )
    assert vanna == pytest.approx(bs_vanna_per_dollar_per_point(S, 105.0, t, R, 0.0, v), rel=1e-12)
    assert volga == pytest.approx(bs_volga_per_point_sq(S, 105.0, t, R, 0.0, v), rel=1e-12)


@pytest.mark.parametrize("m", [0.7, 0.8])
def test_implied_vol_inverts_a_price_at_the_american_floor(client: TestClient, m):
    """A deep in-the-money call's /greeks price sits on its no-arbitrage floor to within the lattice's
    error.  /impliedvol used to reject such a price as below the bound; it now takes its own output."""
    price = _greeks(client, ("call", 0.03, m, 0.10, 30))["price"]
    resp = client.get(
        "/v1/impliedvol",
        params=dict(
            s=S,
            k=S * m,
            t=30 / 365,
            r=R,
            q=0.03,
            price=price,
            type="call",
            style="american",
            calendar="null",
            valuation_date=VALUATION_DATE.isoformat(),
        ),
        headers=JSON,
    )
    assert resp.status_code == 200, resp.text
    assert (
        abs(resp.json()["impliedvol"]["outputs"]["implied_vol"] - 0.10) < 0.002
    )  # measured 0.00015


def test_low_vol_crr_refusal_names_the_remedy(client: TestClient):
    """The CRR tree's up-probability leaves [0, 1] once the volatility is below about |carry| * sqrt(dt);
    QuantLib only says "negative probability"."""

    def get(vol, engine):
        return client.get(
            "/v1/greeks",
            params=dict(
                s=100,
                k=100,
                t=1.0,
                r=R,
                q=0.0,
                v=vol,
                type="put",
                style="american",
                engine=engine,
                calendar="null",
                valuation_date=VALUATION_DATE.isoformat(),
            ),
            headers=JSON,
        )

    resp = get(0.001, "binomial_crr")
    assert resp.status_code == 400
    message = resp.json()["error"]["message"]
    assert "Volatility 0.001 is below what the CRR lattice can price at 500 steps" in message
    assert "use engine=binomial_jr or raise steps" in message
    assert get(0.001, "binomial_jr").status_code == 200
    # The vega's down bump is the first lattice to fail: say so, rather than quote the bumped volatility alone.
    assert (
        "vega's down bump, at volatility 0.00115"
        in get(0.0023, "binomial_crr").json()["error"]["message"]
    )


def test_request_limits(client: TestClient):
    params = dict(s=100, k=100, t=1.0, r=R, q=0.0, v=0.25, type="put", style="american")
    assert (
        client.get("/v1/greeks", params=dict(params, steps=5001), headers=JSON).status_code == 422
    )
    assert client.get("/v1/greeks", params=dict(params, steps=10), headers=JSON).status_code == 200
    # Volatility at or below bump_vol_abs used to be rejected when cross-greeks were requested.
    resp = client.get(
        "/v1/pnl_attribution",
        params=dict(
            s_t_minus_1=100.0,
            s_t=101.0,
            k=100.0,
            t_t_minus_1=1.0,
            t_t=364 / 365,
            r_t_minus_1=R,
            r_t=R,
            q_t_minus_1=0.0,
            q_t=0.0,
            v_t_minus_1=0.01,
            v_t=0.01,
            type="put",
            style="american",
            cross_greeks="true",
            bump_vol_abs=0.01,
        ),
        headers=JSON,
    )
    assert resp.status_code == 200, resp.text
