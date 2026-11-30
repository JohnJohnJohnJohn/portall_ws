# CONVENTIONS.md — deskpricer Financial Conventions

This file is the single source of truth for every financial unit,
sign convention, scaling factor, named constant, and P&L attribution
formula used in the deskpricer codebase. Every other file defers to
this document. In case of conflict, this file wins.

***

## 1. Time Convention

| Symbol | Definition |
|--------|-----------|
| `t` | Time to expiry expressed as an ACT/365 year fraction. `t = (expiry_date − today).days / 365`. |
| Calendar days | `t × 365`, rounded to the nearest integer, floored at 1. |
| `MIN_T_YEARS` | `1/365 ≈ 0.002740`. The minimum value of `t` accepted by the pricing engine. Any input `t < MIN_T_YEARS` is silently floored to `MIN_T_YEARS` before being passed to QuantLib. This prevents a numerical singularity in the BSM formula as `t → 0`. The floor is financially acceptable because callers are expected to supply live intraday market data (spot and IV) that already embeds intraday decay; the floor does not introduce meaningful pricing error for any practical 0-DTE workflow. |

***

## 2. Greek Units

### 2.1 Delta
- **Unit**: dimensionless, ∂V/∂S.
- **Range**:  for calls, [−1, 0] for puts (without dividend carry).
- **P&L attribution**: `delta_pnl = delta × ΔS`, where `ΔS = S_t − S_{t−1}` in price units.
- **No scaling applied.**

### 2.2 Gamma
- **Unit**: per price unit, ∂²V/∂S².
- **P&L attribution**: `gamma_pnl = 0.5 × gamma × (ΔS)²`.
- **No scaling applied.**
- **Sub-tick widening (American binomial only)**: when the default spot bump
  `h_s = bump_spot_rel × S` is smaller than 3 CRR lattice ticks, the three
  reprices used in the second-difference formula can collapse to noise.  The
  engine widens the gamma bump to `max(h_s, GAMMA_MIN_TICKS × crr_tick)` and,
  if the result still looks like noise, falls back to an even wider bump.
  This catches the high-vol / low-step-count collapse that previously returned
  gamma values off by 36×.

### 2.3 Vega
- **Raw QuantLib output**: ∂V/∂σ, where σ is expressed as a decimal (e.g. 0.20 for 20% vol). The raw value therefore represents the price change per 1.00 unit of decimal vol, i.e. per 100 vol-points.
- **Reported unit (market convention)**: per 1 vol-point (1% absolute). Achieved by **dividing the raw value by 100** before storing in `GreeksOutput.vega`.
- **P&L attribution**: `vega_pnl = vega × Δσ_points`, where `Δσ_points = (σ_t − σ_{t−1}) × 100`. The factor of 100 in `Δσ_points` cancels the division-by-100 in `vega`, recovering the correct dollar PnL.
- **Summary**: `vega` as stored = (∂V/∂σ) / 100. `vega_pnl = vega × Δσ_points`.

### 2.4 Theta
- **Unit**: price change per **1 calendar day** (ACT/365 Fixed), forward-looking.
- **Computation**: `theta = V(t − 1/365 years, all else equal) − V(today)`. This is a revalue-based (bump-and-revalue) estimate, not a continuous-time derivative. The shortened expiry is computed by subtracting exactly 1 calendar day from the rolled expiry date used for the base valuation.
- **Sign**: A long option loses value as time passes → theta < 0. This is the P&L sign: theta directly represents how much money is made/lost per calendar day.
- **P&L attribution**: `theta_pnl = theta × calendar_days_elapsed`, where `calendar_days_elapsed` is the count of calendar days in `[valuation_date_{t−1}, valuation_date_t)`, with a minimum of 1 (intraday repricing still charges one full calendar day of decay).
- **Weekend/holiday behaviour**: Weekends and holidays incur theta decay. A Friday-to-Monday hold attributes ~3 calendar days of theta decay (`theta × 3`). This matches Bloomberg, broker risk screens, and FRTB PnL Explain conventions.
- **Worked example**: a long call with `theta = -0.05` loses approximately $0.05 per calendar day, so a Friday-to-Monday hold attributes ~$0.15 of theta decay.

