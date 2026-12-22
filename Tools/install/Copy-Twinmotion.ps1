<#
.SYNOPSIS
  Twinmotion without the Epic Games Launcher: publish one machine's Launcher install to the studio share, and install
  it on the other machines by copy. Called by Install-WebShip.ps1 (-ShareTwinmotion publishes; a missing Twinmotion
  2027.1 is installed from the share when one is there); runnable on its own.

.DESCRIPTION
  Why: the Launcher has no unattended install, and Epic's offline installers need an Epic Developer Portal organization
  (the studio has none). A Twinmotion install is a self-contained folder (TwinmotionCookedEditor-Win64-Shipping.exe and
  everything it loads), so one machine installs it with the Launcher and the others copy it.

  -Action Publish   <Folder> (a Launcher install, e.g. C:\Program Files\Epic Games\Twinmotion2027.1) -> <Share>, mirrored
                    (robocopy /MIR), without the Launcher's .egstore bookkeeping. Writes <Share>\share.json {version, from,
                    date, files, bytes}: the install side checks its copy against it.
  -Action Install   <Share> -> <Folder>. Adds and overwrites, never deletes (robocopy /E: whatever else is in <Folder>
                    stays). Then: the copy is checked against share.json (file count and bytes), the Visual C++ runtime the
                    folder ships is installed silently (Engine\Extras\Redist\en-us\vc_redist.x64.exe /install /quiet
                    /norestart), a Start menu shortcut "Twinmotion <version>" is made for all users, and
                    <Folder>\.webship-copied records where it came from.

  What a copy does NOT do: the Launcher does not list it and never updates it (a new version: publish it again, and the
  machines copy the new folder); each person still signs in with their Epic account when Twinmotion first starts.
  Installing into Program Files needs an elevated PowerShell. Prints WEBSHIP_TMCOPY PASS|FAIL; exit 0 / 1.

.EXAMPLE
  .\Copy-Twinmotion.ps1 -Action Publish -Folder "C:\Program Files\Epic Games\Twinmotion2027.1" -Share \\nas\WebShipData\installers\Twinmotion2027.1 -Version 2027.1
  .\Copy-Twinmotion.ps1 -Action Install -Share \\nas\WebShipData\installers\Twinmotion2027.1 -Folder "C:\Program Files\Epic Games\Twinmotion2027.1"
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [ValidateSet("Publish", "Install")] [string] $Action,
    [Parameter(Mandatory = $true)] [string] $Share,
    [Parameter(Mandatory = $true)] [string] $Folder,
    [string] $Version,
    [switch] $NoPrereqs,
    [switch] $NoShortcut
)
$ErrorActionPreference = "Stop"
trap {
    Write-Host "WEBSHIP_TMCOPY FAIL: $($_.Exception.Message)"
    exit 1
}
$ExeRel = "Twinmotion\Binaries\Win64\TwinmotionCookedEditor-Win64-Shipping.exe"
$Skip = @(".egstore")                         # the Launcher's own records of ITS install: not part of the program

