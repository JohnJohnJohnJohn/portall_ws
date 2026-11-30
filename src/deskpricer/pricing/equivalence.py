"""Conditions under which American and European vanilla options coincide."""

from deskpricer.pricing.constants import AMERICAN_EUROPEAN_EQUIVALENCE_ABS_TOL


def american_is_european_equivalent(option_type: str, r: float, q: float, b: float) -> bool:
    """Return True when early exercise never carries premium over the European value.

    American call = European call when the effective carry yield is non-positive
    (``q + b <= 0``) *and* the rate is non-negative (``r >= 0``), both within
    ``AMERICAN_EUROPEAN_EQUIVALENCE_ABS_TOL``: Merton's condition.  With ``r < 0``
    the strike liability accretes, so exercising a call early is optimal deep ITM.

    American put = European put when the carry yield is non-negative
    (``q + b >= 0``) *and* ``r <= 0``: with no interest on the strike,
    receiving K early has no advantage, and a non-negative carry rules out
    accretion-driven early exercise.
    """
    tol = AMERICAN_EUROPEAN_EQUIVALENCE_ABS_TOL
    if option_type == "call":
        return (q + b) <= tol and r >= -tol
    if option_type == "put":
        return r <= tol and (q + b) >= -tol
    return False