### 2.5 Rho
- **Raw QuantLib output**: ∂V/∂r, where r is a decimal. Raw value represents price change per 1.00 unit of decimal rate, i.e. per 100 rate-points.
- **Reported unit**: per 1 rate-point (1% absolute). Achieved by **dividing raw value by 100**.
- **P&L attribution**: `rho_pnl = rho × Δr_points`, where `Δr_points = (r_t − r_{t−1}) × 100`.

### 2.6 Charm (delta decay)
- **Unit**: change in delta per **1 calendar day** (ACT/365 Fixed), forward-looking.
- **Computation**: `charm = delta(t − 1/365 years) − delta(today)`.
- **Sign**: For a long ATM or ITM call approaching expiry, delta drifts toward 1 (in-the-money convergence) or toward 0 (OTM), so charm can be positive or negative depending on moneyness.
- Charm is **not currently used in P&L attribution** in `pricing_service.py`. It is an output-only Greek. This is correct; charm enters PnL at third order and is excluded by design.

### 2.7 Vanna
- **Unit**: ∂²V / (∂S × ∂σ), expressed per $1 absolute spot move per 1 vol-point.
- **Computation**: 4-point central cross-difference. `ds = S × bump_spot_rel` (a dollar amount). `dv_points = effective_bump_vol × 100`. The cross-difference formula is:
  `vanna = [V(S+ds, σ+dv) − V(S+ds, σ−dv) − V(S−ds, σ+dv) + V(S−ds, σ−dv)] / (4 × ds × dv_points)`
- **Sign**: For a call option, vanna = ∂delta/∂σ > 0 when the option is OTM (higher vol increases delta of an OTM call). For an ITM call, vanna < 0.
- **P&L attribution**: `vanna_pnl = vanna × ΔS × Δσ_points`, where `ΔS = S_t − S_{t−1}` (dollars) and `Δσ_points = (σ_t − σ_{t−1}) × 100`. Note the unit consistency: vanna is per $1 spot per 1 vol-point.

### 2.8 Volga (Vomma)
- **Unit**: ∂²V/∂σ², per (1 vol-point)².
- **Computation**: central second difference: `volga = [V(S, σ+dv) − 2V(S, σ) + V(S, σ−dv)] / (dv_points²)`.
- **Sign**: volga ≥ 0 for any vanilla option (option price is convex in vol).
- **P&L attribution**: `volga_pnl = 0.5 × volga × (Δσ_points)²`.

***

## 3. Sign Convention Summary

| Greek | Sign for long option |
|-------|----------------------|
| theta | **negative** (P&L loss as time passes) |
| charm | forward-difference sign preserved |
| All other Greeks | unaffected |

***

## 4. Named Constants

