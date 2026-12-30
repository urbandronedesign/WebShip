<#
.SYNOPSIS
  One file to set up a PC from nothing: download the WebShip toolkit (latest GitHub release), then run
  Install-WebShip.ps1 from it (Unreal 5.9, Twinmotion 2027.1, Blender latest, the tools, the engine plugin and the
  WebXR template with its WebShip tile in Unreal's Project Browser).

.DESCRIPTION
  1. Reads the release from the GitHub API (latest, or -Tag) and picks WebShip-<version>-UE<engine>-Toolkit.zip.
  2. Downloads it to %TEMP%, checks its SHA-256 against the digest GitHub publishes for the asset AND the release's
     SHA256SUMS.txt (a mismatch deletes the file and stops), unblocks it.
  3. Unpacks it to -Dest. Without -Dest: where WebShip already is on this PC (machine.json webship_root, else the toolkit
     this script is in), else C:\WebShip. A toolkit already there of the same version is kept as it is; an older one
     is RENAMED to <Dest>-<version>-<date> (never deleted: delete it yourself once the new one works), and only once the new
     one is downloaded, checked and unpacked: a failure before that leaves the PC as it was. A git checkout at
     -Dest is never touched (update it with git pull).
  4. Runs <Dest>\Tools\install\Install-WebShip.ps1 with -Update, and passes on its options. Its last
     line, WEBSHIP_INSTALL PASS or FAIL, is this script's result (exit 0 / 1). Without -Role the machine keeps the role it
     has (machine.json), Workstation on a new PC.

  Run it from an elevated PowerShell: the engine plugin, the template and a silent Unreal install write into
  Program Files. Projects linked to <Dest>\Plugins\WebShip pick the new version up with nothing to redo.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\Get-WebShip.ps1
  powershell -ExecutionPolicy Bypass -File .\Get-WebShip.ps1 -WaitForEpic 240
  powershell -ExecutionPolicy Bypass -File .\Get-WebShip.ps1 -Tag v0.6.10-ue5.9.0 -Dest D:\WebShip -NoInstall
#>
[CmdletBinding()]
param(
    [string] $Dest,
    [string] $Tag = "latest",
    [string] $Repo = "urbandronedesign/WebShip",
    [switch] $NoInstall,
    # passed on to Install-WebShip.ps1
    [ValidateSet("Workstation", "BuildNode")] [string] $Role,
    [string] $DataRoot,
    [string] $ProjectsRoot,
    [string] $UnrealInstaller,
    [string] $TwinmotionInstaller,
    [int] $WaitForEpic = 0,
    [switch] $SkipWinget,
    [switch] $SkipEpic
)
$ErrorActionPreference = "Stop"
trap {
    Write-Host ""
    Write-Host "Get-WebShip: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "WEBSHIP_INSTALL FAIL"
    exit 1
}
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$ProgressPreference = "SilentlyContinue"          # the progress bar slows Invoke-WebRequest tenfold
$headers = @{ "User-Agent" = "WebShip-installer"; "Accept" = "application/vnd.github+json" }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin -and -not $NoInstall) {
    Write-Host "Not an elevated PowerShell: the engine plugin, the template and a silent Unreal install will be reported, not done (Run as administrator)." -ForegroundColor Yellow
}

