"""Regression tests for the numerical-analysis fixes.

Covers:
1. IV no-arb pre-check uses the solver's whole-day-grid T (deep-ITM targets
   now fail with the informative lower-bound message, not the generic
   solver-bounds one).
2. American lower bound is the undiscounted intrinsic (HKEX settlement case
   family).
3. Low-vega ill-conditioning warning on deep-ITM IV solves.
4. American cross-greeks come from a finite-difference grid, not the request's
   lattice: independent of steps, no lattice-noise warning.
5. Deep-ITM closed-form precision: with the day-grid T matched, prices sit on
   the discounted lower bound to ~1e-10 (the CDF saturates exactly; the
   historical "-1e-3 below bound" observation was a probe T mismatch, not
   cancellation).

Round 3 (verification of the round-1/2 remediation):
6.  American IV lower bound is max(intrinsic, European floor) — the round-2 fix
    kept only the intrinsic leg, so q<r calls / q>r puts still got the generic
    solver-bounds message (#4, #5 on the American path).
7.  American IV upper bound under negative rate/carry (#19).
8.  price=0 is the deterministic boundary solution IV=0 (#17 claimed it; the
    solver returned 1e-06 or 0.0334).
9.  s/k underflow no longer surfaces as HTTP 500 (#9; log(s / k) in bsm_fast
    and in the round-2 conditioning check).
10. /greeks -> /impliedvol round-trip for rerouted Americans (the IV objective
    now uses the same closed form as /greeks).
11. American theta/charm in the (1, 1.5]-day band (zero-maturity tree priced at
    0: theta read -price, charm -delta).
12. Reroute requires r >= 0 for calls / allows r <= 0 for puts.
13. Cross-greeks of a rerouted American are the closed form (no lattice).
14. /impliedvol inverts the requested lattice itself (engine/steps matter; trustworthy
    window; root backstop) — QuantLib's impliedVolatility() used to substitute a
    default-grid FD engine.
15. vega_at_iv output (report rec. #2): exact for the closed form, the lattice's own
    vega for tree-priced Americans, so a pinned option is flagged.
16. european_fallback (register #4): opt-in, default off; labels meta.fallback.
17. The implied-vol response stays backward compatible for existing callers.
"""

import logging
import math
import os
import xml.etree.ElementTree as ET
from datetime import date

import pytest
from fastapi.testclient import TestClient

from deskpricer.pricing.equivalence import american_is_european_equivalent

os.environ.setdefault("DESKPRICER_INLINE", "1")


VAL = date(2026, 10, 12)
J = {"Accept": "application/json"}


def _get(client, path, params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"{path}?{q}", headers=J)


class TestPreCheckDayGridT:
    def test_deep_itm_target_below_daygrid_floor_informative_error(self, client: TestClient):
        """Target between the raw-t floor and the day-grid floor must say 'lower bound'."""
        # s=100, k=100/1.5, t=0.5: day-grid expiry is 183 days, whose floor is
        # ~0.0013 above the raw-t floor; 33.8275 sits in that gap.
        resp = _get(client, "/v1/impliedvol", dict(
            s=100, k=66.66666666666667, t=0.5, r=0.03, q=0.01, price=33.8275,
            type="call", style="european", valuation_date="2026-10-12",
        ))
        assert resp.status_code == 400
        msg = resp.json()["error"]["message"]
        assert "below the no-arbitrage lower bound" in msg
        assert "33.828" in msg  # the day-grid floor value

    def test_valid_deep_itm_target_still_solves(self, client: TestClient):
        resp = _get(client, "/v1/impliedvol", dict(
            s=100, k=66.66666666666667, t=0.5, r=0.03, q=0.01, price=33.90,
            type="call", style="european", valuation_date="2026-10-12",
        ))
        assert resp.status_code == 200, resp.text
        assert resp.json()["impliedvol"]["outputs"]["implied_vol"] > 0


