# Rental Business Analytics

**An end-to-end analytical project covering data quality, customer and payment behaviour, collections performance, demand forecasting, KPI reporting and a locally scheduled analytics workflow.**

> **Dataset disclosure:** This project uses a synthetic dataset representing a fictional furniture-rental business. The records are not real customer or company operating data. The case study is presented as an independent analytical project.

## Project at a glance

The project starts with three relational source files and develops them into exploratory analysis, business findings, a Streamlit dashboard and a repeatable weekly KPI pipeline.

| Source | Grain | Rows |
|---|---|---:|
| Customers | One row per customer | 500 |
| Rentals | One row per rental | 660 |
| Payments | One row per payment attempt | 2,155 |

### What the analysis found

- **Data quality:** no exact duplicate rows, duplicate primary keys or orphan relationships were found in the supplied snapshot. All 237 missing rental end dates belonged to rentals marked active and were retained rather than imputed.
- **Collections:** successful payment collections totalled **₹1,989,273**. Collections moved from a June peak of ₹275,840 to ₹182,129 in October (**−34.0%**). January and November are partial months; collections are not accounting revenue recognition.
- **Payment failures:** 228 failed attempts represented ₹223,172 in gross failed-payment value. The 31–90-day platform-tenure segment contributed ₹119,976 (**53.76%**) and had a 12.89% transaction failure rate. Gross failed value is not confirmed permanent loss.
- **Rental closure:** 332 payment records occurred after recorded rental end dates across 168 rentals. Of these, 293 were successful and totalled ₹297,807. This is a billing-reconciliation exception, not proof of overcollection.
- **Retention:** Organic acquisition had the strongest Month 3 payment activity (61.8%); Pune had the strongest city result (67.2%); first-rental Study Table cohorts had the lowest Month 3 rate (38.2%). These are descriptive differences, not causal effects.
- **Forecasting:** a four-week moving average was the best of the tested baselines on the four-week holdout (MAE 6.99 rentals; WAPE 49.91%). Error is high, so the forecast is a rough planning baseline only.

See [`CASE_STUDY.md`](CASE_STUDY.md) for the business questions, interpretation, recommendations and limitations.

For step-by-step instructions to create the public GitHub repository, see [`PUBLISHING_STEPS.md`](PUBLISHING_STEPS.md).

## Repository structure

```text
Rental_Business_Analytics/
├── Data/                                  # Input files used by the notebooks
├── NoteBooks/
│   ├── 01_data_profiling.ipynb
│   ├── 02_business_analysis.ipynb
│   ├── 03_demand_forecast.ipynb
│   └── 04_kpi_dashboard.ipynb
├── Dashboard_Automation_Workflow/
│   ├── app.py                             # Streamlit weekly overview
│   ├── pages/                              # Retention analysis page
│   ├── data/                               # Dashboard/pipeline input snapshot
│   ├── data_test_snapshot/                 # Isolated test fixtures
│   ├── src/
│   │   ├── data_loader.py
│   │   ├── kpi_calculations.py
│   │   ├── retention_calculations.py
│   │   ├── quality_checks.py
│   │   ├── pipeline.py
│   │   ├── ai_commentary.py
│   │   ├── publisher.py
│   │   └── scheduler_runner.py
│   ├── tests/
│   ├── ops/                                # PowerShell scheduling scripts
│   └── docs/OPERATIONS_RUNBOOK.md
├── docs/
│   ├── architecture.svg
│   ├── architecture.mmd
│   ├── METRIC_DEFINITIONS.md
│   └── figures/
└── CASE_STUDY.md
```

`Data/` is the notebook input location. `Dashboard_Automation_Workflow/data/` is a matching operational copy used by the dashboard and weekly pipeline. `data_test_snapshot/` contains isolated fixtures used by tests.

## Analytical workflow

1. **Profile the sources:** inspect schemas, types, missingness, key uniqueness, referential integrity, amount consistency and date chronology.
2. **Build the business view:** calculate successful collections, new-versus-existing signup-month proxy, city/category movement, cohort payment activity, payment failures and post-end payment exceptions.
3. **Test a forecast baseline:** model weekly distinct rental starts, hold out the last four complete weeks and compare candidate baselines.
4. **Define governed KPIs:** set grain, definition, numerator/denominator, date boundary and ownership for weekly business review metrics.
5. **Operationalise calculations:** use deterministic Python modules, severity-based QA, a release gate, run manifests, hashes and atomic publication.
6. **Visualise and review:** use the Streamlit dashboard for weekly performance and retention exploration.

