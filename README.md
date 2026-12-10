# CBAM-Ready Emissions Passport
An open-source decision-support prototype for Indian MSME exporters under the EU CBAM regime.

## Running the app

```bash
pip install -r requirements.txt
uvicorn app.main:app --port 8000          # API + OpenAPI docs at http://localhost:8000/docs
cd web && npm install && npm run dev      # React UI at http://localhost:5173 (VITE_API_URL=http://localhost:8000)
```

## How to run tests

```bash
pip install -r requirements.txt
pytest -q --cov=app --cov-report=term-missing
```

The suite uses a temporary in-memory SQLite database (see `tests/conftest.py`), so it runs on a clean
checkout with one command. Layout:

```
tests/
    conftest.py                  # seeded temp DB, API client, benchmark workspace
    helpers.py                   # benchmark inputs (500 t product, 625 t installation, alpha 0.8)
    unit/test_engine.py          # check values, OF, process, unit errors, monotonicity
    unit/test_validation.py      # V1 units, V2 overlaps/gaps/window, V3 duplicates, waivers
    unit/test_gaps.py            # required inputs, Incomplete / Ready, audit rows
    unit/test_fallbacks.py       # explicit fallbacks, allowed = false, register uncertainty
    unit/test_status.py          # transitions, preconditions, automatic reset to Draft
    unit/test_register.py        # immutability, versioning, 2026.1 reproducible after 2026.2
    unit/test_monte_carlo.py     # seed 42, repeatability, wider band with fallbacks
    unit/test_insights.py        # breakdown, scenarios, tips, tornado, cost estimate
    integration/test_api_flow.py # Incomplete -> fallback -> Draft -> User-Confirmed, PDF, insights API
    unit/test_compliance_*.py    # ledger, 50 t thresholds, liability, penalty, budget, forecast, anomalies, deadlines
    integration/test_compliance_flow.py # buyer -> shipments -> check -> summary -> dismiss anomaly
```

The latest coverage report is saved in `reports/coverage.txt` (calculation, validation, gaps, review
and registry modules are all above 85 %).

## Priority 3: compliance monitor

The **Compliance monitor** page (`/compliance`) tracks shipments per EU buyer against the 50 t CBAM de minimis
threshold (with a "check before shipping" warning), the certificate liability each shipment creates on its pinned
passport version, an SEE target and carbon budget from monthly bills, a year-end forecast, bill anomalies,
deadlines with in-app notifications, and a penalty exposure simulator. Cost and penalty figures are labelled as
estimates. Load demo data with `python -m app.db.seed --demo` (workspace `WS-DEMO`).
See [`docs/PRIORITY3.md`](docs/PRIORITY3.md).

## Priority 2: carbon insights

The **Carbon insights** page adds an emissions breakdown chart, engine-calculated reduction tips, a scenario
simulator, a sensitivity tornado chart and a CBAM certificate cost estimator (labelled as an estimate).
See [`docs/PRIORITY2.md`](docs/PRIORITY2.md).

## Priority 1 features

See [`docs/PRIORITY1.md`](docs/PRIORITY1.md) for the emission-factor register, the oxidation-factor and
process-emission engine, validation checks, the data-gap register, fallbacks with widened uncertainty,
the review status workflow, the new API endpoints and the known limitations.

## Six-sector assessments

Open **Workflow → Sector assessments** at `/sectors` to calculate and save a draft for a supported product in iron and steel, aluminium, cement, fertilisers, electricity or hydrogen. Choose the actual product code, installation and dates. For manufactured goods, enter production in tonnes. Enter each product-attributed emissions total directly or calculate it from an activity quantity and an emission factor per unit. Record the evidence and factor source. Include PFCs or nitrous oxide in CO₂ equivalent where shown. Cement and fertiliser profiles include indirect emissions. For imported electricity, enter MWh and the applicable published default factor with its source.

The result includes contributions, total emissions, intensity and units. Attach supporting records through the document upload service. Reopen the saved assessment by number, print a report or save it as a PDF, and download its inputs, evidence references and result as JSON. The product list is a starter selection. Route-specific attribution, factor selection, verification and filing require separate work. Open **Supply chain risk map** or **Emissions passport** from the saved result, or look up the assessment by installation ID on either page. The map uses the recorded contributions, their emissions shares and evidence basis. Older records show an unspecified basis. The priority score is a review aid. A saved electricity assessment uses a default factor in tCO₂e/MWh.

Each saved assessment for the same installation, sector, CN code and reporting window is a numbered passport version. Revise the evidence to create a new draft while retaining the original inputs and review history. Passports support exporter, expert and verifier sign-off, printable PDF, a CSV evidence ledger and a JSON snapshot. Review roles are self-declared in this prototype. The steel-fastener workspace and its detailed factory map remain available on their original routes.

[European Commission sector guidance](https://taxation-customs.ec.europa.eu/carbon-border-adjustment-mechanism/cbam-sectors_en)
