<#
.SYNOPSIS
  Run every WebShip test that needs no Unreal, Blender or headset, with one command.

.DESCRIPTION
  syntax   every .py (engine Python), .ps1 (this PowerShell's parser) and .js / .mjs (node --check)
  python   Tests\test_*.py and the plain-Python tests of Tools\blender and Tools\three, several at a time
  node     Tools\three\tests\*.test.mjs (needs `npm ci` in Tools\three)
  A Python test that imports unreal, bpy or numpy (Blender has it, the engine's Python does not) is listed as skipped, never counted as passed: it needs the editor or Blender.
  Ends with WEBSHIP_TESTS PASS or FAIL (exit code 0 or 1). A failed test's last lines are printed.

.EXAMPLE
  .\test.ps1
  .\test.ps1 -Only python -Filter panel
#>
param(
    [ValidateSet("syntax", "python", "node")] [string[]] $Only = @("syntax", "python", "node"),
    [string] $Filter,                    # part of a test file's name (python and node)
    [string] $EngineDir                  # default: machine.json engine_dir
)
$ErrorActionPreference = "Stop"
trap { Write-Host "WEBSHIP_TESTS FAIL: $($_.Exception.Message)" -ForegroundColor Red; exit 1 }

. (Join-Path $PSScriptRoot "install\machine.ps1")          # Get-WebShipMachine, Get-EnginePython
if (-not $EngineDir) { $EngineDir = (Get-WebShipMachine).engine_dir }
$Root = Split-Path -Parent $PSScriptRoot
$Three = Join-Path $PSScriptRoot "three"
$Python = Get-EnginePython $EngineDir
$clock = [Diagnostics.Stopwatch]::StartNew()
$failed = @(); $skipped = @(); $passed = 0

# Runs a program and returns its exit code and output. Continue: under Stop, PowerShell 5.1 ends the script at the
# first stderr line of a native program.
function Invoke-Tool([string] $Exe, [string[]] $Arguments) {
    $ErrorActionPreference = "Continue"
    $out = & $Exe @Arguments 2>&1 | ForEach-Object { "$_" }
    return @{ code = $LASTEXITCODE; out = @($out) }
}

# Runs commands (arrays: program, arguments) several at a time; returns their exit codes and output in the same order.
function Invoke-Many([object[]] $Jobs) {
    if (-not $Jobs) { return @() }
    $in = [IO.Path]::GetTempFileName(); $res = [IO.Path]::GetTempFileName()
    try {
        $rows = foreach ($j in $Jobs) { "[" + ((@($j) | ForEach-Object { ConvertTo-Json "$_" }) -join ",") + "]" }
        [IO.File]::WriteAllText($in, "[" + ($rows -join ",") + "]")
        $r = Invoke-Tool $Python @((Join-Path $PSScriptRoot "run_many.py"), $in, $res)
        if ($r.code -ne 0) { throw "run_many.py failed: $($r.out -join ' ')" }
        $list = [IO.File]::ReadAllText($res) | ConvertFrom-Json
        if (@($list).Count -ne $Jobs.Count) { throw "run_many.py: $(@($list).Count) results for $($Jobs.Count) commands" }
        return $list
    } finally { Remove-Item -LiteralPath $in, $res -Force }
}

function Get-Sources([string[]] $Extensions) {
    foreach ($d in "Plugins", "Tests", "Tools") {
        Get-ChildItem -LiteralPath (Join-Path $Root $d) -Recurse -File | Where-Object {
            $Extensions -contains $_.Extension -and
            $_.FullName -notmatch '\\(node_modules|Intermediate|Binaries|Saved|__pycache__|dist)\\' }
    }
}

if (-not (Test-Path -LiteralPath $Python)) { throw "engine Python not found: $Python" }
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node -and ($Only -contains "node" -or $Only -contains "syntax")) { throw "Node.js not found (Tools\setup-pc.ps1 installs it)" }

if ($Only -contains "syntax") {
    $list = [IO.Path]::GetTempFileName()
    try {
        $py = @(Get-Sources ".py" | ForEach-Object { $_.FullName })
        [IO.File]::WriteAllLines($list, [string[]]$py)       # UTF-8, no BOM
        $code = "import ast,sys`nbad=0`nfor f in open(sys.argv[1],encoding='utf-8').read().splitlines():`n" +
                " try: ast.parse(open(f,encoding='utf-8-sig').read())`n except (SyntaxError,ValueError) as e: bad=1; print(f,e)`nsys.exit(bad)"
        $r = Invoke-Tool $Python @("-X", "utf8", "-W", "ignore", "-c", $code, $list)
        if ($r.code -ne 0) { $failed += "python syntax"; $r.out | ForEach-Object { Write-Host "  $_" } }
    } finally { Remove-Item -LiteralPath $list -Force }
    $ps = @(Get-Sources ".ps1")
    foreach ($f in $ps) {
        $errs = $null; $tokens = $null
        [void][Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref]$tokens, [ref]$errs)
        if ($errs) { $failed += "syntax $($f.Name)"; Write-Host "  $($f.FullName): $($errs[0].Message)" }
    }
    $js = @(Get-Sources ".js", ".mjs")
    $results = @(Invoke-Many @($js | ForEach-Object { , @($node.Source, "--check", $_.FullName) }))
    for ($i = 0; $i -lt $js.Count; $i++) {
        if ($results[$i].code -ne 0) {
            $failed += "syntax $($js[$i].Name)"
            $results[$i].out -split "\r?\n" | Select-Object -First 6 | ForEach-Object { Write-Host "  $_" }
        }
    }
    Write-Host "syntax: $($py.Count) .py, $($ps.Count) .ps1, $($js.Count) .js / .mjs"
}

