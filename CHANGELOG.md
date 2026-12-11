# Changelog

## Unreleased

No pricing change. Documentation brought back in line with the code, and the
distribution limited to GitHub.

### Removed

- **PyPI.** DeskPricer is no longer published on PyPI. Install from GitHub:
  the standalone executable from the Releases page, or the package from source
  (`pip install .` from a clone, or
  `pip install "deskpricer @ git+https://github.com/JohnJohnJohnJohn/portall_ws.git"`).
  The `deskpricer-mcp` command comes with the package.
- **Agent-only files.** `.cursor/rules/` (behaviour rules) and `.agent/commands/`
  (the `/cleanup` procedure), together with their references and the Cursor
  Cloud notes in `AGENTS.md`.

### Docs

- **README** rewritten against the code. The PnL example claimed that `qty=10`
  multiplied every bucket by ten: the outputs are per unit and `qty` is only
  echoed. Its theta came from an older convention, and the American accuracy
  sentence overstated the measured errors. The two conventions tables, the
  duplicated install steps and the Excel tutorial duplicated by
  `docs/excel_usage.md` are merged; configuration (command-line flags,
  environment variables) and the full error table are now in the README.
- **`docs/excel_usage.md`** gains the implied-vol, PnL and portfolio examples
  with numbers recomputed on 3.6.0.
- **`docs/mcp_quickstart.md`**: source install, example calls for all four
  tools with their results, `DESKPRICER_TASK_TIMEOUT`, and the fact that a
  schema failure returns plain text rather than the JSON error body. The
  listing-status table is removed.
- **`docs/api.md`**: request fields of the portfolio endpoint, parameter
  ranges, what `qty` and `method` do on PnL attribution, `503 PRICING_TIMEOUT`,
  and three slips in the examples (portfolio date, input order, one rounded
  digit).
- **`docs/operator_guide.md`**: configuration, running as a Windows service
  with the NSSM scripts, the MCP timeout symptom. **`docs/architecture.md`**:
  the full configuration table. **`CONVENTIONS.md`**: delta range, PnL
  `method`. **`docs/numerical_analysis.md`**: the summary sentence now matches
  its own table.

## 3.6.0 — 2026-12-11

### Changed — American numerics (round-4 numerical review)

All figures are against a finite-difference reference that shares no lattice with the pricer, over a 240-case grid at the default of 500 steps, quoted median / p90 / max. Evidence: `docs/numerical_analysis_report.md` §13. What is still open: `docs/numerical_analysis.md`.

- **The American lattice always reaches maturity.** QuantLib's binomial engine drops
  its final time step when `T/steps` rounds down in floating point
  (`N·fl(T/N) < T`), which happens on about 4.5 % of (step count, expiry) pairs —
  15 of 730 expiry days at 500 steps. On those days the American *price* was up to
  0.6 % too low and below the European value, and theta, charm and PnL attribution,
  which compare two maturities, were wrong by 50–500 %. The step count is now
  widened by 2–18 steps, keeping its parity, to the first count whose grid reaches
  the maturity; `/greeks`, `/impliedvol` and the gamma stencil all build it. The
  American value is never below the European value on its own lattice (was 54 of
  730 days at 100 steps, 15 at 500).
- **American delta, gamma, theta and charm are read from the lattice itself.**
  Delta is QuantLib's own, from the first step of the tree. Gamma is the second
  difference over the base lattice and two lattices that share its nodes, so the
  lattice's node-alignment error cancels. Theta and charm are the one-calendar-day
  change, taken from the engine's own instantaneous theta and delta on the expiry
  lattice and on one maturing a day earlier; within the lattice's resolution of
  the early-exercise boundary they fall back to the one-day difference of the
  lattice prices. Relative error before → after, puts (calls): delta 0.12 / 0.9 /
  2.1 % → 0.012 / 0.04 / 0.25 % (0.06 / 0.97 / 2.2 → 0.005 / 0.09 / 0.40); gamma
  3.1 / 8.2 / 10.3 % → 0.09 / 0.39 / 0.61 % (5.0 / 10.6 / 10.8 → 0.09 / 0.30 /
  0.63); theta 0.9 / 13 / 112 % → 0.17 / 0.51 / 7.6 % (0.45 / 6.5 / 84 → 0.09 /
  0.29 / 1.4); charm 21 / 578 / 94 300 % → 0.97 / 4.5 / 18.6 % (12 / 162 / 30 674
  → 0.81 / 3.9 / 13.2). The Richardson extrapolation over 2N steps and the
  price-only lattice path are gone.
- **An American that should be exercised now reports exact Greeks.** When the
  lattice prices an in-the-money American at its exercise value, delta is ±1 and
  theta, charm, gamma, vega and rho are 0.
- **American vanna and volga come from QuantLib's finite-difference solver**
  (800 × 400 grid), which has no lattice nodes; they no longer depend on `steps`
  or on any bump parameter. Error on puts: vanna 12 / 56 / 178 % → 0.12 / 0.50 /
  8.9 %, volga 44 / 93 / 221 % → 0.11 / 0.59 / 3.9 %.
