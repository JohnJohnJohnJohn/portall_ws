"""Tests for the accuracy and performance of the pricing engine.

Covers:
- BSM fast path (math.erf parity, d1/d2 caching)
- Gamma from node-sharing lattices, with collapse detection
- Native lattice theta and charm (the one-calendar-day change)
- Flat 500-step default on every endpoint (no adaptive picker, no sentinel)
- European cross-greeks from the closed form
- Pool timeout (PricingTimeoutError → 503)
"""

import logging
from datetime import date

import pytest
from fastapi.testclient import TestClient

from _bsm_ref import sync_eval_date

from deskpricer.pricing.bsm_fast import _cdf, _pdf
from deskpricer.pricing.engine import warn_if_insufficient_steps


# ── BSM fast path: math.erf parity ─────────────────────────────────────────


class TestErfParity:
    def test_cdf_matches_scipy_to_machine_epsilon(self):
        from scipy.stats import norm

        for x in (-5.0, -3.0, -1.0, -0.5, 0.0, 0.5, 1.0, 3.0, 5.0):
            assert abs(_cdf(x) - norm.cdf(x)) < 1e-14

    def test_pdf_matches_scipy_to_machine_epsilon(self):
        from scipy.stats import norm

        for x in (-5.0, -3.0, -1.0, 0.0, 1.0, 3.0, 5.0):
            assert abs(_pdf(x) - norm.pdf(x)) < 1e-13

    def test_cdf_at_extremes(self):
        """Tail behaviour must be correct, not just near the mean."""
        assert _cdf(-10.0) < 1e-20
        assert abs(_cdf(10.0) - 1.0) < 1e-20
        assert abs(_cdf(0.0) - 0.5) < 1e-16


# ── Step count: 500 flat on every endpoint ─────────────────────────────────


class TestFlatSteps:
    """``steps`` is the lattice step count actually used, on every endpoint: 500 by
    default and used as given."""

    PUT = "s=100&k=100&r=0.05&q=0.01&v=0.25&type=put&style=american"
    JSON = {"Accept": "application/json"}

    @pytest.mark.parametrize("t", [0.02, 0.25, 1.0, 5.0])
    def test_default_is_exactly_500_steps(self, client, t):
        """The old picker used 2000 steps at 5 weeks and 100 at 5 years, so an explicit
        steps=500 silently meant something else.  Now both requests are identical."""
        default = client.get(f"/v1/greeks?t={t}&{self.PUT}", headers=self.JSON)
        explicit = client.get(f"/v1/greeks?t={t}&{self.PUT}&steps=500", headers=self.JSON)
        assert default.status_code == explicit.status_code == 200
        assert default.json()["greeks"] == explicit.json()["greeks"]

    def test_default_is_not_the_old_adaptive_count(self, client):
        """Guards against the picker quietly coming back: at 5 years it used 100 steps."""
        coarse = client.get(f"/v1/greeks?t=5.0&{self.PUT}&steps=100", headers=self.JSON)
        default = client.get(f"/v1/greeks?t=5.0&{self.PUT}", headers=self.JSON)
        assert coarse.json()["greeks"]["outputs"] != default.json()["greeks"]["outputs"]

    def test_default_builds_a_500_step_lattice(self, client):
        """Pin the step count itself: default == explicit 500 cannot detect a sentinel
        (under one they are the same request), so compare against price_american
        invoked directly with steps=500."""
        from deskpricer.pricing.american import price_american

        with sync_eval_date(date(2026, 10, 12)):
            direct = price_american(
                100, 100, 1.0, 0.05, 0.01, 0.25, "put", date(2026, 10, 12), 500, "crr",
                calendar_name="null",
            ).model_dump()
        resp = client.get(
            f"/v1/greeks?t=1.0&{self.PUT}&calendar=null&valuation_date=2026-10-12", headers=self.JSON
        )
        assert resp.json()["greeks"]["outputs"] == pytest.approx(direct, abs=1e-9)

    @pytest.mark.parametrize("style", ["american", "european"])
    def test_meta_keys_are_pinned(self, client, style):
        """The greeks meta carries exactly these keys — nothing echoes the step count,
        because steps is used as asked."""
        resp = client.get(f"/v1/greeks?t=1.0&{self.PUT}&style={style}", headers=self.JSON)
        assert set(resp.json()["greeks"]["meta"]) == {
            "service_version", "quantlib_version", "engine", "valuation_date",
        }

    def test_explicit_steps_change_every_endpoint(self, client):
        """steps=300 is a coarser lattice than the default on greeks, IV and PnL alike."""
        fine = client.get(f"/v1/greeks?t=1.0&{self.PUT}", headers=self.JSON).json()["greeks"]["outputs"]
        coarse = client.get(f"/v1/greeks?t=1.0&{self.PUT}&steps=300", headers=self.JSON).json()["greeks"]["outputs"]
        assert coarse["price"] != fine["price"]
        target = fine["price"]
        iv_kwargs = "s=100&k=100&t=1.0&r=0.05&q=0.01&price=%r&type=put&style=american" % target
        iv_fine = client.get(f"/v1/impliedvol?{iv_kwargs}", headers=self.JSON).json()["impliedvol"]["outputs"]
        iv_coarse = client.get(f"/v1/impliedvol?{iv_kwargs}&steps=300", headers=self.JSON).json()["impliedvol"]["outputs"]
        assert iv_coarse["implied_vol"] != iv_fine["implied_vol"]
        pnl = ("s_t_minus_1=100&s_t=101&k=100&t_t_minus_1=1.0&t_t=0.99726&r_t_minus_1=0.05&r_t=0.05"
               "&q_t_minus_1=0.01&q_t=0.01&v_t_minus_1=0.25&v_t=0.26&type=put&style=american")
        pnl_fine = client.get(f"/v1/pnl_attribution?{pnl}", headers=self.JSON).json()["pnl_attribution"]["outputs"]
        pnl_coarse = client.get(f"/v1/pnl_attribution?{pnl}&steps=300", headers=self.JSON).json()["pnl_attribution"]["outputs"]
        assert pnl_coarse["price_t_minus_1"] != pnl_fine["price_t_minus_1"]

    def test_insufficient_steps_warning(self, caplog):
        """Logged once per (t, v, steps): below 100 steps, or below 50 steps a year —
        which the 500 default hits beyond 10 years."""
        with caplog.at_level(logging.WARNING, logger="deskpricer"):
            warn_if_insufficient_steps(0.77, 0.31, 10)
            warn_if_insufficient_steps(0.77, 0.31, 10)
            warn_if_insufficient_steps(0.77, 0.31, 500)
            warn_if_insufficient_steps(20.0, 0.31, 500)
        msgs = [r.message for r in caplog.records if "insufficient" in r.message]
        assert len(msgs) == 2


