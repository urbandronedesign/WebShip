# Plan: automatic check, strategy and preparation of Twinmotion scenes (WebShip M7, "AutoPrep")

**Status (2026-11-12, night):** approved by the user with scope **steps 1-3 first**; interior for validation =
`C:\Users\<user>\Desktop\SUITE+1.skp` (SketchUp 2026, through Twinmotion). **Steps 1-3 done:** profiles
(`Templates/Profiles/{interior,exterior,large_site,product}.json`), `check.py` (pre-import, 0.6 s on Desert),
`classify.py`, `estimate.py` (the one around-the-player implementation; survey uses it), `planner.py` (levers take
turns by visual cost, 5% tolerance, user values pinned), `prep.py` applying the plan (+ device-profile values via
`config.apply_plan_device_settings`), `lighting.py` mode from the profile, `tm-step.ps1 -Step plan`
(`Tools/editor/tm_plan.py`), `tm_intake.py` checks the export before importing. Tests (no Unreal):
`Tests/test_m7_planner.py`, `Tests/test_m7_check.py`, all pass. **Measured on Desert:** predictions vs result after
Optimize: 1,918,873 / 987,152 predicted vs 1,919,825 / 988,104 measured (web / Quest triangles), then
2,023,873 / 1,049,815 vs 2,018,553 / 1,044,495: within 0.5%. Not done: steps 4-8 (glass master, in-editor Prepare
button + before/after shots, panel Import page, verify-after-build, interior + test001 validation).

## Context

The Twinmotion intake (M6) works on Desert, but **the strategy came from the user**: zones, dynamic light for
exteriors, the Quest start camera, how much to cut. Each step is a separate command, and every problem was found
late: missing textures, invisible decals, 102 MB of Twinmotion content in the web build, a 21-minute reduction.

M7 makes the plugin **check** each exported scene, **decide** the strategy, **prepare** the scene within budget,
and **verify** the builds. The user keeps the decisions that need taste: the scene type when it's unclear, the
start camera, and the visual check, which WebShip makes fast.

