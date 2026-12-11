# DeskPricer MCP Quickstart

DeskPricer exposes the same pricing engine as the local HTTP API through **MCP (Model Context Protocol)** over stdio. AI agents (Claude Desktop, Cursor, Continue, etc.) can call deterministic option pricing instead of guessing prices or Greeks.

Project: https://github.com/JohnJohnJohnJohn/portall_ws

## Install

The MCP server is the `deskpricer-mcp` command of the Python package (3.11+). The standalone executable is the HTTP server only.

```bash
pip install "deskpricer @ git+https://github.com/JohnJohnJohnJohn/portall_ws.git"
```

or from a clone:

```bash
git clone https://github.com/JohnJohnJohnJohn/portall_ws.git
cd portall_ws
pip install .
```

Either way installs `deskpricer-mcp` alongside the `deskpricer` HTTP server command. For development from a clone, `pip install -e ".[dev]"` also installs the test tools.

## Client configuration

DeskPricer communicates over **stdio** only — no HTTP port is required for MCP. Every MCP client takes the same server entry:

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

- **Cursor**: add it to `~/.cursor/mcp.json`, then reload.
- **Claude Desktop**: add it to `claude_desktop_config.json`, then restart.
- **Other clients**: the same `command` in the client's MCP server settings.

If `deskpricer-mcp` is not on your PATH, use the full path to the executable in your virtualenv, for example:

```json
{
  "mcpServers": {
    "deskpricer": {
      "command": "/path/to/venv/bin/deskpricer-mcp"
    }
  }
}
```

## Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `DESKPRICER_WORKERS` | `min(8, cpu_count())` | Process pool size for QuantLib pricing |
| `DESKPRICER_TASK_TIMEOUT` | `60` | Seconds one tool call may price for; on expiry the call returns `PRICING_TIMEOUT` |
| `DESKPRICER_INLINE` | unset | Set to `1` to run pricing in-process (testing only) |

## Tool catalog

All tools return **JSON text** in MCP `TextContent`, matching the HTTP API response shapes. The numbers below are as returned on 2026-12-11; they shift slightly with the date.

### `price_option`

**HTTP:** `GET /v1/greeks`

Price one vanilla call or put. Returns price and Greeks (delta, gamma, vega, theta, rho, charm) **per one contract**.

**Required:** `s`, `k`, `t`, `r`, `q`, `v`, `type` (`call`|`put`), `style` (`european`|`american`).
**Optional:** `b` (borrow cost), `engine`, `steps` (American tree, default 500), `valuation_date` (ISO, default today), `calendar`, `bump_vol_abs` / `bump_rate_abs` (American vega / rho bumps). `bump_spot_rel` is accepted and no longer used.

**Example arguments:**

```json
{
  "s": 100,
  "k": 105,
  "t": 0.25,
  "r": 0.05,
  "q": 0.02,
  "v": 0.20,
  "type": "call",
  "style": "european",
  "calendar": "null"
}
```

**Returns:**

```json
{
  "greeks": {
    "meta": { "service_version": "3.6.0", "quantlib_version": "1.42.1", "engine": "analytic", "valuation_date": "2026-12-11" },
    "inputs": { "s": 100.0, "k": 105.0, "t": 0.25, "r": 0.05, "q": 0.02, "b": 0.0, "v": 0.2, "type": "call", "style": "european", "calendar": "null" },
    "outputs": { "price": 2.288743132, "delta": 0.35624429, "gamma": 0.037205727, "vega": 0.185518969, "theta": -0.023041938, "rho": 0.083110888, "charm": -0.001241005 }
  }
}
```

An American put (spot 100, strike 100, one year, 25 % vol, no dividend) with `"type": "put", "style": "american"` returns price 7.972421495, delta -0.409611116, gamma 0.017704303, vega 0.378181473, theta -0.008489419, rho -0.327777207, charm -9.854e-05.

### `implied_volatility`

**HTTP:** `GET /v1/impliedvol`

Solve for implied vol given an observed market `price`.

**Required:** same as `price_option`, plus `price`.
**Optional:** `b`, `engine`, `steps`, `valuation_date`, `calendar`, `accuracy`, `max_iterations`, `verify_reprice`, `european_fallback` (American only). A price below the American immediate-exercise value is an arbitrage and is rejected; if it is valid for a *European* option (e.g. a settlement print against a stale spot), `european_fallback: true` solves it as a European and sets `meta.fallback = "european"`. Default `false`.

**Outputs:** `implied_vol`, `npv_at_iv` (reprice at the solved vol) and `vega_at_iv` (vega at the solved vol, per 1 vol-point). Treat `implied_vol` as unreliable when `vega_at_iv < 0.01` — one cent of price noise then moves it by more than a vol-point.

**Example:** a 3-month at-the-money call (spot 100, strike 100, rate 5 %, dividend 2 %) is worth 4.329511 at 20 % vol. Feed that mid back in:

```json
{ "s": 100, "k": 100, "t": 0.25, "r": 0.05, "q": 0.02, "price": 4.329510908, "type": "call", "style": "european", "calendar": "null" }
```

**Returns:** `implied_vol` 0.199999981, `npv_at_iv` 4.329510541, `vega_at_iv` 0.196668668. A mid of `4.33` reads 0.200025.

### `pnl_attribution`