- **European vanna and volga are the closed form.** They were finite differences
  of the price over a 1 % spot stencil, which put a one-week option's vanna 36 %
  out (error p90 8.7 % over 144 cases). `vanna_pnl` and `volga_pnl` of European
  options change accordingly; no other European output moves.
- **`bump_vol_abs` defaults to 0.5 vol-points (was 0.1).** The American vega is a
  difference of two lattices whose nodes realign as σ changes; the wider bump
  halves the error (p90 3.5 % → 1.4 %).
- **`bump_spot_rel` is accepted and no longer used.** Delta, gamma, theta and charm
  do not depend on a spot bump. It will be withdrawn at the next major version.
- **`/impliedvol` takes `/greeks`' price at the American floor.** A lattice-priced
  American whose early-exercise premium is zero is worth its no-arbitrage floor
  minus the lattice's own error; `/impliedvol` rejected that price with 400 "below
  the no-arbitrage lower bound". It is now passed to the solver, which returns the
  vol (a 10 % input reads 9.99 %; `vega_at_iv` near 0 says the price carries
  almost no volatility information) or refuses if the lattice cannot reproduce it.
- **`steps` is capped at 5 000** (was unbounded), and `bump_vol_abs` no longer has
  to be smaller than the volatility.
- **Messages.** A volatility too low for the CRR tree (below about
  `|r − q − b|·√(T/steps)`) is refused with the threshold and the remedy —
  `engine=binomial_jr` or more steps — instead of "Pricing failed for the given
  inputs", and the message says when the failing lattice was the vega's down bump.
  The low-steps warning names the step count to use.
- **Performance.** An American `/greeks` call takes ≈11 ms at 500 steps (was ≈55)
  and ≈110 ms at 2000 (was ≈850): eight lattice builds instead of eighteen.
  `/pnl_attribution` with American cross-greeks: ≈75 ms (was ≈123).

**Removed:** `RICHARDSON_MAX_STEPS`, `GAMMA_MIN_TICKS`, `GAMMA_NOISE_FLOOR`,
`AMERICAN_CROSS_GREEKS_MIN_STEPS`; `price_vanilla_npv`; the
`volatility must be greater than bump_vol_abs` validator; the cross-greeks
low-steps warning.

**What else callers see:** `steps` may be built 2–18 higher than requested;
`/impliedvol` returns 200 where it returned 400 for a floor price; `v ≤
bump_vol_abs` with `cross_greeks=true` returns 200 instead of 422; `steps > 5000`
returns 422. The XML/JSON response shape is unchanged. The American golden values
and the desk regression fixtures were regenerated.

**Docs:** `docs/numerical_analysis.md` rewritten as the state at 3.6.0 (closed
items with before/after, eight open items); `docs/numerical_analysis_report.md`
gains §13, the result of the change, and three corrections; `CONVENTIONS.md`
(gamma, theta, charm, vanna, volga, constants, numerical methods, IV floor);
`docs/api.md` (parameters, accuracy guidance, cross-greeks, and three example
blocks that showed stale values); `docs/architecture.md`; `README.md`.

**Tests:** new `tests/test_american_reference.py` compares the service with a
finite-difference oracle (`tests/_ql_american_ref.py`) and holds each property
above; a real stdio session and a worker-start regression cover the MCP fix
below; 508 tests in total.

### Fixed — MCP server

- **Every tool call of `deskpricer-mcp` timed out on Windows (60 s, then
  `PRICING_TIMEOUT`).** The pool and the stdio transport have both had this
  shape since the server appeared in 3.4.0. The server answered `initialize`
  and `tools/list`, but no pool worker ever started.
  Windows gives every child a copy of its parent's standard input and output
  handles, and a worker's interpreter flushes its standard input as it starts;
  under the stdio transport a read is always pending on that pipe, so the flush
  never returned. The pool is now created only after the service's Win32
  standard input and output handles point at NUL (`ql_runtime.get_pool()`); the
  service's own `sys.stdin`/`sys.stdout` are unchanged. The mechanism is
  Windows-specific. The suite had not caught it because it dispatched the
  tools in-process with pricing inline; `TestMcpStdioSession` now runs a real
  session against a child server, and `test_worker_pool.py` starts a worker
  with a read pending on stdin.
- **`DESKPRICER_WORKERS` was documented with the default
  `min(4, cpu_count())`** in the README, `docs/architecture.md` and
  `docs/mcp_quickstart.md`; the code's default is `min(8, cpu_count())`.

### Fixed — packaging

- **`deskpricer-mcp` crashed at startup on a fresh install.** `mcp>=1.0` had no
  upper bound and pip now resolves it to the 2.x SDK, which replaced the server
  API `deskpricer/mcp_server.py` is written against (`Server.list_tools()` and
  `Server.call_tool()` no longer exist); the release workflow's test step failed
  the same way, with the 18 MCP tests. The dependency is now `mcp>=1.0,<2`.
  HTTP pricing never imports the SDK and was unaffected. Porting the server to
  the 2.x SDK is open.

