<#
.SYNOPSIS
  Twinmotion project (.tm) or SketchUp model (.skp) -> new WebShip project with the scene imported (see tm_intake.py).

.EXAMPLE
  .\tm-intake.ps1 -Tm D:\Scenes\MyScene.tm
  .\tm-intake.ps1                      # asks for the .tm with a file dialog
#>
param(
    [string] $Tm,
    [string] $Name,
    [string] $Projects = "E:\UE5Projects",
    [string] $EngineDir = "C:\Program Files\Epic Games\UE_5.9\Engine"
)
$ErrorActionPreference = "Stop"
# UX audit F03: a failure prints one plain English line (and where), not a PowerShell stack trace
trap {
    Write-Host ""
    Write-Host "WebShip: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host ("  (at {0} line {1})" -f (Split-Path -Leaf $_.InvocationInfo.ScriptName), $_.InvocationInfo.ScriptLineNumber) -ForegroundColor DarkGray
    exit 1
}

if (-not $Tm) {
    Add-Type -AssemblyName System.Windows.Forms
    $dlg = New-Object System.Windows.Forms.OpenFileDialog
    $dlg.Title = "WebShip: pick a Twinmotion project or a SketchUp model"
    $dlg.Filter = "Twinmotion or SketchUp (*.tm;*.skp)|*.tm;*.skp|Twinmotion project (*.tm)|*.tm|SketchUp model (*.skp)|*.skp"
    if ($dlg.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Write-Host "Cancelled."; return }
    $Tm = $dlg.FileName
}
$py = Join-Path $EngineDir "Binaries\ThirdParty\Python3\Win64\python.exe"
$pyArgs = @("-I", "-B", (Join-Path $PSScriptRoot "tm_intake.py"), $Tm, "--projects", $Projects)
if ($Name) { $pyArgs += @("--name", $Name) }
& $py @pyArgs
exit $LASTEXITCODE
