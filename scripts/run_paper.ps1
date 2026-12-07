# Keeps the paper trader alive on the owner's PC: if `ctrader paper run` ever exits (crash,
# network error), wait 30 seconds and start it again. Output is appended to logs\paper_task.log.
# Started by the scheduled task from install_paper_task.ps1, or run by hand in PowerShell.
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
while ($true) {
    "[{0}] starting paper trader" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss") |
        Add-Content "$root\logs\paper_task.log"
    # Out-File -Encoding utf8: plain `*>>` writes UTF-16 in Windows PowerShell, which garbles the log
    & "$root\.venv\Scripts\ctrader.exe" paper run 2>&1 | Out-File -Append -Encoding utf8 "$root\logs\paper_task.log"
    "[{0}] exited with code {1}; restarting in 30 s" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $LASTEXITCODE |
        Add-Content "$root\logs\paper_task.log"
    Start-Sleep -Seconds 30
}
