@echo off
rem WebShip Setup: double-click this file. It asks Windows for administrator rights, then opens a window that cleans this
rem PC of old WebShip installs and projects (only what you tick) and installs or updates WebShip.
rem Works alone: it downloads its scripts from the latest WebShip release. With WebShip-Setup.ps1 beside it (the toolkit's
rem Tools\install folder, a USB stick) it uses the scripts beside it instead.
setlocal
title WebShip Setup
set "WS_SELF=%~f0"
set "WS_HERE=%~dp0"
set "WS_FROM=https://github.com/urbandronedesign/WebShip/releases/latest/download"

fltmc >nul 2>&1
if not errorlevel 1 goto start
if "%~1"=="elevated" goto noadmin
echo WebShip Setup needs administrator rights: answer Yes to the Windows question.
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Start-Process -FilePath $env:WS_SELF -ArgumentList elevated -Verb RunAs } catch { exit 1 }"
if errorlevel 1 goto noadmin
exit /b 0

:start
echo Starting WebShip Setup...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'; try { [Net.ServicePointManager]::SecurityProtocol = 'Tls12'; $d = Join-Path ([IO.Path]::GetTempPath()) ('webship-setup-' + [guid]::NewGuid().ToString('N')); [void](New-Item -ItemType Directory $d); $local = Test-Path -LiteralPath ($env:WS_HERE + 'WebShip-Setup.ps1'); foreach ($f in 'WebShip-Setup.ps1', 'Clean-WebShip.ps1', 'Get-WebShip.ps1') { $to = Join-Path $d $f; if ($local) { Copy-Item -LiteralPath ($env:WS_HERE + $f) -Destination $to } else { Invoke-WebRequest ($env:WS_FROM + '/' + $f) -OutFile $to -UseBasicParsing }; Unblock-File -LiteralPath $to }; $q = [char]34; Start-Process powershell.exe -WindowStyle Hidden -WorkingDirectory $env:SystemRoot -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -STA -File ' + $q + (Join-Path $d 'WebShip-Setup.ps1') + $q) } catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }"
if not errorlevel 1 exit /b 0
echo.
echo WebShip Setup could not start. Check the Internet connection, then double-click the file again.
pause
exit /b 1

:noadmin
echo.
echo WebShip Setup needs an administrator account, so nothing was done.
pause
exit /b 1