**HTTP:** `GET /v1/pnl_attribution`

Explain PnL between two market snapshots with delta, gamma, vega, theta, rho; optionally vanna and volga (`cross_greeks: true`).

**Required:** `s_t_minus_1`, `s_t`, `k`, `t_t_minus_1`, `t_t` (must not increase), `r`, `q`, `v` at both dates (`_t_minus_1` / `_t`), `type`, `style`.
**Optional:** `b_t_minus_1`, `b_t`, `method` (`backward`|`average`), `cross_greeks`, `valuation_date_t_minus_1` / `valuation_date_t` (both or neither; default today with one calendar day elapsed), `steps`, `calendar`, `qty` (echoed only — outputs stay per unit), bump parameters.

**Example:** the at-the-money call above, spot 100 → 102, vol 20 % → 22 %, one day of decay:

```json
{
  "s_t_minus_1": 100, "s_t": 102, "k": 100,
  "t_t_minus_1": 0.25, "t_t": 0.2466,
  "r_t_minus_1": 0.05, "r_t": 0.05,
  "q_t_minus_1": 0.02, "q_t": 0.02,
  "v_t_minus_1": 0.20, "v_t": 0.22,
  "type": "call", "style": "european",
  "cross_greeks": true,
  "calendar": "null"
}
```

**Returns** (`pnl_attribution.outputs`, per option): `price_t_minus_1` 4.329510908, `price_t` 5.858115243, `actual_pnl` 1.528604335, `delta_pnl` 1.093872794, `gamma_pnl` 0.078883587, `vega_pnl` 0.393337336, `theta_pnl` -0.025576212, `rho_pnl` 0.0, `vanna_pnl` -0.001966687, `volga_pnl` 6.1291e-05, `explained_pnl` 1.538612109, `residual_pnl` -0.010007773.

### `portfolio_greeks`

**HTTP:** `POST /v1/portfolio/greeks`

Price up to **500 legs**; returns unit Greeks per leg and a **qty-weighted aggregate**. Legs are priced in a single worker task, so a very large American book can hit `DESKPRICER_TASK_TIMEOUT`.

**Required:** `legs[]`, each with `id` (unique), `qty`, and the `price_option` fields (`s`, `k`, `t`, `r`, `q`, `v`, `type`, `style`).
**Optional per leg:** `b`, `engine`, `steps`, `calendar`, `underlying_id`, bump parameters. **Optional:** `valuation_date` (default today). Legs sharing an `underlying_id` with spot prices more than 5 % apart produce a warning; the aggregate is then a first-order approximation.

**Example:** long 2 at-the-money calls, short 1 at-the-money put (the option above):

```json
{
  "legs": [
    { "id": "long_call", "qty": 2, "s": 100, "k": 100, "t": 0.25, "r": 0.05, "q": 0.02, "v": 0.20, "type": "call", "style": "european", "calendar": "null" },
    { "id": "short_put", "qty": -1, "s": 100, "k": 100, "t": 0.25, "r": 0.05, "q": 0.02, "v": 0.20, "type": "put", "style": "european", "calendar": "null" }
  ]
}
```

**Returns:** per-leg `price` 4.329510908 (call) and 3.588062172 (put), and `aggregate` price 5.070959644, delta 1.541962506, gamma 0.039441793, vega 0.196668668, theta -0.033653717, rho 0.371791821, charm -0.000186429.

## Conventions agents must follow

- **Decimals, not percentages:** `r=0.05`, `q=0.02`, `v=0.20` (not 5, 2, 20).
- **Booleans are JSON booleans:** `cross_greeks: true`, not the string `"true"`.
- **Time:** `t` is years on ACT/365; values below one day are floored to 1 calendar day.
- **Greek units:** vega and rho are per **1% point**; theta and charm are per **1 calendar day**.
- **Per-unit outputs:** multiply by position size yourself, except in `portfolio_greeks`, whose `aggregate` applies `qty`.
- **Engines:** `european` → `analytic`; `american` → `binomial_crr` (default) or `binomial_jr`.
- **Calendars:** `hong_kong` (default), `us_nyse`, `us_settlement`, `united_kingdom`, `null`.

## Validation prompt

After connecting the server, ask your agent:

> Use DeskPricer to price a 3-month European call: spot 100, strike 105, vol 20%, rate 5%, dividend 2%.

Expected: a JSON result with `greeks.outputs.price` ≈ 2.2887 and `delta` ≈ 0.3562.

## Errors

Failed tool calls come back with `isError: true`. When DeskPricer rejects the request, the text is JSON:

```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "...",
    "field": "s"
  }
}
```

Codes mirror the HTTP API: `INVALID_INPUT`, `UNSUPPORTED_COMBINATION`, `PRICING_TIMEOUT`, `PRICING_FAILURE`, and `NOT_FOUND` for an unknown tool.

The MCP layer checks arguments against each tool's input schema before the pricing code sees them, and a schema failure returns a plain-text message instead of the JSON body, for example `Input validation error: 'k' is a required property`.

## HTTP vs MCP

| Transport | When to use |
|-----------|-------------|
| MCP (`deskpricer-mcp`) | AI agents, Claude Desktop, Cursor |
| HTTP (`deskpricer`) | Excel `WEBSERVICE`, curl, local integrations |

Both paths call the same `pricing_service` layer and return the same numeric results.