## Architecture

![Rental Business Analytics architecture](docs/architecture.svg)

The dashboard and scheduled pipeline are deliberately shown as separate paths. The Streamlit dashboard currently reads the local source files directly; it is **not** connected to the latest QA-approved pipeline publication.

## Technology

- **Analysis:** Python, Pandas, NumPy, Jupyter
- **Visualisation:** Streamlit, Plotly, Matplotlib, Seaborn
- **Forecasting:** scikit-learn and statsmodels baselines
- **Engineering:** modular Python pipeline, JSON manifests, SHA-256 integrity checks, atomic publication
- **Quality:** Pytest, source validation, business-rule checks and release gating
- **Scheduling:** Windows Task Scheduler and PowerShell

## Setup

Use Python 3.11 or later. From the repository root:

### 1. Create an environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

### 2. Install dashboard and pipeline dependencies

```powershell
pip install -r Dashboard_Automation_Workflow/requirements.txt
pip install -r requirements-dev.txt
```

### 3. Install notebook dependencies

```powershell
pip install -r requirements-notebooks.txt
```

## Run the notebooks

From the repository root:

```powershell
jupyter lab NoteBooks
```

Open and run the notebooks in sequence:

1. `01_data_profiling.ipynb`
2. `02_business_analysis.ipynb`
3. `03_demand_forecast.ipynb`
4. `04_kpi_dashboard.ipynb`

The notebooks read from `../Data/` relative to the `NoteBooks/` directory. The profiling notebook's source-date audit reads the sample coverage metadata at `Dashboard_Automation_Workflow/ops/source_coverage.json` and writes local audit files into `NoteBooks/date_audit_output/`.

## Run the Streamlit dashboard

```powershell
cd Dashboard_Automation_Workflow
streamlit run app.py
```

The app provides a weekly performance overview and a separate customer-retention analysis page.

## Run the automated tests

From the dashboard/pipeline directory:

```powershell
cd Dashboard_Automation_Workflow
python -m pytest -q
```

**Verification against this public project package:** 68 tests passed in the supplied test suite during packaging.

## Run the weekly pipeline manually

From `Dashboard_Automation_Workflow/`:

```powershell
python -m src.pipeline `
  --rentals-complete-through 2026-11-15 `
  --payments-complete-through 2026-11-15
```

The dates above are the declared coverage watermark for this synthetic snapshot. For any refreshed source data, use independently verified completeness dates; do not infer completeness from the maximum transaction date.

The pipeline creates run-specific artifacts under `outputs/runs/` and approved outputs under `outputs/published/`. These generated folders are excluded from the public repository.

## Current operating boundaries

This is a **locally tested and scheduled workflow**, not a cloud production deployment.

- Source-file landing and coverage-metadata updates are manual; no live API, SFTP or vendor landing connector is included.
- The Streamlit dashboard reads source files directly and is not yet integrated with the pipeline's latest approved publication.
- The AI commentary interface is guarded and receives validated aggregate metrics; no live external AI provider is configured in this project package.
- The weekly Windows Task Scheduler setup runs under the current interactive user session; it is not an unattended service.
- Email, Teams or other notification delivery is not configured.
- Forecast error is high and the tested model should be treated as a rough baseline, not a reliable operational forecast.

## Metric governance

Definitions and interpretation boundaries are documented in [`docs/METRIC_DEFINITIONS.md`](docs/METRIC_DEFINITIONS.md). In particular:

- Successful collections are successful payment amounts grouped by `payment_date`; they are not accounting revenue.
- Retention is at least one successful payment in the target calendar month; it is not continuous rental or permanent churn.
- Failed-payment value is gross attempted value; it is not verified recoverable revenue.
- Payments after recorded rental end dates require reconciliation; they do not alone prove overcollection.
- Forecasts are assessed on a holdout window and presented with their measured error.

## Reproducibility and responsible use

This repository includes synthetic input data and independently produced analytical code, notebooks and dashboard components. The synthetic records are included to make the analysis reproducible. Do not substitute real customer or company data without appropriate permission, access controls and data-handling review.

The findings describe the supplied synthetic snapshot only. They should not be generalised to a real rental business without validating comparable source definitions, coverage and operating context.
