<#
.SYNOPSIS
  The machine self-test: a project from the installed WebXR (WebShip) template, baked and exported to the three.js /
  WebXR viewer, end to end, on THIS machine. The same test on every PC: same scene, same steps, one result file.

.DESCRIPTION
  The template's starter map (Tools\template\make_start_map.py) is a small pavilion of engine shapes under the "day" sky as
  a GROUND-PROJECTED HDRI backdrop. Here it goes through what a real scene does:

    1 project   <Out>\WSSelfTest from the template the engine shows in its Project Browser (<Engine>\..\Templates\
                TP_WebXR_BP; else the toolkit's built one), copied as the Project Browser does (TemplateDefs.ini's
                FilesToIgnore / FoldersToIgnore, the .uproject renamed). WebShip comes from the engine plugin, as for a
                user; without one (a git checkout) the project links the toolkit's plugin (install-into-project.ps1).
                The project is marked not fresh (no welcome dialog in the GPU bake's editor window) and its intake.json
                gets "map": /Game/Maps/Start. A previous run's project is replaced.
    2 bake      tm-step.ps1 -Step bake -Quality Preview (-Quality to change): GPU Lightmass first, CPU when the machine
                cannot (the same choice and fallback as a real bake; what ran is in the result).
    3 export    Tools\three\export-all.ps1: collision, lit scene, lightmaps, probes, lights + the backdrop, compression,
                rooms, screenshots when Chrome is there (export.json, ExportReport.txt).
    4 report    tm-step.ps1 -Step bakereport (bake log + lightmap score).
    5 result    <Out>\selftest.json {host, date, versions, backend, minutes per step, export steps, sizes, pass} and one
                line WEBSHIP_SELFTEST PASS|FAIL (exit 0 / 1). doctor.py --machine puts it in the machine report.

  Default <Out>: <data_root>\machines\selftest\<computer> (machine.json), so a shared data_root collects every PC's
  result next to its machine report. Close every Unreal editor using that project first. Takes a few minutes; a GPU
  bake opens an editor window that closes itself.

.PARAMETER Quality   bake quality: Preview (default), Medium, High, Production
.PARAMETER Template  the template folder (default: the engine's, else the toolkit's)
.PARAMETER Out       where the test project and selftest.json go
.PARAMETER Serve     after a PASS, open the export in the browser (export-all.ps1 -ServeOnly)

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Test-WebShipMachine.ps1
  powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Test-WebShipMachine.ps1 -Serve
#>
[CmdletBinding()]
param(
    [ValidateSet("Preview", "Medium", "High", "Production")] [string] $Quality = "Preview",
    [string] $Template,
    [string] $Out,
    [string] $EngineDir,
    [switch] $Serve
)
$ErrorActionPreference = "Stop"
$script:result = $null
trap {
    Write-Host ""
    Write-Host "WebShip self-test: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host ("  (at {0} line {1})" -f (Split-Path -Leaf $_.InvocationInfo.ScriptName), $_.InvocationInfo.ScriptLineNumber) -ForegroundColor DarkGray
    Write-Host "WEBSHIP_SELFTEST FAIL: $($_.Exception.Message)"
    exit 1
}
$Toolkit = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
. (Join-Path $PSScriptRoot "machine.ps1")
$M = Get-WebShipMachine
if (-not $EngineDir) { $EngineDir = $M.engine_dir }
if (-not $Out) { $Out = Join-Path (Join-Path $M.data_root "machines\selftest") $env:COMPUTERNAME }
$Name = "WSSelfTest"
$Project = Join-Path $Out $Name
$Uproject = Join-Path $Project "$Name.uproject"
$Tools = Join-Path $Toolkit "Tools"

function Read-Json([string] $Path) {
    try { return (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json) } catch { return $null }
}
function Write-JsonNoBom([string] $Path, $Object) {
    # never Set-Content -Encoding UTF8 (a BOM): the Python and Node readers of these files must get plain UTF-8
    [IO.File]::WriteAllText($Path, ($Object | ConvertTo-Json -Depth 8), (New-Object Text.UTF8Encoding($false)))
}
function Invoke-Step([string] $What, [string] $Script, [string[]] $ScriptArgs) {
    # a child PowerShell (the step scripts end with exit): its output shown indented, the exit code and minutes returned
    Write-Host ""
    Write-Host "== $What" -ForegroundColor White
    $t0 = Get-Date
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & powershell -NoProfile -ExecutionPolicy Bypass -File $Script @ScriptArgs 2>&1 | ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    $min = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)
    Write-Host ("   {0} in {1} min" -f $(if ($code -eq 0) { "PASS" } else { "FAIL (exit $code)" }), $min) -ForegroundColor $(if ($code -eq 0) { "Green" } else { "Red" })
    return [ordered]@{ ok = ($code -eq 0); exit = $code; minutes = $min }
}

