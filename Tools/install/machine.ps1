# Dot-sourced by the WebShip scripts: this machine's settings (the same file webship\machine.py reads).
#   . (Join-Path $PSScriptRoot "install\machine.ps1")       # from Tools\
#   $M = Get-WebShipMachine                                 # hashtable: engine_dir, projects_root, data_root, ...
# Order: %ProgramData%\WebShip\machine.json (or the file WEBSHIP_MACHINE points at), then the built-in defaults
# below, which are the same values as machine.py DEFAULTS. No file = the defaults. A file that does not parse
# throws: a broken machine.json must not silently become the defaults.
# Keep this file ASCII (Windows PowerShell 5.1 reads a BOM-less file as ANSI).

function Get-WebShipMachineFile {
    if ($env:WEBSHIP_MACHINE) { return $env:WEBSHIP_MACHINE }
    $pd = $env:ProgramData
    if (-not $pd) { $pd = "C:\ProgramData" }
    return (Join-Path $pd "WebShip\machine.json")
}

# The engine's own Python. Its folder moved in the 5.9 hotfix (CL 61469031, 2026-12-14): Python 3.11 lived in
# Binaries\ThirdParty\Python3\Win64, Python 3.13 lives in Binaries\ThirdParty\Python3\3.13\Win64 (the old folder keeps
# only stale __pycache__). Tries the old place, then the newest versioned folder. Returns the old path when neither
# exists, so the caller's "not found" message names a real place to look.
function Get-EnginePython([string] $EngineDir) {
    $base = Join-Path $EngineDir "Binaries\ThirdParty\Python3"
    $flat = Join-Path $base "Win64\python.exe"
    if (Test-Path -LiteralPath $flat) { return $flat }
    $found = @(Get-ChildItem -LiteralPath $base -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^\d+(\.\d+)+$' -and (Test-Path -LiteralPath (Join-Path $_.FullName "Win64\python.exe")) } |
        Sort-Object { [version]$_.Name } -Descending)
    if ($found) { return (Join-Path $found[0].FullName "Win64\python.exe") }
    return $flat
}

function Get-WebShipMachine {
    $m = @{
        role = "workstation"; webship_root = $null
        engine_dir = "C:\Program Files\Epic Games\UE_5.9\Engine"
        twinmotion_exe = $null; twinmotion_version = "2026.2"; blender_exe = $null
        projects_root = "C:\WebShipProjects"; data_root = "C:\WebShipData"
        max_editors = 2; gpus = 1; webhook_url = $null
    }
    $file = Get-WebShipMachineFile
    if (Test-Path -LiteralPath $file) {
        try { $raw = Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json }
        catch { throw "$file does not parse as JSON: $($_.Exception.Message)" }
        foreach ($p in $raw.PSObject.Properties) {
            if ($null -ne $p.Value -and $m.ContainsKey($p.Name)) { $m[$p.Name] = $p.Value }
        }
    }
    return $m
}
