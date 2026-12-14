<#
.SYNOPSIS
  Set up (or check) one PC for WebShip: the same steps, in the same order, as Docs\INSTALL.md section "By hand".

.DESCRIPTION
  Idempotent and re-runnable. One line per check: [ OK ] / [WARN] / [FAIL] / [TODO], and a last line
  WEBSHIP_INSTALL PASS or WEBSHIP_INSTALL FAIL (exit 0 / 1). A transcript goes to
  <DataRoot>\machines\install-<host>-<date>.log.

    0  checks      Windows 11, NVIDIA GPU + driver + VRAM, free disk (changes nothing)
    1  Unreal 5.9 + Twinmotion   CHECK ONLY: found in the Epic launcher's list and the standard folders; when missing
                   the line says what to install (Epic gives no silent install: this script never installs them)
    2  winget      Git.Git, OpenJS.NodeJS.LTS, 7zip.7zip, Google.Chrome, Google.PlatformTools, Gyan.FFmpeg,
                   BlenderFoundation.Blender (--exact ids; Chrome, platform-tools, FFmpeg and Blender are optional), then the
                   WebShip for Blender add-on into every Blender 4.2+ found (blender --command extension install-file)
    3  toolkit     already in place (this script runs from it): Tools\webship.ps1 verified
    4  engine plugin + template   <toolkit>\Plugins\WebShip -> <EngineDir>\Plugins\Marketplace\WebShip, only from a
                   release toolkit (compiled DLL present); .webship-version records the version for -Update
    5  viewer tools  Tools\setup-pc.ps1 (npm packages, KTX-Software, Open Image Denoise)
    6  GPU Lightmass patch   checked (webship\gpu_bake.py's stamp); copied from <DataRoot>\gpulightmass when the studio
                          shared a prebuilt one (decision D4), else built on the first GPU bake
    7  build node only   Docker Desktop (check), the auto-logon account (documented steps printed, nothing changed)
    8  machine.json (%ProgramData%\WebShip; blender_exe = the newest Blender 4.2+), <DataRoot>\{inbox,jobs,out,machines}, then the machine report
                   (doctor.py --machine -> <DataRoot>\machines\<host>.json, .html, index.html)

  -CheckOnly changes nothing (no copy, no winget, no folder, no machine.json, no transcript unless the machines folder
  already exists) and still ends with WEBSHIP_INSTALL PASS or FAIL. A required item that is missing is a FAIL there
  (a real run would install it); WARN and TODO never fail the run.
  Writing into the engine folder (step 4) needs an elevated PowerShell; the other steps do not.

.PARAMETER Role          Workstation (default) or BuildNode (adds Docker + the auto-logon notes; Twinmotion becomes required)
.PARAMETER WebShipRoot   the toolkit folder (default: the folder two levels above this script)
.PARAMETER EngineDir     the engine's Engine folder (default: machine.json, else the Epic launcher's UE_5.9, else C:\Program Files\Epic Games\UE_5.9\Engine)
.PARAMETER DataRoot      inbox\ jobs\ out\ machines\ live here (default C:\WebShipData; a NAS share works)
.PARAMETER ProjectsRoot  new projects go here (default C:\WebShipProjects)
.PARAMETER Update        replace the engine plugin when the toolkit's is newer
.PARAMETER SkipWinget    do not run winget; report what is missing

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1 -CheckOnly
  powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1 -Role BuildNode
#>
[CmdletBinding()]
param(
    [ValidateSet("Workstation", "BuildNode")] [string] $Role = "Workstation",
    [string] $WebShipRoot,
    [string] $EngineDir,
    [string] $DataRoot,
    [string] $ProjectsRoot,
    [switch] $CheckOnly,
    [switch] $Update,
    [switch] $SkipWinget
)
$ErrorActionPreference = "Stop"
$script:fails = 0
$script:warns = 0
$script:todos = 0
$script:transcribing = $false
trap {
    Write-Host ""
    Write-Host "WebShip install: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host ("  (at {0} line {1})" -f (Split-Path -Leaf $_.InvocationInfo.ScriptName), $_.InvocationInfo.ScriptLineNumber) -ForegroundColor DarkGray
    Write-Host "WEBSHIP_INSTALL FAIL"
    if ($script:transcribing) { try { Stop-Transcript | Out-Null } catch { } }
    exit 1
}

# Minimum NVIDIA driver (major). The plan pins no value; 551 is the first branch with the current Ada/Blackwell
# Vulkan/D3D12 fixes the GPU baker was run on. Below it is a WARN, never a FAIL.
$MinDriverMajor = 551
$MinVramMb = 8000
$MinFreeGb = 100
$MinNodeMajor = 20
$SupportedTwinmotion = @("2026.2", "2025.2")      # D1: 2026.2 pinned, 2025.2 the second supported version

function Say([string] $State, [string] $What, [string] $Detail = "") {
    $tag = switch ($State) { "OK" { "[ OK ]" } "WARN" { "[WARN]" } "FAIL" { "[FAIL]" } default { "[TODO]" } }
    $color = switch ($State) { "OK" { "Green" } "WARN" { "Yellow" } "FAIL" { "Red" } default { "Cyan" } }
    switch ($State) { "FAIL" { $script:fails++ } "WARN" { $script:warns++ } "TODO" { $script:todos++ } }
    Write-Host ("{0} {1}{2}" -f $tag, $What, $(if ($Detail) { ": $Detail" } else { "" })) -ForegroundColor $color
}

