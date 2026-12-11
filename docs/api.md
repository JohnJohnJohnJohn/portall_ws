# DeskPricer API Reference

## Base URL

```
http://127.0.0.1:8765/v1
```

Port is configurable with `--port` or the `DESKPRICER_PORT` environment variable (the flag wins). Other settings are `--host` (default `127.0.0.1`) and `--quiet` (no request logs).

## Content Negotiation

- **Default:** XML (`application/xml; charset=utf-8`) for Excel `FILTERXML` compatibility.
- **JSON:** Send `Accept: application/json` or append `?format=json`.

---

## Endpoints

### `GET /v1/health`

Liveness probe.

**Response (XML):**
```xml
<health>
  <status>UP</status>
  <uptime_seconds>12345</uptime_seconds>
</health>
```

### `GET /v1/version`

Version metadata.

**Response (XML):**
```xml
<version>
  <service>3.6.0</service>
  <quantlib>1.42.1</quantlib>
  <python>3.12.7</python>
</version>
```

`quantlib` and `python` are those of the installation; the standalone executable built by the release workflow reports its own.

### `GET /v1/greeks`

Price a single vanilla option and return Greeks.

#### Query Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| `s` | float > 0 | Yes | Spot price |
| `k` | float > 0 | Yes | Strike |
| `t` | 0 ≤ float ≤ 100 | Yes | Time to expiry in years (ACT/365F). Values < 1/365 are floored to 1 day. The pricer does **not** accept an explicit expiry date; callers must derive `t` from a real, pre-validated expiry (e.g. `(expiry_date - today).days / 365`). |
| `r` | −1 ≤ float ≤ 5 | Yes | Continuously compounded risk-free rate |
| `q` | −1 ≤ float ≤ 5 | Yes | Continuously compounded dividend yield |
| `b` | float | No | Annualized continuously compounded stock borrow cost (decimal). Reduces effective cost-of-carry: carry = r − q − b. Default: `0.0`. Range: [−0.5, 5.0]. |
| `v` | float > 0 | Yes | Black volatility (decimal) |
| `type` | `call` / `put` | Yes | Option type |
| `style` | `european` / `american` | Yes | Option style |
| `engine` | enum | No | `analytic`, `binomial_crr`, `binomial_jr`. Default: `analytic` for European, `binomial_crr` for American |
| `steps` | int (10–5000) | No | Lattice steps requested — the same parameter, with the same default of 500, on every endpoint. Used as given, except that it is widened by 2–18 steps, keeping its parity, on the few expiry days where QuantLib's time grid would stop short of the maturity (about 2 % of days at 500 steps). Ignored for European options and for American cross-greeks. |
| `calendar` | enum | No | `hong_kong`, `us_nyse`, `us_settlement`, `united_kingdom`, `null`. Default: `hong_kong` |
| `valuation_date` | ISO date | No | Defaults to today |
| `bump_spot_rel` | float | No | Accepted for backward compatibility and **no longer used**: delta, gamma, theta and charm do not depend on a spot bump. Default: 0.01 |
| `bump_vol_abs` | float | No | Absolute vol bump for the American vega (per 1 vol point). Default: 0.005 (0.5 vol points) |
| `bump_rate_abs` | float | No | Absolute rate bump for the American rho (per 1 rate point). Default: 0.001 |

#### Default Engine Selection

- `style=european` → `analytic` (Black-Scholes-Merton closed form)
- `style=american` → `binomial_crr` (Cox-Ross-Rubinstein) with 500 steps

