# DeskPricer Architecture

Module boundaries, data flow, and invariants.

> **Design intent:** DeskPricer is a **local-only** tool for personal desk pricing and option analytics. It is **not intended to be run or served as a public/server-style service**. All design choices — localhost binding, no auth, no TLS, no rate limiting, XML-by-default — reflect this.

## Module Boundaries

```
HTTP Layer          Validation          Pricing Core          Serialization         Services
───────────         ───────────         ────────────          ─────────────         ────────
app.py              schemas.py          pricing/engine.py     responses.py          services/pricing_service.py
  ├── middleware      ├── _VanillaOption    ├── price_vanilla     ├── XML/JSON            ├── run_greeks
  └── routers         │   CoreBase        ├── compute_implied_vol ├── _clean_value        ├── run_impliedvol
    ├── health        ├── GreeksRequest     └── pricing/*.py      └── _to_xml             ├── run_portfolio
    ├── greeks        ├── ImpliedVolRequest                                               └── run_pnl_attribution
    ├── impliedvol    ├── PnLRequest                                                      services/ql_runtime.py
    ├── portfolio     └── PortfolioReq                                                      └── ProcessPoolExecutor
    └── pnl_attribution                                                                             worker.py
                                                                                                  └── execute_task
```

| Module | Responsibility |
|--------|----------------|
| `app.py` | FastAPI factory, middleware (request logging, content-type negotiation), exception-handler registration, router inclusion, lifespan hook that shuts down the worker pool on exit. |
| `routers/*.py` | `APIRouter` modules per endpoint domain (`health`, `greeks`, `impliedvol`, `portfolio`, `pnl_attribution`). Handle request validation and call the service layer. |
| `services/pricing_service.py` | Orchestration functions (`run_greeks`, `run_impliedvol`, `run_portfolio`, `run_pnl_attribution`) that dispatch pricing work to the process pool, assemble `meta`/`inputs`/`outputs` dicts, and support optional in-process fn injection for tests. |
| `services/ql_runtime.py` | `ProcessPoolExecutor` management (`get_pool`, `shutdown_pool`, `run_pricing_task`). Pool size defaults to `min(8, cpu_count())`, overridable via `DESKPRICER_WORKERS`. On Windows `get_pool()` first points the Win32 standard handles at NUL, so that workers do not start with a copy of the MCP transport's stdin pipe (invariant 10). |
| `worker.py` | Top-level worker entrypoint `execute_task()` for process-pool dispatch. Each task sets an isolated `ql.Settings.instance().evaluationDate` in its worker process before calling the pricing core. |
| `mcp_server.py` | MCP stdio server (`deskpricer-mcp`) exposing four pricing tools to AI agents; calls `pricing_service` directly (no HTTP). |
| `mcp_tools.py` | MCP tool JSON schemas (from Pydantic) and detailed agent-facing descriptions. |
| `schemas.py` | Pydantic v2 request/response models. `_EngineDefaultsMixin` sets `engine` default based on `style`. `_VanillaOptionCoreBase` removes field duplication between Greeks and IV requests. Model validators enforce cross-field rules (date order, unique leg IDs). `steps` is capped at `MAX_STEPS` (5000). |
| `errors.py` | Custom exceptions (`DeskPricerError`, `InvalidInputError`, `UnsupportedCombinationError`) and FastAPI exception handlers. Catchall handler returns 500 / `PRICING_FAILURE` with no traceback leakage. |
| `responses.py` | `serialize_*` family for each endpoint. `_clean_value` rounds floats to 9 decimals and converts non-finite to `None`. `_to_xml` sanitizes illegal XML characters and has a hard fallback. |
| `logging_config.py` | `_SafeRotatingFileHandler` (Windows-safe rollover), `JSONFormatter` (surrogate-safe, absolute fallback). |
| `main.py` | Uvicorn entrypoint, CLI arg parsing (`--port`, `--host`, `--quiet`), startup banner. |
| `pricing/engine.py` | Dispatcher. Validates inputs, floors `t` to 1 day, routes Europeans and equivalent Americans to `bsm_fast`, otherwise routes Americans to `price_american`. |
| `pricing/bsm_fast.py` | Production European pricer: pure-Python BSM (stdlib `math.erf`, no scipy) with calendar-day theta/charm and borrow-cost carry (`q + b`). Thread-safe; no QuantLib global state. |
| `tests/_ql_european_ref.py` | QuantLib reference European pricer (`AnalyticEuropeanEngine`), a test-only oracle for parity/regression tests against `bsm_fast` (not shipped in the package). |
| `tests/_ql_american_ref.py` | QuantLib finite-difference reference for American options (`FdBlackScholesVanillaEngine`), a test-only oracle that shares no lattice with `price_american`; used by `test_american_reference.py` (not shipped). |
| `pricing/equivalence.py` | Detects when an American option is economically identical to its European counterpart and can skip the binomial tree. |
| `pricing/american.py` | Binomial CRR/JR via `BinomialVanillaEngine`. `_grid_steps` widens the requested step count, keeping its parity, until QuantLib's time grid reaches the maturity (`LATTICE_STEP_SEARCH`). Delta is the engine's own; gamma is the second difference over the base lattice and two that share its nodes (`GAMMA_STENCIL_TICKS`); vega and rho are central differences on vol and rate; theta and charm are the one-calendar-day change, taken from the engine's native theta and delta on the expiry lattice and one a day earlier, or near the early-exercise boundary from the difference of the two lattice prices. Intrinsic fallback whenever expiry is `valuation_date + 1` (t ≤ 1 day *or* the (1, 1.5]-day rounding band — a zero-maturity tree would price at 0). A CRR tree whose up-probability leaves [0, 1] (volatility below about `|carry|·√Δt`) is refused with the remedy in the message. |
| `pricing/implied_vol.py` | Europeans and rerouted Americans: QuantLib `VanillaOption.impliedVolatility` (Brent) with bounds `[1e-6, 5.0]`. Other Americans: DeskPricer's own `ql.Brent` over the requested CRR/JR lattice (500 steps by default, guarded by the same `_grid_steps`) through a quote-driven vol surface, inside the lattice's trustworthy vol window (`CONVENTIONS.md` §4.2) — QuantLib's `impliedVolatility()` is not used there because it ignores the engine set on the option. A lattice-solved American target up to its own discretisation error below the no-arbitrage floor is accepted (`IV_LATTICE_BOUND_SLACK`). `npv_at_iv` is repriced on the engine that was inverted. |
| `pricing/cross_greeks.py` | Vanna and volga. Europeans and Americans whose early-exercise right is worthless: Black-Scholes closed form. Other Americans: QuantLib's finite-difference solver on a fixed grid (`CROSS_GREEKS_GRID`) — vanna from the change in the solver's delta across a vol bump, volga from the second difference of its prices. Independent of `steps` and of the bump parameters. |
| `pricing/conventions.py` | Date/calendar helpers (`ql_date_from_iso`, `expiry_from_t`, `get_calendar`), `DAY_COUNT`, and the `CalendarLiteral` type. Numeric constants live in `constants.py`. |