function Step([string] $Title) { Write-Host ""; Write-Host "== $Title" -ForegroundColor White }

function Test-Writable([string]$Dir) {
    # A real write test, not an administrator test: a Launcher install often lets the user write into the engine
    # folder, and an elevated shell is then not needed (nor wanted: files written as admin stay admin-owned).
    try {
        New-Item -ItemType Directory -Force $Dir -ErrorAction Stop | Out-Null
        $probe = Join-Path $Dir (".webship-write-test-" + [guid]::NewGuid().ToString("N"))
        [IO.File]::WriteAllText($probe, "x"); Remove-Item -LiteralPath $probe -Force
        return $true
    } catch { return $false }
}

function Update-SessionPath {
    $m = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $u = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = (($m, $u) | Where-Object { $_ }) -join ";"
}

function Find-Command([string[]] $Names, [string[]] $Candidates = @()) {
    foreach ($n in $Names) { $c = Get-Command $n -ErrorAction SilentlyContinue | Select-Object -First 1; if ($c) { return $c.Source } }
    foreach ($p in $Candidates) { if ($p -and (Test-Path -LiteralPath $p)) { return $p } }
    return $null
}

function Get-VersionObject([string] $Text) {
    $m = [regex]::Match([string]$Text, "\d+(\.\d+){0,3}")
    if (-not $m.Success) { return $null }
    $t = $m.Value
    if ($t -notmatch "\.") { $t += ".0" }
    try { return [version]$t } catch { return $null }
}

function Get-BlenderInstalls {
    # Every Blender 4.2+ in the standard folder (<Program Files>\Blender Foundation\Blender X.Y), newest first. The same
    # rule as webship\machine.py find_blender (the version comes from the folder name: no Blender is started).
    $out = @()
    foreach ($root in @($env:ProgramFiles, $env:ProgramW6432) | Where-Object { $_ } | Select-Object -Unique) {
        $base = Join-Path $root "Blender Foundation"
        if (-not (Test-Path -LiteralPath $base)) { continue }
        foreach ($d in Get-ChildItem -LiteralPath $base -Directory -Filter "Blender *" -ErrorAction SilentlyContinue) {
            $exe = Join-Path $d.FullName "blender.exe"
            $v = [regex]::Match($d.Name, "Blender\s+(\d+)\.(\d+)")
            if ((Test-Path -LiteralPath $exe) -and $v.Success) {
                $ver = [version]("{0}.{1}" -f $v.Groups[1].Value, $v.Groups[2].Value)
                if ($ver -ge [version]"4.2") { $out += [pscustomobject]@{ Exe = $exe; Version = $ver } }
            }
        }
    }
    return @($out | Sort-Object Version -Descending)
}

function Get-ManifestVersion([string] $ManifestFile) {
    if (-not (Test-Path -LiteralPath $ManifestFile)) { return $null }
    $m = [regex]::Match((Get-Content -LiteralPath $ManifestFile -Raw), '(?m)^\s*version\s*=\s*"([^"]+)"')
    if ($m.Success) { return $m.Groups[1].Value } else { return $null }
}

function Get-JsonFile([string] $Path) {
    try { return (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json) } catch { return $null }
}