Validated on three scenes: Desert (exterior), an interior (to choose: a Twinmotion sample or one of the user's), and
`D:\Scenes\test001.tm` (large exterior).

## Principles (what makes it better than a script chain)

1. **Predict, then apply once.**
   - Every lever has a cheap estimator: cull distance, minimum LOD, zone radius, texture cap.
   - These run from the survey data (instance positions, LOD triangle counts, texture sizes), without touching
     assets.
   - The planner tries lever combinations on the estimates, picks the cheapest one that meets the budgets, then
     applies it in one pass.
   - Mesh builds (minutes each) happen once, not once per attempt.
2. **Strategy as data, not code.**
   - Profiles in `Templates/Profiles/*.json`: interior, exterior, large site, product.
   - Each profile holds the budgets per target, the levers in order of visual cost, their limits (e.g.
     vegetation cull never below 40 m), the lighting mode (exterior: dynamic, no bake, no horizon sphere; interior:
     baked, as decided with the user on Desert) and the default zone sizes.
   - The project's `intake.json` records the chosen profile plus any overrides. Tuning means editing a profile,
     not Python.
3. **Every decision has a reason in the report**, e.g. "exterior because 4.3 km wide, sky above 11/11 cameras,
   25,000 vegetation instances" or "vegetation cull 80 → 60 m because Quest was 1.41 M > 1 M".
4. **Check the effect, not the call** (a lesson from M6).
   - Each applied action re-measures and fails loudly if nothing changed.
   - Material compiles are checked in the log, where failures appear as warnings.
5. **Re-runnable and re-exportable.**
   - If the user re-exports from Twinmotion after changes, a re-import keeps the decisions (profile, zones, start
     camera, overrides).
   - The report lists what changed in the scene (meshes added or removed, new materials).
6. **The visual check is guided, not skipped.**
   - The Prepare run takes before/after shots in the editor from the Twinmotion cameras. Captures work there,
     not headless.
   - It shows them side by side, with a short "look here" list: decals, glass, materials with dropped
     parameters, reduced meshes near the cameras.

## Components

### 1. Scene check (`webship/check.py`, two passes)

**Pre-import** (seconds, no Unreal; reads the `.udatasmith` XML and the PNG/udsmesh headers):
- **Inventory:** mesh/actor/instance counts, materials by Twinmotion master, texture count and sizes, cameras,
  lights, decals, hierarchical vegetation, scene extent.
- **Lint, each issue with a severity and an auto-fix flag:**
  - no cameras (no start point);
  - meshes over 1 M triangles (estimated from the udsmesh size);
  - textures over 4K;
  - glass or transparent materials;
  - decals (not drawn on Quest);
  - lost Twinmotion features (weather, seasons, animated characters and vehicles, landscape as meshes);
  - an export missing `Content/Twinmotion`;
  - an export folder lacking `Content` (the root-folder error).
- **Output:** `reports/check.md` plus a traffic-light summary, shown before the import even starts.

**Post-import:**
- the existing survey: exact triangles, sections and textures;
- material compile status;
- leftover references to `/Game/Twinmotion`;
- dependency leaks (soft references).

### 2. Classification (`webship/classify.py`)

The scene type comes from measurable signals, each weighted, with a confidence:
- extent;
- ceiling above the cameras (a line trace up from each camera);
- exported lights;
- vegetation instance count;
- share of sky in the camera views (trace fan);
- far meshes.

The output is a profile name, its confidence and its reasons. Below a confidence threshold (or when the scene is
"mixed", e.g. a house with a garden), the panel asks the user to pick. The choice is saved.

### 3. Strategy planner (`webship/planner.py`)

Inputs:
- the profile;
- the survey (instance positions, LOD triangle counts and screen sizes, sections, texture sizes, zones);
- the targets (web, Quest).

Levers, from least to most visible, each with an estimator and limits:
1. instance repeated meshes (draw calls);
2. LOD chains and Quest minimum LOD (triangles);
3. far-scenery reduction through the Nanite fallback (triangles);
4. vegetation cull distance per target (triangles and draws);
5. mid-zone radius (triangles);
6. texture caps for the mid/far zone, per target (Mpix, download size);
7. vegetation density on Quest, when it becomes possible (bake-time thinning in the editor);
8. the last resort: flag the scene as over budget and say which objects to simplify in Twinmotion.

The planner searches greedily in profile order: it takes the next lever while it improves the worst-ratio metric,
until every target is within budget. It produces an **action plan** that is applied once and reported with
predicted numbers. After applying, the survey re-measures, and any prediction error over 10% is reported (that
calibrates the estimators).

### 4. Materials check and fixes (part of Prepare)

- Classify each converted material: opaque, masked, glass/translucent, emissive, decal.
- **Glass:** a mobile-safe translucent master (no refraction) when glass is detected.
- **Decals on Quest:** warn, with the option to bake them into the surface material later.
- Compile check for every master on the target shader platforms, taken from the build's cook log, plus the
  editor log at conversion time.
- `detach_twinmotion` and the never-cook list stay (already done in M6).

### 5. Prepare runner (in the editor, with progress)

- One **Prepare** button runs:
  - check → classify (asking only if unsure) → plan → apply;
  - optimize → materials → lighting → start → VR;
  - before/after shots → report.
- It runs as a tick-based job inside the editor, so the UI stays responsive and the before/after captures work.
- It's **cancellable**, and **resumable** from `intake.json`'s step state.
- It fails loudly with the step and the reason.
- Each step is still available on its own: `tm-step.ps1` (headless) and the panel rows.

### 6. Verify after building (`webship_report.py` + `planner`)

- After `webship.ps1`, compare against the plan:
  - the real web download and APK size against the profile's size budgets;
  - cook-time material compile failures;
  - leak checks (never-cook, XR receipt: already done).
- If over a size budget, propose the next texture lever and rebuild.
- Later, with the headset: read OVR Metrics (frame rate, GPU time) for the start view and store it next to the
  estimate, to calibrate the Quest triangle/draw budgets per profile from real measurements, not guidance.

### 7. Panel: Import page

One row per stage, each with a status dot, a short result, a "report" link and a run/re-run button:
1. **Check**: traffic lights, issues with a "fix" button where automatic.
2. **Scene type**: detected profile with reasons, plus an override drop-down.
3. **Plan**: predicted before/after per target, with the levers chosen.
4. **Prepare**: the one-button run, with progress.
5. **Look**: before/after shots per camera, plus the "look here" list.
6. **Builds**: links to the Ship page; results against the plan.

## Files

| | Files |
| --- | --- |
| **New** | `webship/{check,classify,planner,prepare,shots}.py`, `Templates/Profiles/{interior,exterior,large_site,product}.json`, `Tests/test_m7_planner.py` (estimators and planner on recorded survey data, no Unreal), `Tests/test_m7_check.py` (pre-import check on a checked-in small .udatasmith) |
| **Changed** | `prep.py` (apply an action plan instead of fixed rules), `materials.py` (glass master, classification), `lighting.py` (mode from the profile), `zones.py` (zone sizes from the profile), `survey.py` (expose the per-instance data the estimators need), `panel.py` / `panel_build.py` (Import page), `tm_intake.py` (pre-import check, re-import keeping decisions), `webship_report.py` (compare with the plan), USER_GUIDE / HANDOFF |

## Verification

1. **Unit, no Unreal:** the planner on Desert's recorded survey reproduces the hand-made result (web ≤ 2.5 M,
   Quest ≤ 1 M with vegetation cull ≥ 40 m), and its estimators match the measured numbers within 10%.
2. **Desert from scratch** (re-import of the same export), one Prepare click:
   - same or better numbers than by hand;
   - the user approves the look from the before/after shots;
   - the builds pass every check.
3. **An interior:** classified as interior with no question, baked lighting chosen, the bake fits its budget,
   materials look right.
4. **test001.tm (large exterior):** classified large-site, the planner meets the budgets or says what to simplify.
5. **Re-export:** change something in Twinmotion, re-export, re-import. Decisions are kept and the diff is
   reported.
6. **Later, headset:** frame rate at the start camera ≥ 72 Hz; the estimate vs. measure pair is stored for
   calibration.

## Order and rough size

1. Profiles + classification + pre-import check (2 d)
2. Estimators + planner with tests on Desert's data (2–3 d)
3. `prep.py` applying a plan + post-apply checks (1 d)
4. Glass master + material classification (1 d)
5. In-editor Prepare runner + before/after shots (2 d)
6. Panel Import page (2 d)
7. Verify-after-build (1 d)
8. Interior + test001 validation (2 d)

Steps 1–3 already give "check + automatic strategy" headless; 5–6 make it one click.
