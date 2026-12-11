# DeskPricer Numerics — Technical Report

| | |
|---|---|
| **Subject** | Numerical accuracy of the DeskPricer pricing engine: European and American prices, Greeks, implied volatility, cross-greeks and PnL attribution |
| **Code examined** | `portall_ws` at commit `707c9c2` (service version 3.5.0+unreleased) |
| **Environment** | Python 3.12.7, QuantLib 1.42.1, Windows. The large grids were run in-process; the reproduction script in Appendix A was run against a live server over HTTP. |
| **Prepared for** | In-house quantitative review: to verify the findings and take the analysis further |
| **Companion file** | [`numerical_analysis.md`](numerical_analysis.md) — the numerical state at 3.6.0: each problem below marked closed, with its before/after, or still open |
| **Status** | Sections 1–12 describe the code at `707c9c2` and are kept as written. The changes proposed in Section 10 were then implemented and released as **3.6.0**; **Section 13** reports the measured result, corrects three statements of this report, and replaces the open list of Section 12. |

**How to read this report.** Sections 1 and 2 are for every reader. Sections 4 to 8 hold the evidence behind each finding, and Section 9 discusses what the numbers mean in practice. Section 11 is a verification checklist with exact inputs and the numbers to expect; Appendix A is a self-contained script that reproduces the central findings in about a minute against a running service. Section 12 lists what this analysis did *not* settle. Section 13 is the outcome. Every figure is a measurement unless a sentence says it is derived.

---

## 1. Summary

### 1.1 What was examined

DeskPricer prices European options in closed form and American options on a binomial lattice. It was used exactly as a client uses it, and every output was compared with a reference that does not use a lattice. The American path was examined over 240 cases — puts and calls, strikes from 30 % out of the money to 30 % in the money, volatilities of 10 %, 25 % and 50 %, maturities from 7 days to 5 years — for all seven outputs (price, delta, gamma, vega, rho, theta, charm). The implied-volatility solver, vanna and volga, PnL attribution, calendar handling and very long maturities were examined with targeted experiments.

### 1.2 What is sound

- **European prices and Greeks are exact.** Prices agree with an independently written closed form to a relative difference of 1e-11. The carry convention is as documented (forward = S·e^{(r−q−b)T}), put-call parity holds to 6e-12, delta, gamma, vega and rho reproduce finite differences of the price to about 1e-6, and theta is exactly the one-day reprice.
- **American prices are accurate.** The worst error in 240 cases is 2.1 bp of spot; the median is 2e-4 to 7e-4 on a spot of 100.
- **The no-arbitrage structure holds.** No violations in 6 120 checks of bounds, monotonicity and convexity. Americans that are provably European are bit-identical to the European endpoint.
- **Implied volatility is accurate wherever the inversion is well posed.** The error is below 0.0025 vol-points for European prices with a vega of at least 1e-4 per vol-point, and below 0.04 vol-points for the American lattice measured against finite-difference prices. A solve takes about 20 ms.
- **Calendar handling is consistent.** Price, theta and charm do not depend on the business calendar, including for Monday and post-holiday expiries.
- **European vanna and volga are accurate at the median** (0.3 % and 0.01 %) but not in the tails: against the closed form their error reaches p90 8.7 % and 3.4 % and a maximum of about 190 %, on short-dated options. *Corrected in 3.6.0; see Section 13.4.*

### 1.3 What is not sound

| Finding | Headline measurement at the default of 500 steps | Evidence |
|---|---|---|
| **F0. QuantLib's American binomial engine drops the final step on some maturities** | About 2 % of expiry days at 500 steps (8 % at 100–400); American price up to 0.6 % too low; the source of every large theta, charm and PnL error | §6.1 |
| **F1. American theta is unreliable for most strikes** | Relative error median 0.9 %, p90 13 %, max 112 % (puts), with sign flips; 1–4 % of that is the estimator itself | §5, §6.1 |
| **F2. American gamma is biased** | Median 3.1 % (puts) and 5.0 % (calls), maximum 10.9 %; raising `steps` does not reduce it | §5, §6.2 |
| **F3. American charm is noise** | p90 578 % (puts) and 162 % (calls) | §5 |
| **F4. American vanna and volga cannot be read as Greeks** | Volga median 34 %, maximum 4 716 %; no better at 2000 steps, because the lattice's curvature in σ is biased at any step count | §6.5 |
| **F5. American delta is about ten times noisier than it needs to be** | Median 0.12 %, maximum 2.2 %, against 0.01 % and 0.40 % available from the same lattice | §6.3, §7 |
| **F6. `/impliedvol` can reject the service's own `/greeks` price** | 2 of 20 calls with zero early-exercise premium, shortfall 2.3e-7 | §8.1 |
| **F7. American one-day PnL attribution inherits F1 and F3** | Residual up to 3.4e-2 per unit on a pure time move | §8.2 |

F0 to F7 were all addressed in 3.6.0. Section 13 gives the measurement after the change next to each of these.

### 1.4 Two causes behind F0 to F5

The first cause is a defect in the library. QuantLib's American binomial engine drops the final time step whenever the step size `T/N` rounds down in floating point. The American *price* is then wrong by up to 0.6 %, on about 2 % of expiry days at 500 steps, and any output that differences two maturities (theta, charm, PnL) inherits the whole jump.

The second cause is structural. Each remaining American Greek is found by changing one input, building a new lattice, and taking a difference. The lattice's discretisation error is a ripple in the strike's position between the nodes, with period two ticks, and every reprice places the strike at a different point of that ripple. Unless a stencil is chosen to sample identical positions, the part of the error that fails to cancel is as large as the quantity being measured.

This points to a remedy in three parts: guard the step count against the defect, take from the lattice what it already knows (§7: delta, gamma and theta come from its first steps, with no differences between separately built trees, and are ten to forty times more accurate than the reported values at no cost), and choose the stencils that remain with the lattice geometry in mind.

### 1.5 What is asked of the reader

1. Confirm or challenge F0 to F6 on the code at `707c9c2`, or go straight to their outcome: confirm that 3.6.0 delivers what Section 13 reports. `tests/test_american_reference.py` holds each of those claims as a test against the finite-difference solver, and Section 11 lists the values to expect from a running service.
2. Judge what remains. Sections 12 and 13.7 list the open items; two are design choices rather than defects — whether vega and rho should also move to the finite-difference solver, and whether the lattice should be replaced or averaged so that prices stop rippling under spot moves.
3. Say which of the open items matter for the desk's use of the service.

---

## 2. Scope, method and the reliability of the references

### 2.1 What was tested, and what was not

| Dimension | Covered |
|---|---|
| Style and type | European and American; calls and puts |
| Strike / spot | 0.70, 0.85, 1.00, 1.15, 1.30 |
| Volatility | 10 %, 25 %, 50 % on the grid; individual cases from 1 % to 80 % |
| Maturity | 7, 14, 30, 90, 180, 365, 730 and 1 825 days on the grid; day-by-day sweeps around 6 months, 1 year and 2 years; 10 to 100 years for prices |
| Rates | r = 5 %; q = 0 for puts and 3 % for calls; no borrow cost |
| Steps | 500 (the default) and 2000 through the service; single lattices up to 5 000 |
| Engine | CRR throughout; JR on the 25 % volatility subset |
| Spot, date, calendar | Spot 100; valuation on Monday 2026-10-12; the null calendar (whole days, no rolls) except in §8.3 |

**Not covered:** negative rates or negative carry, a non-zero borrow cost, American Greeks beyond 5 years, vanna and volga on the JR engine, and the portfolio endpoint. The model is homogeneous in spot, so the relative figures should carry over to other spot levels, but only spot 100 was measured.

### 2.2 The references

| Quantity | Reference |
|---|---|
| American price, delta, gamma | QuantLib's finite-difference solver `FdBlackScholesVanillaEngine`: 1 600 time steps, 1 000 spot nodes, Crank–Nicolson, 40 damping steps. About 0.1 s per solve. |
| American theta | The finite-difference reprice `V(T − 1 day) − V(T)`, which is the service's own definition of theta |
| American charm | Finite-difference delta at T − 1 day minus delta at T |
| American vega, rho | Central differences of finite-difference prices, with 0.5 vol-point and 0.1 % bumps |
| American vanna, volga | Central differences of finite-difference prices, with a 2 % spot and 1 vol-point stencil |
| Everything European | A Black–Scholes–Merton closed form written independently for this review, plus no-arbitrage identities |
| Long maturities | Merton's perpetual-option formulas |

Richardson-extrapolated lattices, `2·G(2N) − G(N)`, were used only to corroborate *prices*. QuantLib's analytic American approximations (Barone-Adesi-Whaley, Bjerksund-Stensland, Ju) are 0.2 to 1.8 % away and served as a sanity check only.

### 2.3 How far the references can be trusted

The finite-difference solver was run at two resolutions on the cases with the largest apparent errors. Halving the grid spacing changes nothing material:

| Case | Quantity | 2 000 × 1 000 grid | 4 000 × 2 000 grid |
|---|---|---|---|
| Put, K/S 0.70, σ 25 %, 1 y | theta | −0.003218 | −0.003218 |
| | vega | 0.103614 | 0.103618 |
| | rho | −0.052338 | −0.052332 |
| Call, K/S 1.15, σ 25 %, 5 y | theta | −0.005811 | −0.005811 |
| | vega | 0.778616 | 0.778624 |
| | rho | 1.513880 | 1.513821 |
| Call, K/S 1.30, σ 25 %, 5 y | delta | 0.433203 | 0.433204 |
| | gamma | 0.006388 | 0.006388 |

Two further checks support the reference. The reprice theta equals the solver's own analytic theta wherever the option is away from its exercise boundary, and Richardson-extrapolated lattice prices agree with it to within about 1e-3.

Known limits of the reference, so that they are not mistaken for service errors:

- **At the exercise boundary the finite-difference *derivatives* are unreliable.** For a put pinned at its exercise value the solver returned a spurious vanna of 2.3e-3 where the service's exact 0 is correct. Relative-error statistics include such cases, so read medians rather than maxima.
- **Rho deep in the money** is good to about 0.2 %, because a 0.1 % rate bump moves such a price by only 0.2 %.
- **Vega below about 1e-3** per vol-point carries absolute noise of roughly 2e-6, which is a large relative error. Grid statistics exclude vega below 1e-3.
- **Lattice-based Greeks are not a valid reference for other lattice-based Greeks**, Richardson-extrapolated or not. They fail in the same way as the service's own values, which is easy to overlook.

### 2.4 How errors are quoted

Relative error is (reported − reference) / |reference|. Cases in which the reference is below a floor are excluded: 0.01 for delta, 1e-4 for gamma, 1e-3 for vega and rho, 1e-3 for theta and 1e-5 for charm. Distributions are summarised by the median, the 90th percentile and the maximum of the absolute error. One basis point of spot (bp) is 1e-4 × S, i.e. 0.01 on a spot of 100. A vol-point is one percentage point of volatility.

---

## 3. What the code does

Only the parts that matter for the numbers are described.

**European options** are priced in closed form with carry q + b. Theta is the one-calendar-day reprice, `V(T − 1 day) − V(T)`, and charm is the corresponding change in delta. When one day is the option's whole remaining life, theta is `intrinsic − price` and charm is 0.

**American options** are priced on a CRR lattice with N = `steps` (default 500), time step Δt = T/N, and exercise allowed from the valuation date. An American is rerouted to the closed form when early exercise can never be worth anything: calls with q + b ≤ 0 and r ≥ 0, puts with r ≤ 0 and q + b ≥ 0.

Two definitions are used throughout. A **lattice tick** is the up-move at the root, `S·(e^{σ√Δt} − 1)`, about `S·σ·√Δt`. Adjacent nodes at a given step are two ticks apart. At 500 steps a tick is 0.32 % of spot for σ = 25 % and 30 days, 1.12 % at one year and 2.53 % at five years. **Re-centring** means that every pricing call builds its lattice around the spot it is given.

**The Greeks**, with their defaults:

- *Delta*: central difference with a relative spot bump (`bump_spot_rel`, 1 %).
- *Gamma*: second difference. If the spot bump is narrower than `GAMMA_MIN_TICKS` (3) ticks it is widened to exactly 3 ticks; if the result is below 1e-4 the bump is doubled.
- *Vega*: central difference in volatility (`bump_vol_abs`, 0.1 vol-point, capped at half the volatility).
- *Rho*: central difference in the rate (`bump_rate_abs`, 0.1 %).
- *Theta and charm*: the option is repriced with the expiry one calendar day earlier. Theta is `P(T − 1 day) − P(T)`; charm is `Δ(T − 1 day) − Δ(T)` using the same 1 % spot bump. Both are then Richardson-extrapolated, `2G(2N) − G(N)`, when 2N is at most 5 000. When the expiry is the day after valuation, theta is `intrinsic − price` and charm is 0.

A full American `/greeks` call therefore builds 18 lattices: 12 at N steps and 6 at 2N. Lattice cost grows with N², so the call costs about 36 times a single price, of which the theta and charm machinery accounts for 27, or three quarters, because the six Richardson lattices have twice the steps. Outputs are rounded to 9 decimal places in absolute terms, so tiny outputs lose significant digits: a charm of 2.946e-7 is reported as 2.95e-07 and anything below 5e-10 as 0.

