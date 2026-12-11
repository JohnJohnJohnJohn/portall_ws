# DeskPricer Operator Guide

## Quickstart

From a clean clone to a working pricing call in under 5 minutes:

```powershell
# 1. Install
git clone https://github.com/JohnJohnJohnJohn/portall_ws.git
cd portall_ws
python -m venv .venv
.venv\Scripts\activate
pip install .

# 2. Run
python -m deskpricer.main

# 3. Test with curl
curl "http://127.0.0.1:8765/v1/health"
curl "http://127.0.0.1:8765/v1/greeks?s=100&k=105&t=0.25&r=0.05&q=0.02&b=0.0&v=0.20&type=call&style=european"
```

The health check returns `<status>UP</status>`. The pricing call returns XML; on 2026-12-11 it showed `<price>2.288743132</price>` and `<delta>0.35624429</delta>` (the values shift slightly with the date). The standalone executable needs no installation — see the [README](../README.md).

For JSON, add `Accept: application/json` or `?format=json` to any request.

## Configuration

Command-line options:

| Option | Default | Purpose |
|--------|---------|---------|
| `--port <N>` | `DESKPRICER_PORT`, else `8765` | TCP port to listen on; the flag wins over the variable |
| `--host <address>` | `127.0.0.1` | Interface to bind |
| `--quiet` | off | Suppress request logs (useful as a background service) |

Environment variables:

| Variable | Default | Purpose |
|----------|---------|---------|
| `DESKPRICER_PORT` | `8765` | Port when `--port` is not given |
| `DESKPRICER_WORKERS` | `min(8, cpu_count())` | Size of the process pool that runs QuantLib |
| `DESKPRICER_TASK_TIMEOUT` | `60` | Seconds one pricing task may take; on expiry the request returns `503 PRICING_TIMEOUT`. The worker keeps running the task, so under sustained timeouts the pool can be exhausted |
| `DESKPRICER_LOG_DIR` | see below | Log directory |
| `DESKPRICER_INLINE` | unset | `1` runs pricing in-process instead of in the pool (testing only) |

`/v1/version` reports the service, QuantLib and Python versions of the running build.

## Running as a Windows service

