<#
.SYNOPSIS
  Once per PC: the tools the three.js / WebXR export needs, checked and (where it is safe) fetched.

.DESCRIPTION
  - Node.js 22.12 or newer: checked only (install it from nodejs.org; the LTS installer).
  - Tools\three\node_modules: `npm ci` (the exact versions in package-lock.json).
  - KTX-Software 4.4.2 (texture compression): the Windows installer from Khronos' GitHub release, SHA-256 checked
    against the digest GitHub publishes, UNPACKED (not installed: no PATH or registry change) with 7-Zip into
    %LOCALAPPDATA%\WebShip\KTX-Software-4.4.2, where compress.mjs looks first. Without 7-Zip the script says so and
    stops for that tool (install 7-Zip, or install KTX-Software yourself and put ktx.exe on PATH).
  - Open Image Denoise 2.5.1 (lightmap denoise, optional): the zip from RenderKit's GitHub release, SHA-256 checked,
    unpacked into %LOCALAPPDATA%\WebShip\oidn-2.5.1.x64.windows (denoise_lightmaps.mjs finds the newest oidn-*).
  - Google Chrome (screenshots and plant impostors, optional): checked only.
  Everything is skipped when already present, so it is safe to run again. The digests are pinned here, not read
  from the network: a changed file on GitHub fails the check instead of being trusted.

.EXAMPLE
  .\setup-pc.ps1                # check and fetch what is missing
  .\setup-pc.ps1 -CheckOnly     # report only, download nothing
#>
param(
    [switch] $CheckOnly,
    [string] $Dest = (Join-Path $env:LOCALAPPDATA "WebShip")
)
$ErrorActionPreference = "Stop"
trap {
    Write-Host ""
    Write-Host "WebShip setup: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host ("  (at {0} line {1})" -f (Split-Path -Leaf $_.InvocationInfo.ScriptName), $_.InvocationInfo.ScriptLineNumber) -ForegroundColor DarkGray
    exit 1
}

$KTX = @{ Ver = "4.4.2"; File = "KTX-Software-4.4.2-Windows-x64.exe"
          Url = "https://github.com/KhronosGroup/KTX-Software/releases/download/v4.4.2/KTX-Software-4.4.2-Windows-x64.exe"
          Sha = "1f323b0fec19794f5e6c0425a61d4b1da396872a10be862d105f4f4b2d2957fe" }
$OidnRel = @{ Dir = "oidn-2.5.1.x64.windows"; File = "oidn-2.5.1.x64.windows.zip"
           Url = "https://github.com/RenderKit/oidn/releases/download/v2.5.1/oidn-2.5.1.x64.windows.zip"
           Sha = "f11f91bc072a5e3a564515724cb72ab8fcfbc445c84a84c197ff9b16cc01396f" }
$Three = Join-Path $PSScriptRoot "three"
$fails = 0

function Say([string] $What, [string] $State, [string] $Note = "") {
    $c = switch ($State) { "OK" { "Green" } "WARN" { "Yellow" } "FAIL" { "Red" } default { "Gray" } }
    Write-Host ("{0,-22} {1,-5} {2}" -f $What, $State, $Note) -ForegroundColor $c
    if ($State -eq "FAIL") { $script:fails++ }
}

function Get-Checked([hashtable] $T) {
    New-Item -ItemType Directory -Force $Dest | Out-Null
    $out = Join-Path $Dest $T.File
    if (-not (Test-Path $out)) {
        Write-Host "   downloading $($T.Url)"
        $ProgressPreference = "SilentlyContinue"          # the progress bar slows Invoke-WebRequest tenfold
        Invoke-WebRequest $T.Url -OutFile $out -UseBasicParsing
    }
    $h = (Get-FileHash $out -Algorithm SHA256).Hash.ToLower()
    if ($h -ne $T.Sha) { Remove-Item $out -Force; throw "$($T.File): SHA-256 $h is not the expected $($T.Sha); deleted." }
    return $out
}