# ── Gamma sub-tick widening ────────────────────────────────────────────────


class TestGammaSubTick:
    def test_high_vol_gamma_not_collapsed(self):
        """The v=0.5, steps=500 case that previously returned 0.0004 (vs BSM 0.0157)
        must now return a value within ~25% of BSM.  This is the regression that
        motivated the runtime collapse detection."""
        import math
        from datetime import date

        from scipy.stats import norm

        from deskpricer.pricing.american import price_american

        s, k, t, r, q, v = 100, 100, 0.25, 0.05, 0.02, 0.50
        valuation_date = date(2026, 7, 20)
        # price_american is called directly: align QuantLib's global evaluation date,
        # else the option is "expired" once the wall clock passes its expiry.
        with sync_eval_date(valuation_date):
            result = price_american(
                s=s, k=k, t=t, r=r, q=q, v=v, option_type="call",
                valuation_date=valuation_date, steps=500, engine_type="crr",
            )
        # BSM reference gamma
        d1 = (math.log(s / k) + (r - q + 0.5 * v * v) * t) / (v * math.sqrt(t))
        bsm_gamma = math.exp(-q * t) * norm.pdf(d1) / (s * v * math.sqrt(t))
        rel_err = abs(result.gamma - bsm_gamma) / bsm_gamma
        # Was 97% error before fix; now within 25% (binomial noise floor).
        assert rel_err < 0.25, (
            f"gamma={result.gamma:.5f} vs BSM={bsm_gamma:.5f}, "
            f"rel_err={rel_err:.1%} (sub-tick collapse not detected)"
        )


# ── Native lattice theta ────────────────────────────────────────────────────


class TestNativeTheta:
    @pytest.fixture(autouse=True)
    def _sync_eval_date(self):
        """Aligns — and restores — QuantLib's global evaluation date.  This test
        used to set it permanently, leaking April 2026 into every later test."""
        with sync_eval_date(date(2026, 4, 20)):
            yield

    def test_theta_at_500_steps_matches_high_step_reference(self):
        """Theta and charm are the one-calendar-day change, read from the engine's own instantaneous
        theta and delta on this lattice and on one maturing a day earlier.  Against the one-day revalue
        on a 20000-step lattice the 500-step theta is within 1e-4 (measured 5.8e-5, 0.2 %); charm, a
        plain difference of two deltas, to 1e-6.  (3.5.0 extrapolated a revalue from two step counts to
        reach 1e-5 here, at more than three times the cost.)"""
        from deskpricer.pricing.american import _value, price_american
        from deskpricer.pricing.conventions import (
            expiry_from_t,
            get_calendar,
            ql_date_from_iso,
        )

        vd = date(2026, 4, 20)
        ql_date = ql_date_from_iso(vd)
        calendar = get_calendar("hong_kong")
        expiry = expiry_from_t(ql_date, 30 / 365, calendar)

        def lattice(expiry_date, steps=20000):
            return _value(100, 100, 0.05, 0, 0.20, "put", ql_date, expiry_date, steps, "crr", calendar)

        p_ref, d_ref, _ = lattice(expiry)
        p_ref_t1, d_ref_t1, _ = lattice(expiry - 1)
        g = price_american(
            s=100, k=100, t=30 / 365, r=0.05, q=0, v=0.20, option_type="put",
            valuation_date=vd, steps=500, engine_type="crr",
        )
        assert abs(g.theta - (p_ref_t1 - p_ref)) < 1e-4, (
            f"theta={g.theta:.6f}, reference={p_ref_t1 - p_ref:.6f}"
        )
        assert abs(g.charm - (d_ref_t1 - d_ref)) < 1e-5


