<#
.SYNOPSIS
  WebShip batch: runs Tools\batch\runner.py with the engine's Python, every argument passed through.

.DESCRIPTION
  The engine comes from this machine's machine.json (engine_dir; $env:WEBSHIP_MACHINE points at another file), else
  the default UE 5.9 folder. Operator guide: Tools\batch\README.md.

.EXAMPLE
  .\webship-batch.ps1 run D:\Jobs\week50.json --dry-run
  .\webship-batch.ps1 run D:\Jobs\week50.json
  .\webship-batch.ps1 run D:\Jobs\week50.json --from bake
  .\webship-batch.ps1 status week50
  .\webship-batch.ps1 watch
#>
$ErrorActionPreference = "Stop"
$machineFile = if ($env:WEBSHIP_MACHINE) { $env:WEBSHIP_MACHINE } else { Join-Path $env:ProgramData "WebShip\machine.json" }
$engine = "C:\Program Files\Epic Games\UE_5.9\Engine"
if (Test-Path -LiteralPath $machineFile) {
    # -Raw + ConvertFrom-Json reads a file with or without a BOM
    $m = Get-Content -LiteralPath $machineFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($m.engine_dir) { $engine = $m.engine_dir }
}
. (Join-Path (Split-Path $PSScriptRoot) "install\machine.ps1")    # Get-EnginePython
$py = Get-EnginePython $engine
if (-not (Test-Path -LiteralPath $py)) {
    Write-Host "WebShip batch: the engine's Python is not at $py (machine.json engine_dir: $machineFile)." -ForegroundColor Red
    exit 2
}
& $py -B (Join-Path $PSScriptRoot "runner.py") @args
exit $LASTEXITCODE
