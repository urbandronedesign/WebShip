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
    lighting   post-process, sun/sky (baked; intake lighting exterior_mode dynamic: no bake), bake volume  (webship\lighting.py)
               intake.json "lighting": {"hdri": true} = HDRI sky dome + sky light (baked only; webship\hdri.py)
    bake       interiors only: Lightmass bake, CPU, Production (30+ min); -Quality Preview|Medium|High|Production overrides
               GPU FIRST (bake, testbake, bakelayers): intake.json "lighting" "backend" absent or "auto" = GPU Lightmass
               when this machine can (an RTX card, the fixed plugin built or MSVC to build it), else CPU, with the reason
               printed; a size preflight first (reduced settings, or CPU when the scene is too big for the card), and a
               GPU bake that fails (crash, out of video memory, device removed, timeout, no proof) is re-baked on CPU,
               same map and quality. "gpu" forces GPU (no fallback), "cpu" forces CPU. What baked is recorded in
               intake.json "bake_backend". A GPU bake opens a GUI editor window (ray tracing needs a renderer) that
               closes itself; the first one builds WebShip's fixed GPU Lightmass plugin and writes DX12 / SM6 / ray
               tracing into DefaultEngine.ini (webship\gpu_bake.py, Tools\editor\tm_bake_gpu.py; Docs\PLAN_BAKE_AUDIT.md
               "GPU Lightmass backend" and "GPU first")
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
    refshots   NOT in "all", READ-ONLY: Unreal reference views for the three.js viewer (Tools\editor\tm_refshots.py;
               webship\refshots.py, Docs\VEGETATION.md "Plan item 9"). Renders the viewer's cameras with a SceneCapture2D
               under the static lighting as built (no bake, nothing saved): $env:WEBSHIP_REFSHOTS_VIEWS (the views),
               _OUT (the folder), _EXPOSURE (the viewer exposure), _SETTLE (captures at the map's own exposure).
    audit      bake audit, gate + auto-fix (Tools\editor\tm_audit.py; webship\bake_audit.py, bake_rules.py): applies every
               fix WebShip can make safely to the edit map, saves, re-audits, writes reports\bake_audit.md. Only problems
               the source must fix (Twinmotion / SketchUp / DCC: "Fix in the source") fail the step.
    density    NOT in "all": lightmap density equalisation (Tools\editor\tm_density.py; webship\lightmap_density.py). Measures
               every lightmapped component as the Lightmap Density view colours it (the engine's formula, per lightmap UV
               triangle), then sets each one's resolution so its median density sits on the target (the project's
               IdealLightMapDensity, 20 texels/m by default; profile / intake "lighting" "density_target"), within
               lightmap_min / max, the meshes' own min_lightmap_resolution and the texel budget (over it: the target is
               lowered and everything re-solved), re-measured, at most 6 passes. Components no single resolution can fix
               (uneven lightmap UVs) are listed; $env:WEBSHIP_DENSITY_REGEN = "1" regenerates their UVs and runs again.
               Saves the edit map -> reports\lightmap_density.md + intake.json steps.density. Run after audit, before bake.
    effects    Twinmotion particle + sound anchors (empty Actors tagged Twinmotion.ResourceID.*, classified from the .tm or by
               label): Niagara actors FX_<type>_<n> where the system exists, and WebShip\effects.json for the three.js viewer
               (Tools\editor\tm_effects.py; webship\effects.py). A missing Niagara system is reported, never a failure.
    start      start point below the camera in intake.json "start_camera" + default map      (webship\start.py)
    vr         VR game mode, variant set, NavMesh bounds over the play zone                   (webship\vr.py)
    ship       <map>_Ship = optimized copy of the edit map (instancing, merging) for builds + bake (webship\ship.py);
               used when intake.json "prep_stage" is "edit" (the edit map keeps every object). Re-run after edits.
  The Quest horizon (exteriors) needs the editor: py "<toolkit>/Tools/editor/tm_horizon.py".
  Each step writes <Project>\WebShip\reports\<step>.md and records itself in <Project>\WebShip\intake.json.

    all        every step after the import, in the order that works: plan, optimize, materials, impostors, lighting, audit,
               effects, start,
               vr, ship (only with intake.json "prep_stage": "edit"), bake and bakereport (skipped when lighting chose
               dynamic, i.e. exteriors). Stops at the first step that fails; resume with -From <step>.

.EXAMPLE
  .\tm-step.ps1 -Project D:\Projects\Desert -Step optimize
.EXAMPLE
  .\tm-step.ps1 -Project D:\Projects\Desert -Step all
  .\tm-step.ps1 -Project D:\Projects\Desert -Step all -From lighting    # resume after a failure
#>
param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [Parameter(Mandatory = $true)] [ValidateSet("survey", "plan", "optimize", "materials", "impostors", "lighting", "audit", "density", "effects", "bake", "bakereport", "start", "vr", "ship", "testbake", "testbake_gate", "bakelayers", "refshots", "gpuopen", "all")] [string] $Step,
    [ValidateSet("plan", "optimize", "materials", "impostors", "lighting", "audit", "effects", "start", "vr", "ship", "bake", "bakereport", "testbake", "testbake_gate")] [string] $From,
    [ValidateSet("Preview", "Medium", "High", "Production", "PathTraced")] [string] $Quality,   # with -Step bake / testbake / bakelayers: overrides intake.json lighting (bake_quality / test_quality) and the mode's default; PathTraced = GPU Lightmass without its irradiance cache (gpu_bake.QUALITY), Production for CPU Lightmass
    [string[]] $Compare,                 # with -Step testbake: two run numbers, e.g. 1,2 (no bake, just the comparison)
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
$uproject = if ($Project -like "*.uproject") { (Resolve-Path $Project).Path } else {
    (Get-ChildItem (Resolve-Path $Project).Path -Filter *.uproject | Select-Object -First 1).FullName }