class TestAmericanIntrinsicBound:
    def test_hkex_settlement_case_names_intrinsic(self, client: TestClient):
        """The real-world case: 22.71 vs K-S = 23.20 must say 'lower bound 23.200000'."""
        resp = _get(client, "/v1/impliedvol", dict(
            s=56.8, k=80, t=0.224657534246575, r=0.0328571, q=0, price=22.71,
            type="put", style="american", valuation_date="2026-10-09",
        ))
        assert resp.status_code == 400
        msg = resp.json()["error"]["message"]
        assert "below the no-arbitrage lower bound 23.200000" in msg

    def test_american_price_above_intrinsic_solves(self, client: TestClient):
        resp = _get(client, "/v1/impliedvol", dict(
            s=100, k=110, t=0.25, r=0.03, q=0.01, price=10.5,
            type="put", style="american", valuation_date="2026-10-12",
            steps=300, verify_reprice="false",
        ))
        assert resp.status_code == 200, resp.text

    def test_european_bound_unchanged_for_european_style(self, client: TestClient):
        """European requests keep the discounted bound (below intrinsic can solve)."""
        resp = _get(client, "/v1/impliedvol", dict(
            s=100, k=110, t=0.25, r=0.03, q=0.01, price=9.6,
            type="put", style="european", valuation_date="2026-10-12",
        ))
        assert resp.status_code == 200, resp.text


class TestLowVegaWarning:
    def test_deep_itm_low_vol_solve_warns(self, client: TestClient, caplog):
        with caplog.at_level(logging.WARNING, logger="deskpricer"):
            resp = _get(client, "/v1/impliedvol", dict(
                s=100, k=145, t=0.25, r=0.03, q=0.01, price=44.20,
                type="put", style="european", valuation_date="2026-10-12",
            ))
        assert resp.status_code == 200
        assert any("ill-conditioned" in r.message for r in caplog.records)

    def test_atm_solve_does_not_warn(self, client: TestClient, caplog):
        with caplog.at_level(logging.WARNING, logger="deskpricer"):
            resp = _get(client, "/v1/impliedvol", dict(
                s=100, k=100, t=0.25, r=0.03, q=0.01, price=6.0,
                type="call", style="european", valuation_date="2026-10-12",
            ))
        assert resp.status_code == 200
        assert not any("ill-conditioned" in r.message for r in caplog.records)


class TestCrossGreeksWithoutLattice:
    """American vanna and volga come from a finite-difference grid (the closed form when early exercise
    is worthless), not from the request's lattice.  So they neither move with ``steps`` nor carry its
    node-alignment noise, which 3.5.0 warned about below 2000 steps."""

    BASE = dict(
        s_t_minus_1=100, s_t=101, k=100, t_t_minus_1=1.0,
        t_t=0.9972602739726027, r_t_minus_1=0.03, r_t=0.03,
        q_t_minus_1=0.01, q_t=0.01, v_t_minus_1=0.25, v_t=0.26,
        type="put", style="american",
        valuation_date_t_minus_1="2026-10-12", valuation_date_t="2026-10-13",
        cross_greeks="true",
    )

    def test_cross_greeks_do_not_depend_on_steps(self, client: TestClient):
        outputs = []
        for steps in (100, 2500):
            resp = _get(client, "/v1/pnl_attribution", dict(self.BASE, steps=steps))
            assert resp.status_code == 200
            outputs.append(resp.json()["pnl_attribution"]["outputs"])
        coarse, fine = outputs
        assert coarse["vanna_pnl"] == pytest.approx(fine["vanna_pnl"], rel=1e-9)
        assert coarse["volga_pnl"] == pytest.approx(fine["volga_pnl"], rel=1e-9)
        assert abs(fine["vanna_pnl"]) > 1e-4 and abs(fine["volga_pnl"]) > 1e-5  # the comparison is not vacuous
        assert coarse["gamma_pnl"] != fine["gamma_pnl"]  # the first-order buckets still come from the lattice

    @pytest.mark.parametrize("steps", [500, 2500])
    def test_no_lattice_noise_warning(self, client: TestClient, caplog, steps):
        with caplog.at_level(logging.WARNING, logger="deskpricer"):
            resp = _get(client, "/v1/pnl_attribution", dict(self.BASE, steps=steps))
        assert resp.status_code == 200
        assert not any("lattice-noise" in r.message for r in caplog.records)


