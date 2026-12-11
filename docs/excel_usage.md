# Excel Integration Guide

## Prerequisites

- DeskPricer running on `127.0.0.1:8765` — the standalone executable or `python -m deskpricer.main` from a source install; see the [README](../README.md) and [operator guide](operator_guide.md)
- Excel with `WEBSERVICE` and `FILTERXML` (Excel 2013 or later)

All prices below are as returned on 2026-12-11; they shift slightly with the date, because `t` is converted to whole calendar days and the expiry is rolled over weekends and holidays.

## Demo Workbook

The fastest way to get started is to open `sample/DeskPricer_Bitcoin_Demo.xlsx`. It contains three pre-built sheets:

1. **Greeks** — prices a Bitcoin European Call ($75K spot, $100K strike, 3M, 50% vol)
2. **ImpliedVol** — backs out implied vol from a market price
3. **PnL Attribution** — decomposes PnL across delta, gamma, vega, theta, and residual

Each sheet already has the `WEBSERVICE` and `FILTERXML` formulas wired up. Start DeskPricer and the cells populate automatically.

---

## Example 1: Price a Single Option + Greeks

Assume columns:

| Column | Label | Example |
|--------|-------|---------|
| `C` | Spot `s` | `100` |
| `K` | Strike `k` | `105` |
| `T` | Time to expiry `t` (years) | `0.25` |
| `R` | Rate `r` | `0.05` |
| `Q` | Dividend yield `q` | `0.02` |
| `B` | Borrow cost `b` (optional, default `0.0`) | `0.0` |
| `V` | Volatility `v` | `0.20` |
| `TYPE` | `call` or `put` | `call` |
| `STYLE` | `european` or `american` | `european` |

An optional cell left blank produces an empty parameter (`&b=`), which the service treats as omitted. The same holds for `valuation_date`, `steps`, `calendar` and the bump parameters.

### Build the URL (helper cell `H2`)

```excel
="http://127.0.0.1:8765/v1/greeks?s="&C2&"&k="&K2&"&t="&T2&"&r="&R2&"&q="&Q2&"&b="&B2&"&v="&V2&"&type="&TYPE2&"&style="&STYLE2
```

### Fetch the raw XML (`I2`)

```excel
=WEBSERVICE(H2)
```

### Extract the Greeks

| Output | Formula | Value for the example |
|--------|---------|-----------------------|
| Price | `=VALUE(FILTERXML(I2,"//outputs/price"))` | `2.288743` |
| Delta | `=VALUE(FILTERXML(I2,"//outputs/delta"))` | `0.356244` |
| Gamma | `=VALUE(FILTERXML(I2,"//outputs/gamma"))` | `0.037206` |
| Vega | `=VALUE(FILTERXML(I2,"//outputs/vega"))` | `0.185519` |
| Theta | `=VALUE(FILTERXML(I2,"//outputs/theta"))` | `-0.023042` |
| Rho | `=VALUE(FILTERXML(I2,"//outputs/rho"))` | `0.083111` |
| Charm | `=VALUE(FILTERXML(I2,"//outputs/charm"))` | `-0.001241` |

For an American option set `STYLE` to `american`. Add `&steps=500` for explicit control of the lattice; 500-step CRR is the default.

## Status and version cells

Show whether the service is up (`UP` when it is, `DOWN` otherwise):

```excel
=IFERROR(FILTERXML(WEBSERVICE("http://127.0.0.1:8765/v1/health"),"//status"),"DOWN")
```

Show the running version:

```excel
=FILTERXML(WEBSERVICE("http://127.0.0.1:8765/v1/version"),"//service")
```

---

## Example 2: Back Out Implied Volatility from a Market Price

You observe a mid-market price of `6.50` for the option in Example 1, held in `P2`, and want the implied vol.

### Build the URL (helper cell `H2`)

```excel
="http://127.0.0.1:8765/v1/impliedvol?s="&C2&"&k="&K2&"&t="&T2&"&r="&R2&"&q="&Q2&"&b="&B2&"&price="&P2&"&type="&TYPE2&"&style="&STYLE2
```

### Extract the solved vol

```excel
=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/implied_vol"))
```

**Expected output:** `0.417484` (≈ 41.7 % vol).