if (-not $uproject) { throw "No .uproject in $Project" }
$name = [IO.Path]::GetFileNameWithoutExtension($uproject)
# The vr step builds the Unreal Quest app's game mode (WebShipXR classes). A project without WebShipXR (the WebXR
# (WebShip) template: three.js route only) has nothing for it to do: skipped with the reason, never a failure.
function Test-WebShipXR {
    try { $u = Get-Content -LiteralPath $uproject -Raw -Encoding UTF8 | ConvertFrom-Json } catch { return $true }
    return [bool](@($u.Plugins) | Where-Object { $_.Name -eq "WebShipXR" -and $_.Enabled })
}
if ($Step -eq "vr" -and -not (Test-WebShipXR)) {
    Write-Host "WEBSHIP_VR SKIP: $name does not use the WebShipXR plugin (a WebXR project: the three.js viewer has its own VR). Apply the Quest profile to build the Unreal Quest app."
    exit 0
}
# gpuopen (the panel's Bake card, GPU Lightmass, when the open editor has no GPU Lightmass): the panel saves and quits
# the editor, this step waits for it to close, then prepares GPU Lightmass and opens the editor again with it loaded
# (Install-GpuLightmass and the project settings, below: they are defined further down, so the step runs at the end).
if ($Step -eq "gpuopen") {
    for ($i = 0; $i -lt 120; $i++) {
        if (-not (Get-CimInstance Win32_Process -Filter "Name='UnrealEditor.exe'" | Where-Object { $_.CommandLine -like "*$name.uproject*" })) { break }
        if ($i -eq 0) { Write-Host "Waiting for the $name editor to close ..." }
        Start-Sleep -Seconds 1
    }
}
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

# The bake backend (webship\gpu_bake.py auto_choice): intake.json "lighting" "backend" absent / "auto" = GPU first (GPU
# Lightmass when this machine can: an RTX card, the engine's plugin, the fixed build or MSVC to build it), "gpu" / "cpu"
# forced. Returns {requested, backend (cpu | gpu), reason, gpu}. A typo raises in gpu_bake.py (no JSON line): thrown here.
function Get-BakeBackend {
    $py = Get-EnginePython $EngineDir
    $gb = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\gpu_bake.py"
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    # the WebShip checkout: Install-GpuLightmass builds the fixed plugin into its Intermediate folder
    $o = @(& $py $gb auto (Split-Path $uproject) $EngineDir (Split-Path $PSScriptRoot) 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference = $prevEap
    $line = $o | Where-Object { $_ -like "{*" } | Select-Object -Last 1
    if (-not $line) { throw "intake.json lighting.backend: $($o -join ' ')" }
    $bk = $line | ConvertFrom-Json
    Write-Host ("   bake backend: {0} Lightmass ({1}{2})" -f $bk.backend.ToUpper(), $(if ($bk.requested -eq "auto") { "auto: " } else { "" }), $bk.reason)
    return $bk
}

# The card's memory in use now (nvidia-smi, MB; the busiest card when there are several), $null without nvidia-smi.
# Sampled during a GPU bake: the peak goes to WebShip\reports\gpu_vram.jsonl, the calibration data of the size preflight.
function Get-VramUsedMb {
    if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) { return $null }
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $o = @(& nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits 2>$null | ForEach-Object { "$_".Trim() })
    $ErrorActionPreference = $prevEap
    $m = $o | Where-Object { $_ -match '^\d+$' } | ForEach-Object { [int]$_ } | Measure-Object -Maximum
    if ($m.Count) { return [int]$m.Maximum }
    return $null
}

# The CPU Lightmass -quality= for a WebShip quality: a GPU-only level (gpu_bake.CPU_QUALITY: PathTraced) builds at
# Production on CPU (the fallback, or a forced cpu backend), the same rule as gpu_bake.cpu_quality.
function Get-CpuQuality([string] $Q) { if ($Q -eq "PathTraced") { return "Production" } return $Q }

# Which backend produced the lightmaps, recorded in intake.json "bake_backend" "<step>" (gpu_bake.record_backend; bakereport
# copies the "bake" one into bake_last). k=v arguments: PS 5.1 mangles the quotes of a JSON argument to a native program.
function Save-BakeBackend([string] $StepName, $Bk, [string] $Used, [string] $Quality, [string] $MapPath) {
    $py = Get-EnginePython $EngineDir
    $gb = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\gpu_bake.py"
    $kv = @("requested=$($Bk.requested)", "chosen=$($Bk.backend)", "used=$Used", "quality=$Quality", "map=$MapPath",
            "reason=$(("$($Bk.reason)") -replace '"', "'")")
    $fb = ""
    if ($Used -eq "cpu" -and $Bk.backend -eq "gpu") { $fb = ("$script:GpuFail") -replace '"', "'"; $kv += "fallback=$fb" }
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $py $gb record (Split-Path $uproject) $StepName @kv 2>&1 | Out-Null
    $ErrorActionPreference = $prevEap
    Write-Host ("WEBSHIP_BAKE_BACKEND {0}: lightmaps baked by {1} Lightmass (requested {2}{3})" -f $StepName, $Used.ToUpper(), $Bk.requested, $(if ($fb) { "; GPU fell back: $fb" } else { "" }))
}

