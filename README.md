# DeskPricer v3.6.0

Local HTTP pricing microservice for vanilla European and American equity options. Designed for Excel `WEBSERVICE` + `FILTERXML` integration — no VBA, no Bloomberg terminal calls inside the service. The same engine is also exposed to AI agents as an MCP server.

> **Design intent:** DeskPricer is a **local-only tool** for personal desk pricing and option analytics. It is **not intended to be run or served as a public/server-style service**. All design choices — localhost binding, no auth, no TLS, no rate limiting, XML-by-default — reflect this.

---

## Quickstart

**Standalone executable (recommended, Windows).** Download `DeskPricer_v3.exe` from the [Releases](https://github.com/JohnJohnJohnJohn/portall_ws/releases) page and run it:

```powershell
.\DeskPricer_v3.exe              # listens on http://127.0.0.1:8765
.\DeskPricer_v3.exe --port 9000  # custom port
```

**From source** (Python 3.11+):

```powershell
git clone https://github.com/JohnJohnJohnJohn/portall_ws.git
cd portall_ws
python -m venv .venv
.venv\Scripts\activate
pip install .
python -m deskpricer.main
```

Test it:

```powershell
curl "http://127.0.0.1:8765/v1/greeks?s=100&k=105&t=0.25&r=0.05&q=0.02&b=0.0&v=0.20&type=call&style=european"
```

Expected output (XML):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<greeks>
  <meta>
    <service_version>3.6.0</service_version>
    <quantlib_version>1.42.1</quantlib_version>
    <engine>analytic</engine>
    <valuation_date>2026-12-11</valuation_date>
  </meta>
  <inputs>
    <s>100.0</s>
    <k>105.0</k>
    <t>0.25</t>
    <r>0.05</r>
    <q>0.02</q>
    <b>0.0</b>
    <v>0.2</v>
    <type>call</type>
    <style>european</style>
  </inputs>
  <outputs>
    <price>2.288743132</price>
    <delta>0.35624429</delta>
    <gamma>0.037205727</gamma>
    <vega>0.185518969</vega>
    <theta>-0.023041938</theta>
    <rho>0.083110888</rho>
    <charm>-0.001241005</charm>
  </outputs>
</greeks>
```

The values are as returned on 2026-12-11. They shift slightly with the date, because `t` is converted to whole calendar days and the expiry is rolled over weekends and holidays.

For JSON, send `Accept: application/json` or append `?format=json`.

---

## Use with AI agents (MCP)

DeskPricer is an MCP server over stdio. It comes with the Python package; the standalone executable is the HTTP server only.

```bash
pip install "deskpricer @ git+https://github.com/JohnJohnJohnJohn/portall_ws.git"
```

This installs the `deskpricer-mcp` command. Cursor (`~/.cursor/mcp.json`) and Claude Desktop (`claude_desktop_config.json`) both take:

```json
{
  "mcpServers": {
    "deskpricer": {
      "command": "deskpricer-mcp",
      "args": []
    }
  }
}
```

If `deskpricer-mcp` is not on your PATH, use the full path to the executable in your virtualenv.

Tools: `price_option`, `implied_volatility`, `pnl_attribution`, `portfolio_greeks` — the same pricing engine as the HTTP API. Full setup, tool reference and example calls: [docs/mcp_quickstart.md](docs/mcp_quickstart.md).

---

## Excel in one row

Check that the service is up (`UP` when it is, `DOWN` otherwise):

```excel
=IFERROR(FILTERXML(WEBSERVICE("http://127.0.0.1:8765/v1/health"),"//status"),"DOWN")
```

Price one option per row: build the URL in a helper cell, fetch it with `WEBSERVICE`, read each value with `FILTERXML`. Assume:

| Column | Label | Example |
|--------|-------|---------|
| C | Spot | `100` |
| K | Strike | `105` |
| T | Time to expiry (years) | `0.25` |
| R | Risk-free rate | `0.05` |
| Q | Dividend yield | `0.02` |
| B | Borrow cost (optional, default 0) | `0.0` |
| V | Volatility | `0.20` |
| TYPE | Option type | `call` |
| STYLE | Style | `european` |

**Build the URL** (helper cell `H2`):

```excel
="http://127.0.0.1:8765/v1/greeks?s="&C2&"&k="&K2&"&t="&T2&"&r="&R2&"&q="&Q2&"&b="&B2&"&v="&V2&"&type="&TYPE2&"&style="&STYLE2
```

**Fetch the XML** (`I2`): `=WEBSERVICE(H2)`

**Read the values:**

| Output | Formula | Value for the example |
|--------|---------|-----------------------|
| Price | `=VALUE(FILTERXML(I2,"//outputs/price"))` | `2.288743` |
| Delta | `=VALUE(FILTERXML(I2,"//outputs/delta"))` | `0.356244` |
| Gamma | `=VALUE(FILTERXML(I2,"//outputs/gamma"))` | `0.037206` |
| Vega | `=VALUE(FILTERXML(I2,"//outputs/vega"))` | `0.185519` |
| Theta | `=VALUE(FILTERXML(I2,"//outputs/theta"))` | `-0.023042` |
| Rho | `=VALUE(FILTERXML(I2,"//outputs/rho"))` | `0.083111` |
| Charm | `=VALUE(FILTERXML(I2,"//outputs/charm"))` | `-0.001241` |

> **Tip:** wrap each `FILTERXML` in `IFERROR(...,"ERR")` so one bad row doesn't break the sheet.

Implied volatility, PnL attribution and portfolio Greeks, with worked numbers: [docs/excel_usage.md](docs/excel_usage.md).

---

## Try the Demo Workbook

Open **`sample/DeskPricer_Bitcoin_Demo.xlsx`** for a ready-to-run example. It contains 3 sheets:

| Sheet | What it shows |
|-------|---------------|
| **Greeks** | Bitcoin European Call — $75K spot, $100K strike, 3M expiry, 50% vol |
| **ImpliedVol** | Back out ~68.3% implied vol from a $3,398.71 market price |
| **PnL Attribution** | Decompose PnL when spot rallies $75K → $80K and vol widens 50% → 55% |

Each sheet has the actual `WEBSERVICE` and `FILTERXML` formulas pre-loaded. Just start DeskPricer and the cells will populate automatically.

---

## What it does

- **Price + Greeks** for one option or a multi-leg book — European options on the closed form, American options on a binomial lattice (500 steps by default)
- **Implied volatility** — solved on the same engine that prices the option; every response carries `vega_at_iv`, the measure of how far the solved vol can be trusted
- **PnL attribution** — decompose option PnL into delta, gamma, vega, theta, rho, vanna, volga, and residual
- **MCP server** — the same four operations as tools for AI agents
- **XML by default** — Excel `WEBSERVICE` + `FILTERXML` work out of the box; JSON available via `Accept: application/json`
- **Localhost-only** — binds to `127.0.0.1`; no network exposure

---

## Conventions

| Greek | Unit / Convention |
|-------|-------------------|
| `delta` | Absolute (∂V/∂S) |
| `gamma` | Absolute (∂²V/∂S²) |
| `vega` | Per **1 vol point** |
| `theta` | Per **calendar day** (ACT/365): the one-calendar-day revalue minus today's price. Negative for a decaying long option. The sign is opposite to Bloomberg DM<GO>, which reports theta as positive decay. |
| `rho` | Per **1 rate point** (risk-free rate only; no dividend-yield or borrow-cost rho) |
| `charm` | Per **calendar day** (∂delta/∂t) |

**Borrow cost (`b`)**: Optional annualized stock borrow cost (decimal). Effective cost-of-carry is `r − q − b`. Omitted or `0.0` means no borrow cost.

**Time to expiry (`t`)**: Supplied in years under ACT/365. Internally converted to calendar days (`round(t * 365)`) with a hard floor of 1 day, then rolled to the next business day using the chosen calendar (`hong_kong` by default). Theta and charm are computed per calendar day, not per business day.

**PnL attribution**: every bucket is **per unit** — `qty` is accepted and echoed but never scales the outputs. `meta.calendar_days` is the number of calendar days between the two valuation dates (1 when both are omitted), and `theta_pnl = theta × calendar_days`. Provide explicit dates for multi-day holds.

**American options**: priced on a binomial lattice, 500 steps by default. Delta, gamma, theta and charm are read from the lattice itself and vanna and volga from a finite-difference solver. At the default, delta, gamma, rho, theta, vanna and volga are within about 0.6 % of a reference solution at the 90th percentile, vega within 1.6 % and charm within 4 %. The worst cases on the test grid are 19 % for charm, 9 % for vanna, 8 % for theta and 5 % for vega and rho. Results are less reliable within about a day of the early-exercise boundary, for week-long options, at low volatility on the default engine and beyond about 20 years. `bump_spot_rel` is accepted and no longer used. Measured accuracy and what remains open: [docs/numerical_analysis.md](docs/numerical_analysis.md).

---

## Configuration

| Setting | Default | Purpose |
|---------|---------|---------|
| `--port`, or `DESKPRICER_PORT` | `8765` | TCP port; the flag wins over the variable |
| `--host` | `127.0.0.1` | Interface to bind |
| `--quiet` | off | Suppress request logs (useful as a background service) |
| `DESKPRICER_WORKERS` | `min(8, cpu_count())` | Size of the process pool that runs QuantLib |
| `DESKPRICER_TASK_TIMEOUT` | `60` seconds | Limit on one pricing task; on expiry the request returns `503 PRICING_TIMEOUT` |
| `DESKPRICER_LOG_DIR` | `C:\ProgramData\DeskPricer\logs` (Windows) or `~/.local/share/deskpricer/logs` | Log directory |

Logs are structured JSON in a rotating file (10 MB, 5 backups). If the directory cannot be created, logs go to stderr.

Running as a Windows service, and more: [docs/operator_guide.md](docs/operator_guide.md).

---

## Error codes

Every error returns the same body — `<error><code>…</code><message>…</message><field>…</field></error>` in XML, or the same keys in JSON. `field` names the offending parameter when there is one.

| HTTP | Code | Meaning |
|------|------|---------|
| 400 | `INVALID_INPUT` | Business-rule validation failed (e.g. price outside arbitrage bounds) |
| 422 | `INVALID_INPUT` | Schema validation failed (a missing or out-of-range parameter) |
| 422 | `UNSUPPORTED_COMBINATION` | Engine/style mismatch |
| 404 | `NOT_FOUND` | Unknown endpoint |
| 405 | `METHOD_NOT_ALLOWED` | Wrong HTTP method |
| 500 | `PRICING_FAILURE` | Unexpected internal error (no traceback leaked) |
| 503 | `PRICING_TIMEOUT` | A pricing task exceeded `DESKPRICER_TASK_TIMEOUT` |

---

## Troubleshooting

- **QuantLib install fails** with a compiler or wheel error: use a pre-built wheel (`pip install QuantLib`); on an unsupported platform a C++ compiler and CMake are needed. See [docs/operator_guide.md](docs/operator_guide.md).
- **Zero-DTE surprises**: `t=0` is floored to 1 calendar day, so the option keeps a small time-value premium rather than collapsing to intrinsic. This is intentional.
- **Engine/style mismatches**: `style=european` only accepts `engine=analytic`; `style=american` only accepts `engine=binomial_crr` (the default) or `engine=binomial_jr`. Anything else returns `422 UNSUPPORTED_COMBINATION`.
- **Excel shows garbled text**: Excel's `WEBSERVICE` gets XML, which `FILTERXML` reads. For JSON, send `Accept: application/json` or append `?format=json`.

---

## Limitations

- **Pricing engines** — closed-form BSM for Europeans and equivalent Americans; binomial CRR/JR for other Americans; QuantLib's finite-difference solver for American vanna and volga. Implied vol inverts the same engine the caller requests (binomial, 500 steps by default, for other Americans).
- **Concurrent QuantLib via process pool** — default `min(8, cpu_count())` workers (`DESKPRICER_WORKERS`). Portfolio legs batch in a single worker call per request, at most 500 legs.
- **Bounded request ranges** — `steps` 10–5000; `t` 0–100 years; `bump_spot_rel` ≤ 0.1 (accepted, no longer used), `bump_vol_abs` ≤ 0.01, `bump_rate_abs` ≤ 0.01.
- **No database or persistence** — all state is in-memory per-request.
- **No auth, TLS, or rate limiting** — local-only by design.

---

## Running tests

```powershell
pip install -e ".[dev]"
pip install ruff            # not part of [dev]
pytest tests -v             # 508 tests; no running server needed
```

---

## Design notes

### Local-only by design

DeskPricer is built as a **personal desktop tool**, not a public API. This explains every intentional omission:

- **No authentication / authorization** — only `127.0.0.1` can reach the service.
- **No TLS / HTTPS** — local loopback traffic is unencrypted by design.
- **No rate limiting** — concurrent requests are handled by a process pool rather than serialized on a single QuantLib global state.
- **No Swagger / Redoc** — OpenAPI docs are hidden.
- **XML by default** — Excel's `WEBSERVICE` function does not send `Accept: application/json`.

### Why QuantLib runs in a process pool

QuantLib's Python bindings rely on a single process-global `Settings.instance()` object. Rather than serializing all requests with an `asyncio.Lock`, DeskPricer dispatches QuantLib work to a `ProcessPoolExecutor`. Each worker process has its own isolated settings, so concurrent agent or Excel calls can price in parallel without corrupting evaluation dates.

On Windows the pool is made only after the service's standard input and output handles are pointed at NUL. Windows gives every child a copy of its parent's standard handles, and a worker's interpreter flushes its standard input as it starts; under the MCP stdio transport, where a read is always pending on stdin, that flush never returned and every tool call timed out (fixed in 3.6.0).

Europeans and economically equivalent Americans bypass QuantLib entirely and use a pure-Python BSM implementation (`bsm_fast`), validated against QuantLib to six decimal places.

### Why PnL attribution uses GET with many query params

Excel's `WEBSERVICE` function only supports HTTP GET. Since the primary user of this service is Excel, `GET /v1/pnl_attribution` is designed for `WEBSERVICE` compatibility. Programmatic clients that prefer a JSON body can use `POST /v1/portfolio/greeks` for multi-leg books.

Module boundaries, data flow and invariants: [docs/architecture.md](docs/architecture.md).

---

## Project structure

```
portall_ws/
├── pyproject.toml
├── README.md, CHANGELOG.md, CONVENTIONS.md, AGENTS.md
├── src/deskpricer/
│   ├── main.py              # Uvicorn entrypoint, CLI args
│   ├── app.py               # FastAPI factory, middleware, exception handlers
│   ├── routers/             # One APIRouter per endpoint
│   ├── services/            # pricing_service.py orchestration, ql_runtime.py worker pool
│   ├── worker.py            # Process-pool worker entrypoints
│   ├── pricing/             # bsm_fast, american, implied_vol, cross_greeks, engine, conventions, constants
│   ├── schemas.py           # Pydantic request models
│   ├── responses.py         # XML/JSON serializers
│   ├── errors.py            # Custom exceptions and handlers
│   ├── logging_config.py    # Structured JSON logging
│   ├── mcp_server.py        # MCP stdio server (deskpricer-mcp)
│   └── mcp_tools.py         # MCP tool schemas and descriptions
├── tests/                   # pytest + hypothesis; fixtures/ holds the regression baselines
├── scripts/                 # executable build, demo workbook and fixture generators, service scripts
├── sample/                  # Demo Excel workbook
└── docs/
```

## Documentation

| Document | Contents |
|----------|----------|
| [docs/api.md](docs/api.md) | HTTP API reference: parameters, conventions, worked examples |
| [docs/excel_usage.md](docs/excel_usage.md) | Excel formulas for price, implied vol, PnL attribution and portfolio Greeks |
| [docs/mcp_quickstart.md](docs/mcp_quickstart.md) | MCP setup, tool reference, example calls |
| [docs/operator_guide.md](docs/operator_guide.md) | Running as a service, configuration, logs, troubleshooting |
| [docs/architecture.md](docs/architecture.md) | Module boundaries, data flow, invariants |
| [CONVENTIONS.md](CONVENTIONS.md) | Financial conventions, named constants, numerical methods |
| [docs/numerical_analysis.md](docs/numerical_analysis.md) | Open numerical problems |
| [docs/numerical_analysis_report.md](docs/numerical_analysis_report.md) | Technical report behind them |
| [CHANGELOG.md](CHANGELOG.md) | Release history |

## License

MIT