**Implied volatility.** Europeans and rerouted Americans use QuantLib's `impliedVolatility` on the analytic engine. Other Americans are inverted with Brent directly on the requested lattice, with the search bracket clamped to the range in which the lattice is defined and trustworthy; every root is checked by repricing. `accuracy` defaults to 1e-4 in volatility units. The reprice check accepts a residual of `max(k·accuracy, 0.1 %·price)`, with k = 10 on the analytic engine and 50 on the lattice, which is at least 1e-3 in absolute terms. Before solving, the price is tested against no-arbitrage bounds with no tolerance.

**Vanna and volga** are a four-point mixed difference and a three-point second difference on the price, with a 1 % spot bump and a 0.1 vol-point volatility bump. They are reached through `/v1/pnl_attribution?cross_greeks=true`.

**PnL attribution** explains `price_t − price_{t−1}` as `delta·ΔS + ½·gamma·ΔS² + vega·Δvol_pts + rho·Δr_pts + theta·calendar_days`, plus `vanna·ΔS·Δvol_pts + ½·volga·Δvol_pts²` when requested. Greeks are taken at t − 1 (`method=backward`) or averaged between t − 1 and t (`method=average`).

---

## 4. Findings: prices and market structure

### 4.1 The European path is exact

Over 400 random cases with spot from 1 to 1 000, maturities from two weeks to 20 years, rates from −1 % to 10 %, dividends from 0 to 8 %, borrow cost 0 to 5 % and volatilities from 5 % to 120 %:

- at vanishing volatility the price equals the discounted intrinsic value of the forward, to a median of 7e-15 of spot (maximum 4e-10, which is the 9-decimal rounding);
- put-call parity holds to 6e-12 of spot;
- the price agrees with the independent closed form to a median relative difference of 1e-11;
- reported delta, gamma, vega and rho reproduce central differences of the price function to about 1e-6, the residual being the truncation of the check itself.

Theta follows the reprice convention exactly: the reported value equals the actual one-day reprice to 1e-10. It differs from the analytic theta divided by 365 by −0.37 % at three months, −0.13 % at one year and −0.83 % at five years (at-the-money put, r = 5 %, σ = 25 %), and charm by −0.28 %, −0.08 % and −0.02 %. Both conventions are defensible; a caller comparing against an analytic theta should expect differences of this size, which shrink as 1/T. In 264 checks of bounds, monotonicity and convexity in spot and strike there were no violations.

### 4.2 American prices at the default

| Absolute error, spot 100 | Median | p90 | Max |
|---|---|---|---|
| Puts, all maturities | 2.2e-4 | 4.5e-3 | 1.26e-2 |
| Calls, all maturities | 6.9e-4 | 5.7e-3 | 2.09e-2 |
| Puts at 7 days | 2.9e-13 | 1.6e-4 | 1.2e-3 |
| Puts at 5 years | 1.5e-3 | 1.1e-2 | 1.26e-2 |

The error grows with maturity, as O(1/N) convergence requires, and is 2 bp of spot at worst.

### 4.3 No-arbitrage structure

Over 6 120 checks (41-point spot and strike grids, 36 configurations of type, dividend and volatility, at 14 days, 1 year and 10 years) there were no violations at a tolerance of 1e-9 in any of: intrinsic ≤ price ≤ cap; monotonicity and convexity in spot and in strike; monotonicity in volatility and in maturity. The American put-call bounds held in 20 of 20 checks. The lattice price is convex in spot at every scale down to 0.02 % of spot.

In 430 of 1 476 points the lattice American price lies below the *exact* European closed form, by up to 0.118 (0.11 %) on a 10-year call with σ = 60 %. This is not an arbitrage. It is the lattice's own error where the early-exercise premium is nearly zero; on the same lattice the European value never exceeds the American value (largest difference 0.0).

### 4.4 Rerouting and early exercise

Rerouted Americans and the European endpoint are bit-identical on all seven outputs. Americans that are not rerouted differ by their early-exercise premium, which has the expected shape. For puts with r = 5 % it grows from 0.0004 (K/S 0.85, three months, σ 15 %) to 21.8 (K/S 1.30, ten years). For calls with q = 5 % and r = 3 % it is largest in the money (14.5 at K/S 0.70, ten years) and near zero out of the money.

### 4.5 Very long maturities

At the default the lattice becomes coarse for long-dated options because the time step is T/500:

| Maturity | Price error at 500 steps | Time step |
|---|---|---|
| 10 years | −0.04 % | 0.02 y |
| 30 years | −0.11 % | 0.06 y |
| 50 years | −0.32 % | 0.10 y |
| 100 years | −0.45 % | 0.20 y |

The reference is a Richardson extrapolation of 2 000- and 4 000-step lattices. The service's existing warning for fewer than 50 steps per year fires in the last three cases. Long-dated puts approach Merton's perpetual value as expected: for S = 80, K = 100, r = 5 %, σ = 20 %, 20.61, 21.38, 21.50 and 21.48 at 5, 20, 50 and 100 years against 21.52 for the perpetual option. The small dip at 100 years is the coarseness described above.

---

## 5. American Greeks at the default: the evidence

### 5.1 One screen

Five one-year puts with σ = 25 % and no dividend, each given by the service, by the engine's own estimators on the same lattice, and by the finite-difference solver. This is the output of the script in Appendix A, which also prints the two-lattice theta of §7.2:

| Strike | Delta: reported / native / FD | Gamma: reported / native / FD | Theta: reported / native / FD |
|---|---|---|---|
| 70 | −0.04173 / −0.04147 / −0.04155 | 0.00388 / 0.00361 / 0.00362 | −0.005212 / −0.002463 / −0.002462 |
| 85 | −0.17493 / −0.17531 / −0.17527 | 0.01090 / 0.01082 / 0.01082 | −0.006898 / −0.006512 / −0.006509 |
| 100 | −0.40963 / −0.40961 / −0.40950 | 0.01877 / 0.01773 / 0.01771 | −0.008472 / −0.008481 / −0.008470 |
| 115 | −0.68345 / −0.68303 / −0.68299 | 0.02071 / 0.02086 / 0.02085 | −0.003505 / −0.006139 / −0.006133 |
| 130 | −0.94181 / −0.94270 / −0.94283 | 0.02098 / 0.02122 / 0.02134 | −0.001746 / −0.001134 / −0.001225 |

Read down the theta column. The reported value is 112 % too negative at strike 70 and 43 % too small at strikes 115 and 130, while at strike 100 it is exact, because for that strike the tree prices the same with or without the step that QuantLib drops on the 364-day maturity (§6.1). The native column tracks the reference apart from strike 130, a deep in-the-money option close to its exercise value. Gamma is 6 to 7 % too high at strikes 70 and 100 and slightly low at 130. Delta is close in all three columns, with the reported value the least accurate.

### 5.2 The full grid

| | Puts: median / p90 / max | Calls: median / p90 / max |
|---|---|---|
| Price, absolute (spot 100) | 2.2e-4 / 4.5e-3 / 1.26e-2 | 6.9e-4 / 5.7e-3 / 2.09e-2 |
| Delta | 0.12 % / 0.91 % / 2.12 % | 0.05 % / 0.97 % / 2.18 % |
| Gamma | 3.1 % / 8.2 % / 10.3 % | 5.0 % / 10.6 % / 10.9 % |
| Vega | 0.47 % / 3.5 % / 9.2 % | 1.0 % / 4.6 % / 9.1 % |
| Rho | 0.10 % / 0.39 % / 5.3 % | 0.03 % / 0.13 % / 1.0 % |
| Theta | 0.86 % / 13 % / 112 % | 0.45 % / 6.5 % / 84 % |
| Charm | 21 % / 578 % / 94 300 % | 12 % / 162 % / 30 674 % |

The six worst gamma cases are all at-the-money options at +10.8 %, and the signed medians are +1.7 % for puts and +2.1 % for calls, so gamma's error is a bias. The worst delta cases are long-dated wings (2.1 to 2.2 %), and on every one of them the native delta is within 0.05 % of the reference. The worst vega cases are wings with a vega of about 0.002 (−9.2 % and −9.1 %). Appendix B gives every Greek by maturity.

### 5.3 Theta and charm by maturity

Theta is not uniformly bad. It is accurate for very short-dated options, and at longer maturities the error depends on the individual expiry day rather than on the maturity (§6.1).

| Maturity | Theta, puts: median / max | Theta, calls: median / max | Expiry days more than 50 % off, puts / calls | Charm, puts: median / max | Charm, calls: median / max |
|---|---|---|---|---|---|
| 7 d | 0.01 % / 1.2 % | 0.00 % / 1.4 % | 0 of 5 / 0 of 10 | 1.6 % / 24 % | 1.3 % / 23 % |
| 14 d | 0.01 % / 2.4 % | 0.07 % / 2.6 % | 0 of 5 / 0 of 12 | 3.9 % / 7.9 % | 1.2 % / 7.9 % |
| 30 d | 3.8 % / 7.0 % | 0.32 % / 6.5 % | 0 of 8 / 0 of 12 | 8.0 % / 41 % | 1.5 % / 41 % |
| 90 d | 0.23 % / 10 % | 0.12 % / 9.4 % | 0 of 9 / 0 of 13 | 25 % / 66 % | 21 % / 76 % |
| 180 d | 1.5 % / 13 % | 0.83 % / 7.5 % | 0 of 10 / 0 of 14 | 22 % / 140 % | 31 % / 134 % |
| 365 d | 43 % / 112 % | 34 % / 84 % | 5 of 11 / 5 of 14 | 929 % / 94 300 % | 502 % / 30 674 % |
| 730 d | 1.0 % / 8.6 % | 1.0 % / 6.4 % | 0 of 10 / 0 of 15 | 42 % / 1 391 % | 24 % / 543 % |
| 1 825 d | 0.9 % / 1.6 % | 0.7 % / 3.2 % | 0 of 10 / 0 of 14 | 18 % / 578 % | 43 % / 162 % |

The "days more than 50 % off" column counts only options whose theta is at least 1e-3 per day, because relative error is meaningless below that. In absolute terms the one-year puts' theta error has median 3.9e-4 and maximum 1.8e-2 per day (calls: 2.1e-3 and 2.3e-2), against a theta of 0.003 to 0.04 per day.

The 365-day row is not a property of one-year options. At 500 steps QuantLib drops the final step on the 364-day maturity but not on the 365-day one, so every one-day theta ending at 365 days differences a full tree against a short one. Neither 729 nor 730 days is affected, which is why that row is fine. Section 6.1 shows the day-by-day behaviour.

Charm is poor at every maturity beyond two weeks. Its absolute error is at most 1.6e-2 per day for puts and 2.3e-2 for calls, which is large against a charm of 1e-5 to 1e-4.

### 5.4 Does raising `steps` help?

Partly. Through the service at 2000 steps, on the σ = 25 % subset of 80 cases (median / p90 / max):

| Greek | 500 steps | 2000 steps | Verdict |
|---|---|---|---|
| Delta | 0.08 % / 1.11 % / 1.78 % | 0.03 % / 0.26 % / 1.40 % | improves |
| Vega | 1.0 % / 4.2 % / 9.2 % | 0.29 % / 1.7 % / 3.4 % | improves |
| Rho | 0.04 % / 0.32 % / 5.3 % | 0.02 % / 0.07 % / 0.33 % | improves |
| Theta | 0.95 % / 8.6 % / 112 % | 0.52 % / 2.6 % / 21 % | median improves, tail remains |
| Charm | 19.5 % / 345 % / 2 456 % | 10.3 % / 138 % / 539 % | remains noise |
| Gamma | 3.5 % / 8.8 % / 10.8 % | 2.6 % / 9.8 % / 11.0 % | **no improvement in the worst cases** |

A call costs sixteen times as much at 2000 steps as at 500 (cost grows with N² per lattice). That buys cleaner delta, vega and rho, and nothing for gamma.

---

## 6. Why the Greeks go wrong

### 6.1 Theta and charm: a dropped step, then two lattices

**A defect in QuantLib's American binomial engine.** An American option must be worth at least as much as the European option on the same tree, because the exercise step is a maximum. On some maturities QuantLib returns less. Take a call with K = 115, σ = 10 %, q = 3 % and S = 100: early exercise is never optimal for it, so the two values should coincide to the last digit. At 500 steps and an expiry 357 days away QuantLib returns an American price of 0.551296147 against a European price of 0.553308485. The American value is exactly, to nine decimals, the price of a 499-step tree with the same time step: the engine has priced the option one step short. An independent induction with the payoff applied one step early reproduces it, and QuantLib agrees with that induction to 1e-11 wherever nothing is dropped.

The cause is in the engine's source (v1.42.1, `timegrid.cpp` and `discretizedvanillaoption.cpp`). The time grid is built as `dt*i`, so its last point is `fl(dt·N)`, which lies one unit in the last place below the maturity whenever the step size rounds down. The option's stopping time is snapped to that grid point. At maturity the engine applies the payoff only if `now <= stoppingTime`, with `now` the exact maturity and no tolerance. The test fails, the terminal values stay at zero, and the payoff first enters one step earlier. The European branch uses a tolerance test and is not affected.