function Get-TreeSize([string] $Root, [string[]] $ExcludeFiles = @()) {
    # files and bytes under $Root, without the excluded top folders and files: what share.json compares. The root in
    # its long form (Get-Item): a short 8.3 path (C:\PROGRA~1) would cut the relative names wrong
    $Root = (Get-Item -LiteralPath $Root -Force).FullName.TrimEnd('\')
    $files = @(Get-ChildItem -LiteralPath $Root -Recurse -File -Force -ErrorAction Stop | Where-Object {
        $rel = $_.FullName.Substring($Root.Length + 1)
        -not ($Skip | Where-Object { $rel -like "$_\*" }) -and ($ExcludeFiles -notcontains $rel)
    })
    return [pscustomobject]@{ Files = $files.Count; Bytes = [long](($files | Measure-Object Length -Sum).Sum) }
}

function Write-JsonNoBom([string] $Path, $Object) {
    [IO.File]::WriteAllText($Path, ($Object | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding($false)))
}

function Invoke-Robocopy([string] $From, [string] $To, [string[]] $Mode) {
    New-Item -ItemType Directory -Force $To | Out-Null
    $a = @($From, $To) + $Mode + @("/XD") + ($Skip | ForEach-Object { Join-Path $From $_ }) + @("/R:2", "/W:5", "/MT:16", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
    & robocopy @a | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy $From -> $To failed (exit $LASTEXITCODE)" }
}

if ($Action -eq "Publish") {
    if (-not (Test-Path -LiteralPath (Join-Path $Folder $ExeRel))) { throw "no Twinmotion in $Folder (no $ExeRel)" }
    if (-not $Version) {
        # the install's own version file (the Launcher updates in place: a folder named 2026.2 can hold 2027.1)
        $vf = Join-Path $Folder "Twinmotion\Binaries\Win64\StaticConfig\online.cloudpublishing"
        $vm = if (Test-Path -LiteralPath $vf) { [regex]::Match([string](Get-Content -LiteralPath $vf -TotalCount 1), "^\s*(\d{4}\.\d+)") } else { $null }
        $Version = if ($vm -and $vm.Success) { $vm.Groups[1].Value } else { [regex]::Match((Split-Path -Leaf $Folder), "\d{4}\.\d+").Value }
    }
    $src = Get-TreeSize $Folder
    Write-Host ("   publishing Twinmotion {0}: {1} files, {2:N1} GB, {3} -> {4} ..." -f $Version, $src.Files, ($src.Bytes / 1GB), $Folder, $Share)
    Invoke-Robocopy $Folder $Share @("/MIR", "/XF", "share.json")
    $got = Get-TreeSize $Share @("share.json")
    if ($got.Files -ne $src.Files -or $got.Bytes -ne $src.Bytes) { throw "the share holds $($got.Files) files / $($got.Bytes) bytes, the install $($src.Files) / $($src.Bytes)" }
    Write-JsonNoBom (Join-Path $Share "share.json") ([ordered]@{
        version = $Version; from = $env:COMPUTERNAME; date = (Get-Date).ToString("s"); files = $src.Files; bytes = $src.Bytes; exe = $ExeRel })
    Write-Host "WEBSHIP_TMCOPY PASS: Twinmotion $Version published to $Share ($($src.Files) files)"
    exit 0
}

# ---------------------------------------------------------------- Install
$manifest = Join-Path $Share "share.json"
if (-not (Test-Path -LiteralPath (Join-Path $Share $ExeRel))) { throw "no Twinmotion on the share $Share (no $ExeRel)" }
if (-not (Test-Path -LiteralPath $manifest)) { throw "$Share has no share.json: publish it with Copy-Twinmotion.ps1 -Action Publish (or Install-WebShip.ps1 -ShareTwinmotion)" }
$m = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
if ($Version -and $m.version -ne $Version) { throw "the share holds Twinmotion $($m.version), not $Version" }
# checked BEFORE copying: a share edited or half-published since share.json was written is refused
$onShare = Get-TreeSize $Share @("share.json")      # (not $share: PowerShell names ignore case, that is the [string] $Share)
if ($onShare.Files -ne $m.files -or $onShare.Bytes -ne $m.bytes) { throw "the share changed since it was published ($($onShare.Files) files / $($onShare.Bytes) bytes, share.json says $($m.files) / $($m.bytes)): publish it again" }
Write-Host ("   copying Twinmotion {0} ({1} files, {2:N1} GB, published by {3} on {4}) to {5} ..." -f $m.version, $m.files, ($m.bytes / 1GB), $m.from, $m.date, $Folder)
Invoke-Robocopy $Share $Folder @("/E", "/XF", "share.json")
# the copy against the manifest: every published file is there with its size (files the folder had before may add to it)
$missing = 0; $short = 0
$shareRoot = (Get-Item -LiteralPath $Share -Force).FullName.TrimEnd('\')
foreach ($f in Get-ChildItem -LiteralPath $Share -Recurse -File -Force) {
    $rel = $f.FullName.Substring($shareRoot.Length + 1)
    if ($rel -eq "share.json" -or ($Skip | Where-Object { $rel -like "$_\*" })) { continue }
    $d = Join-Path $Folder $rel
    if (-not (Test-Path -LiteralPath $d)) { $missing++ } elseif ((Get-Item -LiteralPath $d -Force).Length -ne $f.Length) { $short++ }
}
if ($missing -or $short) { throw "the copy in $Folder is incomplete: $missing file(s) missing, $short of another size" }
$exe = Join-Path $Folder $ExeRel
Unblock-File -LiteralPath $exe -ErrorAction SilentlyContinue

$notes = @()
if (-not $NoPrereqs) {
    $vc = Join-Path $Folder "Engine\Extras\Redist\en-us\vc_redist.x64.exe"
    if (Test-Path -LiteralPath $vc) {
        $p = Start-Process -FilePath $vc -ArgumentList "/install", "/quiet", "/norestart" -Wait -PassThru
        # 0 installed, 3010 installed (restart wanted), 1638 a newer one is already there
        $notes += if ($p.ExitCode -in 0, 3010, 1638) { "Visual C++ runtime ok (exit $($p.ExitCode))" } else { "Visual C++ runtime: exit $($p.ExitCode) (install $vc by hand if Twinmotion does not start)" }
    } else { $notes += "no vc_redist.x64.exe in the folder: the Visual C++ runtime is not checked" }
}
if (-not $NoShortcut) {
    try {
        $lnk = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\Twinmotion $($m.version).lnk"
        $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
        $sc.TargetPath = $exe; $sc.WorkingDirectory = Split-Path $exe; $sc.Save()
        $notes += "Start menu: Twinmotion $($m.version)"
    } catch { $notes += "no Start menu shortcut ($($_.Exception.Message))" }
}
Write-JsonNoBom (Join-Path $Folder ".webship-copied") ([ordered]@{ version = $m.version; share = $Share; published_by = $m.from; published = $m.date; copied = (Get-Date).ToString("s") })
Write-Host "WEBSHIP_TMCOPY PASS: Twinmotion $($m.version) installed in $Folder from the share$(if ($notes) { ': ' + ($notes -join '; ') }). Sign in with an Epic account at its first start; the Launcher does not update this copy."
exit 0