# ---------------------------------------------------------------- settings: parameters > machine.json > defaults
$Toolkit = if ($WebShipRoot) { $WebShipRoot } else { (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path }
. (Join-Path $PSScriptRoot "machine.ps1")
$M = Get-WebShipMachine
$MachineFile = Get-WebShipMachineFile
$HostName = $env:COMPUTERNAME
$PF = $env:ProgramFiles
$launcherDat = if ($env:WEBSHIP_LAUNCHER_DAT) { $env:WEBSHIP_LAUNCHER_DAT } else { Join-Path $env:ProgramData "Epic\UnrealEngineLauncher\LauncherInstalled.dat" }

if (-not $DataRoot) { $DataRoot = $M.data_root }
if (-not $ProjectsRoot) { $ProjectsRoot = $M.projects_root }
if (-not $EngineDir) {
    $EngineDir = $M.engine_dir
    if (-not (Test-Path -LiteralPath (Join-Path $EngineDir "Build\Build.version"))) {
        $dat = if (Test-Path -LiteralPath $launcherDat) { Get-JsonFile $launcherDat } else { $null }
        if ($dat) {
            $ue = @($dat.InstallationList | Where-Object { $_.InstallLocation -and (Split-Path -Leaf $_.InstallLocation) -eq "UE_5.9" }) | Select-Object -First 1
            if ($ue) { $EngineDir = Join-Path $ue.InstallLocation "Engine" }
        }
    }
}
$Python = Get-EnginePython $EngineDir
$MachinesDir = Join-Path $DataRoot "machines"

# transcript (not in -CheckOnly unless the machines folder already exists: that mode creates nothing)
$stamp = Get-Date -Format "yyyy-MM-dd"
$logFile = Join-Path $MachinesDir ("install-{0}-{1}.log" -f $HostName, $stamp)
if (-not $CheckOnly -or (Test-Path -LiteralPath $MachinesDir)) {
    try {
        if (-not (Test-Path -LiteralPath $MachinesDir)) { New-Item -ItemType Directory -Force $MachinesDir | Out-Null }
        Start-Transcript -Path $logFile -Append | Out-Null
        $script:transcribing = $true
    } catch { Write-Host "(no transcript: $($_.Exception.Message))" -ForegroundColor DarkGray }
}

Write-Host ("WebShip install  role={0}  host={1}  {2}" -f $Role, $HostName, $(if ($CheckOnly) { "CHECK ONLY (nothing is changed)" } else { "" }))
Write-Host "  toolkit      $Toolkit"
Write-Host "  engine       $EngineDir"
Write-Host "  data root    $DataRoot"
Write-Host "  projects     $ProjectsRoot"

# ---------------------------------------------------------------- 0. checks
Step "0  Machine checks"
$build = [Environment]::OSVersion.Version.Build
$osName = try { (Get-CimInstance Win32_OperatingSystem).Caption } catch { "Windows build $build" }
if ($build -ge 22000) { Say OK "Windows 11" "$osName (build $build)" }
elseif ($build -ge 10240) { Say WARN "Windows 11" "$osName (build $build): WebShip is run on Windows 11; Windows 10 mostly works" }
else { Say FAIL "Windows 11" "build $build is too old" }

$smi = Find-Command @("nvidia-smi") @("$env:SystemRoot\System32\nvidia-smi.exe", "$PF\NVIDIA Corporation\NVSMI\nvidia-smi.exe")
$gpuCount = 0
if ($smi) {
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $rows = @(& $smi "--query-gpu=name,memory.total,driver_version" "--format=csv,noheader,nounits" 2>$null)
    $ErrorActionPreference = $prev
    foreach ($row in $rows) {
        $f = "$row".Split(",") | ForEach-Object { $_.Trim() }
        if ($f.Count -lt 3) { continue }
        $gpuCount++
        $vram = [int][double]$f[1]
        $drv = Get-VersionObject $f[2]
        $detail = "{0}, {1} MB, driver {2}" -f $f[0], $vram, $f[2]
        if ($f[0] -notmatch "RTX" -or $vram -lt $MinVramMb) { Say WARN "NVIDIA GPU" "$detail (RTX with 8 GB or more recommended: otherwise the bake runs on the CPU)" }
        elseif ($drv -and $drv.Major -lt $MinDriverMajor) { Say WARN "NVIDIA GPU" "$detail (driver older than ${MinDriverMajor}: update it from nvidia.com)" }
        else { Say OK "NVIDIA GPU" $detail }
    }
}
if ($gpuCount -eq 0) {
    if ($Role -eq "BuildNode") { Say FAIL "NVIDIA GPU" "none found (nvidia-smi missing or no card): a build node needs an RTX card and the NVIDIA driver" }
    else { Say WARN "NVIDIA GPU" "none found (nvidia-smi missing or no card): baking would run on the CPU; install the NVIDIA driver" }
}

foreach ($pair in @(@("DataRoot", $DataRoot), @("ProjectsRoot", $ProjectsRoot), @("Engine", $EngineDir))) {
    $p = $pair[1]
    while ($p -and -not (Test-Path -LiteralPath $p)) { $parent = Split-Path -Parent $p; if ($parent -eq $p) { break }; $p = $parent }
    $free = $null
    try { $free = [math]::Round(([IO.DriveInfo](Split-Path -Qualifier (Resolve-Path -LiteralPath $p).Path)).AvailableFreeSpace / 1GB) } catch { }
    if ($null -eq $free) { Say WARN "Free disk ($($pair[0]))" "could not read the free space of $($pair[1])" }
    elseif ($free -lt $MinFreeGb) { Say WARN "Free disk ($($pair[0]))" "$free GB free (under $MinFreeGb GB: bakes and exports can fill it)" }
    else { Say OK "Free disk ($($pair[0]))" "$free GB free" }
}

# ---------------------------------------------------------------- 1. Unreal + Twinmotion (check only)
Step "1  Unreal Engine 5.9 and Twinmotion (checked, never installed)"
$bv = Join-Path $EngineDir "Build\Build.version"
$ueOk = $false
if (Test-Path -LiteralPath $bv) {
    $b = Get-JsonFile $bv
    $ver = "{0}.{1}.{2}" -f $b.MajorVersion, $b.MinorVersion, $b.PatchVersion
    if ($b.MajorVersion -eq 5 -and $b.MinorVersion -eq 9) { Say OK "Unreal Engine" "$ver ($EngineDir)"; $ueOk = $true }
    else { Say FAIL "Unreal Engine" "$ver found in $EngineDir; WebShip is built for 5.9. Epic Games Launcher > Unreal Engine > Library > + > 5.9, or pass -EngineDir" }
} else {
    Say FAIL "Unreal Engine" "5.9 not found in $EngineDir. Install it: Epic Games Launcher > Unreal Engine > Library > Install Engine > 5.9.0 (then run this again, or pass -EngineDir)"
}
# The Launcher can update an engine plugin (Fab) separately from the engine. Its build id then differs from the engine's,
# Unreal refuses to load it, and the editor stops before the Project Browser (seen 2026-12-12: Fab 61469031, engine 60351404).
if ($ueOk) {
    $engMods = Join-Path $EngineDir "Binaries\Win64\UnrealEditor.modules"
    $fabMods = Join-Path $EngineDir "Plugins\Fab\Binaries\Win64\UnrealEditor.modules"
    if ((Test-Path -LiteralPath $engMods) -and (Test-Path -LiteralPath $fabMods)) {
        $eb = (Get-JsonFile $engMods).BuildId; $fb = (Get-JsonFile $fabMods).BuildId
        if ($eb -eq $fb) { Say OK "Fab plugin" "same build as the engine ($eb)" }
        else { Say WARN "Fab plugin" "build $fb, engine build ${eb}: Unreal stops on 'Plugin Fab failed to load' when started without a project. Fix: Epic Games Launcher > Unreal Engine > Library > 5.9 > (arrow) > Verify, then update. WebShip projects turn Fab off, so they open anyway" }
    }
}

$tmFound = @()
if (Test-Path -LiteralPath $launcherDat) {
    $dat = Get-JsonFile $launcherDat
    if ($dat) {
        foreach ($i in @($dat.InstallationList)) {
            if ($i.InstallLocation -and (Split-Path -Leaf $i.InstallLocation) -like "Twinmotion*") {
                $v = [regex]::Match([string]$i.AppVersion, "\d{4}\.\d+").Value
                $tmFound += [pscustomobject]@{ Folder = $i.InstallLocation; Version = $v }
            }
        }
    }
}
foreach ($root in @("$PF\Epic Games", $PF)) {
    if (Test-Path -LiteralPath $root) {
        foreach ($d in @(Get-ChildItem -LiteralPath $root -Directory -Filter "Twinmotion*" -ErrorAction SilentlyContinue)) {
            if (-not ($tmFound | Where-Object { $_.Folder -eq $d.FullName })) {
                $tmFound += [pscustomobject]@{ Folder = $d.FullName; Version = [regex]::Match($d.Name, "\d{4}\.\d+").Value }
            }
        }
    }
}
$tmFound = @($tmFound | Where-Object { Test-Path -LiteralPath (Join-Path $_.Folder "Twinmotion\Binaries\Win64\TwinmotionCookedEditor-Win64-Shipping.exe") } |
    Sort-Object { Get-VersionObject $_.Version } -Descending)
$tmExe = $null
if ($tmFound.Count -gt 0) {
    $best = $tmFound[0]
    $tmExe = Join-Path $best.Folder "Twinmotion\Binaries\Win64\TwinmotionCookedEditor-Win64-Shipping.exe"
    if ($SupportedTwinmotion -contains $best.Version) { Say OK "Twinmotion" "$($best.Version) ($($best.Folder))" }
    else { Say WARN "Twinmotion" "$($best.Version) ($($best.Folder)): the supported versions are $($SupportedTwinmotion -join ', ')" }
} else {
    $how = "install Twinmotion 2026.2 from the Epic Games Launcher (Twinmotion > Install), open it once and sign in"
    if ($Role -eq "BuildNode") { Say FAIL "Twinmotion" "not found: $how (a build node exports from it)" }
    else { Say TODO "Twinmotion" "not found: $how. Only needed to start from a .tm file; a Datasmith export needs no Twinmotion" }
}

# ---------------------------------------------------------------- 2. winget packages
Step "2  Tools (winget)"
$winget = Find-Command @("winget") @("$env:LOCALAPPDATA\Microsoft\WindowsApps\winget.exe")
# Id, label, required, detector (returns the path/version text or $null)
$packages = @(
    @{ Id = "Git.Git"; Label = "Git"; Required = $true
       Find = { Find-Command @("git") @("$PF\Git\cmd\git.exe") } },
    @{ Id = "OpenJS.NodeJS.LTS"; Label = "Node.js"; Required = $true
       Find = { $n = Find-Command @("node") @("$PF\nodejs\node.exe"); if ($n) { $v = (& $n -v) -replace "^v", ""; if ((Get-VersionObject $v).Major -ge $MinNodeMajor) { "$v ($n)" } else { $null } } else { $null } } },
    @{ Id = "7zip.7zip"; Label = "7-Zip"; Required = $true
       Find = { Find-Command @("7z") @("$PF\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe") } },
    @{ Id = "Google.Chrome"; Label = "Google Chrome"; Required = $false
       Find = { Find-Command @() @("$PF\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe", "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") } },
    @{ Id = "Google.PlatformTools"; Label = "Android platform-tools (adb)"; Required = $false
       Find = { Find-Command @("adb") @("$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe") } },
    # the web export's audio step encodes the Twinmotion sounds to Ogg Opus with it (6.3 -> 0.7 MB on Serre); without it
    # the WAVs ship as they are, with a WARN. Same places audio_export.mjs looks (winget's per-user Links folder included).
    @{ Id = "Gyan.FFmpeg"; Label = "FFmpeg (sound encoding)"; Required = $false
       Find = { Find-Command @("ffmpeg") @("$env:LOCALAPPDATA\Microsoft\WinGet\Links\ffmpeg.exe", "C:\ffmpeg\bin\ffmpeg.exe", "$PF\ffmpeg\bin\ffmpeg.exe", "C:\ProgramData\chocolatey\bin\ffmpeg.exe") } },
    # a .blend scene is exported by Blender headless (Tools\blender_intake.py, Docs\PLAN_BLENDER.md B4); Blender 4.2 is the
    # oldest the add-on supports. Optional: a machine that only takes Twinmotion / Datasmith scenes does not need it.
    @{ Id = "BlenderFoundation.Blender"; Label = "Blender 4.2+ (for .blend scenes)"; Required = $false
       Find = { $b = @(Get-BlenderInstalls) | Select-Object -First 1; if ($b) { "$($b.Version) ($($b.Exe))" } else { $null } } }
)
if (-not $winget -and -not $CheckOnly -and -not $SkipWinget) { Say WARN "winget" "not found (App Installer from the Microsoft Store): install the tools below by hand" }
foreach ($p in $packages) {
    $found = & $p.Find
    if (-not $found -and -not $CheckOnly -and -not $SkipWinget -and $winget) {
        Write-Host "   installing $($p.Id) ..." -ForegroundColor DarkGray
        & $winget install --id $p.Id --exact --silent --accept-package-agreements --accept-source-agreements | Out-Host
        Update-SessionPath
        $found = & $p.Find
    }
    if ($found) { Say OK $p.Label "$found" }
    else {
        $why = if ($CheckOnly) { "missing (a real run installs it: winget install --id $($p.Id) --exact)" }
               elseif ($SkipWinget -or -not $winget) { "missing: winget install --id $($p.Id) --exact --accept-package-agreements --accept-source-agreements" }
               else { "still missing after winget install --id $($p.Id) (a new PowerShell may be needed to see it)" }
        if ($p.Required) { Say FAIL $p.Label $why } else { Say WARN $p.Label $why }
    }
}

# The WebShip for Blender add-on goes into every Blender 4.2+ found, as an extension of the user repository
# (blender --command extension install-file -r user_default -e <zip>); the zip is built from Tools\blender\webship_export
# with Blender's own "extension build". -CheckOnly only reports. Skipped when no Blender is there.
$blenders = @(Get-BlenderInstalls)
$addonSrc = Join-Path $Toolkit "Tools\blender\webship_export"
$addonVer = Get-ManifestVersion (Join-Path $addonSrc "blender_manifest.toml")
if ($blenders.Count -eq 0) { Say WARN "WebShip for Blender add-on" "no Blender 4.2+ found: only a .blend scene needs it (see Blender above)" }
elseif (-not $addonVer) { Say WARN "WebShip for Blender add-on" "$addonSrc has no blender_manifest.toml in this toolkit" }
else {
    $zip = $null
    foreach ($b in $blenders) {
        $mm = "{0}.{1}" -f $b.Version.Major, $b.Version.Minor
        $dest = Join-Path $env:APPDATA "Blender Foundation\Blender\$mm\extensions\user_default\webship_export"
        $have = Get-ManifestVersion (Join-Path $dest "blender_manifest.toml")
        $label = "WebShip for Blender add-on (Blender $mm)"
        if ($have -eq $addonVer) { Say OK $label "version $have in $dest"; continue }
        $why = if ($have) { "version $have installed, the toolkit has $addonVer" } else { "not installed" }
        if ($CheckOnly) { Say WARN $label "$why (a real run installs it: blender --command extension install-file -r user_default)"; continue }
        if (-not $zip) {
            $zip = Join-Path ([IO.Path]::GetTempPath()) ("webship_export-" + [guid]::NewGuid().ToString("N") + ".zip")
            $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
            $bo = @(& $b.Exe -b --command extension build --source-dir $addonSrc --output-filepath $zip 2>&1 | ForEach-Object { "$_" })
            $ErrorActionPreference = $prev
            if (-not (Test-Path -LiteralPath $zip)) { Say WARN $label "could not build the add-on package: $(($bo | Select-Object -Last 2) -join ' | ')"; $zip = $null; continue }
        }
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $io = @(& $b.Exe -b --command extension install-file -r user_default -e $zip 2>&1 | ForEach-Object { "$_" })
        $ErrorActionPreference = $prev
        if ((Get-ManifestVersion (Join-Path $dest "blender_manifest.toml")) -eq $addonVer) { Say OK $label "$why -> version $addonVer installed in $dest" }
        else { Say WARN $label "install-file did not install it: $(($io | Select-Object -Last 2) -join ' | '). Install the zip by hand: Blender > Edit > Preferences > Get Extensions > Install from Disk" }
    }
    if ($zip -and (Test-Path -LiteralPath $zip)) { Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue }
}

# ---------------------------------------------------------------- 3. toolkit
Step "3  Toolkit"
$wsps = Join-Path $Toolkit "Tools\webship.ps1"
$pluginSrc = Join-Path $Toolkit "Plugins\WebShip"
$tkVersion = $null
if (Test-Path -LiteralPath (Join-Path $pluginSrc "WebShip.uplugin")) { $tkVersion = (Get-JsonFile (Join-Path $pluginSrc "WebShip.uplugin")).VersionName }
if (Test-Path -LiteralPath $wsps) { Say OK "Toolkit" "$Toolkit (version $tkVersion)" }
else { Say FAIL "Toolkit" "$wsps not found: unzip the WebShip toolkit and run this script from its Tools\install folder, or pass -WebShipRoot" }

# ---------------------------------------------------------------- 4. engine plugin + template
Step "4  Engine plugin and WebXR template"
$dll = Join-Path $pluginSrc "Binaries\Win64\UnrealEditor-WebShipEditor.dll"
$pluginDst = Join-Path $EngineDir "Plugins\Marketplace\WebShip"
$verFile = Join-Path $pluginDst ".webship-version"
$installedVer = if (Test-Path -LiteralPath $verFile) { (Get-Content -LiteralPath $verFile -Raw).Trim() } else { $null }
if (-not (Test-Path -LiteralPath $dll)) {
    if ($installedVer) { Say OK "Engine plugin" "version $installedVer in $pluginDst (this toolkit has no compiled plugin to compare)" }
    else { Say WARN "Engine plugin" "skipped: this toolkit has no compiled plugin (Plugins\WebShip\Binaries\Win64 is empty: a git checkout). Use a release toolkit zip, or link the plugin per project with Tools\install-into-project.ps1" }
} elseif (-not $ueOk) {
    Say WARN "Engine plugin" "skipped: no Unreal Engine 5.9 at $EngineDir"
} else {
    $tkV = Get-VersionObject $tkVersion
    $inV = Get-VersionObject $installedVer
    $needCopy = $false
    if (-not $installedVer) { $needCopy = $true; $reason = "not installed" }
    elseif ($inV -and $tkV -and $tkV -gt $inV) {
        if ($Update) { $needCopy = $true; $reason = "update $installedVer -> $tkVersion" }
        else { Say WARN "Engine plugin" "version $installedVer installed, this toolkit has ${tkVersion}: run again with -Update" }
    }
    elseif ($inV -and $tkV -and $tkV -lt $inV) { Say WARN "Engine plugin" "installed $installedVer is newer than this toolkit ($tkVersion): not downgraded" }
    elseif ($installedVer -and $Update -and $installedVer -ne $tkVersion) { $needCopy = $true; $reason = "update $installedVer -> $tkVersion" }
    else {
        # Same version number, but not necessarily the same plugin: an engine hotfix (5.9 CL 61469031, 2026-12-14) left
        # a 0.x plugin compiled for the previous build, which the editor refuses to load ("module 'WebShipEditor' could
        # not be found"), and a fix committed after the last copy changes files without a version bump. -Update always
        # re-mirrors (robocopy /MIR only copies what differs); without it a mismatch is a WARN that says so.
        $bid = { param($dir) $f = Join-Path $dir "Binaries\Win64\UnrealEditor.modules"; if (Test-Path -LiteralPath $f) { try { (Get-Content -LiteralPath $f -Raw | ConvertFrom-Json).BuildId } catch { $null } } }
        $engBid = $null
        try { $engBid = "$((Get-Content -LiteralPath (Join-Path $EngineDir "Build\Build.version") -Raw | ConvertFrom-Json).Changelist)" } catch { }
        $inBid = & $bid $pluginDst
        $tkBid = & $bid $pluginSrc
        $dllSame = (Test-Path -LiteralPath (Join-Path $pluginDst "Binaries\Win64\UnrealEditor-WebShipEditor.dll")) -and
            ((Get-FileHash -LiteralPath $dll).Hash -eq (Get-FileHash -LiteralPath (Join-Path $pluginDst "Binaries\Win64\UnrealEditor-WebShipEditor.dll")).Hash)
        $diff = @(& robocopy $pluginSrc $pluginDst /L /MIR /XD Intermediate Saved .git __pycache__ /XF .webship-version /NJH /NJS /NDL /NP | Where-Object { "$_".Trim() }).Count
        $stale = if ($engBid -and $inBid -and $inBid -ne $engBid) { "built for engine build $inBid, this engine is $engBid" }
                 elseif (-not $dllSame -or $diff -gt 0) { "same version, but $diff file(s) differ from the toolkit" }
                 else { $null }
        if ($Update -and $stale) { $needCopy = $true; $reason = "refresh $installedVer ($stale)" }
        elseif ($stale) { Say WARN "Engine plugin" "version $installedVer in $pluginDst is $stale$(if ($tkBid -and $tkBid -ne $engBid) { ' (rebuild the toolkit plugin for this engine first)' }): run again with -Update" }
        else { Say OK "Engine plugin" "version $installedVer in $pluginDst" }
    }

    if ($needCopy) {
        if ($CheckOnly) { Say WARN "Engine plugin" "$reason (a real run copies it to $pluginDst)" }
        elseif (-not (Test-Writable (Split-Path $pluginDst -Parent))) { Say FAIL "Engine plugin" "$reason, but this account cannot write into $EngineDir\Plugins: run this script in an elevated PowerShell (Run as administrator)" }
        else {
            New-Item -ItemType Directory -Force $pluginDst | Out-Null
            & robocopy $pluginSrc $pluginDst /MIR /XD Intermediate Saved .git /NFL /NDL /NJH /NJS /NP | Out-Null
            if ($LASTEXITCODE -ge 8) { Say FAIL "Engine plugin" "robocopy failed (exit $LASTEXITCODE) copying to $pluginDst" }
            else {
                [IO.File]::WriteAllText($verFile, "$tkVersion`n", (New-Object Text.UTF8Encoding($false)))
                Say OK "Engine plugin" "${reason}: copied to $pluginDst"
            }
        }
    }
}
# The WebXR project template goes into the ENGINE's Templates folder, not the plugin's: a template that comes from a
# plugin which is not enabled by default wears a warning on its tile in the Project Browser (SProjectDialog.cpp), and
# WebShip must not be enabled in every project of the engine. Source: a release toolkit's Templates\TP_WebXR_BP, or the
# one Tools\template\build_template.py builds in a git checkout.
$tplSrc = @((Join-Path $Toolkit "Templates\TP_WebXR_BP"), (Join-Path $Toolkit "Tools\template\out\TP_WebXR_BP")) |
    Where-Object { Test-Path -LiteralPath (Join-Path $_ "Content\Maps\Start.umap") } | Select-Object -First 1
$tplDst = Join-Path (Split-Path $EngineDir -Parent) "Templates\TP_WebXR_BP"
$tplVerFile = Join-Path $tplDst ".webship-version"
$tplInstalled = if (Test-Path -LiteralPath $tplVerFile) { (Get-Content -LiteralPath $tplVerFile -Raw).Trim() } else { $null }
if (-not $tplSrc) { Say WARN "WebXR template" "not in this toolkit (a git checkout: build it with python Tools\template\build_template.py, then run this again)" }
elseif (-not $ueOk) { Say WARN "WebXR template" "skipped: no Unreal Engine 5.9 at $EngineDir" }
elseif ($tplInstalled -eq $tkVersion -and -not $Update) { Say OK "WebXR template" "version $tplInstalled in $tplDst" }
elseif ($CheckOnly) { Say WARN "WebXR template" "a real run copies $tplSrc to $tplDst" }
elseif (-not (Test-Writable (Split-Path $tplDst -Parent))) { Say FAIL "WebXR template" "this account cannot write into $(Split-Path $tplDst -Parent): run this script in an elevated PowerShell" }
else {
    & robocopy $tplSrc $tplDst /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Say FAIL "WebXR template" "robocopy failed (exit $LASTEXITCODE) copying to $tplDst" }
    else {
        [IO.File]::WriteAllText($tplVerFile, "$tkVersion`n", (New-Object Text.UTF8Encoding($false)))
        Say OK "WebXR template" "installed in ${tplDst}: Unreal's Project Browser > New Project > Architecture > WebXR (WebShip) (restart Unreal to see it)"
    }
}

