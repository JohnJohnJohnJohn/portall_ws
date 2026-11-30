# Excel Integration Guide

## Prerequisites

- Service running on `127.0.0.1:8765` (install via NSSM scripts)
- Excel with `WEBSERVICE` and `FILTERXML` functions (Excel 2013+)

## Demo Workbook

The fastest way to get started is to open `sample/DeskPricer_Bitcoin_Demo.xlsx`. It contains three pre-built sheets:

1. **Greeks** — prices a Bitcoin European Call ($75K spot, $100K strike, 3M, 50% vol)
2. **ImpliedVol** — backs out implied vol from a market price
3. **PnL Attribution** — decomposes PnL across delta, gamma, vega, theta, and residual

Each sheet already has the `WEBSERVICE` and `FILTERXML` formulas wired up. Start DeskPricer and the cells populate automatically.

---

## Single-Option Row Pattern

Assume columns:
- `C` = spot `s`
- `K` = strike `k`
- `T` = time to expiry `t`
- `R` = rate `r`
- `Q` = dividend yield `q`
- `B` = borrow cost `b` (optional; default `0.0` — leaving the cell blank yields
  an empty `&b=` parameter, which is accepted; the same holds for other
  optional fields such as `valuation_date`, `steps`, and `calendar`)
- `V` = volatility `v`
- `TYPE` = `call` or `put`
- `STYLE` = `european` or `american`

### Build the URL

```excel
="http://127.0.0.1:8765/v1/greeks?s="&C2&"&k="&K2&"&t="&T2&"&r="&R2&"&q="&Q2&"&b="&B2&"&v="&V2&"&type="&TYPE2&"&style="&STYLE2
```

### Fetch Raw XML

```excel
=WEBSERVICE(H2)
```

### Extract Individual Greeks

| Cell | Formula |
|------|---------|
| Price | `=VALUE(FILTERXML(I2,"//outputs/price"))` |
| Delta | `=VALUE(FILTERXML(I2,"//outputs/delta"))` |
| Gamma | `=VALUE(FILTERXML(I2,"//outputs/gamma"))` |
| Vega  | `=VALUE(FILTERXML(I2,"//outputs/vega"))` |
| Theta | `=VALUE(FILTERXML(I2,"//outputs/theta"))` |
| Rho   | `=VALUE(FILTERXML(I2,"//outputs/rho"))` |
| Charm | `=VALUE(FILTERXML(I2,"//outputs/charm"))` |

## Status Cell

Show whether the service is up:

```excel
=IFERROR(FILTERXML(WEBSERVICE("http://127.0.0.1:8765/v1/health"),"//status")="UP","DOWN")
```

Or a simpler liveness check:

```excel
=IFERROR(FILTERXML(WEBSERVICE("http://127.0.0.1:8765/v1/health"),"//status"),"DOWN")
```

## Version Cell

```excel
=FILTERXML(WEBSERVICE("http://127.0.0.1:8765/v1/version"),"//service")
```

## Implied Volatility Cell

If you know the market price and want to back out IV:

```excel
="http://127.0.0.1:8765/v1/impliedvol?s="&C2&"&k="&K2&"&t="&T2&"&r="&R2&"&q="&Q2&"&b="&B2&"&price="&P2&"&type="&TYPE2&"&style="&STYLE2
```

Then extract the solved vol:

```excel
=VALUE(FILTERXML(J2,"//outputs/implied_vol"))
```

For a reliability check, the same response reports `vega_at_iv` (vega at the solved vol, per 1 vol-point). Below `0.01` a one-cent error in the mark moves the IV by more than a vol-point, so show a warning instead of the number:

```excel
=IF(VALUE(FILTERXML(J2,"//outputs/vega_at_iv"))<0.01,"unreliable",VALUE(FILTERXML(J2,"//outputs/implied_vol")))
```

If an American mark comes back below its immediate-exercise value (typical for a settlement print taken against a stale spot), the request is rejected with a hint. Add `&european_fallback=true` to solve it as a European instead; the response then carries `<fallback>european</fallback>` under `meta`, extractable with `"//meta/fallback"`.

## Tips

1. **Throttle refreshes** — `WEBSERVICE` recalculates on every sheet change. For large sheets, consider VBA to batch-fetch into a cache table.
2. **Error handling** — wrap each `FILTERXML` in `IFERROR(...,"ERR")` so one bad row doesn't break the sheet.
3. **American options** — add `&steps=500` to the URL if you want explicit control; otherwise the service defaults to 500-step CRR.
4. **No Bloomberg in formulas** — the service is pure analytic; all market data comes from your existing `BDP`/`BDH` cells.
