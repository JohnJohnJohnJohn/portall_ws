"""Named constants for deskpricer financial conventions.

See CONVENTIONS.md Section 4 for definitions and rationale.
"""

MIN_T_YEARS: float = 1.0 / 365.0
"""CONVENTIONS.md §4: Minimum expiry floor = 1 calendar day; prevents QuantLib singularity at t → 0."""

MAX_EXPIRY_T_DISCREPANCY: float = 0.20
"""CONVENTIONS.md §4: 20% round-trip discrepancy warning threshold in expiry_from_t."""

DEFAULT_STEPS: int = 500
"""CONVENTIONS.md §4.1: Default lattice steps on every endpoint — the value actually used,
so /greeks and /impliedvol share one lattice by default."""

MAX_STEPS: int = 5000
"""Largest step count a request may carry (the request schema's cap)."""

MIN_RECOMMENDED_STEPS: int = 100
"""CONVENTIONS.md §4.1: Below this absolute step count a warning is logged: gamma/theta
accuracy degrades noticeably regardless of maturity."""

INSUFFICIENT_STEPS_WARNING_THRESHOLD: float = 50.0
"""Minimum recommended steps per year of maturity; below this a warning is
logged because gamma/theta accuracy degrades noticeably."""

DEFAULT_BUMP_SPOT_REL: float = 0.01
"""CONVENTIONS.md §4: 1% relative spot bump; large enough to avoid noise, small enough for accurate FD."""

DEFAULT_BUMP_VOL_ABS: float = 0.005
"""CONVENTIONS.md §4: 0.5 vol-point absolute vol bump (0.5% decimal).  The American vega is a difference of two
lattices whose nodes realign as sigma changes; the wider bump averages that out (vega error p90 3.7 % -> 1.5 %)."""

DEFAULT_BUMP_RATE_ABS: float = 0.001
"""CONVENTIONS.md §4: 0.1 rate-point absolute rate bump (0.1% decimal)."""

DEFAULT_BORROW_COST: float = 0.0
"""CONVENTIONS.md §4: Default stock borrow cost (zero = no borrow cost)."""

SPOT_DIVERGENCE_THRESHOLD: float = 0.05
"""CONVENTIONS.md §4: 5% relative spot divergence beyond which portfolio aggregate Greeks are a coarse approximation."""

IV_SOLVER_VOL_LO: float = 1e-6
"""CONVENTIONS.md §4: Effective-zero lower vol bound; avoids log(0) in BSM."""

IV_SOLVER_VOL_HI: float = 5.0
"""CONVENTIONS.md §4: 500% upper vol bound; caps solver search space."""

IV_SOLVER_VOL_LO_RETRY: float = 1e-8
"""CONVENTIONS.md §4: Extended lower bound for root-not-bracketed retry."""

IV_SOLVER_VOL_HI_RETRY: float = 10.0
"""CONVENTIONS.md §4: Extended 1000% upper bound for retry pass."""

IV_LATTICE_MIN_VOL_MARGIN: float = 1.05
"""CONVENTIONS.md §4.2: margin over |carry drift|*sqrt(dt) for a lattice IV bracket's lower end."""

IV_LATTICE_MAX_JUMP: float = 0.25
"""CONVENTIONS.md §4.2: largest per-step log-jump sigma*sqrt(dt) the IV solver evaluates on a lattice."""

IV_TOLERANCE_MULTIPLIER_ANALYTIC: int = 10
"""CONVENTIONS.md §4: Analytic engine residual tolerance multiplier; tight because closed-form has no discretisation noise."""

IV_TOLERANCE_MULTIPLIER_TREE: int = 50
"""CONVENTIONS.md §4: Lattice IV residual tolerance multiplier; relaxed because the lattice price is only piecewise-smooth in vol."""

IV_HIGH_VOL_WARNING_THRESHOLD: float = 2.0
"""CONVENTIONS.md §4: 200% IV warning threshold for data quality."""

IV_LOW_VEGA_WARNING_THRESHOLD: float = 0.01
"""Vega (per 1 vol-point) at the solved IV below which the inversion is flagged
as ill-conditioned: dIV/dPrice = 1/vega, so below this threshold ~0.01 of
price noise maps to more than 1 vol-point of IV error (deep-ITM/OTM regime)."""

IV_LATTICE_BOUND_SLACK: float = 0.05
"""How far below its European floor an American target may sit, as a fraction of spot over steps, and still be
taken as a price at the floor.  The lattice sits that far below the floor when the option's time value is smaller
than its discretisation error."""

IV_REPRICE_RELATIVE_TOLERANCE: float = 0.001
"""CONVENTIONS.md §4: Relative tolerance (0.1% of target price) for IV reprice verification."""

VOL_BUMP_CAP_FACTOR: float = 0.5
"""CONVENTIONS.md §4: Cap at 50% of current vol ensures the down-bumped vol is always positive."""

AMERICAN_EUROPEAN_EQUIVALENCE_ABS_TOL: float = 1e-8
"""Absolute tolerance for q+b (calls) and r (puts) when deciding American→European reroute."""

IV_SOLVER_DEFAULT_ACCURACY: float = 1e-4
"""Default Brent solver accuracy for IV root finding; tighter than QuantLib's own default to minimise reprice residual."""

IV_SOLVER_MAX_ITERATIONS: int = 1000
"""Maximum Brent iterations; sufficient for all practical BSM IV searches."""

LATTICE_STEP_SEARCH: int = 64
"""Step counts searched above the requested one when QuantLib's time grid stops short of the maturity
(``american._grid_steps``).  The largest offset the API domain needs is 18 (checked over every step count
10..5000 for expiries to 100 years), so 62 leaves a wide margin."""

GAMMA_STENCIL_TICKS: int = 2
"""Half-width of the American gamma stencil, in tree half-steps (one half-step = sigma * sqrt(dt) of log-spot).
The two side lattices then have the base lattice's nodes, so its node-alignment error cancels in the second
difference; an odd count would not.  Must be even."""

CROSS_GREEKS_GRID: tuple[int, int, int] = (800, 400, 30)
"""Finite-difference grid for American vanna and volga: time steps, spot steps, damping steps."""

CROSS_GREEKS_VOL_BUMP: float = 0.005
"""Vol half-width of the American vanna stencil, in vol (0.5 vol-point); volga uses twice that.  Vanna is a
first difference of the solver's delta and is truncation-limited; volga is a second difference of its prices
and noise-limited."""