class TestDeepItmClosedFormPrecision:
    @pytest.mark.parametrize("k", [90.0, 70.0, 50.0, 25.0, 10.0])
    def test_deep_itm_price_on_daygrid_floor(self, k):
        """At matched day-grid T the deep-ITM price sits on the discounted
        lower bound to 1e-10 (double-precision CDF saturation is exact; the
        previously reported -1e-3 deviation was a T-grid artifact)."""

        from deskpricer.pricing.bsm_fast import price_european_bsm
        from deskpricer.pricing.conventions import (
            default_day_count,
            expiry_from_t,
            get_calendar,
            ql_date_from_iso,
        )

        s, r, q, v, t = 100.0, 0.03, 0.01, 0.2, 0.5
        qd = ql_date_from_iso(VAL)
        exp = expiry_from_t(qd, t, get_calendar("null"))
        teff = default_day_count().yearFraction(qd, exp)
        price = price_european_bsm(s, k, t, r, q, v, "call", VAL, calendar_name="null").price
        floor = s * math.exp(-q * teff) - k * math.exp(-r * teff)
        # Never below the discounted floor (the historical misreading).
        assert price - floor >= -1e-10, f"price below floor by {floor - price:+.2e}"
        # In the CDF-saturation region (d1 >= ~10) time value is dust.
        d1 = (math.log(s / k) + (r - q + 0.5 * v * v) * teff) / (v * math.sqrt(teff))
        if d1 >= 10.0:
            assert price - floor <= 1e-6, f"unexpected time value {price - floor:+.2e} at d1={d1:.1f}"


# ── Round 3: verification of the round-1/2 remediation ──────────────────────
#
# Everything below goes through the HTTP client: the worker sets QuantLib's
# evaluation date per request, so none of it depends on the wall clock.

# calendar=null + t = whole days => day-grid T == input t, so the quoted bounds
# are reproducible by hand (S*exp(-(q+b)T) - K*exp(-rT), etc.).
NULL = dict(calendar="null", valuation_date="2026-10-12")


def _outputs(client, path, params, root):
    resp = _get(client, path, dict(NULL, **params))
    assert resp.status_code == 200, resp.text
    return resp.json()[root]["outputs"]


def _error(client, path, params):
    resp = _get(client, path, dict(NULL, **params))
    assert resp.status_code == 400, resp.text
    return resp.json()["error"]["message"]


class TestAmericanIvLowerBound:
    """An American is worth at least max(intrinsic, European floor).  The round-2
    fix kept only the intrinsic leg, so a target between the two still reached
    the solver and came back as the generic 'outside solver bounds' message."""

    @pytest.mark.parametrize(
        ("params", "intrinsic", "floor"),
        [
            # q < r: the call is worth at least S - K*df_r, not just S - K.
            (dict(k=80.0, r=0.05, q=0.0, type="call", price=22.0), 20.0, 23.901646),
            (dict(k=90.0, r=0.03, q=0.0, type="call", price=11.0), 10.0, 12.659902),
            # q > r: the put is worth at least K*df_r - S*df_q, not just K - S.
            (dict(k=120.0, r=0.01, q=0.10, type="put", price=25.0), 20.0, 28.322238),
            (dict(k=110.0, r=0.03, q=0.05, type="put", price=11.0), 10.0, 11.626066),
        ],
    )
    def test_target_between_intrinsic_and_floor_names_the_floor(
        self, client, params, intrinsic, floor
    ):
        assert intrinsic < params["price"] < floor  # the gap the pre-check missed
        msg = _error(client, "/v1/impliedvol", dict(s=100, t=1, style="american", **params))
        assert "below the no-arbitrage lower bound" in msg
        assert f"{floor:.6f}" in msg
        assert "outside solver bounds" not in msg

    @pytest.mark.parametrize("style", ["european", "american"])
    def test_round1_finding5_holds_on_both_styles(self, client, style):
        """The original #5 case (deep ITM, day-grid floor above the raw-t floor)."""
        msg = _error(
            client,
            "/v1/impliedvol",
            dict(s=100, k=66.66666666666667, t=0.5, r=0.03, q=0.01, price=33.8275,
                 type="call", style=style, calendar="hong_kong"),
        )
        assert "below the no-arbitrage lower bound 33.828" in msg
        assert "T=0.501370" in msg  # quotes the day-grid T the bound is computed at

    def test_intrinsic_only_gap_still_names_intrinsic(self, client):
        """The HKEX settlement family (#4): European floor is the looser one here."""
        msg = _error(
            client,
            "/v1/impliedvol",
            dict(s=56.8, k=80, t=0.224657534246575, r=0.0328571, q=0, price=22.71,
                 type="put", style="american", calendar="hong_kong"),
        )
        assert "below the no-arbitrage lower bound 23.200000" in msg


