# DeskPricer Numerical Analysis — Open Problems

**Current numerical state of the pricing layer, measured at service version 3.6.0** (Python 3.12.7, QuantLib 1.42.1). This file tracks **open problems only** and carries no history — earlier states are in git. The method, the evidence behind each closed item and the remaining limits are in [`numerical_analysis_report.md`](numerical_analysis_report.md), whose Section 13 holds the measurements of the 3.6.0 change.

**In one paragraph.** The European path is exact. On the American path the two causes of the large errors found in the previous analysis are gone: the step count is guarded against QuantLib dropping the final lattice step, and delta, gamma, theta and charm are read from the lattice's own nodes instead of being differences of separately centred trees. Vanna and volga no longer use the lattice at all. At the 90th percentile every American Greek other than vega (1.4–1.6 %) and charm (4 %) is now within about 0.6 %, against 0.9–580 % at the same percentile before, and a Greeks call costs a fifth of what it did. What remains is smaller and is listed below: the early-exercise boundary, vega and rho (still bump-and-revalue), the price's own lattice ripple, and limits of the lattice itself at low volatility and long maturities.

## Closed in 3.6.0

| Problem | Before (median / p90 / max, 240-case grid, 500 steps) | After | Change |
|---|---|---|---|
| QuantLib drops the final lattice step on some expiries | American below European on one lattice on 54 of 730 expiry days at 100 steps (worst −4.0e-2), 15 at 500, 7 at 1000 and 2000 | none at any step count | step count widened past the short grids, parity kept |
| Theta unreliable | 0.86 % / 13.3 % / **112 %** (puts); 0.45 % / 6.5 % / 84 % (calls) | 0.17 % / 0.51 % / 7.6 %; 0.09 % / 0.29 % / 1.4 % | mean of the engine's native theta on the expiry lattice and one a day shorter |
| Charm is noise | 21 % / 578 % / **94 300 %**; 12 % / 162 % / 30 674 % | 0.97 % / 4.5 % / 18.6 %; 0.81 % / 3.9 % / 13.2 % | difference of the same two lattices' native deltas |
| Gamma biased by the 3-tick stencil | 3.1 % / 8.2 % / 10.3 %; 5.0 % / 10.6 % / 10.8 % | 0.09 % / 0.39 % / 0.61 %; 0.09 % / 0.30 % / 0.63 % | second difference over two lattices that share the base lattice's nodes |
| Delta 10× noisier than available | 0.12 % / 0.91 % / 2.1 %; 0.06 % / 0.97 % / 2.2 % | 0.012 % / 0.043 % / 0.25 %; 0.005 % / 0.093 % / 0.40 % | the engine's native delta |
| American vanna and volga unusable | vanna 12 % / 56 % / 178 %, volga 44 % / 93 % / 221 % (puts); 12 % / 90 % / 314 % and 99 % / 149 % / 1 015 % (calls) | 0.12 % / 0.50 % / 8.9 % and 0.11 % / 0.59 % / 3.9 %; 0.08 % / 0.23 % / 0.53 % and 0.06 % / 0.49 % / 76 %* | finite-difference solver, 800 × 400 grid |
| European vanna and volga from finite differences | vanna 0.3 % / 8.7 % / **196 %**, volga 0.008 % / 3.4 % / 189 % (144 cases) | exact | closed form |
| `/impliedvol` rejects the service's own `/greeks` price | 400 on 2 of 20 calls priced at their floor | solves (0.0999 for a 10 % input) | a lattice-error tolerance in the floor check |
| One-day PnL residual, time move only | p90 2.0e-3, max 3.8e-2 per unit | p90 3.8e-4, max 1.8e-3 | follows from theta |
| Cost of an American Greeks call | 50–58 ms at 500 steps, 854 ms at 2000 | 10–11 ms, 112 ms | 8 lattice builds instead of 18, none at 2N |

\* The 76 % is one call whose true volga is about zero (30 days, σ 10 %, K/S 0.85); as a fraction of the volga scale at that maturity the worst error is 0.76 %.

