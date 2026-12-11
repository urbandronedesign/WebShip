<#
.SYNOPSIS
  Run one Twinmotion-intake step on a project, headless (no editor window). Close the project's editor first.

.DESCRIPTION
  Steps, in order (see Docs\USER_GUIDE.md, "From a Twinmotion project"):
    survey     read-only report: triangles, draw calls, textures against the web/Quest budgets; first, without an editor,
               the Twinmotion fidelity survey (Tools\tm_survey.py: what the export and the .tm hold, which Twinmotion
               features Unreal and the web lose -> reports\tm_survey.json + .md, intake.json twinmotion.inventory)
    plan       AutoPrep: scene check, scene type, strategy within budget (read-only; optimize applies it)
    optimize   zones, LODs, Nanite fallback for huge meshes, instancing, vegetation culling   (webship\prep.py)
    materials  Twinmotion master materials -> WebShip masters                                 (webship\materials.py)
    impostors  vegetation: textured cards as the last LOD of every plant of 5,000+ triangles  (webship\impostors.py)
    lighting   post-process, sun/sky (exteriors: dynamic, no bake), bake volume (interiors)  (webship\lighting.py)
               intake.json "lighting": {"hdri": true} = HDRI sky dome + sky light (baked only; webship\hdri.py)
    bake       interiors only: Lightmass bake, CPU, Production (30+ min); -Quality Preview|Medium|High|Production overrides
    bakereport reads the bake's editor log (no editor): result, Lightmass time, lightmap atlases, meshes whose lightmap
               UVs overlap -> reports\bake_report.md + intake.json "bake_last"                  (webship\bake_log.py)
               and the oracle line: the meshes Lightmass warned on that the audit did not fix or send to the
               volumetric lightmap ("oracle: N overlap warnings left", intake steps.bakereport.oracle_left; never a FAIL)
               also scores the lightmaps (Node, Tools\three\lightmap_audit.mjs) when the three.js export (export-all.ps1)
               is newer than the bake; otherwise it says so and skips.
    testbake   NOT in "all": a Preview-quality bake of a COPY of the map (<map>_TestBake; intake.json "lighting":
               "test_quality" overrides), exported and scored, kept as numbered run <n> in reports\testbake\<n>.json/.md
               (webship\testbake.py). The real map and its built data are never touched. The copy and its _BuiltData stay
               on disk (the next test bake overwrites them); the lit export goes to WebShip\three\testbake.
               -Step testbake -Compare 1,2 runs no bake: a table of the differences between two runs
               (reports\testbake\compare_1_2.md).
    testbake_gate  the measured gate (webship\bake_gate.py), no editor: reads the last test bake's WebShip\three\testbake\
               lightmap_audit.json and holds it against the profile's test_bake limits (black_share_max, noise_max; intake.json
               "lighting": {"test_bake": {...}} overrides) -> reports\testbake_gate.md + intake.json steps.testbake_gate.
               In "all" only when intake.json "lighting": {"bake_gate": "measured"}: testbake + testbake_gate then run
               before bake, and a FAIL stops the run (default: off, "all" never test-bakes).
    bakelayers NOT in "all": light switches for the three.js viewer (webship\light_layers.py, Docs\THREE_VIEWER.md). Bakes
               a COPY of the exported map (<map>_Layer, from "ship_map" else "map") once per lighting layer: base (sun + sky,
               the lamp groups off), then each lamp group alone (no sun, black sky), then a merged layer per 4 / 8 groups
               exceeded; each bake is exported (WebShip\three\layers\<id>) and its lightmaps extracted to
               WebShip\three\scene_c\layers (Tools\three\extract_layer.mjs), then scene_c\layers.json. Groups: intake.json
               "lights": {"groups": {...}}, else one per lamp (up to 8), else by label prefix. Lighting scenarios (opt-in):
               intake.json "lighting": {"scenarios": ["golden_hour", "night"]} (lighting preset ids) bakes the base once
               more per scenario, lit by that preset (WebShip\three\layers\scenario_<id>, with its lights.json + sky.hdr),
               which the viewer swaps for the base (menu Scenes, ?scene=<id>). -Quality as for bake. The
               real map, its built data and scene_c\scene.gltf are not touched. Run after the export (export-all.ps1).
    audit      bake audit, gate + auto-fix (Tools\editor\tm_audit.py; webship\bake_audit.py, bake_rules.py): applies every
               fix WebShip can make safely to the edit map, saves, re-audits, writes reports\bake_audit.md. Only problems
               the source must fix (Twinmotion / SketchUp / DCC: "Fix in the source") fail the step.
    effects    Twinmotion particle + sound anchors (empty Actors tagged Twinmotion.ResourceID.*, classified from the .tm or by
               label): Niagara actors FX_<type>_<n> where the system exists, and WebShip\effects.json for the three.js viewer
               (Tools\editor\tm_effects.py; webship\effects.py). A missing Niagara system is reported, never a failure.
    start      start point below the camera in intake.json "start_camera" + default map      (webship\start.py)
    vr         VR game mode, variant set, NavMesh bounds over the play zone                   (webship\vr.py)
    ship       <map>_Ship = optimized copy of the edit map (instancing, merging) for builds + bake (webship\ship.py);
               used when intake.json "prep_stage" is "edit" (the edit map keeps every object). Re-run after edits.
  The Quest horizon (exteriors) needs the editor: py "E:/UE5Projects/WebShip/Tools/editor/tm_horizon.py".
  Each step writes <Project>\WebShip\reports\<step>.md and records itself in <Project>\WebShip\intake.json.

    all        every step after the import, in the order that works: plan, optimize, materials, impostors, lighting, audit,
               effects, start,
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
    [Parameter(Mandatory = $true)] [ValidateSet("survey", "plan", "optimize", "materials", "impostors", "lighting", "audit", "effects", "bake", "bakereport", "start", "vr", "ship", "testbake", "testbake_gate", "bakelayers", "all")] [string] $Step,
    [ValidateSet("plan", "optimize", "materials", "impostors", "lighting", "audit", "effects", "start", "vr", "ship", "bake", "bakereport", "testbake", "testbake_gate")] [string] $From,
    [ValidateSet("Preview", "Medium", "High", "Production")] [string] $Quality,   # with -Step bake / testbake / bakelayers: overrides intake.json lighting (bake_quality / test_quality) and the mode's default
    [string[]] $Compare,                 # with -Step testbake: two run numbers, e.g. 1,2 (no bake, just the comparison)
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
if ($open -and -not $Compare) { throw "The $name editor is open: close it first (headless steps write the map and assets)." }
# another headless step on the same project (a stopped run's UnrealEditor-Cmd can outlive its PowerShell: SUITE_1)
$busy = Get-CimInstance Win32_Process -Filter "Name='UnrealEditor-Cmd.exe'" | Where-Object { $_.CommandLine -like "*$name.uproject*" }
if ($busy -and -not $Compare) { throw "Another headless step is still running on $name (UnrealEditor-Cmd pid $($busy.ProcessId -join ', '))." }