class TestAmericanIvUpperBoundNegativeRateCarry:
    """Register #19: upper = K (put) / S (call) is only model-free for r >= 0 and
    carry >= 0; otherwise the discounted leg is the larger one."""

    def test_negative_rate_put_above_strike_round_trips(self, client):
        base = dict(s=100, k=100, t=0.5, r=-1.0, q=5.0, type="put",
                    style="american", engine="binomial_crr", steps=2000)
        price = _outputs(client, "/v1/greeks", dict(base, v=3.5), "greeks")["price"]
        assert price > base["k"]  # the region the old ceiling (K) rejected
        out = _outputs(client, "/v1/impliedvol", dict(base, price=price), "impliedvol")
        assert out["implied_vol"] == pytest.approx(3.5, abs=0.05)  # tree objective

    @pytest.mark.parametrize(
        "extra", [dict(k=10.0, b=-0.5, t=1.0), dict(k=20.0, q=-0.05, t=5.0)]
    )
    def test_negative_carry_call_above_spot_round_trips(self, client, extra):
        base = dict(s=100, r=0.03, type="call", style="american", engine="binomial_crr", **extra)
        base.setdefault("q", 0.0)
        price = _outputs(client, "/v1/greeks", dict(base, v=2.0), "greeks")["price"]
        assert price > base["s"]  # the region the old ceiling (S) rejected
        out = _outputs(client, "/v1/impliedvol", dict(base, price=price), "impliedvol")["implied_vol"]
        assert out == pytest.approx(2.0, abs=1e-3)

    def test_european_bounds_unchanged(self, client):
        """r >= 0, carry >= 0: the undiscounted ceilings still apply."""
        for typ, price in (("call", 100.5), ("put", 100.5)):
            msg = _error(client, "/v1/impliedvol",
                         dict(s=100, k=100, t=1, r=0.03, q=0.0, type=typ, price=price,
                              style="american"))
            assert "above the no-arbitrage upper bound 100.000000" in msg


class TestZeroPriceBoundarySolution:
    """Register #17 documents IV = 0 for price = 0; the solver actually returned
    1e-06 (OTM call), 0.0334 (OTM put) or a 400 (American)."""

    @pytest.mark.parametrize("style", ["european", "american"])
    @pytest.mark.parametrize("typ", ["call", "put"])
    def test_zero_price_is_deterministic(self, client, typ, style):
        k = 120.0 if typ == "call" else 80.0  # OTM in both cases
        out = _outputs(client, "/v1/impliedvol",
                       dict(s=100, k=k, t=1, r=0.03, q=0, price=0, type=typ, style=style),
                       "impliedvol")
        assert out == {"implied_vol": 0.0, "npv_at_iv": 0.0, "vega_at_iv": 0.0}

    def test_zero_price_inside_the_bounds_is_still_rejected(self, client):
        msg = _error(client, "/v1/impliedvol",
                     dict(s=100, k=120, t=1, r=0.03, q=0, price=0, type="put", style="european"))
        assert "below the no-arbitrage lower bound" in msg


