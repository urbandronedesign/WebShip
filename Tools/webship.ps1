<#
.SYNOPSIS
  WebShip headless builds: the Meta Quest 3 APK and the web build (Wasm/WebGPU), from one project.

.DESCRIPTION
  Runs UAT BuildCookRun without opening the editor (works with the editor open: -nocompileeditor is added).
  Output: <Project>\Saved\WebShip\<Target>-<Config> (or -OutDir); logs in <Project>\Saved\WebShip\Logs.
  After a build, a report (sizes, and for the web: the engine stage check + "no VR content" check) is printed and
  written to WebShipReport.txt in the output folder.

.EXAMPLE
  .\webship.ps1 -Target Quest -Project D:\Projects\MyProject -Map /Game/Maps/Interior -Config Shipping -Install -Launch
  .\webship.ps1 -Target Quest -Project ... -Config Shipping -InstallOnly -Launch   # reinstall the last APK
  .\webship.ps1 -Target Web -Project ... -Map /Game/Maps/Interior -Config Shipping -Serve
  .\webship.ps1 -Target Web -Project ... -ServeOnly                                 # serve the last web build
#>
param(
    [Parameter(Mandatory = $true)] [ValidateSet("Quest", "Web")] [string] $Target,
    [Parameter(Mandatory = $true)] [string] $Project,
    [string] $Map,                                            # maps to cook, separated by '+'; default = GameDefaultMap
    [ValidateSet("Development", "Shipping")] [string] $Config = "Development",
    [string] $OutDir,                                         # default <Project>\Saved\WebShip\<Target>-<Config>
    [switch] $Clean,                                          # rebuild everything (UAT -clean)
    # Quest
    [switch] $Install,       # adb install -r after the build
    [switch] $InstallOnly,   # skip the build, install the last APK
    [switch] $Launch,        # start the app after installing
    # Web
    [switch] $Serve,         # serve the build after it's made (engine serve.py) and open the browser
    [switch] $ServeOnly,     # skip the build, serve the last one
    [int] $Port = 8952,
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

if ($Project -like "*.uproject") { $UProject = (Resolve-Path $Project).Path }
else { $UProject = (Get-ChildItem (Resolve-Path $Project).Path -Filter *.uproject | Select-Object -First 1).FullName }
if (-not $UProject) { throw "No .uproject found for $Project" }
$ProjectDir  = Split-Path -Parent $UProject
$ProjectName = [IO.Path]::GetFileNameWithoutExtension($UProject)
if (-not $OutDir) { $OutDir = Join-Path $ProjectDir "Saved\WebShip\$Target-$Config" }
$LogDir      = Join-Path $ProjectDir "Saved\WebShip\Logs"
$WebShipDir  = Split-Path -Parent $PSScriptRoot
$NeverCook   = Join-Path $WebShipDir "Plugins\WebShip\Templates\Web\NeverCook.txt"
$QuestNeverCook = Join-Path $WebShipDir "Plugins\WebShip\Templates\Android\NeverCook.txt"
$Python      = Get-EnginePython $EngineDir
$UnrealPak   = Join-Path $EngineDir "Binaries\Win64\UnrealPak.exe"
$Report      = Join-Path $PSScriptRoot "webship_report.py"
$WasmTools   = Join-Path $EngineDir "Platforms\Wasm\Build\Tools"
New-Item -ItemType Directory -Force $LogDir | Out-Null

# Without -Map, cook the map the app opens (GameDefaultMap) rather than every map in the project.
if (-not $Map) {
    $m = Select-String -Path (Join-Path $ProjectDir "Config\DefaultEngine.ini") -Pattern '^GameDefaultMap=(.+)$' | Select-Object -First 1
    if ($m) { $Map = ($m.Matches[0].Groups[1].Value.Trim() -replace '\.[^/]+$', ''); Write-Host "Map (GameDefaultMap): $Map" }
}

# The persisted user values win over a stale shell (VS Code keeps the environment it was started with).
foreach ($v in "ANDROID_HOME", "NDKROOT", "JAVA_HOME", "EMSDK") {
    $u = [Environment]::GetEnvironmentVariable($v, "User")
    if ($u) { [Environment]::SetEnvironmentVariable($v, $u, "Process") }
}

function Invoke-BuildCookRun([string[]] $PlatformArgs) {
    # The cook runs in a separate editor process; with this project's editor open, don't rebuild the editor binaries.
    $editorOpen = Get-CimInstance Win32_Process -Filter "Name like 'UnrealEditor%'" |
        Where-Object { $_.CommandLine -like "*$ProjectName.uproject*" -and $_.CommandLine -notmatch '-run=' }
    $uatArgs = @("BuildCookRun", "-project=$UProject") + $PlatformArgs + @(
        "-clientconfig=$Config", "-build", "-cook", "-stage", "-package", "-pak",
        "-archive", "-archivedirectory=$OutDir", "-nop4", "-utf8output", "-unattended"
    )
    if ($Map)        { $uatArgs += "-map=$Map" }
    if ($Clean)      { $uatArgs += "-clean" }
    if ($editorOpen) { $uatArgs += "-nocompileeditor"; Write-Host "Editor open for ${ProjectName}: -nocompileeditor" }

    $log = Join-Path $LogDir ("{0}-{1:yyyyMMdd-HHmmss}.log" -f $Target, (Get-Date))
    Write-Host "RunUAT $($uatArgs -join ' ')"
    Write-Host "Log: $log"
    $ErrorActionPreference = "Continue"   # PS 5.1: under Stop, one stderr line from UAT would end the script here
    & (Join-Path $EngineDir "Build\BatchFiles\RunUAT.bat") @uatArgs 2>&1 | ForEach-Object { "$_" } | Tee-Object -FilePath $log | Out-Null
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    Select-String -Path $log -Pattern "BUILD SUCCESSFUL|BUILD FAILED|AutomationTool exiting with ExitCode" |
        Select-Object -Last 3 | ForEach-Object { $_.Line }
    if ($code -ne 0) { throw "BuildCookRun failed (exit $code). Log: $log" }
}

function Invoke-Report([string[]] $ReportArgs) {
    # Python writes the report; PowerShell shows it and saves a copy. Returns the exit code (1 = a check failed).
    $ErrorActionPreference = "Continue"   # PS 5.1 turns redirected native stderr into errors
    $text =& $Python -I -B $Report @ReportArgs 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $text | Set-Content -Encoding utf8 (Join-Path $OutDir "WebShipReport.txt")
    $text | ForEach-Object { Write-Host $_ }
    return $code
}

function Stop-WebServers {
    # Servers started for this output folder (serve.py runs from it). Old servers hold files and the port.
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
        Where-Object { $_.CommandLine -like "*serve.py*" -and $_.CommandLine -like "*--root Wasm*" -and
                       ($_.CommandLine -like "*$OutDir*" -or $_.CommandLine -like "*--port $Port*") } |
        ForEach-Object { Write-Host "Stopping old web server (pid $($_.ProcessId))"; Stop-Process -Id $_.ProcessId -Force }
}

# ---------------------------------------------------------------------------------------------------- Quest
if ($Target -eq "Quest") {
    if ($Serve -or $ServeOnly) { throw "-Serve/-ServeOnly are for -Target Web" }
    $Adb = Join-Path $env:ANDROID_HOME "platform-tools\adb.exe"
    New-Item -ItemType Directory -Force $OutDir | Out-Null

    if (-not $InstallOnly) {
        # Editor-only content WebShip brings along (the panel's web browser) never goes into the APK.
        Invoke-BuildCookRun @("-platform=Android", "-cookflavor=ASTC", "-compressed",
                              "-AdditionalCookerOptions=-NeverCookListFile=$($QuestNeverCook -replace '\\','/')")
    }
    $apk = Get-ChildItem $OutDir -Recurse -Filter *.apk -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $apk) { throw "No $Config APK built yet for this project ($OutDir). Build one first: WebShip > Build Quest APK." }
    Write-Host ("APK: {0} ({1:N0} MB)" -f $apk.FullName, ($apk.Length / 1MB))
    if (-not $InstallOnly) {
        $apkOk = ((Invoke-Report @("apk", $apk.FullName, "--pak-list", $UnrealPak, "--never-cook", $QuestNeverCook)) -eq 0)
        if (-not $apkOk) { throw "Never-cook content found in the APK (see above): check $QuestNeverCook" }
    }

    if ($Install -or $InstallOnly) {
        $devices = & $Adb devices | Select-Object -Skip 1 | Where-Object { $_ -match "\sdevice$" }
        if (-not $devices) {
            throw "No authorized device in 'adb devices'. Turn on developer mode, plug in the Quest, accept USB debugging (Tools\quest-check.cmd)."
        }
        # adb writes its progress and errors to stderr: PS 5.1 turns the first stderr line into a terminating error
        # and the reason was lost (Vol3, 2026-11-13). Run it through cmd, merge the streams, show every line.
        Write-Host "Installing (about 1-2 min for 300 MB; keep the headset awake) ..."
        $out = cmd /c "`"$Adb`" install -r `"$($apk.FullName)`" 2>&1"
        $code = $LASTEXITCODE
        $out | ForEach-Object { Write-Host "  adb: $_" }
        if ($code -ne 0 -or -not ($out -match "Success")) {
            $hint = switch -Regex ($out -join " ") {
                "INSUFFICIENT_STORAGE" { "not enough space on the headset: uninstall something (adb shell pm list packages -3)"; break }
                "UPDATE_INCOMPATIBLE|SIGNATURES_DO_NOT_MATCH" { "an older build with another signature is installed: adb uninstall <package>, then install again"; break }
                "no devices|device offline|unauthorized" { "headset asleep, unplugged or not authorized: put it on, replug, accept USB debugging"; break }
                default { "see the adb lines above" }
            }
            throw "adb install failed: $hint"
        }
        if ($Launch) {
            $pkg = (Select-String -Path (Join-Path $ProjectDir "Config\DefaultEngine.ini") -Pattern '^PackageName=(.+)$' |
                Select-Object -First 1).Matches[0].Groups[1].Value
            # monkey prints "args: [...]" to stderr: through cmd, or PS 5.1 makes it an error (it launched fine)
            cmd /c "`"$Adb`" shell monkey -p $pkg -c android.intent.category.LAUNCHER 1 2>&1" | Out-Null
            Start-Sleep 3
            $running = cmd /c "`"$Adb`" shell pidof $pkg 2>&1"
            if ($running -match '^\d+') { Write-Host "Launched $pkg (pid $running)" }
            else { Write-Warning "$pkg installed but not running: start it from the headset's Library (Unknown sources)" }
        }
    }
    return
}