if ($Only -contains "python") {
    $tests = @("Tests", "Tools\blender\tests", "Tools\three\tests" | ForEach-Object {
        Get-ChildItem -LiteralPath (Join-Path $Root $_) -Filter "test_*.py" -File } |
        Where-Object { -not $Filter -or $_.Name -like "*$Filter*" })
    $run = @(foreach ($t in $tests) {
        $needs = Select-String -LiteralPath $t.FullName -Pattern '^\s*(?:import|from)\s+(unreal|bpy|numpy)\b' | Select-Object -First 1
        if ($needs) { $skipped += "$($t.Name) ($($needs.Matches[0].Groups[1].Value))"; continue }
        $t
    })
    $results = @(Invoke-Many @($run | ForEach-Object { , @($Python, "-X", "utf8", $_.FullName) }))
    for ($i = 0; $i -lt $run.Count; $i++) {
        if ($results[$i].code -eq 0) { $passed++; continue }
        $failed += $run[$i].Name
        Write-Host "FAIL $($run[$i].Name) (exit $($results[$i].code))" -ForegroundColor Red
        $results[$i].out.TrimEnd() -split "\r?\n" | Select-Object -Last 15 | ForEach-Object { Write-Host "  $_" }
    }
    Write-Host "python: $passed files passed, $($skipped.Count) skipped (need the editor or Blender)"
    $skipped | ForEach-Object { Write-Host "  skipped $_" }
}

if ($Only -contains "node") {
    if (-not (Test-Path -LiteralPath (Join-Path $Three "node_modules"))) { throw "run 'npm ci' in $Three first" }
    $files = @(Get-ChildItem -LiteralPath (Join-Path $Three "tests") -Filter "*.test.mjs" -File |
        Where-Object { -not $Filter -or $_.Name -like "*$Filter*" } | ForEach-Object { $_.FullName })
    if ($files) {
        Push-Location $Three
        try { $r = Invoke-Tool $node.Source (@("--test", "--test-reporter=tap") + $files) } finally { Pop-Location }
        $count = @{}
        foreach ($l in $r.out) { if ($l -match '^# (tests|pass|fail|skipped) (\d+)$') { $count[$Matches[1]] = [int]$Matches[2] } }
        Write-Host "node: $($count.pass) of $($count.tests) tests passed, $($count.skipped) skipped ($($files.Count) files)"
        if ($r.code -ne 0 -or -not $count.tests) {
            $failed += "node tests"
            $r.out | Select-String -Pattern '^\s*not ok|^\s+error:' | Select-Object -First 30 | ForEach-Object { Write-Host "  $($_.Line)" }
        }
        $passed += $files.Count
    }
}

if ($Filter -and -not $passed -and -not $failed -and -not $skipped) { throw "no test file matches '$Filter'" }
$took = "{0:n0} s" -f $clock.Elapsed.TotalSeconds
if ($failed) { Write-Host "WEBSHIP_TESTS FAIL ($took): $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "WEBSHIP_TESTS PASS ($took)" -ForegroundColor Green
exit 0