class TestSpotStrikeRatioUnderflow:
    """Register #9: s / k == 0.0 made log(s / k) raise ValueError (not a
    RuntimeError), which escaped to the catchall as HTTP 500 — in bsm_fast and
    in the round-2 conditioning check.  The TestClient re-raises server
    exceptions, so any such regression fails these tests outright."""

    # k is passed as an int: str(1e308) is '1e+308' and the '+' URL-decodes to a
    # space (a 422), which would hide the code path under test.
    BASE = dict(s=1e-300, k=10**307, t=99.9, r=0.03, q=0.01, type="call", style="european")

    def test_greeks_return_finite_outputs(self, client):
        out = _outputs(client, "/v1/greeks", dict(self.BASE, v=1e10), "greeks")
        # rho = k * t * df overflows to inf on these inputs and is serialised as
        # null (register #10); everything else must be a finite number.
        assert out["price"] is not None and math.isfinite(out["price"])
        assert all(v is None or math.isfinite(v) for v in out.values())

    def test_implied_vol_does_not_crash_in_conditioning_check(self, client):
        out = _outputs(client, "/v1/impliedvol", dict(self.BASE, price=1e-301), "impliedvol")
        assert math.isfinite(out["implied_vol"])


class TestReroutedAmericanImpliedVol:
    """/greeks prices an American whose early-exercise right is worthless on the
    exact closed form.  /impliedvol inverted a >= 500-step tree whose
    discretisation error (−0.0108 on a plain ATM no-div call) exceeded the 0.1 %
    reprice tolerance, so the service rejected its own price with HTTP 400."""

    @pytest.mark.parametrize("v0", [0.20, 0.50])
    @pytest.mark.parametrize(("k", "typ", "q", "r"), [
        (100.0, "call", 0.0, 0.05),   # the plainest American call there is
        (80.0, "call", 0.0, 0.05),
        (100.0, "put", 0.01, 0.0),
    ])
    def test_greeks_price_inverts_at_default_steps(self, client, v0, k, typ, q, r):
        base = dict(s=100, k=k, t=1.0, r=r, q=q, type=typ,
                    style="american", engine="binomial_crr")
        price = _outputs(client, "/v1/greeks", dict(base, v=v0), "greeks")["price"]
        out = _outputs(client, "/v1/impliedvol", dict(base, price=price), "impliedvol")
        assert out["implied_vol"] == pytest.approx(v0, abs=1e-4)  # default Brent accuracy

    def test_rerouted_iv_is_bit_identical_to_the_european_one(self, client):
        base = dict(s=100, k=100, t=1.0, r=0.05, q=0.0, type="call", price=10.450583572)
        eu = _outputs(client, "/v1/impliedvol", dict(base, style="european"), "impliedvol")
        for steps in (None, 2000):  # steps is moot on the closed form
            extra = dict(style="american", engine="binomial_crr", **({} if steps is None else {"steps": steps}))
            assert _outputs(client, "/v1/impliedvol", dict(base, **extra), "impliedvol") == eu

    def test_non_reroutable_american_is_not_silently_rerouted(self, client):
        """r > 0 keeps early exercise alive for this put, so it must not be solved
        on the European closed form (the greeks path prices it on a tree)."""
        assert not american_is_european_equivalent("put", 0.05, 0.01, 0.0)
        base = dict(s=100, k=100, t=1.0, r=0.05, q=0.01, type="put", style="american", price=6.362830187)
        am = _outputs(client, "/v1/impliedvol",
                      dict(base, engine="binomial_crr", verify_reprice="false"), "impliedvol")
        eu = _outputs(client, "/v1/impliedvol", dict(base, style="european"), "impliedvol")
        assert abs(am["implied_vol"] - eu["implied_vol"]) > 5e-3  # European IV ignores the exercise premium


