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
- **Range**: between 0 and 1 for calls, between −1 and 0 for puts (without dividend or borrow carry).
- **P&L attribution**: `delta_pnl = delta × ΔS`, where `ΔS = S_t − S_{t−1}` in price units.
- **No scaling applied.**

### 2.2 Gamma
- **Unit**: per price unit, ∂²V/∂S².
- **P&L attribution**: `gamma_pnl = 0.5 × gamma × (ΔS)²`.
- **No scaling applied.**
- **European**: closed form.
- **American lattice**: the uneven-spacing second difference of three lattices that share
  their nodes — the base lattice and two centred `GAMMA_STENCIL_TICKS` half-steps (one
  node spacing) either side of the spot. The count is even, so those two spots are nodes
  of the base tree and the lattice's node-alignment error is the same in all three prices,
  where it cancels. `bump_spot_rel` is accepted and not used. Measured at 500 steps:
  within 0.09 % / 0.39 % / 0.61 % (median / p90 / max) of a finite-difference reference.

### 2.3 Vega
- **Raw pricer output**: ∂V/∂σ, where σ is expressed as a decimal (e.g. 0.20 for 20% vol). The raw value therefore represents the price change per 1.00 unit of decimal vol, i.e. per 100 vol-points.
- **Reported unit (market convention)**: per 1 vol-point (1% absolute). Achieved by **dividing the raw value by 100** before storing in `GreeksOutput.vega`.
- **P&L attribution**: `vega_pnl = vega × Δσ_points`, where `Δσ_points = (σ_t − σ_{t−1}) × 100`. The factor of 100 in `Δσ_points` cancels the division-by-100 in `vega`, recovering the correct dollar PnL.
- **Summary**: `vega` as stored = (∂V/∂σ) / 100. `vega_pnl = vega × Δσ_points`.

### 2.4 Theta
- **Unit**: price change per **1 calendar day** (ACT/365 Fixed), forward-looking.
- **Computation**: `theta = V(t − 1/365 years, all else equal) − V(today)`. This is a revalue-based estimate, not a continuous-time derivative. The shortened expiry is computed by subtracting exactly 1 calendar day from the rolled expiry date used for the base valuation.
- **How the two values are taken.** In closed form, by repricing. On the American lattice the two maturities are priced on separate trees whose nodes sit differently around the strike, so their price difference carries an error of about 1e-3 per unit; instead theta is the mean of the engine's own instantaneous theta (`theta()/365`) on the expiry lattice and on one maturing a day earlier, which reproduces the one-day reprice to about 0.5 % (p90). Within the lattice's resolution of the early-exercise boundary — time value below `4·S·σ²·Δt`, or either day's lattice pricing at the exercise value — the one-day difference of the lattice prices is used instead. An in-the-money option that the lattice prices at its exercise value is exercised now and at any later date: it has no time value, curvature, rate or volatility sensitivity left, so theta, charm, gamma, vega and rho are reported as 0 and delta as ±1.
- **Sign**: A long option loses value as time passes → theta < 0. This is the P&L sign: theta directly represents how much money is made/lost per calendar day.
- **P&L attribution**: `theta_pnl = theta × calendar_days_elapsed`, where `calendar_days_elapsed` is the count of calendar days in `[valuation_date_{t−1}, valuation_date_t)`, with a minimum of 1 (intraday repricing still charges one full calendar day of decay).
- **Weekend/holiday behaviour**: Weekends and holidays incur theta decay. A Friday-to-Monday hold attributes ~3 calendar days of theta decay (`theta × 3`). This matches Bloomberg, broker risk screens, and FRTB PnL Explain conventions.
- **Worked example**: a long call with `theta = -0.05` loses approximately $0.05 per calendar day, so a Friday-to-Monday hold attributes ~$0.15 of theta decay.

### 2.5 Rho
- **Raw pricer output**: ∂V/∂r, where r is a decimal. Raw value represents price change per 1.00 unit of decimal rate, i.e. per 100 rate-points.
- **Reported unit**: per 1 rate-point (1% absolute). Achieved by **dividing raw value by 100**.
- **P&L attribution**: `rho_pnl = rho × Δr_points`, where `Δr_points = (r_t − r_{t−1}) × 100`.