# The lightmap scorer (Node): prints its WEBSHIP_LMAUDIT line. Node missing = a plain message, not a failure, unless
# the caller needs the score ($Needed). Returns $true when it passed.
function Invoke-Scorer([string] $ExtraArgs = "", [switch] $Needed) {
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
        Write-Host "WebShip: Node.js is not installed, so the lightmaps were not scored (the scorer is Tools\three\lightmap_audit.mjs)."
        return (-not $Needed) }
    $three = Join-Path $PSScriptRoot "three"
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $o = @(cmd /c "cd /d `"$three`" && node lightmap_audit.mjs `"$(Split-Path $uproject)`" $ExtraArgs 2>&1" | ForEach-Object { "$_" })
    $ErrorActionPreference = $prevEap
    $line = $o | Where-Object { $_ -match "WEBSHIP_LMAUDIT (PASS|FAIL)" } | Select-Object -Last 1
    if ($line) { Write-Host $line } else { Write-Host "WEBSHIP_LMAUDIT FAIL no result line: $($o | Select-Object -Last 3)" }
    return [bool]($line -and $line -match "WEBSHIP_LMAUDIT PASS")
}

if ($Step -eq "all") {
    # Each step runs as its own tm-step.ps1 call (same checks, same log scan, same exit code), so "all" can't drift
    # from the single steps. ship and bake are decided from intake.json AFTER the steps before them ran: plan may
    # set "prep_stage", and lighting records the lighting kind ("exterior-dynamic" = nothing to bake).
    # Order: ship before bake (the bake lights the ship map), start + vr before ship (ship copies the edit map).
    $intakePath = Join-Path (Split-Path $uproject) "WebShip\intake.json"
    if (-not (Test-Path $intakePath)) { throw "No WebShip\intake.json in ${name}: import the scene first (tm-intake.ps1)." }
    $order = @("plan", "optimize", "materials", "impostors", "lighting", "audit", "effects", "start", "vr", "ship", "bake", "bakereport")
    # Measured gate (opt-in): a Preview test bake of a copy, scored, must stay inside the profile's limits BEFORE the 30+ min
    # Production bake. Decided from intake.json at the start: "lighting" is the owner's own key, not a step's output.
    $intake0 = Get-Content $intakePath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($intake0.lighting.bake_gate -eq "measured") {
        $order = @($order[0..([array]::IndexOf($order, "bake") - 1)]) + @("testbake", "testbake_gate") + @($order[[array]::IndexOf($order, "bake")..($order.Count - 1)])
    }
    $i0 = if ($From) { [array]::IndexOf($order, $From) } else { 0 }
    if ($i0 -lt 0) { throw "-From $From is not a step of this run (testbake and testbake_gate run in 'all' only with intake.json lighting.bake_gate = measured)." }
    $tAll = Get-Date
    foreach ($s in $order[$i0..($order.Count - 1)]) {
        $intake = Get-Content $intakePath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($s -eq "ship" -and $intake.prep_stage -ne "edit") {
            Write-Host "WebShip all: ship skipped (one map, optimized in place: intake.json has no `"prep_stage`": `"edit`")."; continue }
        if ($s -in @("testbake", "testbake_gate", "bake", "bakereport") -and $intake.steps.lighting_setup.kind -eq "exterior-dynamic") {
            Write-Host "WebShip all: $s skipped (dynamic lighting: nothing to bake)."; continue }
        Write-Host ""
        Write-Host "=== WebShip all: $s ===" -ForegroundColor Cyan
        & powershell -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath -Project $uproject -Step $s -EngineDir $EngineDir
        if ($LASTEXITCODE -ne 0) {
            Write-Host ""
            Write-Host "WebShip all: stopped at '$s'. Read its report, fix, then resume with:" -ForegroundColor Red
            if ($s -eq "testbake_gate") { Write-Host "  (the measured bake gate failed: the FAIL line above names the limit and the report is $(Join-Path (Split-Path $uproject) 'WebShip\reports\testbake_gate.md'); fix the lighting or relax lighting.test_bake, then resume from testbake)" -ForegroundColor Red }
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
    # Score the lightmaps when the three.js export is of THIS bake: scene.glb newer than the map's _BuiltData (the
    # scorer reads the exported lit scene, so a stale export would score an older bake). A FAIL here fails the step.
    $glb = Join-Path (Split-Path $uproject) "WebShip\three\scene.glb"
    $built = if ($map -and $map.StartsWith("/Game/")) { Join-Path (Split-Path $uproject) ("Content\" + $map.Substring(6).Replace("/", "\") + "_BuiltData.uasset") }
    if ((Test-Path $glb) -and $built -and (Test-Path $built) -and ((Get-Item $glb).LastWriteTime -gt (Get-Item $built).LastWriteTime)) {
        if (-not (Invoke-Scorer)) { exit 1 }
    } else {
        Write-Host "WebShip: the lightmap scoring needs a fresh three.js export of this bake (Tools\three\export-all.ps1, step gltf then audit); skipped."
    }
    exit 0
}

if ($Step -eq "testbake") {
    $py = Join-Path $EngineDir "Binaries\ThirdParty\Python3\Win64\python.exe"
    if (-not (Test-Path -LiteralPath $py)) { throw "Engine Python not found: $py" }
    $tb = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\testbake.py"
    $proj = Split-Path $uproject
    $ErrorActionPreference = "Continue"      # a native command: PS 5.1 would turn its stderr into a terminating error
    if ($Compare) {
        $ab = @(($Compare -join ",") -split "[,\s]+" | Where-Object { $_ })
        if ($ab.Count -ne 2) { throw "-Compare takes two run numbers, for example -Compare 1,2" }
        $out = @(& $py $tb compare $proj $ab[0] $ab[1] 2>&1 | ForEach-Object { "$_" })
        $out | ForEach-Object { Write-Host $_ }
        if (-not ($out -match "WEBSHIP_TESTBAKE_COMPARE PASS")) { exit 1 }
        exit 0
    }
    $ErrorActionPreference = "Stop"
    $intakeJson = Get-Content (Join-Path $proj "WebShip\intake.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $intakeJson.map) { throw 'intake.json has no "map": import the scene first (tm-intake.ps1).' }
    $copyMap = $intakeJson.map + "_TestBake"
    $quality = if ($Quality) { $Quality } elseif ($intakeJson.lighting.test_quality) { $intakeJson.lighting.test_quality } else { "Preview" }
    $editor = Join-Path $EngineDir "Binaries\Win64\UnrealEditor-Cmd.exe"
    $scripts = Join-Path $PSScriptRoot "editor"
    $common = @("-unattended", "-nop4", "-nosplash", "-DisablePlugins=Fab")   # same flags as the steps below (Fab: see there)
    $log = Join-Path $proj "Saved\Logs\$name.log"
    $tbOut = Join-Path $proj "WebShip\three\testbake"
    $repDir = Join-Path $proj "WebShip\reports\testbake"
    $nums = @(Get-ChildItem $repDir -Filter "*.json" -ErrorAction SilentlyContinue | Where-Object { $_.BaseName -match "^\d+$" } | ForEach-Object { [int]$_.BaseName })
    $n = 1 + ($nums | Measure-Object -Maximum).Maximum    # same rule as testbake.next_run (1 + the highest run)
    New-Item -ItemType Directory -Force $repDir, $tbOut | Out-Null
    $tAll = Get-Date
    Write-Host "WebShip testbake: $name, run $n, $copyMap at $quality quality (the real map is not touched; the copy stays on disk)"
    # One editor session; the PASS / FAIL line in its log decides, as in the single steps below.
    function Invoke-TestBakeStep([string] $What, [string[]] $EdArgs, [string] $Pass, [string] $Fail) {
        Write-Host "== $What ..."
        $t = Get-Date
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        & $editor $uproject @EdArgs @common 2>&1 | Out-Null
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
        $hit = Select-String -Path $log -Pattern $Pass | Select-Object -Last 1
        if ((Select-String -Path $log -Pattern $Fail -Quiet) -or -not $hit) {
            Write-Host "WebShip testbake: '$What' failed (no '$Pass' in the log, or a failure line; exit code $code). Log: $log" -ForegroundColor Red
            Select-String -Path $log -Pattern $Fail | Select-Object -First 3 | ForEach-Object { Write-Host ("  " + ($_.Line -replace '^\[[^\]]*\]\[[^\]]*\]', '')) }
            exit 1
        }
        Write-Host ("   PASS in {0:N0} s: {1}" -f ((Get-Date) - $t).TotalSeconds, ($hit.Line -replace '^\[[^\]]*\]\[[^\]]*\]', ''))
    }
    # 1) the copy (headless, no renderer)
    Invoke-TestBakeStep "copy the map" @("-run=pythonscript", "-script=$scripts/tm_testbake.py", "-nullrhi") "WEBSHIP_TESTBAKE_COPY PASS" "WEBSHIP_TESTBAKE_COPY FAIL"
    # 2) bake the copy: the bake step's command, other map and quality
    Invoke-TestBakeStep "bake the copy ($quality)" @("-run=resavepackages", "-buildlighting", "-quality=$quality", "-map=$($copyMap.Split('/')[-1])", "-allowcommandletrendering") "Success - " "Failure - |error code: -?[1-9]"
    # ResavePackages says Success when it finds no map at all (SUITE_1, 2026-12-11: an unsaved copy): the proof is the built data
    $copyBuilt = Join-Path $proj ("Content\" + $copyMap.Substring(6).Replace("/", "\") + "_BuiltData.uasset")
    if (-not (Test-Path $copyBuilt)) { Write-Host "WebShip testbake: the bake left no $copyBuilt on disk: nothing was baked." -ForegroundColor Red; exit 1 }
    # 3) export the copy's lit scene to WebShip\three\testbake (the real scene.glb stays)
    $env:WEBSHIP_MAP = $copyMap; $env:WEBSHIP_THREE_OUT = $tbOut
    try { Invoke-TestBakeStep "export the lit scene" @("-run=pythonscript", "-script=$scripts/ws_gltf.py", "-AllowCommandletRendering") "WEBSHIP_GLTF PASS" "WEBSHIP_GLTF FAIL" }
    finally { Remove-Item Env:WEBSHIP_MAP, Env:WEBSHIP_THREE_OUT -ErrorAction SilentlyContinue }
    # 4) score it
    Write-Host "== score the lightmaps ..."
    $scoreArgs = "--glb `"$(Join-Path $tbOut 'scene.glb')`" --out `"$(Join-Path $tbOut 'lightmap_audit.json')`" --report `"$(Join-Path $repDir "${n}_quality.md")`""
    if (-not (Invoke-Scorer $scoreArgs -Needed)) { Write-Host "WebShip testbake: the scorer failed (see above)." -ForegroundColor Red; exit 1 }
    # 5) the run record (bake log + scorer JSON)
    $ErrorActionPreference = "Continue"
    $out = @(& $py $tb finish $proj $copyMap --n $n --quality $quality 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference = "Stop"
    $out | ForEach-Object { Write-Host $_ }
    if (-not ($out -match "WEBSHIP_TESTBAKE PASS")) { exit 1 }
    "testbake took {0:N0} min. Compare with another run: tm-step.ps1 -Project `"{1}`" -Step testbake -Compare {2},<other>" -f ((Get-Date) - $tAll).TotalMinutes, $proj, $n
    exit 0
}

if ($Step -eq "testbake_gate") {
    # No editor: bake_gate.py reads the last test bake's scorer JSON with the engine's python (stdlib only, no unreal).
    # The step passes only when its WEBSHIP_TESTBAKE_GATE PASS line was written (same rule as every step).
    $py = Join-Path $EngineDir "Binaries\ThirdParty\Python3\Win64\python.exe"
    if (-not (Test-Path -LiteralPath $py)) { throw "Engine Python not found: $py" }
    $bg = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\bake_gate.py"
    $ErrorActionPreference = "Continue"      # a native command: PS 5.1 would turn its stderr into a terminating error
    $out = @(& $py $bg (Split-Path $uproject) 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference = "Stop"
    $out | ForEach-Object { Write-Host $_ }
    if (-not ($out -match "WEBSHIP_TESTBAKE_GATE PASS")) { exit 1 }
    exit 0
}

if ($Step -eq "bakelayers") {
    # Per layer: copy + light state (tm_layers.py), bake the copy, export it (ws_gltf.py), extract its lightmaps (Node).
    $proj = Split-Path $uproject
    $intakeJson = Get-Content (Join-Path $proj "WebShip\intake.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $source = if ($intakeJson.ship_map) { $intakeJson.ship_map } else { $intakeJson.map }
    if (-not $source) { throw 'intake.json has no "map": import the scene first (tm-intake.ps1).' }
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) { throw "bakelayers needs Node.js (Tools\three\extract_layer.mjs)." }
    $copyMap = $source + "_Layer"
    # the bake step's quality rule: -Quality, else "bake_quality", else Medium for "bake": "fast", else Production
    $quality = if ($Quality) { $Quality } elseif ($intakeJson.lighting.bake_quality) { $intakeJson.lighting.bake_quality } elseif ($intakeJson.lighting.bake -eq "fast") { "Medium" } else { "Production" }
    $editor = Join-Path $EngineDir "Binaries\Win64\UnrealEditor-Cmd.exe"
    $scripts = Join-Path $PSScriptRoot "editor"
    $three = Join-Path $PSScriptRoot "three"
    $common = @("-unattended", "-nop4", "-nosplash", "-DisablePlugins=Fab")   # same flags as the steps below (Fab: see there)
    $log = Join-Path $proj "Saved\Logs\$name.log"
    $layersOut = Join-Path $proj "WebShip\three\layers"
    $copyBuilt = Join-Path $proj ("Content\" + $copyMap.Substring(6).Replace("/", "\") + "_BuiltData.uasset")
    $tAll = Get-Date
    Write-Host "WebShip bakelayers: $name, $copyMap at $quality quality (the real map is not touched; the copy stays on disk)"
    function Invoke-LayerStep([string] $What, [string[]] $EdArgs, [string] $Pass, [string] $Fail) {
        Write-Host "== $What ..."
        $t = Get-Date
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        & $editor $uproject @EdArgs @common 2>&1 | Out-Null
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
        $hit = Select-String -Path $log -Pattern $Pass | Select-Object -Last 1
        if ((Select-String -Path $log -Pattern $Fail -Quiet) -or -not $hit) {
            Write-Host "WebShip bakelayers: '$What' failed (no '$Pass' in the log, or a failure line; exit code $code). Log: $log" -ForegroundColor Red
            Select-String -Path $log -Pattern $Fail | Select-Object -First 3 | ForEach-Object { Write-Host ("  " + ($_.Line -replace '^\[[^\]]*\]\[[^\]]*\]', '')) }
            exit 1
        }
        Write-Host ("   PASS in {0:N0} s: {1}" -f ((Get-Date) - $t).TotalSeconds, ($hit.Line -replace '^\[[^\]]*\]\[[^\]]*\]', ''))
    }
    # $Scenario (a lighting preset id): the base again, lit by that preset (tm_layers.py WEBSHIP_SCENARIO), as layer $Id
    function Invoke-Layer([string] $Id, [string] $Scenario = "") {
        $t = Get-Date
        # 1) the copy, in this layer's light state (headless, no renderer)
        $env:WEBSHIP_LAYER = if ($Scenario) { "base" } else { $Id }
        if ($Scenario) { $env:WEBSHIP_SCENARIO = $Scenario }
        try { Invoke-LayerStep "${Id}: copy + light state" @("-run=pythonscript", "-script=$scripts/tm_layers.py", "-nullrhi") "WEBSHIP_LAYERS PASS" "WEBSHIP_LAYERS FAIL" }
        finally { Remove-Item Env:WEBSHIP_LAYER, Env:WEBSHIP_SCENARIO -ErrorAction SilentlyContinue }
        # 2) bake the copy: the bake step's command, the copy, the quality above
        Invoke-LayerStep "${Id}: bake ($quality)" @("-run=resavepackages", "-buildlighting", "-quality=$quality", "-map=$($copyMap.Split('/')[-1])", "-allowcommandletrendering") "Success - " "Failure - |error code: -?[1-9]"
        # ResavePackages says Success when it finds no map at all (SUITE_1, 2026-12-11): the proof is the built data
        if (-not (Test-Path $copyBuilt)) { Write-Host "WebShip bakelayers: the $Id bake left no $copyBuilt on disk: nothing was baked." -ForegroundColor Red; exit 1 }
        # 3) export the copy's lit scene to WebShip\three\layers\<id> (the real scene.glb stays)
        $env:WEBSHIP_MAP = $copyMap; $env:WEBSHIP_THREE_OUT = Join-Path $layersOut $Id
        try {
            Invoke-LayerStep "${Id}: export the lit scene" @("-run=pythonscript", "-script=$scripts/ws_gltf.py", "-AllowCommandletRendering") "WEBSHIP_GLTF PASS" "WEBSHIP_GLTF FAIL"
            # a scenario's sky and sun differ from the real map's: its lights.json + sky.hdr next to its export
            # (extract_layer.mjs copies them into scene_c\layers\<id>\; the viewer's background and unbaked sun)
            if ($Scenario) { Invoke-LayerStep "${Id}: lights + sky" @("-run=pythonscript", "-script=$scripts/ws_lights.py", "-nullrhi") "WEBSHIP_LIGHTS PASS" "WEBSHIP_LIGHTS FAIL" }
        }
        finally { Remove-Item Env:WEBSHIP_MAP, Env:WEBSHIP_THREE_OUT -ErrorAction SilentlyContinue }
        # 4) its lightmaps + node mapping into scene_c\layers (UASTC, like compress.mjs)
        Write-Host "== ${Id}: extract the lightmaps ..."
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $o = @(cmd /c "cd /d `"$three`" && node extract_layer.mjs `"$proj`" $Id 2>&1" | ForEach-Object { "$_" })
        $ErrorActionPreference = $prevEap
        $line = $o | Where-Object { $_ -match "WEBSHIP_LAYER_EXTRACT (PASS|FAIL)" } | Select-Object -Last 1
        if (-not ($line -and $line -match "WEBSHIP_LAYER_EXTRACT PASS")) {
            Write-Host "WebShip bakelayers: extracting $Id failed: $(if ($line) { $line } else { $o | Select-Object -Last 3 })" -ForegroundColor Red
            exit 1
        }
        Write-Host ("WEBSHIP_BAKELAYER PASS {0} in {1:N0} min: {2}" -f $Id, ((Get-Date) - $t).TotalMinutes, ($line -replace '^.*WEBSHIP_LAYER_EXTRACT PASS\s*', ''))
    }
    Invoke-Layer "base"
    # the base run wrote the groups and the layers to bake (webship\light_layers.py layers_doc)
    $plan = Get-Content (Join-Path $layersOut "layers.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $ids = @($plan.layers | Where-Object { $_ -ne "base" })
    Write-Host ("WebShip bakelayers: {0} groups ({1}), {2} more bakes" -f @($plan.groups).Count, (@($plan.groups | ForEach-Object { $_.name }) -join ", "), $ids.Count)
    foreach ($id in $ids) { Invoke-Layer $id }
    # lighting scenarios (intake "lighting" "scenarios", checked by the base run): one more base bake each
    $scen = @($plan.scenarios | Where-Object { $_ })
    if ($scen.Count) { Write-Host ("WebShip bakelayers: {0} lighting scenarios ({1})" -f $scen.Count, (@($scen | ForEach-Object { $_.id }) -join ", ")) }
    foreach ($sc in $scen) { Invoke-Layer $sc.layer_id $sc.id }
    # 5) scene_c\layers.json: what the viewer reads
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $o = @(cmd /c "cd /d `"$three`" && node extract_layer.mjs `"$proj`" --finish 2>&1" | ForEach-Object { "$_" })
    $ErrorActionPreference = $prevEap
    $line = $o | Where-Object { $_ -match "WEBSHIP_LAYERS_INDEX (PASS|FAIL)" } | Select-Object -Last 1
    if ($line) { Write-Host $line } else { Write-Host "WEBSHIP_LAYERS_INDEX FAIL no result line: $($o | Select-Object -Last 3)" }
    if (-not ($line -and $line -match "WEBSHIP_LAYERS_INDEX PASS")) { exit 1 }
    "bakelayers: {0} bakes in {1:N0} min. The viewer switches them on the menu's Lights page (V), or ?lights=<group>:0,<group>:0.5" -f (1 + $ids.Count + $scen.Count), ((Get-Date) - $tAll).TotalMinutes
    if ($scen.Count) { "Lighting scenarios: the menu's Scenes page, or ?scene=<id> ({0})" -f (@($scen | ForEach-Object { $_.id }) -join ", ") }
    exit 0
}

if ($Step -eq "survey") {
    # The fidelity half needs no editor (plain Python over the .udatasmith XML and the .tm SQLite): run it first, so a
    # project whose editor survey fails still gets it. Skipped for a project that was not imported from a Datasmith file.
    $intakeJson = Get-Content (Join-Path (Split-Path $uproject) "WebShip\intake.json") -Raw -Encoding UTF8 -ErrorAction SilentlyContinue | ConvertFrom-Json
    if ($intakeJson.source) {
        $py = Join-Path $EngineDir "Binaries\ThirdParty\Python3\Win64\python.exe"
        if (-not (Test-Path -LiteralPath $py)) { throw "Engine Python not found: $py" }
        $ErrorActionPreference = "Continue"      # a native command: PS 5.1 would turn its stderr into a terminating error
        $out = @(& $py (Join-Path $PSScriptRoot "tm_survey.py") --project (Split-Path $uproject) --quiet 2>&1 | ForEach-Object { "$_" })
        $ErrorActionPreference = "Stop"
        $out | ForEach-Object { Write-Host $_ }
        # Only an explicit FAIL (the .udatasmith cannot be parsed) stops the step. SKIP (source not on this machine),
        # ERROR (a bug in the survey) or no result line at all (a crash) are notices: the editor survey below still
        # runs, as it did before the fidelity half existed.
        if ($out -match "WEBSHIP_TMSURVEY FAIL") { exit 1 }
        if (-not ($out -match "WEBSHIP_TMSURVEY (PASS|SKIP)")) {
            Write-Host "WebShip survey: the Twinmotion fidelity survey did not finish (see above); the editor survey runs anyway." -ForegroundColor Yellow
        }
    } else {
        Write-Host "WebShip survey: intake.json has no Datasmith source; Twinmotion fidelity survey skipped."
    }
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
    # reads meshes + lightmap UVs through the geometry API; applies component overrides: no renderer
    "audit"     { $args2 = @("-run=pythonscript", "-script=$scripts/tm_audit.py", "-nullrhi"); $tag = "WEBSHIP_AUDIT" }
    # reads actors and tags, spawns NiagaraActors (no rendering): never fails for a missing Niagara system
    "effects"   { $args2 = @("-run=pythonscript", "-script=$scripts/tm_effects.py", "-nullrhi"); $tag = "WEBSHIP_EFFECTS" }
    "start"     { $args2 = @("-run=pythonscript", "-script=$scripts/tm_start.py", "-nullrhi"); $tag = "WEBSHIP_START" }
    "vr"        { $args2 = @("-run=pythonscript", "-script=$scripts/tm_vr.py", "-nullrhi"); $tag = "WEBSHIP_VR" }
    "ship"      { $args2 = @("-run=pythonscript", "-script=$scripts/tm_ship.py", "-nullrhi"); $tag = "WEBSHIP_SHIP" }
    "bake" {
        # the ship map when there is one (builds cook it), else the map
        $intakeJson = Get-Content (Join-Path (Split-Path $uproject) "WebShip\intake.json") -Raw -Encoding UTF8 | ConvertFrom-Json
        $map = if ($intakeJson.ship_map) { $intakeJson.ship_map } else { $intakeJson.map }
        # quality: -Quality, else intake.json "lighting": "bake_quality", else Medium for "bake": "fast", else Production
        $quality = if ($Quality) { $Quality } elseif ($intakeJson.lighting.bake_quality) { $intakeJson.lighting.bake_quality } elseif ($intakeJson.lighting.bake -eq "fast") { "Medium" } else { "Production" }   # "quest" and "final": Production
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
