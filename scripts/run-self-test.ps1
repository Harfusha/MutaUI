param(
    [Parameter(Mandatory = $true)]
    [string]$Executable,
    [Parameter(Mandatory = $true)]
    [string]$Label,
    [switch]$RequireProjectHooks
)

$ErrorActionPreference = "Stop"
$selfTestStartedAt = Get-Date
$runnerArgs = @((Join-Path $PSScriptRoot "run_self_test.py"), $Executable)
if ($RequireProjectHooks) { $runnerArgs += "--require-project-hooks" }
& python @runnerArgs
$selfTestExitCode = $LASTEXITCODE
if ($selfTestExitCode -ne 0) {
    if ($env:GITHUB_ACTIONS -eq "true" -and $env:RUNNER_ENVIRONMENT -eq "github-hosted" -and $env:RUNNER_OS -eq "Windows") {
        try {
            $executableName = [System.IO.Path]::GetFileName($Executable)
            $crashEvents = Get-WinEvent -FilterHashtable @{
                LogName = "Application"
                Id = 1000, 1001
                StartTime = $selfTestStartedAt
            } -MaxEvents 20 -ErrorAction Stop |
                Where-Object { $_.Message -like "*$executableName*" } |
                Select-Object -First 2
            foreach ($event in $crashEvents) {
                Write-Host "Windows Application event $($event.Id): $($event.Message)"
            }
        } catch {
            Write-Warning "Could not collect Windows crash events: $($_.Exception.Message)"
        }
    }
    throw "$Label EXE self-test failed (exit code $selfTestExitCode)"
}
