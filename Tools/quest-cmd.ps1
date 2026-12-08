<#
.SYNOPSIS
  Send console commands to the running app on the Quest (Development / Debug builds only; Shipping ignores them).

.DESCRIPTION
  Uses Unreal's ConsoleCmdReceiver (adb broadcast android.intent.action.RUN). Works over USB or Wi-Fi adb
  (set $env:ANDROID_SERIAL, e.g. "192.168.0.10:5555", when more than one device is listed). Then prints the app's
  log lines about those commands so you can see they were applied.

.EXAMPLE
  .\quest-cmd.ps1 "r.EyeAdaptation.MethodOverride 3" "xr.SecondaryScreenPercentage.HMDRenderTarget 130"
  .\quest-cmd.ps1 "stat fps"
#>
param([Parameter(Mandatory = $true, ValueFromRemainingArguments = $true)] [string[]] $Commands)
$adb = (Get-Command adb -ErrorAction SilentlyContinue).Source
if (-not $adb) { $adb = Join-Path ([Environment]::GetEnvironmentVariable("ANDROID_HOME", "User")) "platform-tools\adb.exe" }
cmd /c "`"$adb`" logcat -c 2>&1" | Out-Null
foreach ($c in $Commands) {
    # the whole remote command is one shell string: the console command goes inside single quotes
    $out = cmd /c "`"$adb`" shell `"am broadcast -a android.intent.action.RUN -e cmd '$c'`" 2>&1"
    Write-Host "$c  ->  $($out -join ' ')"
}
Start-Sleep 1
cmd /c "`"$adb`" logcat -d -s UE 2>&1" | Select-String -SimpleMatch -Pattern ($Commands | ForEach-Object { ($_ -split ' ')[0] }) |
    Select-Object -Last 10 | ForEach-Object { Write-Host "  log: $($_.Line)" }