class TestAmericanThetaBandOnTheTree:
    """Expiry == valuation_date + 1 with t in (1, 1.5] days.  The <= 1-day branch
    takes an intrinsic fallback, but this band built a zero-maturity tree that
    priced at 0: theta read -price and charm -delta (theta = -25.0 on a put
    pinned at intrinsic 25).  The existing 'American' boundary test never saw
    it because its call is rerouted to the closed form."""

    @pytest.mark.parametrize("engine", ["binomial_crr", "binomial_jr"])
    @pytest.mark.parametrize(("k", "typ"), [(100.0, "put"), (125.0, "put"), (80.0, "call")])
    def test_theta_is_intrinsic_minus_price_and_charm_zero(self, client, engine, k, typ):
        out = _outputs(
            client, "/v1/greeks",
            dict(s=100, k=k, t=1.2 / 365, r=0.05, q=0.02, v=0.30, type=typ,
                 style="american", engine=engine, steps=200),
            "greeks",
        )
        intrinsic = max(100.0 - k, 0.0) if typ == "call" else max(k - 100.0, 0.0)
        assert out["theta"] == pytest.approx(intrinsic - out["price"], abs=1e-12)
        assert out["charm"] == 0.0

    @pytest.mark.parametrize("t_days", [1.0, 1.01, 1.2, 1.5])
    def test_band_is_continuous_with_the_one_day_branch(self, client, t_days):
        """Same option, t swept across the band: theta/charm must not jump."""
        outs = [
            _outputs(client, "/v1/greeks",
                     dict(s=100, k=100, t=d / 365, r=0.05, q=0.02, v=0.30, type="put",
                          style="american", steps=200), "greeks")
            for d in (1.0, t_days)
        ]
        assert outs[1]["theta"] == outs[0]["theta"]
        assert outs[1]["charm"] == outs[0]["charm"] == 0.0


class TestLatticeImpliedVol:
    """/impliedvol for a tree-priced American inverts the requested lattice itself.

    QuantLib's impliedVolatility() ignores the engine set on the option and substitutes
    its own default-grid FD engine for American exercise.  Until this was replaced,
    engine/steps had no effect on implied_vol (they differed only in npv_at_iv), the
    result overstated IV by up to 0.09 vol-points, and npv_at_iv mixed two models.
    """

    PUT = dict(s=100, k=100, t=1.0, r=0.05, q=0.01, type="put")  # r > 0: priced on a tree
    TRUE_PRICE_AT_20 = 6.3669  # CRR N=20000 at 20% vol: 6.36684...

    def test_engine_and_steps_change_the_solution(self, client):
        base = dict(self.PUT, style="american", price=self.TRUE_PRICE_AT_20)

        def iv(**extra):
            return _outputs(client, "/v1/impliedvol", dict(base, **extra), "impliedvol")["implied_vol"]

        crr, jr = iv(engine="binomial_crr"), iv(engine="binomial_jr")
        assert abs(crr - jr) > 1e-5  # used to be bit-identical: the engine was ignored
        assert abs(crr - iv(engine="binomial_crr", steps=10)) > 1e-6  # steps honoured, as on /greeks
        assert abs(crr - iv(engine="binomial_crr", steps=5000)) > 1e-5  # steps used to be ignored

    def test_default_steps_are_accurate_and_reprice_on_the_same_lattice(self, client):
        out = _outputs(
            client, "/v1/impliedvol", dict(self.PUT, style="american", price=self.TRUE_PRICE_AT_20), "impliedvol"
        )
        assert abs(out["implied_vol"] - 0.20) < 1e-4  # 0.01 vol-points; the FD objective was off by 0.017
        assert abs(out["npv_at_iv"] - self.TRUE_PRICE_AT_20) < 1e-3  # a true residual, not an FD-vs-tree gap

    @pytest.mark.parametrize(("t", "v0", "steps"), [
        (0.1, 0.35, 600), (5.0, 0.25, 600), (99.9, 0.30, 600),  # T=100y: bracket walked in
        (1.0, 0.20, None), (1.0, 0.20, 10), (1.0, 0.20, 100),    # default and coarse lattices
    ])
    def test_greeks_price_round_trips_on_the_same_lattice(self, client, t, v0, steps):
        """Same engine and steps on both sides: IV of the /greeks price is the input vol —
        for the shared 500-step default and for any explicit count.  T=100y at 600 steps
        also exercises the bracket walk: that lattice is undefined above ~57% vol."""
        base = dict(self.PUT, t=t, style="american", engine="binomial_crr")
        if steps is not None:
            base["steps"] = steps
        price = _outputs(client, "/v1/greeks", dict(base, v=v0), "greeks")["price"]
        out = _outputs(client, "/v1/impliedvol", dict(base, price=price), "impliedvol")
        assert out["implied_vol"] == pytest.approx(v0, abs=5e-5)
        assert out["npv_at_iv"] == pytest.approx(price, abs=5e-3)

    def test_beyond_the_trustworthy_window_names_the_bracket(self, client):
        """A lattice is only trustworthy while its per-step jump is small.  At 500 steps a
        30-year tree hits the cap near 102% vol: a price above that is refused with the
        window and the remedy rather than solved on a numerically meaningless region."""
        base = dict(self.PUT, t=30.0, style="american", engine="binomial_crr")
        price = _outputs(client, "/v1/greeks", dict(base, steps=2000, v=1.10), "greeks")["price"]
        msg = _error(client, "/v1/impliedvol", dict(base, price=price))
        assert "outside solver bounds" in msg and "500 steps" in msg and "raise steps" in msg
        out = _outputs(client, "/v1/impliedvol", dict(base, price=price, steps=2000), "impliedvol")
        assert out["implied_vol"] == pytest.approx(1.10, abs=0.01)

    def test_empty_window_is_a_clean_400_even_without_verification(self, client):
        """A 100-year lattice at 500 steps on a -100% rate has no vol that is both defined
        and trustworthy.  With verify_reprice=false a non-finite objective inside the
        bracket could otherwise make Brent return a value that is not a root at all."""
        msg = _error(
            client,
            "/v1/impliedvol",
            dict(s=100, k=100, t=99.9, r=-1.0, q=0.0, type="call", style="american", price=100.0,
                 verify_reprice=False),
        )
        assert "lattice is undefined" in msg

    def test_retry_bracket_solves_above_500_vol(self, client, caplog):
        """7-day OTM call worth ~700% vol: the primary bracket fails, the retry succeeds."""
        with caplog.at_level(logging.WARNING, logger="deskpricer"):
            out = _outputs(
                client, "/v1/impliedvol",
                dict(s=100, k=130, t=0.02, r=0.05, q=0.03, type="call", style="american",
                     engine="binomial_crr", price=29.217325),
                "impliedvol",
            )
        assert out["implied_vol"] == pytest.approx(7.0, abs=0.05)
        assert "retrying with [1e-08, 10.0]" in caplog.text


