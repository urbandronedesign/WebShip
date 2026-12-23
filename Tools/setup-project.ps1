<#
.SYNOPSIS
  The "Set up project for Quest..." button's run (webship\projectsetup.py): waits for the project's editor to close,
  adds what the Quest app and the Unreal web build need, compiles, opens the editor again.

.DESCRIPTION
  The project is put back as it was when a step fails, and the editor opens again either way: it shows the result.
.EXAMPLE
  .\setup-project.ps1 -Project D:\Projects\MyScene\MyScene.uproject
#>
param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [string] $EngineDir,                                         # default: machine.json engine_dir
    [int] $WaitMinutes = 10,                                     # for the editor to close
    [switch] $NoOpen                                             # don't open the editor at the end (tests)
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "install\machine.ps1")
$uproject = (Resolve-Path -LiteralPath $Project).ProviderPath
$dir = Split-Path $uproject
$leaf = Split-Path -Leaf $uproject
if (-not $EngineDir) { $EngineDir = (Get-WebShipMachine).engine_dir }

Write-Host "WebShip is setting up $leaf. Leave this window open: Unreal opens again when it is done." -ForegroundColor Cyan
$end = (Get-Date).AddMinutes($WaitMinutes)
while (Get-CimInstance Win32_Process -Filter "Name like 'UnrealEditor%'" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($leaf) }) {
    if ((Get-Date) -gt $end) {
        Write-Host "WEBSHIP_SETUP_PROJECT FAIL Unreal did not close, so nothing was changed. Close it, then try again." -ForegroundColor Red
        exit 1
    }
    Start-Sleep -Seconds 1
}
$script = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\projectsetup.py"
$ErrorActionPreference = "Continue"                              # a native stderr line is not an error in PS 5.1
& (Get-EnginePython $EngineDir) -I -B $script $uproject --engine $EngineDir
$code = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if (-not $NoOpen) {
    $map = $null
    try { $map = (Get-Content -LiteralPath (Join-Path $dir "WebShip\setup.json") -Raw -Encoding UTF8 | ConvertFrom-Json).map } catch { }
    Write-Host "Opening Unreal again ..."
    $a = @("`"$uproject`"") + $(if ($map) { @($map) } else { @() }) + @("-DisablePlugins=Fab")
    Start-Process -FilePath (Join-Path $EngineDir "Binaries\Win64\UnrealEditor.exe") -ArgumentList $a | Out-Null
}
exit $code