# ---------------------------------------------------------------- 5. viewer tools
Step "5  Viewer tools (setup-pc.ps1)"
$setup = Join-Path $Toolkit "Tools\setup-pc.ps1"
if (-not (Test-Path -LiteralPath $setup)) { Say FAIL "Viewer tools" "$setup not found" }
else {
    $setupArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $setup)
    if ($CheckOnly) { $setupArgs += "-CheckOnly" }
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"      # native stderr must not throw (Windows PowerShell 5.1)
    $out = @(& powershell @setupArgs 2>&1 | ForEach-Object { "$_" })
    $setupExit = $LASTEXITCODE
    $ErrorActionPreference = $prev
    $out | ForEach-Object { if ($_.Trim()) { Write-Host "   $_" -ForegroundColor DarkGray } }
    if ($setupExit -eq 0) { Say OK "Viewer tools" "setup-pc.ps1 PASS (npm packages, KTX-Software, Open Image Denoise)" }
    elseif ($CheckOnly) { Say WARN "Viewer tools" "setup-pc.ps1 -CheckOnly reports missing tools: a real run fetches them (see the lines above)" }
    else { Say FAIL "Viewer tools" "setup-pc.ps1 failed (see the lines above)" }
}

# ---------------------------------------------------------------- 6. GPU Lightmass patch (report only)
Step "6  GPU Lightmass patch (reported, never built here)"
$gb = Join-Path $pluginSrc "Content\Python\webship\gpu_bake.py"
$upOut = ""
if (-not (Test-Path -LiteralPath $Python)) { Say WARN "GPU Lightmass patch" "not checked: engine Python missing ($Python)" }
elseif (-not (Test-Path -LiteralPath $gb)) { Say WARN "GPU Lightmass patch" "not checked: $gb not found" }
else {
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $upOut = @(& $Python -I -B $gb upstream $EngineDir 2>&1 | ForEach-Object { "$_" }) | Select-Object -Last 1
    $stampOut = @(& $Python -I -B $gb stamp $EngineDir 2>&1 | ForEach-Object { "$_" }) | Select-Object -Last 1
    $ErrorActionPreference = $prev
}
if ("$upOut".Trim() -eq "fixed") {
    # the 5.9 hotfix (CL 61469031) carries Epic's own fix: the engine's plugin is used as it is (gpu_bake.upstream_fixed)
    Say OK "GPU Lightmass patch" "not needed: this engine's GPU Lightmass has Epic's fix (5.9 CL 61469031+)"
}
elseif ((Test-Path -LiteralPath $Python) -and (Test-Path -LiteralPath $gb)) {
    $pkg = Join-Path $Toolkit "Intermediate\WebShipGPULightmass\GPULightmass"
    $mark = Join-Path $pkg "WEBSHIP_GPULIGHTMASS_PATCH.txt"
    $built = (Test-Path -LiteralPath (Join-Path $pkg "Binaries\Win64\UnrealEditor-GPULightmass.dll")) -and (Test-Path -LiteralPath $mark) -and ((Get-Content -LiteralPath $mark -Raw).Trim() -eq "$stampOut".Trim())
    # Decision D4: a prebuilt patch is shared on the studio's data_root (gpulightmass\GPULightmass, copied there from a
    # machine that built it), never in the public release: it is compiled from Epic's engine source.
    $shared = Join-Path $DataRoot "gpulightmass\GPULightmass"
    $sharedMark = Join-Path $shared "WEBSHIP_GPULIGHTMASS_PATCH.txt"
    $sharedOk = (Test-Path -LiteralPath (Join-Path $shared "Binaries\Win64\UnrealEditor-GPULightmass.dll")) -and (Test-Path -LiteralPath $sharedMark) -and ((Get-Content -LiteralPath $sharedMark -Raw).Trim() -eq "$stampOut".Trim())
    if ($built) { Say OK "GPU Lightmass patch" "fixed build ready for this engine ($pkg)" }
    elseif ($sharedOk -and $CheckOnly) { Say WARN "GPU Lightmass patch" "a real run copies the studio's prebuilt patch from $shared" }
    elseif ($sharedOk) {
        & robocopy $shared $pkg /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { Say FAIL "GPU Lightmass patch" "robocopy failed (exit $LASTEXITCODE) copying $shared" }
        else { Say OK "GPU Lightmass patch" "prebuilt patch copied from the studio share ($shared)" }
    }
    else { Say WARN "GPU Lightmass patch" "no fixed build for this engine yet: it is built once on the first GPU bake (needs Visual Studio with the C++ tools). To spare the other machines that, copy a built one to $shared (see Docs\INSTALL.md)" }
}

