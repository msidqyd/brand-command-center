# Opens the Dagster web UI (http://127.0.0.1:3000) with the same run history as the daily job.
# Leave this window open while you use the UI; close it (Ctrl+C) when done. Nothing is scheduled
# from here: the daily run is started by Windows Task Scheduler, not by Dagster.
$repo = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "dagster_env.ps1")
Set-Location $repo
& (Join-Path $env:USERPROFILE "venvs\bcc\Scripts\dagster.exe") dev -m orchestration.definitions -d $repo
