# Priority 3: CBAM compliance monitor

New page **Compliance monitor** (`/compliance` in the React app, in the sidebar after Carbon insights and linked
from the Passport page), router `app/api/compliance_router.py` and module `app/modules/compliance/`. Every number
comes from deterministic code: the Priority 1 engine (`compute_emissions`), the Priority 2 cost estimator
(`estimate_cost`) and the seeded Monte Carlo (`simulate_engine`, `numpy.random.default_rng`, seed 42). No language
model is involved; alert texts are fixed templates. Cost and penalty outputs carry `label: "ESTIMATE"` in the API
and an ESTIMATE badge in the UI. Every create / update / delete / dismiss writes an `audit_log` row. Existing
passport results are unchanged (benchmark SEE 2.28507552 with OF = 1.0).

| Feature | Code | What it does |
|---|---|---|
| Shipment ledger | `ledger.py` | EU buyers (`EuCustomer`: name, country, EORI, authorised declarant + date, other known CBAM imports per year) and shipments (`Shipment`: buyer, CN code, ship date, tonnes, invoice ref, planned/shipped). A shipment is pinned to the passport version current when it is recorded (version id + input hash). Tonnes must be > 0; an invoice ref may be used once per workspace (HTTP 409 otherwise). Running totals per buyer per calendar year. |
| 50 t threshold alerts | `thresholds.py` | Buyer total (known) = your shipped tonnes + the buyer's other known imports. Levels: info ≥ 70 %, warning ≥ 90 %, critical ≥ 100 %. *Exceeded* means strictly above 50 t. Critical alert when a buyer is above 50 t and is not an authorised declarant (or was authorised only after crossing). A warning when planned shipments would take an unauthorised buyer above 50 t. "Check planned shipment" counts shipped + planned tonnes and returns the template *"This shipment takes &lt;buyer&gt; to X t in &lt;year&gt;; all its &lt;year&gt; CBAM imports become liable and it must be an authorised declarant first."* |
| Liability tracker | `liability.py` | Per shipment, through `estimate_cost` with the SEE and P5/P95 stored on the **pinned** passport version: certificates = tonnes × max(0, SEE − benchmark × CBAM factor × CSCF); cost = certificates × price − carbon price paid × tonnes, at the price of the quarter of import. Totals per buyer, per quarter and per year with the P5–P95 range. A version with no calculation: tonnes still count for the threshold, liability is unknown and the warning "no SEE – liability unknown" is raised. A Draft version: liability is computed and the passport status is shown next to it. |
| Penalty simulator | `penalty.py` | Inputs: % of certificates not surrendered, authorised or not, optional price and inflation index. **Authorised declarant:** penalty = €100 × index × tCO2e not covered (certificates due × % not surrendered); paying it does not remove the obligation, so the certificates still owed and their cost are shown too. **Import without authorisation** (Art. 26(2a) of Reg. 2023/956 as amended by Reg. 2025/2083): penalty = €300–500 × index × ALL embedded tCO2e of that year's imports, whatever share was surrendered (the slider is not used). Paying it exempts the importer from the declaration and certificate surrender for those imports, so no "certificates still owed" are returned (`exempt_from_surrender: true`, still-owed fields `null`) and the UI shows a note instead. Verify against EUR-Lex. |
| SEE target / carbon budget | `budget.py` | Bills (documents with a billing period) are split across calendar months by days. Each month is run through the engine with its own electricity and fuel quantities. See "Monthly SEE" below. Alerts when the latest complete month's SEE is above the target, or the projected annual tCO2 is above the budget. |
| Year-end forecast | `forecast.py` | tCO2, shipped tonnes and CBAM cost. Run-rate (year-to-date / months × 12) always; linear least-squares trend from 4 months on (then the central figure). States the method and the number of months used. Band: see below. |
| Bill anomalies | `anomalies.py` | Per energy stream (electricity, each fuel), per bill period: quantity per day and, where monthly production entries cover the period, per tonne of product. Flag if the robust z-score 0.6745 × (x − median) / MAD > 3.5, or the change against the previous period > ±40 %. The change test is skipped when the previous period is itself a z-score outlier, so the month after a spike is not flagged for returning to normal. Fewer than 4 periods → "not enough history". Flags show value, median, z and % change, and can be dismissed with a reason and a name (audit-logged). The bill data is never changed. |
| Deadlines and notifications | `deadlines.py` | Authorisation needed (date of the first planned shipment that would cross 50 t, or overdue since the crossing date), declaration + surrender for year N on 30 Sep N+1, certificate sales from 1 Feb 2027, Q4 2026 price publication (approximate, verify). Open alerts and deadlines within 60 days are stored as notifications once per key (idempotent, no scheduler), with read/unread. Optional e-mail via SMTP settings, disabled by default. |

