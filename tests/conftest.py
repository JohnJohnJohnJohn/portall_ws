"""Pytest fixtures."""

import os

# Run pricing in-process during tests so logging hooks and monkeypatches work.
os.environ.setdefault("DESKPRICER_INLINE", "1")

import pytest
import QuantLib as ql
from fastapi.testclient import TestClient

from deskpricer.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(autouse=True)
def _restore_quantlib_evaluation_date():
    """QuantLib's evaluation date is process-global.

    Tests that call the QuantLib-backed engines directly must align it
    themselves (``_bsm_ref.sync_eval_date``).  This fixture restores whatever
    was in force so no test leaks its date into the next one; without it a
    test can pass only because an earlier test happened to leave a favourable
    date behind, and start failing on some future calendar day.
    """
    settings = ql.Settings.instance()
    previous = settings.evaluationDate
    yield
    settings.evaluationDate = previous
