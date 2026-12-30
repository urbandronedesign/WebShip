# Plan: WebShip production pipeline — WebXR project template, automated Twinmotion export, fleet install, headless batch

Status: **decided 2026-12-12** (owner: "go with your recommendations for D1-D8 and start"). Decisions in section 9.

## 1. Goal

A studio-grade pipeline for every machine of the team:

1. **A "WebXR" project template** in Unreal's Project Browser, at engine start-up, that creates a project already
   set up for WebShip (plugin on, baked lighting, settings, starter map, first-run wizard).
2. **Twinmotion → Datasmith export without anyone clicking**, for one project or many.
3. **One installer** (plus a written step-by-step procedure) that sets up any machine the same way, and checks it.
4. **Batch processing**: a list (or a drop folder) of Twinmotion projects goes through export → import →
   materials → lighting → bake → three.js / WebXR export → site / Quest app, **unattended and headless** after
   the export, with one report per batch.

## 2. What exists today (facts, checked 2026-12-12)

| Piece | State | Gap |
| --- | --- | --- |
| New project | `newproject.py` makes a **C++** project per scene (WebShip + Datasmith editor-only, baked lighting, Quest profile), compiled with Visual Studio | Not in the Project Browser; needs Visual Studio on every machine; no template |
| Twinmotion intake | `tm_intake.py` opens the `.tm` in Twinmotion, puts the export folder on the clipboard, **waits for one manual click** (File ▸ Export ▸ Datasmith), then imports headless | The click: one person per project, not batchable |
| XR steps | `tm-step.ps1 -Step all` (plan → … → bake → bakereport) and `export-all.ps1` already run headless (`UnrealEditor-Cmd -run=pythonscript`), with PASS/FAIL lines | One project at a time, started by hand; defaults point at one PC's folders |
| Machine setup | `setup-pc.ps1` (Node, npm packages, KTX, OIDN, Chrome check), `install-into-project.ps1` (per project) | Unreal, Twinmotion, Visual Studio, ADB, Docker not covered; no machine roles; no fleet report |
| Release | Toolkit zip 0.3.0 (both plugins compiled, Tools, docs, manual EN/FR) | Installed per project, not per engine |

**Twinmotion automation, what the installed binaries show (2026.2 and 2025.2):**
- Twinmotion 2026.2 is a *cooked Unreal editor* (`TwinmotionCookedEditor-Win64-Shipping.exe`).
- **No Python**: the Python plugin is compiled without a runtime ("Python support is disabled"; no python DLL).
  Scripting Twinmotion from inside is impossible.
- **No export console command** among its ~180 `tm.*` console variables.
- What *is* there: a command-line switch **`-OpenProject=`**, the standard **`-execcmds=`**, `-unattended`, the
  exporter's own functions **`executeExportToDatasmithFile`, `…Optimized`, `…Straightforward`** (UI handlers,
  no arguments), a log category **`LogTwinmotionDatasmithExporter`** and a **`DatasmithExportFinished`** event.
- Epic's older "Twinmotion to Unreal importer" (reads `.tm` in Unreal directly) stopped at UE 5.1 and is not in
  5.9. **Datasmith export from Twinmotion stays the only route**, so the automation must drive Twinmotion itself.

## 3. Target architecture

```
                 ┌──────────── Workstation (artist) ───────────┐
 Twinmotion ───► │ Project Browser ▸ AEC ▸ WebXR (WebShip)      │  interactive: one project, guided
                 │ WebShip menu / panel / guide (EN-FR)         │
                 └──────────────────────────────────────────────┘
                 ┌──────────── Build node (1..n) ───────────────┐
 \\NAS\WebShip\  │ webship-batch service                        │
   inbox\*.tm ──►│  1 EXPORT   Twinmotion driver (desktop)      │  serial, one Twinmotion at a time
   jobs\*.json   │  2 INTAKE   new project from template        │  headless
                 │  3 PREPARE  tm-step all (… bake …)           │  headless, GPU queue
                 │  4 PUBLISH  export-all, site, Quest app      │  headless
                 │  report.html, logs, artefacts ──► \\NAS\out  │
                 └──────────────────────────────────────────────┘
```

