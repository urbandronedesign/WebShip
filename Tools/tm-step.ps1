<#
.SYNOPSIS
  Run one Twinmotion-intake step on a project, headless (no editor window). Close the project's editor first.

.DESCRIPTION
  Steps, in order (see Docs\USER_GUIDE.md, "From a Twinmotion project"):
    survey     read-only report: triangles, draw calls, textures against the web/Quest budgets
    plan       AutoPrep: scene check, scene type, strategy within budget (read-only; optimize applies it)
    optimize   zones, LODs, Nanite fallback for huge meshes, instancing, vegetation culling   (webship\prep.py)
    materials  Twinmotion master materials -> WebShip masters                                 (webship\materials.py)
    impostors  vegetation: textured cards as the last LOD of every plant of 5,000+ triangles  (webship\impostors.py)
    lighting   post-process, sun/sky (exteriors: dynamic, no bake), bake volume (interiors)  (webship\lighting.py)
               intake.json "lighting": {"hdri": true} = HDRI sky dome + sky light (baked only; webship\hdri.py)
    bake       interiors only: Lightmass bake, CPU, Production (30+ min)
    bakereport reads the bake's editor log (no editor): result, Lightmass time, lightmap atlases, meshes whose lightmap
               UVs overlap -> reports\bake_report.md + intake.json "bake_last"                  (webship\bake_log.py)
    start      start point below the camera in intake.json "start_camera" + default map      (webship\start.py)
    vr         VR game mode, variant set, NavMesh bounds over the play zone                   (webship\vr.py)
    ship       <map>_Ship = optimized copy of the edit map (instancing, merging) for builds + bake (webship\ship.py);
               used when intake.json "prep_stage" is "edit" (the edit map keeps every object). Re-run after edits.
  The Quest horizon (exteriors) needs the editor: py "E:/UE5Projects/WebShip/Tools/editor/tm_horizon.py".
  Each step writes <Project>\WebShip\reports\<step>.md and records itself in <Project>\WebShip\intake.json.

    all        every step after the import, in the order that works: plan, optimize, materials, impostors, lighting, start,
               vr, ship (only with intake.json "prep_stage": "edit"), bake and bakereport (skipped when lighting chose
               dynamic, i.e. exteriors). Stops at the first step that fails; resume with -From <step>.

.EXAMPLE
  .\tm-step.ps1 -Project E:\UE5Projects\Desert -Step optimize
.EXAMPLE
  .\tm-step.ps1 -Project E:\UE5Projects\Desert -Step all
  .\tm-step.ps1 -Project E:\UE5Projects\Desert -Step all -From lighting    # resume after a failure
#>
param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [Parameter(Mandatory = $true)] [ValidateSet("survey", "plan", "optimize", "materials", "impostors", "lighting", "bake", "bakereport", "start", "vr", "ship", "all")] [string] $Step,
    [ValidateSet("plan", "optimize", "materials", "impostors", "lighting", "start", "vr", "ship", "bake", "bakereport")] [string] $From,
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
if (-not (Test-Path -LiteralPath $Project)) { throw "Project not found: $Project. Pass the project folder or its .uproject file." }
$uproject = if ($Project -like "*.uproject") { (Resolve-Path $Project).Path } else {
    (Get-ChildItem (Resolve-Path $Project).Path -Filter *.uproject | Select-Object -First 1).FullName }
if (-not $uproject) { throw "No .uproject in $Project" }
$name = [IO.Path]::GetFileNameWithoutExtension($uproject)
$open = Get-CimInstance Win32_Process -Filter "Name='UnrealEditor.exe'" | Where-Object { $_.CommandLine -like "*$name.uproject*" }
if ($open) { throw "The $name editor is open: close it first (headless steps write the map and assets)." }
# another headless step on the same project (a stopped run's UnrealEditor-Cmd can outlive its PowerShell: SUITE_1)
$busy = Get-CimInstance Win32_Process -Filter "Name='UnrealEditor-Cmd.exe'" | Where-Object { $_.CommandLine -like "*$name.uproject*" }
if ($busy) { throw "Another headless step is still running on $name (UnrealEditor-Cmd pid $($busy.ProcessId -join ', '))." }