# GPU first: the GPU bake when the backend choice is gpu; returns "gpu" when it produced the lightmaps, "cpu" when the
# caller must bake on CPU (chosen, or the fallback: $script:GpuFail says why). Forced "gpu" never falls back: exit 1.
# Any throw on the GPU route (the plugin build, the project settings, another GPU bake on the card) is a fallback reason
# too: the owner's rule is that a bake never just dies.
function Invoke-GpuFirst([string] $MapPath, [string] $Quality, [string] $What, $Bk) {
    if ($Bk.backend -ne "gpu") { return "cpu" }
    $r = "FAIL"
    $script:GpuFail = ""
    try { $r = @(Invoke-GpuBake $MapPath $Quality $What -Forced:($Bk.requested -eq "gpu"))[-1] }
    catch { $script:GpuFail = "setup: $($_.Exception.Message)" }
    if ($r -eq "PASS") { return "gpu" }
    if ($Bk.requested -eq "gpu") {
        Write-Host "WebShip ${What}: GPU Lightmass failed ($script:GpuFail). The backend is forced to gpu (intake.json lighting.backend): no CPU fallback." -ForegroundColor Red
        exit 1
    }
    Write-Host "WebShip ${What}: GPU Lightmass did not produce the lightmaps ($script:GpuFail). Falling back to CPU Lightmass, same map, quality $Quality." -ForegroundColor Yellow
    return "cpu"
}

