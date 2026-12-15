<#
.SYNOPSIS
  WebShip three.js / WebXR: export a map for the three.js viewer, preview it in a browser or on the Quest.

.DESCRIPTION
  Export = the five read-only exporters headless (collision, lit scene with lightmaps, probes, lights, tour), then
  (intake.json "lighting" baker "cycles": a Blender scene lit by Cycles, Docs/PLAN_BLENDER_BAKE.md C3) the Cycles lightmaps
  (cyclesmaps: Blender bakes again when the .blend or the job changed, then cycles_lightmaps.mjs encodes the atlases into
  Unreal's HQ lightmap format and swaps them into scene.glb, the Unreal export kept as scene_lightmass.glb), the
  lightmap denoiser (denoise: denoise_lightmaps.mjs, Open Image Denoise + chart dilation on scene.glb, which keeps the
  export as scene_raw.glb; dilation only without oidnDenoise.exe; intake.json "web" denoise false restores the export), the
  lightmap scorer (audit: lightmap_audit.mjs, a measurement of the lit scene: WebShip\three\lightmap_audit.json and
  reports\bake_quality.md; a FAIL there does not stop the steps after it), a Blender scene's reflection probes (blenderprobes:
  blender_probes.py + Tools\blender\probes_blend.py -> probes_blender.json + probes_blender\, Docs/PLAN_BLENDER_BAKE.md L5; SKIP
  otherwise), a Blender scene's vegetation irradiance volume (vegvolume: veg_volume.py + Tools\blender\vegvolume_blend.py ->
  vegetation.json + vegetation\volume.bin, and the plants' per-vertex sky occlusion written into scene.glb by veg_vertex.mjs,
  Docs/PLAN_BLENDER_BAKE.md X2; SKIP otherwise), the Blender look (look: look_export.py, a Blender
  scene's display transform as look.json + look_lut.png, Docs/PLAN_BLENDER_BAKE.md L1; SKIP otherwise), then the GPU compression (compress.mjs), then
  the rooms (rooms: rooms_export.mjs, the rooms found in collision.glb and named after what stands in them -> rooms.json for
  the viewer's Rooms list, <Project>\WebShip\rooms.json renames; a check picture in WebShip\reports\rooms.png), then
  (opt-in: -Only impostors, or intake.json "web" impostors true; needs Chrome + puppeteer-core) the foliage impostor atlases
  (impostors: impostor_bake.mjs -> scene_c\impostors\ + scene_c\impostors.json), then (optional, needs Chrome + puppeteer-core) screenshots of the export in headless
  Chrome (shots: tests\visual\shots.mjs -> <Project>\WebShip\three\shots\<date>\, compare two runs with compare.mjs). Files go to <Project>\WebShip\three\; a summary to export.json + ExportReport.txt
  there. The exporters read the map from disk: save it first. Works with the project's editor open (read-only).

  Map: -Map, else intake.json "ship_map", else intake.json "map", else the project's GameDefaultMap.
  The map must be baked (Build > Lighting) for lightmaps.

.EXAMPLE
  .\export-all.ps1 -Project E:\UE5Projects\SUITE_1                    # export everything + compress
  .\export-all.ps1 -Project ... -Only gltf,compress                    # some steps only
  .\export-all.ps1 -Project ... -Serve                                 # export, then open it in the browser
  .\export-all.ps1 -Project ... -ServeOnly                             # just serve the last export
  .\export-all.ps1 -Project ... -ServeOnly -Quest                      # serve + adb reverse: Quest Browser -> localhost
  .\export-all.ps1 -Project ... -ServeOnly -Lan                        # serve over HTTPS on the network: no adb needed
#>
param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [string] $Map,
    [string[]] $Only,                    # collision, gltf, cyclesmaps, denoise, audit, probes, blenderprobes, vegvolume, lights, tour, look, audio, compress, rooms, impostors, shots
                                         # (default: all but impostors, which runs by default only with intake.json "web" impostors true,
                                         # and cyclesmaps, only with intake.json "lighting" baker "cycles")
    [switch] $Serve,                     # after the export: serve and open the browser
    [switch] $ServeOnly,                 # no export: serve the last one
    [switch] $Quest,                     # with -Serve / -ServeOnly: adb reverse so the Quest Browser opens localhost
    [switch] $Lan,                       # with -Serve / -ServeOnly: HTTPS on this PC's network address (serve_https.py),
                                         # so the Quest Browser gets WebXR without adb; not with -Quest
    [int] $Port = 8960,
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

if ($Project -like "*.uproject") { $UProject = (Resolve-Path $Project).Path }
else { $UProject = (Get-ChildItem (Resolve-Path $Project).Path -Filter *.uproject | Select-Object -First 1).FullName }
if (-not $UProject) { throw "No .uproject found for $Project" }
$ProjectDir = Split-Path -Parent $UProject
$ProjectName = [IO.Path]::GetFileNameWithoutExtension($UProject)
$ThreeTools = $PSScriptRoot
$WebShipDir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$EditorDir  = Join-Path $WebShipDir "Tools\editor"
$Out        = Join-Path $ProjectDir "WebShip\three"
$LogDir     = Join-Path $ProjectDir "Saved\WebShip\Logs"
$UE         = Join-Path $EngineDir "Binaries\Win64\UnrealEditor-Cmd.exe"
. (Join-Path (Split-Path $PSScriptRoot) "install\machine.ps1")    # Get-EnginePython
$Python     = Get-EnginePython $EngineDir
New-Item -ItemType Directory -Force $Out, $LogDir | Out-Null

function Get-MapToExport {
    if ($Map) { return $Map }
    $intake = Join-Path $ProjectDir "WebShip\intake.json"
    if (Test-Path $intake) {
        $j = Get-Content $intake -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($j.ship_map) { return $j.ship_map }
        if ($j.map) { return $j.map }
    }
    $m = Select-String -Path (Join-Path $ProjectDir "Config\DefaultEngine.ini") -Pattern '^GameDefaultMap=(.+)$' | Select-Object -First 1
    if ($m) { return ($m.Matches[0].Groups[1].Value.Trim() -replace '\.[^/]+$', '') }
    throw "No map: pass -Map /Game/... (no intake.json map and no GameDefaultMap)"
}

function Invoke-Exporter([string] $Name, [string] $Script, [string] $Tag, [string[]] $Flags) {
    $log = Join-Path $LogDir ("three-{0}-{1:yyyyMMdd-HHmmss}.log" -f $Name, (Get-Date))
    Write-Host ""
    Write-Host "== $Name  (log: $log)"
    $t0 = Get-Date
    $argList = @("`"$UProject`"", "-run=pythonscript", "-script=`"$(Join-Path $EditorDir $Script)`"",
                 "-unattended", "-nop4", "-nosplash", "-DisablePlugins=Fab", "-abslog=`"$log`"") + $Flags   # Fab: see tm-step.ps1
    # -abslog: the engine writes its full log there (stdout misses the Python lines)
    $p = Start-Process -FilePath $UE -ArgumentList $argList -NoNewWindow -PassThru -Wait `
        -RedirectStandardOutput "$log.stdout" -RedirectStandardError "$log.err"
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    $line = Select-String -Path $log -Pattern "$Tag (PASS|FAIL)" | Select-Object -Last 1
    $ok = $line -and $line.Line -match "$Tag PASS"
    $text = if ($line) { ($line.Line -replace "^.*?$Tag (PASS|FAIL) ", '') } else { "no result line (exit code $($p.ExitCode)): see the log" }
    Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
    return [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
}

function Stop-ThreeServers {
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" |
        Where-Object { ($_.CommandLine -like "*three*serve.py*" -or $_.CommandLine -like "*three*serve_https.py*") -and
                       $_.CommandLine -like "*--port $Port*" } |
        ForEach-Object { Write-Host "Stopping the old viewer server (pid $($_.ProcessId))"; Stop-Process -Id $_.ProcessId -Force }
}

function Start-Viewer {
    if (-not (Test-Path (Join-Path $Out "collision.glb"))) { throw "Nothing exported yet for this project ($Out). In the editor: WebShip > Export for three.js / WebXR." }
    Stop-ThreeServers
    if ($Lan) {
        if ($Quest) { throw "-Lan and -Quest are two ways to the same thing: pick one (-Lan needs no adb)." }
        # serve_https.py makes / reuses the certificate and prints the https://<address>:<port>/ to type in the
        # headset. No desktop browser is opened: on this PC the plain preview (without -Lan) has no warning page.
        $srv = Start-Process -FilePath $Python -ArgumentList @("-u", "`"$(Join-Path $ThreeTools 'serve_https.py')`"",
            "--project", "`"$ProjectDir`"", "--port", $Port) -NoNewWindow -PassThru
        Wait-Process -Id $srv.Id
        return
    }
    $url = "http://127.0.0.1:$Port/"
    if ($Quest) {
        $sdk = [Environment]::GetEnvironmentVariable("ANDROID_HOME", "User")
        $adb = Join-Path $sdk "platform-tools\adb.exe"
        $serial = $env:ANDROID_SERIAL
        if (-not $serial) {
            $devs = cmd /c "`"$adb`" devices 2>&1" | Where-Object { $_ -match "^(\S+)\s+device$" } | ForEach-Object { ($_ -split '\s+')[0] }
            $serial = @($devs)[0]
        }
        if (-not $serial) { throw "No Quest in adb devices (developer mode, USB or Wi-Fi adb: see USER_GUIDE 4.1)" }
        $r = cmd /c "`"$adb`" -s $serial reverse tcp:$Port tcp:$Port 2>&1"
        if ($LASTEXITCODE -ne 0) { throw "adb reverse failed: $r" }
        Write-Host ""
        Write-Host "Quest ($serial): open the Browser in the headset and go to  http://localhost:$Port/  then press ENTER VR."
    }
    $srv = Start-Process -FilePath $Python -ArgumentList @("-u", "`"$(Join-Path $ThreeTools 'serve.py')`"",
        "--project", "`"$ProjectDir`"", "--port", $Port) -NoNewWindow -PassThru
    for ($i = 0; $i -lt 50; $i++) {
        try { Invoke-WebRequest "$url" -UseBasicParsing -TimeoutSec 1 | Out-Null; break } catch { Start-Sleep -Milliseconds 200 }
    }
    if (-not $Quest) { Start-Process $url }
    Wait-Process -Id $srv.Id                              # serve.py prints the URL and "close this window to stop"
}

if ($ServeOnly) { Start-Viewer; exit 0 }

# ---------------------------------------------------------------------------------------------- export
$AllSteps = @("collision", "gltf", "cyclesmaps", "denoise", "audit", "probes", "blenderprobes", "vegvolume", "lights", "tour", "look", "audio", "compress", "rooms", "impostors", "shots")
# impostors (Docs/VEGETATION.md plan item 7) is opt-in until the viewer draws them: it adds ~19 MB to Serre_GRP01's scene_c
# cyclesmaps (Docs/PLAN_BLENDER_BAKE.md C3) runs by default only when intake.json "lighting" "baker" is "cycles" (the
# default baker stays "lightmass" until the owner flips it after C8)
$steps = $AllSteps | Where-Object { $_ -notin "impostors", "cyclesmaps" }
$baker = "lightmass"
$intakeFile = Join-Path $ProjectDir "WebShip\intake.json"
if (Test-Path $intakeFile) {
    $ji = Get-Content $intakeFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($ji.lighting -and ($ji.lighting.PSObject.Properties.Name -contains "baker") -and ("$($ji.lighting.baker)".ToLower() -eq "cycles")) { $baker = "cycles" }
    $want = @($AllSteps | Where-Object { $_ -ne "impostors" -and ($_ -ne "cyclesmaps" -or $baker -eq "cycles") })
    if ($ji.web -and ($ji.web.PSObject.Properties.Name -contains "impostors") -and ($ji.web.impostors -eq $true)) { $want += "impostors" }
    $steps = $AllSteps | Where-Object { $_ -in $want }
}
if ($Only) { $steps = $Only | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ } }
$bad = @($steps | Where-Object { $_ -notin $AllSteps })   # check the step names before anything else (F16)
if ($bad) { throw "Unknown step '$($bad -join "', '")'. Steps: $($AllSteps -join ', ')." }
$MapPath = Get-MapToExport
$env:WEBSHIP_MAP = $MapPath
Write-Host "WebShip three.js export: $ProjectName, map $MapPath"
Write-Host "Steps: $($steps -join ', ')   Output: $Out"
$editorOpen = Get-CimInstance Win32_Process -Filter "Name like 'UnrealEditor%'" |
    Where-Object { $_.CommandLine -like "*$ProjectName.uproject*" -and $_.CommandLine -notmatch '-run=' }
if ($editorOpen) { Write-Host "The project's editor is open: fine (the exports only read), but unsaved changes aren't exported." }

$report = [ordered]@{ project = $ProjectDir; map = $MapPath; started = (Get-Date).ToString("s"); steps = [ordered]@{} }
$prev = Join-Path $Out "export.json"
if ($Only -and (Test-Path $prev)) {   # a partial run keeps the other steps' last results (same map only)
    $old = Get-Content $prev -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($old.map -eq $MapPath -and $old.steps) {
        foreach ($p in $old.steps.PSObject.Properties) { if ($p.Name -notin $steps) { $report.steps[$p.Name] = $p.Value } }
    }
}
$failed = @()
$def = @{
    collision = @("ws_collision.py", "WEBSHIP_COLLISION", @("-nullrhi"))
    gltf      = @("ws_gltf.py", "WEBSHIP_GLTF", @("-AllowCommandletRendering"))
    probes    = @("ws_probes.py", "WEBSHIP_PROBES", @("-nullrhi"))
    lights    = @("ws_lights.py", "WEBSHIP_LIGHTS", @("-nullrhi"))
    tour      = @("ws_tour.py", "WEBSHIP_TOUR", @("-nullrhi"))      # cameras -> tour.json; a FAIL stops nothing else
}
foreach ($s in $steps) {
    if ($def.ContainsKey($s)) {
        $d = $def[$s]
        $r = Invoke-Exporter $s $d[0] $d[1] $d[2]
        # a Cycles bake holds every lamp, the sun and the world: lights.json marks them baked, so the viewer does not add
        # a Movable sun (an exterior profile lights the Unreal level dynamically) on top of the lightmaps (cyclesmaps.py lights)
        if ($s -eq "lights" -and $r.ok -and $baker -eq "cycles") {
            $ll = & $Python (Join-Path $ThreeTools "cyclesmaps.py") lights "$ProjectDir" | Where-Object { "$_" -match '^CYCLESMAPS_LIGHTS ' } | Select-Object -Last 1
            if ($ll) { Write-Host "   Cycles: $(("$ll" -replace '^CYCLESMAPS_LIGHTS ', ''))"; Add-Content -Path $r.log -Value "$ll" }
        }
        $report.steps[$s] = $r
        if (-not $r.ok) { $failed += $s; if ($s -in "collision", "gltf") { break } }
    }
    elseif ($s -eq "cyclesmaps") {
        # Cycles lightmaps (Docs/PLAN_BLENDER_BAKE.md C3). cyclesmaps.py plan reads intake.json (baker, the .blend, the job
        # from "lighting" "cycles") and says whether <Project>\WebShip\cycles\bake.json is stale (no bake yet, the .blend or
        # the job changed); then Blender bakes (Tools\blender\bake_blend.py, -b -Y: an untrusted .blend runs no script),
        # then cycles_lightmaps.mjs pairs the placements with scene.glb's nodes (cyclesmaps.py match), encodes the atlases
        # into Unreal's HQ lightmap format and swaps them in. Unmatched nodes keep their Lightmass lightmap (listed in
        # three\cyclesmaps.json). Baker "lightmass" (asked for with -Only): a scene.glb swapped earlier is put back.
        # A FAIL marks the step; the steps after it run on scene.glb as it is.
        if (-not (Test-Path (Join-Path $Out "scene.glb"))) { Write-Host "== cyclesmaps: no scene.glb, skipped"; continue }
        $log = Join-Path $LogDir ("three-cyclesmaps-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== cyclesmaps  (log: $log)"
        $t0 = Get-Date
        $ok = $false; $text = ""
        $planLine = & $Python (Join-Path $ThreeTools "cyclesmaps.py") plan "$ProjectDir" | Where-Object { "$_" -match '^CYCLESMAPS_PLAN ' } | Select-Object -Last 1
        Add-Content -Path $log -Value "$planLine"
        if (-not $planLine) { $text = "cyclesmaps.py plan printed nothing (engine Python: $Python)" }
        else {
            $plan = ("$planLine" -replace '^CYCLESMAPS_PLAN ', '') | ConvertFrom-Json
            if ($plan.baker -ne "cycles") {
                Push-Location $ThreeTools
                cmd /c "node cycles_lightmaps.mjs `"$ProjectDir`" --restore >> `"$log`" 2>&1"
                Pop-Location
                $ok = $true; $text = "baker is $($plan.baker) (intake.json lighting.baker): Lightmass lightmaps kept"
            }
            elseif ($plan.problems -and @($plan.problems).Count) { $text = (@($plan.problems) -join "; ") }
            else {
                $bakeOk = $true
                if ($plan.stale) {
                    if (-not $plan.blender) { $bakeOk = $false; $text = "no Blender 4.2+ found (machine.json blender_exe or Program Files)" }
                    else {
                        Write-Host "   Cycles bake: $($plan.stale) -> Blender $($plan.blender)"
                        $blog = "$log.blender"
                        $bp = Start-Process -FilePath $plan.blender -ArgumentList @("-b", "-Y", "`"$($plan.blend)`"", "--python",
                            "`"$(Join-Path $WebShipDir 'Tools\blender\bake_blend.py')`"", "--", "`"$($plan.job)`"") -NoNewWindow -PassThru -Wait `
                            -RedirectStandardOutput $blog -RedirectStandardError "$blog.err"
                        $bl = Select-String -Path $blog -Pattern "WEBSHIP_BLENDER_LIGHTBAKE (PASS|FAIL)" | Select-Object -Last 1
                        Add-Content -Path $log -Value "$($bl.Line)"
                        if ($bl -and $bl.Line -match "WEBSHIP_BLENDER_LIGHTBAKE PASS") {
                            & $Python (Join-Path $ThreeTools "cyclesmaps.py") stamp "$ProjectDir" | Add-Content -Path $log
                            Write-Host ("   Cycles bake PASS in {0} s" -f [int]((Get-Date) - $t0).TotalSeconds)
                        } else {
                            $bakeOk = $false
                            $text = "Cycles bake: " + $(if ($bl) { $bl.Line -replace '^.*?WEBSHIP_BLENDER_LIGHTBAKE (PASS|FAIL) ', '' } else { "no result line (exit code $($bp.ExitCode)): see $blog" })
                        }
                    }
                } else { Write-Host "   Cycles bake is current ($($plan.bake_dir)\bake.json)" }
                if ($bakeOk) {
                    Push-Location $ThreeTools
                    cmd /c "node cycles_lightmaps.mjs `"$ProjectDir`" --python `"$Python`" >> `"$log`" 2>&1"
                    $code = $LASTEXITCODE
                    Pop-Location
                    $line = Select-String -Path $log -Pattern "WEBSHIP_CYCLESMAPS (PASS|FAIL)" | Select-Object -Last 1
                    $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_CYCLESMAPS PASS")
                    $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_CYCLESMAPS (PASS|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
                }
            }
        }
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["cyclesmaps"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "cyclesmaps" }
    }
    elseif ($s -eq "blenderprobes") {
        # Blender's reflection probes (Docs/PLAN_BLENDER_BAKE.md L5): blender_probes.py plan says whether the scene came
        # from Blender (else SKIP) and whether three\probes_blender.json is stale (none yet, the .blend or the job changed);
        # then Blender (Tools\blender\probes_blend.py, -b -Y) places the probes (the scene's light probe objects, else
        # one per room found in the geometry) and, with intake.json lighting.baker "cycles" (or lighting.probes.bake),
        # renders a Cycles panorama per probe into three\probes_blender\. The viewer reads them beside probes.json.
        $log = Join-Path $LogDir ("three-blenderprobes-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        $t0 = Get-Date
        $ok = $false; $text = ""
        $planLine = & $Python (Join-Path $ThreeTools "blender_probes.py") plan "$ProjectDir" | Where-Object { "$_" -match '^BLENDERPROBES_PLAN ' } | Select-Object -Last 1
        if (-not $planLine) { $text = "blender_probes.py plan printed nothing (engine Python: $Python)" }
        else {
            $plan = ("$planLine" -replace '^BLENDERPROBES_PLAN ', '') | ConvertFrom-Json
            if ($plan.skip) { Write-Host "== blenderprobes: $($plan.skip), skipped"; continue }
            Write-Host ""
            Write-Host "== blenderprobes  (log: $log)"
            Add-Content -Path $log -Value "$planLine"
            if ($plan.problems -and @($plan.problems).Count) { $text = (@($plan.problems) -join "; ") }
            elseif (-not $plan.stale) { $ok = $true; $text = "current (three\probes_blender.json)" }
            elseif (-not $plan.blender) { $text = "no Blender 4.2+ found (machine.json blender_exe or Program Files)" }
            else {
                Write-Host "   probes: $($plan.stale) -> Blender $($plan.blender)"
                $blog = "$log.blender"
                $bp = Start-Process -FilePath $plan.blender -ArgumentList @("-b", "-Y", "`"$($plan.blend)`"", "--python",
                    "`"$(Join-Path $WebShipDir 'Tools\blender\probes_blend.py')`"", "--", "`"$($plan.job)`"") -NoNewWindow -PassThru -Wait `
                    -RedirectStandardOutput $blog -RedirectStandardError "$blog.err"
                $bl = Select-String -Path $blog -Pattern "WEBSHIP_BLENDER_PROBES (PASS|FAIL)" | Select-Object -Last 1
                Add-Content -Path $log -Value "$($bl.Line)"
                if ($bl -and $bl.Line -match "WEBSHIP_BLENDER_PROBES PASS") {
                    & $Python (Join-Path $ThreeTools "blender_probes.py") stamp "$ProjectDir" | Add-Content -Path $log
                    $ok = $true
                }
                $text = if ($bl) { $bl.Line -replace '^.*?WEBSHIP_BLENDER_PROBES (PASS|FAIL) ', '' } else { "no result line (exit code $($bp.ExitCode)): see $blog" }
            }
        }
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["blenderprobes"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "blenderprobes" }
    }
    elseif ($s -eq "vegvolume") {
        # The plants' irradiance volume (Docs/PLAN_BLENDER_BAKE.md X2): veg_volume.py plan says whether the scene came from
        # Blender (else SKIP) and whether Blender must bake again (no vegetation.json yet, the .blend, the job or the plant
        # meshes of scene.glb changed) or only the per-vertex occlusion must go back into a rewritten scene.glb; then Blender
        # (Tools\blender\vegvolume_blend.py, -b -Y) bakes the probe grid (three\vegetation.json + vegetation\volume.bin) and
        # each plant mesh's sky occlusion (cycles\veg\vertex_ao.*), and veg_vertex.mjs writes it into scene.glb (_WS_VEGAO).
        # After gltf / cyclesmaps (both rewrite scene.glb), before compress.
        $log = Join-Path $LogDir ("three-vegvolume-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        $t0 = Get-Date
        $ok = $false; $text = ""
        $planLine = & $Python (Join-Path $ThreeTools "veg_volume.py") plan "$ProjectDir" | Where-Object { "$_" -match '^VEGVOLUME_PLAN ' } | Select-Object -Last 1
        if (-not $planLine) { $text = "veg_volume.py plan printed nothing (engine Python: $Python)" }
        else {
            $plan = ("$planLine" -replace '^VEGVOLUME_PLAN ', '') | ConvertFrom-Json
            if ($plan.skip) { Write-Host "== vegvolume: $($plan.skip), skipped"; continue }
            Write-Host ""
            Write-Host "== vegvolume  (log: $log)"
            Add-Content -Path $log -Value "$planLine"
            $inject = [bool]$plan.inject
            if ($plan.problems -and @($plan.problems).Count) { $text = (@($plan.problems) -join "; ") }
            elseif (-not $plan.stale -and -not $inject) { $ok = $true; $text = "current (three\vegetation.json, scene.glb has the occlusion)" }
            elseif ($plan.stale -and -not $plan.blender) { $text = "no Blender 4.2+ found (machine.json blender_exe or Program Files)" }
            else {
                $baked = $true
                if ($plan.stale) {
                    Write-Host "   vegetation: $($plan.stale) -> Blender $($plan.blender)"
                    $blog = "$log.blender"
                    $bp = Start-Process -FilePath $plan.blender -ArgumentList @("-b", "-Y", "`"$($plan.blend)`"", "--python",
                        "`"$(Join-Path $WebShipDir 'Tools\blender\vegvolume_blend.py')`"", "--", "`"$($plan.job)`"") -NoNewWindow -PassThru -Wait `
                        -RedirectStandardOutput $blog -RedirectStandardError "$blog.err"
                    $bl = Select-String -Path $blog -Pattern "WEBSHIP_BLENDER_VEGVOLUME (PASS|FAIL)" | Select-Object -Last 1
                    Add-Content -Path $log -Value "$($bl.Line)"
                    $baked = [bool]($bl -and $bl.Line -match "WEBSHIP_BLENDER_VEGVOLUME PASS")
                    $text = if ($bl) { $bl.Line -replace '^.*?WEBSHIP_BLENDER_VEGVOLUME (PASS|FAIL) ', '' } else { "no result line (exit code $($bp.ExitCode)): see $blog" }
                } else { Write-Host "   vegetation: $($plan.inject)"; $text = "volume current" }
                if ($baked) {
                    Push-Location $ThreeTools
                    $vv = cmd /c "node veg_vertex.mjs `"$($plan.three)`" `"$($plan.work)`" 2>&1"
                    Pop-Location
                    Add-Content -Path $log -Value $vv
                    $vl = $vv | Where-Object { $_ -match "WEBSHIP_VEGVERTEX (PASS|FAIL)" } | Select-Object -Last 1
                    if ($vl -and $vl -match "WEBSHIP_VEGVERTEX PASS") {
                        & $Python (Join-Path $ThreeTools "veg_volume.py") stamp "$ProjectDir" | Add-Content -Path $log
                        $ok = $true
                    }
                    $text += "; vertex occlusion: " + $(if ($vl) { $vl -replace '^.*?WEBSHIP_VEGVERTEX (PASS|FAIL) ', '' } else { "no result (see the log)" })
                }
            }
        }
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["vegvolume"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "vegvolume" }
    }
    elseif ($s -eq "denoise") {
        # lightmap denoising + chart dilation on scene.glb, before the audit (the score is of what ships) and compress.
        # node finds Open Image Denoise itself (WEBSHIP_OIDN, %LOCALAPPDATA%\WebShip\oidn-*, PATH); without it the step
        # still runs and only dilates the charts. intake.json "web" denoise false: no denoising, and a scene.glb an
        # earlier run denoised is put back to the export (scene_raw.glb, --restore). A FAIL marks the step; the next
        # steps still run on scene.glb as it is.
        if (-not (Test-Path (Join-Path $Out "scene.glb"))) { Write-Host "== denoise: no scene.glb, skipped"; continue }
        if ($dynamicLit) {
            Write-Host ""; Write-Host "== denoise: skipped (dynamic lighting: no lightmaps)"
            $report.steps["denoise"] = [ordered]@{ ok = $true; seconds = 0; result = "skipped: dynamic lighting (no lightmaps)"; log = $null }
            continue
        }
        $intake = Join-Path $ProjectDir "WebShip\intake.json"
        $flags = ""
        $forced = $false
        if (Test-Path $intake) {
            $j = Get-Content $intake -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($j.web -and ($j.web.PSObject.Properties.Name -contains "denoise") -and ($j.web.denoise -eq $false)) { $flags = " --restore" }
            if ($j.web -and ($j.web.PSObject.Properties.Name -contains "denoise") -and ($j.web.denoise -eq $true)) { $forced = $true }
        }
        # Cycles lightmaps are denoised in the bake (OpenImageDenoise in UV space, fill, seam stitch): a second pass only
        # when "web" denoise is true
        if ($baker -eq "cycles" -and -not $forced -and -not $flags) {
            Write-Host ""; Write-Host "== denoise: skipped (Cycles lightmaps are denoised in the bake; intake.json web denoise true to run it)"
            $report.steps["denoise"] = [ordered]@{ ok = $true; seconds = 0; result = "skipped: Cycles lightmaps (denoised in the bake)"; log = $null }
            continue
        }
        $log = Join-Path $LogDir ("three-denoise-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== denoise$(if ($flags) { ' (off in intake.json: restore the export)' })  (log: $log)"
        $t0 = Get-Date
        Push-Location $ThreeTools
        cmd /c "node denoise_lightmaps.mjs `"$ProjectDir`"$flags > `"$log`" 2>&1"
        $code = $LASTEXITCODE
        Pop-Location
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        $line = Select-String -Path $log -Pattern "WEBSHIP_DENOISE (PASS|FAIL)" | Select-Object -Last 1
        $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_DENOISE PASS")
        $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_DENOISE (PASS|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["denoise"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "denoise" }
    }
    elseif ($s -eq "audit") {
        if ($dynamicLit) {
            Write-Host ""; Write-Host "== audit: skipped (dynamic lighting: no lightmaps)"
            $report.steps["audit"] = [ordered]@{ ok = $true; seconds = 0; result = "skipped: dynamic lighting (no lightmaps)"; log = $null }
            continue
        }
        # a measurement of the bake as exported (compress.mjs re-encodes the lightmaps, so this reads scene.glb, not scene_c).
        # A FAIL marks the step failed but the next steps still run: the scene is exportable whatever the score says.
        if (-not (Test-Path (Join-Path $Out "scene.glb"))) { Write-Host "== audit: no scene.glb, skipped"; continue }
        $log = Join-Path $LogDir ("three-audit-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== audit  (log: $log)"
        $t0 = Get-Date
        Push-Location $ThreeTools
        cmd /c "node lightmap_audit.mjs `"$ProjectDir`" > `"$log`" 2>&1"
        $code = $LASTEXITCODE
        Pop-Location
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        $line = Select-String -Path $log -Pattern "WEBSHIP_LMAUDIT (PASS|FAIL)" | Select-Object -Last 1
        $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_LMAUDIT PASS")
        $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_LMAUDIT (PASS|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["audit"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "audit" }
    }
    elseif ($s -eq "look") {
        # the Blender look (look_export.py, Docs/PLAN_BLENDER_BAKE.md L1): a Blender scene's sidecar look row + its display LUT
        # (made by the Blender export) -> three\look.json + look_lut.png; the viewer then tone maps as Blender displays,
        # not with ACES. Not a Blender scene, or a sidecar without a look: SKIP (a stale look.json is removed).
        $log = Join-Path $LogDir ("three-look-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== look  (log: $log)"
        $t0 = Get-Date
        & $Python (Join-Path $ThreeTools "look_export.py") "$ProjectDir" *> $log
        $code = $LASTEXITCODE
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        $line = Select-String -Path $log -Pattern "WEBSHIP_LOOK (PASS|SKIP|FAIL)" | Select-Object -Last 1
        $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_LOOK (PASS|SKIP)")
        $skip = $line -and ($line.Line -match "WEBSHIP_LOOK SKIP")
        $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_LOOK (PASS|SKIP|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        Write-Host ("   {0} in {1} s: {2}" -f $(if (-not $ok) { "FAIL" } elseif ($skip) { "SKIP" } else { "PASS" }), $secs, $text)
        $report.steps["look"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "look" }
    }
    elseif ($s -eq "audio") {
        # the ambient sounds of effects.json (Twinmotion sound anchors): each referenced WAV encoded once to mono Ogg Opus through
        # ffmpeg (PATH, $env:FFMPEG or a known install; without it the WAVs ship as they are, with a WARN) into three\audio\ +
        # audio.json (audio_export.mjs). No sounds = SKIP (and a stale audio folder is removed). A FAIL stops nothing else.
        $log = Join-Path $LogDir ("three-audio-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== audio  (log: $log)"
        $t0 = Get-Date
        Push-Location $ThreeTools
        cmd /c "node audio_export.mjs `"$ProjectDir`" > `"$log`" 2>&1"
        $code = $LASTEXITCODE
        Pop-Location
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        $line = Select-String -Path $log -Pattern "WEBSHIP_AUDIO (PASS|SKIP|FAIL)" | Select-Object -Last 1
        $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_AUDIO (PASS|SKIP)")
        $skip = $line -and ($line.Line -match "WEBSHIP_AUDIO SKIP")
        $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_AUDIO (PASS|SKIP|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        Write-Host ("   {0} in {1} s: {2}" -f $(if (-not $ok) { "FAIL" } elseif ($skip) { "SKIP" } else { "PASS" }), $secs, $text)
        $report.steps["audio"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "audio" }
    }
    elseif ($s -eq "compress") {
        if (-not (Test-Path (Join-Path $Out "scene.glb"))) { Write-Host "== compress: no scene.glb, skipped"; continue }
        $log = Join-Path $LogDir ("three-compress-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== compress  (log: $log)"
        $t0 = Get-Date
        Push-Location $ThreeTools
        cmd /c "node compress.mjs `"$ProjectDir`" > `"$log`" 2>&1"
        $code = $LASTEXITCODE
        Pop-Location
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        # scene_c/ (scene.gltf + .bin parts + textures; compress.mjs) or the old single scene_c.glb (--glb)
        $c = Join-Path $Out "scene_c\scene.gltf"
        if (-not (Test-Path $c)) { $c = Join-Path $Out "scene_c.glb" }
        $ok = ($code -eq 0) -and (Test-Path $c) -and ((Get-Item $c).LastWriteTime -gt $t0)
        $cmb = if (Test-Path (Join-Path $Out "scene_c")) { ((Get-ChildItem (Join-Path $Out "scene_c") -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB } elseif (Test-Path $c) { (Get-Item $c).Length / 1MB } else { 0 }
        $pages = (Select-String -Path $log -Pattern '^GitHub Pages: (.*)$' | Select-Object -Last 1)
        $text = if ($ok) { "{0:N1} MB -> {1:N1} MB" -f ((Get-Item (Join-Path $Out "scene.glb")).Length / 1MB), $cmb }
                elseif ($code -eq 3) { "over the GitHub Pages limits: " + ((Select-String -Path $log -Pattern '^OVER ' | ForEach-Object { $_.Line }) -join " | ") }
                else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        if ($ok -and $pages) { $text += "; " + $pages.Matches[0].Groups[1].Value }
        # quality tiers (intake web tiers: true) and the profile's web budgets: reported, never a failure (compress.mjs only WARNs)
        $tiers = (Select-String -Path $log -Pattern '^tiers: (.*)$' | Select-Object -Last 1)
        $bud = (Select-String -Path $log -Pattern '^budgets \((.*)$' | Select-Object -Last 1)
        if ($ok -and $tiers) { $text += "; tiers: " + $tiers.Matches[0].Groups[1].Value }
        if ($ok -and $bud) { $text += "; budgets (" + $bud.Matches[0].Groups[1].Value }
        # scale check (scale_check.mjs): every named node's world box and every material's world area against scene.glb. The
        # guard this step lacked: Serre_GRP01 shipped socket props 15-20x too big (a primitive shared by two meshes through
        # the merge, quantized for one). A FAIL fails the step; the offenders are in the log.
        if ($ok) {
            Push-Location $ThreeTools
            $glbArg = if ($c -like "*scene_c.glb") { "--glb scene_c.glb" } else { "" }
            $sc = cmd /c "node scale_check.mjs `"$ProjectDir`" $glbArg 2>&1"
            Pop-Location
            Add-Content -Path $log -Value $sc
            $scLine = $sc | Where-Object { $_ -match "WEBSHIP_SCALECHECK (PASS|FAIL)" } | Select-Object -Last 1
            if (-not ($scLine -and $scLine -match "WEBSHIP_SCALECHECK PASS")) {
                $ok = $false
                $text += "; scale check: " + $(if ($scLine) { $scLine -replace "^.*?WEBSHIP_SCALECHECK (PASS|FAIL) ", '' } else { "no result (see the log)" })
            } else { $text += "; scale check PASS" }
        }
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["compress"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "compress" }
    }
    elseif ($s -eq "rooms") {
        # the viewer's Rooms list (rooms_export.mjs, Docs/THREE_VIEWER.md "Rooms"): the walkable floor of collision.glb split into
        # rooms at walls and doorways, each named after what stands in it (scene.glb's node / mesh / material names), a standing
        # point the teleport accepts and a facing; the owner's <Project>\WebShip\rooms.json renames, moves, hides or adds rooms.
        # -> three\rooms.json (+ reports\rooms.png, a top view to check). No collision.glb: SKIP. A FAIL stops nothing else.
        $log = Join-Path $LogDir ("three-rooms-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== rooms  (log: $log)"
        $t0 = Get-Date
        $png = Join-Path $ProjectDir "WebShip\reports\rooms.png"
        Push-Location $ThreeTools
        cmd /c "node rooms_export.mjs `"$ProjectDir`" --png `"$png`" > `"$log`" 2>&1"
        $code = $LASTEXITCODE
        Pop-Location
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        $line = Select-String -Path $log -Pattern "WEBSHIP_ROOMS (PASS|SKIP|FAIL)" | Select-Object -Last 1
        $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_ROOMS (PASS|SKIP)")
        $skip = $line -and ($line.Line -match "WEBSHIP_ROOMS SKIP")
        $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_ROOMS (PASS|SKIP|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        Write-Host ("   {0} in {1} s: {2}" -f $(if (-not $ok) { "FAIL" } elseif ($skip) { "SKIP" } else { "PASS" }), $secs, $text)
        $report.steps["rooms"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "rooms" }
    }
    elseif ($s -eq "impostors") {
        # foliage impostor atlases (impostor_bake.mjs, Docs/VEGETATION.md plan item 7): renders each plant species of scene_c in
        # headless Chrome into hemi-octahedral albedo + normal atlases (KTX2) and writes scene_c\impostors.json. Only adds
        # files to scene_c (compress re-creates the folder, so this runs after it). A FAIL marks the step; nothing stops.
        $chrome = @($env:CHROME_PATH, "C:\Program Files\Google\Chrome\Application\chrome.exe", "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe") |
            Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
        if (-not $chrome -or -not (Test-Path (Join-Path $ThreeTools "node_modules\puppeteer-core"))) { Write-Host "== impostors: no Chrome or no puppeteer-core, skipped"; continue }
        if (-not (Test-Path (Join-Path $Out "scene_c\scene.gltf"))) { Write-Host "== impostors: no scene_c\scene.gltf (run compress first), skipped"; continue }
        $log = Join-Path $LogDir ("three-impostors-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== impostors  (log: $log)"
        $t0 = Get-Date
        Push-Location $ThreeTools
        cmd /c "node impostor_bake.mjs `"$ProjectDir`" > `"$log`" 2>&1"
        $code = $LASTEXITCODE
        Pop-Location
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        $line = Select-String -Path $log -Pattern "WEBSHIP_IMPOSTORS (PASS|FAIL)" | Select-Object -Last 1
        $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_IMPOSTORS PASS")
        $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_IMPOSTORS (PASS|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["impostors"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "impostors" }
    }
    elseif ($s -eq "shots") {
        # visual regression shots: optional, only with Chrome + puppeteer-core installed (npm install in Tools\three). A view with
        # console errors makes it FAIL; nothing stops (it is the last step). Compare two runs: npm run compare -- <dirA> <dirB>.
        $chrome = @($env:CHROME_PATH, "C:\Program Files\Google\Chrome\Application\chrome.exe", "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe") |
            Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
        if (-not $chrome -or -not (Test-Path (Join-Path $ThreeTools "node_modules\puppeteer-core"))) { Write-Host "== shots: no Chrome or no puppeteer-core, skipped"; continue }
        if (-not (Test-Path (Join-Path $Out "scene_c\scene.gltf")) -and -not (Test-Path (Join-Path $Out "scene.glb"))) { Write-Host "== shots: no scene, skipped"; continue }
        $log = Join-Path $LogDir ("three-shots-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
        Write-Host ""
        Write-Host "== shots  (log: $log)"
        $t0 = Get-Date
        Push-Location $ThreeTools
        cmd /c "node tests\visual\shots.mjs `"$ProjectDir`" > `"$log`" 2>&1"
        $code = $LASTEXITCODE
        Pop-Location
        $secs = [int]((Get-Date) - $t0).TotalSeconds
        $line = Select-String -Path $log -Pattern "WEBSHIP_SHOTS (PASS|FAIL)" | Select-Object -Last 1
        $ok = ($code -eq 0) -and $line -and ($line.Line -match "WEBSHIP_SHOTS PASS")
        $text = if ($line) { ($line.Line -replace "^.*?WEBSHIP_SHOTS (PASS|FAIL) ", '') } else { "exit code ${code}: " + ((Get-Content $log -Tail 3) -join " | ") }
        Write-Host ("   {0} in {1} s: {2}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $secs, $text)
        $report.steps["shots"] = [ordered]@{ ok = [bool]$ok; seconds = $secs; result = $text; log = $log }
        if (-not $ok) { $failed += "shots" }
    }
    else { throw "Unknown step '$s' ($($AllSteps -join ', '))" }
}

# effects.json (tm-step effects: Twinmotion particle + sound anchors) travels with the export, next to lights.json. It is
# written to <Project>\WebShip\ by the effects step, not by an exporter here, so it is only copied (when "lights" runs).
$fx = Join-Path $ProjectDir "WebShip\effects.json"
if (($steps -contains "lights") -and (Test-Path $fx)) { Copy-Item $fx (Join-Path $Out "effects.json") -Force }

# credits.json (Sketchfab attribution: tm_intake writes it from the .udatasmith into <Project>\WebShip\) travels the same way.
# CC-BY needs the author named, so it is copied whenever the lights or tour step runs; no file = no Credits page.
$cr = Join-Path $ProjectDir "WebShip\credits.json"
if ((($steps -contains "lights") -or ($steps -contains "tour")) -and (Test-Path $cr)) { Copy-Item $cr (Join-Path $Out "credits.json") -Force }

$report.finished = (Get-Date).ToString("s")
$report.ok = ($failed.Count -eq 0) -and -not ($report.steps.Values | Where-Object { -not $_.ok })
$report.files = [ordered]@{}
foreach ($f in "collision.glb", "scene.glb", "scene_raw.glb", "scene_lightmass.glb", "scene_c.glb", "probes.json", "probes_blender.json", "lights.json", "effects.json", "tour.json", "rooms.json", "look.json", "credits.json") {
    $p = Join-Path $Out $f
    if (Test-Path $p) { $report.files[$f] = [ordered]@{ mb = [math]::Round((Get-Item $p).Length / 1MB, 1); time = (Get-Item $p).LastWriteTime.ToString("s") } }
}
$au = Join-Path $Out "audio"
if (Test-Path (Join-Path $au "audio.json")) {
    $sum = (Get-ChildItem $au -Recurse -File | Measure-Object Length -Sum).Sum
    $report.files["audio"] = [ordered]@{ mb = [math]::Round($sum / 1MB, 1); time = (Get-Item (Join-Path $au "audio.json")).LastWriteTime.ToString("s") }
}
$sc = Join-Path $Out "scene_c"
if (Test-Path (Join-Path $sc "scene.gltf")) {
    $sum = (Get-ChildItem $sc -Recurse -File | Measure-Object Length -Sum).Sum
    $report.files["scene_c"] = [ordered]@{ mb = [math]::Round($sum / 1MB, 1); time = (Get-Item (Join-Path $sc "scene.gltf")).LastWriteTime.ToString("s") }
}
$report | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $Out "export.json") -Encoding UTF8
$lines = @("WebShip three.js export: $ProjectName, map $MapPath, $($report.finished)")
foreach ($k in $report.steps.Keys) { $lines += ("{0,-10} {1}  {2} s  {3}" -f $k, $(if ($report.steps[$k].ok) { "PASS" } else { "FAIL" }), $report.steps[$k].seconds, $report.steps[$k].result) }
$lines | Set-Content (Join-Path $Out "ExportReport.txt") -Encoding UTF8
Write-Host ""
$lines | ForEach-Object { Write-Host $_ }
if ($failed) { Write-Host ""; Write-Host "FAILED: $($failed -join ', ')"; exit 1 }
Write-Host ""
Write-Host "Export OK. Preview: WebShip > three.js > Preview in browser (or -ServeOnly)."
if ($Serve -or $Quest -or $Lan) { Start-Viewer }
