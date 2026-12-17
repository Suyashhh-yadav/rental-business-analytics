[CmdletBinding()]
param(
    [string]$PythonPath = "",
    [string]$CoverageFile = "ops/source_coverage.json",
    [string]$SourceDir = "data",
    [string]$OutputDir = "outputs",
    [string]$LogDir = "logs/weekly",
    [int]$TimeoutSeconds = 7200
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

if ([string]::IsNullOrWhiteSpace($PythonPath)) {
    $VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $PythonPath = $VenvPython
    } else {
        $PythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
        if ($null -eq $PythonCommand) {
            throw "Python was not found. Install Python 3.11+ or create .venv in the project root."
        }
        $PythonPath = $PythonCommand.Source
    }
}

if (-not (Test-Path $PythonPath -PathType Leaf)) {
    throw "Python executable not found: $PythonPath"
}

$CoveragePath = if ([IO.Path]::IsPathRooted($CoverageFile)) { $CoverageFile } else { Join-Path $ProjectRoot $CoverageFile }
if (-not (Test-Path $CoveragePath -PathType Leaf)) {
    throw "Coverage metadata not found: $CoveragePath. Copy ops/source_coverage.example.json to ops/source_coverage.json and populate verified dates."
}

Push-Location $ProjectRoot
try {
    & $PythonPath -m src.scheduler_runner `
        --project-root $ProjectRoot `
        --coverage-file $CoveragePath `
        --source-dir $SourceDir `
        --output-dir $OutputDir `
        --log-dir $LogDir `
        --timeout-seconds $TimeoutSeconds
    $RunnerExitCode = $LASTEXITCODE
    if ($null -eq $RunnerExitCode) { $RunnerExitCode = 1 }
    exit [int]$RunnerExitCode
}
finally {
    Pop-Location
}
