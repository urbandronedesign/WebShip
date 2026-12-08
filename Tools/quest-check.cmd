@echo off
rem WebShip: is the Quest reachable over ADB? Run from cmd or double-click.
rem Expected when ready: "adb devices" lists the headset as "device" and an ADB interface appears for VID_2833.
setlocal
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"

echo ==== adb devices
"%ADB%" devices -l

echo.
echo ==== Quest USB interfaces (VID_2833). PID_5010 with only Highwind/XRSP/Commlib = Link only, no developer mode
pnputil /enum-devices /connected | findstr /i "VID_2833"

echo.
echo ==== ADB interface present?
pnputil /enum-devices /connected | findstr /i /c:"ADB Interface" || echo   none (developer mode not active on the headset)

echo.
echo ==== ADB drivers in the driver store
pnputil /enum-drivers | findstr /i "android_winusb"
endlocal
if "%~1"=="" pause