if ($Step -eq "all") {
    # Each step runs as its own tm-step.ps1 call (same checks, same log scan, same exit code), so "all" can't drift
    # from the single steps. ship and bake are decided from intake.json AFTER the steps before them ran: plan may
    # set "prep_stage", and lighting records the lighting kind ("exterior-dynamic" = nothing to bake).
    # Order: ship before bake (the bake lights the ship map), start + vr before ship (ship copies the edit map).
    $intakePath = Join-Path (Split-Path $uproject) "WebShip\intake.json"
    if (-not (Test-Path $intakePath)) { throw "No WebShip\intake.json in ${name}: import the scene first (tm-intake.ps1)." }
    $order = @("plan", "optimize", "materials", "impostors", "lighting", "start", "vr", "ship", "bake", "bakereport")
    $i0 = if ($From) { [array]::IndexOf($order, $From) } else { 0 }
    $tAll = Get-Date
    foreach ($s in $order[$i0..($order.Count - 1)]) {
        $intake = Get-Content $intakePath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($s -eq "ship" -and $intake.prep_stage -ne "edit") {
            Write-Host "WebShip all: ship skipped (one map, optimized in place: intake.json has no `"prep_stage`": `"edit`")."; continue }
        if ($s -in @("bake", "bakereport") -and $intake.steps.lighting_setup.kind -eq "exterior-dynamic") {
            Write-Host "WebShip all: $s skipped (dynamic lighting: nothing to bake)."; continue }
        Write-Host ""
        Write-Host "=== WebShip all: $s ===" -ForegroundColor Cyan
        & powershell -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath -Project $uproject -Step $s -EngineDir $EngineDir
        if ($LASTEXITCODE -ne 0) {
            Write-Host ""
            Write-Host "WebShip all: stopped at '$s'. Read its report, fix, then resume with:" -ForegroundColor Red
            Write-Host "  $PSCommandPath -Project `"$(Split-Path $uproject)`" -Step all -From $s"
            exit 1
        }
    }
    "all steps done in {0:N0} min. Reports: {1}" -f ((Get-Date) - $tAll).TotalMinutes, (Join-Path (Split-Path $uproject) "WebShip\reports")
    exit 0
}

if ($Step -eq "bakereport") {
    # No editor: bake_log.py reads Saved\Logs\<Project>*.log with the engine's own python (stdlib only, no unreal).
    # Run it right after the bake: the next editor session rotates the bake's log to a -backup- file (still found).
    $py = Join-Path $EngineDir "Binaries\ThirdParty\Python3\Win64\python.exe"
    if (-not (Test-Path -LiteralPath $py)) { throw "Engine Python not found: $py" }
    $intakeJson = Get-Content (Join-Path (Split-Path $uproject) "WebShip\intake.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $map = if ($intakeJson.ship_map) { $intakeJson.ship_map } else { $intakeJson.map }
    $pyArgs = @((Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\bake_log.py"), (Split-Path $uproject))
    if ($map) { $pyArgs += $map }
    # a native command: don't let PS 5.1 turn its stderr into a terminating error (same as the editor call below)
    $ErrorActionPreference = "Continue"
    $out = @(& $py @pyArgs 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference = "Stop"
    $out | ForEach-Object { Write-Host $_ }
    if (-not ($out -match "WEBSHIP_BAKEREPORT PASS")) { exit 1 }
    exit 0
}

$editor = Join-Path $EngineDir "Binaries\Win64\UnrealEditor-Cmd.exe"
$scripts = Join-Path $PSScriptRoot "editor"
# -DisablePlugins=Fab: the launcher rewrote the Fab plugin DLLs with a BuildId that does not match the engine (2026-12-11), and
# UnrealEditor-Cmd then exits before any script runs. Fab is the marketplace browser: nothing headless needs it.
$common = @("-unattended", "-nop4", "-nosplash", "-DisablePlugins=Fab")
switch ($Step) {
    "survey"    { $args2 = @("-run=pythonscript", "-script=$scripts/tm_survey.py", "-nullrhi"); $tag = "WEBSHIP_SURVEY" }
    "plan"      { $args2 = @("-run=pythonscript", "-script=$scripts/tm_plan.py", "-nullrhi"); $tag = "WEBSHIP_PLAN" }
    "optimize"  { $args2 = @("-run=pythonscript", "-script=$scripts/tm_prep.py", "-nullrhi"); $tag = "WEBSHIP_PREP" }
    # compiling materials needs a renderer: no -nullrhi
    "materials" { $args2 = @("-run=pythonscript", "-script=$scripts/tm_materials.py", "-AllowCommandletRendering"); $tag = "WEBSHIP_MATERIALS" }
    # captures the plants: needs a renderer
    "impostors" { $args2 = @("-run=pythonscript", "-script=$scripts/tm_impostors.py", "-AllowCommandletRendering"); $tag = "WEBSHIP_IMPOSTORS" }
    # the HDRI sky dome compiles a material: needs a renderer
    "lighting"  { $args2 = @("-run=pythonscript", "-script=$scripts/tm_lighting.py", "-AllowCommandletRendering"); $tag = "WEBSHIP_LIGHTING" }
    "start"     { $args2 = @("-run=pythonscript", "-script=$scripts/tm_start.py", "-nullrhi"); $tag = "WEBSHIP_START" }
    "vr"        { $args2 = @("-run=pythonscript", "-script=$scripts/tm_vr.py", "-nullrhi"); $tag = "WEBSHIP_VR" }
    "ship"      { $args2 = @("-run=pythonscript", "-script=$scripts/tm_ship.py", "-nullrhi"); $tag = "WEBSHIP_SHIP" }
    "bake" {
        # the ship map when there is one (builds cook it), else the map
        $intakeJson = Get-Content (Join-Path (Split-Path $uproject) "WebShip\intake.json") -Raw -Encoding UTF8 | ConvertFrom-Json
        $map = if ($intakeJson.ship_map) { $intakeJson.ship_map } else { $intakeJson.map }
        # quality: intake.json "lighting": "bake_quality", else Medium for "bake": "fast", else Production
        $quality = if ($intakeJson.lighting.bake_quality) { $intakeJson.lighting.bake_quality } elseif ($intakeJson.lighting.bake -eq "fast") { "Medium" } else { "Production" }   # "quest": Production
        Write-Host "WebShip bake: quality $quality"
        $args2 = @("-run=resavepackages", "-buildlighting", "-quality=$quality", "-map=$($map.Split('/')[-1])", "-allowcommandletrendering")
        $tag = "Lightmass on|storing lightmap data|Success - |Failure - "
        $fail = "Failure - |error code: -?[1-9]"  # an alternation tag would match "$tag FAIL" on any line
    }
}
Write-Host "WebShip ${Step}: $name (headless, no window) ..."
$t0 = Get-Date
# PS 5.1 turns any native stderr line into an error (OpenXR prints one at start): don't stop on it; the result
# comes from the log below.
$ErrorActionPreference = "Continue"
& $editor $uproject @args2 @common 2>&1 | Out-Null
$code = $LASTEXITCODE
$ErrorActionPreference = "Stop"
$log = Join-Path (Split-Path $uproject) "Saved\Logs\$name.log"
Select-String -Path $log -Pattern $tag | ForEach-Object { $_.Line -replace '^\[[^\]]*\]\[[^\]]*\]', '' }
"{0} took {1:N0} min. Report: {2}" -f $Step, ((Get-Date) - $t0).TotalMinutes, (Join-Path (Split-Path $uproject) "WebShip\reports")
if (-not $fail) { $fail = "$tag FAIL" }
if (Select-String -Path $log -Pattern $fail -Quiet) { exit 1 }
# A step counts only when it says so. Without this, an editor that CRASHES mid-step (no FAIL line either) passed:
# Serre_GRP01 2026-12-08, optimize died saving a mesh (access violation) and step all went on with an unoptimized map.
$pass = if ($Step -eq "bake") { "Success - " } else { "$tag PASS" }
if (-not (Select-String -Path $log -Pattern $pass -Quiet)) {
    Write-Host "WebShip ${Step}: the editor stopped before the step finished (no '$pass' in the log, exit code $code)." -ForegroundColor Red
    Write-Host "  A crash leaves a report in $(Join-Path (Split-Path $uproject) 'Saved\Crashes'). Run the step again." -ForegroundColor Red
    exit 1
}
