# Android toolchain and Quest 3 setup (one-time, per machine)

Needed before WebShip can build a Quest APK (milestone M1). The versions come from
`C:\Program Files\Epic Games\UE_5.9\Engine\Config\Android\Android_SDK.json`. Don't pick newer ones; UE 5.9 checks
these exact versions.

| Package | Version |
| --- | --- |
| SDK Platform | Android 16.0 ("Baklava"), **API 36** |
| Android SDK Build-Tools | **36.0.0** |
| NDK (Side by side) | **27.2.12479018** (r27c; UE 5.9 accepts r27c–r29) |
| CMake | **3.22.1** |
| Android SDK Command-line Tools | latest |
| Android SDK Platform-Tools | latest (provides `adb`) |
| JDK | **21** (17–23 work). Android Studio's bundled `jbr` is JDK 25, which **fails** in UE 5.9's Gradle 8.13. On this machine: `%LOCALAPPDATA%\WebShip\jdk-21.0.13.0.2+1`, set as `JAVA_HOME` *after* `SetupAndroid.bat` |

State on 2026-11-12: **nothing installed yet** (no Android Studio, no SDK, `ANDROID_HOME` unset).

## 1. Install Android Studio

Download it from https://developer.android.com/studio, or run:

```powershell
winget install --id Google.AndroidStudio -e
```

Launch it once and choose the **Standard** setup. Keep the default SDK location:
`C:\Users\<user>\AppData\Local\Android\Sdk`. Let the first download finish.

## 2. Install the SDK packages

On the welcome screen, open **More Actions → SDK Manager**. If a project is open, use **Tools → SDK Manager**.

- **SDK Platforms** tab: check **Android 16.0 ("Baklava") – API 36**.
- **SDK Tools** tab: first tick **Show Package Details** (bottom right), otherwise exact versions can't be chosen.
  Then check:
  - Android SDK Build-Tools 36 → **36.0.0**
  - NDK (Side by side) → **27.2.12479018**
  - CMake → **3.22.1**
  - **Android SDK Command-line Tools (latest)**
  - **Android SDK Platform-Tools** (usually already checked)

Click **Apply** and accept the licenses.

## 2b. Install the engine's Android component

The Launcher engine ships Android build support as an optional download. In the **Epic Games Launcher** go to
**Unreal Engine → Library**, click the ▾ next to **5.9** and choose **Options**. Under **Target Platforms**, tick
**Android** and click **Apply**. Without it, every Android build stops with "Missing files required to build Android
targets". To check, look for `C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\Android\UnrealGame.target`.

## 3. Point Unreal at the SDK

Close the Unreal Editor, then run:

```
"C:\Program Files\Epic Games\UE_5.9\Engine\Extras\Android\SetupAndroid.bat"
```

It sets the user variables `ANDROID_HOME`, `NDKROOT` and `JAVA_HOME`. **Restart VS Code** (and any open shells)
afterwards, so the new variables are visible to Claude Code and UAT.

## 4. Prepare the Quest 3

1. Create or sign in to a Meta developer account (free) and create an organization if asked. This is required
   before developer mode can be turned on.
2. In the **Meta Horizon** phone app, go to **Devices → (your Quest 3) → Headset settings → Developer mode → On**.
   Reboot the headset.
3. Connect the headset to the PC with a USB-C data cable. Inside the headset, accept **Allow USB debugging**
   (tick "Always allow from this computer").

## 5. Verify

In a new PowerShell window (after the VS Code restart):

```powershell
[Environment]::GetEnvironmentVariable("ANDROID_HOME","User")   # ...\AppData\Local\Android\Sdk
[Environment]::GetEnvironmentVariable("NDKROOT","User")        # ...\Sdk\ndk\27.2.12479018
[Environment]::GetEnvironmentVariable("JAVA_HOME","User")      # ...\Android Studio\jbr
Get-ChildItem "$env:LOCALAPPDATA\Android\Sdk\ndk" -Name        # 27.2.12479018
Get-ChildItem "$env:LOCALAPPDATA\Android\Sdk\build-tools" -Name # 36.0.0
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" devices   # one line ending in "device"
```

If `adb devices` shows `unauthorized`, put on the headset and accept the USB debugging prompt. If it shows nothing,
try another cable or port, and check developer mode is on.

Once WebShip's `doctor()` exists (M0), it runs these same checks and reports each one as OK or missing.

## Troubleshooting

- **`adb devices` empty, but Windows shows "Reality Labs Composite …" interfaces (`VID_2833&PID_5010`):** the headset is
  only in Link mode, and developer mode isn't active on it. The Link app's Settings → Développeur tab is not the
  headset's developer mode. Turn it on in the Meta Horizon phone app (Devices → headset → Headset settings) or with the
  in-headset toggle if your OS has one, reboot the headset, then replug and accept USB debugging.
- **Developer account:** verify it (`developers.meta.com/horizon/manage/verify/`: 2FA or card) and belong to an
  organization (`…/manage/organizations/create/`). Organization names are permanent. Use the same Meta account as the
  headset.
- **ADB driver (Windows):** Meta's "Oculus ADB Drivers" (`usb_driver\android_winusb.inf`, right-click → Install, or
  `pnputil /add-driver … /install` as admin). The Link PC app also installs a newer one.

- **Wrong NDK picked up:** several NDKs can be installed side by side. `NDKROOT` must point at `27.2.12479018`.
  Re-run `SetupAndroid.bat` or set it by hand.
- **SDK Manager doesn't list 36.0.0 or 27.2.12479018:** "Show Package Details" isn't ticked.
- **UAT says the SDK isn't set up:** the shell was opened before `SetupAndroid.bat` ran. Restart VS Code.