The trigger is arithmetic. Over 14,520 pairs of step count and expiry day the engine is wrong whenever `N·fl(T/N) < T` and never otherwise. At 500 steps that is 15 of 726 expiry days; at 100, 200 and 400 steps, 56; at powers of two, never, because halving is exact in binary. The behaviour is identical on QuantLib 1.42.1 and 1.43. For a put with K equal to S the shorter tree happens to price the same as the full one, which is why the at-the-money case in §5.1 looked immune.

The remedy is a guard on the step count: where the condition holds, use the nearest step count of the same parity that clears it. Over 312,000 pairs an offset of at most 12 always existed. The guard must preserve parity, because changing it moves the strike from a node to midway between nodes and reintroduces an error of the same size. With the guard, American minus European on one tree is never negative. On the 240-case grid theta's worst error falls from 112 % to 16 % with Richardson kept, or 9.2 % without. The implied-volatility solver builds its own lattice and needs the same guard.

What follows is the second, smaller effect, which remains once no step is dropped.

Let ε(T) be the lattice price error at maturity T, lattice price minus true price. Because the service's theta is exactly the difference of two lattice prices, its error is exactly

`theta error = ε(T − 1 day) − ε(T)`.

This is an identity, not an approximation, and it held to six decimals in every case examined. Theta is therefore accurate only if the lattice error is the same at the two maturities.

When is it the same? When the strike sits in the same position between the lattice nodes on both trees. With S = K and an even number of steps the strike is exactly on a node at both maturities, and theta is then accurate almost for free: the at-the-money one-year put has θ = −0.008470 against a reference of −0.008470 at 250, 500, 1 000, 2 000 and 4 000 steps. For any other strike the two errors differ, often in sign:

| Case, σ 25 %, 1 y | FD theta | Theta from one 500-step lattice | ε at T | ε at T − 1 day | Reported theta |
|---|---|---|---|---|---|
| Put, K/S 1.00 | −0.008470 | −0.008470 | −0.001433 | −0.001433 | −0.008472 |
| Put, K/S 0.70, q = 3 % | −0.003218 | −0.003701 | −0.001289 | −0.001772 | **−0.006752** |
| Put, K/S 1.15, σ 50 % | −0.019987 | −0.027897 | +0.002394 | −0.005515 | **−0.037614** |
| Call, K/S 1.15, σ 10 %, q = 3 % | −0.003331 | −0.006664 | −0.000002 | −0.003335 | **−0.001234** |

The last column is the value the service reports. It is further from the truth than the plain 500-step theta in every row but the first, because of the Richardson step.

**Richardson extrapolation makes it worse.** The extrapolation `2θ(2N) − θ(N)` removes the leading error only if that error varies smoothly with 1/N. Here it does not. At 1 000 steps the put with K/S = 0.70 has ε = +0.000323 at T and −0.001686 at T − 1 day, and its theta of −0.005227 is further from the truth than at 500 steps. Combining the two gives −0.006752, more than double the true value. On the four worst cases the plain error was −15 %, −40 %, −100 % and −111 %; the reported error is −110 %, −88 %, +63 % and +74 %. Both failures have the same root: N and 2N are affected on the same expiry days, so the step dropped from each tree is counted three times over. Where no step is dropped the extrapolation still does not help, because the lattice error changes sign between 500 and 1000 steps rather than shrinking like 1/N. With the guard in place, theta's median error on the grid is 0.5 % raw and 0.6 % after Richardson.

**The error changes from one expiry day to the next.** Reported theta for a put with K/S = 0.70 and σ = 25 %, as a percentage of the reference, on consecutive expiry days:

| Expiry | 362 d | 363 d | 364 d | 365 d | 366 d | 367 d | 720 d | 721 d | 722 d | 723 d | 724 d | 725 d | 726 d | 727 d | 728 d | 729 d | 730 d |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Error | +94.6 % | −106.3 % | +119.6 % | −109.8 % | +5.2 % | +5.5 % | +172.7 % | +3.9 % | +3.8 % | −169.5 % | +2.9 % | +176.4 % | −4.1 % | −163.3 % | +3.2 % | +135.0 % | −8.2 % |

Days on which theta has the wrong sign or is more than double are the days on which exactly one of the two maturities loses a step; they alternate with days that are accurate to a few per cent. Over the 84 expiry days swept around 6 months, 1 year and 2 years (four cases), 30 % were more than 10 % off and 24 % more than 50 % off. Nothing in the inputs tells a caller which kind of day they have.

**Each step count fails on its own expiry days.** Reported theta for the at-the-money one-year put, reference −0.008470, is wrong exactly when the 364-day or the 365-day tree loses its final step and the other does not:

| N | 497 | 498 | 499 | 500 | 501 | 502 | 503 |
|---|---|---|---|---|---|---|---|
| Theta | +0.003961 | −0.008472 | −0.020855 | −0.008472 | −0.020805 | −0.008471 | −0.020756 |

At 500 steps the 364-day tree is the short one, so the default loses a step on this expiry for every option, not only at the money; the table shows it only where the shorter tree prices the option differently. For strikes 15 % either side of the spot the reported theta moves by 20 to 50 % between adjacent step counts for the same reason.

**What is established and what remains inferred.** The dropped step is established three ways: by the American price falling below the European price on the same tree, by equality with an independent one-step-short induction, and by the engine's source. The identity is established to six decimals. What remains inferred is the residual 1–4 % error on unaffected days. It is consistent with the two trees placing the strike differently between their nodes, which §6.2 measures directly for spot, but it was not isolated strike by strike.

Charm obeys the same identity with bumped deltas in place of prices, and each of those deltas is itself a difference of two re-centred lattices, which is why charm is worse than theta.

### 6.2 Gamma: the three-tick stencil

Gamma is a second difference of three lattice prices, at S − h, S and S + h. The service takes h to be the client's spot bump unless that is narrower than three ticks, in which case it widens h to exactly three ticks. At the default the 1 % bump is 3.1 ticks at 30 days, 0.9 ticks at one year and 0.4 ticks at five years (σ = 25 %), so for most maturities the widening applies and the stencil is always three ticks wide.

Gamma error against the reference, by stencil width:

| Width | ATM put 30 d | ATM put 1 y | σ 50 %, 1 y | ATM put 5 y | K/S 0.85, N = 2000 | Call K/S 1.15, N = 2000 |
|---|---|---|---|---|---|---|
| up to 3 ticks (the default) | **+9.3 %** | **+6.0 %** | **+7.7 %** | **+2.9 %** | **−7.3 %** | **−10.5 %** |
| 4 ticks | +0.0 % | +0.6 % | +1.6 % | +0.6 % | +0.1 % | −0.1 % |
| 6 ticks | −0.3 % | +0.5 % | +0.8 % | +0.9 % | +0.2 % | −0.2 % |
| 8 ticks | −0.7 % | +0.4 % | +0.8 % | — | +0.3 % | −0.3 % |
| 16 ticks | −3.6 % | +0.1 % | +0.8 % | — | +1.0 % | −0.3 % |

Every width up to three ticks gives the same number, because all of them are widened to three. Every even width is accurate and the odd one is not. Very wide stencils eventually lose accuracy to truncation (24 ticks: −7.9 % at 30 days), so four to eight ticks is the useful range.

**Why steps do not help.** With a fixed 1 % bump, which is widened to three ticks at every step count, the error is +5.99 %, +6.07 %, +6.13 % and +6.16 % at 500, 1 000, 2 000 and 5 000 steps. With a 5 % bump, which exceeds three ticks once N is large enough, it decays as expected: +1.82 %, +0.64 %, +0.61 %, +0.13 %.

**The mechanism, measured.** The lattice price error was measured against the finite-difference solver at 161 spots spanning eight ticks. It is periodic in spot with period exactly two ticks, the node spacing: shifting by two ticks changes it by 6.7e-5 against a ripple size of 1.9e-3, while shifting by one tick changes it by 3.7e-3. It is −0.0014 where the strike sits on a node and +0.0047 where it sits midway between nodes. The second difference of this ripple over the service's stencil predicts the measured gamma error to within 5e-6 at every one of 25 centres, from +6.0 % with the centre on a node to −5.4 % with it midway. The ripple's size is proportional to 1/N and the stencil width squared is also proportional to 1/N, which is why the bias is constant in N.

**What can be done today, without a code change.** Set `bump_spot_rel` to four ticks, `4·(e^{σ·√(T/500)} − 1)`. On an at-the-money one-year call with σ = 10 % the reported gamma then moves from +10.8 % to +0.2 % of the reference, and delta moves by 0.07 %. The same formula with T/2000 applies at 2000 steps.

### 6.3 Delta, vega and rho: bumps narrower than a tick

The same mechanism affects the other bump Greeks in proportion to how small the quantity is relative to the lattice error.

**Delta** divides by twice the bump, so its noise is the lattice price error divided by 2h. With the default 1 % bump the error is within 0.15 % in all seven cases scanned, and only wide bumps truncate (8 ticks −1.7 % and 24 ticks −2.6 % at one year). Over the grid the reported delta has median error 0.12 % and worst 2.2 %, absolute up to 1.1e-2. Those worst cases are long-dated or far from the money, where the 1 % bump is a fraction of a tick, and on every one of them the native delta is within 0.05 %.

**Vega and rho** are accurate at the money at every bump size, 0.03 to 0.04 % for vega and up to 0.22 % for rho, and noisy in the wings. For a put with K/S = 1.30, σ = 25 % and one year, vega is off by −1.6 %, +2.2 %, −2.2 %, −5.6 %, −6.5 % and −6.5 % at volatility bumps of 1, 0.5, 0.2, 0.1, 0.05 and 0.01 vol-points, and rho by −1.8 %, −0.7 %, +5.3 % and +8.7 % at rate bumps of 1, 0.5, 0.1 and 0.01 %. That is not truncation, because it does not shrink as the bump grows; it is lattice noise on a small quantity.

### 6.4 A remedy that was tested and does not work

A natural fix for theta is to keep the time step Δt fixed when moving the maturity back one day, so that the nodes fall in the same places. That needs N − 1 steps for the shorter maturity, which flips the step parity and moves the strike from on-node to midway between nodes. On 12 cases it made matters worse: the at-the-money one-year put went from 0.0 % error to +73 %, and the put with K/S = 0.70 from −15 % to +57 %. It is recorded here so that it is not tried again in this form.

### 6.5 Vanna and volga: curvature that does not converge

Volga is the second difference of three lattice prices at σ − 0.1, σ and σ + 0.1 vol-points, divided by 0.1². That division multiplies any error in those prices by 400. The error here is not noise but a systematic bias, described below, and it gives volga errors of 0.2 to 2 per vol-point² against true values of 1e-5 to 1e-2.

| | Median | p90 | Max |
|---|---|---|---|
| Vanna, 500 steps | 12.7 % | 100 % | 314 % |
| Vanna, 2000 steps | 4.0 % | 32 % | 267 % |
| Volga, 500 steps | 34 % | 144 % | 4 716 % |
| Volga, 2000 steps | 26 % | 145 % | 4 627 % |

Two observations show that this is not only noise. The 30-day cases at σ = 25 % are 92 to 103 % too low at both step counts, with reported values near 1e-4 against 1.5e-3; a pure noise error would shrink as N grows. And raising the volatility bump to 1 vol-point, the largest the API allows, halves volga's median error (34 % to 8.6 %) without touching either tail (vanna 8.5 % / 83 % / 314 %, volga 8.6 % / 148 % / 4 566 %). A fine scan of the lattice price against σ rules out noise and staircase alike. The volga estimate is stable along the scan, is the same at 0.1, 0.5 and 1 vol-point stencils (−5.8e-4, −5.79e-4 and −5.79e-4 on that call), and does not move from 500 to 2000 steps: it is wrong by a constant. The European lattice on the same inputs is wrong too (−6.4e-4 against a closed-form −4.0e-5), so early exercise is not involved. The cause is the ripple of §6.2 seen in σ. The node spacing is `2σ·√Δt`, so the strike's position between the nodes moves as σ changes, and the ripple's curvature in σ is (size ∝ 1/N) × (frequency ∝ √N)², which does not shrink with steps. It swamps a true volga near its zero crossing. For the short-dated case the ripple's period in σ is about one vol-point, so a 0.1 vol-point stencil sits inside one straight segment and sees almost no curvature, while a 1 vol-point stencil spans a period and recovers the median. Appendix C lists all 36 cases.

The service logs a warning below 2000 steps that recommends raising steps. Raising steps does not repair the tails (table above). The warning is written to `pricer.log` (`C:\ProgramData\DeskPricer\logs` by default), not to the console.

In PnL terms the damage is bounded. The largest vanna error in the table is 2.5e-3 per dollar per vol-point, which contributes about 6 bp of spot on a 5 % spot × 5 vol-point move; the largest volga error contributes about 0.8 bp. The cross terms are therefore usable inside an attribution even where the Greeks cannot be read individually.

