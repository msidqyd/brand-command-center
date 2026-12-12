# Run once: creates the Windows task "BrandCommandCenter Weekly" (Monday 08:00 on this PC's clock,
# which must be on WIB). It runs late if the PC was asleep. Remove it with:
#   Unregister-ScheduledTask -TaskName "BrandCommandCenter Weekly"
$script = Join-Path $PSScriptRoot "run_weekly_local.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "08:00"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName "BrandCommandCenter Weekly" -Action $action -Trigger $trigger -Settings $settings -Force
