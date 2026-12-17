[CmdletBinding()]
param(
    [string]$TaskName = "Rental-Business-Analytics-Weekly",
    [string]$RunAt = "08:00",
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$RunnerPath = Join-Path $PSScriptRoot "run_weekly.ps1"
$CoveragePath = Join-Path $PSScriptRoot "source_coverage.json"

if (-not (Test-Path $CoveragePath -PathType Leaf)) {
    throw "Missing ops/source_coverage.json. Create it from source_coverage.example.json and populate verified coverage dates before scheduling."
}

$ParsedTime = [datetime]::MinValue
if (-not [datetime]::TryParseExact($RunAt, "HH:mm", [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::None, [ref]$ParsedTime)) {
    throw "RunAt must use 24-hour HH:mm format, for example 08:00."
}

$PowerShellExe = (Get-Command powershell.exe -ErrorAction Stop).Source
$Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$RunnerPath`""
if (-not [string]::IsNullOrWhiteSpace($PythonPath)) {
    $Arguments += " -PythonPath `"$PythonPath`""
}
$Action = New-ScheduledTaskAction -Execute $PowerShellExe -Argument $Arguments -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At $ParsedTime
$Settings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries
$UserId = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
$Principal = New-ScheduledTaskPrincipal -UserId $UserId -LogonType Interactive -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Runs the Rental Business Analytics pipeline every Monday at $RunAt local time." `
    -Force | Out-Null

Write-Host "Registered task '$TaskName'."
Write-Host "Schedule: Every Monday at $RunAt local time."
Write-Host "Execution account: $UserId (runs only while that user is logged on)."
Write-Host "To inspect: Get-ScheduledTask -TaskName '$TaskName' | Get-ScheduledTaskInfo"
