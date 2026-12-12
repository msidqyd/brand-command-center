# Daily run on this Windows PC, started by Task Scheduler at 01:00 WIB.
# Runs the Dagster job "daily_run": scrape -> local files -> BigQuery bronze -> dbt silver + mart.
# Why locally: Tokopedia refuses GitHub's data-centre addresses (see README).
# A Chromium window opens for ~5 minutes; don't click in it.
# Runs are stored in DAGSTER_HOME, so they show up in the Dagster UI (scripts\dagster_ui.ps1).
# Logs: data\logs\daily_<time>.log (Dagster output) and .err (Dagster event log + errors).
# Exit code: 0 = Dagster run succeeded AND every page/step was OK; 1 = anything else.
$repo = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $env:USERPROFILE "venvs\bcc\Scripts"
$py = Join-Path $venv "python.exe"
$dagster = Join-Path $venv "dagster.exe"
$logDir = Join-Path $repo "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("daily_{0:yyyyMMdd_HHmm}.log" -f (Get-Date))

. (Join-Path $PSScriptRoot "dagster_env.ps1")      # sets DAGSTER_HOME (same as the UI uses)
$env:BCC_DBT_PARSE = "1"                           # re-read dbt models so edits are picked up
$env:PYTHONIOENCODING = "utf-8"
Set-Location $repo

$proc = Start-Process -FilePath $dagster `
    -ArgumentList @("job", "execute", "-m", "orchestration.definitions", "-d", "`"$repo`"", "-j", "daily_run") `
    -WorkingDirectory $repo -RedirectStandardOutput $log -RedirectStandardError "$log.err" `
    -NoNewWindow -Wait -PassThru
& $py -m orchestration.run_status *>> $log           # writes "pipeline_runs <date>: ok|partial|failed"
$scrapeOk = ($LASTEXITCODE -eq 0)
# Alerts again, outside Dagster: if the job failed, its alerts step never ran, and this is what
# tells you. Safe to repeat: an alert that was already sent is not sent twice.
& $py -m alerts.telegram --job-exit-code $proc.ExitCode 2>&1 | Out-File $log -Append -Encoding utf8
if ($proc.ExitCode -eq 0 -and $scrapeOk) { exit 0 } else { exit 1 }