### Fixed

#### Round-3 verification of the numerical-analysis remediation

- **`/impliedvol` rejected `/greeks`' own price for rerouted Americans (HTTP
  400)** — `/greeks` prices an American whose early-exercise right is
  worthless (e.g. any zero-dividend call) on the exact closed form, but
  `/impliedvol` inverted a ≥500-step tree whose discretisation error (−0.0108
  on a plain ATM no-div call) exceeded the 0.1 % reprice tolerance. The IV
  objective now applies the same reroute, so the two endpoints are
  bit-identical and round-trip to the default Brent accuracy.
- **American calls with `r < 0` were rerouted to the European closed form and
  underpriced** — the reroute keyed on carry alone; Merton's condition also
  needs `r ≥ 0` (a negative rate makes the strike liability accrete, so early
  exercise is optimal deep ITM). Measured against a 5000-step tree: −0.7 % at
  the money up to −9 % for low-vol ITM, and below intrinsic (37.05 vs 40.00).
  Mirror image of the earlier put fix.
- **American theta/charm in the (1, 1.5]-day band were silently wrong** — with
  expiry at `valuation_date + 1` the one-day revalue built a zero-maturity tree
  that priced at 0, reporting `theta = −price` and `charm = −delta` (theta
  −25.0 on a put pinned at intrinsic 25). Now uses the same intrinsic fallback
  as the ≤ 1-day branch and the European path.
- **American IV lower bound is max(intrinsic, European floor)** — the previous
  fix kept only the intrinsic leg, so a target between the two (calls with
  carry < r, puts with carry > r) still reached the solver and returned the
  generic "outside solver bounds" message — including the original finding #5
  on the American path.