| Constant | Value | Financial Principle | Calendar-Aware? |
|----------|-------|---------------------|-----------------|
| `MIN_T_YEARS` | `1/365 ≈ 0.002740` | Floor to 1 calendar day to prevent BSM singularity | No |
| `MAX_EXPIRY_T_DISCREPANCY` | `0.20` (20%) | Warning threshold for rounding error in `expiry_from_t` | No |
| `DEFAULT_STEPS` | `500` | Lattice steps used by every endpoint, as given. See §4.1 | No |
| `DEFAULT_BUMP_SPOT_REL` | `0.01` (1%) | Relative spot bump for FD Greeks; large enough to clear noise, small enough for linearity | No |
| `DEFAULT_BUMP_VOL_ABS` | `0.001` (0.1 vol-point) | Absolute vol bump; consistent with 0.1 vol-point market quoting granularity | No |
| `DEFAULT_BUMP_RATE_ABS` | `0.001` (0.1 rate-point) | Absolute rate bump; consistent with central bank policy step granularity | No |
| `DEFAULT_BORROW_COST` | `0.0` (0%) | Default stock borrow cost; zero means no borrow cost, preserving backward compatibility. Callers pricing hard-to-borrow names should pass the annualized borrow rate (e.g. `0.05` for 5% p.a.). | No |
| `SPOT_DIVERGENCE_THRESHOLD` | `0.05` (5%) | Portfolio aggregate Greeks are a coarse approximation when legs have spot prices diverging by more than 5%; warning only | No |
| `IV_SOLVER_VOL_LO` | `1e-6` | Effective-zero lower vol bound for IV solver; avoids log(0) in BSM | No |
| `IV_SOLVER_VOL_HI` | `5.0` (500%) | Upper vol bound; caps solver search space to financially plausible range | No |
| `IV_SOLVER_VOL_LO_RETRY` | `1e-8` | Extended lower bound for root-not-bracketed retry | No |
| `IV_SOLVER_VOL_HI_RETRY` | `10.0` (1000%) | Extended upper bound for retry; catches extreme distressed situations | No |
| `IV_LATTICE_MIN_VOL_MARGIN` | `1.05` | Margin over `|r − q − b|·√(dt)` for the lower end of a lattice IV bracket; CRR is undefined ("negative probability") at or below that edge. See §4.2 | No |
| `IV_LATTICE_MAX_JUMP` | `0.25` | Largest per-step log-jump `σ·√(dt)` the IV solver evaluates on a lattice. Past ~0.15 the lattice's own error grows quickly and its price eventually stops rising in σ. See §4.2 | No |
| `IV_TOLERANCE_MULTIPLIER_ANALYTIC` | `10` | Multiplier on `accuracy` for reprice tolerance; tight because closed-form has no discretisation noise | No |
| `IV_TOLERANCE_MULTIPLIER_TREE` | `50` | Multiplier for the lattice reprice check; relaxed because the lattice price is only piecewise-smooth in σ, so Brent can stop further from its root | No |
| `IV_HIGH_VOL_WARNING_THRESHOLD` | `2.0` (200%) | Log warning above this IV; indicates likely data-quality issue | No |
| `IV_LOW_VEGA_WARNING_THRESHOLD` | `0.01` (per 1 vol-point) | Log warning when vega at the solved IV is below this; the inversion is ill-conditioned (≈0.01 of price noise ⇒ >1 vol-point of IV error) | No |
| `AMERICAN_CROSS_GREEKS_MIN_STEPS` | `2000` | Below this step count, American cross-greeks (esp. volga) are lattice-noise dominated; a warning is logged | No |
| `IV_REPRICE_RELATIVE_TOLERANCE` | `0.001` (0.1%) | Relative tolerance floor for IV reprice check on high-nominal underlyings | No |
| `VOL_BUMP_CAP_FACTOR` | `0.5` (50%) | Cap vol bump at 50% of current vol to ensure `v − h_v > 0` always holds | No |
| `AMERICAN_EUROPEAN_EQUIVALENCE_ABS_TOL` | `1e-8` | Absolute tolerance for the American→European reroute: calls reroute when `q+b ≤ tol` **and** `r ≥ -tol` (Merton); puts reroute when `r ≤ tol` **and** `q+b ≥ -tol`. Both legs are required — with `r < 0` a call's strike liability accretes and early exercise is optimal | No |
| `IV_SOLVER_DEFAULT_ACCURACY` | `1e-4` | Default Brent solver accuracy for IV root finding; tighter than QuantLib's own default to minimise reprice residual | No |
| `IV_SOLVER_MAX_ITERATIONS` | `1000` | Maximum Brent iterations; sufficient for all practical BSM IV searches | No |
| `GAMMA_MIN_TICKS` | `3` | Number of CRR/JR lattice ticks the gamma bump spans when widened. See §4.1 for details | No |
| `GAMMA_NOISE_FLOOR` | `1e-4` | Gamma values below this threshold are treated as numerical noise by the runtime collapse detector | No |
| `RICHARDSON_MAX_STEPS` | `5000` | Upper bound on the 2N-step Richardson extrapolation for theta/charm. See §4.1 | No |
| `MIN_RECOMMENDED_STEPS` | `100` | Below this absolute step count a warning is logged (gamma/theta accuracy degrades regardless of maturity). See §4.1 | No |
| `INSUFFICIENT_STEPS_WARNING_THRESHOLD` | `50.0` | Min recommended steps per year; below this a warning is logged | No |