The same grid on the JR engine: delta 0.095 / 0.84 / 1.6 % → 0.004 / 0.07 / 0.57 %, gamma 4.2 / 9.3 / 10.9 % → 0.12 / 0.20 / 0.40 %, theta 0.41 / 3.7 / 14.9 % → 0.11 / 0.56 / 1.4 %, charm 17.9 / 47.4 / 235 % → 0.38 / 3.4 / 6.5 %. Prices are unchanged: median 4.3e-4, p90 5.4e-3, max 2.1e-2 on a spot of 100. European `/greeks` output is bit-identical to 3.5.0.

Also verified unchanged: XML and JSON response shape, independence of price, theta and charm from the business calendar, the one-day band (theta = intrinsic − price, charm = 0 the day before expiry), and the no-arbitrage checks on the lattice (bounds, monotonicity, convexity, put-call parity).

## Open problems

| # | Problem | Severity | Needs owner approval |
|---|---|---|---|
| 1 | Greeks are unreliable within the lattice's resolution of the early-exercise boundary | medium | no, but no cheap fix is known |
| 2 | Vega and rho are still differences of separately centred lattices | low–medium | yes — changes reported values |
| 3 | The price's lattice ripple dominates the PnL residual under spot moves | low | yes — engine change |
| 4 | The CRR lattice price can sit below the analytic European value | low | documentation |
| 5 | CRR is biased at low volatility without failing | low | message or documentation |
| 6 | Short-dated theta carries a 0.3 % quadrature bias | low | no cheap fix |
| 7 | Long-dated American options are coarse at the default | low | documentation |
| 8 | `bump_spot_rel` is accepted and ignored | cosmetic | API cleanup |

All American figures below are at the default 500 steps against a finite-difference reference that uses no lattice, on S = 100, r = 5 % unless stated.

### 1. Early-exercise boundary — medium

Theta and charm switch from the native estimator to the one-day difference of the two lattice prices when the time value is within four lattice price-noise units (`S·σ²·Δt`) of zero or either day's lattice prices at the exercise value; an option the lattice prices at its exercise value reports delta = ±1 and every other Greek as 0, which is exact.

- **Measured.** A 720-case sweep around the boundary (K/S 0.70–1.50, 7–365 days, σ 10–50 %): theta error median 9e-6, p90 6.4e-5, p99 2.5e-4 per day; charm median 2e-6, p90 5.6e-5, max 2.0e-3. The relative theta error reaches 54 % where the true theta is a few 1e-4. The case that motivated the rule — put S 100, K 110, 30 days, σ 20 %, one day from its exercise boundary — reports theta −8.5e-5 against −1.9e-4 from finite differences; the plain native estimator gave +1.6e-3 there and 3.5.0 gave −3.4e-4.
- **Cause.** The native theta is the Black-Scholes PDE evaluated with the lattice's delta and gamma; near the boundary its gamma straddles the kink of the exercise decision. The finite-difference solver's delta and gamma are unreliable on the same line, so charm there cannot be pinned better than about 1e-3 by either method.
- **Also the price.** The lattice pins an option to its exercise value up to about a day early: the same put with 31 days is worth 8.0–8.7e-4 over intrinsic (finite differences and a 20 000-step lattice) and the 500-step lattice says 8.5e-5 (0.007 % of the price).
- **Outlook.** A finer grid near the boundary is the only remedy; it is not a stencil question.

### 2. Vega and rho — low–medium

- **Measured.** Vega 0.28 % / 1.4 % / 4.9 % (puts), 0.44 % / 1.6 % / 5.0 % (calls); rho 0.10 % / 0.39 % / 5.3 % (puts), 0.03 % / 0.13 % / 1.0 % (calls). The widest rho errors sit at the boundary (item 1).
- **Cause.** The binomial engine exposes no native vega or rho, so both remain central differences of two lattices whose nodes realign as σ or r changes. The vol bump was widened from 0.1 to 0.5 vol-points in 3.6.0, which took vega's p90 from 3.5 % to 1.4 %; widening further trades the ripple for truncation.
- **Outlook.** Read both from the finite-difference solver, as vanna and volga now are (about 70 ms per state), or accept.