# ---------------------------------------------------------------- 1. the project
$cands = @()
if ($Template) { $cands += $Template }
else { $cands += @((Join-Path (Split-Path $EngineDir -Parent) "Templates\TP_WebXR_BP"), (Join-Path $Toolkit "Templates\TP_WebXR_BP"), (Join-Path $Tools "template\out\TP_WebXR_BP")) }
$tpl = $cands | Where-Object { Test-Path -LiteralPath (Join-Path $_ "Content\Maps\Start.umap") } | Select-Object -First 1
if (-not $tpl) { throw "no WebXR template with Content\Maps\Start.umap in: $($cands -join ', '). Run Install-WebShip.ps1 first (or Tools\template\build_template.py in a git checkout)." }
if (-not (Test-Path -LiteralPath (Join-Path $EngineDir "Build\Build.version"))) { throw "no Unreal Engine in $EngineDir (pass -EngineDir, or run Install-WebShip.ps1)" }
$busy = Get-CimInstance Win32_Process -Filter "Name='UnrealEditor.exe' OR Name='UnrealEditor-Cmd.exe'" | Where-Object { $_.CommandLine -like "*$Name.uproject*" }
if ($busy) { throw "an Unreal editor has $Name open (pid $(@($busy)[0].ProcessId)): close it first" }

Write-Host "WebShip machine self-test  host=$env:COMPUTERNAME  quality=$Quality"
Write-Host "  template   $tpl"
Write-Host "  project    $Project"
if (Test-Path -LiteralPath $Project) {
    $link = Join-Path $Project "Plugins\WebShip"          # a junction: removed as a link, never followed
    if (Test-Path -LiteralPath $link) { cmd /c rmdir "$link" | Out-Null }
    Remove-Item -LiteralPath $Project -Recurse -Force
}
New-Item -ItemType Directory -Force $Project | Out-Null
# the Project Browser's copy rules for this template (TemplateDefs.ini): Media\ and the template's own files stay out
& robocopy $tpl $Project /E /XD (Join-Path $tpl "Media") /XF "TP_WebXR_BP.uproject" "TemplateDefs.ini" "Manifest.json" "contents.txt" ".webship-version" /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy $tpl -> $Project failed (exit $LASTEXITCODE)" }
Copy-Item -LiteralPath (Join-Path $tpl "TP_WebXR_BP.uproject") -Destination $Uproject
$enginePlugin = Join-Path $EngineDir "Plugins\Marketplace\WebShip\WebShip.uplugin"
$pluginFrom = "engine plugin"
if (-not (Test-Path -LiteralPath $enginePlugin)) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Tools "install-into-project.ps1") -Project $Project | Out-Null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $Project "Plugins\WebShip\WebShip.uplugin"))) { throw "no engine plugin and install-into-project.ps1 could not link the toolkit's" }
    $pluginFrom = "toolkit (linked: no engine plugin)"
}
$marker = Join-Path $Project "WebShip\template.json"
$m = Read-Json $marker; if (-not $m) { $m = [pscustomobject]@{} }
$m | Add-Member -Force NoteProperty fresh $false
$m | Add-Member -Force NoteProperty first_import "selftest"
Write-JsonNoBom $marker $m
$intakeFile = Join-Path $Project "WebShip\intake.json"
$intake = Read-Json $intakeFile; if (-not $intake) { $intake = [pscustomobject]@{} }
$intake | Add-Member -Force NoteProperty map "/Game/Maps/Start"
Write-JsonNoBom $intakeFile $intake
Write-Host "  WebShip    from the $pluginFrom"

