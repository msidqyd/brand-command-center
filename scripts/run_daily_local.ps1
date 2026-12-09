# Daily run on this Windows PC, started by Task Scheduler at 01:00 WIB.
# Why locally: Tokopedia refuses GitHub's data-centre addresses (see README).
# A Chromium window opens for ~5 minutes; don't click in it.
# Logs: data\logs\daily_<time>.log (readable log) and .err (raw console output, for crashes).
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $env:USERPROFILE "venvs\bcc\Scripts\python.exe"
$logDir = Join-Path $repo "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("daily_{0:yyyyMMdd_HHmm}.log" -f (Get-Date))
Set-Location $repo
$env:PYTHONWARNINGS = "ignore::FutureWarning"   # hide "Python 3.9 is old" notices from Google libraries
$proc = Start-Process -FilePath $py -ArgumentList @("scripts\run_daily.py", "--log-file", "`"$log`"") `
    -WorkingDirectory $repo -RedirectStandardError "$log.err" -NoNewWindow -Wait -PassThru
exit $proc.ExitCode