### Monthly SEE

SEE needs monthly product and precursor tonnes, which bills do not give.

- With a **monthly production entry** (`PUT /compliance/production`: product t, wire-rod t, optional installation
  t) the month's SEE is an engine result ("engine – monthly production data"). Without installation tonnes the
  passport's allocation share α is kept. Other precursors are scaled with the product tonnes.
- Without one, the product and precursor tonnes of the reporting period are pro-rated by days and the SEE is
  labelled **"estimated – no monthly production data"** (hollow points in the chart). The month's tCO2 is split
  into energy (from the bills) and precursors (pro-rated) in the API.
- If a stream the passport uses has no bill, or only partly covers the month, the month is **incomplete**: the
  missing streams are listed (e.g. `fuel:furnace_oil (no bill)`, `electricity (20/31 days)`) and no tCO2 or SEE
  is shown. Nothing is pro-rated silently.
- Only the forecast fills the uncovered days with the passport's quantities pro-rated by days, and lists those
  months in `pro_rated_months`.

### Forecast band

- "SEE uncertainty only": the central figure × P5/SEE and × P95/SEE from the seeded Monte Carlo of the current
  passport inputs.
- With 4 or more months, the linear fit's residual spread is added: ± 1.645 × s × √(remaining months), and the
  band text says so.
- Shipped tonnes have no SEE band (residual spread only, when linear). The cost forecast = cost of shipped
  shipments to date (pinned versions) + remaining forecast tonnes × current cost per tonne at the latest published
  price.

## API (prefix `/api/v1/compliance`)

- Customers: `GET /customers?workspace_id=`, `POST /customers`, `PATCH /customers/{id}`,
  `PUT /customers/{id}/other-imports`, `DELETE /customers/{id}`
- Shipments: `GET /shipments?workspace_id=&year=&customer_id=`, `GET /shipments/totals`, `POST /shipments`
  (returns the shipment and its threshold check), `PATCH /shipments/{id}`, `DELETE /shipments/{id}`,
  `POST /shipments/check`
- `GET /summary?workspace_id=&year=` – alerts, thresholds, liability, budget, forecast, anomalies, deadlines
- `GET /thresholds`, `GET /liability`, `GET /forecast`
- `GET|PUT /settings` (target SEE, budget, benchmark, CSCF, carbon price paid per year),
  `GET|PUT|DELETE /production` (monthly production entries)
- `POST /penalty-estimate` – `certificates_due`, or `workspace_id` + `year` to use the year's liability
- `GET /anomalies`, `POST /anomalies/{id}/dismiss`
- `GET /deadlines`, `GET /notifications`, `POST /notifications/{id}/read`

`summary`, `deadlines` and `notifications` accept `today=YYYY-MM-DD` for reproducible demos and tests.

## Config constants (`app/config.py`)

