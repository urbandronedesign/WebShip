<#
.SYNOPSIS
  Install WebShip into a project via a directory junction, so every project shares this one copy.

.DESCRIPTION
  Creates <Project>\Plugins\WebShip -> <toolkit>\Plugins\WebShip and adds an editor-only plugin entry
  ("TargetAllowList": ["Editor"]) to the .uproject. The allow list matters: ToolsetRegistry crashes a Wasm cook.
  Close the project's editor first; the .uproject is rewritten.

.EXAMPLE
  .\install-into-project.ps1 -Project D:\Projects\MyProject
  .\install-into-project.ps1 -Project D:\Projects\MyProject -Uninstall
#>
param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [switch] $Uninstall,
    [string] $EngineDir                       # default: machine.json engine_dir
)
$ErrorActionPreference = "Stop"
# UX audit F03: a failure prints one plain English line (and where), not a PowerShell stack trace
trap {
    Write-Host ""
    Write-Host "WebShip: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host ("  (at {0} line {1})" -f (Split-Path -Leaf $_.InvocationInfo.ScriptName), $_.InvocationInfo.ScriptLineNumber) -ForegroundColor DarkGray
    exit 1
}
. (Join-Path $PSScriptRoot "install\machine.ps1")
if (-not $EngineDir) { $EngineDir = (Get-WebShipMachine).engine_dir }
if (-not (Test-Path -LiteralPath $Project)) { throw "Project not found: $Project. Pass the project folder or its .uproject file." }

$PluginSource = (Resolve-Path (Join-Path $PSScriptRoot "..\Plugins\WebShip")).Path
$ProjectPy    = Join-Path $PluginSource "Content\Python\webship\project.py"
$Python       = Join-Path $EngineDir "Binaries\ThirdParty\Python3\Win64\python.exe"

if ($Project -like "*.uproject") { $Project = Split-Path -Parent $Project }
$Project = (Resolve-Path $Project).Path
if (-not (Get-ChildItem $Project -Filter *.uproject)) { throw "No .uproject in $Project" }
if ($Project -eq (Split-Path -Parent (Split-Path -Parent $PluginSource))) { throw "$Project is the WebShip host itself" }
if (-not (Test-Path $Python)) { throw "Engine Python not found: $Python" }

$Link = Join-Path $Project "Plugins\WebShip"
$item = Get-Item $Link -Force -ErrorAction SilentlyContinue
$isJunction = $item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)

if ($Uninstall) {
    if ($isJunction) {
        cmd /c rmdir "$Link" | Out-Null          # removes the link only, never the plugin files
        Write-Host "Removed junction $Link"
    } elseif ($item) {
        throw "$Link is a real folder, not a WebShip junction; not touching it"
    }
    & $Python $ProjectPy remove-plugin $Project WebShip
    if ($LASTEXITCODE -ne 0) { throw "project.py remove-plugin failed" }
    return
}

if ($item) {
    if (-not $isJunction) { throw "$Link already exists and is a real folder; remove it first" }
    $target = $item.Target | Select-Object -First 1
    if ($target -and ((Resolve-Path $target).Path -ne $PluginSource)) { throw "$Link points at $target, not $PluginSource" }
    Write-Host "Junction already in place: $Link"
} else {
    New-Item -ItemType Directory -Force (Join-Path $Project "Plugins") | Out-Null
    New-Item -ItemType Junction -Path $Link -Target $PluginSource | Out-Null
    Write-Host "Created junction $Link -> $PluginSource"
}

& $Python $ProjectPy ensure-plugin $Project WebShip --target-allow Editor
if ($LASTEXITCODE -ne 0) { throw "project.py ensure-plugin failed" }
Write-Host "Done. Open the project; the Output Log should show 'WebShip: toolsets registered'."