### 2.6 Charm (delta decay)
- **Unit**: change in delta per **1 calendar day** (ACT/365 Fixed), forward-looking.
- **Computation**: `charm = delta(t − 1/365 years) − delta(today)`. On the American lattice both deltas are the engine's own, from the first step of each of the two lattices.
- **Sign**: For a long ATM or ITM call approaching expiry, delta drifts toward 1 (in-the-money convergence) or toward 0 (OTM), so charm can be positive or negative depending on moneyness.
- Charm is **not currently used in P&L attribution** in `pricing_service.py`. It is an output-only Greek. This is correct; charm enters PnL at third order and is excluded by design.

### 2.7 Vanna
- **Unit**: ∂²V / (∂S × ∂σ), expressed per $1 absolute spot move per 1 vol-point.
- **Computation, European** (and an American whose early-exercise right is worthless — a call with `q + b = 0` and `r ≥ 0`, a put with `r = 0` — which the service prices on the same closed form): `−e^{−qT}·φ(d1)·d2 / σ`, divided by 100 for the vol-point unit.
- **Computation, American with an early-exercise premium**: QuantLib's finite-difference solver on a fixed grid (`CROSS_GREEKS_GRID`), which has no lattice nodes whose alignment could leak into a second difference. Vanna is the change in the solver's own delta across a vol bump of ±`CROSS_GREEKS_VOL_BUMP`. It does not depend on `steps` or on any bump parameter. Measured at the default: within 0.12 % / 0.50 % (median / p90) of a finer grid.
- **Sign**: For a call option, vanna = ∂delta/∂σ > 0 when the option is OTM (higher vol increases delta of an OTM call). For an ITM call, vanna < 0.
- **P&L attribution**: `vanna_pnl = vanna × ΔS × Δσ_points`, where `ΔS = S_t − S_{t−1}` (dollars) and `Δσ_points = (σ_t − σ_{t−1}) × 100`. Note the unit consistency: vanna is per $1 spot per 1 vol-point.