| Constant | Value | Source |
|---|---|---|
| `CBAM_DE_MINIMIS_T` | 50 t per importer per calendar year, all CBAM goods except electricity and hydrogen (`CBAM_DE_MINIMIS_EXCLUDED_CN` = 2716, 2804 10) | Reg. (EU) 2025/2083 amending Reg. (EU) 2023/956 (Art. 2a) |
| `THRESHOLD_INFO / WARNING / CRITICAL` | 0.70 / 0.90 / 1.00 | project choice |
| `PENALTY_AUTHORISED_EUR_PER_T` | €100 per tCO2e, × `PENALTY_INFLATION_INDEX` (default 1.0) | Reg. 2023/956 Art. 26(1) → Directive 2003/87/EC Art. 16(3) |
| `PENALTY_UNAUTHORISED_MIN/MAX_EUR_PER_T` | €300 / €500 per tCO2e on all embedded emissions of the year's imports; paying it exempts from declaration and surrender | Art. 26(2a) as amended – **verify against EUR-Lex** |
| `DECLARATION_DUE_MONTH/DAY` | 30 September of year N+1 (first: 30 Sep 2027) | Reg. 2025/2083 |
| `CERTIFICATE_SALES_START` | 2027-02-01 | Reg. 2025/2083 |
| `PRICE_PUBLICATION_DAYS_AFTER_QUARTER` | 7 days (approximate – **verify**) | Commission price page |
| `ANOMALY_Z_THRESHOLD / ANOMALY_PCT_CHANGE / ANOMALY_MIN_PERIODS` | 3.5 / 0.40 / 4 | project choice |
| `FORECAST_LINEAR_MIN_MONTHS` | 4 | project choice |
| `DEADLINE_NOTIFY_DAYS` | 60 | project choice |
| `SMTP_ENABLED`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `NOTIFY_EMAIL_TO` | disabled | env / `.env` |

Certificate prices (Q1 €75.36, Q2 €75.28, Q3 €82.32 for 2026) and the CBAM factor table are reused from
`app/modules/insights/cost.py` (Priority 2). A quarter without a published price uses the latest known price and is
flagged "price not yet published".

## Limitations

- **The exporter sees only its own shipments.** "Buyer total (known)" = your shipments + the other imports the
  buyer has told you about. The real total may be higher; the importer is responsible for the threshold.
- The timing of the buyer's other imports is unknown; for the crossing date they are counted from 1 January.
- Penalty figures are estimates. The unauthorised-import range (€300–500), its base (all embedded emissions of the
  year's imports) and the exemption from declaration and surrender must be checked against EUR-Lex Art. 26(2a);
  the inflation index and the Member State's rules also apply.
- The forecast is a simple trend (run-rate or straight line) with no seasonality.
- The cost forecast uses the latest published price for future quarters.
- Adding or changing bills changes the passport input hash, so a new Draft version is created; shipments recorded
  before it is calculated have no SEE until you re-run the calculation (they keep counting for the threshold).
- Anomaly per-tonne checks need monthly production entries for every month a bill touches.
- Notifications are computed on request (opening the page or calling the API); there is no background scheduler.

## How to demo it

```bash
python -m app.db.seed --demo            # or SEED_DEMO=1 when the API starts; creates workspace WS-DEMO
uvicorn app.main:app --port 8000
cd web && npm run dev                    # open http://localhost:5173/compliance, workspace id WS-DEMO, year 2026
```

The demo set (idempotent, off by default) holds the benchmark passport (calculated), 12 months of electricity and
furnace-oil bills (Dec 2025 – Nov 2026) with one electricity spike in August 2026, monthly production for 2026, a
target SEE of 2.2 tCO2/t and a 1,100 tCO2 budget, and three buyers:

| Buyer | 2026 shipped | Authorised | Level |
|---|---|---|---|
| Rhein Fasteners GmbH (demo) | 35 t | yes | info |
| Lyon Visserie SAS (demo) | 46 t | yes | warning |
| Po Valley Bulloni S.r.l. (demo) | 52 t | no | critical + "not authorised" |

Suggested walk-through: alert banner → progress bars → "Check before shipping" 6 t for Lyon (crosses 50 t) →
liability by quarter (Q4 flagged "price not yet published") → SEE chart above the 2.2 target with the August
spike → forecast (linear, 11 months) → dismiss the August anomaly with a reason → deadlines → penalty slider and
the authorised switch.
