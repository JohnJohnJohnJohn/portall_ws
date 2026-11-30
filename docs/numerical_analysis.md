# DeskPricer Numerical Analysis — Models, Accuracy, Edge Cases

**Scope**: full numerical characterization of the pricing models as implemented in v3.5.0+unreleased (post-audit commits `de4f949`/`0a94821`, the 2026-10-13 remediation, and the 2026-11-30 round-3 verification). All numbers below were measured against the shipping code, not estimated. Reference oracles: an independent scipy BSM implementation (`tests/_bsm_ref.py`), QuantLib's `AnalyticEuropeanEngine`, QuantLib's `FdBlackScholesVanillaEngine` (independent of the binomial), high-step CRR self-convergence, and 60-digit decimal arithmetic for §4.3.

**Analysis rounds**: round 1 (2026-10-12) — core accuracy, convergence, IV conditioning, PnL scaling, calendar effects. Round 2 (2026-10-13) — JR engine, bump-size sensitivity, reroute Greek consistency, American PnL, verify_reprice behavior, negative-rate/carry corners, warning-threshold sweeps, 0-DTE floor quantification. Round 3 (2026-11-30) — independent verification of the round-1/2 remediation: every open register row re-measured, reroute conditions re-derived for negative rates, the American IV objective traced to QuantLib's source, and the test suite swept against a simulated clock.

---

## 1. Model inventory

| Path | Model | Role |
|------|-------|------|
| `pricing/bsm_fast.py` | Closed-form Black-Scholes-Merton (stdlib `math.erf`) | All European pricing; Americans rerouted when early exercise is provably valueless |
| `pricing/american.py` | QuantLib CRR/JR binomial lattice, bump-and-revalue Greeks | All other Americans |
| `pricing/implied_vol.py` | Europeans and rerouted Americans: QuantLib `impliedVolatility` (Brent on its built-in `AnalyticEuropeanEngine`). Other Americans: DeskPricer's own Brent over the requested CRR/JR lattice, 500 steps by default, inside the lattice's trustworthy vol window | IV inversion. **Corrected (round 3):** until 2026-11-30 the American objective was not the binomial at all — QuantLib silently substituted a default-grid FD engine (§2.6, §4.8) |
| `pricing/cross_greeks.py` | 4-point finite differences on the NPV path | vanna/volga |
| `pricing/engine.py` | Dispatch, step-count check, reroute logic | — |

**Conventions** (verified in code and tests): vega/rho per 1% point; theta/charm per calendar day (1-day revalue, forward-looking, negative for long options — sign opposite to Bloomberg display); all outputs per unit (qty=1); T floored to 1 day; ACT/365F; expiry quantized to whole calendar days with `Following` roll; default calendar Hong Kong.

---

## 2. Measured accuracy

### 2.1 European closed form — machine precision at matched T

Grid: 7 moneyness × 5 vols (5%–300%) × 5 maturities (1 day–50 yr) × call/put = 350 points, vs the scipy oracle at the *effective whole-day* T:

| Greek | Max abs error |
|-------|---------------|
| price | 2.8e-14 |
| delta | 1.6e-16 |
| gamma | 1.4e-17 |
| vega | 2.2e-16 |

The `math.erf` CDF is exact to double precision. **Any observed European "error" is a convention difference, not formula error** (see §4.1–4.2). Deep-ITM precision re-verified after the round-2 misdiagnosis correction: with the day-grid T matched, prices sit on the discounted lower bound to ~1e-10 (the CDF saturates exactly beyond |d₁|≈8.5; pinned by `TestDeepItmClosedFormPrecision`).

### 2.2 American binomial (CRR) — O(1/N) convergence, verified against an independent FD solver

ATM put (S=100, K=100, r=5%, q=1%, σ=20%, T=0.5), error vs CRR N=4000:

| N | price err | delta err | vega err |
|---|-----------|-----------|----------|
| 100 | −6.9e-3 | −7.7e-4 | −4.3e-4 |
| 250 | −2.6e-3 | +1.7e-4 | −1.9e-4 |
| 500 | −1.2e-3 | +2.4e-4 | −8.8e-5 |
| 1000 | −5.1e-4 | −9.3e-5 | −3.7e-5 |
| 2000 | −1.7e-4 | +4.3e-5 | −1.2e-5 |

Cross-check against `FdBlackScholesVanillaEngine` at fine resolution: FD(4000×2000) = 4.81801 vs CRR Richardson extrapolation 4.81807 — **agreement 6e-5**. (At coarse FD grids the FD engine itself is up to 1.1e-2 off; the binomial, not the FD reference, is the more converged method here.)