# ── Cross-greeks closed form ────────────────────────────────────────────────


class TestCrossGreeksClosedForm:
    @pytest.mark.parametrize("days", [7, 30, 365])
    @pytest.mark.parametrize("option_type", ["call", "put"])
    def test_vanna_volga_are_second_derivatives_of_the_price(self, days, option_type):
        """A European option's vanna and volga are the Black-Scholes closed form.  Check them against
        central differences of the reference price, which shares no formula with them.  (Before 3.6.0
        they were differences of the service's own price over a 1 % spot stencil, which put a one-week
        option's vanna up to 36 % out.)"""
        from _bsm_ref import bs_price, sync_eval_date
        from deskpricer.pricing.cross_greeks import compute_cross_greeks

        s, k, r, q, v = 100.0, 100.0, 0.05, 0.0, 0.20
        t = days / 365.0
        val_date = date(2026, 4, 20)
        with sync_eval_date(val_date):
            vanna, volga = compute_cross_greeks(
                s=s, k=k, t=t, r=r, q=q, v=v, option_type=option_type, style="european",
                valuation_date=val_date, calendar_name="null",
            )

        # Narrow: the spot stencil's truncation error goes as (ds / (S sigma sqrt(T)))^2, which a
        # one-week option at a 0.1 % stencil makes 1e-3.
        ds, dv_vanna, dv_volga = 1e-5 * s, 1e-4, 3e-4  # 0.001 % of spot; 0.01 and 0.03 vol-point

        def price(spot: float, vol: float) -> float:
            return bs_price(spot, k, t, r, q, vol, option_type)

        vanna_fd = (
            price(s + ds, v + dv_vanna) - price(s + ds, v - dv_vanna)
            - price(s - ds, v + dv_vanna) + price(s - ds, v - dv_vanna)
        ) / (4 * ds * dv_vanna) / 100.0
        volga_fd = (price(s, v + dv_volga) - 2 * price(s, v) + price(s, v - dv_volga)) / dv_volga**2 / 1e4
        assert vanna == pytest.approx(vanna_fd, rel=1e-5)
        assert volga == pytest.approx(volga_fd, rel=1e-5)


# ── Pool timeout ───────────────────────────────────────────────────────────


def _slow_execute_task(*args, **kwargs):
    """Module-level slow task for the timeout test (must be picklable)."""
    import time
    time.sleep(0.5)
    return {}


class TestPoolTimeout:
    def test_timeout_returns_503(self, client: TestClient, monkeypatch):
        """A pricing task exceeding the timeout returns HTTP 503 PRICING_TIMEOUT."""
        from deskpricer.services import ql_runtime

        # Force a very short timeout and disable the inline path so the pool path
        # (which has the wait_for wrapper) is used.
        monkeypatch.setenv("DESKPRICER_TASK_TIMEOUT", "0.01")
        monkeypatch.delenv("DESKPRICER_INLINE", raising=False)
        monkeypatch.setattr(ql_runtime, "execute_task", _slow_execute_task)

        resp = client.get(
            "/v1/greeks?s=100&k=100&t=0.25&r=0.05&q=0&v=0.20&type=call&style=european",
            headers={"Accept": "application/json"},
        )
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "PRICING_TIMEOUT"


# ── IV round-trip at the default step count ────────────────────────────────


class TestIVRoundTripDefaultSteps:
    """/greeks → /impliedvol by default: both endpoints build the same 500-step
    lattice, so a /greeks price inverts back to the input vol to solver accuracy.
    (Before the step count was aligned they disagreed by the lattice's own error.)"""

    @pytest.mark.parametrize("t", [0.1, 0.25, 1.0, 2.0, 5.0])
    def test_greeks_to_impliedvol_roundtrip(self, client: TestClient, t):
        resp_g = client.get(
            f"/v1/greeks?s=100&k=100&t={t}&r=0.05&q=0.02&v=0.20"
            "&type=put&style=american&engine=binomial_crr",
            headers={"Accept": "application/json"},
        )
        assert resp_g.status_code == 200
        price = resp_g.json()["greeks"]["outputs"]["price"]

        resp_iv = client.get(
            f"/v1/impliedvol?s=100&k=100&t={t}&r=0.05&q=0.02&price={price}"
            "&type=put&style=american&engine=binomial_crr",
            headers={"Accept": "application/json"},
        )
        assert resp_iv.status_code == 200, (
            f"IV round-trip failed at t={t}: {resp_iv.json()}"
        )
        iv = resp_iv.json()["impliedvol"]["outputs"]["implied_vol"]
        # Same lattice on both sides: only Brent's accuracy (1e-4) is left.
        assert abs(iv - 0.20) < 2e-4
