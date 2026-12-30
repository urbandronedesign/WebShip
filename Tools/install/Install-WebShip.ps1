<#
.SYNOPSIS
  Set up (or check) one PC for WebShip: the same steps, in the same order, as Docs\INSTALL.md section "By hand".

.DESCRIPTION
  Idempotent and re-runnable. One line per check: [ OK ] / [WARN] / [FAIL] / [TODO], and a last line
  WEBSHIP_INSTALL PASS or WEBSHIP_INSTALL FAIL (exit 0 / 1). A transcript goes to
  <DataRoot>\machines\install-<host>-<date>.log.

    0  checks      Windows 11, NVIDIA GPU + driver + VRAM, free disk (changes nothing)
    1  Unreal 5.9 + Twinmotion 2027.1   found in the Epic launcher's list and the standard folders. ALREADY INSTALLED =
                   NEXT: any 5.9 is kept. Twinmotion 2027.1 is ENFORCED: an older Twinmotion does not count (it stays
                   installed, untouched), 2027.1 is installed beside it, and without 2027.1 the run FAILS (every role).
                   When one is missing:
                   (a) an offline installer given with -UnrealInstaller / -TwinmotionInstaller, or left in
                       <DataRoot>\installers\UE_5.9\ / <DataRoot>\installers\Twinmotion2027.1\, is run: an .msi silently
                       (msiexec /qn: Epic's UnrealEngineInstaller.msi from the Developer Portal, admin only), an .exe in
                       the open, waited for;
                   (a') Twinmotion only: a Launcher install PUBLISHED to <DataRoot>\installers\Twinmotion2027.1 by one
                       machine (-ShareTwinmotion) is copied into <Program Files>\Epic Games\Twinmotion2027.1
                       (Copy-Twinmotion.ps1: checked against share.json, Visual C++ runtime, Start menu shortcut): the
                       automatic route for a studio without an Epic Developer Portal organization;
                   (b) otherwise the Epic Games Launcher is installed (winget EpicGames.EpicGamesLauncher) and opened,
                       and a [TODO] line says what to click: the Launcher has no silent install for the engine or
                       Twinmotion. -WaitForEpic <minutes> then waits for the download to land before going on.
    2  winget      Git.Git, OpenJS.NodeJS.LTS, 7zip.7zip, Google.Chrome, Google.PlatformTools, Gyan.FFmpeg,
                   BlenderFoundation.Blender (--exact ids; Chrome, platform-tools, FFmpeg and Blender are optional;
                   a missing Blender comes at the latest release; an installed one is kept, -UpgradeBlender updates it), then the WebShip for Blender
                   add-on into every Blender 4.2+ found (for every account of the PC when run as administrator)
    3  toolkit     already in place (this script runs from it): Tools\webship.ps1 verified. To fetch the toolkit itself
                   first, run Get-WebShip.ps1 (downloads the latest release, then runs this script)
    4  engine plugin + template   <toolkit>\Plugins\WebShip -> <EngineDir>\Plugins\Marketplace\WebShip, only from a
                   release toolkit (compiled DLL present); .webship-version records the version for -Update. The plugin
                   carries Templates\TemplateCategories.ini: the WebShip tile in Unreal's Project Browser
    5  viewer tools  Tools\setup-pc.ps1 (npm packages, KTX-Software, Open Image Denoise; for every account of the PC when
                   run as administrator: %ProgramFiles%\WebShip\tools, else %LOCALAPPDATA%\WebShip)
    6  GPU Lightmass patch   checked (webship\gpu_bake.py's stamp); copied from <DataRoot>\gpulightmass when the studio
                          shared a prebuilt one (decision D4), else built on the first GPU bake
    7  build node only   Docker Desktop (check), the auto-logon account (documented steps printed, nothing changed)
    8  machine.json (%ProgramData%\WebShip; blender_exe = the newest Blender 4.2+), <DataRoot>\{inbox,jobs,out,machines}, then the machine report
                   (doctor.py --machine -> <DataRoot>\machines\<host>.json, .html, index.html)

    9  -SelfTest only: Test-WebShipMachine.ps1 bakes and exports the template's scene (a small pavilion under a
                   ground-projected HDRI backdrop) on this machine -> <DataRoot>\machines\selftest\<host>\selftest.json,
                   a line in the machine report and a column on the fleet page

  -CheckOnly changes nothing (no copy, no winget, no folder, no machine.json, no transcript unless the machines folder
  already exists) and still ends with WEBSHIP_INSTALL PASS or FAIL. A required item that is missing is a FAIL there
  (a real run would install it); WARN and TODO never fail the run.
  Writing into the engine folder (step 4) needs an elevated PowerShell; the other steps do not.

.PARAMETER Role          Workstation or BuildNode (default: the role in machine.json, else Workstation; BuildNode adds Docker + the auto-logon notes; Twinmotion becomes required)
.PARAMETER WebShipRoot   the toolkit folder (default: the folder two levels above this script)
.PARAMETER EngineDir     the engine's Engine folder (default: machine.json, else the Epic launcher's UE_5.9, else C:\Program Files\Epic Games\UE_5.9\Engine)
.PARAMETER DataRoot      inbox\ jobs\ out\ machines\ live here (default C:\WebShipData; a NAS share works)
.PARAMETER ProjectsRoot  new projects go here (default C:\WebShipProjects)
.PARAMETER Update        replace the engine plugin when the toolkit's is newer
.PARAMETER SkipWinget    do not run winget; report what is missing
.PARAMETER UnrealInstaller      UnrealEngineInstaller.msi for 5.9 (Epic Developer Portal > Unreal Engine > Downloads >
                                Offline Installer): installed silently into <Program Files>\Epic Games\UE_5.9
.PARAMETER TwinmotionInstaller  a Twinmotion 2027.1 installer (.msi silent, .exe interactive)
.PARAMETER WaitForEpic   minutes to wait for the Launcher to finish installing Unreal 5.9 / Twinmotion (default 0: do not wait)
.PARAMETER SkipEpic      do not install or open the Epic Games Launcher, run no Epic installer: check only, as before
.PARAMETER ShareTwinmotion  on the machine that installed Twinmotion 2027.1 with the Launcher: publish it to
                         <DataRoot>\installers\Twinmotion2027.1 (Copy-Twinmotion.ps1), so every other machine installs it by copy
.PARAMETER UpgradeBlender  bring an installed Blender to the latest release (default: an installed Blender is kept)
.PARAMETER SelfTest      at the end, step 9: Test-WebShipMachine.ps1 (a project from the template, baked and exported:
                         a few minutes, a GPU bake opens an editor window), then the machine report again with its result

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1 -CheckOnly
  powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1 -WaitForEpic 180
  powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1 -Role BuildNode -UnrealInstaller D:\UnrealEngineInstaller.msi
#>
[CmdletBinding()]
param(
    [ValidateSet("Workstation", "BuildNode")] [string] $Role,
    [string] $WebShipRoot,
    [string] $EngineDir,
    [string] $DataRoot,
    [string] $ProjectsRoot,
    [string] $UnrealInstaller,
    [string] $TwinmotionInstaller,
    [int] $WaitForEpic = 0,
    [switch] $CheckOnly,
    [switch] $Update,
    [switch] $SkipWinget,
    [switch] $SkipEpic,
    [switch] $SelfTest,
    [switch] $UpgradeBlender,
    [switch] $ShareTwinmotion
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
# puppeteer-core (screenshots, plant impostors) asks for 22.12 (Tools\three\package-lock.json "engines"); npm only warns.
# The same number is in Tools\setup-pc.ps1 and webship\machine_report.py (Tests\test_install.py compares them).
$MinNode = [version]"22.12"
# The Twinmotion the installer installs (released 2026-12-15) and the versions it accepts. The automatic .tm export
# (Tools\twinmotion\driver.py) needs a step profile per version (Tools\twinmotion\profiles\<version>.json): machine.json
# gets the newest installed version that HAS one, so installing 2027.1 never points the driver at a UI it has no table for.
$TwinmotionTarget = "2027.1"
$SupportedTwinmotion = @("2027.1", "2026.2", "2025.2")      # same list as webship\machine_report.py SUPPORTED_TWINMOTION

function Say([string] $State, [string] $What, [string] $Detail = "") {
    $tag = switch ($State) { "OK" { "[ OK ]" } "WARN" { "[WARN]" } "FAIL" { "[FAIL]" } default { "[TODO]" } }
    $color = switch ($State) { "OK" { "Green" } "WARN" { "Yellow" } "FAIL" { "Red" } default { "Cyan" } }
    switch ($State) { "FAIL" { $script:fails++ } "WARN" { $script:warns++ } "TODO" { $script:todos++ } }
    Write-Host ("{0} {1}{2}" -f $tag, $What, $(if ($Detail) { ": $Detail" } else { "" })) -ForegroundColor $color
}

function Step([string] $Title) { Write-Host ""; Write-Host "== $Title" -ForegroundColor White }

# The editors running from this engine: they keep the engine plugin's DLL open, so it cannot be replaced.
function Get-OpenEditors {
    $bin = (Join-Path $EngineDir "Binaries\Win64").TrimEnd('\') + "\"
    @(Get-Process -Name "UnrealEditor", "UnrealEditor-Cmd" -ErrorAction SilentlyContinue |
        Where-Object { -not $_.Path -or $_.Path.StartsWith($bin, [StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { $_.Id })
}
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
if (-not $Role) { $Role = if ($M.role -eq "buildnode") { "BuildNode" } else { "Workstation" } }     # an update keeps the machine's role
$MachineFile = Get-WebShipMachineFile
$HostName = $env:COMPUTERNAME
$PF = $env:ProgramFiles
$launcherDat = if ($env:WEBSHIP_LAUNCHER_DAT) { $env:WEBSHIP_LAUNCHER_DAT } else { Join-Path $env:ProgramData "Epic\UnrealEngineLauncher\LauncherInstalled.dat" }

if (-not $DataRoot) { $DataRoot = $M.data_root }
if (-not $ProjectsRoot) { $ProjectsRoot = $M.projects_root }
function Resolve-EngineDir([string] $Given) {
    # -EngineDir wins; else machine.json; else where the Launcher put UE_5.9 (also called again after step 1 installs it)
    if ($Given) { return $Given }
    $d = $M.engine_dir
    if (-not (Test-Path -LiteralPath (Join-Path $d "Build\Build.version"))) {
        $dat = if (Test-Path -LiteralPath $launcherDat) { Get-JsonFile $launcherDat } else { $null }
        if ($dat) {
            $ue = @($dat.InstallationList | Where-Object { $_.InstallLocation -and (Split-Path -Leaf $_.InstallLocation) -eq "UE_5.9" }) | Select-Object -First 1
            if ($ue) { $d = Join-Path $ue.InstallLocation "Engine" }
        }
    }
    return $d
}
$EngineDirGiven = $EngineDir
$EngineDir = Resolve-EngineDir $EngineDirGiven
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

# ---------------------------------------------------------------- 1. Unreal + Twinmotion
Step "1  Unreal Engine 5.9 and Twinmotion $TwinmotionTarget"

function Get-UeVersion([string] $Dir) {
    # "5.9.1" for the Engine folder of an installed engine, $null when there is none
    $f = Join-Path $Dir "Build\Build.version"
    if (-not (Test-Path -LiteralPath $f)) { return $null }
    $b = Get-JsonFile $f
    if (-not $b) { return $null }
    return ("{0}.{1}.{2}" -f $b.MajorVersion, $b.MinorVersion, $b.PatchVersion)
}

function Get-LauncherInstalls {
    $dat = if (Test-Path -LiteralPath $launcherDat) { Get-JsonFile $launcherDat } else { $null }
    if ($dat) { return @($dat.InstallationList | Where-Object { $_.InstallLocation }) } else { return @() }
}

function Get-TwinmotionVersion([string] $Folder, [string] $Fallback) {
    # The version an install REALLY is: the one-line file every install carries (StaticConfig\online.cloudpublishing,
    # "2027.1.0"), else $Fallback (the Launcher's list, the folder name). The folder name is no proof: the Launcher
    # updates an install in place, and on 2026-12-22 C:\Program Files\Epic Games\Twinmotion2026.2 held 2027.1, so this
    # script said "2027.1 not installed" on a PC running it. Same rule as webship\machine_report.py.
    $f = Join-Path $Folder "Twinmotion\Binaries\Win64\StaticConfig\online.cloudpublishing"
    if (Test-Path -LiteralPath $f) {
        $m = [regex]::Match([string](Get-Content -LiteralPath $f -TotalCount 1 -ErrorAction SilentlyContinue), "^\s*(\d{4}\.\d+)")
        if ($m.Success) { return $m.Groups[1].Value }
    }
    return $Fallback
}

function Get-TwinmotionInstalls {
    # Every Twinmotion with its editor exe, newest first: the Launcher's list, then <Program Files>\Epic Games\Twinmotion*
    $found = @()
    foreach ($i in Get-LauncherInstalls) {
        if ((Split-Path -Leaf $i.InstallLocation) -like "Twinmotion*") {
            $found += [pscustomobject]@{ Folder = $i.InstallLocation; Version = (Get-TwinmotionVersion $i.InstallLocation ([regex]::Match([string]$i.AppVersion, "\d{4}\.\d+").Value)) }
        }
    }
    foreach ($root in @("$PF\Epic Games", $PF)) {
        if (-not (Test-Path -LiteralPath $root)) { continue }
        foreach ($d in @(Get-ChildItem -LiteralPath $root -Directory -Filter "Twinmotion*" -ErrorAction SilentlyContinue)) {
            if (-not ($found | Where-Object { $_.Folder -eq $d.FullName })) {
                $found += [pscustomobject]@{ Folder = $d.FullName; Version = (Get-TwinmotionVersion $d.FullName ([regex]::Match($d.Name, "\d{4}\.\d+").Value)) }
            }
        }
    }
    return @($found | Where-Object { Test-Path -LiteralPath (Join-Path $_.Folder "Twinmotion\Binaries\Win64\TwinmotionCookedEditor-Win64-Shipping.exe") } |
        Sort-Object { Get-VersionObject $_.Version } -Descending)
}

function Find-EpicLauncher {
    # the com.epicgames.launcher:// handler names the Launcher's exe; else its standard folders
    $cands = @()
    try {
        $cmd = (Get-ItemProperty -LiteralPath "Registry::HKEY_CLASSES_ROOT\com.epicgames.launcher\shell\open\command" -ErrorAction Stop).'(default)'
        $m = [regex]::Match([string]$cmd, '"([^"]+\.exe)"')
        if ($m.Success) { $cands += $m.Groups[1].Value }
    } catch { }
    $cands += @("$PF\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
                "${env:ProgramFiles(x86)}\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
                "${env:ProgramFiles(x86)}\Epic Games\Launcher\Portal\Binaries\Win32\EpicGamesLauncher.exe")
    return ($cands | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1)
}

function Test-Admin {
    ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Find-Installer([string] $What, [string] $Given, [string] $Folder, [string[]] $Patterns) {
    # -UnrealInstaller / -TwinmotionInstaller, else the newest match in <DataRoot>\installers\<Folder> (a studio drops
    # the offline installers there once, on the shared data_root)
    if ($Given) {
        if (Test-Path -LiteralPath $Given -PathType Leaf) { return (Resolve-Path -LiteralPath $Given).Path }
        Say FAIL $What "installer not found: $Given"; return $null
    }
    $dir = Join-Path (Join-Path $DataRoot "installers") $Folder
    if (-not (Test-Path -LiteralPath $dir)) { return $null }
    foreach ($p in $Patterns) {
        $f = Get-ChildItem -LiteralPath $dir -File -Filter $p -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($f) { return $f.FullName }
    }
    return $null
}

function Invoke-Installer([string] $What, [string] $File, [string[]] $MsiProps) {
    # .msi: msiexec /qn (needs this shell elevated: a silent msiexec cannot raise a UAC prompt); .exe: run in the open
    # and waited for (no silent switch is documented for one). $true when it ended with 0 or 3010 (reboot wanted).
    Unblock-File -LiteralPath $File -ErrorAction SilentlyContinue
    if ($File -match '\.msi$') {
        if (-not (Test-Admin)) { Say FAIL $What "$File needs an elevated PowerShell (Run as administrator) for a silent msiexec"; return $false }
        $log = Join-Path ([IO.Path]::GetTempPath()) ("webship-" + ($What -replace '\W', '') + "-msi.log")
        Write-Host "   installing $What silently from $File (log $log); this takes a while ..." -ForegroundColor DarkGray
        $a = @("/i", "`"$File`"", "/qn", "/norestart", "/l+", "`"$log`"") + $MsiProps
        $p = Start-Process -FilePath "msiexec.exe" -ArgumentList $a -Wait -PassThru
        if ($p.ExitCode -in 0, 3010) { return $true }
        Say FAIL $What "msiexec ended with exit $($p.ExitCode) for $File (log $log)"; return $false
    }
    Write-Host "   running ${File}: finish the installer's window, this script waits for it ..." -ForegroundColor DarkGray
    $p = Start-Process -FilePath $File -Wait -PassThru
    if ($p.ExitCode -eq 0) { return $true }
    Say WARN $What "$File ended with exit $($p.ExitCode)"; return $false
}

$winget = Find-Command @("winget") @("$env:LOCALAPPDATA\Microsoft\WindowsApps\winget.exe")
$ueOk = (Get-UeVersion $EngineDir) -like "5.9.*"
# ALREADY INSTALLED = NEXT for the engine (any 5.9). Twinmotion $TwinmotionTarget is ENFORCED (owner, 2026-12-20): only
# that version counts, an older one beside it changes nothing.
$tmHasTarget = [bool](@(Get-TwinmotionInstalls) | Where-Object { $_.Version -eq $TwinmotionTarget })
$launcher = Find-EpicLauncher
$launcherOpened = $false

if (-not $CheckOnly -and -not $SkipEpic -and (-not $ueOk -or -not $tmHasTarget)) {
    # (a) offline installers: the only unattended route Epic documents (UnrealEngineInstaller.msi, Developer Portal)
    if (-not $ueOk) {
        $msi = Find-Installer "Unreal Engine" $UnrealInstaller "UE_5.9" @("UnrealEngineInstaller*.msi", "*.msi")
        if ($msi) {
            $ueRoot = Join-Path $PF "Epic Games\UE_5.9"
            # Source stays on (the GPU Lightmass patch is built from it), Android stays on (the native Quest app);
            # the platforms WebShip never targets and the debug symbols (tens of GB) are left out.
            $props = @("INSTALLLOCATION=`"$ueRoot`"", "INSTALL_CREATE_SHORTCUT=1", "ENGINE_SOURCE_CHECKED=1", "ENGINE_ANDROID_CHECKED=1",
                       "ENGINE_SYMBOLS_CHECKED=0", "ENGINE_IOS_CHECKED=0", "ENGINE_TVOS_CHECKED=0", "ENGINE_LUMIN_CHECKED=0",
                       "ENGINE_HOLOLENS_CHECKED=0", "ENGINE_LINUX_CHECKED=0")
            if ((Invoke-Installer "Unreal Engine" $msi $props) -and -not $EngineDirGiven) { $EngineDir = Join-Path $ueRoot "Engine" }
            $ueOk = (Get-UeVersion $EngineDir) -like "5.9.*"
        }
    }
    if (-not $tmHasTarget) {
        $tmShare = Join-Path $DataRoot "installers\Twinmotion$TwinmotionTarget"
        $tmDest = Join-Path $PF "Epic Games\Twinmotion$TwinmotionTarget"
        if (-not $TwinmotionInstaller -and (Test-Path -LiteralPath (Join-Path $tmShare "share.json"))) {
            # a published Launcher install: copied, no click (Copy-Twinmotion.ps1)
            if (-not (Test-Writable (Join-Path $PF "Epic Games"))) { Say FAIL "Twinmotion $TwinmotionTarget" "the studio share has it ($tmShare), but this account cannot write into $PF\Epic Games: run this script in an elevated PowerShell" }
            else {
                $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
                $co = @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "Copy-Twinmotion.ps1") -Action Install -Share $tmShare -Folder $tmDest -Version $TwinmotionTarget 2>&1 | ForEach-Object { "$_" })
                $ErrorActionPreference = $prev
                $co | ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
                if (-not ($co | Where-Object { $_ -match "^WEBSHIP_TMCOPY PASS" })) { Say FAIL "Twinmotion $TwinmotionTarget" "the copy from $tmShare failed (see above)" }
            }
        }
        else {
            $tmi = Find-Installer "Twinmotion" $TwinmotionInstaller "Twinmotion$TwinmotionTarget" @("*.msi", "*.exe")
            if ($tmi) { [void](Invoke-Installer "Twinmotion" $tmi @()) }
        }
        $tmHasTarget = [bool](@(Get-TwinmotionInstalls) | Where-Object { $_.Version -eq $TwinmotionTarget })
    }
    # (b) the Epic Games Launcher: installed with winget when missing, then opened where the click is needed
    if (-not $ueOk -or -not $tmHasTarget) {
        if (-not $launcher -and $winget -and -not $SkipWinget) {
            Write-Host "   installing EpicGames.EpicGamesLauncher ..." -ForegroundColor DarkGray
            & $winget install --id EpicGames.EpicGamesLauncher --exact --silent --accept-package-agreements --accept-source-agreements | Out-Host
            $launcher = Find-EpicLauncher
        }
        if ($launcher) {
            # com.epicgames.launcher://ue opens the Unreal Engine section (Library holds the engine versions); for
            # Twinmotion alone the Launcher is just started
            try { if (-not $ueOk) { Start-Process "com.epicgames.launcher://ue" } else { Start-Process -FilePath $launcher } }
            catch { Start-Process -FilePath $launcher }
            $launcherOpened = $true
        }
    }
    # -WaitForEpic: done = listed in LauncherInstalled.dat, which the Launcher writes when an install has FINISHED (the
    # engine folder exists, half-filled, long before that)
    if ($launcherOpened -and $WaitForEpic -gt 0) {
        Write-Host "   waiting up to $WaitForEpic min for the Launcher (sign in, then install what the [TODO] lines below name; Ctrl+C stops, run this again later) ..." -ForegroundColor DarkGray
        $until = (Get-Date).AddMinutes($WaitForEpic)
        while ((Get-Date) -lt $until) {
            $li = Get-LauncherInstalls
            $ueDone = $ueOk -or [bool]($li | Where-Object { (Split-Path -Leaf $_.InstallLocation) -eq "UE_5.9" })
            $tmDone = $tmHasTarget -or [bool]($li | Where-Object { (Split-Path -Leaf $_.InstallLocation) -like "Twinmotion*" -and "$($_.AppVersion)" -match ([regex]::Escape($TwinmotionTarget)) })
            if ($ueDone -and $tmDone) { break }
            Start-Sleep -Seconds 30
        }
        $EngineDir = Resolve-EngineDir $EngineDirGiven
    }
}
$Python = Get-EnginePython $EngineDir          # step 1 may have installed the engine

$ueVer = Get-UeVersion $EngineDir
$ueOk = $false
$epicHint = if ($launcherOpened) { " The Epic Games Launcher is open: sign in if asked." } elseif (-not $launcher) { " The Epic Games Launcher is not installed either (winget install --id EpicGames.EpicGamesLauncher --exact)." } else { "" }
$againHint = "Run this script again when it is done (or with -WaitForEpic 240 to wait for it)."
if ($ueVer -like "5.9.*") { Say OK "Unreal Engine" "$ueVer ($EngineDir)"; $ueOk = $true }
elseif ($ueVer) { Say FAIL "Unreal Engine" "$ueVer found in $EngineDir; WebShip is built for 5.9. Epic Games Launcher > Unreal Engine > Library > + > 5.9, or pass -EngineDir" }
else {
    Say FAIL "Unreal Engine" ("5.9 not found in $EngineDir. Epic Games Launcher > Unreal Engine > Library > + (Install Engine) > 5.9 > Install.$epicHint $againHint " +
        "Unattended: -UnrealInstaller <UnrealEngineInstaller.msi> (Epic Developer Portal, offline installer), or pass -EngineDir")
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

$tmFound = @(Get-TwinmotionInstalls)
$tmTarget = $tmFound | Where-Object { $_.Version -eq $TwinmotionTarget } | Select-Object -First 1
$how = "Epic Games Launcher > Twinmotion > Install > $TwinmotionTarget, then open it once and sign in.$epicHint No click on the other machines: once one machine has it, run this script there with -ShareTwinmotion"
$tmShareDir = Join-Path $DataRoot "installers\Twinmotion$TwinmotionTarget"
if ($tmTarget) {
    $copied = Test-Path -LiteralPath (Join-Path $tmTarget.Folder ".webship-copied")
    Say OK "Twinmotion $TwinmotionTarget" "$($tmTarget.Folder)$(if ($copied) { ' (copied from the studio share: the Launcher does not update it)' })"
    if ($ShareTwinmotion) {
        if ($copied) { Say WARN "Twinmotion share" "this machine's Twinmotion is itself a copy: publish from the machine that installed it with the Launcher" }
        elseif ($CheckOnly) { Say OK "Twinmotion share" "a real run publishes $($tmTarget.Folder) to $tmShareDir" }
        else {
            $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
            $co = @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "Copy-Twinmotion.ps1") -Action Publish -Share $tmShareDir -Folder $tmTarget.Folder -Version $TwinmotionTarget 2>&1 | ForEach-Object { "$_" })
            $ErrorActionPreference = $prev
            $co | ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
            if ($co | Where-Object { $_ -match "^WEBSHIP_TMCOPY PASS" }) { Say OK "Twinmotion share" "published to ${tmShareDir}: the other machines install it from there with no click" }
            else { Say FAIL "Twinmotion share" "publishing to $tmShareDir failed (see above)" }
        }
    }
}
elseif ($ShareTwinmotion) { Say WARN "Twinmotion share" "nothing to publish: Twinmotion $TwinmotionTarget is not installed here" }
elseif ($tmFound.Count -gt 0) { Say FAIL "Twinmotion $TwinmotionTarget" "required, not installed (found $(($tmFound | ForEach-Object { $_.Version }) -join ', '): they stay, but do not count): $how $againHint" }
else { Say FAIL "Twinmotion $TwinmotionTarget" "required, not installed: $how $againHint" }
foreach ($t in $tmFound | Where-Object { $SupportedTwinmotion -notcontains $_.Version }) {
    Say WARN "Twinmotion $($t.Version)" "$($t.Folder): the supported versions are $($SupportedTwinmotion -join ', ')"
}
# The Twinmotion the automatic .tm export drives (machine.json twinmotion_exe + twinmotion_version): the newest installed
# version that has a step profile, else the newest installed (the driver then says it has no profile for it).
$tmProfiles = Join-Path $Toolkit "Tools\twinmotion\profiles"
$tmAuto = $tmFound | Where-Object { Test-Path -LiteralPath (Join-Path $tmProfiles "$($_.Version).json") } | Select-Object -First 1
$tmAutoProfiled = [bool]$tmAuto
if (-not $tmAuto) { $tmAuto = $tmFound | Select-Object -First 1 }
$tmExe = $null; $tmVer = $null
if ($tmAuto) {
    $tmExe = Join-Path $tmAuto.Folder "Twinmotion\Binaries\Win64\TwinmotionCookedEditor-Win64-Shipping.exe"
    $tmVer = $tmAuto.Version
    $noProfile = "a .tm saved in $TwinmotionTarget does not open in older versions: export its Datasmith file from Twinmotion $TwinmotionTarget by hand until a $TwinmotionTarget profile is calibrated (Tools\twinmotion\driver.py calibrate)"
    if (-not $tmAutoProfiled) { Say WARN "Twinmotion .tm export" "no driver profile for Twinmotion $tmVer in ${tmProfiles}: the automatic .tm export cannot drive it; $noProfile" }
    elseif ($tmTarget -and $tmVer -ne $TwinmotionTarget) { Say WARN "Twinmotion .tm export" "runs Twinmotion $tmVer (no driver profile for $TwinmotionTarget yet); $noProfile" }
    else { Say OK "Twinmotion .tm export" "runs Twinmotion $tmVer (driver profile $tmVer.json)" }
}

# ---------------------------------------------------------------- 2. winget packages
Step "2  Tools (winget)"
# Id, label, required, detector (returns the path/version text or $null)
$packages = @(
    @{ Id = "Git.Git"; Label = "Git"; Required = $true
       Find = { Find-Command @("git") @("$PF\Git\cmd\git.exe") } },
    @{ Id = "OpenJS.NodeJS.LTS"; Label = "Node.js"; Required = $true
       Find = { $n = Find-Command @("node") @("$PF\nodejs\node.exe"); if ($n) { $v = (& $n -v) -replace "^v", ""; if ((Get-VersionObject $v) -ge $MinNode) { "$v ($n)" } else { $null } } else { $null } }
       Old = { $n = Find-Command @("node") @("$PF\nodejs\node.exe"); if ($n) { "$((& $n -v) -replace '^v', '') ($n) is older than $MinNode" } else { $null } } },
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
    # A missing Blender is installed at the latest release (winget). An installed one is KEPT (already installed = next);
    # -UpgradeBlender brings it to the latest (winget upgrade). The add-on and machine.json follow the newest found.
    @{ Id = "BlenderFoundation.Blender"; Label = "Blender 4.2+ (for .blend scenes)"; Required = $false; Upgrade = $true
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
    elseif ($found -and $p.Upgrade -and $UpgradeBlender -and -not $CheckOnly -and -not $SkipWinget -and $winget) {
        # 0x8A15002B (-1978335189): no newer version; another non-zero: the upgrade failed, the installed one stays
        Write-Host "   upgrading $($p.Id) to the latest release ..." -ForegroundColor DarkGray
        & $winget upgrade --id $p.Id --exact --silent --accept-package-agreements --accept-source-agreements | Out-Host
        $up = $LASTEXITCODE
        Update-SessionPath
        $found = & $p.Find
        if ($up -eq 0) { $found = "$found (upgraded to the latest)" }
        elseif ($up -eq -1978335189) { $found = "$found (the latest)" }
        else { Say WARN $p.Label "winget upgrade --id $($p.Id) ended with exit ${up}: the installed version stays" }
    }
    if ($found) { Say OK $p.Label "$found" }
    else {
        $why = if ($CheckOnly) { "missing (a real run installs it: winget install --id $($p.Id) --exact)" }
               elseif ($SkipWinget -or -not $winget) { "missing: winget install --id $($p.Id) --exact --accept-package-agreements --accept-source-agreements" }
               else { "still missing after winget install --id $($p.Id) (a new PowerShell may be needed to see it)" }
        $old = if ($p.Old) { & $p.Old } else { $null }          # there, but too old: "missing" would be wrong
        if ($old) { $why = $old + ": " + ($why -replace "^(still )?missing( after)?:? ?", "") }
        if ($p.Required) { Say FAIL $p.Label $why } else { Say WARN $p.Label $why }
    }
}

# The WebShip for Blender add-on goes into every Blender 4.2+ found; the zip is built from Tools\blender\webship_export
# with Blender's own "extension build". Two places:
# - an ordinary run: this account's user repository (blender --command extension install-file -r user_default -e <zip>);
# - an administrator's run: Blender's own "System" repository (<Blender>\X.Y\extensions\system), which every account of the
#   PC sees: on a school PC the administrator account is not the one that works in Blender. It is switched on for the
#   account that runs this; Blender keeps that switch per account, so each other one ticks it once (Preferences > Add-ons).
#   A copy this account already has in its user repository is kept up to date and stays the one in use.
# -CheckOnly only reports. Skipped when no Blender is there.
$blenders = @(Get-BlenderInstalls)
$forAll = (Test-Admin) -or [bool]$env:WEBSHIP_SHARED_TOOLS          # the variable: the tests' stand-in for an administrator
$addonSrc = Join-Path $Toolkit "Tools\blender\webship_export"
$addonVer = Get-ManifestVersion (Join-Path $addonSrc "blender_manifest.toml")
if ($blenders.Count -eq 0) { Say WARN "WebShip for Blender add-on" "no Blender 4.2+ found: only a .blend scene needs it (see Blender above)" }
elseif (-not $addonVer) { Say WARN "WebShip for Blender add-on" "$addonSrc has no blender_manifest.toml in this toolkit" }
else {
    $zip = $null
    foreach ($b in $blenders) {
        $mm = "{0}.{1}" -f $b.Version.Major, $b.Version.Minor
        $label = "WebShip for Blender add-on (Blender $mm)"
        $userDir = if ($env:BLENDER_USER_RESOURCES) { $env:BLENDER_USER_RESOURCES } else { Join-Path $env:APPDATA "Blender Foundation\Blender\$mm" }
        $dest = Join-Path $userDir "extensions\user_default\webship_export"
        $sysExt = if ($env:BLENDER_SYSTEM_EXTENSIONS) { $env:BLENDER_SYSTEM_EXTENSIONS } else { Join-Path (Split-Path -Parent $b.Exe) "$mm\extensions" }
        $sysDest = Join-Path $sysExt "system\webship_export"
        $have = Get-ManifestVersion (Join-Path $dest "blender_manifest.toml")
        $sysHave = Get-ManifestVersion (Join-Path $sysDest "blender_manifest.toml")
        $needSys = $forAll -and $sysHave -ne $addonVer
        $needUser = if ($have) { $have -ne $addonVer } else { -not $forAll -and -not $sysHave }
        if (-not $needSys -and -not $needUser) {
            if (-not $have -and $sysHave -ne $addonVer) { Say WARN $label "version $sysHave installed for every account, the toolkit has ${addonVer}: run this in an elevated PowerShell" }
            else { Say OK $label "version $addonVer in $(@($(if ($have) { $dest }), $(if ($sysHave) { $sysDest })) -ne $null -join ' and ')" }
            continue
        }
        $was = if ($have) { $have } else { $sysHave }
        $why = if ($was -and $was -ne $addonVer) { "version $was installed, the toolkit has $addonVer" } elseif ($was) { "not installed for the other accounts" } else { "not installed" }
        if ($CheckOnly) { Say WARN $label "$why (a real run installs it: blender --command extension install-file -r user_default, or for every account when run as administrator)"; continue }
        if (-not $zip) {
            $zip = Join-Path ([IO.Path]::GetTempPath()) ("webship_export-" + [guid]::NewGuid().ToString("N") + ".zip")
            $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
            $bo = @(& $b.Exe -b --command extension build --source-dir $addonSrc --output-filepath $zip 2>&1 | ForEach-Object { "$_" })
            $ErrorActionPreference = $prev
            if (-not (Test-Path -LiteralPath $zip)) { Say WARN $label "could not build the add-on package: $(($bo | Select-Object -Last 2) -join ' | ')"; $zip = $null; continue }
        }
        if ($needUser) {
            $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
            $io = @(& $b.Exe -b --command extension install-file -r user_default -e $zip 2>&1 | ForEach-Object { "$_" })
            $ErrorActionPreference = $prev
            if ((Get-ManifestVersion (Join-Path $dest "blender_manifest.toml")) -eq $addonVer) { Say OK $label "$why -> version $addonVer installed in $dest" }
            else { Say WARN $label "install-file did not install it: $(($io | Select-Object -Last 2) -join ' | '). Install the zip by hand: Blender > Edit > Preferences > Get Extensions > Install from Disk" }
        }
        if ($needSys) {
            try {
                if (Test-Path -LiteralPath $sysDest) { Remove-Item -LiteralPath $sysDest -Recurse -Force }
                New-Item -ItemType Directory -Force $sysDest | Out-Null
                Expand-Archive -LiteralPath $zip -DestinationPath $sysDest -Force
            } catch { Say WARN $label "could not write $sysDest ($($_.Exception.Message)): close Blender and run this again"; continue }
            $on = "this account uses its own copy"
            if (-not $have) {
                $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
                $eo = @(& $b.Exe -b --python-expr "import addon_utils, bpy; ok = addon_utils.enable('bl_ext.system.webship_export', default_set=True); bpy.ops.wm.save_userpref(); print('WEBSHIP_ADDON', bool(ok))" 2>&1 | ForEach-Object { "$_" })
                $ErrorActionPreference = $prev
                $on = if ($eo -contains "WEBSHIP_ADDON True") { "switched on for this account" } else { "NOT switched on for this account: tick it too" }
            }
            Say OK $label "$why -> version $addonVer installed for every account in $sysDest; $on; each other account ticks it once: Blender > Edit > Preferences > Add-ons > WebShip"
        }
    }
    if ($zip -and (Test-Path -LiteralPath $zip)) { Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue }
}

# ---------------------------------------------------------------- 3. toolkit
Step "3  Toolkit"
$wsps = Join-Path $Toolkit "Tools\webship.ps1"
$pluginSrc = Join-Path $Toolkit "Plugins\WebShip"
$tkVersion = $null
if (Test-Path -LiteralPath (Join-Path $pluginSrc "WebShip.uplugin")) { $tkVersion = (Get-JsonFile (Join-Path $pluginSrc "WebShip.uplugin")).VersionName }
# the scripts the WebShip panel's buttons start: an engine-installed plugin finds them here (machine.json webship_root)
$missing = @("tm-step.ps1", "prepare.ps1", "setup-project.ps1", "setup-pc.ps1", "three\export-all.ps1") | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Toolkit "Tools\$_")) }
if ((Test-Path -LiteralPath $wsps) -and $missing.Count -gt 0) { Say FAIL "Toolkit" "$Toolkit is incomplete (no Tools\$($missing -join ', no Tools\')): the WebShip panel's buttons need them. Unzip the toolkit again" }
elseif (Test-Path -LiteralPath $wsps) { Say OK "Toolkit" "$Toolkit (version $tkVersion)" }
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
    # The build ids Unreal compares before it loads a plugin's DLL: the engine's own (Binaries\Win64\UnrealEditor.modules,
    # else Build.version's changelist) and the one a plugin folder was compiled for.
    $bid = { param($dir) $f = Join-Path $dir "Binaries\Win64\UnrealEditor.modules"; if (Test-Path -LiteralPath $f) { try { (Get-Content -LiteralPath $f -Raw | ConvertFrom-Json).BuildId } catch { $null } } }
    $engBid = & $bid $EngineDir
    if (-not $engBid) { try { $engBid = "$((Get-Content -LiteralPath (Join-Path $EngineDir "Build\Build.version") -Raw | ConvertFrom-Json).Changelist)" } catch { } }
    $tkBid = & $bid $pluginSrc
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
        $inBid = & $bid $pluginDst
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
        # Never copy a plugin this engine refuses to load: it would replace one that may work, and the run would say PASS.
        if ($engBid -and $tkBid -and $tkBid -ne $engBid) {
            $e = 0L; $t = 0L
            $fix = if ([long]::TryParse($engBid, [ref]$e) -and [long]::TryParse($tkBid, [ref]$t) -and $e -lt $t) { "update Unreal: Epic Games Launcher > Unreal Engine > Library > 5.9 > (arrow) > Update, then run this again" }
                   else { "get the WebShip release made for your Unreal (github.com/urbandronedesign/WebShip/releases), or rebuild the plugin with Visual Studio" }
            Say FAIL "Engine plugin" "$reason, but this toolkit's plugin is made for Unreal build $tkBid and this Unreal is build ${engBid}, which would refuse to load it: not copied. Fix: $fix"
        }
        elseif ($CheckOnly) { Say WARN "Engine plugin" "$reason (a real run copies it to $pluginDst)" }
        elseif ($open = Get-OpenEditors) { Say FAIL "Engine plugin" "${reason}, but Unreal is open (pid $($open -join ', ')) and holds the plugin's files: close every Unreal window, then run this again" }
        elseif (-not (Test-Writable (Split-Path $pluginDst -Parent))) { Say FAIL "Engine plugin" "$reason, but this account cannot write into $EngineDir\Plugins: run this script in an elevated PowerShell (Run as administrator)" }
        else {
            New-Item -ItemType Directory -Force $pluginDst | Out-Null
            # /R /W: robocopy's own default for a file in use is a million retries, 30 s apart
            & robocopy $pluginSrc $pluginDst /MIR /R:3 /W:2 /XD Intermediate Saved .git /NFL /NDL /NJH /NJS /NP | Out-Null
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
    & robocopy $tplSrc $tplDst /MIR /R:3 /W:2 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Say FAIL "WebXR template" "robocopy failed (exit $LASTEXITCODE) copying to $tplDst" }
    else {
        [IO.File]::WriteAllText($tplVerFile, "$tkVersion`n", (New-Object Text.UTF8Encoding($false)))
        Say OK "WebXR template" "installed in ${tplDst}: Unreal's Project Browser > New Project > Architecture > WebXR (WebShip) (restart Unreal to see it)"
    }
}

# The WebShip tile in Unreal's Project Browser (New Project, left column, beside Games / Film / Architecture ...). The
# engine reads a TemplateCategories.ini from the Templates folder of every DISCOVERED plugin, enabled or not
# (GameProjectGenerationModule.cpp LoadTemplateCategories), and Epic's own Templates folder can hold only its one file:
# so the category lives in the plugin (Plugins\WebShip\Templates) and the template, in the engine's folder, names it
# (Categories=WebShip, besides AEC). A template installed before the tile existed gets its TemplateDefs.ini refreshed
# from the toolkit (the template build copies that file unchanged).
$catIni = Join-Path $pluginDst "Templates\TemplateCategories.ini"
$defsSrc = Join-Path $Toolkit "Tools\template\TP_WebXR_BP\Config\TemplateDefs.ini"
$defsDst = Join-Path $tplDst "Config\TemplateDefs.ini"
if ($ueOk -and (Test-Path -LiteralPath $defsSrc) -and (Test-Path -LiteralPath $defsDst) -and
    ((Get-FileHash -LiteralPath $defsSrc).Hash -ne (Get-FileHash -LiteralPath $defsDst).Hash)) {
    if ($CheckOnly) { Say WARN "WebXR template" "its TemplateDefs.ini is older than the toolkit's (a real run refreshes it)" }
    elseif (-not (Test-Writable (Split-Path $defsDst -Parent))) { Say FAIL "WebXR template" "cannot refresh ${defsDst}: run this script in an elevated PowerShell" }
    else { Copy-Item -LiteralPath $defsSrc -Destination $defsDst -Force; Say OK "WebXR template" "TemplateDefs.ini refreshed from the toolkit" }
}
if (-not $ueOk) { }
elseif (-not (Test-Path -LiteralPath (Join-Path $tplDst "Config\TemplateDefs.ini"))) { Say WARN "WebShip tile in Unreal" "no WebXR template installed (see the line above)" }
elseif (Test-Path -LiteralPath $catIni) { Say OK "WebShip tile in Unreal" "Project Browser > New Project > WebShip > WebXR (WebShip) (restart Unreal to see it)" }
else { Say WARN "WebShip tile in Unreal" "no $catIni (the engine plugin is not installed from this toolkit): the template shows under Architecture only" }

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
        & robocopy $shared $pkg /MIR /R:3 /W:2 /NFL /NDL /NJH /NJS /NP | Out-Null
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
    if ($tmVer) { $setArgs += @("twinmotion_version=$tmVer") }
    # the newest Blender found; a blender_exe pinned OUTSIDE the standard folders (a portable build) stays
    $pinnedStd = $M.blender_exe -and ($blenders | Where-Object { $_.Exe -eq $M.blender_exe })
    if ($blenders.Count -gt 0 -and (-not $M.blender_exe -or $pinnedStd -or -not (Test-Path -LiteralPath $M.blender_exe))) { $setArgs += @("blender_exe=$($blenders[0].Exe)") }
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

# ---------------------------------------------------------------- 9. machine self-test (opt-in)
if ($SelfTest) {
    Step "9  Machine self-test (the template's scene, baked and exported here)"
    $tst = Join-Path $PSScriptRoot "Test-WebShipMachine.ps1"
    if ($CheckOnly) { Say OK "Machine self-test" "skipped in -CheckOnly (a real run bakes and exports the template's scene)" }
    elseif (-not $ueOk) { Say FAIL "Machine self-test" "no Unreal Engine 5.9: nothing to test with" }
    else {
        # The test runs in its OWN hidden console, its output in a log file shown here as it comes. 0.6.2 ran it in this
        # console: on 2026-12-22 the whole elevated install (this script, the test, the export) vanished one second
        # after an export editor exited, no error, no crash event, no result line: a console control event reaches
        # every process of a console, and the test's output, held back until its end, was lost with it. Its own
        # console keeps this script alive whatever happens in there, and the log (outside the test project, which the
        # next test deletes) keeps the evidence.
        $tDir = Join-Path $MachinesDir "selftest\$HostName"
        New-Item -ItemType Directory -Force $tDir | Out-Null
        $tLog = Join-Path $tDir "selftest-run.log"
        Remove-Item -LiteralPath $tLog, "$tLog.err" -Force -ErrorAction SilentlyContinue
        Write-Host "   log: $tLog" -ForegroundColor DarkGray
        $tp = Start-Process powershell.exe -WindowStyle Hidden -PassThru `
            -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$tst`"", "-EngineDir", "`"$EngineDir`"") `
            -RedirectStandardOutput $tLog -RedirectStandardError "$tLog.err"
        $null = $tp.Handle                     # without a handle taken now, ExitCode reads empty once it has exited
        $shown = 0
        $tout = @()
        while ($true) {
            $done = $tp.HasExited
            if (Test-Path -LiteralPath $tLog) {
                $tout = @(Get-Content -LiteralPath $tLog -ErrorAction SilentlyContinue)
                for (; $shown -lt $tout.Count; $shown++) { Write-Host "   $($tout[$shown])" -ForegroundColor DarkGray }
            }
            if ($done) { break }
            Start-Sleep -Seconds 2
        }
        $tp.WaitForExit()
        $tExit = $tp.ExitCode
        $tErr = @(Get-Content -LiteralPath "$tLog.err" -ErrorAction SilentlyContinue | Where-Object { $_.Trim() })
        $tErr | ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
        $tLine = ($tout | Where-Object { $_ -match "^WEBSHIP_SELFTEST" } | Select-Object -Last 1)
        if (-not $tLine) { Say FAIL "Machine self-test" "ended with no result line (exit code $tExit): the test was stopped or crashed, see $tLog" }
        elseif ($tExit -eq 0) { Say OK "Machine self-test" ("$tLine" -replace "^WEBSHIP_SELFTEST PASS:?\s*", "") }
        else { Say FAIL "Machine self-test" ("$tLine" -replace "^WEBSHIP_SELFTEST FAIL:?\s*", "") }
        # the report written in step 8 predates the test: write it again with the result in it
        $doctor = Join-Path $pluginSrc "Content\Python\webship\doctor.py"
        if (Test-Path -LiteralPath $Python) {
            $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
            & $Python -I -B $doctor --machine --engine $EngineDir --data-root $DataRoot 2>&1 | Out-Null
            $ErrorActionPreference = $prev
        }
    }
}

# ---------------------------------------------------------------- result
Write-Host ""
Write-Host ("{0} warning(s), {1} to do by hand, {2} failure(s)." -f $script:warns, $script:todos, $script:fails)
$result = if ($script:fails -eq 0) { "PASS" } else { "FAIL" }
Write-Host "WEBSHIP_INSTALL $result" -ForegroundColor $(if ($result -eq "PASS") { "Green" } else { "Red" })
if ($result -eq "PASS" -and -not $CheckOnly) {
    Write-Host "Next: open Unreal > New Project > WebShip > WebXR (WebShip). The WebShip panel's Start tab goes from the Datasmith"
    Write-Host "file to the web page and the headset with buttons, no PowerShell (Docs\USER_GUIDE.md)."
}
if ($script:transcribing) { try { Stop-Transcript | Out-Null } catch { } }
if ($result -eq "PASS") { exit 0 } else { exit 1 }