`scripts/install_service.bat` installs DeskPricer as the `DeskPricer` Windows service using [NSSM](https://nssm.cc) (not bundled). It expects a source checkout whose virtualenv is at `.venv`, and it must be run from an elevated prompt:

```powershell
scripts\install_service.bat      # installs the service and starts it
scripts\uninstall_service.bat    # stops and removes it
```

The service runs `python -m deskpricer.main` from that virtualenv, starts automatically at boot, and writes its stdout and stderr to `C:\ProgramData\DeskPricer\logs`.

## Log Location

DeskPricer writes structured JSON logs to a rotating file.

- **Default path**
  - Windows: `C:\ProgramData\DeskPricer\logs\pricer.log`
  - Linux/macOS: `~/.local/share/deskpricer/logs/pricer.log`
- **Override**: set the `DESKPRICER_LOG_DIR` environment variable before starting the service.
  ```powershell
  $env:DESKPRICER_LOG_DIR = "C:\MyLogs"
  python -m deskpricer.main
  ```
- **Rotation**: 10 MB per file, 5 backups kept.
- **Fallback**: if the log directory cannot be created, logs go to `stderr`.

## Troubleshooting

### QuantLib install failures

**Symptom**: `pip install` fails with a compiler or wheel error.

**Fix**: QuantLib provides pre-built wheels for Windows and many Linux distributions. If you are on an unsupported platform:
1. Ensure you have a C++ compiler and CMake available.
2. Install QuantLib separately first: `pip install QuantLib`.
3. If building from source, see the [QuantLib build docs](https://www.quantlib.org/install.shtml).

### Zero-DTE surprises

**Symptom**: `t=0` returns a small positive price and non-zero Greeks instead of collapsing to intrinsic.

**Explanation**: DeskPricer floors `t < 1/365` to 1 day to prevent QuantLib from crashing on zero-day options. This is intentional. If you need true intrinsic-only valuation, subtract the 1-day time value manually or set `t` to a very small positive number and accept the floor.

### Engine/style mismatches

**Symptom**: `422 UNSUPPORTED_COMBINATION` with message about engine.

**Rules**:

- `style=european` → **only** `engine=analytic` (default).
- `style=american` → **only** `engine=binomial_crr` (default) or `binomial_jr`.

American options are priced with early-exercise permitted from the valuation date onward (standard listed-equity convention).

Any other combination is rejected. The schema auto-fills the correct default engine if you omit it.

### XML vs JSON content negotiation

**Symptom**: Excel `WEBSERVICE` returns garbled text.

**Explanation**: DeskPricer returns XML by default. Excel's `WEBSERVICE` does not send `Accept: application/json`, so XML is the correct format for Excel. Programmatic clients should send:
```
Accept: application/json
```
or append `?format=json` to the URL.

### MCP tool calls time out

**Symptom**: `deskpricer-mcp` lists its tools but every call returns `PRICING_TIMEOUT` after 60 seconds.

**Explanation**: fixed in 3.6.0. Until then no pool worker could start on Windows while a read was pending on stdin, as it always is under the MCP stdio transport. Reinstall the package; `pip show deskpricer` should report 3.6.0 or later.

## Error codes

| Exception | HTTP | Code | Meaning |
|-----------|------|------|---------|
| `InvalidInputError` | 400 | `INVALID_INPUT` | Business-rule validation failed (e.g., price out of arbitrage bounds, date out of range). |
| Schema validation | 422 | `INVALID_INPUT` | A missing or out-of-range parameter; the body names the first failing field. |
| `UnsupportedCombinationError` | 422 | `UNSUPPORTED_COMBINATION` | Engine/style mismatch or other unsupported parameter pairing. |
| `HTTPException` | 404 / 405 | `NOT_FOUND` / `METHOD_NOT_ALLOWED` | Unknown endpoint, or wrong HTTP method. |
| `PricingTimeoutError` | 503 | `PRICING_TIMEOUT` | Pricing task exceeded `DESKPRICER_TASK_TIMEOUT` (default 60 s). |
| (catchall) | 500 | `PRICING_FAILURE` | Unexpected internal error. Never leaks raw tracebacks. |

## Limitations

DeskPricer is intentionally scoped as a **local-only desk tool**. The following are by design, not oversights:

- **No finite-difference (FD) pricing engine** — closed-form BSM (`bsm_fast`) for Europeans and equivalent Americans; binomial CRR/JR for other Americans. (QuantLib's FD solver is used only for American vanna and volga.)
- **European requires analytic** — the `engine` parameter must be `analytic` for European style; pricing uses the pure-Python BSM path (validated against QuantLib to 6 dp).
- **Concurrent pricing via process pool** — QuantLib work runs in a `ProcessPoolExecutor` (default `min(8, cpu_count())` workers, configurable via `DESKPRICER_WORKERS`). Each worker has an isolated `Settings.instance()`. On Windows the workers are given NUL as standard input and output, so that they start under the MCP stdio transport. Per-task timeout defaults to 60 s, configurable via `DESKPRICER_TASK_TIMEOUT` (returns HTTP 503 `PRICING_TIMEOUT` on expiry).
- **Max 500 legs per portfolio** — hard limit to prevent accidental denial-of-self.
- **Bounded request ranges** — `t` ∈ [0, 100] years; `r`, `q` ∈ [−1, 5]; `b` ∈ [−0.5, 5]; `steps` ∈ [10, 5000]; `bump_spot_rel` ∈ (0, 0.1] (accepted, no longer used); `bump_vol_abs` ∈ (0, 0.01]; `bump_rate_abs` ∈ (0, 0.01].
- **No database or persistence** — all state is in-memory and per-request.
- **No auth, TLS, or rate limiting** — binds to `127.0.0.1` only.

## Sample Workbook

The file `sample/DeskPricer_Bitcoin_Demo.xlsx` is a ready-to-run Excel workbook that demonstrates:

- **Greeks sheet**: a European call on Bitcoin — $75K spot, $100K strike, 3M expiry, 50% vol — with live `WEBSERVICE` + `FILTERXML` formulas pulling price, delta, gamma, vega, theta, rho, and charm.
- **ImpliedVol sheet**: back out ~68.3% implied vol from a $3,398.71 market price using the `GET /v1/impliedvol` endpoint.
- **PnL Attribution sheet**: decompose PnL when spot rallies $75K → $80K and vol widens 50% → 55%, showing the delta, gamma, vega, theta and residual buckets. The vanna and volga rows read zero unless `&cross_greeks=true` is added to the sheet's URL.

Open the workbook, start DeskPricer, and the cells populate automatically.
