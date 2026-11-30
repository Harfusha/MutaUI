param(
    [Parameter(Mandatory = $true)]
    [string]$Executable,
    [Parameter(Mandatory = $true)]
    [string]$Label,
    [switch]$RequireProjectHooks
)

$ErrorActionPreference = "Stop"
$runnerArgs = @((Join-Path $PSScriptRoot "run_self_test.py"), $Executable)
if ($RequireProjectHooks) { $runnerArgs += "--require-project-hooks" }
& python @runnerArgs
if ($LASTEXITCODE -ne 0) {
    throw "$Label EXE self-test failed (exit code $LASTEXITCODE)"
}
