# Rental Business Analytics Weekly Analytics — Operations Runbook

## 1. Scope and operating model

Windows Task Scheduler triggers `ops/run_weekly.ps1` every Monday. The PowerShell script selects the project Python interpreter and calls `src.scheduler_runner`. The Python runner validates source-coverage metadata, invokes `src.pipeline`, and writes execution evidence. KPI and retention business logic remain inside the existing pipeline modules.

The scheduled task is configured for the current Windows user with an **Interactive** logon. The user must be logged on for the task to run. This avoids storing a Windows password in the project. A true unattended, logged-off service account deployment requires an explicit credential and security decision and is not silently configured here.

## 2. Source landing contract

Before each scheduled run, the upstream data-landing process must place these files in `data/`:

- `customers.txt`
- `rentals.txt`
- `payments.txt`

It must also update `ops/source_coverage.json` with the inclusive, verified source-coverage dates:

```json
{
  "rentals_complete_through": "YYYY-MM-DD",
  "payments_complete_through": "YYYY-MM-DD"
}
```

These dates must come from source-system delivery/closure metadata or an equivalent confirmed completeness signal. Do **not** derive them from the maximum transaction date in the files. The example file intentionally contains blank dates and must be completed before scheduling.

This project currently provides a scheduler and a coverage-metadata contract; it does not implement a live vendor/API/SFTP data landing connector. Until that upstream feed updates the files and coverage metadata automatically, the Monday process is scheduled but its input refresh remains an operational dependency.

## 3. One-time setup

From the project root in PowerShell:

1. Create a virtual environment if desired and install the project's existing `requirements.txt`.
2. Copy `ops/source_coverage.example.json` to `ops/source_coverage.json`.
3. Populate both dates using verified source-coverage evidence.
4. Run a manual operational test:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\run_weekly.ps1
```

5. Inspect `logs/weekly/latest_status.json` and the referenced stdout/stderr logs.
6. Register the Monday 08:00 local-time task:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\register_weekly_task.ps1 -RunAt "08:00"
```

To use a specific interpreter:

```powershell
.\ops\register_weekly_task.ps1 -PythonPath "C:\Path\To\Python311\python.exe" -RunAt "08:00"
```

The registration script uses the current user and an Interactive logon. Task Scheduler's `StartWhenAvailable` setting allows a missed run to start when the machine becomes available, provided the user is logged on.

## 4. Execution evidence

Each invocation writes three timestamped files under `logs/weekly/`:

- `*.stdout.log` — pipeline standard output, normally including the JSON run result.
- `*.stderr.log` — pipeline errors and diagnostic output.
- `*.status.json` — machine-readable status, exit code, duration, interpreter and log paths.

`latest_status.json` is atomically replaced with the most recent invocation status. Pipeline run artifacts remain under `outputs/runs/`; approved outputs remain under `outputs/published/`; unexpected pipeline failures are retained under `outputs/failures/` where the filesystem permits.

## 5. Exit codes and response

| Exit code | Status | Operator action |
|---:|---|---|
| 0 | `succeeded` | Confirm the run ID and publication path in `latest_status.json`. |
| 1 | `failed` | Inspect stderr, status JSON and `outputs/failures/`. Correct the cause before retrying. |
| 2 | `release_blocked` | Review the run's `qa_report.json`; do not manually publish. Resolve the critical QA failure and rerun. |
| 124 | `timed_out` | Inspect logs and process state. Confirm no job is still running before retrying. |

A repeated identical input may be reported as already processed by the pipeline. This is expected idempotent behaviour, not a new publication.

## 6. Manual operations

Run immediately:

```powershell
.\ops\run_weekly.ps1
```

Inspect the task:

```powershell
Get-ScheduledTask -TaskName "Rental-Business-Analytics-Weekly" | Get-ScheduledTaskInfo
```

Run the registered task now:

```powershell
Start-ScheduledTask -TaskName "Rental-Business-Analytics-Weekly"
```

Unregister it:

```powershell
Unregister-ScheduledTask -TaskName "Rental-Business-Analytics-Weekly" -Confirm:$false
```

## 7. Recovery checklist

1. Read `logs/weekly/latest_status.json`.
2. Open the referenced stdout and stderr logs.
3. If the pipeline started, inspect the matching `outputs/runs/<run_id>/qa_report.json` or `outputs/failures/` diagnostic package.
4. Verify all three source files are present and stable.
5. Verify coverage dates against source-system evidence.
6. Fix the source or configuration issue; do not edit published outputs manually.
7. Rerun through `ops/run_weekly.ps1` and confirm exit code 0 plus an integrity-valid publication.

Do not delete lock files while a run may be active. The pipeline's OS-level lock is released by the operating system when its process exits.

## 8. Retention and security

Logs, run packages and published outputs can contain business metrics and operational details. Keep them in an access-controlled project directory. Do not commit real customer-level data, credentials, coverage metadata from private systems, or generated operational logs to a public repository. Define a retention period and backup policy before using this beyond the take-home demonstration.

## 9. Current limitations

- The scheduler is Windows Task Scheduler-specific.
- The default task runs only while the configured user is logged on.
- The project does not yet connect to a live source landing service or automatically discover source watermarks.
- Failure evidence is written locally; email/Teams/SMS alert delivery is not configured.
- The live AI provider remains optional and is not required for scheduled deterministic reporting.