class TestVegaAtIvOutput:
    """Report recommendation #2: expose the IV conditioning limit to clients.  vega_at_iv is an
    additive output, always present, so existing XML/JSON paths keep working."""

    def test_european_is_the_exact_bsm_vega_at_the_solved_vol(self, client):
        out = _outputs(client, "/v1/impliedvol",
                       dict(s=100, k=100, t=1, r=0.05, q=0.02, type="call", style="european", price=10.4506),
                       "impliedvol")
        d1 = (0.05 - 0.02 + 0.5 * out["implied_vol"] ** 2) / out["implied_vol"]
        expected = 100 * math.exp(-0.02) * math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / 100.0
        assert out["vega_at_iv"] == pytest.approx(expected, rel=1e-6)

    def test_tree_priced_american_reports_its_own_vega(self, client):
        """A central difference on the lattice; BSM vega at the solved vol is 0.3776."""
        out = _outputs(client, "/v1/impliedvol",
                       dict(s=100, k=100, t=1, r=0.05, q=0.01, type="put", style="american", price=6.3669),
                       "impliedvol")
        assert 0.36 < out["vega_at_iv"] < 0.40

    def test_american_pinned_at_its_exercise_value_is_flagged(self, client, caplog):
        """True vega is zero here, yet the BSM estimate the warning used to rely on reads ~0.07
        and let it through.  The lattice sees a flat price, so vega is exactly 0."""
        with caplog.at_level(logging.WARNING, logger="deskpricer"):
            out = _outputs(client, "/v1/impliedvol",
                           dict(s=100, k=130, t=1, r=0.05, q=0.0, type="put", style="american", price=30.0),
                           "impliedvol")
        assert out["vega_at_iv"] == 0.0
        assert any("ill-conditioned" in r.message for r in caplog.records)

    def test_deep_itm_european_below_the_threshold(self, client):
        out = _outputs(client, "/v1/impliedvol",
                       dict(s=100, k=145, t=0.25, r=0.03, q=0.01, type="put", style="european", price=44.20),
                       "impliedvol")
        assert out["vega_at_iv"] < 0.01

    def test_zero_price_reports_zero_vega(self, client):
        out = _outputs(client, "/v1/impliedvol",
                       dict(s=100, k=120, t=1, r=0.03, q=0, price=0, type="call", style="european"), "impliedvol")
        assert out["vega_at_iv"] == 0.0


