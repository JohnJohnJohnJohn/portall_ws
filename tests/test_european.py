"""Direct unit tests for the European pricing engine."""

from datetime import date

import QuantLib as ql
import pytest

from _bsm_ref import sync_eval_date
from _ql_european_ref import price_european


class TestEuropeanCharmThreadSafety:
    def test_charm_does_not_mutate_global_evaluation_date(self):
        """price_european must leave ql.Settings.instance().evaluationDate unchanged."""
        original = ql.Settings.instance().evaluationDate
        # Short-dated option (5 business days) forces the charm branch.
        # Align global eval date so the engine prices correctly; then verify
        # price_european does not mutate it.
        ql.Settings.instance().evaluationDate = ql.Date(20, 4, 2026)
        try:
            result = price_european(
                s=100.0,
                k=105.0,
                t=5 / 252.0,
                r=0.05,
                q=0.02,
                v=0.20,
                option_type="call",
                valuation_date=date(2026, 4, 20),
            )
            assert result.charm != 0.0
            assert ql.Settings.instance().evaluationDate == ql.Date(20, 4, 2026)
        finally:
            ql.Settings.instance().evaluationDate = original

    def test_charm_near_max_date_does_not_crash(self):
        """Charm fallback near the QuantLib max date boundary should not crash."""
        original = ql.Settings.instance().evaluationDate
        ql.Settings.instance().evaluationDate = ql.Date(30, 12, 2199)
        try:
            result = price_european(
                s=100.0,
                k=100.0,
                t=1 / 365.0,
                r=0.05,
                q=0.0,
                v=0.20,
                option_type="call",
                valuation_date=date(2199, 12, 30),
            )
            # Expiry = max date, so expiry > one_day_forward is False → charm = 0.0
            assert result.charm == 0.0
            assert ql.Settings.instance().evaluationDate == ql.Date(30, 12, 2199)
        finally:
            ql.Settings.instance().evaluationDate = original

    def test_theta_charm_failure_raises_invalid_input(self, monkeypatch):
        """If _reprice_with_expiry raises, InvalidInputError is propagated."""
        import pytest

        import _ql_european_ref as eu

        def _boom(*args, **kwargs):
            raise RuntimeError("simulated pricing failure")

        monkeypatch.setattr(eu, "_reprice_with_expiry", _boom)
        original = ql.Settings.instance().evaluationDate
        ql.Settings.instance().evaluationDate = ql.Date(20, 4, 2026)
        try:
            with pytest.raises(eu.InvalidInputError):
                price_european(
                    s=100.0,
                    k=100.0,
                    t=0.25,
                    r=0.05,
                    q=0.0,
                    v=0.20,
                    option_type="call",
                    valuation_date=date(2026, 4, 20),
                )
        finally:
            ql.Settings.instance().evaluationDate = original


class TestBorrowCostEngine:
    @pytest.fixture(autouse=True)
    def _sync_eval_date(self):
        """The QuantLib oracle reads the global evaluation date: align it, or the
        hard-coded April 2026 option is 'expired' once the wall clock passes July."""
        with sync_eval_date(date(2026, 4, 20)):
            yield

    def test_borrow_cost_reduces_call_price(self):
        """Higher borrow cost lowers forward → lower European call price."""
        from datetime import date

        from _ql_european_ref import price_european

        base = {
            "s": 100.0,
            "k": 100.0,
            "t": 0.25,
            "r": 0.05,
            "q": 0.02,
            "v": 0.20,
            "option_type": "call",
            "valuation_date": date(2026, 4, 20),
        }
        p0 = price_european(**base, b=0.0)
        p1 = price_european(**base, b=0.05)
        assert p1.price < p0.price

    def test_borrow_cost_increases_put_price(self):
        """Higher borrow cost lowers forward → higher European put price."""
        from datetime import date

        from _ql_european_ref import price_european

        base = {
            "s": 100.0,
            "k": 100.0,
            "t": 0.25,
            "r": 0.05,
            "q": 0.02,
            "v": 0.20,
            "option_type": "put",
            "valuation_date": date(2026, 4, 20),
        }
        p0 = price_european(**base, b=0.0)
        p1 = price_european(**base, b=0.05)
        assert p1.price > p0.price