> **American early exercise**: American options are priced with early-exercise permitted from the valuation date onward.  This matches the standard convention for listed equity options.
>
> **American → European reroute**: when the early-exercise right is provably worthless the option is priced on the exact closed form instead of a lattice — calls with carry `q + b ≤ 0` **and** `r ≥ 0` (Merton's condition), puts with carry `q + b ≥ 0` **and** `r ≤ 0`. Both legs of each condition matter: a negative rate makes the strike liability accrete, so with `r < 0` early exercise of an ITM call *is* optimal. `/impliedvol` applies the same rule, so a rerouted option's price round-trips exactly between the two endpoints.
>
> **Bloomberg DM<GO> sign convention comparison**:
>
> | Field | DeskPricer | Bloomberg DM<GO> | Notes |
> |-------|-----------|------------------|-------|
> | `theta` | Negative for long decay | Positive decay figure | DeskPricer follows forward P&L sign; Bloomberg shows absolute decay |
> | `charm` | Change in delta per calendar day passing | Same sign convention | Both use 1-calendar-day forward difference |
>
> Worked example: a long ATM call with `theta = -0.05` means the position is expected to lose approximately $0.05 in value for each calendar day that passes, all else equal.  The equivalent Bloomberg line would read `5.00` (displayed as positive decay).

#### Greek Conventions

| Greek | Definition | Unit |
|-------|-----------|------|
| `delta` | ∂V/∂S | absolute |
| `gamma` | ∂²V/∂S² | absolute |
| `vega` | ∂V/∂σ | per **1% vol point** (standard market convention) |
| `theta` | ∂V/∂t | per **calendar day** (1-calendar-day revalue − today's price). Negative for a decaying long option. Sign is opposite to Bloomberg DM<GO>, which reports theta as positive decay. |
| `rho` | ∂V/∂r | per **1% rate point** (standard market convention) |
| `charm` | ∂²V/∂S∂t = ∂delta/∂t | per **calendar day** (delta at t − 1/365 − delta today). Inherits the same forward-looking convention as theta.

> **Rho scope**: `rho` measures sensitivity to the **risk-free rate** (`r`) only. DeskPricer does not return a dividend-yield rho (`rho_q`) or a borrow-cost rho (`rho_b`).
>
> **Unit-basis note**: All values in `<outputs>` are **per unit** (qty = 1).  The pricer prices one contract at a time and does not model position sizing.  Quantity scaling is the caller's responsibility.
>
> **Step count**: `steps` is the lattice step count — 500 by default, the same parameter with the same meaning on every endpoint, used as given except for a widening of 2–18 steps on expiry days where QuantLib's time grid would stop short of the maturity (without it the American price is wrong by up to 0.6 % and every Greek that compares two maturities inherits the jump). A `/greeks` price fed to `/impliedvol` therefore inverts back to the input vol — at the default and at any explicit `steps`. Cost scales with steps squared: ≈11 ms per American leg with full Greeks at 500 steps, ≈110 ms at 2000. A warning is logged when steps are likely insufficient: fewer than 100 steps, or fewer than 50 per year of maturity (the default beyond 10 years); it names the count to use. See `CONVENTIONS.md §4.1`.
>
> **How the American Greeks are taken**: delta is the lattice engine's own, from the first step of the tree; gamma is a second difference over three lattices that share their nodes, so the lattice's alignment error cancels; theta and charm are the one-calendar-day change, read from the engine's own instantaneous theta and delta on the expiry lattice and on one a day earlier (theta is their mean, charm the difference of the deltas). When expiry sits at `valuation_date + 1` (any `t` up to 1.5 days), one calendar day *is* the rest of the option's life, so theta is `intrinsic − price` and charm is `0` — the same convention as the European path. An in-the-money American that the lattice prices at its exercise value is exercised now: delta is reported as ±1 and every other Greek as 0.
>
> **Accuracy guidance for Americans (measured at 500 steps against a finite-difference reference — see `docs/numerical_analysis_report.md` §13)**: the *price* is within 2 bp of spot at worst. At the median every Greek is within 0.2 % except vega (0.3–0.4 %) and charm (about 0.9 %). At the 90th percentile delta, gamma, rho, theta, vanna and volga are within 0.04–0.6 %, vega within 1.4–1.6 % and charm within 4.5 %. The widest errors on the test grid are charm 19 %, vanna 9 %, theta 8 %, and vega and rho 5 % (plus one call whose true volga is about zero, where volga reads 76 % off). Less reliable, and to be read with care: (1) options within about a day of their early-exercise boundary, where theta, charm and the price itself are uncertain at the 1e-3 level; (2) week-long at-the-money options, whose theta carries a 0.3 % bias; (3) the CRR engine at low volatility, which is biased low within about five times `|r − q − b|·√(T/steps)` (0.2 % for a one-year option at r = 5 %) and refused below it with a message that names `binomial_jr` or more steps; (4) maturities beyond about 20 years at the default step count (−0.1 % at 30 years): raise `steps`. Raising `steps` reduces all of these except (1) and (2). The full list of what remains is in `docs/numerical_analysis.md`.

#### Response (XML)

```xml
<greeks>
  <meta>
    <service_version>3.6.0</service_version>
    <quantlib_version>1.42.1</quantlib_version>
    <engine>analytic</engine>
    <valuation_date>2026-04-22</valuation_date>
  </meta>
  <inputs>
    <s>100.0</s>
    <k>105.0</k>
    <t>0.2466</t>
    <r>0.045</r>
    <q>0.012</q>
    <b>0.0</b>
    <v>0.22</v>
    <type>call</type>
    <style>european</style>
  </inputs>
  <outputs>
    <price>2.667973</price>
    <delta>0.374319</delta>
    <gamma>0.034621</gamma>
    <vega>0.187806</vega>
    <theta>-0.026058</theta>
    <rho>0.085719</rho>
    <charm>-0.001205</charm>
  </outputs>
</greeks>
```

### `POST /v1/portfolio/greeks`

Bulk endpoint for book-level aggregation.

#### Request Fields (JSON body)

| Name | Type | Required | Description |
|------|------|----------|-------------|
| `valuation_date` | ISO date | No | Defaults to today |
| `legs` | array of 1–500 objects | Yes | One object per leg, with the fields below |
| `legs[].id` | string, 1–32 characters | Yes | Unique within the portfolio |
| `legs[].qty` | float (±1e12) | Yes | Consumer-side scaling factor, applied only to the `aggregate` block; negative for a short leg |
| `legs[].underlying_id` | string, up to 32 characters | No | Groups legs by underlying for the divergent-spot warning |
| `legs[].s`, `k`, `t`, `r`, `q`, `v`, `type`, `style` | — | Yes | The `/v1/greeks` parameters |
| `legs[].b`, `engine`, `steps`, `calendar`, `bump_*` | — | No | The optional `/v1/greeks` parameters |

An empty string is treated as omitted for every optional field on every endpoint, so a blank Excel cell does not fail the request.

> **Divergent spots**: legs sharing an explicit `underlying_id` whose spot prices diverge by more than 5% produce a **server-side warning** (the request still succeeds); the `aggregate` block is then only a first-order linear approximation across independent positions.

> **Timeout**: all legs are priced in a single worker task subject to `DESKPRICER_TASK_TIMEOUT` (60s default).  Books of hundreds of American legs — especially with explicit `steps` in the thousands — can exceed it and return `503 PRICING_TIMEOUT`; raise the env var or lower `steps` for such books.

#### Request Body (JSON)

```json
{
  "valuation_date": "2026-04-20",
  "legs": [
    {
      "id": "L1",
      "qty": 10,
      "s": 100,
      "k": 105,
      "t": 0.25,
      "r": 0.045,
      "q": 0.012,
      "b": 0.0,
      "v": 0.22,
      "type": "call",
      "style": "european",
      "calendar": "hong_kong"
    }
  ]
}
```

#### Response (JSON)

```json
{
  "portfolio": {
    "meta": {
      "service_version": "3.6.0",
      "quantlib_version": "1.42.1",
      "valuation_date": "2026-04-20"
    },
    "legs": [
      {
        "id": "L1",
        "engine": "analytic",
        "price": 2.693934,
        "delta": 0.375509,
        "gamma": 0.034463,
        "vega": 0.189030,
        "theta": -0.025961,
        "rho": 0.086904,
        "charm": -0.001189
      }
    ],
    "aggregate": {
      "price": 26.939340,
      "delta": 3.755086,
      "gamma": 0.344634,
      "vega": 1.890295,
      "theta": -0.259609,
      "rho": 0.869036,
      "charm": -0.011895
    }
  }
}
```

Aggregate = Σ qty × per-leg Greek (including price). Values are shown rounded to six decimals.

> **Unit-basis note**: Each element in `legs` returns **per-unit** Greeks (unscaled).  Only the `aggregate` block reflects `qty`-weighted sums.

#### Response (XML)

```xml
<portfolio>
  <meta>
    <service_version>3.6.0</service_version>
    <quantlib_version>1.42.1</quantlib_version>
    <valuation_date>2026-04-20</valuation_date>
  </meta>
  <legs>
    <leg>
      <id>L1</id>
      <engine>analytic</engine>
      <price>2.693934</price>
      <delta>0.375509</delta>
      <gamma>0.034463</gamma>
      <vega>0.189030</vega>
      <theta>-0.025961</theta>
      <rho>0.086904</rho>
      <charm>-0.001189</charm>
    </leg>
  </legs>
  <aggregate>
    <price>26.939340</price>
    <delta>3.755086</delta>
    <gamma>0.344634</gamma>
    <vega>1.890295</vega>
    <theta>-0.259609</theta>
    <rho>0.869036</rho>
    <charm>-0.011895</charm>
  </aggregate>
</portfolio>
```

---

### `GET /v1/impliedvol`

Solve for implied volatility given an observed market price.

> **Conditioning caveat**: IV error scales as 1/vega. Deep-ITM/OTM targets
> (vega < ~0.01 per 1 vol-point) invert ill-conditionedly — a one-cent price
> discrepancy can move the solved IV by more than a full vol-point while still
> repricing exactly. Such IVs carry no volatility information and should not
> feed calibration. Every response reports `vega_at_iv` so the caller can test
> this directly (see **Outputs** below), and the service logs a structured
> `ill-conditioned` warning below the same 0.01 threshold; the solve still
> succeeds. See `docs/numerical_analysis_report.md` §8.1 for the measured table.

> **Reroute**: an American whose early-exercise right is provably worthless
> (see `/v1/greeks` above) is inverted on the same closed form `/greeks` uses,
> so feeding a `/v1/greeks` price back in recovers the input vol to the solver
> accuracy (`1e-4` by default) and the result does not depend on `steps`.

> **How the American objective is priced (other Americans)**: DeskPricer
> inverts the requested lattice *itself* — a Brent search over the `engine` /
> `steps` tree, i.e. the same model `/greeks` uses. (QuantLib's own
> `impliedVolatility()` ignores the engine set on the option and would
> substitute a default-grid finite-difference solver, so it is not used here.)
> Consequently `engine` and `steps` change `implied_vol`; `npv_at_iv` is a
> residual on the very lattice that was inverted; and a `/greeks` price fed back
> with the *same* engine and steps recovers the input vol to the solver accuracy.
> Defaults and cost: **500 steps**, the same parameter as on `/greeks`; about 15
> tree builds per solve — ≈12 ms at 500 steps, ≈45 ms at 1000, ≈0.2 s at
> 2000, ≈1.2 s at 5000. Error against a converged reference at the
> default: ≈0.01 vol-points for 1–5-year ATM/near-ATM options, ≈0.03 for
> short-dated OTM.
>
> **Lattice limits (clean 400s; the message names the remedy).** A binomial tree
> is only trustworthy while its per-step jump `σ·√(T/steps)` is small, and is
> not even defined outside an interval of vol. The solver works inside that
> window — from ≈`1.05·|r−q−b|·√(T/steps)` up to `0.25/√(T/steps)` — and
> refuses a price whose vol falls outside it instead of solving on a
> numerically meaningless region. At 500 steps the upper limit is ≈560%/√T:
> 250% at 5 years, 102% at 30. Raise `steps` to widen it (∝ √steps). An option
> priced exactly at its early-exercise value has no unique vol — anything up to
> the exercise threshold gives that price — and solves to the lattice minimum.

> **Time granularity**: `t` is quantized to whole calendar days (nearest day,
> floor of 1) and the expiry is rolled to the next business day if it lands on
> a holiday/weekend. Prices are therefore a step function of `t` at the
> one-day level, and a Friday `t=1/365` prices with three calendar days of
> time value. Intraday `t` precision below half a day is not representable.

#### Query Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| `s` | float > 0 | Yes | Spot price |
| `k` | float > 0 | Yes | Strike |
| `t` | 0 ≤ float ≤ 100 | Yes | Time to expiry in years (ACT/365F). Values < 1/365 are floored to 1 day |
| `r` | −1 ≤ float ≤ 5 | Yes | Continuously compounded risk-free rate |
| `q` | −1 ≤ float ≤ 5 | Yes | Continuously compounded dividend yield |
| `b` | float | No | Annualized continuously compounded stock borrow cost (decimal). Default: `0.0`. Range: [−0.5, 5.0]. |
| `price` | float ≥ 0 | Yes | Observed market price of the option. `0` returns `implied_vol = 0` (the boundary solution: no σ > 0 prices an option at zero). |
| `type` | `call` / `put` | Yes | Option type |
| `style` | `european` / `american` | Yes | Option style |
| `engine` | enum | No | `analytic`, `binomial_crr`, `binomial_jr`. Default: `analytic` for European, `binomial_crr` for American |
| `steps` | int (10–5000) | No | Lattice steps for the IV solve (and `npv_at_iv`) — the same parameter as on `/greeks`: the lattice actually built, 500 by default, so a `/greeks` price inverts back to the input vol. More steps widen the solvable vol window and shrink the lattice error, at roughly linear cost. Ignored for Europeans and rerouted Americans — see "How the American objective is priced" above. |
| `valuation_date` | ISO date | No | Defaults to today |
| `accuracy` | float | No | Brent solver accuracy. Default: `1e-4` |
| `max_iterations` | int | No | Max solver iterations. Default: `1000` |
| `calendar` | enum | No | `hong_kong`, `us_nyse`, `us_settlement`, `united_kingdom`, `null`. Default: `hong_kong` |
| `verify_reprice` | bool | No | If `false`, skip the check that the solved vol reprices to `price`. Default: `true` |
| `european_fallback` | bool | No | American style only. **Default `false`**, so an American `price` below its immediate-exercise value is rejected with `400` (the message names this option). With `true`, a price that is invalid for an American but valid for a *European* option — e.g. a stale settlement print — is solved as a European and the response is labelled `meta.fallback = european`. Ignored for `style=european`. Accepts `true`/`false`, `1`/`0`, `yes`/`no`. |

#### Response (XML)

```xml
<impliedvol>
  <meta>
    <service_version>3.6.0</service_version>
    <quantlib_version>1.42.1</quantlib_version>
    <engine>analytic</engine>
    <valuation_date>2026-04-22</valuation_date>
  </meta>
  <inputs>
    <s>100.0</s>
    <k>100.0</k>
    <t>0.5</t>
    <r>0.05</r>
    <q>0.02</q>
    <b>0.0</b>
    <price>6.31705</price>
    <type>call</type>
    <style>european</style>
  </inputs>
  <outputs>
    <implied_vol>0.199986</implied_vol>
    <npv_at_iv>6.316672</npv_at_iv>
    <vega_at_iv>0.275315</vega_at_iv>
  </outputs>
</impliedvol>
```

**`npv_at_iv`** is the re-priced NPV at the solved vol on the engine that was inverted — a true residual, so it sits within a fraction of the solver tolerance of `price` whenever the solve succeeded.

**`vega_at_iv`** is the option's vega at the solved vol, per 1 vol-point — the same unit as `/greeks` `vega`. It is the conditioning measure: the IV error is roughly `(price error) / vega_at_iv`, so below **0.01** one cent of price noise moves the IV by more than a whole vol-point and the number should not be trusted or calibrated. Exact for the closed form; for tree-priced Americans it is the lattice's own vega, which correctly reads `0` for an option sitting at its early-exercise value. `0` for a zero price; `null` / empty where it cannot be evaluated. In Excel:

```excel
=IF(VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/vega_at_iv"))<0.01,"ill-conditioned",VALUE(FILTERXML(WEBSERVICE(H2),"//outputs/implied_vol")))
```

**`meta.fallback`** appears only when `european_fallback=true` turned a would-be rejection into a European solve, with the value `european`. `meta.engine` still echoes the requested engine and `inputs.european_fallback` echoes the request, so a consumer can always tell which model produced the vol. The outputs are then exactly what `style=european` returns:

```json
{
  "impliedvol": {
    "meta": {
      "service_version": "3.6.0", "quantlib_version": "1.42.1", "engine": "binomial_crr",
      "valuation_date": "2026-10-12", "fallback": "european"
    },
    "inputs": {
      "s": 56.8, "k": 80.0, "t": 0.224657534246575, "r": 0.0328571, "q": 0.0, "b": 0.0,
      "price": 22.71, "type": "put", "style": "american", "european_fallback": true
    },
    "outputs": { "implied_vol": 0.358605852, "npv_at_iv": 22.709986303, "vega_at_iv": 0.019244288 }
  }
}
```

That is the HKEX settlement case: an 80-strike put with the stock at 56.80 cannot be worth 22.71 as an American (immediate exercise is worth 23.20), so the default is a 400; as a European it is a 35.9 % vol.

#### Error Cases

- If `price` is outside arbitrage bounds (e.g., below intrinsic value or above max possible), the endpoint returns `400 INVALID_INPUT` with field=`price`, naming the bound it violated and the inputs. The parenthesised `T` is the whole-day effective expiry the bound is computed at.

> **The bounds**: for Europeans `max(0, S·df_qb − K·df_r) ≤ price ≤ S·df_qb` (calls) and `max(0, K·df_r − S·df_qb) ≤ price ≤ K·df_r` (puts), with `df_r = e^{−rT}` and `df_qb = e^{−(q+b)T}`. Americans add the immediate-exercise right, so the lower bound tightens to the *larger* of intrinsic and the European floor, and the upper bound to the *larger* of `S` / `K` and the discounted ceiling (a negative rate or carry inflates the discounted leg). A target between intrinsic and the European floor (e.g. an ITM call with `q < r`) is unreachable and is rejected up front with the informative message rather than a solver failure.
>
> Supplying a non-zero `b` shifts the bounds through the effective carry `q + b`.
> An American `price` below immediate-exercise value that *is* valid for a European option is rejected with the same message plus the hint `european_fallback=true`; with that argument set it is solved as a European and labelled (see **Outputs**).
>
> **A `/greeks` price at the American floor**: a lattice-priced American whose early-exercise premium is zero is priced by `/greeks` at its floor minus the lattice's own discretisation error. `/impliedvol` accepts such a price — up to about `0.05·S/steps` below the floor — and returns the volatility at which the lattice reproduces it, or refuses with the no-arbitrage message if it cannot. The answer is then identified only loosely (a 10 % input returns 9.99 %); `vega_at_iv` near 0 is the signal.
- If the Brent solver fails to converge, returns `400 INVALID_INPUT`.
- If a tree-priced American's price implies a vol outside what the lattice can resolve at this `steps`, returns `400 INVALID_INPUT` naming the vol window and suggesting more steps (see "Lattice limits" above).
- A price exactly at an American's early-exercise value has no unique vol; the endpoint returns the lattice's minimum vol rather than an error.

---

### `GET /v1/pnl_attribution`

Decompose option PnL into delta, gamma, vega, theta, rho, vanna, volga, and residual.

> **Valuation dates**: `valuation_date_t_minus_1` and `valuation_date_t` must be given together or not at all (one without the other is a `400`). When both are omitted, both default to today and `meta.calendar_days` is 1. When given, `calendar_days` is the number of calendar days between them (minimum 1). Provide explicit dates for accurate theta PnL across multi-day holds.

#### Query Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| `s_t_minus_1` | float > 0 | Yes | Spot at t-1 |
| `s_t` | float > 0 | Yes | Spot at t |
| `k` | float > 0 | Yes | Strike |
| `t_t_minus_1` | 0 ≤ float ≤ 100 | Yes | Time to expiry at t-1 (floored to 1 day) |
| `t_t` | 0 ≤ float ≤ 100 | Yes | Time to expiry at t (floored to 1 day). Must not exceed `t_t_minus_1` |
| `r_t_minus_1` | −1 ≤ float ≤ 5 | Yes | Rate at t-1 |
| `r_t` | −1 ≤ float ≤ 5 | Yes | Rate at t |
| `q_t_minus_1` | −1 ≤ float ≤ 5 | Yes | Div yield at t-1 |
| `q_t` | −1 ≤ float ≤ 5 | Yes | Div yield at t |
| `b_t_minus_1` | float | No | Borrow cost at t−1 (decimal). Default: `0.0`. Range: [−0.5, 5.0]. |
| `b_t` | float | No | Borrow cost at t (decimal). Default: `0.0`. Range: [−0.5, 5.0]. |
| `v_t_minus_1` | float > 0 | Yes | Vol at t-1 |
| `v_t` | float > 0 | Yes | Vol at t |
| `type` | `call` / `put` | Yes | Option type |
| `style` | `european` / `american` | Yes | Option style |
| `engine` | enum | No | `analytic`, `binomial_crr`, `binomial_jr`. Default: `analytic` for European, `binomial_crr` for American |
| `steps` | int (10–5000) | No | Lattice steps requested. Default: 500 — the same parameter on every endpoint. Used for the first-order Greeks and theta of lattice-priced Americans; the cross-greeks do not depend on it. |
| `qty` | float | No | Accepted for API symmetry with `/v1/portfolio/greeks` and echoed in `inputs` when it is not 1; it **never scales** the outputs, which are per unit. Default: 1.0 |
| `method` | `backward` / `average` | No | Which Greeks value vega, rho, vanna and volga: yesterday's (`backward`) or the average of the two dates (`average`). Delta, gamma and theta always come from t−1. Default: `backward` |
| `cross_greeks` | bool | No | Include vanna/volga. Default: `false` |
| `valuation_date_t_minus_1` | ISO date | No | Defaults to today if both dates omitted |
| `valuation_date_t` | ISO date | No | Defaults to today if both dates omitted |
| `bump_spot_rel` | float | No | Accepted for backward compatibility and no longer used. Default: 0.01 |
| `bump_vol_abs` | float | No | Absolute vol bump for the American vega (per 1 vol point). Default: 0.005 (0.5 vol points) |
| `bump_rate_abs` | float | No | Absolute rate bump for the American rho (per 1 rate point). Default: 0.001 |
| `calendar` | enum | No | `hong_kong`, `us_nyse`, `us_settlement`, `united_kingdom`, `null`. Default: `hong_kong` |

#### Cross-Greeks (`cross_greeks=true`)

When `cross_greeks=true`, the PnL attribution adds two second-order terms that capture spot–vol interaction:

| Bucket | Definition | When it matters |
|--------|-----------|-----------------|
| `vanna_pnl` | Vanna × ΔS × Δvol_points, where `ΔS = S_t − S_{t−1}` in dollars | Large simultaneous spot and vol moves (e.g. a rally with vol crush) |
| `volga_pnl` | ½ × Volga × (Δvol_points)² | Large vol-of-vol moves |

**Computation**: For European options, and for Americans rerouted to the closed form, vanna (∂²V/∂S∂σ) and volga (∂²V/∂σ²) are the Black-Scholes closed form. For other Americans they come from QuantLib's finite-difference solver (800 × 400 grid), which has no lattice nodes: vanna is the change in the solver's delta across a ±0.5 vol-point bump, volga the second difference of its prices across ±1 vol-point. They do not depend on `steps` or on the bump parameters. `method=average` averages the cross-Greeks at t−1 and t; `method=backward` uses t−1 only.

> **Vol bump and low vol**: `bump_vol_abs` is capped at 50 % of the current vol so the down-bumped vol stays positive (a warning is logged when the cap engages). A request with `v` at or below `bump_vol_abs` is accepted.
>
> **Americans**: measured against a finite-difference reference at the default, vanna is within 0.12 % / 0.50 % (median / p90) and volga within 0.11 % / 0.59 % on puts, with tails of 9 % and 4 % where the true value is small; calls are tighter. A non-rerouted American costs about 75 ms per request with `cross_greeks=true` (the grid is solved five times at each of the two states), against about 11 ms without. Volga is least reliable where it changes sign, between d1 = 0 and d2 = 0 around the forward.

#### Response (XML)

```xml
<pnl_attribution>
  <meta>
    <service_version>3.6.0</service_version>
    <quantlib_version>1.42.1</quantlib_version>
    <valuation_date_t_minus_1>2026-04-19</valuation_date_t_minus_1>
    <valuation_date_t>2026-04-20</valuation_date_t>
    <method>backward</method>
    <calendar_days>1</calendar_days>
  </meta>
  <inputs>
    <s_t_minus_1>100.0</s_t_minus_1>
    <s_t>102.0</s_t>
    <k>105.0</k>
    <t_t_minus_1>0.25</t_t_minus_1>
    <t_t>0.2466</t_t>
    <r_t_minus_1>0.05</r_t_minus_1>
    <r_t>0.05</r_t>
    <q_t_minus_1>0.02</q_t_minus_1>
    <q_t>0.02</q_t>
    <b_t_minus_1>0.0</b_t_minus_1>
    <b_t>0.0</b_t>
    <v_t_minus_1>0.2</v_t_minus_1>
    <v_t>0.22</v_t>
    <type>call</type>
    <style>european</style>
    <cross_greeks>true</cross_greeks>
    <qty>10.0</qty>
  </inputs>
  <outputs>
    <price_t_minus_1>2.311703911</price_t_minus_1>
    <price_t>3.476348765</price_t>
    <actual_pnl>1.164644854</actual_pnl>
    <delta_pnl>0.714937703</delta_pnl>
    <gamma_pnl>0.074091605</gamma_pnl>
    <vega_pnl>0.373502887</vega_pnl>
    <theta_pnl>-0.022960779</theta_pnl>
    <rho_pnl>0.0</rho_pnl>
    <vanna_pnl>0.034281901</vanna_pnl>
    <volga_pnl>0.003101434</volga_pnl>
    <explained_pnl>1.176954751</explained_pnl>
    <residual_pnl>-0.012309897</residual_pnl>
  </outputs>
</pnl_attribution>
```

> **Per-unit outputs**: All PnL buckets (`delta_pnl`, `gamma_pnl`, `vega_pnl`, `theta_pnl`, `rho_pnl`, `vanna_pnl`, `volga_pnl`, `actual_pnl`, `explained_pnl`, `residual_pnl`) and both prices are **per unit**.  The `qty` parameter is accepted for API compatibility but is ignored in calculations.  Position-level scaling is the caller's responsibility. The example above carries `qty=10` to show the echo; the outputs are the same without it.
>
> **Same-day repricing**: When both valuation dates are omitted or identical, `calendar_days` is set to **1 minimum** (not 0).  This ensures `theta_pnl` reflects one full calendar day of decay even on a same-day repricing.

---

## Error Model

All errors return a consistent body:

**XML:**
```xml
<error>
  <code>INVALID_INPUT</code>
  <message>Volatility must be strictly positive; got -0.1.</message>
  <field>v</field>
</error>
```

| HTTP | Code | Meaning |
|------|------|---------|
| 400 | `INVALID_INPUT` | Business-rule validation failed (e.g. price out of arbitrage bounds) |
| 422 | `INVALID_INPUT` | Schema validation failed (Pydantic): a missing or out-of-range parameter. The body names the first failing field. |
| 422 | `UNSUPPORTED_COMBINATION` | e.g. `american` + `analytic` |
| 404 | `NOT_FOUND` | Endpoint not found |
| 405 | `METHOD_NOT_ALLOWED` | HTTP method not allowed |
| 500 | `PRICING_FAILURE` | Unexpected internal error |
| 503 | `PRICING_TIMEOUT` | A pricing task exceeded `DESKPRICER_TASK_TIMEOUT` (60 s by default) |

An optional parameter sent as an empty string (`&b=`) is treated as omitted, so a blank Excel cell does not fail the request; a required one still does.