# This PC's settings. The same file as install\machine.ps1 reads; this script is downloaded alone, so it cannot use that.
$mfile = if ($env:WEBSHIP_MACHINE) { $env:WEBSHIP_MACHINE } else { Join-Path $env:ProgramData "WebShip\machine.json" }
$machine = $null
if (Test-Path -LiteralPath $mfile) {
    try { $machine = Get-Content -LiteralPath $mfile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { throw "$mfile does not parse as JSON: $($_.Exception.Message)" }
}
if (-not $Dest) {
    $Dest = "C:\WebShip"
    $mine = if ($PSScriptRoot) { Split-Path -Parent (Split-Path -Parent $PSScriptRoot) } else { $null }
    if ($mine -and (Test-Path -LiteralPath (Join-Path $mine ".git"))) { $mine = $null }        # run from a git checkout: not a toolkit to replace
    foreach ($d in @("$($machine.webship_root)", $mine)) {
        if ($d -and (Test-Path -LiteralPath $d) -and (Test-Path -LiteralPath (Join-Path $d "Plugins\WebShip\WebShip.uplugin"))) { $Dest = $d; break }
    }
}
$Dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Dest).TrimEnd('\')
if (-not $Role -and $machine.role -eq "buildnode") { $Role = "BuildNode" }      # given here too: an older release's installer has no memory of it

# ---------------------------------------------------------------- 1. the release
$api = if ($Tag -eq "latest") { "https://api.github.com/repos/$Repo/releases/latest" } else { "https://api.github.com/repos/$Repo/releases/tags/$Tag" }
$rel = Invoke-RestMethod -Uri $api -Headers $headers -UseBasicParsing
$asset = @($rel.assets | Where-Object { $_.name -match '^WebShip-.+-Toolkit\.zip$' }) | Select-Object -First 1
if (-not $asset) { throw "release $($rel.tag_name) has no WebShip-*-Toolkit.zip" }
$version = [regex]::Match($asset.name, '^WebShip-([^-]+)-').Groups[1].Value
Write-Host "WebShip $version ($($rel.tag_name)): $($asset.name), $([math]::Round($asset.size / 1MB)) MB"

# ---------------------------------------------------------------- 2. where the toolkit goes, and what is there
$have = $null
$uplugin = Join-Path $Dest "Plugins\WebShip\WebShip.uplugin"
if (Test-Path -LiteralPath (Join-Path $Dest ".git")) {
    throw "$Dest is a git checkout: update it with git pull, then run $Dest\Tools\install\Install-WebShip.ps1 (this script only replaces a release toolkit)"
}
if (Test-Path -LiteralPath $uplugin) {
    try { $have = (Get-Content -LiteralPath $uplugin -Raw | ConvertFrom-Json).VersionName } catch { $have = $null }
}
$fetch = -not ($have -and $have -eq $version)
if (-not $fetch) { Write-Host "Toolkit $have already in ${Dest}: kept" -ForegroundColor Green }

# ---------------------------------------------------------------- 3. download, check, unpack; only then swap the folders
if ($fetch) {
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("webship-get-" + [guid]::NewGuid().ToString("N"))
    # unpacked beside -Dest, so that the swap is two renames on one drive, not a copy that can stop half way
    $unz = "{0}.new-{1}" -f $Dest, [guid]::NewGuid().ToString("N").Substring(0, 6)
    $cwd = $null
    New-Item -ItemType Directory -Force $tmp | Out-Null
    try {
        $zip = Join-Path $tmp $asset.name
        Write-Host "   downloading $($asset.browser_download_url)"
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip -Headers @{ "User-Agent" = "WebShip-installer" } -UseBasicParsing
        $h = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower()
        $want = @()
        if ($asset.digest -match '^sha256:([0-9a-f]{64})$') { $want += $Matches[1] }
        $sums = @($rel.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" }) | Select-Object -First 1
        if ($sums) {
            $txt = (Invoke-WebRequest -Uri $sums.browser_download_url -Headers @{ "User-Agent" = "WebShip-installer" } -UseBasicParsing).Content
            if ($txt -is [byte[]]) { $txt = [Text.Encoding]::UTF8.GetString($txt) }
            $line = ($txt -split "`n") | Where-Object { $_ -match ("^([0-9a-f]{64})\s+\*?" + [regex]::Escape($asset.name) + "\s*$") } | Select-Object -First 1
            if ($line) { $want += [regex]::Match($line, '^[0-9a-f]{64}').Value }
        }
        if ($want.Count -eq 0) { throw "no SHA-256 published for $($asset.name): not installed" }
        foreach ($w in $want) { if ($w -ne $h) { throw "$($asset.name): SHA-256 $h is not the published $w" } }
        Write-Host "   SHA-256 checked ($($want.Count) source(s)): $h" -ForegroundColor DarkGray
        Unblock-File -LiteralPath $zip
        New-Item -ItemType Directory -Force $unz | Out-Null
        Expand-Archive -LiteralPath $zip -DestinationPath $unz -Force
        $top = Join-Path $unz "WebShip"
        if (-not (Test-Path -LiteralPath (Join-Path $top "Tools\install\Install-WebShip.ps1"))) { throw "$($asset.name) has no WebShip\Tools\install\Install-WebShip.ps1" }
        Get-ChildItem -LiteralPath $top -Recurse -File | Unblock-File

        # The swap. Windows refuses to rename a folder that is some program's current folder, this one's too: step out.
        # Always, without comparing paths: the same folder can be spelled two ways (a short 8.3 name).
        $cwd = [Environment]::CurrentDirectory
        [Environment]::CurrentDirectory = [IO.Path]::GetTempPath()
        $old = $null
        if (Test-Path -LiteralPath $Dest) {
            if (@(Get-ChildItem -LiteralPath $Dest -Force).Count -gt 0) {
                $old = "{0}-{1}-{2}" -f $Dest, $(if ($have) { $have } else { "old" }), (Get-Date -Format "yyyyMMdd-HHmmss")
                try { [IO.Directory]::Move($Dest, $old) }
                catch {
                    throw "$Dest is in use, so nothing was changed: the toolkit there still works. Close every Unreal window and every terminal or program opened in that folder, then run this again ($($_.Exception.InnerException.Message))"
                }
                Write-Host "Toolkit $(if ($have) { $have } else { '(unknown version)' }) in $Dest is renamed to $old (delete it once $version works)"
            }
            else { Remove-Item -LiteralPath $Dest -Force }
        }
        try { [IO.Directory]::Move($top, $Dest) }
        catch {
            $why = $_.Exception.InnerException.Message
            if ($old) { [IO.Directory]::Move($old, $Dest); throw "could not put the new toolkit in $Dest ($why): the old one is back in its place" }
            throw "could not put the new toolkit in $Dest ($why)"
        }
        Write-Host "Toolkit $version unpacked to $Dest" -ForegroundColor Green
    } finally {
        if ($cwd -and (Test-Path -LiteralPath $cwd)) { [Environment]::CurrentDirectory = $cwd }
        Remove-Item -LiteralPath $tmp, $unz -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------- 4. the installer
if ($NoInstall) { Write-Host "-NoInstall: run $Dest\Tools\install\Install-WebShip.ps1 next"; exit 0 }
$inst = @{ WaitForEpic = $WaitForEpic }
if ($Role) { $inst.Role = $Role }
foreach ($k in "DataRoot", "ProjectsRoot", "UnrealInstaller", "TwinmotionInstaller") {
    $v = Get-Variable -Name $k -ValueOnly
    if ($v) { $inst[$k] = $v }
}
if ($SkipWinget) { $inst.SkipWinget = $true }
if ($SkipEpic) { $inst.SkipEpic = $true }
# Always -Update, also when the toolkit was already there: an update stopped half way (Unreal open, a window closed) leaves
# the new toolkit with the OLD engine plugin, and a second run without it only warned, then said PASS. -Update copies
# only what differs and never downgrades.
$inst.Update = $true
& (Join-Path $Dest "Tools\install\Install-WebShip.ps1") @inst
exit $LASTEXITCODE
