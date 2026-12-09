# Fallback daily run on this Windows PC (use only if GitHub Actions cannot load Tokopedia).
# Same steps as .github/workflows/daily.yml. A Chromium window opens for a few minutes; don't click in it.
# Schedule with Task Scheduler at 01:00, action: powershell.exe -ExecutionPolicy Bypass -File <this file>
$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $env:USERPROFILE "venvs\bcc\Scripts\python.exe"
$logDir = Join-Path $repo "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("daily_{0:yyyyMMdd_HHmm}.log" -f (Get-Date))
Set-Location $repo
$failed = $false
foreach ($step in @("-m scraper.products", "-m scraper.search_rank", "-m scraper.reviews",
                    "scripts\gen_own_sales.py", "-m loader.bq_load")) {
    "=== python $step" | Out-File -Append -Encoding utf8 $log
    & $py $step.Split(" ") *>> $log
    if ($LASTEXITCODE -ne 0) { $failed = $true; "step failed: $step" | Out-File -Append -Encoding utf8 $log }
}
if ($failed) { exit 1 }