### Guard against ill-conditioned marks

Deep in or out of the money, a one-cent price error can move the IV by a whole vol-point. The same response reports `vega_at_iv` — vega at the solved vol, per 1 vol-point — for exactly this test. Below `0.01` the IV carries no information:

```excel
=IF(VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/vega_at_iv"))<0.01,"unreliable",VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/implied_vol")))
```

### American marks below the exercise value

An American mark below its immediate-exercise value (typical for a settlement print taken against a stale spot) is rejected with a hint. Add `&european_fallback=true` to solve it as a European instead; the response then carries `<fallback>european</fallback>` under `meta`, extractable with `"//meta/fallback"`.

---

## Example 3: PnL Attribution

You held a position yesterday (t−1) and want to explain today's PnL. Assume:

| Field | t−1 | t |
|-------|-----|---|
| Spot | `100` | `102` |
| Time to expiry (years) | `0.25` | `0.2466` |
| Vol | `0.20` | `0.22` |
| Rate | `0.05` | `0.05` |
| Dividend yield | `0.02` | `0.02` |
| Borrow | `0.0` | `0.0` |

### Build the URL (helper cell `H2`)

```excel
="http://127.0.0.1:8765/v1/pnl_attribution?s_t_minus_1=100&s_t=102&k=105&t_t_minus_1=0.25&t_t=0.2466&r_t_minus_1=0.05&r_t=0.05&q_t_minus_1=0.02&q_t=0.02&b_t_minus_1=0.0&b_t=0.0&v_t_minus_1=0.2&v_t=0.22&type=call&style=european&cross_greeks=true"
```

### Extract the attribution buckets

| Bucket | Formula |
|--------|---------|
| Actual PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/actual_pnl"))` |
| Delta PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/delta_pnl"))` |
| Gamma PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/gamma_pnl"))` |
| Vega PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/vega_pnl"))` |
| Theta PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/theta_pnl"))` |
| Rho PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/rho_pnl"))` |
| Vanna PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/vanna_pnl"))` |
| Volga PnL | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/volga_pnl"))` |
| Residual | `=VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/residual_pnl"))` |

### Expected output (per option)

| Bucket | Value |
|--------|-------|
| Price at t−1 | `2.288743` |
| Price at t | `3.448862` |
| Actual PnL | `1.160119` |
| Delta PnL | `0.712489` |
| Gamma PnL | `0.074411` |
| Vega PnL | `0.371038` |
| Theta PnL | `-0.023042` |
| Rho PnL | `0.0` |
| Vanna PnL | `0.034450` |
| Volga PnL | `0.003128` |
| Explained PnL | `1.172475` |
| Residual | `-0.012356` |

Every bucket is **per option**: multiply by the position size yourself. A `qty` parameter is accepted and echoed but never scales the outputs.

- `cross_greeks=true` adds the vanna and volga buckets; without it both are 0.
- `residual_pnl` is what the second-order expansion does not capture: higher-order effects and the difference between the two valuations' model errors.
- With no valuation dates the hold is one calendar day (`calendar_days` = 1 in `meta`) and `theta_pnl` is one day of decay. For a multi-day hold add `&valuation_date_t_minus_1=YYYY-MM-DD&valuation_date_t=YYYY-MM-DD` (both or neither); `theta_pnl` is then `theta × calendar_days`.
- `method=average` values vega, rho, vanna and volga at the average of the two dates instead of yesterday's; the default is `backward`.

---

## Example 4: Portfolio / Bulk Greeks

For book-level aggregation, call `POST /v1/portfolio/greeks` with a JSON body of up to 500 legs from Power Query or a small VBA helper. Each leg returns unit Greeks; the `aggregate` block is the qty-weighted sum. Request and response: [api.md](api.md#post-v1portfoliogreeks).

---

## Tips

1. **Throttle refreshes** — `WEBSERVICE` recalculates on every sheet change. For large sheets, consider VBA to batch-fetch into a cache table.
2. **Error handling** — wrap each `FILTERXML` in `IFERROR(...,"ERR")` so one bad row doesn't break the sheet.
3. **No market data in formulas** — the service fetches nothing itself; spot, vol, rates and prices come from your own cells or `BDP`/`BDH` formulas.