### 2.8 Volga (Vomma)
- **Unit**: ∂²V/∂σ², per (1 vol-point)².
- **Computation, European**: the closed form `vega·d1·d2 / σ` (vega here per unit vol), divided by 100 for the vol-point unit. **American**: the second difference of the solver's prices across ±`2 × CROSS_GREEKS_VOL_BUMP`, wide enough to keep the solver's own price noise out.
- **Sign**: volga is `vega·d1·d2/σ`. It is positive where d1 and d2 have the same sign — deep in either wing — and negative in the band around the forward between d1 = 0 and d2 = 0. It is therefore **not** non-negative for every vanilla option.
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
| `DEFAULT_STEPS` | `500` | Lattice steps used by every endpoint, as given — widened by 2–18 when QuantLib's time grid would stop short of the maturity (§4.1). See §4.1 | No |
| `MAX_STEPS` | `5000` | Largest step count a request may carry. Beyond it a lattice call costs seconds and the American Greeks are better read from finer inputs, not finer trees | No |
| `DEFAULT_BUMP_SPOT_REL` | `0.01` (1%) | Relative spot bump. **Accepted and no longer used**: delta, gamma, theta and charm do not depend on a spot bump (§2.2, §2.4). To be withdrawn at the next major version | No |
| `DEFAULT_BUMP_VOL_ABS` | `0.005` (0.5 vol-point) | Absolute vol bump for the American vega (per 1 vol-point output). The two lattices realign their nodes as σ changes; the wider bump averages that out (vega error p90 3.5 % → 1.4 %) | No |
| `DEFAULT_BUMP_RATE_ABS` | `0.001` (0.1 rate-point) | Absolute rate bump for the American rho; consistent with central bank policy step granularity | No |
| `DEFAULT_BORROW_COST` | `0.0` (0%) | Default stock borrow cost; zero means no borrow cost, preserving backward compatibility. Callers pricing hard-to-borrow names should pass the annualized borrow rate (e.g. `0.05` for 5% p.a.). | No |
| `SPOT_DIVERGENCE_THRESHOLD` | `0.05` (5%) | Portfolio aggregate Greeks are a coarse approximation when legs have spot prices diverging by more than 5%; warning only | No |
| `IV_SOLVER_VOL_LO` | `1e-6` | Effective-zero lower vol bound for IV solver; avoids log(0) in BSM | No |
| `IV_SOLVER_VOL_HI` | `5.0` (500%) | Upper vol bound; caps solver search space to financially plausible range | No |
| `IV_SOLVER_VOL_LO_RETRY` | `1e-8` | Extended lower bound for root-not-bracketed retry | No |
| `IV_SOLVER_VOL_HI_RETRY` | `10.0` (1000%) | Extended upper bound for retry; catches extreme distressed situations | No |
| `IV_LATTICE_MIN_VOL_MARGIN` | `1.05` | Margin over `|r − q − b|·√(dt)` for the lower end of a lattice IV bracket; CRR is undefined ("negative probability") at or below that edge. See §4.2 | No |
| `IV_LATTICE_MAX_JUMP` | `0.25` | Largest per-step log-jump `σ·√(dt)` the IV solver evaluates on a lattice. Past ~0.15 the lattice's own error grows quickly and its price eventually stops rising in σ. See §4.2 | No |
| `IV_LATTICE_BOUND_SLACK` | `0.05` | How far below its European floor an American target may sit, as a fraction of spot over steps, and still be passed to the lattice solver: `/greeks` prices an option whose time value is smaller than its discretisation error that far below the floor | No |
| `IV_TOLERANCE_MULTIPLIER_ANALYTIC` | `10` | Multiplier on `accuracy` for reprice tolerance; tight because closed-form has no discretisation noise | No |
| `IV_TOLERANCE_MULTIPLIER_TREE` | `50` | Multiplier for the lattice reprice check; relaxed because the lattice price is only piecewise-smooth in σ, so Brent can stop further from its root | No |
| `IV_HIGH_VOL_WARNING_THRESHOLD` | `2.0` (200%) | Log warning above this IV; indicates likely data-quality issue | No |
| `IV_LOW_VEGA_WARNING_THRESHOLD` | `0.01` (per 1 vol-point) | Log warning when vega at the solved IV is below this; the inversion is ill-conditioned (≈0.01 of price noise ⇒ >1 vol-point of IV error) | No |
| `IV_REPRICE_RELATIVE_TOLERANCE` | `0.001` (0.1%) | Relative tolerance floor for IV reprice check on high-nominal underlyings | No |
| `VOL_BUMP_CAP_FACTOR` | `0.5` (50%) | Cap vol bump at 50% of current vol to ensure `v − h_v > 0` always holds | No |
| `AMERICAN_EUROPEAN_EQUIVALENCE_ABS_TOL` | `1e-8` | Absolute tolerance for the American→European reroute: calls reroute when `q+b ≤ tol` **and** `r ≥ -tol` (Merton); puts reroute when `r ≤ tol` **and** `q+b ≥ -tol`. Both legs are required — with `r < 0` a call's strike liability accretes and early exercise is optimal | No |
| `IV_SOLVER_DEFAULT_ACCURACY` | `1e-4` | Default Brent solver accuracy for IV root finding; tighter than QuantLib's own default to minimise reprice residual | No |
| `IV_SOLVER_MAX_ITERATIONS` | `1000` | Maximum Brent iterations; sufficient for all practical BSM IV searches | No |
| `LATTICE_STEP_SEARCH` | `64` | Step counts searched above the requested one when QuantLib's time grid stops short of the maturity (§4.1). The largest offset the API domain needs is 18 | No |
| `GAMMA_STENCIL_TICKS` | `2` | Half-width of the American gamma stencil, in tree half-steps (one half-step = `σ·√Δt` of log-spot). Must be even so the side lattices share the base lattice's nodes. See §2.2 | No |
| `CROSS_GREEKS_GRID` | `(800, 400, 30)` | Finite-difference grid for American vanna and volga: time steps, spot steps, damping steps. See §2.7 | No |
| `CROSS_GREEKS_VOL_BUMP` | `0.005` | Vol half-width of the American vanna stencil; volga uses twice that. See §2.7, §2.8 | No |
| `MIN_RECOMMENDED_STEPS` | `100` | Below this absolute step count a warning is logged (accuracy degrades regardless of maturity). See §4.1 | No |
| `INSUFFICIENT_STEPS_WARNING_THRESHOLD` | `50.0` | Min recommended steps per year; below this a warning is logged | No |

