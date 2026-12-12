# Shared Dagster settings for run_daily_local.ps1 and dagster_ui.ps1 (dot-source this file).
# DAGSTER_HOME holds Dagster's run history (a small SQLite database). It sits outside the repo
# and outside OneDrive, because cloud sync and SQLite files don't mix well.
$env:DAGSTER_HOME = Join-Path $env:USERPROFILE "dagster_home\bcc"
New-Item -ItemType Directory -Force $env:DAGSTER_HOME | Out-Null
$cfg = Join-Path $env:DAGSTER_HOME "dagster.yaml"
if (-not (Test-Path $cfg)) {
    $yaml = @"
# Created by scripts/dagster_env.ps1. Shows the scrapers' and loader's log lines in the Dagster UI.
python_logs:
  python_log_level: INFO
  managed_python_loggers: [run_daily, scraper, loader, gen_own_sales, repair, validate, ai_client, alerts]
telemetry:
  enabled: false
"@
    [IO.File]::WriteAllText($cfg, $yaml)   # UTF-8 without BOM
}