# ---------------------------------------------------------------------------------------------------- Web
if ($Install -or $InstallOnly -or $Launch) { throw "-Install/-InstallOnly/-Launch are for -Target Quest" }
$Stage = Join-Path $OutDir "Wasm"

if (-not $ServeOnly) {
    if (-not $env:EMSDK) { throw "EMSDK is not set (user environment). See RUNBOOK §2.1." }
    if (-not (Test-Path $NeverCook)) { throw "Missing $NeverCook" }
    # XR plugins must stay out of the web game. The editor can add one on its own (OpenXREyeTracker, 2026-11-12):
    # limit any such entry to Win64 + Android before building.
    & $Python -I -B (Join-Path $WebShipDir "Plugins\WebShip\Content\Python\webship\project.py") restrict-xr $UProject
    if ($LASTEXITCODE -ne 0) { throw "project.py restrict-xr failed" }
    Stop-WebServers
    # Archiving adds files but never deletes old ones: start from an empty folder. Only ever delete a folder that
    # holds a previous web build (or nothing), so a wrong -OutDir can't wipe something else.
    if (Test-Path $OutDir) {
        $foreign = Get-ChildItem $OutDir -Force | Where-Object { $_.Name -notmatch '^(Wasm|Wasm-Debug|serve\.py|Play_.*\.bat|play-.*\.sh|WebShipReport\.txt)$' }
        if ($foreign) { throw "$OutDir holds files that aren't a web build ($($foreign[0].Name)...): not deleting it. Pick another -OutDir." }
        Remove-Item -Recurse -Force $OutDir
    }
    New-Item -ItemType Directory -Force $OutDir | Out-Null

    # The never-cook list keeps VR content (OpenXR, WebShipXR, XR template packs) out of the web build. Always passed.
    Invoke-BuildCookRun @("-platform=Wasm", "-AdditionalCookerOptions=-NeverCookListFile=$($NeverCook -replace '\\','/')")

    Write-Host "`n==== Engine stage check (check_stage.py)"
    & $Python -I -B (Join-Path $WasmTools "deploy\check_stage.py") $Stage
    $stageOk = ($LASTEXITCODE -eq 0)
    Write-Host "`n==== WebShip report"
    $receipt = Join-Path $ProjectDir ("Binaries\Wasm\{0}{1}.target" -f $ProjectName, $(if ($Config -eq "Shipping") { "-Wasm-Shipping" } else { "" }))
    $reportOk = ((Invoke-Report @("web", $Stage, "--pak-list", $UnrealPak, "--never-cook", $NeverCook, "--receipt", $receipt)) -eq 0)
    Add-Content -Encoding utf8 (Join-Path $OutDir "WebShipReport.txt") ("check_stage.py: " + $(if ($stageOk) { "passed" } else { "FAILED" }))
    if (-not $stageOk)  { throw "check_stage.py failed: don't publish this build ($Stage)" }
    if (-not $reportOk) { throw "Never-cook content (VR, editor-only) found in the web build (see above): check NeverCook.txt" }
    Write-Host "`nWeb build OK: $Stage"
    if ($Config -eq "Shipping") { Write-Host "To publish: upload the contents of $Stage (see RUNBOOK §6 for the headers)." }
}

if ($Serve -or $ServeOnly) {
    if (-not (Test-Path (Join-Path $Stage "index.html"))) { throw "No web build in $Stage" }
    Stop-WebServers
    $serveArgs = @("-I", "-B", "serve.py", "--root", "Wasm", "--port", "$Port", "--exit-after-session", "10", "--open", "index.html")
    Start-Process -FilePath $Python -ArgumentList $serveArgs -WorkingDirectory $OutDir -WindowStyle Minimized
    Write-Host "Serving $Stage on http://localhost:$Port/ (stops ~10 s after the tab is closed)"
}