# GPU Lightmass bake of one map (webship\gpu_bake.py, Tools\editor\tm_bake_gpu.py). Not a commandlet: GPU Lightmass needs a
# ray-tracing renderer, so this opens a GUI editor (UnrealEditor.exe, not -Cmd) with DX12 + SM6 + ray tracing + the
# plugin forced for this session (command-line overrides; DefaultEngine.ini also gets DX12 / SM6 / ray tracing once, below).
# The map is opened by the command line (loading it from Python killed the editor on its world-leak check). The runner
# ticks until the bake ends, saves, and writes WEBSHIP_GPU_BAKE SAVED; then a fresh headless process loads the map from
# disk and counts its lightmapped components (Tools\editor\tm_bake_gpu_verify.py). Passes only on SAVED, a _BuiltData
# newer than the start, AND WEBSHIP_GPU_VERIFY PASS. Returns "PASS" or "FAIL" (callers take the last item: a stray output line must not turn a FAIL into a truthy array).
# The fixed GPU Lightmass plugin (webship\gpu_bake.py PATCHES: the 5.9 Launcher plugin crashes every bake in VoxelizeScene).
# Built once per engine install into <WebShip>\Intermediate\WebShipGPULightmass\GPULightmass (gitignored; ~1.5 min with
# RunUAT BuildPlugin), rebuilt when the engine's own plugin DLL is newer (an engine update). The project gets a junction
# Plugins\GPULightmass to it: a project plugin overrides the engine's of the same name, and it stays disabled (its
# descriptor) outside the bake session, which enables it with -EnablePlugins. Returns nothing; throws on failure.
# An engine with Epic's own fix (gpu_bake.upstream_fixed: the 5.9 hotfix CL 61469031) needs none of it: the junction is
# removed so the engine's plugin loads, and $script:GpuUpstream tells the bake not to look for the project copy.
$script:GpuUpstream = $false
function Install-GpuLightmass {
    $root = Join-Path (Split-Path $PSScriptRoot) "Intermediate\WebShipGPULightmass"
    $src = Join-Path $root "src"
    $pkg = Join-Path $root "GPULightmass"
    $dll = Join-Path $pkg "Binaries\Win64\UnrealEditor-GPULightmass.dll"
    $stampFile = Join-Path $pkg "WEBSHIP_GPULIGHTMASS_PATCH.txt"      # gpu_bake.PATCH_MARK
    $py = Get-EnginePython $EngineDir
    $gb = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\gpu_bake.py"
    $link = Join-Path (Split-Path $uproject) "Plugins\GPULightmass"
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $up = (@(& $py $gb upstream $EngineDir 2>&1 | ForEach-Object { "$_" }) | Select-Object -Last 1)
    $ErrorActionPreference = $prevEap
    if ($up -eq "fixed") {
        $script:GpuUpstream = $true
        $item = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
        if ($item -and $item.LinkType -eq "Junction") {
            cmd /c rmdir "$link" | Out-Null      # removes the link only, never the build it points to
            Write-Host "   GPU Lightmass: the engine's plugin has Epic's fix; removed WebShip's junction $link"
        }
        elseif ($item) { throw "$link is a real folder: remove or rename it (it would shadow the engine's GPU Lightmass)." }
        return
    }
    if ($up -ne "patch") { throw "GPU Lightmass: could not check the engine's plugin: $up" }
    # the build's stamp (gpu_bake.patch_stamp: sha256 of the patch + the engine plugin DLL's size and mtime): a changed
    # patch or an engine update rebuilds; so does a build without a stamp
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $stamp = (@(& $py $gb stamp $EngineDir 2>&1 | ForEach-Object { "$_" }) | Select-Object -Last 1)
    $ErrorActionPreference = $prevEap
    if ($stamp -notlike "patches=*") { throw "GPU Lightmass: could not compute the build stamp: $stamp" }
    $built = if (Test-Path $stampFile) { (Get-Content $stampFile -Raw).Trim() } else { "" }
    $stale = (-not (Test-Path $dll)) -or ($built -ne $stamp)
    if ($stale) {
        Write-Host "== GPU Lightmass: building the fixed plugin for this engine and patch (~2 min) ..."
        # BuildPlugin compiles C++: without the MSVC toolchain UAT fails deep in its log; say what to install instead
        $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
        $vc = if (Test-Path $vswhere) { @(& $vswhere -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath) } else { @() }
        if (-not $vc) { throw "GPU Lightmass: building WebShip's fixed plugin needs Visual Studio 2022 with the 'Game development with C++' workload (MSVC x64 tools); none found. Install it, or use the CPU backend." }
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $o = @(& $py $gb patch $EngineDir $src 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
        if ($code -eq 0) {
            if (Test-Path $pkg) { Remove-Item -Recurse -Force $pkg }
            $uat = Join-Path $EngineDir "Build\BatchFiles\RunUAT.bat"
            $b = @(& $uat BuildPlugin "-Plugin=$(Join-Path $src 'GPULightmass.uplugin')" "-Package=$pkg" -HostPlatforms=Win64 -TargetPlatforms=Win64 -Rocket 2>&1 | ForEach-Object { "$_" })
            $code = $LASTEXITCODE
        }
        $ErrorActionPreference = $prevEap
        if ($code -ne 0 -or -not (Test-Path $dll)) {
            throw "GPU Lightmass: patching or building the fixed plugin failed: $(($o + $b | Select-Object -Last 6) -join ' | ')"
        }
        # the package keeps a HostProject and Intermediate folder: not needed to load it
        Remove-Item -Recurse -Force (Join-Path $pkg "HostProject"), (Join-Path $pkg "Intermediate") -ErrorAction SilentlyContinue
        Set-Content -Path $stampFile -Value $stamp -Encoding ASCII
    }
    # Get-Item -Force sees a junction whose target is gone (Test-Path does not): a copy made from another WebShip
    # checkout, or a deleted worktree, leaves one; it is replaced by a link to this checkout's build
    $item = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
    if ($item) {
        if ($item.LinkType -ne "Junction") { throw "$link is a real folder, not WebShip's junction: remove or rename it (it would shadow the fixed GPU Lightmass)." }
        if (-not (Test-Path (Join-Path $link "GPULightmass.uplugin")) -or @($item.Target)[0].TrimEnd("\") -ne $pkg.TrimEnd("\")) { cmd /c rmdir "$link" | Out-Null }
    }
    if (-not (Test-Path $link)) {
        New-Item -ItemType Directory -Force (Split-Path $link) | Out-Null
        cmd /c mklink /J "$link" "$pkg" | Out-Null
        if (-not (Test-Path (Join-Path $link "GPULightmass.uplugin"))) { throw "GPU Lightmass: could not link $link to $pkg" }
    }
}

# gpuopen: GPU Lightmass ready (the fixed plugin linked, DX12 / SM6 / ray tracing in the project), then the editor opened
# on the map with it loaded for this session, so the panel's Bake card bakes there and the editor shows the progress.
function Open-GpuEditor([string] $MapPath) {
    Install-GpuLightmass
    $py = Get-EnginePython $EngineDir
    $gb = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\gpu_bake.py"
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $ens = @(& $py $gb ensure (Split-Path $uproject) 2>&1 | ForEach-Object { "$_" })
    $edArgs = @(& $py $gb args 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference = $prevEap
    $ensLine = $ens | Where-Object { $_ -match "^WEBSHIP_GPU_SETTINGS" } | Select-Object -Last 1
    if (-not $ensLine) { throw "GPU Lightmass project settings: $($ens -join ' ')" }
    Write-Host "   $ensLine (a changed setting recompiles the Windows shaders once: the first open takes longer)"
    $gui = Join-Path $EngineDir "Binaries\Win64\UnrealEditor.exe"
    $all = @("`"$uproject`"") + $(if ($MapPath) { @($MapPath) } else { @() }) + @("-nop4", "-DisablePlugins=Fab") + $edArgs
    Start-Process -FilePath $gui -ArgumentList $all | Out-Null
    Write-Host "WEBSHIP_GPUOPEN PASS: the $name editor is opening with GPU Lightmass. In the WebShip panel: Audits & Baking > Bake lighting."
}

# -Forced: the backend is forced to gpu, so a scene the size preflight finds too big bakes anyway (reduced settings).
# On "FAIL", $script:GpuFail holds "<class>: <reason>" (gpu_bake.classify_failure) for the CPU fallback's message.
function Invoke-GpuBake([string] $MapPath, [string] $Quality, [string] $What = "GPU bake", [switch] $Forced) {
    $script:GpuFail = ""
    # one GPU editor at a time on this machine (it takes the whole card; a second one would fight for VRAM)
    $other = Get-CimInstance Win32_Process -Filter "Name='UnrealEditor.exe'" | Where-Object { $_.CommandLine -like "*tm_bake_gpu.py*" }
    if ($other) { throw "A GPU Lightmass bake is already running (UnrealEditor pid $($other.ProcessId -join ', ')): one at a time." }
    Install-GpuLightmass
    $py = Get-EnginePython $EngineDir
    $gb = Join-Path $PSScriptRoot "..\Plugins\WebShip\Content\Python\webship\gpu_bake.py"
    $proj = Split-Path $uproject
    # the project's own settings (DX12, SM6 only, ray tracing: gpu_bake.PROJECT_INI), so a normal editor open can use GPU
    # Lightmass too; idempotent. The first editor open after a change recompiles the Windows shaders once. The command
    # line below still forces the same for this session (belt and braces).
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $ens = @(& $py $gb ensure $proj 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference = $prevEap
    $ensLine = $ens | Where-Object { $_ -match "^WEBSHIP_GPU_SETTINGS" } | Select-Object -Last 1
    if (-not $ensLine) { throw "GPU Lightmass project settings: $($ens -join ' ')" }
    Write-Host "   $ensLine"
    # the settings come from the size preflight (gpu_bake.preflight): for_project's, plus the reductions when the map's
    # last measured numbers (WebShip\reports\gpu_scene.json) do not fit the card's free memory now. Two lines: PREFLIGHT
    # {plan} then the settings JSON. "cpu" = too big even reduced: not even opened (unless forced); the session runs the
    # same check again on the live map before it launches (Tools\editor\tm_bake_gpu.py _preflight).
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $settings = @(& $py $gb preflight $proj $Quality $MapPath 2>&1 | ForEach-Object { "$_" })
    $setCode = $LASTEXITCODE
    $edArgs = @(& $py $gb args 2>&1 | ForEach-Object { "$_" })
    $ErrorActionPreference = $prevEap
    if ($setCode -ne 0 -or -not ($settings[-1] -like "{*")) { throw "GPU Lightmass settings: $($settings -join ' ')" }
    $pfLine = $settings | Where-Object { $_ -like "PREFLIGHT *" } | Select-Object -Last 1
    $pf = if ($pfLine) { $pfLine.Substring(10) | ConvertFrom-Json } else { $null }
    if ($pf) { Write-Host "   size preflight: $($pf.verdict): $($pf.reason)" }
    if ($pf -and $pf.verdict -eq "cpu" -and -not $Forced) {
        $script:GpuFail = "toobig: $($pf.reason)"
        return "FAIL"
    }
    $log = Join-Path $proj "Saved\Logs\$name.log"
    $built = Join-Path $proj ("Content\" + $MapPath.Substring(6).Replace("/", "\") + "_BuiltData.uasset")
    $timeoutMin = 240
    $gui = Join-Path $EngineDir "Binaries\Win64\UnrealEditor.exe"
    $script = (Join-Path $PSScriptRoot "editor\tm_bake_gpu.py").Replace("\", "/")
    $all = @("`"$uproject`"", $MapPath, "-ExecutePythonScript=`"$script`"", "-unattended", "-nop4", "-nosplash", "-DisablePlugins=Fab") + $edArgs
    Write-Host "== $What ($MapPath, $Quality, GPU Lightmass: an editor window opens and closes itself) ..."
    $t = Get-Date
    $env:WEBSHIP_GPU_MAP = $MapPath; $env:WEBSHIP_GPU_SETTINGS = $settings[-1]; $env:WEBSHIP_GPU_TIMEOUT_MIN = "$timeoutMin"
    if ($Forced) { $env:WEBSHIP_GPU_FORCED = "1" }
    # the card's memory, sampled every 5 s while the editor runs: the peak (minus the card before) is what the bake took,
    # recorded below for the size preflight's calibration (another program's use shows up too: "before" says how much)
    $vBefore = Get-VramUsedMb
    $vPeak = $vBefore
    $timedOut = $false
    try {
        $p = Start-Process -FilePath $gui -ArgumentList $all -PassThru
        # the runner has its own timeout; this one is for a hung process (driver reset, a modal dialog)
        $deadline = (Get-Date).AddMinutes($timeoutMin + 20)
        while (-not $p.WaitForExit(5000)) {
            $u = Get-VramUsedMb
            if ($null -ne $u -and ($null -eq $vPeak -or $u -gt $vPeak)) { $vPeak = $u }
            if ((Get-Date) -gt $deadline) {
                Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
                Write-Host "WebShip ${What}: the editor did not exit in $($timeoutMin + 20) min; stopped (pid $($p.Id))." -ForegroundColor Red
                $timedOut = $true
                break
            }
        }
    } finally { Remove-Item Env:WEBSHIP_GPU_SETTINGS, Env:WEBSHIP_GPU_TIMEOUT_MIN, Env:WEBSHIP_GPU_FORCED -ErrorAction SilentlyContinue }
    # the calibration record (gpu_vram.jsonl): before / peak from nvidia-smi, the session's own estimate from its PREFLIGHT line
    $sessionPf = if (Test-Path $log) { Select-String -Path $log -Pattern "WEBSHIP_GPU_BAKE PREFLIGHT \{" | Select-Object -Last 1 } else { $null }
    $sessionNeed = if ($sessionPf -and $sessionPf.Line -match '"need_mb": (\d+)') { $Matches[1] } else { "" }
    $sessionFree = if ($sessionPf -and $sessionPf.Line -match '"free_mb": (\d+)') { $Matches[1] } else { "" }
    if ($null -ne $vPeak) {
        Write-Host ("   WEBSHIP_GPU_VRAM peak {0} MB, {1} MB over the card before the session (in-session estimate {2} MB)" -f $vPeak, ($vPeak - $vBefore), $(if ($sessionNeed) { $sessionNeed } else { "n/a" }))
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        & $py $gb vram $proj "map=$MapPath" "quality=$Quality" "what=$What" "before_mb=$vBefore" "peak_mb=$vPeak" "session_free_mb=$sessionFree" "session_need_mb=$sessionNeed" "prelaunch_need_mb=$(if ($pf -and $pf.estimate) { $pf.estimate.need_mb })" "verdict=$(if ($pf) { $pf.verdict })" "minutes=$([int]((Get-Date) - $t).TotalMinutes)" "timed_out=$timedOut" 2>&1 | Out-Null
        $ErrorActionPreference = $prevEap
    }
    if ($timedOut) {
        Remove-Item Env:WEBSHIP_GPU_MAP -ErrorAction SilentlyContinue
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $script:GpuFail = (@(& $py $gb classify $log timeout 2>&1 | ForEach-Object { "$_" }) | Select-Object -Last 1)
        $ErrorActionPreference = $prevEap
        return "FAIL"
    }
    if (-not (Test-Path $log)) {
        Remove-Item Env:WEBSHIP_GPU_MAP -ErrorAction SilentlyContinue
        Write-Host "WebShip ${What}: the editor wrote no log ($log): it did not start." -ForegroundColor Red
        $script:GpuFail = "no_log: the editor did not start"
        return "FAIL"
    }
    # the fixed plugin, not the engine's (which crashes): the session must have loaded the project copy
    if (-not $script:GpuUpstream -and -not (Select-String -Path $log -Pattern "InternalLoadLibrary: 'GPULightmass' \('.*Plugins/GPULightmass/Binaries" -Quiet)) {
        Write-Host "WebShip ${What}: the session did not load the fixed GPU Lightmass from the project's Plugins\GPULightmass (see $log)." -ForegroundColor Red
    }
    $lines = @(Select-String -Path $log -Pattern "WEBSHIP_GPU_BAKE (SAVED|FAIL|STATS)|LogGPULightmass: Total lighting time" | ForEach-Object { $_.Line -replace '^\[[^\]]*\]\[[^\]]*\]', '' })
    $lines | ForEach-Object { Write-Host "   $_" }
    $fresh = (Test-Path $built) -and ((Get-Item $built).LastWriteTime -gt $t)
    if (($lines -match "WEBSHIP_GPU_BAKE (FAIL|TOOBIG)") -or -not ($lines -match "WEBSHIP_GPU_BAKE SAVED") -or -not $fresh) {
        Remove-Item Env:WEBSHIP_GPU_MAP -ErrorAction SilentlyContinue
        # why, from the log (gpu_bake.classify_failure: toobig, out_of_memory, device_lost, crash, runner, no_saved):
        # read now, before the verify session below would rotate this log away
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $script:GpuFail = (@(& $py $gb classify $log 2>&1 | ForEach-Object { "$_" }) | Select-Object -Last 1)
        $ErrorActionPreference = $prevEap
        Write-Host ("WebShip ${What}: failed ({0}; no WEBSHIP_GPU_BAKE SAVED, a FAIL line, or no fresh {1}). Log: {2}" -f $script:GpuFail, $built, $log) -ForegroundColor Red
        Write-Host "  A crash leaves a report in $(Join-Path $proj 'Saved\Crashes')." -ForegroundColor Red
        return "FAIL"
    }
    # the lightmaps from disk, in a fresh process (this session rotates the bake's log to a -backup- file; bakereport finds it)
    $stats = $lines | Where-Object { $_ -match "WEBSHIP_GPU_BAKE STATS" } | Select-Object -Last 1
    $env:WEBSHIP_GPU_BAKE_LIT = if ($stats -match '"lightmapped_components": (\d+)') { $Matches[1] } else { "1" }
    try {
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        & (Join-Path $EngineDir "Binaries\Win64\UnrealEditor-Cmd.exe") $uproject -run=pythonscript "-script=$(Join-Path $PSScriptRoot 'editor\tm_bake_gpu_verify.py')" -AllowCommandletRendering -unattended -nop4 -nosplash -DisablePlugins=Fab 2>&1 | Out-Null
        $ErrorActionPreference = $prevEap
    } finally { Remove-Item Env:WEBSHIP_GPU_MAP, Env:WEBSHIP_GPU_BAKE_LIT -ErrorAction SilentlyContinue }
    $v = Select-String -Path $log -Pattern "WEBSHIP_GPU_VERIFY (PASS|FAIL)" | Select-Object -Last 1
    if (-not $v -or $v.Line -notmatch "WEBSHIP_GPU_VERIFY PASS") {
        $vText = if ($v) { $v.Line -replace '^\[[^\]]*\]\[[^\]]*\]', '' } else { 'no WEBSHIP_GPU_VERIFY line' }
        Write-Host "WebShip ${What}: the lightmaps did not load back from disk: $vText. Log: $log" -ForegroundColor Red
        $script:GpuFail = "verify: $vText"
        return "FAIL"
    }
    Write-Host ("   {0}" -f ($v.Line -replace '^\[[^\]]*\]\[[^\]]*\]', ''))
    Write-Host ("   PASS in {0:N0} min" -f ((Get-Date) - $t).TotalMinutes)
    return "PASS"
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
        if ($s -eq "vr" -and -not (Test-WebShipXR)) {
            Write-Host "WebShip all: vr skipped (no WebShipXR in this project: the three.js WebXR route needs no Unreal VR setup)."; continue }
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
    $py = Get-EnginePython $EngineDir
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
    $py = Get-EnginePython $EngineDir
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
    # 2) bake the copy: GPU first (the bake step's rule: Invoke-GpuFirst), CPU when chosen or when the GPU bake failed
    $bk = Get-BakeBackend
    # the CPU reference bake (intake "lighting" "bake": "reference", Docs\PLAN_BLENDER_BAKE.md 6b): Lightmass's per-project
    # sample scales live only in Config\DefaultLightmass.ini, written for this bake and restored after it (testbake.py refini)
    $refIni = ($intakeJson.lighting.bake -eq "reference")
    if ($refIni) { & $py $tb refini write $proj 2>&1 | ForEach-Object { Write-Host "   $_" } }
    try {
        $used = @(Invoke-GpuFirst $copyMap $quality "bake the copy" $bk)[-1]
        if ($used -ne "gpu") {
            Invoke-TestBakeStep "bake the copy ($quality)" @("-run=resavepackages", "-buildlighting", "-quality=$(Get-CpuQuality $quality)", "-map=$($copyMap.Split('/')[-1])", "-allowcommandletrendering") "Success - " "Failure - |error code: -?[1-9]"
        }
    } finally {
        if ($refIni) { & $py $tb refini restore $proj 2>&1 | ForEach-Object { Write-Host "   $_" } }
    }
    Save-BakeBackend "testbake" $bk $used $quality $copyMap
    # ResavePackages says Success when it finds no map at all (SUITE_1, 2026-12-11: an unsaved copy): the proof is the built data
    $copyBuilt = Join-Path $proj ("Content\" + $copyMap.Substring(6).Replace("/", "\") + "_BuiltData.uasset")
    if (-not (Test-Path $copyBuilt)) { Write-Host "WebShip testbake: the bake left no $copyBuilt on disk: nothing was baked." -ForegroundColor Red; exit 1 }
    # 3) export the copy's lit scene to WebShip\three\testbake (the real scene.glb stays)
    # lightmaps-only: the scorer reads lightmaps + TEXCOORD_1 + the EPIC extension, never a material, and baking materials
    # was most of the export time (webship\gltf_bake.py). This glb is NOT a viewer scene.
    $env:WEBSHIP_MAP = $copyMap; $env:WEBSHIP_THREE_OUT = $tbOut; $env:WEBSHIP_GLTF_LIGHTMAPS_ONLY = "1"
    try { Invoke-TestBakeStep "export the lit scene (lightmaps only)" @("-run=pythonscript", "-script=$scripts/ws_gltf.py", "-AllowCommandletRendering") "WEBSHIP_GLTF PASS" "WEBSHIP_GLTF FAIL" }
    finally { Remove-Item Env:WEBSHIP_MAP, Env:WEBSHIP_THREE_OUT, Env:WEBSHIP_GLTF_LIGHTMAPS_ONLY -ErrorAction SilentlyContinue }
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
    $py = Get-EnginePython $EngineDir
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
    # GPU first, per layer (Invoke-GpuFirst); after a fallback the remaining layers bake on CPU (no second failed GPU try
    # per layer), and the layers baked before it on GPU are named: mixed backends light a little differently
    $script:LayerBk = Get-BakeBackend
    $script:LayerGpuDone = @()
    $tAll = Get-Date
    Write-Host "WebShip bakelayers: $name, $copyMap at $quality quality, $($script:LayerBk.backend) Lightmass first (the real map is not touched; the copy stays on disk)"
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
        # 2) bake the copy: GPU first (Invoke-GpuFirst), CPU when chosen or after a GPU failure, the quality above
        $used = @(Invoke-GpuFirst $copyMap $quality "${Id}: bake" $script:LayerBk)[-1]
        if ($used -eq "gpu") { $script:LayerGpuDone += $Id }
        else {
            if ($script:LayerBk.backend -eq "gpu") {
                # the fallback: CPU from here on; record it, and say which layers are GPU-baked
                Save-BakeBackend "bakelayers" $script:LayerBk "cpu" $quality $copyMap
                if ($script:LayerGpuDone.Count) { Write-Host "WebShip bakelayers: layers $($script:LayerGpuDone -join ', ') were baked on GPU, the rest on CPU (they light slightly differently: re-run bakelayers with intake.json lighting.backend cpu for one backend)." -ForegroundColor Yellow }
                $script:LayerBk = [pscustomobject]@{ requested = $script:LayerBk.requested; backend = "cpu"; reason = "GPU fell back on layer ${Id}: $script:GpuFail"; gpu = $null }
            }
            Invoke-LayerStep "${Id}: bake ($quality)" @("-run=resavepackages", "-buildlighting", "-quality=$(Get-CpuQuality $quality)", "-map=$($copyMap.Split('/')[-1])", "-allowcommandletrendering") "Success - " "Failure - |error code: -?[1-9]"
        }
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
    if ($script:LayerBk.backend -eq "gpu") { Save-BakeBackend "bakelayers" $script:LayerBk "gpu" $quality $copyMap }
    "bakelayers: {0} bakes in {1:N0} min. The viewer switches them on the menu's Lights page (V), or ?lights=<group>:0,<group>:0.5" -f (1 + $ids.Count + $scen.Count), ((Get-Date) - $tAll).TotalMinutes
    if ($scen.Count) { "Lighting scenarios: the menu's Scenes page, or ?scene=<id> ({0})" -f (@($scen | ForEach-Object { $_.id }) -join ", ") }
    exit 0
}

if ($Step -eq "survey") {
    # The fidelity half needs no editor (plain Python over the .udatasmith XML and the .tm SQLite): run it first, so a
    # project whose editor survey fails still gets it. Skipped for a project that was not imported from a Datasmith file.
    $intakeJson = Get-Content (Join-Path (Split-Path $uproject) "WebShip\intake.json") -Raw -Encoding UTF8 -ErrorAction SilentlyContinue | ConvertFrom-Json
    if ($intakeJson.source) {
        $py = Get-EnginePython $EngineDir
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

if ($Step -eq "gpuopen") { Open-GpuEditor $env:WEBSHIP_GPU_MAP; exit 0 }

$editor = Join-Path $EngineDir "Binaries\Win64\UnrealEditor-Cmd.exe"
$scripts = Join-Path $PSScriptRoot "editor"
# -DisablePlugins=Fab: the launcher rewrote the Fab plugin DLLs with a BuildId that does not match the engine (2026-12-11), and
# UnrealEditor-Cmd then exits before any script runs. Fab is the marketplace browser: nothing headless needs it.
# r.MeshCardRepresentation=0: Lumen's mesh cards are built in the background from meshes the step is changing, and that crashed
# optimize at random (access violation under FCardRepresentationAsyncQueue, 2026-12-23 and 12-30). Baked scenes never use them.
$common = @("-unattended", "-nop4", "-nosplash", "-DisablePlugins=Fab",
            "-ini:Engine:[/Script/Engine.RendererSettings]:r.MeshCardRepresentation=0")
switch ($Step) {
    "survey"    { $args2 = @("-run=pythonscript", "-script=$scripts/tm_survey.py", "-nullrhi"); $tag = "WEBSHIP_SURVEY" }
    "plan"      { $args2 = @("-run=pythonscript", "-script=$scripts/tm_plan.py", "-nullrhi"); $tag = "WEBSHIP_PLAN" }
    "optimize"  { $args2 = @("-run=pythonscript", "-script=$scripts/tm_prep.py", "-nullrhi"); $tag = "WEBSHIP_PREP" }
    # compiling materials needs a renderer: no -nullrhi
    "materials" { $args2 = @("-run=pythonscript", "-script=$scripts/tm_materials.py", "-AllowCommandletRendering"); $tag = "WEBSHIP_MATERIALS" }
    # captures the plants: needs a renderer
    "impostors" { $args2 = @("-run=pythonscript", "-script=$scripts/tm_impostors.py", "-AllowCommandletRendering"); $tag = "WEBSHIP_IMPOSTORS" }
    # read-only captures of the viewer's cameras: needs a renderer
    "refshots"  { $args2 = @("-run=pythonscript", "-script=$scripts/tm_refshots.py", "-AllowCommandletRendering"); $tag = "WEBSHIP_REFSHOTS" }
    # the HDRI sky dome compiles a material: needs a renderer
    "lighting"  { $args2 = @("-run=pythonscript", "-script=$scripts/tm_lighting.py", "-AllowCommandletRendering"); $tag = "WEBSHIP_LIGHTING" }
    # reads meshes + lightmap UVs through the geometry API; applies component overrides: no renderer
    "audit"     { $args2 = @("-run=pythonscript", "-script=$scripts/tm_audit.py", "-nullrhi"); $tag = "WEBSHIP_AUDIT" }
    # reads lightmap UVs through the geometry API, writes component overrides (and repacks meshes): no renderer
    "density"   { $args2 = @("-run=pythonscript", "-script=$scripts/tm_density.py", "-nullrhi"); $tag = "WEBSHIP_DENSITY" }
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
        # GPU first (Invoke-GpuFirst): GPU Lightmass in its own editor session and PASS rule (Invoke-GpuBake); when the
        # choice is CPU, or the GPU bake failed and the backend is not forced, the CPU path below runs, unchanged
        $bakeBk = Get-BakeBackend
        $t0 = Get-Date
        if (@(Invoke-GpuFirst $map $quality "bake" $bakeBk)[-1] -eq "gpu") {
            Save-BakeBackend "bake" $bakeBk "gpu" $quality $map
            "bake (GPU Lightmass) took {0:N0} min. Next: -Step bakereport" -f ((Get-Date) - $t0).TotalMinutes
            exit 0
        }
        $args2 =@("-run=resavepackages", "-buildlighting", "-quality=$(Get-CpuQuality $quality)", "-map=$($map.Split('/')[-1])", "-allowcommandletrendering")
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
# the CPU bake passed: record it (chosen, forced, or the fallback after a failed GPU bake: $script:GpuFail says why)
if ($Step -eq "bake" -and $bakeBk) { Save-BakeBackend "bake" $bakeBk "cpu" $quality $map }