---

## 7. What the same lattice gives for free

QuantLib's binomial engine computes delta and gamma from the three nodes two steps into the lattice, and `theta()` from the Black-Scholes-Merton equation at the root: `r·V − (r−q)·S·Δ − ½·σ²·S²·Γ`, using its own price, delta and gamma. All three are returned on the same option object with no extra lattices. This was checked directly: `theta()` reproduces the right-hand side to six decimals.

### 7.1 Reported against native

| Estimator | Reported: median / p90 / max | Native: median / p90 / max |
|---|---|---|
| Delta, puts | 0.12 % / 0.91 % / 2.12 % | **0.01 % / 0.04 % / 0.25 %** |
| Delta, calls | 0.05 % / 0.97 % / 2.18 % | **0.00 % / 0.09 % / 0.40 %** |
| Delta absolute, puts / calls | 1.6e-4 / 1.7e-4 (max 7.3e-3 / 1.07e-2) | 2.1e-5 / 3.3e-5 (max 7.6e-4 / 3.2e-4) |
| Gamma, puts | 3.1 % / 8.2 % / 10.3 % | **0.11 % / 0.46 % / 2.6 %** |
| Gamma, calls | 5.0 % / 10.6 % / 10.9 % | **0.11 % / 0.58 % / 2.6 %** |
| Theta, all cases | 0.62 % / 8.6 % / 112 % | **0.13 % / 0.34 % / 7.5 %** |
| Charm, puts | 21 % / 578 % / 94 300 % | **1.0 % / 9.2 % / 101 %** |
| Charm, calls | 12 % / 162 % / 30 674 % | **1.0 % / 39 % / 143 %** |

"Native" delta and gamma are the engine's own values. "Native" theta and charm need one rule and one extra lattice, explained next.

### 7.2 Theta: a convention point, then a two-lattice estimator

The engine's `theta()` is the *instantaneous* theta. The service's convention is the *one-day reprice*. The two differ by the change in theta over half a day, a relative amount of about 1/(4T) for an at-the-money option because theta grows like 1/√T. For a 7-day at-the-money put the instantaneous value is −0.0928 and the one-day reprice −0.0964, 3.7 % apart. This is a convention gap, not an error, and it does not shrink with steps: the instantaneous value converges to −0.0927 as N grows while the gap stays at 3.8 %.

The gap is removed, and the convention kept, by averaging the native theta at T and at T − 1 day:

`theta = ½·[θ_native(T) + θ_native(T − 1 day)]`,

with one rule: if a lattice prices the option at its exercise value, its theta is taken as 0, because the equation does not hold inside the exercise region and the true theta there is 0. 44 of the 240 grid cases sit in that region. Charm is the difference of the native deltas of the same two lattices.

| Maturity | Reported theta: median / max | Native at T only: median / max | Two-lattice native: median / max |
|---|---|---|---|
| 7 d | 0.004 % / 1.4 % | 3.5 % / 26 % | 0.31 % / 1.4 % |
| 14 d | 0.01 % / 2.6 % | 1.8 % / 12 % | 0.17 % / 1.4 % |
| 30 d | 0.65 % / 7.0 % | 0.75 % / 6.2 % | 0.18 % / 0.73 % |
| 90 d | 0.23 % / 10 % | 0.14 % / 0.66 % | 0.065 % / 0.36 % |
| 180 d | 0.86 % / 13 % | 0.04 % / 0.21 % | 0.08 % / 0.33 % |
| 365 d | 42 % / 112 % | 0.04 % / 7.5 % | 0.12 % / 7.5 % |
| 730 d | 1.0 % / 8.6 % | 0.035 % / 0.68 % | 0.058 % / 0.70 % |
| 1 825 d | 0.77 % / 3.2 % | 0.12 % / 2.1 % | 0.14 % / 2.2 % |

Puts and calls are pooled in this table (172 cases with theta of at least 1e-3 per day). The two-lattice estimator is accurate at every maturity, with absolute error of median 1.2e-5 and at most 6.1e-4 per day, where the reported value's absolute error reaches 2.3e-2. Its one weak spot is a deep in-the-money put close to its exercise value (K/S 1.30, one year), 7.5 % low in relative terms, which is 9e-5 per day in absolute terms; the reported value on that case is 43 % off. The column "native at T only" is the instantaneous value: excellent from 90 days, where the convention gap is below 0.9 %, and apparently poor at 7 and 14 days only because of the gap.

The estimate replaces nine lattice builds (three at N, six at 2N) with one extra lattice at N, which cuts the cost of a Greeks call from 36 to 10 units since a lattice costs N². It also removes the Richardson step and every difference between separately aligned lattices. It is nearly immune to the dropped step of §6.1, because each lattice's own theta is consistent with its own price; the grid includes an affected expiry, and the estimator's worst error there is the 7.5 % case above.

---

## 8. Other endpoints

### 8.1 Implied volatility

**European round trip.** 211 prices were generated from the independent closed form and inverted. A solve takes 1.8 ms.

| Closed-form vega, per vol-point | Cases | IV error, median / max (vol-points) | Refused |
|---|---|---|---|
| ≥ 0.1 | 94 | 0.00012 / 0.0024 | 0 |
| 0.01 to 0.1 | 28 | 0.00055 / 0.0025 | 0 |
| 0.001 to 0.01 | 22 | 0.00047 / 0.0024 | 0 |
| 1e-4 to 0.001 | 12 | 0.0024 / 0.0025 | 0 |
| below 1e-4 | 55 | 0.005 / 60.8 | 8 |

Wherever vega is at least 1e-4 the solver is accurate to 0.0025 vol-points, a quarter of the default `accuracy`. Everything else in the table sits where vega is 1e-21 or smaller, which means prices that differ from their zero-volatility limit by less than 1e-9. The IV is there not identifiable. Eight are refused with the message "implies volatility outside solver bounds", which describes the search bracket rather than the situation, and the rest return a volatility up to 61 vol-points from the generating one that nevertheless reprices the price to within 4e-10. `vega_at_iv` is exactly 0 on every one of them, which is the intended signal. The reprice residual is 3.9e-6 at the median and 7.3e-4 at most. Where vega is at least 1e-3, `vega_at_iv` agrees with the closed form to a median of 0.0002 %.

**American lattice.** Inverting the lattice's own price recovers the generating volatility to 0.00025 vol-points (median; p90 0.0019). Inverting finite-difference prices instead gives 0.0077 / 0.025 / **0.04** vol-points (median / p90 / max), excluding options pinned at their exercise value and near-zero prices. The lattice's price bias expressed in vol-points is at most 0.03 where vega is at least 0.1 and at most 0.12 even for vega down to 0.001. `vega_at_iv` from the lattice agrees with finite-difference vega to a median of 0.4 % (p90 3.5 %). A solve takes 20 ms. A dividend call with a real early-exercise premium (S = 100, K = 60, q = 5 %, r = 3 %, five years, premium 6.8) inverts to within −0.005 and +0.019 vol-points at σ = 40 % and 60 %.

**Conditioning.** One cent of price noise is worth the following number of vol-points of IV error, for puts with σ = 25 %:

| Maturity | K/S 0.85 | K/S 1.00 | K/S 1.15 |
|---|---|---|---|
| 30 d | 1.46 | 0.09 | at exercise value |
| 365 d | 0.040 | 0.026 | 0.031 |
| 1 825 d | 0.017 | 0.014 | 0.014 |

**At the exercise value.** For a put with K = 130, S = 100, r = 5 % and one year (intrinsic 30), a price of 30 solves to the lattice's minimum volatility (0.235 %), 30.0001 to 23.61 %, 30.01 to 23.90 % and 30.2 to 26.17 %. Below the exercise threshold every volatility prices at intrinsic, so the IV is the threshold and is not unique. This is inherent and correct. A price of 29.99 is refused with a hint, and with `european_fallback=true` it is solved as a European (34.7 %, with `meta.fallback=european`). Price 0 gives IV 0; a price of S or above is refused.

**A defect: the floor check has no tolerance.** Before solving, `compute_implied_vol` refuses any price with `target_price < lower_bound`, exactly. Consider an American whose early-exercise premium is zero, for example a dividend call with q below r and very little time value. Its `/greeks` price is the discounted-intrinsic bound minus the lattice error, so whenever that error is negative the service refuses its own price. On 20 such calls (q = 3 %, r = 5 %, K/S 0.6 to 1.0, σ 10 % and 25 %, 30 days and one year), 9 `/greeks` prices were below the bound and 2 were refused (K/S 0.7 and 0.8, σ 10 %, 30 days), each by 2.3e-7. The same inputs solve without complaint as Europeans.

### 8.2 PnL attribution

**European options.** Prices are exact, so the residual is purely the remainder of the second-order expansion. Residual as a share of |PnL| for an at-the-money put with σ = 25 %:

| Maturity | Spot ±1 % | Spot ±5 % | Spot ±10 % | Vol ±2 pt | Vol ±10 pt | 1 day | 3 days | 14 days |
|---|---|---|---|---|---|---|---|---|
| 7 d | +0.4 % / +1.3 % | **−14.4 %** / −2.5 % | **−163 %** / −22.1 % | **−123 %** / +4.1 % | −9.8 % / +6.8 % | 0.0 % | −9.4 % | — |
| 30 d | −0.1 % / +0.3 % | −2.5 % / +0.4 % | −20.5 % / −2.6 % | −2.1 % / +1.4 % | −1.7 % / +1.7 % | 0.0 % | −2.0 % | −14.6 % |
| 365 d | −0.0 % / +0.1 % | −0.5 % / +0.4 % | −2.1 % / +1.2 % | −0.0 % / +0.2 % | +0.1 % / +1.2 % | 0.0 % | −0.3 % | −1.7 % |

The expansion is valid for moves well inside σ√T, which is 3.5 % at seven days. A 10 % move there is 2.9·σ√T and the gamma term alone overshoots the PnL: actual −1.33, explained +0.84. Up-moves of puts are worse than down-moves because convexity collapses as the put saturates. For the seven-day case the residual is −2.17 on a spot of 100, more than twice the PnL. Time moves use `theta × calendar_days`, a linear extrapolation, which loses 15 % of a 14-day time move on a 30-day option.

The cross-greek terms do what they are for. A move of +5 % spot and +5 vol-points on the one-year put leaves −32.8 % of the PnL unexplained with `method=backward` and −24.2 % with `method=average`; adding the cross-greek terms reduces these to −17.9 % and **−4.3 %**. On volatility-only moves the terms add ±0.1 to 0.2 %.

**American options.** Both the actual PnL and the Greeks are lattice differences, so the residual carries the noise of Section 6. Over 27 cases against finite-difference truth, per unit on a spot of 100:

| | Median | p90 | Max |
|---|---|---|---|
| Residual, +1 % spot in one day | 7.3e-4 | 5.9e-3 | 2.4e-2 |
| Actual PnL minus true PnL, same move | 1.8e-3 | — | 1.4e-2 |
| Residual, pure one-day time move | 1.1e-5 | 4.3e-3 | **3.4e-2** |

On a put with K/S 1.15 and one year the service's own one-day time PnL is −0.01116 against a true −0.00613, and its explained value is −0.00351. In price terms the residual is at most about 3 bp of spot; in relative terms it is unbounded.

### 8.3 Calendar handling

- **The one-day reprice is never rolled.** Theta and charm use the expiry minus one calendar day directly, so for Monday and post-holiday expiries price, theta and charm are identical on the Hong Kong, NYSE, UK and null calendars. The fallback for an expiry one day after valuation behaves on every calendar. No defect.
- **Day-grid rounding of `t`** is by design: `t` in years is rounded to the nearest whole number of days. Quantified on an at-the-money European put, a half-day of rounding moves the price by +14.8 % / −10.2 % at two days, ±3.5 % at seven days, ±0.75 % at 30 days, ±0.23 % at 90 days and ±0.04 % at a year.
- **Rolling a landed expiry forward** is by design. A "one-day" option requested on a Friday is priced as three days (+71.5 % at the money); "two days" before Christmas becomes five or six days (+56 to +71 %); 24 December 2026 gives four days (+97 %). The service's warning for a large discrepancy fires in each case.

---

## 9. What the numbers mean in practice

| If you use | What you get today at the default | Comment |
|---|---|---|
| American price | Within 2 bp of spot | Fine. |
| American delta | 0.1 % typical, 2 % worst, absolute up to 1e-2 | Fine for display. Use the native value if deltas are being differenced. |
| American gamma | 3 to 10 % too high near the money, at every maturity | Set `bump_spot_rel` to four ticks for an unbiased value (§6.2); no code change needed. |
| American vega, rho | 0.1 to 1 % at the money, 5 to 9 % in the wings | Fine at the money. Wing values are lattice noise; a wider bump does not help. |
| American theta | Accurate within ~2 % up to two weeks. Beyond that, within a few per cent on some expiry days and 50 to 110 % off, with possible sign change, on others | Do not rely on it for risk limits before F0 and F1 are fixed. Absolute error is up to 2 bp of spot per day. |
| American charm | Not meaningful | Same fix as theta. |
| American vanna, volga | Not readable as Greeks | Usable inside an attribution: at most about 6 bp of spot from vanna on a 5 % × 5 vol-point move. |
| Implied volatility | 0.01 vol-point or better where `vega_at_iv` is at least 1e-4 | Test `vega_at_iv`; a value of 0 means the price carries no volatility information. |
| PnL attribution | Reliable for moves within about half of σ√T | Short-dated options and large moves break the second-order expansion, by design. American residuals can reach 3 bp of spot on quiet days. |