**Gamma is the weakest-converging Greek**: at ATM/moderate vol the second difference carries a persistent ≈ +1.3e-3 bias (≈ 5% relative) across N=100–2000, only shrinking at N≥4000. At σ=90% with N=150 the widened-bump gamma reads 0.0095 vs 0.0079 at N=2000 — **20% discrepancy**. See §2.7 for the bump-size dimension of the same issue. Rule of thumb: gamma from trees is good to one significant digit unless steps are high; request `steps≥2000` for gamma-sensitive work.

**Richardson extrapolation on theta/charm works for CRR**: at N=1000, theta error to the N=4000 truth improves 7.0e-7 → 1.3e-7 (5.6×). CRR theta is stable to 7 significant digits by N=500.

### 2.3 JR engine — price converges; theta/charm do not

Measured on the §2.2 benchmark: JR converges *from above* (N=250: +5.3e-3, N=1000: +1.0e-4 — faster than CRR at matched N for price). But **theta/charm oscillate without settling**: JR theta across N = 500/1000/2000/4000 reads −0.00903/−0.01377/−0.01023/−0.01153 vs CRR's stable −0.011073 (±20% swings; charm flips sign repeatedly). Root cause: the Richardson extrapolation is tuned for CRR's smooth O(1/N) error; JR's error is oscillatory and extrapolation amplifies rather than cancels. Gamma differs 11% from CRR at N=2000. **Guidance: `binomial_jr` is fine for price/vega/delta; do not trust its theta/charm/gamma.** JR's one structural advantage (register #20): valid where CRR throws negative-probability at very low vol.

### 2.4 Early-exercise behavior — correct pin and boundary

Deep-ITM pin (r=3%, q=0, T=0.25, σ=20%): at K/S=1.25 the American put prices at *exactly* intrinsic (25.000000), delta −1, vega 0 — immediate exercise. At K/S=1.11 it retains time value (11.485 vs 11.111 intrinsic, delta −0.86). Early-exercise premium grows smoothly with ITM-ness (e.g. put at r=5%: +0.19 ATM → +2.06 at K/S=1.25 → pinned beyond).

### 2.5 Reroute consistency — validated on all seven Greeks

The American→European reroute was re-verified at the Greek level (round 2): for a q+b≤0 call, the rerouted `bsm_fast` output and a N=4000 CRR tree agree to ≤ 7e-10 on price, delta, gamma, vega, **theta, rho and charm** — the calendar-day conventions are exactly aligned across both paths, not just the price.

**Corrected (round 3).** That validation was run at positive rates, and the call leg keyed on carry alone (`q + b ≤ 0`). Merton's condition also needs `r ≥ 0`: with a negative rate the strike liability accretes, so exercising an ITM call early *is* optimal. Against a N=5000 tree the rerouted price was low by 0.7 % (ATM, r=−1 %, T=1), 1.1 % (K/S=0.8) and 9.2 % (K/S=0.8, σ=10 %, T=5); for K/S=0.6, σ=10 %, T=5 it returned 37.05 against a 40.00 intrinsic. The conditions are now `q + b ≤ 0 and r ≥ 0` (calls) and `q + b ≥ 0 and r ≤ 0` (puts — extended from `r ≈ 0`; there the early-exercise premium is *exactly* 0 on 10,790 same-lattice American−European comparisons, and large just outside the region). The valid call region was re-checked by convergence: tree − closed form shrinks with ratio ≈ 2.0 per step doubling towards zero.

### 2.6 Implied volatility

Round-trip (price at v₀ with the model, then invert), European analytic:

| case | IV error |
|------|----------|
| m=1.0, v₀=20% | +3.7e-9 |
| m=0.6, v₀=80% | +1.5e-8 |
| m=0.85, v₀=40% | −4.3e-6 |
| m=1.2, v₀=15% | −1.7e-5 |
| m=1.5, v₀=5% | **+2.8e-2 (2.8 vol-points!)** |

The last row is not a solver failure — see §4.4 (conditioning). American tree round-trip: 1.7–2.8e-4 across steps 500–3000. `verify_reprice` false-rejection risk measured at zero across 24 low-step American solves (min steps=10): the hybrid tolerance (50×accuracy, floored at 0.1% of target) is generous enough to absorb tree noise everywhere probed.

**Round-3 findings — both measurements in the paragraph above are misleading for the American path.**

- *`/greeks` → `/impliedvol` did not round-trip for rerouted Americans.* `/greeks` prices a zero-dividend call on the closed form; `/impliedvol` inverted it against a ≥500-step tree. On the plainest case (S=K=100, q=0, r=5 %, T=1, σ=20 %) the tree priced 0.0108 below the closed form — just outside the 0.1 % reprice tolerance — and the service rejected its own price: HTTP 400 at default steps and at `steps=501`. The 24 solves above were tree→tree, so they could not see it. The IV objective now applies the same reroute: the two endpoints are bit-identical and round-trip to the Brent accuracy (8.6e-6 at the default 1e-4; 5e-9 at 1e-6), in 2–4 ms instead of a tree solve.
- *The American objective was never the binomial.* `VanillaOption::impliedVolatility` builds its own engine ("engines are built-in for the time being" in QuantLib's source): for American exercise `FdBlackScholesVanillaEngine(process)` with **default arguments**. Measured on an ATM American put (r=5 %, q=1 %, T=1) priced at its true 20.000 %: solved IV = 0.200171466 for `binomial_crr` *and* `binomial_jr`, for `steps` 10 / 500 / 5000 alike — while `/greeks` returns 6.362830 (CRR) vs 6.373341 (JR) for the same option. `npv_at_iv` is the only output that depends on `engine`/`steps`. The "1.7–2.8e-4 across steps" above and the "at least 500 binomial steps for the solver to converge" rationale in the code both describe the `npv_at_iv` reprice, not the solve. `IV_SEED_VOL` is likewise unused: QuantLib starts Brent at the bracket midpoint.
- *Accuracy of the shipped objective.* Solved IV against the true vol when the market price *is* the converged value (CRR N=20000), in vol-points (+ = overstated), with latency per solve:

| objective | ATM put T=1 | ATM put T=5 | ITM put T=5 | OTM call T=0.1 | worst | latency |
|-----------|------------|------------|------------|---------------|-------|---------|
| **FD 100×100 (shipped)** | +0.020 | +0.044 | +0.091 | −0.040 | **0.091** | 7 ms |
| CRR at `/greeks`' adaptive steps (200 / 100 / 2000) | +0.019 | +0.034 | +0.033 | +0.005 | 0.034 | 1–3 ms |
| CRR 500 (the IV path's documented floor) | +0.008 | +0.007 | −0.002 | +0.026 | 0.026 | 16 ms |
| CRR 2000 | +0.002 | +0.002 | 0.000 | +0.005 | 0.005 | 221 ms |
| FD 400×200, 10 damping steps | +0.007 | +0.013 | +0.024 | −0.012 | 0.024 | 52 ms |
| FD 2000×1000 Crank–Nicolson | +0.001 | +0.002 | +0.004 | −0.001 | 0.004 | 1.0 s |

(An ATM call, q=3 %, T=5, σ=10 %, reads −0.010 / +0.035 / +0.007 / +0.002 / −0.002 / 0.000 across the same six objectives.) The shipped objective's *price* is too low wherever the option has time value, so it **overstates** American IV by 0.02–0.09 vol-points on ATM/ITM cases and understates short-dated OTM ones by up to 0.04. A binomial objective at ≥ 500 steps is 3–10× more accurate at the same latency. **Resolved the same day — owner decision: option (a), binomial, 500 steps as the default solve.** Implementation and measured limits in §4.8.

### 2.7 Bump-size sensitivity (American, N=4000)

Varying `bump_spot_rel`: delta stable to ~1e-4 over [0.001, 0.02], drifts −3.8e-3 at 0.05 (FD truncation). Gamma is **bimodal in bump size**: bumps ≤0.005 engage the sub-tick widening (h≈0.67, gamma ≈ 0.0324) while the default 0.01 runs the fine path (h=1.0, gamma ≈ 0.0308) and larger bumps truncate toward 0.0300 — a ≈7–8% total spread that is lattice geometry, not model disagreement. Vol bump insensitivity is excellent: vega/theta change <2e-5 across `bump_vol_abs` ∈ [0.0005, 0.01]. Conclusion: the default bumps are well chosen for delta/vega/theta; gamma inherits the §2.2 caveat regardless of bump.

### 2.8 PnL attribution residual scaling

European call (round 1, 1 day, backward): −0.2% of PnL on 1% moves, −1.4% on 5%, −4.7% on 10% spot+5 vol-pts, −15% on 20%+10pts. Cross-greeks changed large-move residuals by <0.5pt of PnL (residuals are third-order *spot* terms).

American put (round 2, N=2000, adverse spot moves): +2.5% (1% move), +4.8% (5%), **+14.5% (10%)** — larger *relative* residuals than the European case because the actual PnL shrinks against the move direction for a long put; `method=average` improves the 10% case to +12.7%. Absolute residuals stay ≤ 0.23 on a ~100-spot underlying. Expected use: daily marking, modest moves.

### 2.9 Cross-greeks

European vanna/volga vs analytic: |err| ≤ 2e-5 (≤ ~0.5% relative). **American volga at low steps is unreliable**: at N=500 volga reads −0.119 vs −0.000027 at N=2000 (4000× off — lattice noise). American vanna is stable. A warning is logged below 2000 steps (register #15).

### 2.10 Timing (timeout relevance)

Full Greeks at N=5000: **0.86 s per leg** (N=1000: 0.12 s). A 500-leg American book at 5000 steps ≈ 7 min in one worker task vs the 60 s default timeout → `503 PRICING_TIMEOUT` (documented in docs/api.md). At the flat 500-step default (2026-11-30): **≈55 ms per leg** with full Greeks, flat across maturities; a 500-leg American book ≈ 23 s in one task (fits the timeout), ≈ 92 s at `steps=1000` (→ 503).

---

## 3. Strengths

1. **European path is exact** — machine-precision closed form; no discretization, no engine state.
2. **Two independent engines agree** — binomial (Richardson-extrapolated) and finite-difference cross-validate to 6e-5 on Americans.
3. **Reroute is validated at Greek level** — all seven outputs match a high-step tree to ≤7e-10 including the calendar-day theta/charm conventions (§2.5). Round 3: the call condition was missing its `r ≥ 0` leg and the put condition was narrower than it need be; both now provably correct.
4. **Honest failure modes** — no-arb pre-checks (T-grid-aligned, the tighter of intrinsic and the European floor, negative-rate/carry aware), solver-bound errors, reprice verification, non-finite guards, ill-conditioning and lattice-noise warnings — the conditioning measure also reported to clients as `vega_at_iv`. Round 3 found and fixed the gaps: 20 HTTP 500s on `s / k` underflow, silently wrong American theta in the (1, 1.5]-day band, a self-inconsistent `/greeks` → `/impliedvol` round-trip, and an arbitrary IV for `price = 0`.
5. **Consistent, documented conventions** — per-unit outputs, calendar-day theta, 1% Greeks, verified by 403 tests including property and golden fixtures — now independent of the wall clock (§4.9).
6. **Well-chosen numerical defaults** — the flat 500-step default keeps American price error ≤ 1.6e-3 against a converged reference (worst case over the golden set; the old adaptive default's worst was 4.6e-3); bump defaults validated insensitive for delta/vega/theta (§2.7); CRR Richardson demonstrably effective.

---

## 4. Weaknesses, limits, and root causes

### 4.1 T is quantized to whole calendar days — price is a step function of `t`

`expiry_from_t` rounds `t·365` to the nearest whole day (floor 1). Consequences, measured:

- **Granularity step**: an ATM σ=60% option at t=1.5d reprices from 0.63 to 0.89 as t crosses the rounding boundary — a **0.26 jump (~42%)**.
- **0-DTE floor**: for true intraday t the 1-day floor *adds* value: ATM σ=30% call, floor(1d) = 0.632 vs true 0.36 at t=8h, 0.13 at t=1h, ~0 at t=0. Sub-day decay is invisible to the model — callers must supply live spot/IV that already reflects it (documented 0-DTE workflow).
- **Friday expiry roll**: t=1/365 on a Friday prices at 3 calendar days on all four business calendars (HK/NYSE/US-settlement/UK measured identical); ATM σ=30% 1-day call gains +0.46 (**+74%**). The >20% discrepancy warning fires.
- A caller passing t at a different day-count than ACT/365 silently lands on a different expiry.

### 4.2 Theta/charm are day-revalue conventions, not analytic derivatives

The 1-day revalue theta differs from analytic θ/365 by +3e-5…+1.4e-4/day (second-order/day-grid effects — both "correct" under their definitions). In the ≤1.5-day band theta is `intrinsic − price`, charm 0 — consistent but convention-discontinuous across the band edge.

### 4.3 Deep-ITM closed-form precision — corrected on re-measurement

**Original diagnosis (wrong)**: "cancellation below the lower bound" at d₁ ≥ +10, with ITM-via-parity proposed. **Re-measurement**: the deviation was the probe comparing day-grid prices against raw-`t` bounds. The corrected fact: beyond |d₁| ≈ 8.5 the double-precision CDF saturates exactly, the two large terms cancel *exactly*, and the price equals the discounted forward to ~1e-10. A parity prototype measured as a no-op and was removed. Deep-ITM BSM in double precision is well conditioned.

**Round-3 confirmation (60-digit decimal arithmetic).** At the day-grid T (183/365) the true time value is 1.77e-2 at d₁ = 2.66 and 6.36e-7 at d₁ = 5.05, and the double-precision closed form reproduces both exactly; at d₁ ≥ 9.9 the true value is ~1e-23, i.e. below any float. The round-1 numbers (−3.5e-4 at K/S = 0.25, −9.6e-4 at K/S = 0.1) are reproduced *to the digit* by (day-grid price) − (bound at raw t = 0.5). Closed, no code change.

### 4.4 IV inversion conditioning collapses deep-ITM (fundamental, not a bug)

dIV/dPrice = 1/vega. Measured (put, T=0.225, σ=20%): K/S=1.0 → one cent of price error = 0.05 vol-points; K/S=1.25 → 0.7; **K/S=1.41 → 26; K/S=1.67 → 6.4e4**. Demonstrated: 3 cents of price span solved to IVs 29.0%/26.1%/22.0% with zero reprice residual. Deep-ITM IVs carry no vol information regardless of solver quality. Mitigations in place: structured `ill-conditioned` warning (vega < 0.01/1pt) and the api.md caveat. **Threshold note (round 2)**: the warning also fires on legitimately-quoted short-dated OTM options (measured: 10–15% OTM puts, σ≤20%, T=0.1) whose vega genuinely sits at ~0.008–0.01 — the flag means "ill-conditioned", not "garbage data"; tune to 0.005 if it proves noisy in practice.

**Exposed to clients (round 3, owner-approved).** Every `/impliedvol` response now carries `vega_at_iv` (per 1 vol-point, additive output), so the test is the caller's to make. Building it closed a gap in the flag itself: the warning had used a *BSM* vega estimate for every path, which reads ≈0.07 for an American sitting at its early-exercise value — true vega 0 — and let it through unflagged (K=130 put, S=100, r=5 %, T=1, priced at exactly 30). Tree-priced Americans now report the lattice's own vega (central difference, 0.1 vol-point bump), which is 0 there and within 0.1 % of the BSM value on an ordinary ATM put (0.37785 vs 0.37760).

### 4.5 Tree Greeks at low steps

Gamma bias ≈5% at moderate N and bump-dependent (§2.2, §2.7); American volga noise at N<2000 (§2.9); **JR theta/charm unreliable at all step counts** (§2.3). Mitigation is `steps` (and engine choice), at linear cost.

### 4.6 Known soft spots (documented, accepted)

- PnL attribution is a second-order Taylor product; relative residuals grow on adverse moves / large jumps (§2.8).
- Portfolio aggregate is a linear sum across possibly-divergent underlyings (warns at >5%).
- 500 American legs at high steps exceed the 60s worker timeout (§2.10); at the default they take ≈ 23 s.

### 4.7 American theta/charm when expiry is valuation + 1 (fixed)

The European path takes an intrinsic fallback when `expiry_date − 1 ≤ valuation_date` (register #1). The American path tested the *input* `t` instead — and `t` is already floored at one day — so the (1, 1.5]-day rounding band built an `AmericanExercise(d, d)`: a zero-maturity tree that QuantLib prices at 0. The one-day revalue then read `price_t1 = 0`, `delta_t1 = 0`, i.e. `theta = −price` and `charm = −delta`. Measured (Monday valuation, 200 steps): deep-ITM put K=125 theta −25.0 / charm +1.0 (correct: 0 / 0); ITM call K=80 theta −20.005 (correct: −0.005); ATM charm ±0.496 (correct: 0). 156 of 180 engine × step × moneyness configurations were off-convention. The existing boundary test never saw it because its "American" call carries no dividend and is rerouted to the closed form. Root cause: the branch keyed on the input rather than on the effective expiry. Fixed; 180/180 on-convention, continuous with the ≤ 1-day branch.

### 4.8 The American IV objective (resolved: binomial, 500 steps by default)

The finding (§2.6): `/impliedvol` documented `engine` and `steps` for Americans but solved on `FdBlackScholesVanillaEngine`'s default 100×100 grid, overstating IV by 0.02–0.09 vol-points. It was an engine decision under AGENTS.md "ask first", so it was recorded and put to the owner, who chose to solve on the requested lattice. What shipped, and what building it turned up:

- **Objective.** `compute_implied_vol` drives a live vol quote and runs its own `ql.Brent` over the requested CRR/JR engine. Europeans and rerouted Americans still use QuantLib's `impliedVolatility()` (its built-in engine there *is* the analytic one). `npv_at_iv` is repriced on the very lattice that was inverted, so it is a true residual (≈1e-5) rather than an FD-vs-tree gap.
- **Steps.** 500 by default, `steps` honoured as given — since the same day the *same* parameter as on `/greeks` (see below). An earlier draft used max(adaptive, 500) (mean 66 ms vs 17 ms) and a later one raised explicit values below 500 to 500; both are gone. Error against a CRR-20000 reference at the default: +0.007 vol-points (ATM put, T=1), +0.006 (T=5), −0.002 (ITM put K=130, T=5), +0.026 (OTM call K=130, T=0.1). Convergence with steps, ATM put at its true 20 %: 0.200041 / 0.200019 / 0.200008 / 0.200002 at 500 / 1000 / 2000 / 5000; JR differs (0.199991 at 500). Latency ≈12 / 45 / 190 / 1200 ms at 500 / 1000 / 2000 / 5000 steps (~15 tree builds per solve).
- **Consistency.** A `/greeks` price inverted with the *same* engine and steps recovers the input vol to ≤ 0.003 vol-points, from 5 weeks to 100 years.
- **Lattice validity is an interval, not a half-line** (mapped on the installed wheel; its source tag no longer matches the binary). CRR throws "negative probability" below ≈`|r−q−b|·√(T/N)`·(1 + ~0.6·|r−q−b|·T/N) and again once the per-step jump `σ·√(T/N)` reaches ≈2. The solver clamps its bracket to `[1.05·|r−q−b|·√dt, 0.25/√dt]` and walks an end further in if the tree is still undefined there.
- **Trustworthy window.** The tree's own error grows with the per-step jump `j = σ·√(T/N)`: within ~0.1 % of an 8× finer reference up to j ≈ 0.10–0.15, then −0.7 % (j=0.20), −1.25 % (0.25), −2 % (0.30), −4 % (0.40) where early exercise is active. Past j ≈ 1 its price can even *fall* as σ rises, which would hand Brent a second, meaningless root. The bracket top is therefore capped at `j = 0.25` (`IV_LATTICE_MAX_JUMP`): at 500 steps ≈560 %/√T, i.e. 250 % at 5 y and 102 % at 30 y. A price above it is refused with the window in the message ("…this lattice resolves [lo, hi] at N steps, raise steps to widen it"); the window widens ∝ √steps.
- **Root backstop.** A non-finite objective *inside* the bracket can derail Brent's sign logic and make it return a value that is not a root — seen with `verify_reprice=false`: an "IV" of 3.155 repricing to 32.9 against a target of 100. The solver now verifies every root it returns (residual within 5 % of target) and otherwise fails as "not bracketed". With cap and backstop in place, 0 of 1120 extreme American IV requests returned a 5xx and none returned a non-root.
- **Boundary behaviours.** An American priced exactly at its early-exercise value has no unique vol — the lattice values it at intrinsic for every σ up to the exercise threshold (≈23.6 % for a K/S = 1.3 put, r = 5 %, T = 1) — and solves to the lattice's minimum vol; a near-zero OTM price does the same (price → 0 implies σ → 0).

`engine` and `steps` now mean what the API reference says. The vestigial `IV_SEED_VOL` (never a solver start) was removed.

### 4.9 Wall-clock-dependent tests (fixed)

Nine tests called QuantLib-backed engines directly with hard-coded valuation dates and never aligned QuantLib's global evaluation date. Once today passed the expiry, every reprice was an expired 0: one test was failing on the day of this review (gamma 0.00000), two failed whenever their file ran alone (passing in the full suite only because an earlier test leaked a favourable date), and six more were due within the year — a simulated-clock sweep of the unpatched suite gave 8 failures at +30 days and 9 at +400. One test set the date permanently and never restored it, which is what made the others pass by accident. A session fixture now restores the evaluation date after every test and each affected test syncs it explicitly; the same sweep is clean from today to +100 years (403 passed at every offset).

---

## 5. Edge-case & failure register

Historical bugs (fixed) are marked ✦; round-2 findings are marked ●; round-3 findings are marked ▲.

| # | Condition | Behavior | Status |
|---|-----------|----------|--------|
| 1 | t ∈ (1, 1.5]/365 and valuation+1 is a business day | European: was `ZeroDivisionError` → 500; now intrinsic-theta fallback. **American (round 3): was silently `theta = −price`, `charm = −delta` (θ = −25.0 on a put pinned at intrinsic 25); now the same fallback** (§4.7) | ✦ fixed |
| 2 | American put, r≈0, q+b<0 | Was: rerouted to European, underpriced ~1.4%. Now: tree | ✦ fixed |
| 3 | Empty optional query params (`b=`, `valuation_date=` …) | Was: 422. Now: defaults apply | ✦ fixed |
| 4 | Price below American intrinsic but above discounted European floor (HKEX settlement family) | Clean 400 naming the intrinsic bound ("lower bound 23.200000"). **Round 3 (owner-approved):** the 400 now adds the remedy, and `european_fallback=true` (default `false`, so existing callers are unchanged) solves the price as a European with `meta.fallback=european` — the HKEX print is a 35.9 % European vol | fixed (diagnosis + opt-in labelled fallback) |
| 5 | Deep-ITM target near the intrinsic floor, caller's t not on the day grid | Pre-check discounts at day-grid T. **Round 3: the American branch used bare intrinsic, so calls with carry < r and puts with carry > r (e.g. 10 % ITM call, r=3 %, q=0, price 11 vs floor 12.66) still got the generic message. Lower bound is now max(intrinsic, European floor); the message quotes the day-grid T** | ✦ fixed |
| 6 | price ≤ 0 or outside no-arb bounds; v/s/k ≤ 0; NaN/inf; t > 100y | `price = 0` → IV 0, deterministically (round 3: the solver returned 1e-06, 0.0334 or a 400 — see #17); otherwise clean 400/422, the bounds message naming the bound violated | by design |
| 7 | IV solving to >200% | Solve + structured warning | by design |
| 8 | vega at solved IV < 0.01/1pt | Solve + `ill-conditioned` warning (fires on legitimately-quoted low-vega options too — see §4.4). Round 3: also reported to the caller as `vega_at_iv`; for tree-priced Americans it is the lattice's own vega, so an option pinned at its exercise value (was missed: BSM estimate ≈0.07) is now flagged | by design; exposed |
| 9 | s/k underflows to 0 (e.g. k = 1e308, s = 1e-300), σ = 1e10, T = 99.9y | Was: **HTTP 500** — `log(s / k)` raised `ValueError` (not a `RuntimeError`) in `bsm_fast` and in the round-2 conditioning check; 20 of 192 probed extreme inputs. Now 200 with finite outputs (`rho` null where k·t overflows — #10) | ▲ fixed |
| 10 | Non-finite Greek (theoretical) | XML empty element / JSON null, no crash | by design |
| 11 | leg ids with XML-special or control characters | Sanitized; XML parses | by design |
| 12 | Friday/weekend expiry | Following roll extends T (§4.1) + discrepancy warning | documented |
| 13 | t granularity < 1 day | Whole-day rounding; 0-DTE floor adds up to the full day's time value (§4.1) | documented, test-pinned |
| 14 | `steps=500` explicitly | Was: interpreted as the "not overridden" sentinel, so adaptive steps (100–2000 by maturity) applied and a `/greeks` price and a default `/impliedvol` solve disagreed by up to 0.03 vol-points. Now (owner decision, 2026-11-30): an ordinary request for 500 steps; the adaptive picker is gone from every endpoint and `meta.effective_steps` is no longer emitted | fixed |
| 15 | American cross-greeks, steps < 2000 | Volga is lattice noise; warning logged — **only when a lattice is actually built** (round 3: it also fired on Americans rerouted to the closed form, i.e. every zero-dividend call) | ▲ fixed |
| 16 | Cross-greeks with v ≤ bump_vol_abs | 422 at schema level (stricter than the runtime 50% cap; with the default bump it only rejects ≤ 0.1 vol-points of vol) | documented |
| 17 | `price=0` | IV = 0, `npv_at_iv = 0` — explicit boundary solution (was solver-dependent: 1e-06 for an OTM call, 0.0334 for an OTM put, 400 for an American) | ▲ fixed |
| 18 | 500-leg American book | At the 500-step default ≈ 23 s in one task (60 s timeout): fits. At `steps=1000` ≈ 92 s → 503; at 5000 ≈ 7 min → 503 | documented |
| ●19 | **Negative rates or negative carry: American IV upper bounds are wrong** | `upper = K` (put) / `S` (call) is only model-free when r ≥ 0 / carry ≥ 0. Measured: r=−1, q=5 ATM put truly prices at 156.96 (K=100); b=−0.5 deep-ITM call at 123.61 (S=100) — both **legitimately solvable prices rejected** as "above the no-arbitrage upper bound 100.000000" | ▲ fixed — `upper = max(K, K·df_r)` / `max(S, S·df_qb)`. Verified: put r=−100 %, q=500 %, T=0.5 at 160 → 200 (iv 3.53); negative-carry calls above S → 200 |
| ●20 | CRR at very low vol (v ≲ 0.002 with drift) | Negative branch probability → clean 400 "Pricing failed for the given inputs" at *any* step count; JR prices the same case fine | workaround: `engine=binomial_jr`; message could name it |
| ●21 | JR engine theta/charm | Oscillate ±20% across N; Richardson is CRR-tuned (§2.3) | documented guidance |
| ●22 | Negative effective carry (b<0 or q<0) | delta can legitimately exceed ±1 (measured +1.182 at b=−0.5): delta bound is e^{−(q+b)T} | by design — do not alarm when \|delta\|>1 with negative carry |
| ●23 | r=−1, q=5 ATM put | Prices at 157 > K — correct (negative rates invert the classic put≤K bound) | by design (cf. #19) |
| ●24 | Intraday t (0–8h) | Priced at the 1-day floor: +0.27…+0.63 of extra value at ATM 30% (§4.1) | documented 0-DTE convention |
| ▲25 | American call, r < 0, carry ≤ 0 | Was rerouted to the European closed form: underpriced 0.7 % (ATM, r=−1 %, T=1) to 9.2 % (K/S=0.8, σ=10 %, T=5), and below intrinsic for K/S=0.6 (37.05 vs 40.00). Now priced on the tree; the reroute requires r ≥ 0 (§2.5) | ▲ fixed |
| ▲26 | American put, r < 0, carry ≥ 0 | Now rerouted to the closed form (was tree): the strike is worth more received later, so the European put dominates exercise at every node — premium exactly 0 on 10,790 same-lattice pairs | ▲ changed |
| ▲27 | A `/greeks` price fed to `/impliedvol`, rerouted American (any zero-dividend call) | Was HTTP 400 at default steps ("Solved NPV 10.439796 deviates from target 10.450584 by more than tolerance 0.010451"): `/greeks` used the closed form, `/impliedvol` a ≥500-step tree. The IV objective now reroutes too — bit-identical to the European IV | ▲ fixed |
| ▲28 | `/impliedvol` with `engine` / `steps` on a non-rerouted American | Was: neither changes `implied_vol` — QuantLib's `impliedVolatility` ignored the engine and solved on a built-in FD 100×100 grid; IV overstated by 0.02–0.09 vol-points on ATM/ITM. Now: solved on the requested lattice, 500 steps by default (owner decision; §4.8) | ▲ fixed |
| ▲29 | Tests pricing directly with hard-coded past dates | Wall-clock dependent: one failing, two failing in isolation, six latent (§4.9). Fixed; simulated-clock sweep clean to +100 y, every file green alone | ▲ fixed |
| ▲30 | Lattice IV bracket reaching a large per-step jump (`σ·√(T/N)` ≳ 0.3) | The tree's price error grows to several % and eventually *falls* as σ rises, handing Brent a second, meaningless root (seen at T = 100 y). Bracket top now capped at `σ·√(T/N) = 0.25`; a price above it is refused with the window and the remedy | ▲ fixed |
| ▲31 | Non-finite objective inside the bracket (lattice overflow) with `verify_reprice=false` | Brent's sign logic derails and it returns a non-root (100 y call, r = −100 %: "IV" 3.155 repricing to 32.9 vs a target of 100). Every returned root is now verified (residual ≤ 5 % of target); with verification on this was already a 400 | ▲ fixed |
| ▲32 | `/greeks` default step count ≠ `/impliedvol`'s | Was: `/greeks` used 100–2000 adaptive steps and `/impliedvol` 500, so a `/greeks` price inverted by a default IV solve was off by the lattice's error (≤ 0.03 vol-points). Now: 500 flat on every endpoint, `steps` as given; a `/greeks` price inverts back to the input vol at the default and at any explicit `steps` (≤ 0.002 vol-points from 10 to 2000 steps) | fixed (owner decision) |
| ▲33 | American golden fixtures recorded at the old adaptive default | Re-validated against a converged reference (N = 20000 / 40000, Richardson) before regeneration: at 500 steps the price error is ≤ 4.3e-4 at 7–30 dte, ≤ 1.2e-3 at 90 dte, ≤ 1.5e-3 at 365 dte; the old values' worst was 4.6e-3 (the old default was closer at ≤ 30 dte, where it used 2000 steps). Regenerated from the new default | fixed |

---

## 6. Recommendations (post round 3)

1. **Done (2026-11-30): American IV is solved on the requested lattice** (§4.8), and `steps` is now one parameter with one default on every endpoint — 500, used as given — so a `/greeks` price and a `/impliedvol` solve share a lattice at the default and at any explicit `steps`. The former adaptive picker in `/greeks` was removed by owner decision: worst American price error against a converged reference fell from 4.6e-3 to 1.6e-3, at the cost of ≈55 ms per leg flat (was 6–13 ms at ≥ 1 y, 750–785 ms at ≤ 5 weeks).
2. **Done (2026-11-30, owner-approved): the IV conditioning flag is client-visible.** Every `/impliedvol` response reports `vega_at_iv` (§4.4), an additive output, and tree-priced Americans report the lattice's own vega.
3. **Done (2026-11-30, owner-approved): labelled European fallback** for below-intrinsic American targets (#4), opt-in through `european_fallback` (default `false`).
4. **Carried over:** name the JR fallback in the low-vol CRR failure (#20); optionally tune `IV_LOW_VEGA_WARNING_THRESHOLD` 0.01 → 0.005 if noisy on real quote streams (§4.4); the `steps=500` sentinel (#14) could become `steps: int | None`.
5. **Closed, no action:** §4.3 ITM-via-parity — round 3 confirmed the round-2 correction in 60-digit arithmetic and reproduced the round-1 numbers exactly as a raw-`t` vs day-grid bound mismatch.

*Round 1: 2026-10-12. Round 2: 2026-10-13. Round 3: 2026-11-30. Probe scripts were transient and are not part of the repo. Re-measure when pricing-layer constants change.*