$res = [ordered]@{
    host = $env:COMPUTERNAME; date = (Get-Date).ToString("s"); quality = $Quality; template = $tpl; project = $Project
    webship = (Read-Json (Join-Path $Toolkit "Plugins\WebShip\WebShip.uplugin")).VersionName; plugin_from = $pluginFrom
    engine = $null; steps = [ordered]@{}; export = $null; backend = $null; ok = $false
}
$bv = Read-Json (Join-Path $EngineDir "Build\Build.version")
if ($bv) { $res.engine = "{0}.{1}.{2} CL {3}" -f $bv.MajorVersion, $bv.MinorVersion, $bv.PatchVersion, $bv.Changelist }

# ---------------------------------------------------------------- 2-4. bake, export, bake report
$step = Join-Path $Tools "tm-step.ps1"
$res.steps.bake = Invoke-Step "bake ($Quality)" $step @("-Project", $Uproject, "-Step", "bake", "-Quality", $Quality, "-EngineDir", $EngineDir)
if ($res.steps.bake.ok) {
    $res.steps.export = Invoke-Step "three.js export" (Join-Path $Tools "three\export-all.ps1") @("-Project", $Uproject, "-EngineDir", $EngineDir)
    $res.steps.bakereport = Invoke-Step "bake report" $step @("-Project", $Uproject, "-Step", "bakereport", "-EngineDir", $EngineDir)
}

# ---------------------------------------------------------------- 5. result
$intake = Read-Json $intakeFile
# intake.json keeps the backend per step: bake_backend.bake {requested, chosen, used, ...}
if ($intake -and $intake.bake_backend) { $res.backend = $(if ($intake.bake_backend.bake) { $intake.bake_backend.bake } else { $intake.bake_backend }) }
$ex = Read-Json (Join-Path $Project "WebShip\three\export.json")
if ($ex) {
    $steps = [ordered]@{}
    foreach ($p in $ex.steps.PSObject.Properties) { $steps[$p.Name] = [ordered]@{ ok = $p.Value.ok; seconds = $p.Value.seconds } }
    $res.export = [ordered]@{ ok = $ex.ok; steps = $steps; files = $ex.files }
}
$lights = Read-Json (Join-Path $Project "WebShip\three\lights.json")
$res.backdrop = [bool]($lights -and $lights.sky -and $lights.sky.backdrop)
$failed = @($res.steps.Keys | Where-Object { $_ -ne "bakereport" -and -not $res.steps[$_].ok })    # the report is information
if (-not $res.steps.Contains("export")) { $failed += "export (not run)" }
if (-not $res.backdrop) { $failed += "backdrop (lights.json has no sky backdrop)" }
$res.ok = $failed.Count -eq 0
$res.failed = $failed
New-Item -ItemType Directory -Force $Out | Out-Null
Write-JsonNoBom (Join-Path $Out "selftest.json") $res

Write-Host ""
$be = if ($res.backend) { if ($res.backend.used) { $res.backend.used } else { "$($res.backend)" } } else { "?" }
Write-Host ("bake {0} min ({1}), export {2} min, backdrop {3}; result {4}" -f $res.steps.bake.minutes, $be,
    $(if ($res.steps.Contains("export")) { $res.steps.export.minutes } else { "-" }), $(if ($res.backdrop) { "yes" } else { "NO" }), (Join-Path $Out "selftest.json"))
if ($res.ok) {
    Write-Host "WEBSHIP_SELFTEST PASS: $env:COMPUTERNAME baked and exported the template scene" -ForegroundColor Green
    if ($Serve) { & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Tools "three\export-all.ps1") -Project $Uproject -ServeOnly }
    exit 0
}
Write-Host "WEBSHIP_SELFTEST FAIL: $($failed -join '; ') (logs: $Project\Saved\Logs, $Project\WebShip\reports)" -ForegroundColor Red
exit 1