# ---------------------------------------------------------------- 7. build node
if ($Role -eq "BuildNode") {
    Step "7  Build node"
    $docker = Find-Command @("docker") @("$PF\Docker\Docker\resources\bin\docker.exe")
    if ($docker) { Say OK "Docker Desktop" $docker }
    else { Say TODO "Docker Desktop" "not found: install it from docker.com (or winget install --id Docker.DockerDesktop --exact), start it once, accept the licence (needed for the native Quest app)" }
    Say TODO "Auto-logon account" "done by hand, nothing is changed here: (1) create a LOCAL non-administrator account for the batch (Settings > Accounts > Other users); (2) sign in once, open Twinmotion once and sign in to Epic; (3) set automatic sign-in for that account (netplwiz, or Sysinternals Autologon: it keeps the password encrypted, not in plain text in the registry); (4) Settings > Power: screen never off, sleep never; (5) Settings > Personalisation > Lock screen: no lock on wake-up. NAS access: store the share's credential with Windows Credential Manager, never in a file."
}

# ---------------------------------------------------------------- 8. machine.json, data folders, report
Step "8  machine.json, data folders, machine report"
$roleKey = $Role.ToLower()
if ($CheckOnly) {
    Say OK "machine.json" "would write $MachineFile (role $roleKey, data_root $DataRoot)"
    foreach ($d in "inbox", "jobs", "out", "machines") {
        $p = Join-Path $DataRoot $d
        if (Test-Path -LiteralPath $p) { Say OK "Data folder $d" $p } else { Say WARN "Data folder $d" "missing (a real run creates $p)" }
    }
    Say OK "Machine report" "skipped in -CheckOnly (a real run writes $MachinesDir\$HostName.json, .html and index.html)"
}
elseif (-not (Test-Path -LiteralPath $Python)) {
    Say FAIL "machine.json" "engine Python missing ($Python): install Unreal Engine 5.9, then run this again"
}
else {
    $setArgs = @("set", "role=$roleKey", "webship_root=$Toolkit", "engine_dir=$EngineDir", "projects_root=$ProjectsRoot", "data_root=$DataRoot")
    if ($tmExe) { $setArgs += @("twinmotion_exe=$tmExe") }
    if ($blenders.Count -gt 0 -and -not $M.blender_exe) { $setArgs += @("blender_exe=$($blenders[0].Exe)") }   # a pinned one stays
    $mpy = Join-Path $pluginSrc "Content\Python\webship\machine.py"
    $env:WEBSHIP_MACHINE = $MachineFile
    & $Python -I -B $mpy @setArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { Say FAIL "machine.json" "machine.py set failed" } else { Say OK "machine.json" $MachineFile }
    foreach ($d in "inbox", "jobs", "out", "machines") {
        $p = Join-Path $DataRoot $d
        New-Item -ItemType Directory -Force $p | Out-Null
        Say OK "Data folder $d" $p
    }
    New-Item -ItemType Directory -Force $ProjectsRoot | Out-Null
    $doctor = Join-Path $pluginSrc "Content\Python\webship\doctor.py"
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $rep = @(& $Python -I -B $doctor --machine --engine $EngineDir --data-root $DataRoot 2>&1 | ForEach-Object { "$_" })
    $repExit = $LASTEXITCODE
    $ErrorActionPreference = $prev
    $rep | ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
    if ($repExit -eq 0) { Say OK "Machine report" "$MachinesDir\$HostName.html (fleet page: $MachinesDir\index.html)" }
    else { Say FAIL "Machine report" "has FAIL lines (see above); report written to $MachinesDir\$HostName.html" }
}

# ---------------------------------------------------------------- result
Write-Host ""
Write-Host ("{0} warning(s), {1} to do by hand, {2} failure(s)." -f $script:warns, $script:todos, $script:fails)
$result = if ($script:fails -eq 0) { "PASS" } else { "FAIL" }
Write-Host "WEBSHIP_INSTALL $result" -ForegroundColor $(if ($result -eq "PASS") { "Green" } else { "Red" })
if ($script:transcribing) { try { Stop-Transcript | Out-Null } catch { } }
if ($result -eq "PASS") { exit 0 } else { exit 1 }
