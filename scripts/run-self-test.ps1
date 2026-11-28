param(
    [Parameter(Mandatory = $true)]
    [string]$Executable,
    [Parameter(Mandatory = $true)]
    [string]$Label
)

$ErrorActionPreference = "Stop"
& python (Join-Path $PSScriptRoot "run_self_test.py") $Executable
if ($LASTEXITCODE -ne 0) {
    throw "$Label EXE self-test failed (exit code $LASTEXITCODE)"
}
