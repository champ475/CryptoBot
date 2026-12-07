# Registers a Windows scheduled task that starts the paper trader at logon and restarts it if it
# stops. Run ONCE from an elevated-free PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\install_paper_task.ps1
# Remove it later with:  Unregister-ScheduledTask -TaskName CtraderPaper -Confirm:$false
$taskName = "CtraderPaper"
$script = Join-Path $PSScriptRoot "run_paper.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$ErrorActionPreference = "Stop"
$user = "$env:USERDOMAIN\$env:USERNAME"
# A logon trigger for *your* account (an all-users trigger needs admin rights).
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal `
    -Description "ctrader paper trading daemon" -Force | Out-Null
Write-Host "Task '$taskName' registered. It starts at your next logon; start it now with: Start-ScheduledTask -TaskName $taskName"
Write-Host "Also set Windows to never sleep while plugged in: powercfg /change standby-timeout-ac 0"