## Data Flow

1. **Request arrives** → FastAPI router (`routers/*.py`).
2. **Query/body validation** → Pydantic model (`schemas.py`). `_EngineDefaultsMixin` fills default engine if omitted.
3. **Call service layer** → `run_greeks()` / `run_portfolio()` etc. in `services/pricing_service.py`.
4. **Dispatch to worker pool** → `run_pricing_task()` submits `execute_task()` to a `ProcessPoolExecutor` (or runs inline when `DESKPRICER_INLINE=1`, used by tests).
5. **Set evaluation date** → worker process sets `ql.Settings.instance().evaluationDate = ql_date_from_iso(valuation_date)` before any QuantLib call.
6. **Dispatch** → `price_vanilla()` or `compute_implied_vol()` in `pricing/engine.py`.
7. **Compute** → Europeans and equivalent Americans use closed-form BSM (`bsm_fast`); other Americans use QuantLib binomial; IV solving uses QuantLib; American cross-greeks use QuantLib's finite-difference solver.
8. **Build response payload** → `meta`, `inputs`, `outputs` dicts.
9. **Serialize** → `responses.py` picks JSON or XML based on `Accept` header / `?format=json`.
10. **Return** → `Response` with correct `Content-Type`.

## Key Invariants

1. **QuantLib work runs in worker processes**, each with its own `Settings.instance()`. The async event loop never mutates global QuantLib state directly.
2. **Engine/style mapping is rigid**: European → `analytic` only. American → `binomial_crr` or `binomial_jr` only. Any other combination raises `UnsupportedCombinationError` (422).
3. **American→European reroute** when early-exercise premium is zero: calls when `q + b ≤ 1e-8` **and** `r ≥ -1e-8` (Merton's condition — with `r < 0` early exercise of an ITM call is optimal), puts when `r ≤ 1e-8` **and** `q + b ≥ -1e-8`. Rerouted legs use the same `bsm_fast` path as Europeans; `/impliedvol` applies the same rule to its objective so a `/greeks` price round-trips.
4. **`t < 1/365` is floored to 1 day** in `expiry_from_t`. The expiry is computed as `valuation_date + round(t * 365)` calendar days, then rolled to the next business day via the chosen calendar. This prevents QuantLib from collapsing on zero-day options.
5. **Vega and rho are per 1% point**; **theta and charm are per calendar day**.
6. **The lattice reaches maturity.** Every American lattice — `/greeks`, `/impliedvol`, the gamma stencil — is built with `_grid_steps(t, steps)`, because QuantLib's `TimeGrid` can stop one unit short of `t` and its American engine then prices a step short. The American value is never below the European value on its own lattice (`test_american_reference.py`).
7. **All numeric outputs are finite** before serialization. `_clean_value` converts non-finite floats to `None` as a last-ditch guard.
8. **XML responses are sanitized** for illegal characters (control chars, surrogates, non-characters) before `xmltodict.unparse`.
9. **Log rollover failures are swallowed** on Windows (antivirus file locks). The `_SafeRotatingFileHandler` cooldowns for 60s and reopens the stream.
10. **Pool workers do not inherit the transport's standard handles** (Windows). Windows gives every child a copy of its parent's standard input/output handles, and a worker's interpreter flushes its standard input as it starts; on the MCP stdin pipe, where a read is always pending, that flush never returned and no worker started. `get_pool()` therefore points the Win32 standard input and output handles at NUL before making the pool; the service's own `sys.stdin`/`sys.stdout` keep their descriptors (`test_worker_pool.py`, `TestMcpStdioSession` in `test_mcp_server.py`).

## Configuration

Command-line options: `--port <N>` (wins over `DESKPRICER_PORT`), `--host <address>` (default `127.0.0.1`), `--quiet` (no request logs).

| Variable | Default | Purpose |
|----------|---------|---------|
| `DESKPRICER_PORT` | `8765` | TCP port when `--port` is not given |
| `DESKPRICER_WORKERS` | `min(8, cpu_count())` | Process-pool size for concurrent QuantLib pricing |
| `DESKPRICER_TASK_TIMEOUT` | `60` s | Limit on one pricing task; on expiry the request fails with `PricingTimeoutError` (503) |
| `DESKPRICER_LOG_DIR` | `C:\ProgramData\DeskPricer\logs` on Windows, `~/.local/share/deskpricer/logs` elsewhere | Log directory |
| `DESKPRICER_INLINE` | unset (pool mode) | Set to `1` in tests to run pricing in-process (enables caplog/monkeypatch) |