class TestEuropeanFallback:
    """Register #4: an American price below immediate-exercise value but valid for a European
    (the HKEX settlement family).  Opt-in through ``european_fallback`` — default false, so
    existing callers keep today's 400 — and labelled when it fires."""

    HKEX = dict(s=56.8, k=80, t=0.224657534246575, r=0.0328571, q=0, price=22.71,
                type="put", style="american", valuation_date="2026-10-12")

    def test_default_off_is_todays_behaviour_and_names_the_remedy(self, client):
        msg = _error(client, "/v1/impliedvol", self.HKEX)
        assert "below the no-arbitrage lower bound 23.200000" in msg
        assert "european_fallback=true" in msg

    def test_opt_in_solves_as_european_and_is_labelled(self, client):
        resp = _get(client, "/v1/impliedvol", dict(self.HKEX, european_fallback="true"))
        assert resp.status_code == 200, resp.text
        body = resp.json()["impliedvol"]
        assert body["meta"]["fallback"] == "european"
        assert body["meta"]["engine"] == "binomial_crr"  # the request is echoed; the label carries the model
        assert body["inputs"]["european_fallback"] is True
        european = _get(client, "/v1/impliedvol", dict(self.HKEX, style="european")).json()["impliedvol"]["outputs"]
        assert body["outputs"] == european

    @pytest.mark.parametrize(
        ("spelling", "status"), [("true", 200), ("TRUE", 200), ("1", 200), ("yes", 200), ("false", 400), ("0", 400)]
    )
    def test_bool_spellings(self, client, spelling, status):
        resp = _get(client, "/v1/impliedvol", dict(self.HKEX, european_fallback=spelling))
        assert resp.status_code == status, resp.text

    def test_on_but_price_valid_for_the_american_is_not_labelled(self, client):
        resp = _get(client, "/v1/impliedvol", dict(self.HKEX, price=23.5, european_fallback="true"))
        assert resp.status_code == 200, resp.text
        body = resp.json()["impliedvol"]
        assert "fallback" not in body["meta"] and body["inputs"]["european_fallback"] is True

    def test_on_cannot_rescue_a_price_below_the_european_floor(self, client):
        msg = _error(client, "/v1/impliedvol", dict(self.HKEX, price=20.0, european_fallback="true"))
        assert "below the no-arbitrage lower bound" in msg and "european_fallback" not in msg

    def test_label_in_xml(self, client):
        resp = client.get("/v1/impliedvol?" + "&".join(f"{k}={v}" for k, v in dict(self.HKEX, european_fallback="true").items()))
        root = ET.fromstring(resp.text)
        assert root.find("meta/fallback").text == "european"
        assert root.find("inputs/european_fallback").text == "true"

    def test_mcp_tool_schema_exposes_it_defaulting_to_false(self):
        from deskpricer.mcp_tools import TOOL_SPECS, input_schema

        spec = next(t for t in TOOL_SPECS if t["name"] == "implied_volatility")
        assert input_schema(spec["model"])["properties"]["european_fallback"]["default"] is False


class TestImpliedVolResponseBackwardCompatible:
    def test_existing_call_without_the_new_argument_keeps_its_shape(self, client):
        """No new argument is needed: element names and order are unchanged, and the only
        addition is the trailing vega_at_iv element (and meta.fallback when it fires)."""
        resp = client.get("/v1/impliedvol?s=100&k=100&t=1&r=0.05&q=0.01&price=6.3669&type=put&style=american")
        assert resp.status_code == 200
        root = ET.fromstring(resp.text)
        assert [c.tag for c in root.find("outputs")] == ["implied_vol", "npv_at_iv", "vega_at_iv"]
        assert [c.tag for c in root.find("meta")] == ["service_version", "quantlib_version", "engine", "valuation_date"]
        assert [c.tag for c in root.find("inputs")] == ["s", "k", "t", "r", "q", "b", "price", "type", "style"]
        assert float(root.find("outputs/implied_vol").text) == pytest.approx(0.2, abs=1e-3)
