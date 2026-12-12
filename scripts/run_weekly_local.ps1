# Weekly run, Monday 08:00 WIB (Task Scheduler): review themes (Gemini), then the summary (Telegram).
# The summary is still sent if the AI step fails (it then uses the last themes).
# Log: data\logs\weekly_<time>.log. Exit code 0 = both steps worked.
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $env:USERPROFILE "venvs\bcc\Scripts\python.exe"
$logDir = Join-Path $repo "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("weekly_{0:yyyyMMdd_HHmm}.log" -f (Get-Date))
$env:PYTHONIOENCODING = "utf-8"
Set-Location $repo

& $py -m ai.review_themes 2>&1 | Out-File $log -Append -Encoding utf8
$themesOk = ($LASTEXITCODE -eq 0)
& $py -m alerts.weekly_summary 2>&1 | Out-File $log -Append -Encoding utf8
$summaryOk = ($LASTEXITCODE -eq 0)
if ($themesOk -and $summaryOk) { exit 0 } else { exit 1 }