Two observations for whoever prioritises the fixes. First, the theta error is the largest in absolute terms: up to 2e-2 per unit per day on a bad expiry day, against 0.05 to 0.2 bp of spot for gamma's bias on a 1 % move (1 to 5 bp on a 5 % move). Second, none of the errors found affects prices, hedge ratios at the 0.1 % level, or implied volatility in liquid strikes. They affect the second-order risk reports.

---

## 10. Proposed changes, for decision

**Update.** All of these were implemented and released as 3.6.0. The table is kept as the proposal was written; where the implementation differs, Section 13.3 says so. In short: the guard needed up to 18 extra steps, not 12; gamma took a different stencil from option A (two lattices that share the base lattice's nodes rather than a 4-tick bump); European cross-greeks also moved to the closed form, which this analysis had not found to be necessary; and the American cross-greeks use an 800 × 400 grid, for the reason given under D.

As proposed: all but 0, E and F change reported Greek values without changing the response schema, and require the American golden fixtures to be regenerated from an independent reference. Taken together they should leave the code smaller than it is: the guard adds about ten lines, and the Richardson and revalue blocks it makes unnecessary are larger than that.

| # | Change | Effect measured in this analysis | Cost and risk |
|---|---|---|---|
| 0 | Guard the step count against QuantLib's dropped final step (§6.1), in the American pricing function and in the IV solver | American price on affected maturities corrected (up to 0.6 %); theta's worst error 112 % → 16 % with Richardson kept, 9.2 % without; the jumps leave PnL attribution | No cost. The step count rises by 2–12 on 1–8 % of inputs, keeping its parity. Changes reported values only where they were wrong. |
| A | `GAMMA_MIN_TICKS` 3 → 4 in `pricing/constants.py` | Gamma from median 3 to 5 % and max 10.9 % to at most 1.6 % in every case scanned (§6.2) | No cost. Truncation grows with stencil width, so short-dated high-volatility cases should be re-checked (+1.6 % at σ 50 %, one year). |
| B | Theta and charm from two native lattices (§7.2); drop the Richardson step | Theta from 0.62 % / 8.6 % / 112 % to 0.13 % / 0.34 % / 7.5 % (median / p90 / max); charm from p90 578 % to 9 %; cuts a Greeks call from 36 to 10 cost units (derived from lattice-build counts) | About 70 % of the cost of a Greeks call saved. Weak near the exercise value (one case 7.5 % low, 9e-5 per day). Removes the dependence on step parity. |
| C | Report the native delta (and gamma) | Delta from median 0.12 % and max 2.2 % to 0.01 % and 0.40 %; gamma median 0.11 % | No cost. `bump_spot_rel` would no longer affect delta and gamma, which is an API-semantics decision. With A in place this is mainly a delta improvement. |
| D | Compute American vanna and volga on the finite-difference solver and withdraw the step-count warning | *The figure first given here — "vanna within 0.1 % and volga within 0.5 % on a 400 × 200 grid" — was wrong:* it compared two finite-difference grids with each other. Measured against the closed form, a 400 × 200 grid with the same stencil is up to 87 % out on a one-week option's vanna. The accuracy actually delivered is in Section 13.4 | About 30 ms per state (90 ms at 800 × 400), measured, against about 8 ms. A change of engine for these two outputs. |
| G | Default vol bump 0.1 → 0.5 vol-point | Vega error on the grid: median 0.71 % → 0.36 %, p90 3.7 % → 1.5 %, max 9.1 % → 5.0 % | Changes reported vega slightly. Rho is best left at its 0.1 % default. |
| E | Tolerance in the IV floor check (§8.1) | Removes a false 400 on the service's own price | No cost; slightly loosens a no-arbitrage check. |
| F | Message wording | IV refusal at the zero-volatility limit (§8.1); CRR failure at very low volatility could name `binomial_jr` | No cost. |

A larger option, not evaluated for production use, is to compute all American Greeks on the finite-difference engine. Its delta, gamma and theta come from one solve and its prices are smooth in σ, so the mechanism of Section 6 would not arise. It would be a change of default pricing engine, with a cost several times that of the current lattice at the resolution used here, and it needs its own accuracy and timing study.

Caller guidance in `docs/api.md` said that gamma-sensitive work and American cross-greeks need `steps ≥ 2000`, and that theta and charm are unreliable only on the JR engine. None of the three statements survives these measurements, and all three have been corrected in this change set.

---

## 11. Verification checklist

The script in Appendix A establishes the gamma stencil effect, the theta identity, the step parity and the native estimators in about one minute. The following additional checks were each run against a live service on the commit above. Start it with `python -m deskpricer.main` and send `Accept: application/json`. If an experiment kills the service's worker processes, the next request returns 500 and the service rebuilds its pool; if 500s persist, restart it.

**On 3.6.0 these checks give different numbers**, because the findings are fixed. They are listed as they were at `707c9c2` so that the findings can be reproduced on that commit; the values to expect from 3.6.0 are in Section 13.6.

**V1. The reference is self-consistent.** Run the script. Experiment A prints the same theta at two solver resolutions (−0.003218) and the same value from the reprice and from the analytic derivative.

**V2. Gamma stencil.** Experiment B, an at-the-money one-year put with σ = 25 %: the reported gamma is +6.0 % above the reference at 1, 2 and 3 ticks and +0.6 % at 4 ticks, at 500 steps; +6.1 % and +0.3 % at 2000 steps.

**V3. Theta identity and the dropped step.** Experiment C prints the reference −0.003218, a plain 500-step theta of −0.003701 and a reported −0.006752, with the lattice price errors at T and T − 1 day shown separately. Experiment D prints the reported theta for step counts 497 to 503: +0.003961, −0.008472, −0.020855, −0.008472, −0.020805, −0.008471, −0.020756 against a reference of −0.008470.

**V3b. The dropped step itself.** In QuantLib Python, price a call with S = 100, K = 115, σ = 10 %, r = 5 %, q = 3 % and 357 days to expiry as an American and as a European on a 500-step CRR engine. Early exercise is never optimal for it, yet the American price is 0.551296147 and the European 0.553308485. `500 * (357/365/500) < 357/365` is true. At 502 steps the condition is false and the two prices agree.

**V4. Native estimators.** Experiment E prints the table in §5.1.

**V5. IV floor rejection.** `GET /v1/greeks` with `s=100, k=70, t=30/365, r=0.05, q=0.03, v=0.10, type=call, style=american` returns the price 30.040809111. `GET /v1/impliedvol` with the same inputs and `price=30.040809111` returns 400: "Target price 30.040809 is below the no-arbitrage lower bound 30.040809".

**V6. American volga.** `GET /v1/pnl_attribution` with `s_t_minus_1=100, s_t=101, k=115, t_t_minus_1=1, t_t=1, r_t_minus_1=0.05, r_t=0.05, q_t_minus_1=0.03, q_t=0.03, v_t_minus_1=0.50, v_t=0.51, type=call, style=american, cross_greeks=true` returns `vanna_pnl` 6.3544e-3 and `volga_pnl` −2.9945e-4 at 500 steps, and 4.0243e-3 and −2.9365e-4 at `steps=2000`. With these inputs `vanna_pnl` equals vanna and `volga_pnl` is half of volga. The finite-difference reference is vanna 3.855e-3 and volga 1.297e-5.

**V7. PnL expansion on a short-dated option.** `GET /v1/pnl_attribution` with `s_t_minus_1=100, s_t=110, k=100, t_t_minus_1=7/365, t_t=6/365, r_t_minus_1=0.05, r_t=0.05, q_t_minus_1=0, q_t=0, v_t_minus_1=0.25, v_t=0.25, type=put, style=european, valuation_date_t_minus_1=2026-10-12, valuation_date_t=2026-10-13` returns actual −1.3318, explained 0.8396 and residual −2.1714, which is −163 % of the PnL.

**V8. Gamma through the request parameters.** `GET /v1/greeks` with `s=100, k=100, t=1, r=0.05, q=0.03, v=0.10, type=call, style=american` returns gamma 0.041594 at the default bump and 0.037608 with `bump_spot_rel=0.017889` (four ticks). The reference is 0.037525.

All requests in V5 to V8 need `calendar=null&valuation_date=2026-10-12` to reproduce the figures exactly.

---

## 12. What this analysis leaves open

*Superseded on the points that 3.6.0 settled; the current list is in [`numerical_analysis.md`](numerical_analysis.md). What follows is the list as it stood, kept for the record, with each item marked.*

1. **The residual theta error.** *Closed by the native estimator (Section 13.2): theta's p90 is 0.3–0.5 %.*
2. **The two-lattice theta near the exercise boundary.** *Partly closed (Section 13.5): a rule switches to the one-day difference of the lattice prices there. Charm on the boundary line remains uncertain at about 1e-3, and negative rates, negative carry and a non-zero borrow cost near the boundary are still untested.*
3. **The best gamma stencil.** *Closed differently: the two side lattices share the base lattice's nodes, so the width is no longer a compromise between ripple and truncation (Section 13.2).*
4. **API semantics of the bump parameters.** *Decided: `bump_spot_rel` is accepted and ignored; it should be withdrawn at the next major version.*
5. **American cross-greeks.** *Closed on accuracy (Section 13.4). The grid is fixed at 800 × 400; latency inside the PnL endpoint is measured there.*
6. **The IV floor tolerance.** *Closed: a tolerance of the lattice's own error.*
7. **Coverage gaps.** *Still open in part: the Greeks were re-measured on the same grid plus a sweep around the exercise boundary, but negative rates, negative carry, non-zero borrow cost, spot other than 100, volatilities below 10 % or above 50 % for the Greeks and American Greeks beyond five years remain untested.*
8. **Timing under load.** *Still open: all timings are single-request.*
9. **Which convention the desk wants for theta.** *Still open: unchanged (the one-day reprice).*
10. **Materiality.** *For the desk to judge; Section 13.8 gives the errors that remain.*
11. **Reporting the defect upstream.** *Still open. The dropped step should be reported to QuantLib with the 357-day example; the guard is held by tests that fail if a new QuantLib version rounds differently.*

---

## 13. Result of the change (3.6.0)

Everything in this section was measured on the 3.6.0 source with the same references, the same 240-case grid and the same conventions as Sections 4 to 8, so each "before" is the figure quoted there.

### 13.1 What was implemented

| Proposal | Implementation |
|---|---|
| 0. Step guard | `_grid_steps` in `pricing/american.py` walks up from the requested count, two at a time, until `n·fl(t/n) ≥ t`, and the American pricer, the gamma stencil and the IV lattice all build that count. Over the whole API domain (every step count 10–5000, every expiry to 100 years) 4.46 % of pairs are affected and the widest gap is 18 steps; the count's parity is kept. |
| A, C. Gamma and delta | Delta is the engine's own, from the first step of the tree. Gamma is the uneven-spacing second difference of the base price and two lattices centred two half-steps (one node spacing) either side of the spot. Those two spots are nodes of the base tree, so all three prices carry the same alignment error and it cancels. `bump_spot_rel` is accepted and no longer read. |
| B. Theta and charm | The mean of the engine's native theta on the expiry lattice and on one maturing a day earlier; charm is the difference of the same two lattices' native deltas. Near the exercise boundary both switch to the plain one-day difference of the lattice values (Section 13.5). The Richardson step and the price-only lattice path are gone. |
| D. Cross-greeks | American options with an early-exercise premium: QuantLib's finite-difference solver on an 800 × 400 grid (30 damping steps, Crank–Nicolson). Vanna is the change in the solver's own delta across ±0.5 vol-points; volga the second difference of its prices across ±1 vol-point. Europeans, and Americans whose early-exercise right is worthless, use the closed form. The step-count warning is withdrawn. |
| E. IV floor | A lattice-solved American target may sit below its no-arbitrage floor by the lattice's own error and is passed to the solver, which answers if it can reproduce the price. |
| F. Messages | A volatility too low for the CRR tree is refused with the threshold and the remedy (`engine=binomial_jr`, more steps), and the message says when the failing lattice was the vega's down bump. The low-steps warning names the step count to use. |
| G. Vol bump | `bump_vol_abs` default 0.1 → 0.5 vol-points. |

One validation was removed, because nothing behind it needs it any more: `bump_vol_abs` no longer has to be smaller than the volatility, which only mattered when cross-greeks used the lattice. `steps` is now capped at 5 000.

### 13.2 American Greeks: before and after

Relative error against the finite-difference reference at 500 steps, median / p90 / max, on the 240-case grid of Section 5.

| Greek | Puts, 3.5.0 | Puts, 3.6.0 | Calls, 3.5.0 | Calls, 3.6.0 |
|---|---|---|---|---|
| delta | 0.124 / 0.912 / 2.116 % | 0.012 / 0.043 / 0.247 % | 0.055 / 0.972 / 2.178 % | 0.005 / 0.093 / 0.395 % |
| gamma | 3.09 / 8.22 / 10.27 % | 0.087 / 0.391 / 0.612 % | 5.02 / 10.60 / 10.85 % | 0.087 / 0.298 / 0.626 % |
| vega | 0.47 / 3.48 / 9.24 % | 0.28 / 1.37 / 4.95 % | 1.02 / 4.62 / 9.14 % | 0.44 / 1.62 / 5.02 % |
| rho | 0.10 / 0.39 / 5.32 % | unchanged | 0.03 / 0.13 / 0.98 % | unchanged |
| theta | 0.86 / 13.3 / 112 % | 0.17 / 0.51 / 7.6 % | 0.45 / 6.5 / 84.4 % | 0.09 / 0.29 / 1.37 % |
| charm | 21.3 / 578 / 94 300 % | 0.97 / 4.5 / 18.6 % | 12.0 / 162 / 30 674 % | 0.81 / 3.9 / 13.2 % |
| vanna | 11.8 / 56.1 / 178 % | 0.12 / 0.50 / 8.9 % | 11.9 / 89.6 / 314 % | 0.08 / 0.23 / 0.53 % |
| volga | 44.1 / 92.9 / 221 % | 0.11 / 0.59 / 3.9 % | 99.1 / 149 / 1 015 % | 0.06 / 0.49 / 76.3 % |

Absolute errors where the relative figure flatters: theta for puts 1.8e-2 → 6.1e-4 per day at the maximum, charm 1.6e-2 → 1.9e-4, delta 7.3e-3 → 7.6e-4, gamma 1.1e-2 → 1.7e-4. The volga maximum of 76 % is one call whose true volga is about zero; as a fraction of the volga scale at that maturity the worst error is 0.76 %. Prices are unchanged (median 4.3e-4, p90 5.4e-3, max 2.1e-2 on a spot of 100), and European output is bit-identical.

Other measurements on the same source:

| Check | 3.5.0 | 3.6.0 |
|---|---|---|
| American below European on one lattice (call never exercised early; 730 expiry days) | 54 days at 100 steps (worst −4.0e-2), 15 at 500 (−4.4e-3), 7 at 1000 and at 2000 | none at 100, 200, 400, 500, 1000 or 2000 steps |
| Theta around the one-year mark, 28 expiry days, worst relative error | 63–120 %, with a sign change (a put at +0.0006 where the reference is −0.0032) | ≤ 0.2 %, no sign change |
| PnL residual, one day of time only (240 cases) | p90 2.0e-3, max 3.8e-2 | p90 3.8e-4, max 1.8e-3 |
| PnL residual, 1 % spot move and a day of decay | median 7.9e-4, p90 7.1e-3, max 2.7e-2 | median 9.5e-4, p90 7.5e-3, max 1.3e-2 |
| JR engine (60 cases): gamma, theta, charm | 4.2 / 9.3 / 10.9 %, 0.4 / 3.7 / 14.9 %, 17.9 / 47.4 / 235 % | 0.12 / 0.20 / 0.40 %, 0.11 / 0.56 / 1.4 %, 0.38 / 3.4 / 6.5 % |
| Every step count 10–600, at-the-money one-year put: worst theta error, largest jump between consecutive counts | 0.57, 0.57 | 1.0e-3, 8.2e-4 |
| American `/greeks`, in-process, 500 steps / 2000 steps | 58 ms / 854 ms | 10 ms / 112 ms |
| `/pnl_attribution` with American cross-greeks | 123 ms | 75 ms |

The PnL residual under a spot move did not improve because it is no longer an error of the Greeks: against exact prices, the part of it owed to the Greeks fell six-fold (median 6.3e-4 → 1.0e-4). What remains is the difference of two lattice prices, which is the subject of the third open item in `numerical_analysis.md`.

### 13.3 Deviations from the proposal

- **The guard's range.** Section 10 said the clearing count is within 12 steps. An exhaustive check puts the widest gap at 18 (at 3 730 steps and a 61-year expiry); 2, 4 and 6 steps cover 99.9 % of the affected pairs.
- **Gamma.** Option A (a 4-tick bump) was implemented first and measured at 0.27 % / 1.5 % / 7.5 % (puts). The node-sharing stencil measures 0.09 % / 0.39 % / 0.61 % and replaced it. The engine's own three-node gamma, measured at 0.11 % / 0.46 % / 2.6 %, was not used: it is the quantity that makes the native theta unreliable on the exercise boundary.
- **Theta on the exercise boundary.** With the two-lattice estimator alone, a put with S 100, K 110, 30 days and σ 20 % — one day from the point where it should be exercised — reported theta +1.6e-3 against −1.9e-4 from finite differences. The native theta evaluates the pricing equation with the lattice's three-node gamma, which there straddles the kink of the exercise decision. A 560-case sweep around the boundary compared alternatives; the adopted rule uses the one-day difference of the lattice values when the time value is within four lattice price-noise units of zero or either day prices at the exercise value, and takes the worst theta error of the sweep from 1.8e-3 to 6.1e-4, with no other case worse by more than 4.6e-5. A three-point average through T − 2 days was also measured and rejected: it removes a small bias on week-long options but amplifies lattice noise elsewhere (29 cases worse, p99 2.8 % → 7.2 %).
- **European cross-greeks (a finding this report did not make).** Widening the vol bump to 0.5 points, as proposed for the American vega, would have taken European volga's worst error from 0.3 % to 7.2 %, and the existing 1 % spot stencil was already 36 % out on a one-week option's vanna (Section 1.2). Since the European cross-greeks are known in closed form they are now computed from it. This is why European `vanna_pnl` and `volga_pnl` change in 3.6.0 although no other European output does.

### 13.4 Cross-greeks after the change

- **American with early-exercise premium.** On the 240-case grid, against the finite-difference reference: vanna 0.12 % / 0.50 % / 8.9 % and volga 0.11 % / 0.59 % / 3.9 % (puts); 0.08 % / 0.23 % / 0.53 % and 0.06 % / 0.49 % / 76 % (calls; the maximum is the near-zero volga of Section 13.2). Against a 1600 × 1000 grid with narrow stencils on six puts with a premium: vanna within 2.1 %, volga within 0.28 %. The result does not depend on `steps`.
- **European and rerouted American.** The closed form, checked in the test suite against second differences of an independently written price to 1e-5.

### 13.5 The early-exercise boundary

A 720-case sweep (K/S 0.70–1.50, 7–365 days, σ 10–50 %, puts with q = 0 and calls with q = 3 %) gives theta error median 9e-6, p90 6.4e-5, p99 2.5e-4 per day and charm median 2e-6, p90 5.6e-5, maximum 2.0e-3. The worst theta errors of the sweep are no longer at the boundary but on week-long at-the-money options: −0.1991 against −0.1985 (0.31 %), the two-point average of a theta that is strongly curved over the day. Charm on the boundary line itself cannot be pinned better than about 1e-3 by either method, because the finite-difference solver's delta is unreliable there too. An option that the lattice prices at its exercise value now reports delta = ±1 and all other Greeks as 0, which is exact there.

### 13.6 The checklist on 3.6.0

Same requests as Section 11, same `calendar=null&valuation_date=2026-10-12`.

**V2, V8.** Gamma no longer depends on `bump_spot_rel`: the call of V8 (S 100, K 100, one year, r 5 %, q 3 %, σ 10 %) returns gamma 0.037505 at the default and at `bump_spot_rel=0.017889`; the reference is 0.037525.

**V3.** Theta of the put with K/S 0.70, σ 25 %, q 3 % for expiry days 362 to 366: −0.003206, −0.003209, −0.003213, −0.003217, −0.003220 against −0.003208 to −0.003222. Theta of the at-the-money one-year put (q 1 %, σ 25 %) for step counts 497 to 503: −0.009110, −0.009124, −0.009110, −0.009123, −0.009110, −0.009123, −0.009110 against a reference of −0.009104. The odd-even alternation that remains is 1.5e-5.

**V3b.** QuantLib itself is unchanged: at 500 steps the American still prices at 0.551296147 against a European 0.553308485. At 502 steps both are 0.553155540, and a request with `steps=500` now builds 502 and returns 0.553155540.

**V5.** The same `/greeks` price, 30.040809111, sent to `/impliedvol` returns 200 with `implied_vol` 0.099854433 and `vega_at_iv` 7e-9. The vol is identified only to ±0.0015; `vega_at_iv` is the signal that the price carries almost no volatility information.

**V6.** `vanna_pnl` 3.853851e-3 and `volga_pnl` 6.452e-6, identical at 500 and at 2000 steps. (The finite-difference reference quoted in Section 11, 3.855e-3 and 1.297e-5 for volga, of which `volga_pnl` is one half.)

**V7.** Unchanged: actual −1.3318, explained 0.8396, residual −2.1714. This is the second-order expansion breaking on a ten-standard-deviation move, by design.

### 13.7 What remains open

Eight items, in [`numerical_analysis.md`](numerical_analysis.md): Greeks within the lattice's resolution of the exercise boundary; vega and rho still differences of separately centred lattices; the price's ripple under spot moves, which now dominates PnL residuals; the lattice price below the analytic European value (Section 4.3); CRR biased at low volatility; a 0.3 % quadrature bias on week-long theta; long-dated coarseness; and the unused `bump_spot_rel`.

### 13.8 How the result is held

`tests/test_american_reference.py` compares the service with the finite-difference solver on 40 cases with a band per Greek that is about twice the largest measured error, and holds each property this section relies on: American never below European on its own lattice, the guard over the API domain, theta on the formerly dropped expiry days, gamma across nine positions of the spot between the nodes, cross-greeks, the IV floor case and the low-volatility refusal. The American golden values in `test_financial_golden.py` were regenerated from the 3.6.0 estimators and are a change detector only; each carries the error it had against the solver when recorded.

---

## Appendix A — Reproduction script and its output

The script needs only the standard library and QuantLib, and a running DeskPricer. Save it as `reproduce.py` and run `python reproduce.py` (default address `http://127.0.0.1:8765`, or pass another base URL). It takes about a minute. It sets QuantLib's evaluation date explicitly; without that, options expiring before today are priced as expired.

```python
"""Reproduction recipe for docs/numerical_analysis_report.md.

Self-contained: stdlib + QuantLib, and a running DeskPricer (python -m deskpricer.main).
Run:  python reproduce.py [http://127.0.0.1:8765]
"""
import json
import math
import sys
import urllib.parse
import urllib.request

import QuantLib as ql

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
VAL = ql.Date(12, ql.October, 2026)        # a Monday; every request below pins this date
DC = ql.Actual365Fixed()
CAL = ql.NullCalendar()
S, R, V = 100.0, 0.05, 0.25


def greeks(**p):
    """Call the running service exactly as a client would."""
    params = {"calendar": "null", "valuation_date": "2026-10-12", **p}
    req = urllib.request.Request(f"{BASE}/v1/greeks?" + urllib.parse.urlencode(params), headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.load(resp)["greeks"]["outputs"]


def expiry(t):
    """The service's rule: t (ACT/365 years) -> whole calendar days, floored at 1; no roll on the null calendar."""
    return VAL + max(1, math.floor(t * 365 + 0.5))


def process(s, r, q, v):
    return ql.BlackScholesMertonProcess(
        ql.QuoteHandle(ql.SimpleQuote(s)),
        ql.YieldTermStructureHandle(ql.FlatForward(VAL, q, DC)),
        ql.YieldTermStructureHandle(ql.FlatForward(VAL, r, DC)),
        ql.BlackVolTermStructureHandle(ql.BlackConstantVol(VAL, CAL, v, DC)))


def american(s, k, t, r, q, v, typ="put"):
    payoff = ql.PlainVanillaPayoff(ql.Option.Put if typ == "put" else ql.Option.Call, k)
    return ql.VanillaOption(payoff, ql.AmericanExercise(VAL, expiry(t)))


def fd(s, k, t, r, q, v, typ="put", t_grid=1600, x_grid=1000, damping=40):
    """Independent reference (no lattice): price, delta, gamma, annual theta."""
    ql.Settings.instance().evaluationDate = VAL      # without this an expiry before today prices as expired
    o = american(s, k, t, r, q, v, typ)
    o.setPricingEngine(ql.FdBlackScholesVanillaEngine(process(s, r, q, v), t_grid, x_grid, damping, ql.FdmSchemeDesc.CrankNicolson()))
    return o.NPV(), o.delta(), o.gamma(), o.theta()


def tree(s, k, t, r, q, v, n, typ="put", native=False):
    """A single CRR tree: the price, and with native=True the engine's own delta/gamma/annual theta."""
    ql.Settings.instance().evaluationDate = VAL
    o = american(s, k, t, r, q, v, typ)
    o.setPricingEngine(ql.BinomialVanillaEngine(process(s, r, q, v), "crr", n))
    return (o.NPV(), o.delta(), o.gamma(), o.theta()) if native else o.NPV()


def fd_theta(s, k, t, r, q, v, typ="put"):
    """The service's convention: V(T - 1 calendar day) - V(T), on the FD grid."""
    return fd(s, k, t - 1 / 365, r, q, v, typ)[0] - fd(s, k, t, r, q, v, typ)[0]


def req(**p):
    return greeks(s=S, r=R, v=V, type="put", style="american", **p)


print("A. Reference self-check: FD at two resolutions (put K=70, q=3%, T=1y)")
a = fd(100, 70, 1, R, 0.03, V)
b = fd(100, 70, 1, R, 0.03, V, t_grid=4000, x_grid=2000, damping=100)
print(f"   delta {a[1]:.6f} / {b[1]:.6f}   gamma {a[2]:.6f} / {b[2]:.6f}   "
      f"theta: revalue {fd_theta(100, 70, 1, R, 0.03, V):+.6f}, analytic {a[3] / 365:+.6f} / {b[3] / 365:+.6f}")

print("\nB. Reported gamma vs FD by stencil width in lattice ticks (ATM put, q=0, T=1y)")
g_fd = fd(100, 100, 1, R, 0.0, V)[2]
print(f"   FD gamma {g_fd:.6f}   (bumps below 3 ticks are widened to 3 by the service)")
for n in (500, 2000):
    tick = math.exp(V * math.sqrt(1.0 / n)) - 1.0
    cells = [f"{x}t {100 * (req(k=100, t=1, q=0, steps=n, bump_spot_rel=x * tick)['gamma'] - g_fd) / g_fd:+.1f}%"
             for x in (1, 2, 3, 4, 6, 8)]
    print(f"   N={n}: " + "   ".join(cells))

print("\nC. Theta is a difference of two lattice prices (put K=70, q=3%, T=1y)")
p_fd, p_fd1 = fd(100, 70, 1, R, 0.03, V)[0], fd(100, 70, 1 - 1 / 365, R, 0.03, V)[0]
print(f"   FD theta {p_fd1 - p_fd:+.6f}")
for n in (500, 1000, 2000, 4000):
    p, p1 = tree(100, 70, 1, R, 0.03, V, n), tree(100, 70, 1 - 1 / 365, R, 0.03, V, n)
    print(f"   N={n}: raw theta_N {p1 - p:+.6f}   lattice price error: at T {p - p_fd:+.6f}, at T-1d {p1 - p_fd1:+.6f}")
print(f"   reported theta (default) {req(k=70, t=1, q=0.03)['theta']:+.6f}")

print("\nD. Step parity: reported theta for consecutive step counts (ATM put, q=0, T=1y)")
print(f"   FD theta {fd_theta(100, 100, 1, R, 0.0, V):+.6f}")
print("   " + "   ".join(f"N={n}: {req(k=100, t=1, q=0, steps=n)['theta']:+.6f}" for n in range(497, 504)))

print("\nE. Reported vs the engine's native estimators vs FD (puts, q=0, sigma=25%, T=1y, 500 steps)")
print("     K     delta: reported / native / FD      gamma: reported / native / FD       theta: reported / native(T) / native mid / FD")


def native_theta(k, t):
    """The engine's theta()/365, taken as 0 when the lattice price sits at the exercise value."""
    npv, _, _, th = tree(100, k, t, R, 0.0, V, 500, native=True)
    return 0.0 if npv - max(k - 100.0, 0.0) <= 1e-9 * k else th / 365.0


for k in (70.0, 85.0, 100.0, 115.0, 130.0):
    p, d, g, _ = fd(100, k, 1, R, 0.0, V)
    th_fd = fd_theta(100, k, 1, R, 0.0, V)
    rep = req(k=k, t=1, q=0)
    _, d_n, g_n, _ = tree(100, k, 1, R, 0.0, V, 500, native=True)
    th_t, th_t1 = native_theta(k, 1.0), native_theta(k, 1 - 1 / 365)
    print(f"   {k:5.0f}   {rep['delta']:+.5f} / {d_n:+.5f} / {d:+.5f}        {rep['gamma']:.5f} / {g_n:.5f} / {g:.5f}        "
          f"{rep['theta']:+.6f} / {th_t:+.6f} / {0.5 * (th_t + th_t1):+.6f} / {th_fd:+.6f}")
```

Output of the run used for this report:

```
A. Reference self-check: FD at two resolutions (put K=70, q=3%, T=1y)
   delta -0.050697 / -0.050700   gamma 0.004179 / 0.004179   theta: revalue -0.003218, analytic -0.003218 / -0.003218

B. Reported gamma vs FD by stencil width in lattice ticks (ATM put, q=0, T=1y)
   FD gamma 0.017713   (bumps below 3 ticks are widened to 3 by the service)
   N=500: 1t +6.0%   2t +6.0%   3t +6.0%   4t +0.6%   6t +0.5%   8t +0.4%
   N=2000: 1t +6.1%   2t +6.1%   3t +6.1%   4t +0.3%   6t +0.3%   8t +0.3%

C. Theta is a difference of two lattice prices (put K=70, q=3%, T=1y)
   FD theta -0.003218
   N=500: raw theta_N -0.003701   lattice price error: at T -0.001289, at T-1d -0.001772
   N=1000: raw theta_N -0.005227   lattice price error: at T +0.000323, at T-1d -0.001686
   N=2000: raw theta_N -0.003443   lattice price error: at T -0.000178, at T-1d -0.000403
   N=4000: raw theta_N -0.003365   lattice price error: at T -0.000054, at T-1d -0.000200
   reported theta (default) -0.006752

D. Step parity: reported theta for consecutive step counts (ATM put, q=0, T=1y)
   FD theta -0.008470
   N=497: +0.003961   N=498: -0.008472   N=499: -0.020855   N=500: -0.008472   N=501: -0.020805   N=502: -0.008471   N=503: -0.020756

E. Reported vs the engine's native estimators vs FD (puts, q=0, sigma=25%, T=1y, 500 steps)
     K     delta: reported / native / FD      gamma: reported / native / FD       theta: reported / native(T) / native mid / FD
      70   -0.04173 / -0.04147 / -0.04155        0.00388 / 0.00361 / 0.00362        -0.005212 / -0.002463 / -0.002462 / -0.002462
      85   -0.17493 / -0.17531 / -0.17527        0.01090 / 0.01082 / 0.01082        -0.006898 / -0.006512 / -0.006520 / -0.006509
     100   -0.40963 / -0.40961 / -0.40950        0.01877 / 0.01773 / 0.01771        -0.008472 / -0.008481 / -0.008489 / -0.008470
     115   -0.68345 / -0.68303 / -0.68299        0.02071 / 0.02086 / 0.02085        -0.003505 / -0.006139 / -0.006147 / -0.006133
     130   -0.94181 / -0.94270 / -0.94283        0.02098 / 0.02122 / 0.02134        -0.001746 / -0.001134 / -0.001133 / -0.001225
```

The 240-case grid of Sections 5 and 7 is the same two calls, `fd()` and `greeks()`, looped over strike, volatility and maturity, with `fd_theta()` for theta and `tree(..., native=True)` for the native estimators. It takes about three minutes.

## Appendix B — American Greek errors by maturity

Relative error at the default of 500 steps, median / p90 / max, against the finite-difference reference. Cases below the floors of §2.4 are excluded, so the counts vary by row. The "all" row gives the count of cases.


**delta** — relative error, median / p90 / max

| T | puts (q = 0) | calls (q = 3 %) |
|---|---|---|
| 7 d | 0.00 / 0.12 / 0.84 | 0.02 / 0.31 / 0.97 |
| 14 d | 0.05 / 0.64 / 0.88 | 0.03 / 0.21 / 0.61 |
| 30 d | 0.02 / 0.43 / 0.48 | 0.03 / 0.33 / 1.19 |
| 90 d | 0.06 / 0.27 / 0.37 | 0.02 / 0.18 / 0.38 |
| 180 d | 0.18 / 1.09 / 2.12 | 0.20 / 0.88 / 1.53 |
| 365 d | 0.30 / 0.71 / 1.15 | 0.10 / 0.56 / 1.43 |
| 730 d | 0.26 / 1.43 / 1.78 | 0.26 / 1.68 / 2.18 |
| 1825 d | 0.32 / 0.67 / 1.33 | 0.15 / 0.81 / 1.76 |
| **all** | **0.12 / 0.91 / 2.12** (n = 96) | **0.05 / 0.97 / 2.18** (n = 103) |

**gamma** — relative error, median / p90 / max

| T | puts (q = 0) | calls (q = 3 %) |
|---|---|---|
| 7 d | 3.12 / 3.84 / 8.51 | 4.02 / 6.07 / 8.84 |
| 14 d | 7.16 / 8.76 / 10.27 | 8.80 / 9.64 / 10.83 |
| 30 d | 3.85 / 8.47 / 9.99 | 3.77 / 9.89 / 10.81 |
| 90 d | 2.52 / 8.96 / 9.32 | 5.02 / 8.92 / 10.82 |
| 180 d | 3.53 / 7.77 / 8.66 | 4.80 / 10.29 / 10.80 |
| 365 d | 4.46 / 7.25 / 8.14 | 5.25 / 10.50 / 10.85 |
| 730 d | 2.53 / 5.44 / 6.52 | 5.17 / 10.01 / 10.84 |
| 1825 d | 1.74 / 2.89 / 4.86 | 5.16 / 9.58 / 10.76 |
| **all** | **3.09 / 8.22 / 10.27** (n = 79) | **5.02 / 10.60 / 10.85** (n = 93) |

**vega** — relative error, median / p90 / max

| T | puts (q = 0) | calls (q = 3 %) |
|---|---|---|
| 7 d | 0.05 / 0.96 / 5.79 | 0.05 / 0.98 / 5.80 |
| 14 d | 0.05 / 0.71 / 4.83 | 0.75 / 5.91 / 7.52 |
| 30 d | 1.75 / 3.48 / 6.57 | 1.81 / 5.16 / 6.61 |
| 90 d | 1.01 / 5.23 / 9.24 | 1.62 / 3.11 / 9.14 |
| 180 d | 1.10 / 1.73 / 3.26 | 1.24 / 2.88 / 4.62 |
| 365 d | 1.06 / 2.78 / 5.62 | 1.44 / 4.15 / 5.24 |
| 730 d | 0.32 / 1.55 / 5.21 | 1.15 / 2.59 / 3.99 |
| 1825 d | 0.16 / 0.47 / 1.00 | 0.40 / 2.19 / 3.43 |
| **all** | **0.47 / 3.48 / 9.24** (n = 77) | **1.02 / 4.62 / 9.14** (n = 91) |

**rho** — relative error, median / p90 / max

| T | puts (q = 0) | calls (q = 3 %) |
|---|---|---|
| 7 d | 0.25 / 0.25 / 0.35 | 0.00 / 0.01 / 0.10 |
| 14 d | 0.26 / 0.27 / 0.29 | 0.00 / 0.25 / 0.27 |
| 30 d | 0.21 / 0.26 / 0.73 | 0.01 / 0.18 / 0.39 |
| 90 d | 0.05 / 0.19 / 0.39 | 0.02 / 0.07 / 0.36 |
| 180 d | 0.05 / 0.32 / 0.64 | 0.02 / 0.07 / 0.41 |
| 365 d | 0.10 / 0.20 / 5.32 | 0.05 / 0.07 / 0.98 |
| 730 d | 0.08 / 0.14 / 0.76 | 0.04 / 0.07 / 0.36 |
| 1825 d | 0.10 / 0.39 / 1.56 | 0.05 / 0.06 / 0.19 |
| **all** | **0.10 / 0.39 / 5.32** (n = 73) | **0.03 / 0.13 / 0.98** (n = 103) |

**theta** — relative error, median / p90 / max

| T | puts (q = 0) | calls (q = 3 %) |
|---|---|---|
| 7 d | 0.01 / 0.03 / 1.23 | 0.00 / 1.12 / 1.38 |
| 14 d | 0.01 / 0.70 / 2.44 | 0.07 / 0.62 / 2.57 |
| 30 d | 3.77 / 5.77 / 7.02 | 0.32 / 4.11 / 6.54 |
| 90 d | 0.23 / 3.89 / 10.17 | 0.12 / 3.63 / 9.38 |
| 180 d | 1.46 / 4.05 / 13.29 | 0.83 / 3.92 / 7.48 |
| 365 d | 42.85 / 88.19 / 111.65 | 34.43 / 72.84 / 84.40 |
| 730 d | 1.04 / 3.35 / 8.56 | 1.03 / 4.12 / 6.43 |
| 1825 d | 0.91 / 1.31 / 1.63 | 0.67 / 1.04 / 3.19 |
| **all** | **0.86 / 13.29 / 111.65** (n = 68) | **0.45 / 6.54 / 84.40** (n = 104) |

**charm** — relative error, median / p90 / max

| T | puts (q = 0) | calls (q = 3 %) |
|---|---|---|
| 7 d | 1.57 / 3.23 / 23.72 | 1.30 / 4.60 / 23.35 |
| 14 d | 3.93 / 7.15 / 7.94 | 1.15 / 4.57 / 7.87 |
| 30 d | 7.99 / 25.75 / 40.75 | 1.50 / 17.81 / 40.88 |
| 90 d | 25.26 / 59.99 / 66.21 | 21.22 / 54.80 / 76.04 |
| 180 d | 21.75 / 71.90 / 139.84 | 31.44 / 78.78 / 134.41 |
| 365 d | 929.34 / 3739.07 / 94300.16 | 501.61 / 5167.89 / 30674.20 |
| 730 d | 41.51 / 78.97 / 1390.97 | 24.05 / 81.61 / 542.78 |
| 1825 d | 18.35 / 73.96 / 577.84 | 42.89 / 148.38 / 161.76 |
| **all** | **21.34 / 577.84 / 94300.16** (n = 75) | **11.99 / 161.76 / 30674.20** (n = 105) |

## Appendix C — American vanna and volga, case by case

Vanna is in units of price per dollar of spot per vol-point; volga in units of price per vol-point². "Reported" is the service's value at 500 and at 2000 steps, and "err" its relative error against the finite-difference reference on the same line. One case deserves a note: the put with K/S 1.15, σ 25 % and 30 days is pinned at its exercise value, so the service's exact 0 is correct and the reference's 2.3e-3 is solver noise at the exercise boundary.

*Correction (3.6.0).* The references in the "FD" columns were differences of solver prices over a 2 % spot and 1 vol-point stencil, which is not exact for short-dated options: against the closed form of the European option on the same inputs that stencil is up to 87 % out on vanna at one week. The references are sound for maturities of about a month and more, and the conclusion drawn from them — that the lattice's curvature in σ is biased at any step count — stands on the 30-day and longer rows and on the scan against σ in Section 6.5. The figures are not quoted anywhere else as truth. Section 13.4 has the after-state measured against narrower stencils.

| case | FD vanna | reported 500 | err | reported 2000 | err | FD volga | reported 500 | err | reported 2000 | err |
|---|---|---|---|---|---|---|---|---|---|---|
| put K/S 0.85, σ 25%, 30 d, q = 0 % | -2.337e-03 | -2.336e-03 | +0.0 | -2.240e-03 | +4.1 | 1.528e-03 | 1.176e-04 | -92.3 | 1.038e-04 | -93.2 |
| put K/S 0.85, σ 25%, 365 d, q = 0 % | -7.283e-03 | -7.841e-03 | -7.7 | -7.896e-03 | -8.4 | 6.803e-03 | 4.482e-03 | -34.1 | 3.484e-03 | -48.8 |
| put K/S 0.85, σ 25%, 1825 d, q = 0 % | -3.828e-03 | -3.075e-03 | +19.7 | -2.442e-03 | +36.2 | 7.616e-03 | 6.435e-03 | -15.5 | 6.630e-03 | -12.9 |
| put K/S 0.85, σ 50%, 30 d, q = 0 % | -4.051e-03 | -5.259e-03 | -29.8 | -3.921e-03 | +3.2 | 1.439e-03 | 9.696e-05 | -93.3 | 1.062e-04 | -92.6 |
| put K/S 0.85, σ 50%, 365 d, q = 0 % | -1.026e-03 | 8.017e-04 | +178.1 | -1.174e-03 | -14.4 | 6.839e-04 | 6.218e-05 | -90.9 | 9.207e-05 | -86.5 |
| put K/S 0.85, σ 50%, 1825 d, q = 0 % | 1.436e-03 | 1.944e-03 | +35.3 | 1.823e-03 | +26.9 | -2.207e-03 | -2.387e-03 | -8.1 | -2.357e-03 | -6.8 |
| put K/S 1.00, σ 25%, 30 d, q = 0 % | 6.924e-05 | -8.950e-06 | -112.9 | 2.152e-06 | -96.9 | 2.174e-05 | 1.149e-05 | -47.1 | 2.156e-05 | -0.9 |
| put K/S 1.00, σ 25%, 365 d, q = 0 % | 5.963e-04 | 5.488e-04 | -8.0 | 5.800e-04 | -2.7 | 4.390e-04 | 3.847e-04 | -12.4 | 4.235e-04 | -3.5 |
| put K/S 1.00, σ 25%, 1825 d, q = 0 % | 2.170e-03 | 1.894e-03 | -12.7 | 2.134e-03 | -1.6 | 2.153e-03 | 1.423e-03 | -33.9 | 2.246e-03 | +4.3 |
| put K/S 1.00, σ 50%, 30 d, q = 0 % | 4.195e-04 | 4.097e-04 | -2.3 | 4.092e-04 | -2.5 | -7.173e-06 | -6.946e-06 | +3.2 | -7.804e-06 | -8.8 |
| put K/S 1.00, σ 50%, 365 d, q = 0 % | 1.480e-03 | 1.467e-03 | -0.9 | 1.475e-03 | -0.4 | -3.517e-04 | -3.081e-04 | +12.4 | -3.556e-04 | -1.1 |
| put K/S 1.00, σ 50%, 1825 d, q = 0 % | 2.926e-03 | 2.899e-03 | -0.9 | 2.920e-03 | -0.2 | -3.195e-03 | -3.306e-03 | -3.4 | -3.168e-03 | +0.9 |
| put K/S 1.15, σ 25%, 30 d, q = 0 % | 2.276e-03 | 0.000e+00 | -100.0 | 0.000e+00 | -100.0 | 4.188e-11 | 0.000e+00 | -100.0 | 0.000e+00 | -100.0 |
| put K/S 1.15, σ 25%, 365 d, q = 0 % | 1.482e-02 | 1.503e-02 | +1.4 | 1.525e-02 | +2.9 | 9.279e-03 | 6.452e-03 | -30.5 | 6.854e-03 | -26.1 |
| put K/S 1.15, σ 25%, 1825 d, q = 0 % | 1.268e-02 | 1.528e-02 | +20.5 | 1.208e-02 | -4.7 | 9.303e-03 | 1.282e-02 | +37.8 | 1.172e-02 | +26.0 |
| put K/S 1.15, σ 50%, 30 d, q = 0 % | 5.927e-03 | 4.310e-03 | -27.3 | 5.768e-03 | -2.7 | 1.592e-03 | 3.783e-04 | -76.2 | 4.349e-04 | -72.7 |
| put K/S 1.15, σ 50%, 365 d, q = 0 % | 4.217e-03 | 6.040e-03 | +43.2 | 4.329e-03 | +2.7 | 2.440e-04 | -3.140e-04 | -228.7 | -2.230e-04 | -191.4 |
| put K/S 1.15, σ 50%, 1825 d, q = 0 % | 4.579e-03 | 4.226e-03 | -7.7 | 4.739e-03 | +3.5 | -3.155e-03 | -3.015e-03 | +4.4 | -3.243e-03 | -2.8 |
| call K/S 0.85, σ 25%, 30 d, q = 3 % | -2.472e-03 | -2.485e-03 | -0.5 | -2.374e-03 | +4.0 | 1.598e-03 | 3.043e-05 | -98.1 | 3.210e-05 | -98.0 |
| call K/S 0.85, σ 25%, 365 d, q = 3 % | -6.354e-03 | -7.015e-03 | -10.4 | -7.178e-03 | -13.0 | 5.721e-03 | 1.162e-03 | -79.7 | 1.176e-03 | -79.4 |
| call K/S 0.85, σ 25%, 1825 d, q = 3 % | -1.090e-03 | 1.802e-03 | +265.3 | 1.820e-03 | +267.0 | 3.338e-03 | 1.401e-03 | -58.0 | 1.435e-03 | -57.0 |
| call K/S 0.85, σ 50%, 30 d, q = 3 % | -4.051e-03 | -5.298e-03 | -30.8 | -3.916e-03 | +3.3 | 1.422e-03 | 2.353e-05 | -98.3 | 2.312e-05 | -98.4 |
| call K/S 0.85, σ 50%, 365 d, q = 3 % | -6.606e-04 | 1.412e-03 | +313.7 | -8.255e-04 | -25.0 | 4.571e-04 | -2.242e-04 | -149.0 | -2.133e-04 | -146.7 |
| call K/S 0.85, σ 50%, 1825 d, q = 3 % | 2.004e-03 | 2.673e-03 | +33.4 | 2.639e-03 | +31.7 | -2.975e-03 | -3.171e-03 | -6.6 | -3.190e-03 | -7.2 |
| call K/S 1.00, σ 25%, 30 d, q = 3 % | 2.394e-04 | 2.033e-04 | -15.1 | 2.025e-04 | -15.4 | -3.451e-06 | -3.454e-06 | -0.1 | -3.454e-06 | -0.1 |
| call K/S 1.00, σ 25%, 365 d, q = 3 % | 7.348e-04 | 7.264e-04 | -1.1 | 7.267e-04 | -1.1 | -5.718e-05 | -5.610e-05 | +1.9 | -5.704e-05 | +0.2 |
| call K/S 1.00, σ 25%, 1825 d, q = 3 % | 2.207e-03 | 2.212e-03 | +0.2 | 2.208e-03 | +0.0 | -4.486e-04 | -4.583e-04 | -2.2 | -4.511e-04 | -0.5 |
| call K/S 1.00, σ 50%, 30 d, q = 3 % | 4.839e-04 | 4.773e-04 | -1.4 | 4.765e-04 | -1.5 | -1.136e-05 | -1.137e-05 | -0.0 | -1.137e-05 | -0.0 |
| call K/S 1.00, σ 50%, 365 d, q = 3 % | 1.637e-03 | 1.636e-03 | -0.1 | 1.635e-03 | -0.1 | -4.145e-04 | -4.178e-04 | -0.8 | -4.132e-04 | +0.3 |
| call K/S 1.00, σ 50%, 1825 d, q = 3 % | 3.098e-03 | 3.101e-03 | +0.1 | 3.097e-03 | -0.0 | -3.770e-03 | -3.823e-03 | -1.4 | -3.776e-03 | -0.2 |
| call K/S 1.15, σ 25%, 30 d, q = 3 % | 5.253e-03 | 4.914e-03 | -6.4 | 5.073e-03 | -3.4 | 2.830e-03 | -7.244e-05 | -102.6 | -6.944e-05 | -102.5 |
| call K/S 1.15, σ 25%, 365 d, q = 3 % | 8.790e-03 | 9.508e-03 | +8.2 | 9.751e-03 | +10.9 | 3.145e-03 | -1.388e-03 | -144.1 | -1.406e-03 | -144.7 |
| call K/S 1.15, σ 25%, 1825 d, q = 3 % | 5.589e-03 | 5.273e-03 | -5.6 | 3.780e-03 | -32.4 | -9.084e-04 | -2.866e-03 | -215.5 | -2.780e-03 | -206.0 |
| call K/S 1.15, σ 50%, 30 d, q = 3 % | 5.502e-03 | 3.664e-03 | -33.4 | 5.328e-03 | -3.2 | 1.416e-03 | -4.373e-05 | -103.1 | -4.262e-05 | -103.0 |
| call K/S 1.15, σ 50%, 365 d, q = 3 % | 3.855e-03 | 6.354e-03 | +64.9 | 4.024e-03 | +4.4 | 1.297e-05 | -5.989e-04 | -4716.0 | -5.873e-04 | -4626.7 |
| call K/S 1.15, σ 50%, 1825 d, q = 3 % | 4.100e-03 | 3.419e-03 | -16.6 | 3.717e-03 | -9.3 | -4.019e-03 | -4.354e-03 | -8.3 | -4.245e-03 | -5.6 |

## Appendix D — Glossary

- **Lattice tick.** The up-move at the root of a CRR lattice, `S·(e^{σ·√Δt} − 1)`. Adjacent nodes at a given step are two ticks apart. With 500 steps a tick is about `S·σ·√(T/500)`.
- **Re-centring.** Each pricing call builds a new lattice around the spot it is given, so the strike's position between the nodes changes from one call to the next.
- **Alignment.** Where the strike falls between two adjacent nodes. It decides whether the lattice errors of two reprices cancel.
- **Richardson extrapolation.** Combining results at N and 2N steps as `2G(2N) − G(N)` to cancel an error proportional to 1/N. It only works if the error is smooth in 1/N.
- **Finite-difference solver.** QuantLib's `FdBlackScholesVanillaEngine`, used here as the reference for all American quantities because it uses no lattice.
- **Native estimator.** A Greek computed by the binomial engine from its own first steps: delta and gamma from the three nodes two steps in, theta from the Black-Scholes-Merton equation at the root.
- **Exercise region.** Spot levels at which an American option is worth exactly its intrinsic value because immediate exercise is optimal. Greeks other than delta are zero there.
- **Step parity.** Whether the step count is even or odd. With S = K the strike is on a node at even counts and midway between nodes at odd counts.
- **Instantaneous theta and one-day reprice theta.** The analytic decay rate divided by 365, and the actual change in price when one calendar day passes. The service reports the latter. They differ by about 1/(4T) for an at-the-money option.
- **bp.** One basis point of spot, 1e-4 × S.
- **Vol-point.** One percentage point of volatility.