# Node.js: the three.js tools are ES modules using node:test and fetch, and puppeteer-core
# (screenshots, plant impostors) asks for 22.12; npm ci only warns about it. Same number as Install-WebShip.ps1.
$MinNode = [version]"22.12"
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) { Say "Node.js" "FAIL" "not found: install the LTS from https://nodejs.org, then run this again" }
else {
    $v = (& node -v).TrimStart("v"); $nv = [version][regex]::Match($v, "^\d+\.\d+").Value
    if ($nv -lt $MinNode) { Say "Node.js" "FAIL" "$v is older than ${MinNode}: install the LTS from https://nodejs.org" }
    else { Say "Node.js" "OK" $v }
}

# npm packages (glTF-Transform, sharp, meshoptimizer, puppeteer-core ...): exact versions from the lock file
if (Test-Path (Join-Path $Three "node_modules\@gltf-transform")) { Say "three.js packages" "OK" "Tools\three\node_modules" }
elseif ($CheckOnly -or -not $node) { Say "three.js packages" "FAIL" "missing: run npm ci in Tools\three" }
else {
    Push-Location $Three
    try { & npm ci --no-audit --no-fund; if ($LASTEXITCODE -ne 0) { throw "npm ci failed in $Three" } } finally { Pop-Location }
    Say "three.js packages" "OK" "installed (npm ci)"
}

# KTX-Software: unpacked from the NSIS installer with 7-Zip (an install would change PATH and need admin rights)
$ktxDir = Join-Path $Dest "KTX-Software-$($KTX.Ver)"
if (Test-Path (Join-Path $ktxDir "bin\ktx.exe")) { Say "KTX-Software" "OK" $ktxDir }
elseif (Get-Command ktx -ErrorAction SilentlyContinue) { Say "KTX-Software" "OK" "on PATH" }
elseif ($CheckOnly) { Say "KTX-Software" "FAIL" "missing: run this script without -CheckOnly" }
else {
    $7z = @((Get-Command 7z -ErrorAction SilentlyContinue).Source, "$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe") |
        Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if (-not $7z) { Say "KTX-Software" "FAIL" "needs 7-Zip to unpack (https://www.7-zip.org), or install KTX-Software $($KTX.Ver) and put ktx.exe on PATH" }
    else {
        $exe = Get-Checked $KTX
        & $7z x $exe "-o$ktxDir" -y | Out-Null
        if (-not (Test-Path (Join-Path $ktxDir "bin\ktx.exe"))) { Say "KTX-Software" "FAIL" "unpacking $exe gave no bin\ktx.exe" }
        else { Remove-Item $exe -Force; Say "KTX-Software" "OK" "unpacked to $ktxDir" }
    }
}

# Open Image Denoise: optional (without it the denoise step only dilates the lightmap charts)
$oidnHave = Get-ChildItem $Dest -Directory -Filter "oidn-*" -ErrorAction SilentlyContinue | Where-Object { Test-Path (Join-Path $_.FullName "bin\oidnDenoise.exe") }
if ($oidnHave) { Say "Open Image Denoise" "OK" ($oidnHave | Select-Object -Last 1).FullName }
elseif ($CheckOnly) { Say "Open Image Denoise" "WARN" "missing (optional: lightmap denoise)" }
else {
    $zip = Get-Checked $OidnRel
    Expand-Archive $zip -DestinationPath $Dest -Force
    Remove-Item $zip -Force
    if (Test-Path (Join-Path $Dest "$($OidnRel.Dir)\bin\oidnDenoise.exe")) { Say "Open Image Denoise" "OK" (Join-Path $Dest $OidnRel.Dir) }
    else { Say "Open Image Denoise" "WARN" "unpacked, but no bin\oidnDenoise.exe" }
}

# Chrome: puppeteer-core drives an installed Chrome for the screenshots and the impostors (both optional steps)
$chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($chrome) { Say "Google Chrome" "OK" $chrome } else { Say "Google Chrome" "WARN" "not found (optional: export screenshots, plant impostors)" }

Write-Host ""
if ($fails) { Write-Host "WEBSHIP_SETUP FAIL ($fails missing): see the lines above." -ForegroundColor Red; exit 1 }
Write-Host "WEBSHIP_SETUP PASS" -ForegroundColor Green
