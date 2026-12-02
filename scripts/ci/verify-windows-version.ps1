param(
    [Parameter(Mandatory = $true)]
    [string]$Executable,
    [Parameter(Mandatory = $true)]
    [string]$ExpectedVersion,
    [switch]$RequireCli
)

$ErrorActionPreference = 'Stop'
$file = Get-Item -LiteralPath $Executable -ErrorAction Stop
if ($file.PSIsContainer) { throw "Expected an installed executable file: $Executable" }
# Read the actual installed PE resource; older windowed builds have no CLI stdout.
$info = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($file.FullName)
$metadata = [ordered]@{
    FileVersion = $info.FileVersion
    ProductVersion = $info.ProductVersion
    FileMajorPart = $info.FileMajorPart
    FileMinorPart = $info.FileMinorPart
    FileBuildPart = $info.FileBuildPart
    FilePrivatePart = $info.FilePrivatePart
    ProductMajorPart = $info.ProductMajorPart
    ProductMinorPart = $info.ProductMinorPart
    ProductBuildPart = $info.ProductBuildPart
    ProductPrivatePart = $info.ProductPrivatePart
}
$validatorArgs = @(
    (Join-Path $PSScriptRoot 'verify_windows_version.py'),
    '--expected-version', $ExpectedVersion
)
if ($RequireCli) { $validatorArgs += @('--candidate-executable', $file.FullName) }
$metadata | ConvertTo-Json -Compress | & python @validatorArgs
if ($LASTEXITCODE -ne 0) { throw "Installed executable version verification failed: $Executable" }
