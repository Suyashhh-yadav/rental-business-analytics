# Dashboard and Weekly Analytics Workflow

This directory contains the Streamlit reporting application and modular weekly KPI pipeline.

For the full project overview, architecture, setup steps, metric definitions, findings and limitations, see the repository-level [`README.md`](../README.md) and [`CASE_STUDY.md`](../CASE_STUDY.md).

## Quick start

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest -q
streamlit run app.py
```

## Weekly pipeline

Update `ops/source_coverage.json` only with verified source completeness dates, then run:

```powershell
python -m src.pipeline --rentals-complete-through YYYY-MM-DD --payments-complete-through YYYY-MM-DD
```

See [`docs/OPERATIONS_RUNBOOK.md`](docs/OPERATIONS_RUNBOOK.md) for scheduling, monitoring and recovery guidance.
