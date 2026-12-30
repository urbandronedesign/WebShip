<#
.SYNOPSIS
  The Prepare button's run (webship\prepare.py): waits for the project's editor to close, runs every preparation step and
  the bake, records the progress in WebShip\prepare.json, opens the editor again.

.DESCRIPTION
  Not a new pipeline: the steps are tm-step.ps1 -Step all, in its own process, with its own checks and exit code. This
  script reads its "=== WebShip all: <step> ===" lines to know where it is. The editor is opened again after a failure
  too: prepare.on_startup() shows the reason and offers Resume.
  Full output: WebShip\reports\prepare.log. Without Unreal in front (headless use) run tm-step.ps1 -Step all instead.
.EXAMPLE
  .\prepare.ps1 -Project D:\Projects\MyScene\MyScene.uproject
#>
param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [string] $TmStep,                                            # default: tm-step.ps1 beside this script; the tests pass a stand-in
    [int] $WaitMinutes = 10,                                     # for the editor to close
    [switch] $NoOpen                                             # don't open the editor at the end (tests)
)
$ErrorActionPreference = "Stop"
# not as the param() default: PowerShell 5.1 leaves $PSScriptRoot empty there when started with -File
if (-not $TmStep) { $TmStep = Join-Path $PSScriptRoot "tm-step.ps1" }
$uproject = (Resolve-Path -LiteralPath $Project).ProviderPath
$dir = Split-Path $uproject
$name = [IO.Path]::GetFileNameWithoutExtension($uproject)
$state = Join-Path $dir "WebShip\prepare.json"
$logFile = Join-Path $dir "WebShip\reports\prepare.log"
$utf8 = New-Object System.Text.UTF8Encoding($false)          # no BOM: Python reads these files
New-Item -ItemType Directory -Force (Split-Path $logFile) | Out-Null
[IO.File]::WriteAllText($logFile, "", $utf8)

$run = [IO.File]::ReadAllText($state, $utf8) | ConvertFrom-Json
$steps = New-Object System.Collections.ArrayList
function Save-Run([hashtable] $Set) {
    foreach ($k in $Set.Keys) { $run | Add-Member -NotePropertyName $k -NotePropertyValue $Set[$k] -Force }
    $run | Add-Member -NotePropertyName steps -NotePropertyValue @($steps) -Force
    # written beside then moved: the editor never reads half a file
    [IO.File]::WriteAllText("$state.tmp", ($run | ConvertTo-Json -Depth 20), $utf8)
    Move-Item -LiteralPath "$state.tmp" -Destination $state -Force
}
function Close-Step([string] $As) {
    if ($steps.Count) {
        $s = $steps[$steps.Count - 1]
        if ($s.state -eq "running") { $s.state = $As; $s.minutes = [math]::Round(((Get-Date) - $script:t).TotalMinutes, 1) }
    }
}
function Get-Editor {
    Get-CimInstance Win32_Process -Filter "Name='UnrealEditor.exe'" | Where-Object { $_.CommandLine -like "*$name.uproject*" }
}

$reason = ""
$ok = $false
$script:t = Get-Date
$opened = $false
try {
    Save-Run @{ state = "running"; pid = $PID }
    Write-Host "WebShip is preparing $name. Leave this window open: Unreal opens again when it is done." -ForegroundColor Cyan
    $end = (Get-Date).AddMinutes($WaitMinutes)
    $first = $true
    while (Get-Editor) {
        if ($first) { Write-Host "Waiting for Unreal to close ..."; $first = $false }
        if ((Get-Date) -gt $end) { $opened = $true; throw "Unreal did not close, so nothing was changed. Close it, or press Prepare again." }
        Start-Sleep -Seconds 1
    }
    $args2 = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $TmStep, "-Project", $uproject, "-Step", "all")
    if ($run.from -and $run.from -ne "plan") { $args2 += @("-From", $run.from) }
    $last = New-Object System.Collections.ArrayList          # the current step's lines, for the reason of a failure
    $ErrorActionPreference = "Continue"                       # a native stderr line is not an error in PS 5.1
    & powershell @args2 2>&1 | ForEach-Object {
        $line = "$_"
        Write-Host $line
        [IO.File]::AppendAllText($logFile, $line + "`r`n", $utf8)
        if ($line -match '^=== WebShip all: (\w+) ===') {
            $step = $Matches[1]
            Close-Step "done"
            [void]$steps.Add([ordered]@{ name = $step; state = "running"; minutes = 0 })
            $script:t = Get-Date
            $last.Clear()
            Save-Run @{ step = $step }
        }
        elseif ($line -match '^WebShip all: (\w+) skipped') {
            Close-Step "done"
            [void]$steps.Add([ordered]@{ name = $Matches[1]; state = "skipped"; minutes = 0 })
        }
        elseif ($line.Trim() -and $line -notmatch '^WebShip all: stopped|tm-step\.ps1') { [void]$last.Add($line.Trim()) }
    }
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($code -ne 0) {
        $why = $last | Where-Object { $_ -match 'FAIL|failed|Failure|stopped before|WebShip:|Error|error' } | Select-Object -Last 1
        if (-not $why) { $why = $last | Select-Object -Last 1 }
        throw $(if ($why) { "$why" } else { "the step ended with code $code" })
    }
    Close-Step "done"
    $ok = $true
}
catch {
    $reason = $_.Exception.Message
    # a Python traceback on one line: only its end says what is wrong
    if ($reason -match '(?s)^(.*?)Traceback \(most recent call last\):.*\s((?:\w+\.)*\w*(?:Error|Exception|Exit): .+)$') { $reason = $Matches[1] + $Matches[2] }
    if ($reason.Length -gt 600) { $reason = $reason.Substring(0, 600) + "..." }
    Close-Step "failed"
}
$done = Get-Date -Format "yyyy-MM-dd HH:mm"
if ($ok) {
    Save-Run @{ state = "done"; step = ""; reason = ""; finished = $done; pid = $null; seen = $false }
    Write-Host "WEBSHIP_PREPARE PASS $name is ready." -ForegroundColor Green
}
else {
    Save-Run @{ state = "failed"; reason = $reason; finished = $done; pid = $null; seen = $false }
    Write-Host "WEBSHIP_PREPARE FAIL step '$($run.step)': $reason" -ForegroundColor Red
}
if (-not $NoOpen -and -not $opened) {
    . (Join-Path $PSScriptRoot "install\machine.ps1")
    $gui = Join-Path (Get-WebShipMachine).engine_dir "Binaries\Win64\UnrealEditor.exe"
    Write-Host "Opening Unreal again ..."
    $a = @("`"$uproject`"") + $(if ($run.map) { @($run.map) } else { @() }) + @("-DisablePlugins=Fab")
    Start-Process -FilePath $gui -ArgumentList $a | Out-Null
}
exit $(if ($ok) { 0 } else { 1 })