Same toolkit everywhere; the **role** (workstation / build node) only decides what the installer adds.
Every machine-specific path lives in **one file**, `%ProgramData%\WebShip\machine.json` (engine dir, Twinmotion
exe, projects root, NAS share, GPU count), never in scripts' defaults.

## 4. Workstreams

### W1. The "WebXR" project template

**How Unreal does it:** the Project Browser lists every folder under `<Engine>\Templates` that has a
`Config\TemplateDefs.ini` (`LocalizedDisplayNames`, `LocalizedDescriptions`, `Categories=AEC`, thumbnail and
preview images in `Media\`). The folder is copied whole into the new project, renamed. Templates are read at
start-up (restart to see changes). Source: [Converting a project to a template](https://dev.epicgames.com/documentation/en-us/unreal-engine/converting-a-project-to-an-unreal-engine-template).

**Design:**
- `Templates\TP_WebXR_BP\` generated from the repo (`Tools/template/build_template.py`), installed to
  `<Engine>\Templates\` by the installer (admin rights; the only write into the engine folder besides W1's
  engine plugin). Display name **"WebXR (WebShip)"**, category **AEC**, EN + FR descriptions (the ini takes `fr`).
- **Blueprint-only** project: the WebShip plugin is installed **as an engine plugin**
  (`<Engine>\Plugins\Marketplace\WebShip`, compiled binaries from the release), so the project needs **no
  Visual Studio** and opens in seconds. The project's `.uproject` lists WebShip + Datasmith importer
  (editor-only) + the three.js export dependencies; `newproject.py` keeps the C++ path for the paused Unreal
  Quest APK only.
- Content: a starter map `Maps/Start` (sky + sun + post-process volume + Lightmass importance volume +
  PlayerStart, WebShip lighting preset "day"), `Config/` with the baked-lighting and WebShip renderer settings
  that `newproject.py` writes today (moved into the template files, one source of truth).
- **First-run wizard:** WebShip's `init_unreal.py` sees a project created from the template (marker
  `WebShip/template.json` with `"fresh": true`) and opens the panel's **Setup** page: *Import a Twinmotion
  project* (`.tm` → automatic export, W3) or *Import a Datasmith file* or *Start empty*. Then the guided steps.
- **Tools root** found without per-project setup: `machine.json` → `webship_root`, so a plugin in the engine
  finds the toolkit (replaces the per-project config `install-into-project.ps1` writes).
- **Test:** headless "create project from template" (`GameProjectUtils` via `-run=pythonscript`, or a copy +
  rename script identical to the browser's), open, `WEBSHIP_TEMPLATE PASS` when plugin, settings and map check out.

### W2. Installing on every machine

Two deliverables, kept in step: **`Install-WebShip.ps1`** (idempotent, re-runnable, `-CheckOnly`,
`-Role Workstation|BuildNode`, transcript log) and the **written procedure** (manual chapter 2, EN + FR, plus
`Docs/INSTALL.md`) that does the same thing by hand for a machine where scripts are not allowed.

| Step | What | How | Automatable |
| --- | --- | --- | --- |
| 0 | Windows 11, NVIDIA RTX ≥ 8 GB, driver ≥ the pinned version, 100 GB free | checks (`nvidia-smi`, WMI) | yes (check) |
| 1 | Epic Games Launcher, **Unreal Engine 5.9.0**, **Twinmotion (pinned version)**, signed in once | Launcher only; Epic gives no silent install. The script checks presence + exact versions and stops with the steps to do. Option: a studio *Installed Build* of UE copied from the NAS (no launcher; see decision D5) | check only |
| 2 | Git, Node.js LTS ≥ 20, 7-Zip, Google Chrome, Android platform-tools (ADB) | `winget install --exact --id …` with pinned versions | yes |
| 3 | WebShip toolkit to `C:\WebShip` (or chosen root) | from the release zip, SHA-256 checked | yes |
| 4 | Engine plugin + WebXR template into `<Engine>` | copy, admin, version file to detect updates | yes |
| 5 | Viewer tools: npm packages, KTX-Software, OIDN | existing `setup-pc.ps1` | yes |
| 6 | GPU Lightmass patch | **prebuilt** and shipped in the toolkit (decision D4), else built once with VS Build Tools | yes |
| 7 | Build node only: Docker Desktop + the webxr-to-native image (Quest app), scheduled task for the batch service, auto-logon account (W3) | winget + `schtasks` + documented security steps | mostly |
| 8 | `machine.json` written; **`webship doctor --machine`** runs every check and writes `machine-report.html` (versions, GPU, paths, free space, PASS/FAIL per line) | yes |

**Fleet view:** each machine's report is copied to `\\NAS\WebShip\machines\<host>.json`; one page lists all
machines with their versions, so "is every PC on 0.4.0 + UE 5.9.0 + TM 2026.2" is one look.
**Updates:** `Install-WebShip.ps1 -Update` replaces toolkit + engine plugin + template when the release is newer;
projects keep working because the plugin is in the engine, not in each project.

### W3. Twinmotion export without a click (the hard part)

Twinmotion has no API, so the driver **operates Twinmotion's own exporter** and proves the result.

**Spike S1 result (2026-12-12, Twinmotion 2025.2, Serre, RTX 5090): unattended export WORKS.** Recorded sequence:

| # | Step | How (what worked) | Notes |
| --- | --- | --- | --- |
| 1 | Open the project | `TwinmotionCookedEditor-Win64-Shipping.exe -OpenProject="<tm>"` | Log: `CProjectManager::tryToOpenProject() Project file successfully opened` (3.5 min for Serre) |
| 2 | Pop-ups while opening | window list by process (`UnrealWindow` titles: `Missing image file dialog`, `Progress dialog (Loading)`, `Message box dialog`) + a real click on the anchored button | Posted (`PostMessage`) clicks are **ignored** by Slate: real input needed |
| 3 | Home panel over the scene | real click on its close button | "Show on startup" can be turned off once per account |
| 4 | File ▸ Export to Datasmith file ▸ **Optimized** (Standard until 2026-12-30) | real mouse path with hover dwell (menus open on hover; a direct jump closes the submenu) | Menu items are Slate: invisible to UI Automation, positions from anchors |
| 5 | Windows *Save* dialog (`#32770` "Export to Datasmith") | `WM_SETTEXT` on the `Edit` (ID 1001, inside the file-name ComboBox) + `WM_COMMAND IDOK` | Pure messages: no focus, no mouse |
| 6 | Target folder rule | the folder must look like a UE project root: **create `<out>\Content` first** | Otherwise a WARNING "select the root folder of your Unreal Engine project" |
| 7 | Export runs | `Progress dialog (Export to Datasmith)` window, then gone | 5 min for Serre: 8.1 MB `.udatasmith`, 2.2 GB `_Assets`, 1.5 GB `Content` |
| 8 | Proof | element counts equal to the hand-made export of 8 Dec (944 actor meshes, 679 meshes, 142 actors, 14 lights, 5 cameras, 826 materials, 689 textures, 1357 asset files) | 2025.2 logs only the **start** (`[Task] CExportToDatasmithFile`), no end line: end = progress window gone + files stable + counts |

Not working: `-ExecCmds="ke * executeExportToDatasmithFile…"` (no effect, nothing logged); UI Automation inside
Twinmotion's own windows (each is one opaque pane). So the driver = **process window list + screenshot anchors +
real input for Twinmotion's own UI, Win32 messages for the Save dialog**, with assisted mode as the fallback.
Still to measure in the driver step: locked screen / RDP-minimised behaviour (real input needs a live desktop),
Twinmotion 2026.2 (positions differ: anchors per version), DPI / resolution independence (anchors found by image
matching, not fixed coordinates as in the spike).

**Driver (step 3, built 2026-12-12, not yet run live):** `Tools/twinmotion/driver.py` (`export`, `probe`, `calibrate`,
`validate`, `selftest`). The spike sequence is a STEP TABLE per version (`Tools/twinmotion/profiles/2025.2.json`,
`2026.2.json` = a copy marked `"calibrated": false` until checked): window-relative offsets from a corner, scaled by DPI;
optional reference crops (recorded by `calibrate`) verify a target before the click. Known pop-ups (missing images ->
OK, message box -> FAIL) are handled on every wait. The batch runner calls `export(tm, out_dir, timeout_s, log)`.
Tested against a fake desktop only (`Tests/test_twinmotion_driver.py`).

**Proof, not timing:** an export counts only when (a) `LogTwinmotionDatasmithExporter` logs the end of the
export / `DatasmithExportFinished` in `%LOCALAPPDATA%\Twinmotion\Saved\Logs\Twinmotion.log`, (b) the
`.udatasmith` and its `_Assets` folder stopped changing (the existing `wait_for_export`), (c) `check.py`
parses it and its mesh / material / light counts match the `.tm` inventory `tmfile.py` already reads (± tolerance).
Any mismatch = FAIL with a screenshot of the Twinmotion window attached to the report.

**Constraints of driving a desktop app (stated plainly):**
- Twinmotion needs a **GPU and an unlocked interactive desktop**. "Headless" for this one step means
  *unattended*, on a build node logged in to a dedicated local account (auto-logon, screen never locks, no
  sleep), or in an RDP session kept open. Every step after the export is truly headless.
- One Twinmotion at a time per machine (it shares its settings and log); the batch serialises this stage.
- The Twinmotion version is **pinned** (decision D1) because the anchors and export behaviour can change
  between versions; the installer and the driver refuse an unpinned version with a clear message.
- Twinmotion must have been signed in once on that account (Epic licence); the driver detects the sign-in
  screen and fails with that reason.

### W4. Batch, headless

**Job spec** (`batch.json` or a CSV the team fills in, or the drop folder `inbox\` with defaults):

```json
{
  "defaults": {"profile": "exterior", "quality": "Production", "outputs": ["web", "quest_app"], "publish": "site"},
  "projects": [
    {"tm": "\\\\NAS\\Projets\\Serre\\Serre.tm", "name": "Serre"},
    {"tm": "\\\\NAS\\Projets\\Loft\\Loft.tm", "name": "Loft", "quality": "Medium", "intake": {"lighting": {"preset": "golden_hour"}}}
  ]
}
```

**Runner** `Tools/batch/webship_batch.py` (engine Python, no new dependency) + `webship-batch.ps1` wrapper:
- Per project a **state machine** `queued → exported → imported → prepared → baked → exported_web → published`
  stored in `jobs\<batch>\<project>\state.json`; a re-run **resumes** at the first unfinished stage
  (`-From` / `-Only` per stage, like `tm-step.ps1`).
- Stages call the existing, tested entry points only: W3 driver → `tm_intake.py --udatasmith` (into the W1
  template) → `tm-step.ps1 -Step all` → `export-all.ps1` → site / `native/build.mjs`. No logic duplicated.
- **Concurrency:** export stage serial (one Twinmotion); import / prepare in parallel up to `machine.json`
  `max_editors` (RAM-bound); **bake stage = one per GPU** (VRAM-bound; the GPU preflight already estimates it).
- **Timeouts and retries** per stage (export 60 min, bake by scene size), one automatic retry, then FAIL and
  move on; the batch never stops on one bad project.
- **Isolation:** each project its own folder and log; the editor guard already refuses two editors on one
  `.uproject`; scratch user profile for Chrome shots.
- **Report:** `report.html` per batch (one row per project: stage reached, times, bake backend + VRAM, sizes,
  audit fails, parity SSIM, links to the site and APK, logs), machine-readable `report.json`, exit code 0/1.
  Optional notification (Teams/Slack webhook or e-mail) at the end; no external call without a configured URL.
- **Drop folder mode:** a scheduled task watches `\\NAS\WebShip\inbox`; a `.tm` (or `.udatasmith`) dropped there
  becomes a job with the defaults, results go to `\\NAS\WebShip\out\<name>\`.
- **From the editor too:** panel page *Batch* lists jobs and their state (read-only on a workstation), so an
  artist can see where their project is.

### W5. Professional hardening (applies to all of the above)

- One exit-code and PASS/FAIL line convention for every stage (already the repo's rule), collected by the runner.
- Versions recorded in every report: WebShip, UE, Twinmotion, driver, GPU driver — a result is reproducible.
- Tests: unit tests for the job state machine, the job-spec validator and the export proof (recorded logs and
  a small `.udatasmith` fixture); an end-to-end batch of **two** small projects on the build node as the release
  gate (one exported by the driver, one given as `.udatasmith`).
- Docs in the same commits: manual chapters (EN + FR) *Install on a machine*, *The WebXR template*, *Batch
  processing*; `Docs/INSTALL.md`; operator runbook for the build node (start, stop, read a report, recover).
- Security: the auto-logon account is local, non-admin, used only by the batch task; NAS access by a service
  credential stored with Windows Credential Manager, never in files; nothing leaves the network unless a
  webhook / publish target is configured.

## 5. Order, size and gates

**Status (2026-12-12).** Built: **S1** done. **S2** done: the template builds headless; a project made from it loads WebShip from the engine; the plugin-template warning tile was replaced by a template in the engine's `Templates`; a Fab build mismatch (launcher-updated Fab vs the engine) was found and handled (installer warning, Fab off in the template). **W2** installer merged. **W3** driver merged (tested against a fake desktop; the live checklist is still pending). **W4** batch merged. First-run import (W1) merged. Operator docs (manual EN/FR, chapters 4, 14, 15) written.

End-to-end batch on Serre (2026-12-13, job e2e3, one RTX build node, profile interior, Production, GPU Lightmass forced): every stage done in 1 h 22 min - import 2 min, prepare 64 min (412 audit fixes), bake 6 min (GPU Lightmass 50 s, 251 lightmapped meshes, 24 atlases, no UV warnings), web 9 min (glTF 509 MB, site 356 MB), Quest APK 1 min (404 MB). Two earlier runs found three merge bugs, fixed in 5c5be7f, 59792b6 and 77ffbd2. Open: the interior profile web budgets are exceeded (download 355/250 MB, 794/120 Mpix); the Twinmotion export stage was not part of this run (driver not yet tested live).

| # | Step | Size | Gate (who checks) |
| --- | --- | --- | --- |
| S1 | **Spike: Twinmotion unattended export** — DONE 2026-12-12: Serre exported with no hand on the mouse, identical to the manual export (W3 table). Left for step 3: locked screen / RDP, 2026.2, DPI | done | — |
| S2 | **Spike: template** — BP template + engine plugin in 5.9, copy/rename, Datasmith plugins, first-run hook | ½ d | New project from the browser opens with WebShip, no VS on the machine |
| 1 | W2 installer + `machine.json` + `doctor --machine` + written procedure | 2 d | Clean VM / spare PC: from nothing to `doctor` PASS following only the doc; then the script does the same |
| 2 | W1 template + first-run wizard + engine-plugin layout of the release | 2 d | Template project → Serre import → export PASS, identical to today's per-project route |
| 3 | W3 export driver (chosen mechanism + fallback + assisted mode) | 2–3 d | 5 consecutive unattended exports of 3 different `.tm` files, all proven |
| 4 | W4 batch runner, resume, concurrency, report, drop folder | 3 d | Batch of 3 projects overnight, one with a forced failure: the other two finish, report correct, resume works |
| 5 | Panel *Batch* page, notifications, fleet page | 1 d | Owner's look |
| 6 | Docs EN/FR, runbook, release 0.4.0, rollout to one pilot machine then all | 1–2 d | Every machine's report PASS on the fleet page |

About **2½–3 weeks** of work including spikes; the S1 outcome can move step 3 by ± 2 days.

## 6. Execution (as the earlier plans: orchestrator + agents by difficulty)

| Step | Model | Why |
| --- | --- | --- |
| S1 export spike, W3 driver | opus | Undocumented app behaviour, UI Automation, failure modes |
| S2, W1 template | sonnet | Documented engine mechanism, clear contract |
| W2 installer + procedure | sonnet | Scripting with known checks; docs tracking code |
| W4 runner state machine + report | opus (runner) / sonnet (report page) | Concurrency, resume, GPU queue |
| Docs translation FR | sonnet | As for the manual |

Every engine or Twinmotion run is serialised by the orchestrator, never on a project whose editor is open,
never on the owner's interactive session (tests use the build-node account or a spare machine).

## 7. Risks

| Risk | Effect | Answer |
| --- | --- | --- |
| Real input needs an unlocked desktop (S1: posted clicks are ignored) | No export on a locked PC | Dedicated build-node account with auto-logon and no lock, or an RDP session kept open; else assisted mode |
| A Twinmotion update moves its UI | Driver breaks | Version pinned; anchors per version; driver self-test on a sample `.tm` after any update |
| Epic licence sign-in expires on a build node | Export stage fails | Detected and reported with the reason; doc: re-sign once |
| Auto-logon policy not allowed by IT | No unattended Twinmotion | RDP-kept session or a dedicated export VM with GPU; else assisted mode for export only |
| Big scenes on one GPU | Bake queue long | One bake per GPU, size preflight already there; CPU fallback per job |
| Writing into the engine folder (template, plugin) | Admin needed, engine updates wipe it | Installer re-applies after engine updates (`-Update`), doctor detects absence |

## 8. Out of scope

A Twinmotion plugin (no SDK), macOS / Linux build nodes, cloud render farms, the paused Unreal Quest APK
(still built through the C++ path on request), automatic publishing to a public site without a person's OK.

## 9. Decisions (taken 2026-12-12: the recommendations below)

| # | Decision | Taken |
| --- | --- | --- |
| D1 | Pinned Twinmotion version for automation | **2026.2**; the driver always opens a **copy** of the `.tm` (2026.2 upgrades a 2025.2 file when it saves); 2025.2 (the S1 version) kept as the second supported version |
| D2 | Template kind | **Blueprint-only + WebShip as an engine plugin** (no Visual Studio on workstations) |
| D3 | Build node(s) | One dedicated RTX machine with an auto-logon local account to start; add nodes later (same installer) |
| D4 | GPU Lightmass patch | **Prebuilt, but only on the studio share**: the patched DLL is compiled from Epic's engine source, and the UE EULA lets engine-derived code go to other licensees, not to the public. So the public GitHub release keeps building it on first use (Visual Studio), and the installer copies a prebuilt one from `data_root` when the studio has put it there (found 2026-12-12, revising the earlier "ship it in the toolkit") |
| D5 | Unreal install | Epic Launcher on each PC (simplest, licence-clean); a studio Installed Build from the NAS only if machines are many |
| D6 | Shared storage | `machine.json` `data_root`: a local folder by default (`C:\WebShipData\{inbox,jobs,out,machines}`); point it at a NAS share when the team has one, nothing else changes |
| D7 | Notifications | **None** for now (a webhook URL in `machine.json` can be added later) |
| D8 | Batch outputs by default | Web site + Quest app (native) + report; publishing to GitHub Pages stays manual |