- **American IV upper bound under negative rate/carry** (register #19) —
  `upper = K` / `S` is only model-free for `r ≥ 0` / carry ≥ 0; legitimately
  solvable prices above it were rejected. Upper bound is now
  `max(K, K·df_r)` / `max(S, S·df_qb)`.
- **`price = 0` returns a deterministic IV of 0** — the register documented
  "IV = 0, boundary solution"; the solver actually returned 1e-06 (OTM call),
  0.0334 (OTM put) or a 400 (American).
- **HTTP 500 when `s / k` underflows** (registers #6/#8/#9 claim clean
  responses) — `log(s / k)` raised `ValueError`, which is not a
  `RuntimeError`, in `bsm_fast` and in the round-2 IV conditioning check.
  20 of 192 probed extreme inputs returned 500; now 0.
- **Cross-greeks lattice-noise warning fired on rerouted Americans** — the
  default case for a zero-dividend call, where no lattice is built.
- **Nine wall-clock-dependent tests** — direct engine calls with hard-coded
  valuation dates and no QuantLib evaluation-date sync priced *expired*
  options once today passed expiry (one failing since 2026-10-20, two more
  failing whenever the file ran alone, six more due over the next year). A
  session-wide fixture now restores the global evaluation date after every
  test, so no test can pass on a date leaked by another.
- **Ill-conditioning flag missed Americans sitting at their exercise value** —
  the warning estimated a *BSM* vega for every path, which reads ≈0.07 for an
  option worth exactly its immediate-exercise value (true vega 0), so such IVs
  passed unflagged. Tree-priced Americans now report the lattice's own vega.
- **MCP tool text still stated the old reroute rule** — `mcp_tools.py` told
  agents "calls when q+b<=0; puts when |r|<=1e-8" after the code and the other
  documents had been corrected; now matches (`r >= 0` / `r <= 0`).

### Fixed

- **IV no-arbitrage pre-check now matches the solver's day-grid T** — the
  pre-check previously discounted at the raw input `t` while the solver
  priced at the whole-day effective T; deep-ITM targets in that half-day gap
  passed the pre-check and failed with the generic "outside solver bounds"
  message. They now fail with the informative lower-bound message, which also
  quotes the day-grid T so the bound is reproducible by hand.
- **American IV lower bound is now the undiscounted intrinsic (K−S / S−K)**
  — targets below immediate-exercise value (e.g. stale settlement prints)
  are rejected up front with "below the no-arbitrage lower bound <intrinsic>"
  instead of the generic solver-bounds error.

### Changed

- **`steps` is one parameter with one default on every endpoint: 500, used as
  given (owner decision)** — `/greeks`, `/portfolio/greeks` and
  `/pnl_attribution` used to replace the default with an adaptive step count
  chosen from time-to-expiry (100 steps at 2+ years, 2000 at 10 weeks), and
  treated an explicit `steps=500` as "not overridden". `/impliedvol` always
  used 500. A `/greeks` price inverted by a default IV solve was therefore off
  by the lattice's own error (up to 0.03 vol-points). The adaptive picker, its
  sentinel and the `meta.effective_steps` key that reported its choice are
  removed, as is the interim "explicit steps below 500 are raised to 500" rule
  in `/impliedvol`. Now a `/greeks` price inverts back to the input vol at the
  default and at any explicit `steps`.
  - Accuracy (American price vs a converged reference, 12-case golden set):
    worst error 4.6e-3 → 1.6e-3. Better at 90+ days (the old default used only
    200–811 steps there: 3.9e-3 → 1.5e-3 at 1 year); slightly worse at 7–30
    days, where it used 2000 (≤ 1.8e-4 → ≤ 7.3e-4).
  - Cost: ≈55 ms per American leg with full Greeks, flat across maturities
    (≈11 ms after "American delta, gamma, theta and charm are read from the
    lattice itself" above)
    (was 6–13 ms at 1+ years, 750–785 ms at 5 weeks or less). A 500-leg
    American book takes ≈23 s at the default against the 60 s task timeout;
    `steps=1000` (≈92 s) exceeds it.
  - A warning is logged when steps are likely insufficient: fewer than 100, or
    fewer than 50 per year of maturity (the default beyond 10 years).
  - Constants: `ADAPTIVE_STEPS_TARGET`, `ADAPTIVE_STEPS_MIN` and
    `ADAPTIVE_STEPS_MAX` removed; `MIN_RECOMMENDED_STEPS` added.
  - The American golden fixtures were re-validated against a converged
    reference before being regenerated at the new default.
- **American implied vol is solved on the requested lattice (owner decision)** —
  QuantLib's `impliedVolatility()` ignores the engine set on the option: for
  American exercise it substituted its own finite-difference engine on a
  default 100×100 grid, so `engine` and `steps` had no effect on `implied_vol`
  (they only changed `npv_at_iv`) and the result overstated IV by 0.02–0.09
  vol-points. `/impliedvol` now runs its own Brent search over the requested
  CRR/JR tree — the model `/greeks` uses — with **500 steps by default**.
  Effects: `engine` and `steps`
  change the answer; error against a converged reference drops to ≈0.01
  vol-points for ATM 1–5-year options (≈0.03 for short-dated OTM); a
  `/greeks` price inverted with the same engine and steps recovers the input
  vol to ≤0.003 vol-points; `npv_at_iv` is a true residual. About 15 tree
  builds per solve: ≈12 ms at 500 steps, ≈1.2 s at 5000 (the FD solve took
  ≈7 ms regardless of `steps`). Two guards the lattice needs: the bracket is
  capped where the tree's per-step jump stops being trustworthy — a price
  above it gets a 400 naming the window and suggesting more steps (at 500
  steps ≈560 %/√T, e.g. 250 % at 5 y, 102 % at 30 y) — and every returned
  root is verified, because a non-finite objective inside the bracket can
  make Brent return a value that is not a root.
- American puts with `r ≤ 0` and non-negative carry now reroute to the closed
  form (previously only `r ≈ 0`): the strike is worth more received later, so
  the European put dominates early exercise at every node. Verified on 10,790
  same-lattice comparisons: early-exercise premium exactly 0.

### Added

- **`vega_at_iv` output on `/impliedvol`** (owner-approved schema addition) —
  every response reports the option's vega at the solved vol per 1 vol-point,
  the conditioning measure: IV error ≈ (price error) / `vega_at_iv`, so below
  0.01 one cent of price noise moves the IV by more than a vol-point. Exact
  for the closed form; for tree-priced Americans it is the lattice's own vega.
  Additive and always present, so existing XML/JSON paths are unchanged.
- **`european_fallback` argument on `/impliedvol`** (owner-approved schema
  addition) — **default `false`**, so existing callers keep today's behaviour:
  an American `price` below its immediate-exercise value is rejected (the 400
  now also names this option). With `european_fallback=true`, a price that is
  valid for a European option (e.g. a stale settlement print) is solved as a
  European and the response is labelled `meta.fallback=european`.
- **Ill-conditioned IV warning** — when vega at the solved IV falls below
  0.01 per 1 vol-point, a structured warning is logged (deep-ITM/OTM IVs
  carry no vol information; ~0.01 of price noise maps to >1 vol-point).
- **American cross-greeks low-steps warning** — below 2000 steps, volga is
  lattice-noise dominated; callers are warned to treat it as indicative.
  *(Withdrawn again before this release: the cross-greeks no longer use the
  lattice — see "American vanna and volga come from QuantLib's finite-difference
  solver" above.)*

### Docs

- `docs/numerical_analysis.md` — round-3 record: the American IV objective
  corrected (QuantLib's `impliedVolatility` ignores the engine set on the
  option — it was a built-in finite-difference engine on a default 100×100
  grid, not the binomial), its measured accuracy, and its resolution on the
  requested lattice including the lattice-validity and trustworthiness
  windows (§4.8); register updated for every fix above.
- `CONVENTIONS.md` §4.2 — new: how the IV solve works, the lattice window,
  `vega_at_iv` and the European fallback.
- `docs/api.md` — IV bounds, `price = 0`, reroute, lattice-solver and accuracy notes;
  `verify_reprice` / `european_fallback` parameters, `vega_at_iv` and `meta.fallback`.
- `docs/mcp_quickstart.md`, `README.md`, `docs/excel_usage.md` — the
  `vega_at_iv` reliability check and the European fallback.
- `docs/numerical_analysis.md` — full numerical record (accuracy, edge-case
  register); §4.3 corrected after re-measurement (deep-ITM "cancellation"
  was a probe T-grid artifact; double-precision CDF saturation is exact).
- `docs/api.md` — IV conditioning caveat and time-granularity notes.

- **HTTP 500 on 1–1.5-day options** — `bsm_fast._effective_t` produced a
  `effective_t1` of 0 when the expiry lands at `valuation_date + 1` (most
  weekdays on business calendars; always on the `null` calendar), dividing by
  `v·sqrt(0)` in the theta/charm revalue. Such requests now use the same
  intrinsic-theta fallback as the ≤ 1-day branch. Regression sweep in
  `tests/test_zero_day_boundary.py`.
- **American→European reroute signs** — calls now reroute whenever
  `q + b ≤ 0` (full Merton condition; previously only `q + b ≈ 0`), and puts
  with `r ≈ 0` no longer reroute when `q + b < 0` (accreting underlying makes
  early exercise optimal; previously underpriced ~1.4% in that regime).
- **Empty optional query params 422'd** — Excel `WEBSERVICE` renders empty
  cells as `field=`; `b=`, `valuation_date=`, `steps=`, `calendar=` etc. now
  fall back to their defaults instead of failing validation. Root cause:
  starlette `QueryParams` is not a `dict` subclass, so the pre-existing
  `engine=""` coercion never fired on GET requests either — it now does.
- **500s were undebuggable from logs** — the catchall handler now logs
  `exc_info`, so the stack trace lands in the JSON file log's `exception`
  field (client responses unchanged).

### Changed

- Import hygiene: modules now import numeric constants directly from
  `pricing/constants.py` instead of through the `conventions.py` re-export,
  which has been removed.

### Removed

- `IV_SEED_VOL` — never a solver starting point (QuantLib's Brent starts at
  the bracket midpoint), and with the quote-driven vol surface its value is no
  longer read at all. New constants `IV_LATTICE_MIN_VOL_MARGIN` and
  `IV_LATTICE_MAX_JUMP` describe the lattice IV bracket instead.
- `pricing/european.py` (test-only QuantLib oracle) moved to
  `tests/_ql_european_ref.py`; unused `annual_business_days` /
  `count_business_days` helpers moved to `tests/_conventions_ref.py`.
  Net −155 lines of application code.

### Docs

- Corrected stale claims: divergent portfolio spots warn (never 422);
  `bsm_fast` uses stdlib `math.erf`, not scipy; reroute conditions;
  expiry-discrepancy threshold is 20%.
- Documented the portfolio task timeout (`DESKPRICER_TASK_TIMEOUT`, 60s
  default) for large American books.

## 3.5.0 — 2026-07-20

### Performance

- **BSM fast path: ~16× faster European pricing (267µs → 16µs)** by replacing
  `scipy.stats.norm.cdf/pdf` with stdlib `math.erf`-based scalar helpers
  (bit-identical results to ~1e-15) and caching `d1`, `d2`, discount factors,
  and CDF/PDF values within a single request (was recomputed 5× per request).
- **Cross-greeks NPV-only fast path** — `compute_cross_greeks` was calling the
  full Greeks pipeline 6× per state but only reading `.price`.  New
  `price_vanilla_npv()` helper skips the bump-and-revalue Greeks entirely,
  cutting American cross-greeks from ~72 tree builds to 6 (10× speedup).
- **Adaptive step count for American options** — when the caller leaves `steps`
  at the default, the engine now picks a value based on time-to-expiry
  (`steps ≈ 200 / t`, clamped to [100, 2000]).  Long-dated options price faster
  (200 steps at T=1yr); short-dated options price more accurately (2000 steps
  at T=0.1yr).  The chosen value is echoed in `meta.effective_steps`.
- **Worker pool default raised 4 → 8** to absorb bursty Excel WEBSERVICE
  recalc concurrency on modern 8+ core desktops.
- **scipy moved to dev-only dependencies** — production no longer requires
  scipy (the BSM path uses stdlib `math.erf`).  Only `tests/_bsm_ref.py`
  (the independent reference oracle) still uses scipy, via the `dev` extra.

### Accuracy

- **Gamma sub-tick collapse detection** — at high vol / low step counts the
  gamma second-difference could collapse to numerical noise (e.g. returning
  0.0004 instead of 0.0157 at v=0.5, steps=500).  The bump is now widened to
  span at least 3 CRR lattice ticks (up from 1), with a runtime cross-check
  that falls back to an even wider bump if the widened gamma still looks like
  noise.  Verified: gamma is now within ~10% of BSM across all vol/step
  combinations tested.
- **Richardson extrapolation for American theta/charm** — combines binomial
  values at N and 2N steps to cancel the leading O(1/N) discretisation error.
  At 500 steps, theta error vs the 20000-step asymptote drops from ~8e-6
  (raw 500-step) to ~3e-6 (Richardson-extrapolated).  Cost: 3 extra NPV calls
  per American request.
- **IV solver honours adaptive steps** — `/impliedvol` now applies the same
  adaptive step logic as `/greeks`, so a `/greeks → /impliedvol` round-trip
  at default steps no longer fails `verify_reprice` on long-dated Americans.
  The solver also enforces a 500-step minimum to avoid the saw-tooth
  convergence that binomial exhibits at low step counts.

### Reliability

- **Pool timeout** — `run_pricing_task` now wraps the executor call in
  `asyncio.wait_for(timeout=60s)` (configurable via `DESKPRICER_TASK_TIMEOUT`).
  On timeout returns HTTP 503 `PRICING_TIMEOUT` instead of hanging indefinitely.
- **BrokenProcessPool recovery** — when a worker dies (segfault, OOM), the
  pool is automatically shut down and rebuilt on the next request, rather
  than leaving the service permanently broken until manual restart.
- **Worker count validation** — invalid `DESKPRICER_WORKERS` values now raise
  a clean error at first request rather than silently clamping.
- **Insufficient-steps warning** — logs a one-time warning (per process)
  when the caller-supplied step count is likely too low for the option's
  tenor and vol.

## 3.4.5 — 2026-06-10

### Fixed
- **PyInstaller process pool crash (take 2)** — The 3.4.4 fix added
  `freeze_support()` to `main.py`, but the PyInstaller build uses
  `scripts/run_deskpricer.py` as its entry point, which never called it.
  Moved `freeze_support()` to the correct entry point and added
  `deskpricer.worker` as an explicit hidden import so the spawned child
  process can locate the worker module.

## 3.4.4 — 2026-06-10

### Fixed
- **PyInstaller multiprocessing crash on Windows** — The process-pool worker
  spawn would fail with `unrecognized arguments: --multiprocessing-fork`
  because the PyInstaller-built executable's `argparse` rejected the
  internal arguments that Python's `multiprocessing` passes to child
  processes on Windows. Fixed by adding `multiprocessing.freeze_support()`
  and switching `parse_args` to `parse_known_args` in `main.py`.

## 3.4.3 — 2026-06-10

### Changed
- **Version bump** — Re-release after verifying 3.4.2 GAMMA_MIN_TICKS fix
  end-to-end (HTTP server, process pool, American Binomial pricing).

## 3.4.2 — 2026-06-10

### Fixed
- **GAMMA_MIN_TICKS too aggressive (3 → 1)** — The gamma sub-tick collapse fix
  introduced in 3.4.1 used `GAMMA_MIN_TICKS=3`, which widened the gamma bump
  whenever `h_s < 3 × crr_tick`. Collapse only occurs when `h_s < 1 × crr_tick`
  (all three finite-difference points on the same linear segment). The
  overly-conservative threshold caused 8 regression failures across golden
  tests, desk fixtures, and the ATM gamma sanity check. Fixed by reducing
  `GAMMA_MIN_TICKS` to 1 — mathematically sufficient to cross a lattice
  boundary and prevent second-difference collapse.

## 3.4.1 — 2026-06-10

### Fixed
- **American gamma sub-tick collapse (CRR/JR lattice alignment)** — Deep-OTM American
  options priced with `binomial_crr` and the default `bump_spot_rel=0.01` could return
  gamma at floating-point noise level (e.g. `3.75e-07` instead of `~0.02`). The root
  cause was that the delta and gamma finite differences shared the same bump
  `h_s = bump_spot_rel × S`. When `h_s` is smaller than one CRR lattice tick
  (`S × (exp(σ√Δt) − 1)`), all three repriced option prices land on the same
  locally-linear segment of the piecewise-linear binomial surface and the second
  difference collapses. Fixed by computing a separate `h_s_gamma = max(h_s,
  GAMMA_MIN_TICKS × crr_tick)` that spans at least 3 lattice ticks. Delta and charm
  continue to use the original fine bump. When `h_s` already exceeds the threshold
  (ATM options, large explicit bumps), the gamma reprices reuse the delta reprices
  with no extra NPV calls and no performance regression.
- **`GAMMA_MIN_TICKS = 3`** constant added to `src/deskpricer/pricing/constants.py`
  with full rationale docstring.
- **Regression tests** — `tests/test_gamma_sub_tick_regression.py` added with 5 cases
  covering the originally-failing deep-OTM input (`S=29.74, K=47`), the working
  control case (`S=26.52, K=42`), both CRR and JR engines, and an ATM guard confirming
  the fix does not disturb normal inputs.

## 3.4.0 — 2026-05-23 (Milestone 1, MCP-ready)

### Added
- **Stock borrow cost parameter `b`** — all pricing endpoints (`/greeks`,
  `/portfolio/greeks`, `/impliedvol`, `/pnl_attribution`) now accept an optional
  `b` parameter (annualized continuously compounded borrow cost, decimal, default
  `0.0`). The effective cost-of-carry is `r − q − b`, implemented via QuantLib
  dividend yield `q + b`. Callers omitting `b` receive identical results to prior
  versions (fully backward compatible).
- `DEFAULT_BORROW_COST = 0.0` constant in `pricing/constants.py`.
- No-arbitrage bounds in the IV solver updated to use `exp(−(q + b) × T)` for the
  discount factor on the spot leg, correctly shifting call/put bounds for
  hard-to-borrow names.
- 9 borrow-cost tests: zero-default regression, call/put price directionality,
  portfolio legs, PnL attribution passthrough, IV roundtrip, and boundary
  validation (`b = 5.1` → HTTP 422).
- **Phase 1C — PyPI and registry metadata**
  - `smithery.yaml` for future Smithery listing (`deskpricer-mcp` stdio start command).
  - PyPI publish: https://pypi.org/project/deskpricer/ (`pip install deskpricer`).
  - README MCP section (Cursor + Claude Desktop) and updated `docs/mcp_quickstart.md`.
  - GitHub repo topics; default branch migrated to `main`.
  - Submitted to mcp.so and awesome-mcp-servers (pending approval).
- **Phase 1B — MCP transport layer**
  - MCP stdio server (`mcp_server.py`, `mcp_tools.py`) with tools: `price_option`,
    `implied_volatility`, `pnl_attribution`, `portfolio_greeks`.
  - CLI entrypoint `deskpricer-mcp`; runtime dependency `mcp>=1.0`.
  - Agent setup guide [`docs/mcp_quickstart.md`](docs/mcp_quickstart.md).
  - `tests/test_mcp_server.py` (20 MCP spec/execution tests).
- **Phase 1A — concurrency and BSM fast path**
  - `ProcessPoolExecutor` worker pool replaces the former `asyncio.Lock` serialization
    (`worker.py`, `services/ql_runtime.py`). Configurable via `DESKPRICER_WORKERS`
    (default `min(4, cpu_count())`). Pool shuts down on app exit.
  - Pure-Python European pricer `pricing/bsm_fast.py` (scipy BSM) for `style=european`
    and for American options that are economically equivalent to Europeans.
  - American→European reroute when `|q + b| ≤ 1e-8` (calls) or `|r| ≤ 1e-8` (puts).
  - `tests/test_bsm_fast_parity.py`, `tests/test_american_european_reroute.py`,
    `tests/test_worker_pool.py`.
  - `DESKPRICER_INLINE=1` test mode (set in `conftest.py`) for in-process pricing.

### Changed
- Documentation updated for process-pool architecture and MCP (`README.md`, `AGENTS.md`,
  `docs/architecture.md`, `docs/operator_guide.md`, `IMPLEMENTATION_PLAN.md`).
- American call golden values aligned with European equivalents (reroute removes
  binomial discretisation error).

### Fixed
- **Documentation sync for 3.4.0** — release executable name (`DeskPricer_v3.exe`),
  borrow-cost `b` in operator/excel guides, repaired PnL attribution parameter table
  in `docs/api.md`.

## 3.3.1 — 2026-04-24

### Fixed
- **Documentation version numbers** — updated all stale `service_version` examples across `README.md`, `docs/api.md`, and `docs/operator_guide.md` from `2.1.0`/`2.5.1`/`3.0.1` to `3.3.1`.
- **AGENTS.md test count** — corrected expected test count from 104 to 207.

## 3.3.0 — 2026-04-24

### Changed
- **Migrated theta and charm to 1-calendar-day ACT/365 convention.** Removed `next_business_day` bump, `theta_convention` parameter, and all business-day theta references. European and American pricers now compute theta/charm by shortening expiry by exactly 1 calendar day (`expiry_date - 1`) and revaluing. PnL attribution is now `theta_pnl = theta × calendar_days_elapsed` with no business-day adjustment.
- **Weekend/holiday theta** — theta decay now accrues on weekends and holidays (Friday→Monday = ~3× theta). This matches Bloomberg, broker risk screens, and FRTB PnL Explain conventions.

### Removed
- `next_business_day` function and `MAX_NEXT_BD_SEARCH_DAYS` constant.
- `theta_convention` parameter from all pricers, schemas, routers, and services.
- `theta_time_unit` parameter from PnL attribution (calendar-day is now the only mode).
- `trading_days` field from PnL attribution meta; replaced by `calendar_days`.
- `ANNUAL_TRADING_DAYS` constant (no longer needed).

## 3.1.0 — 2026-04-24

### Fixed
- **Vanna P&L dimensional inconsistency** — `run_pnl_attribution` now converts the absolute spot move to a percentage (`ΔS_pct = ΔS / S₀ × 100`) before applying the vanna term, matching the documented unit of vanna (per 1% relative spot move per vol-point).
- **Calendar-day theta not calendar-aware** — `run_pnl_attribution` now uses `annual_business_days(calendar, year)` instead of the hardcoded `252` in the calendar-day theta conversion, fixing ~2.4% overstatement for HK options.

### Added
- `CONVENTIONS.md` — Single source of truth for financial units, sign conventions, scaling factors, named constants, and P&L attribution formulas.
- `tests/test_financial_regression.py` — 14 financial regression tests with independent pure-Python BSM reference implementation.
- `tests/test_conventions_doc_exists.py` — Structural guard asserting `CONVENTIONS.md` exists.
- `MAX_NEXT_BD_SEARCH_DAYS`, `IV_SOLVER_DEFAULT_ACCURACY`, `IV_SOLVER_MAX_ITERATIONS` named constants in `src/deskpricer/pricing/constants.py`.

### Changed
- `implied_vol.py` function signature defaults now use `IV_SOLVER_DEFAULT_ACCURACY` and `IV_SOLVER_MAX_ITERATIONS`.
- `schemas.py` and `pricing_service.py` now use `IV_SOLVER_DEFAULT_ACCURACY` and `IV_SOLVER_MAX_ITERATIONS` instead of inline literals.
- `conventions.py` no longer re-exports dead constant `ANNUAL_TRADING_DAYS`.

## 3.0.1 — 2026-04-24

### Fixed
- **Date-dependent test fragility** — Three tests that relied on `date.today()` or direct QuantLib engine calls without global evaluation date management broke when the calendar rolled from Thursday to Friday:
  - `test_impliedvol_high_vol_warning` now sets `ql.Settings.instance().evaluationDate` before calling `compute_implied_vol` directly.
  - `test_omit_both_dates_diff_t` now mocks `date.today()` to a weekday so `next_business_day` is exactly 1 calendar day away.
  - `test_cross_greeks_reduces_residual_on_large_move` now uses explicit valuation dates to avoid Friday→Monday weekend jumps in theta and expiry calculations.

## 3.0.0 — 2026-04-23

### Fixed
- **Theta convention isolation** — `run_pnl_attribution` now internally forces `theta_convention="pnl"` before applying the PnL formula, preventing sign inversion when the caller requests `decay` convention.
- **Portfolio theta consistency** — `PortfolioRequest` now rejects legs with mixed `theta_convention` values with HTTP 422.
- **Calendar-day theta scaling** — PnL attribution with `theta_time_unit=calendar_day` now uses the fixed `252/365` ratio per `CONVENTIONS.md` §4, preventing overstatement of decay over weekends/holidays.

### Added
- `CONVENTIONS.md` — Central design-decision record for day counts, unit conventions, and numeric constants.
- `src/deskpricer/pricing/constants.py` — Named constants for all financial numeric literals (bumps, IV solver bounds, tolerance multipliers, etc.).
- `tests/test_financial_regression.py` — Independent BSM reference implementation and 16 cross-validation tests.

### Changed
- All hard-coded numeric literals in `pricing_service.py`, `implied_vol.py`, `american.py`, `cross_greeks.py`, and `schemas.py` replaced with named constants from `constants.py`.

## 2.7.0 — 2026-04-22

### Fixed
- **Issue 1** — `expiry_from_t` now computes expiry from ACT/365 calendar days (`round(t * 365)`) rolled to the next business day, ensuring the effective year fraction seen by QuantLib matches the caller's input `t`. This is a **numerical/behavioral change**; prices for longer-dated options (≥ 90 DTE) will shift compared to prior versions.
- **Issue 2** — PnL attribution drops the DTE-proxy fallback. When both valuation dates are omitted, `trading_days` is set to 1 instead of inferring business days from implied expiry dates. Provide explicit dates for accurate multi-day theta PnL. **Behavioral change**.
- **Issue 3** — Portfolio aggregate now includes `price` (sum of `qty × leg_price`).
- **Issue 4** — Implied volatility solver retries once with widened bounds `[1e-8, 10.0]` when the initial Brent bracket `[1e-6, 5.0]` fails, improving robustness for deep OTM / 0DTE options.
- **Issue 5** — Documented theta sign convention: negative for typical long options (opposite of Bloomberg DM<GO>).
- **Issue 6** — American vol bump now emits a `logger.warning` when auto-capped to `v * 0.5`.

### Added
- `tests/test_financial_golden.py` — Golden-values regression suite pinning European and American prices + Greeks across ATM/OTM/ITM, 7/30/90/365 DTE, and HK holiday crossing.

## 2.6.0 — 2026-04-22

### Changed
- Trading-day expiry conversion (`round(t * 252)` business days via `calendar.advance`).
- `MIN_T_YEARS` floor unified across European/American/IV pricers.
- Same-date `theta_pnl` guards removed (`count_business_days` always returns ≥ 1).
- `DEFAULT_STEPS` 400 → 500.
- European charm NameError fix.
- Cross-greeks, American early-exercise, rho scope, and per-unit PnL documentation updates.
