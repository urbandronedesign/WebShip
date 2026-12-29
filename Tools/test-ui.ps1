<#
.SYNOPSIS
  Click every button of the WebShip panel in a real (GUI) editor and check each click reaches its callback.

.DESCRIPTION
  Starts UnrealEditor.exe on the project with Tools\editor\ui_click_test.py (Docs\UI.md, "Button test"), waits for the
  editor to quit by itself, prints the WS_UI_CLICK line from its log and exits 1 unless it is a PASS. PASS is only
  what the script wrote: a PASS line AND the report with "result": "PASS". No line or no report (the editor crashed,
  was closed, or the script never ran) is a FAIL.
  The editor window is on screen for about 15 s (editor start included); nothing real runs (the actions are recording
  stubs, the tabs switch pages).
  Close the project's editor first: never two editors on one project.
  Report: <Project>\Saved\WebShip\reports\ui_click_test.json. Log: <Project>\Saved\Logs\WebShip_ui_click_test.log.

.EXAMPLE
  .\test-ui.ps1 -Project <WebShip>\WebShipHost.uproject
.EXAMPLE
  .\test-ui.ps1 -Project <uproject> -NullRHI     # no renderer: widgets are never laid out, the test FAILs on layout
#>
param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [switch] $NullRHI,
    [int] $TimeoutMinutes = 15,
    [string] $EngineDir                                          # default: machine.json engine_dir
)
$ErrorActionPreference = "Stop"
trap {
    Write-Host ""
    Write-Host "WebShip: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

. (Join-Path $PSScriptRoot "install\machine.ps1")          # Get-WebShipMachine
if (-not $EngineDir) { $EngineDir = (Get-WebShipMachine).engine_dir }
$Project = (Resolve-Path $Project).Path
if (-not $Project.EndsWith(".uproject")) { throw "-Project must be a .uproject file ($Project)" }
$projectDir = Split-Path -Parent $Project
$editor = Join-Path $EngineDir "Binaries\Win64\UnrealEditor.exe"
if (-not (Test-Path $editor)) { throw "no editor at $editor" }

# Never two editors on one project: any UnrealEditor whose command line names this .uproject blocks the run.
$busy = Get-CimInstance Win32_Process -Filter "Name like 'UnrealEditor%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$(Split-Path -Leaf $Project)*" -and $_.CommandLine -like "*$projectDir*" }
if ($busy) { throw "an editor is already running on $Project (pid $($busy.ProcessId -join ', ')): close it first" }

$script = (Join-Path $PSScriptRoot "editor\ui_click_test.py") -replace '\\', '/'
$logDir = Join-Path $projectDir "Saved\Logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir "WebShip_ui_click_test.log"
Remove-Item $log -ErrorAction SilentlyContinue
$report = Join-Path $projectDir "Saved\WebShip\reports\ui_click_test.json"
Remove-Item $report -ErrorAction SilentlyContinue

# -DisablePlugins=Fab: the marketplace browser is not needed and slows the start.
$argList = @("`"$Project`"", "-nop4", "-DisablePlugins=Fab", "-nosplash", "-ExecCmds=`"py $script`"", "-abslog=`"$log`"")
if ($NullRHI) { $argList += "-nullrhi" }
Write-Host "WebShip test-ui: starting the editor on $Project (it quits by itself)..."
$t = Get-Date
$p = Start-Process -FilePath $editor -ArgumentList $argList -PassThru
if (-not $p.WaitForExit($TimeoutMinutes * 60 * 1000)) {
    Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue      # only the editor this script started
    Write-Host "WebShip test-ui: FAIL, the editor did not quit in $TimeoutMinutes min (stopped). Log: $log" -ForegroundColor Red
    exit 1
}

$hits = if (Test-Path $log) { Select-String -Path $log -Pattern "WS_UI_CLICK (PASS|FAIL)" } else { @() }
$line = $hits | Select-Object -Last 1
Select-String -Path $log -Pattern "WS_UI_CLICK (round|[A-Za-z_]+: Btn|[A-Za-z_]+: Tab)" -ErrorAction SilentlyContinue |
    ForEach-Object { Write-Host ("  " + ($_.Line -replace '^\[[^\]]*\]\[[^\]]*\]', '')) }
if (-not $line) {
    Write-Host "WebShip test-ui: FAIL, no WS_UI_CLICK PASS / FAIL line in the log (the editor stopped before the test ended). Log: $log" -ForegroundColor Red
    exit 1
}
$text = $line.Line -replace '^\[[^\]]*\]\[[^\]]*\]', ''
$ok = $text -match "WS_UI_CLICK PASS"
# the report must exist and agree: a PASS line without its JSON is not a PASS
$result = $null
if (Test-Path $report) {
    try { $result = (Get-Content -Raw -Encoding UTF8 $report | ConvertFrom-Json).result } catch { $result = $null }
}
if ($ok -and $result -ne "PASS") {
    $text += "  -> FAIL: the report $report is missing or says '$result'"
    $ok = $false
}
Write-Host ("{0}  ({1:N0} s)" -f $text, ((Get-Date) - $t).TotalSeconds) -ForegroundColor $(if ($ok) { "Green" } else { "Red" })
Write-Host "Report: $report"
if (-not $ok) { exit 1 }
exit 0