### 3. Price ripple and PnL residuals under spot moves — low

- **Measured.** For a pure one-day time move the residual of `/pnl_attribution` fell from p90 2.0e-3, max 3.8e-2 to p90 3.8e-4, max 1.8e-3. For a 1 % spot move with a day of decay it did not move: median 7.9e-4 → 9.5e-4, p90 7.1e-3 → 7.5e-3, max 2.7e-2 → 1.3e-2. Measured against exact prices, the part of that residual owed to the Greeks fell six-fold (median 6.3e-4 → 1.0e-4); what is left is the difference of two lattice prices whose strike sits at different points of the alignment ripple (the worst case, an at-the-money one-year call at σ 50 %: residual +1.3e-2, of which +1.3e-2 is price noise).
- **Outlook.** Needs a lattice that does not recentre with the spot (a strike-centred tree) or an average over two step counts — a change of pricing engine.

### 4. Lattice price below the analytic European value — low

The price carries the same alignment ripple as the Greeks did: its error changes sign with the strike's position between the nodes. In 1 641 checks (calls and puts, K = 100, S 60–140, q 0 or 4 %, σ 8–60 %, 0.05–10 years, 500 steps) 405 lattice prices were below the European closed form, nearly all of them calls: worst −5.1e-3 at one year and σ 25 % (0.005 % of spot), −1.3e-2 at one year and σ 60 %, −3.4e-2 at ten years and σ 8 %, −0.12 at ten years and σ 60 % (0.084 % of spot); the largest put shortfall is −1.6e-3. On about as many strikes the lattice is above. CRR also matches the drift only to first order, which adds a smaller one-sided negative bias of about `½·(r − q − b)²·S·T² / N` (2.5e-4 in the one-year case). American never falls below European *on its own lattice*, which is the arbitrage condition. Both effects shrink as 1/N.

### 5. Low volatility on CRR — low

CRR's up-probability leaves [0, 1] once σ is below about `|r − q − b|·√Δt` (0.22 % for r = 5 %, one year, 500 steps). There the request fails with a message that names `binomial_jr` or more steps. Within about five times that limit CRR does not fail but is biased low: a call at the forward, r = 5 %, one year, 500 steps prices −55 % at σ = 2.5 %, −11 % at 5 %, −2.6 % at 10 % and −0.7 % at 20 %; JR is within 0.05 % at every one of them.

### 6. Short-dated theta — low

Theta is the mean of the instantaneous theta at T and T − 1 day. For an option of a week or less that theta is strongly curved in time, and the two-point average is biased: a seven-day at-the-money option at σ 50 % reports −0.1991 against −0.1985 (0.31 %, 6e-4 per day). A three-point rule through T − 2 days was measured and rejected: it removes the bias at a week but amplifies lattice noise elsewhere (29 cases worse, p99 2.8 % → 7.2 %).

### 7. Long-dated American options — low

Price error −0.035 % at 10 years, −0.11 % at 30, −0.32 % at 50, −0.45 % at 100 against a Richardson-extrapolated lattice (the time step is 0.2 years at 500 steps and 100 years). The low-steps warning fires and now names the count to use (1 500 at 30 years). Raise `steps` beyond about 20 years.

### 8. `bump_spot_rel` — cosmetic

Accepted on every endpoint and no longer read: delta, gamma, theta and charm do not depend on it. It should be withdrawn at the next major version.

---

**Not tracked here because they are by design:** whole-day rounding of `t`, the `Following` roll of a landed expiry, the collapse of IV information deep in the money (`vega_at_iv` near 0 is the signal), the breakdown of the second-order PnL expansion for moves larger than about 0.5·σ√T, and theta as the one-day reprice rather than the instantaneous value (they differ by about 1/(4T): 3.7 % at seven days, 0.1 % at a year).

**Upstream.** The dropped step is a defect in QuantLib (1.42.1 and 1.43) and should be reported with the 357-day example in the report's checklist. The guard is verified by `tests/test_american_reference.py` over every step count 10–5000 and expiries to ten years (the widest gap it ever needs is 18 steps), so a QuantLib upgrade that changes the rounding shows up as a test failure.