## 4.1 Numerical Methods

### Step count (American options)

`steps` is the lattice step count actually built — one parameter with one meaning on
every endpoint (`/greeks`, `/portfolio/greeks`, `/impliedvol`, `/pnl_attribution`), with a
flat default of `DEFAULT_STEPS = 500`.  An explicit value is used as given, so a
`/greeks` price and an `/impliedvol` solve always share a lattice.

A warning is logged once per `(t, v, steps)` when the count is likely too low: below
`MIN_RECOMMENDED_STEPS` (100) steps, or fewer than `INSUFFICIENT_STEPS_WARNING_THRESHOLD`
(50) steps per year of maturity — which the default reaches beyond 10 years.

Measured at the 500-step default (ATM American put, r = 5 %, q = 1 %): ≈55 ms per leg with
full Greeks, flat across maturities.  Price error against a converged reference: ≤ 4.3e-4
at 7–30 days, ≤ 1.2e-3 at 90 days, ≤ 1.5e-3 at 1 year.

### Gamma sub-tick widening

At high volatilities or low step counts, the default spot bump `h_s = 0.01 × S`
can be smaller than one CRR lattice tick, causing the second-difference gamma to
collapse to noise.  The engine computes gamma at the wider bump
`h_s_gamma = max(h_s, GAMMA_MIN_TICKS × crr_tick)` and, if the result is still
below `GAMMA_NOISE_FLOOR`, falls back to an even wider bump.  This is fully
automatic and only adds NPV cost when the fine bump is in the suspect zone.

### Richardson extrapolation (American theta/charm)

American theta and charm are computed by shortening time-to-expiry by 1 calendar
day and revaluing.  To cancel the leading O(1/N) binomial discretisation error,
the engine computes both at steps N and 2N and applies Richardson extrapolation:

```
theta_richardson = 2 × theta(2N) - theta(N)
charm_richardson = 2 × charm(2N) - charm(N)
```

This is automatically applied when 2N stays within `RICHARDSON_MAX_STEPS` (5000).
At 500 steps the effective accuracy is comparable to a raw 2000-step tree.

## 4.2 Implied Volatility Solve

`/impliedvol` inverts the same model that prices the option:

- **Europeans and rerouted Americans** — QuantLib's `VanillaOption.impliedVolatility()`,
  whose built-in engine for European exercise is the analytic one.
- **Other Americans** — DeskPricer's own Brent search over the requested `binomial_crr` /
  `binomial_jr` engine.  QuantLib's `impliedVolatility()` is *not* used here: for American
  exercise it silently substitutes a default-grid finite-difference engine and ignores the
  engine set on the option, so `engine` / `steps` would have no effect on the result.

`steps` is the same parameter as on `/greeks` (§4.1): the lattice actually built, 500 by
default — so a `/greeks` price inverted with the same `steps` recovers the input vol.  A
solve costs about 15 tree builds: ≈12 ms at 500 steps, ≈45 ms at 1000, ≈0.2 s at 2000,
≈1.2 s at 5000.  `npv_at_iv` is repriced on the very lattice that was inverted, so it is a
true residual.

**Lattice window.**  A binomial tree is defined only on an interval of volatility, and is only
trustworthy in part of it.  Both are governed by the per-step log-jump `σ·√(dt)`, `dt = T/steps`:

| region | behaviour | solver response |
|---|---|---|
| σ below ≈ `|r − q − b|·√(dt)` | CRR throws "negative probability" | lower bracket = `IV_LATTICE_MIN_VOL_MARGIN × |r − q − b|·√(dt)` |
| per-step jump up to ≈ 0.15 | lattice error ≲ 0.1 % of price | — |
| per-step jump 0.15 … `IV_LATTICE_MAX_JUMP` (0.25) | error grows to ≈ 1–4 % where early exercise is active | solved, with that accuracy |
| per-step jump above `IV_LATTICE_MAX_JUMP` | error of several %; the price can even fall as σ rises | bracket capped; a price needing higher vol is refused with the window in the message |

At 500 steps the cap is ≈ 560 %/√T — 250 % at 5 years, 102 % at 30 — and widens with √steps.
Two boundary cases solve to the lattice's minimum vol rather than erroring: an American priced
exactly at its early-exercise value (any vol up to the exercise threshold gives that price), and
a near-zero price on an OTM option.

**`vega_at_iv`.**  Every `/impliedvol` response reports the option's vega at the solved vol, per
1 vol-point.  It is the conditioning measure: IV error ≈ (price error) / `vega_at_iv`, so a
value below `IV_LOW_VEGA_WARNING_THRESHOLD` (0.01) means one cent of price noise moves the IV by
more than a vol-point.  Exact for the closed form.  For tree-priced Americans it is the lattice's
own vega (central difference, `DEFAULT_BUMP_VOL_ABS` bump, forward difference where the down-bump
falls below the lattice minimum) — a BSM estimate would report ~0.07 for an option sitting at its
exercise value, whose true vega is 0.  The same number drives the `ill-conditioned` log warning.

**European fallback (`european_fallback`, default false).**  An American price below its
immediate-exercise value is an arbitrage and is rejected (400).  If that price is valid for a
*European* option — the usual cause is a settlement print taken against a stale spot — the caller
may set `european_fallback=true`: the price is then solved as a European (closed form) and the
response is labelled `meta.fallback=european`; `inputs.european_fallback` echoes the request.
The label appears only when the fallback actually fired; a price valid for the American solves
normally, and a price below even the European floor is still rejected.

***

## 5. P&L Attribution Formula

The full first- and second-order Taylor expansion used in `run_pnl_attribution`:

```
ΔV_explained
  = delta        × ΔS                           [first-order spot]
  + 0.5 × gamma  × (ΔS)²                        [second-order spot]
  + vega         × Δσ_points                    [first-order vol; vega already per vol-point]
  + theta        × calendar_days_elapsed        [time decay; calendar days as described in §2.4]
  + rho          × Δr_points                    [first-order rate; rho already per rate-point]
  + vanna        × ΔS × Δσ_points                [cross spot-vol; ΔS = S_t − S_{t−1} in dollars]
  + 0.5 × volga  × (Δσ_points)²                [second-order vol]

ΔV_actual  = V(S_t, σ_t, t_t, r_t, q_t, b_t) − V(S_{t−1}, σ_{t−1}, t_{t−1}, r_{t−1}, q_{t−1}, b_{t−1})

residual   = ΔV_actual − ΔV_explained
```

All quantities are **per unit** (no position size or qty applied at this layer). Position sizing (multiplication by `leg.qty`) is applied only in `run_portfolio`, not in `run_pnl_attribution`.

> **Borrow cost**: The borrow cost `b` reduces the effective cost-of-carry to `r − q − b`. It is implemented in QuantLib by passing `q + b` as the dividend yield to `BlackScholesMertonProcess`. A non-zero `b` lowers call prices and raises put prices relative to `b = 0`, holding all else equal.

Signs: a long call position gains value when S rises (delta_pnl > 0), when σ rises (vega_pnl > 0), and loses value as time passes (theta_pnl < 0). All signs above are for a long position; callers scale by signed quantity.