## 4.1 Numerical Methods

### Step count (American options)

`steps` is the lattice step count actually built — one parameter with one meaning on
every endpoint (`/greeks`, `/portfolio/greeks`, `/impliedvol`, `/pnl_attribution`), with a
flat default of `DEFAULT_STEPS = 500`.  An explicit value is used as given, so a
`/greeks` price and an `/impliedvol` solve always share a lattice.

A warning is logged once per `(t, v, steps)` when the count is likely too low: below
`MIN_RECOMMENDED_STEPS` (100) steps, or fewer than `INSUFFICIENT_STEPS_WARNING_THRESHOLD`
(50) steps per year of maturity — which the default reaches beyond 10 years. The warning
names the step count to use.

**Guard against a short time grid.** QuantLib lays out `steps` intervals of `t / steps`. When
that division rounds down, the last node falls just short of the maturity and the American
engine, whose exercise test at maturity has no tolerance, prices the option one step short —
below the European value, by up to 0.6 %. This affects 4.5 % of (step count, expiry) pairs
over the API domain, among them 15 of 730 expiry days at 500 steps. The service therefore
builds the first count at or above the requested one, of the same parity, whose grid reaches
the maturity (`LATTICE_STEP_SEARCH`; the widest gap over the domain is 18 steps). The same
count is used by `/greeks`, `/impliedvol` and the gamma stencil, and the parity is kept
because it fixes where the spot sits between the nodes.

Measured at the 500-step default (ATM American put, r = 5 %, q = 0 %, σ = 25 %): ≈11 ms per
leg with full Greeks (≈110 ms at 2000 steps), against a finite-difference reference: price
within 2.1e-2 of spot 100 at worst (median 4.3e-4), delta 0.012 % / 0.25 % (median / max),
gamma 0.09 % / 0.61 %, theta 0.17 % / 7.6 %, charm 0.97 % / 18.6 %. The remaining tails sit
on the early-exercise boundary and on week-long options; see `docs/numerical_analysis.md`.

### American delta, theta and charm from the lattice itself

Delta is QuantLib's own: the difference of the first step's two nodes, so it carries none of
the alignment error of a separately re-centred tree. Theta and charm are the one-calendar-day
change of §2.4, taken as the mean of the engine's instantaneous theta on the expiry lattice
and on one maturing a day earlier, and as the difference of the two lattices' deltas. This
replaces the Richardson extrapolation of a revalue over two step counts that 3.5.0 used:
at a fifth of the cost it is more accurate (theta p90 13 % → 0.5 %) and does not depend on
step parity. Near the early-exercise boundary, where the engine's three-node gamma straddles
the exercise kink, theta and charm fall back to the one-day difference of the lattice values.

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

**A price at the American floor.**  `/greeks` prices a lattice-solved American whose early-exercise
premium is zero at its no-arbitrage floor minus the lattice's own error.  `/impliedvol` accepts such
a price: up to `IV_LATTICE_BOUND_SLACK × S / steps` (plus the CRR drift term `(r − q − b)²·T²/2`) below
the floor it is passed to the solver, which answers if the lattice can reproduce it and otherwise
refuses with the no-arbitrage message.  The answer carries almost no volatility information; `vega_at_iv`
near 0 says so.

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

All quantities are **per unit** (no position size or qty applied at this layer). Position sizing (multiplication by `leg.qty`) is applied only in `run_portfolio`, not in `run_pnl_attribution`; the PnL endpoint's `qty` is echoed and nothing more.

Which date's Greeks are used: delta, gamma and theta always come from t−1. With the default `method=backward`, so do vega, rho, vanna and volga; with `method=average` those four are the mean of their values at t−1 and t.

> **Borrow cost**: The borrow cost `b` reduces the effective cost-of-carry to `r − q − b`. It is implemented in QuantLib by passing `q + b` as the dividend yield to `BlackScholesMertonProcess`. A non-zero `b` lowers call prices and raises put prices relative to `b = 0`, holding all else equal.

Signs: a long call position gains value when S rises (delta_pnl > 0), when σ rises (vega_pnl > 0), and loses value as time passes (theta_pnl < 0). All signs above are for a long position; callers scale by signed quantity.
