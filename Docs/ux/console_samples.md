# Console output samples (phase A)

Real output of the windows WebShip opens, captured 2026-11-13. Success samples: see `E:\UE5Projects\ArchvizInteriorvol3\WebShip\three\ExportReport.txt` and the build windows.

## Preview with nothing exported (TMSpike)

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File E:\UE5Projects\WebShip\Tools\three\export-all.ps1 -Project E:\UE5Projects\TMSpike -ServeOnly`

```text
Nothing exported yet in E:\UE5Projects\TMSpike\WebShip\three
Au caractère E:\UE5Projects\WebShip\Tools\three\export-all.ps1:84 : 62
+ ... Path $Out "collision.glb"))) { throw "Nothing exported yet in $Out" }
+                                    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : OperationStopped: (Nothing exporte...e\WebShip\three:String) [], RuntimeException
    + FullyQualifiedErrorId : Nothing exported yet in E:\UE5Projects\TMSpike\WebShip\three
```
## Wrong project path

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File E:\UE5Projects\WebShip\Tools\webship.ps1 -Target Web -Project E:\UE5Projects\DoesNotExist`

```text
Resolve-Path : Impossible de trouver le chemin d'accès « E:\UE5Projects\DoesNotExist », car il n'existe pas.
Au caractère E:\UE5Projects\WebShip\Tools\webship.ps1:37 : 36
+ else { $UProject = (Get-ChildItem (Resolve-Path $Project).Path -Filte ...
+                                    ~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : ObjectNotFound: (E:\UE5Projects\DoesNotExist:String) [Resolve-Path], ItemNotFoundExcepti 
   on
    + FullyQualifiedErrorId : PathNotFound,Microsoft.PowerShell.Commands.ResolvePathCommand
```
## Unknown export step

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File E:\UE5Projects\WebShip\Tools\three\export-all.ps1 -Project E:\UE5Projects\TMSpike -Only colision`

```text
No map: pass -Map /Game/... (no intake.json map and no GameDefaultMap)
Au caractère E:\UE5Projects\WebShip\Tools\three\export-all.ps1:56 : 5
+     throw "No map: pass -Map /Game/... (no intake.json map and no Gam ...
+     ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : OperationStopped: (No map: pass -M...GameDefaultMap):String) [], RuntimeException
    + FullyQualifiedErrorId : No map: pass -Map /Game/... (no intake.json map and no GameDefaultMap)
```
## Install with no APK built (TMSpike)

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File E:\UE5Projects\WebShip\Tools\webship.ps1 -Target Quest -Project E:\UE5Projects\TMSpike -InstallOnly`

```text
No APK under E:\UE5Projects\TMSpike\Saved\WebShip\Quest-Development
Au caractère E:\UE5Projects\WebShip\Tools\webship.ps1:117 : 22
+     if (-not $apk) { throw "No APK under $OutDir" }
+                      ~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : OperationStopped: (No APK under E:...est-Development:String) [], RuntimeException
    + FullyQualifiedErrorId : No APK under E:\UE5Projects\TMSpike\Saved\WebShip\Quest-Development
```
## Check setup (doctor CLI) on Vol3

Command: `"C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\Win64\python.exe" E:\UE5Projects\WebShip\Plugins\WebShip\Content\Python\webship\doctor.py --project E:\UE5Projects\ArchvizInteriorvol3`

```text
WebShip doctor: OK  (engine C:\Program Files\Epic Games\UE_5.9\Engine)
[android]
  OK   engine Android component: C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\Android\UnrealGame.target
  OK   ANDROID_HOME: C:\Users\<user>\AppData\Local\Android\Sdk
  OK   NDKROOT: C:\Users\<user>\AppData\Local\Android\Sdk\ndk\27.2.12479018
  OK   NDK: C:\Users\<user>\AppData\Local\Android\Sdk\ndk\27.2.12479018
  OK   build-tools: C:\Users\<user>\AppData\Local\Android\Sdk\build-tools\36.0.0
  OK   platform: C:\Users\<user>\AppData\Local\Android\Sdk\platforms\android-36
  OK   cmake: C:\Users\<user>\AppData\Local\Android\Sdk\cmake\3.22.1
  OK   cmdline-tools: C:\Users\<user>\AppData\Local\Android\Sdk\cmdline-tools\latest
  OK   JDK: JDK 21 (C:\Users\<user>\AppData\Local\WebShip\jdk-21.0.13.0.2+1)
  OK   Quest (adb): 192.168.0.10:5555 device product:eureka model:Quest_3 device:eureka transport_id:7
[web]
  OK   EMSDK: E:/emsdk
  OK   three.js: Node.js: C:\Program Files\nodejs\node.EXE
  OK   three.js: packages: Tools/three/node_modules OK
  OK   three.js: KTX-Software: C:\Users\<user>\AppData\Local\WebShip\KTX-Software-4.4.2\bin\ktx.exe
  OK   three.js: GeometryScripting: enabled
[project]
  OK   project: E:\UE5Projects\ArchvizInteriorvol3\ArchVizInteriorVol3.uproject
  OK   C++ module: ArchVizInteriorVol3
  OK   TargetPlatforms Android: listed
  OK   TargetPlatforms Wasm: listed
  OK   XR plugins web-safe: all limited to Win64 + Android
  OK   WebShip entry: editor-only
```

