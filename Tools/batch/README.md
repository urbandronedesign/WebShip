# WebShip batch

Runs a list of Twinmotion projects (or Datasmith exports, or Blender scenes) through the whole WebShip chain with nobody at the
machine, and writes one report per batch. Plan: [Docs/PLAN_PIPELINE.md](../../Docs/PLAN_PIPELINE.md), workstream W4.

Every stage calls a tool that already works on its own, so a stage that fails can be run and read by hand the usual
way ([Docs/USER_GUIDE.md](../../Docs/USER_GUIDE.md) section 6):

| Stage | What runs | At once on one machine |
| --- | --- | --- |
| `export` | the Twinmotion driver (`Tools/twinmotion/driver.py`): `.tm` → `.udatasmith`. For a `.blend`: Blender headless (`-b -Y`, `Tools/blender_intake.py --export-only`) → `.usdc` + sidecar, in `<batch>\<project>\export`. Skipped when the job gives a `.udatasmith` or a `.usd` / `.usdc` | 1 (one Twinmotion), 1 (one Blender) |
| `import` | `Tools/tm_intake.py --udatasmith`: scene check, new project in `projects_root`, headless import. For a `.blend` / `.usd` / `.usdc`: `Tools/blender_intake.py` (USD import, flattened to static meshes, lightmap UVs) | `max_editors` |
| `prepare` | the job's `profile` and `intake` written into the project's `WebShip/intake.json`, then `tm-step.ps1` plan, optimize, materials, impostors, lighting, audit, effects, start, vr, ship (ship only with `"prep_stage": "edit"`): the `-Step all` chain up to the bake | `max_editors` |
| `bake` | `tm-step.ps1` bake (`-Quality` from the job) and bakereport; testbake + testbake_gate first when `lighting.bake_gate` is `measured`. Skipped for dynamic lighting (intake `lighting` `exterior_mode` `dynamic`), as `all` does | `gpus` |
| `web` | `Tools/three/export-all.ps1`, then the site folder (`three.py site`, into `<project>\Saved\WebShip\Three-Site`) | `max_editors` |
| `app` | `Tools/three/native/build.mjs` (the Quest app folder); then the APK, only where Docker has the `w2n` container ([Docs/THREE_NATIVE.md](../../Docs/THREE_NATIVE.md)). Without it the stage passes with the note *APK not packed* | no limit |
| `publish` | off: putting a site on GitHub Pages stays a person's decision. Runs the job's own `publish_command` when the job sets `"publish": "site"` | no limit |

`max_editors`, `gpus`, `data_root` and `projects_root` come from this machine's `machine.json`
(`%ProgramData%\WebShip\machine.json`). The limits hold across every batch running on the machine. Two stages of
the same project never run at the same time.

## The job file

`batch.json`:

```json
{
  "batch": "week50",
  "defaults": {"profile": null, "quality": "Production", "outputs": ["web", "quest_app"]},
  "projects": [
    {"tm": "D:\\Scenes\\Serre\\Serre.tm", "name": "Serre"},
    {"tm": "D:\\Scenes\\Classroom\\classroom.blend", "name": "Classroom", "profile": "interior",
     "intake": {"lighting": {"drop_blender_lights": ["exterior_fillLight"]}}},
    {"tm": "D:\\Exports\\Loft\\Loft.udatasmith", "name": "Loft", "quality": "Medium",
     "intake": {"lighting": {"preset": "golden_hour"}}},
    {"tm": "D:\\Scenes\\Office.tm", "timeout_min": {"bake": 480}}
  ]
}
```

Or a `batch.csv` the team fills in a spreadsheet (only `tm` is required; an empty cell takes the default):

```
tm,name,profile,quality,outputs
D:\Scenes\Serre\Serre.tm,Serre,,Production,web;quest_app
D:\Exports\Loft\Loft.udatasmith,Loft,interior,Medium,web
```

A CSV has no `defaults` block: put one in a file and pass `--defaults defaults.json`.

| Key | Meaning | Default |
| --- | --- | --- |
| `tm` | the `.tm`, a `.udatasmith` (then there is no Twinmotion export stage; keep the export's `_Assets` and `Content` folders next to it), a `.blend` (the export stage runs Blender 4.2+ headless: `blender_exe` of `machine.json`, else the newest in Program Files), or a `.usd` / `.usdc` exported from Blender (no export stage; keep its `textures` folder and `webship_blender.json` beside it) | required |
| `source_tm` | with a `.udatasmith` `tm`: the `.tm` it was exported from, recorded in `intake.json` so the Twinmotion sounds (WAV, volume, range) come through. Without it the sound emitters carry no audio. Also a CSV column | none |
| `name` | the Unreal project's name: a letter, then letters, digits or `_`, 20 characters at most. Names must be unique in the batch | from the file name |
| `profile` | `exterior`, `interior`, `large_site`, `product`: saved as your choice in `intake.json`; `null` lets the plan step decide | `null` |
| `quality` | bake quality: `Preview`, `Medium`, `High`, `Production` | the project's own |
| `outputs` | `web` (site folder) and / or `quest_app` (Quest app) | both |
| `intake` | anything to merge into the project's `intake.json` before the prepare stage (same keys as by hand) | none |
| `timeout_min` | minutes per stage, e.g. `{"bake": 480}`; for a `.blend`, `export` is Blender's own limit (60 by default: raise it for a big scene) | export 60, import 120, prepare 240, bake 240 (or from the scene size), web 120, app 30, publish 30 |
| `reuse_project` | `true` allows a project folder that already exists. Otherwise the batch refuses to import into a folder it did not create | `false` |
| `publish`, `publish_command` | `"site"` and an argument list (`{site}`, `{project}`, `{name}` are filled in) | off |

The file is checked before anything starts. An error names the row, for example
`week50.json project 3 (Office): name 'Office' is already used by project 1`.

## Commands

From PowerShell in the toolkit folder. The wrapper uses the engine's Python, and passes every argument through:

```powershell
Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --dry-run    # prints every command; changes nothing
Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json              # runs, or resumes, the batch
Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --from bake  # runs the bake and every stage after it again
Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --only web   # runs only the web stage, again
Tools\batch\webship-batch.ps1 status week50                        # where every project is
Tools\batch\webship-batch.ps1 watch                                # runs what is dropped in the inbox
```

`run` ends with exit code 0 when every project is done, and 1 otherwise. Add `--collect` to copy finished results to
`<data_root>\out\<name>\`.

## Where things go

```
<data_root>\jobs\<batch>\report.html     the live report: one row per project, status and time of each stage, bake
                        report.json      backend and VRAM, web size, links to the results and the logs
                        spec.json        the job as it was run
<data_root>\jobs\<batch>\<name>\state.json      the project's stages: status, times, exit code, tries, log
                               \logs\<stage>-<try>.log   everything the stage printed
                               \export\         the Twinmotion export (when the job gave a .tm)
<projects_root>\<name>\                  the Unreal project, its WebShip\reports\ and WebShip\three\ as by hand
<data_root>\out\<name>\                  with --collect / watch: site\, the APK, reports\
```

Open `report.html` while the batch runs: it is rewritten after every stage.

## Failures and resuming

- A stage that fails is tried **once more** automatically. If it fails again, it is marked *failed*, and that
  project stops there. The other projects carry on.
- A stage that runs past its time limit is stopped (with the editor it started) and marked failed with no retry: a
  second try would also run out of time. Raise its `timeout_min` and resume.
- **To resume, run the same command again.** Each project starts again at its first stage that is not done. Inside
  `prepare` and `bake` it starts at the `tm-step` step that failed, as `tm-step.ps1 -From` does. Finished projects
  are not touched.
- **Ctrl+C** stops the running stages and their editors, and puts those stages back to *pending*. A runner that
  was killed, or a machine that restarted, leaves a lock with a process id that is gone. The next `run` or `status`
  sees this. The stage shows as *stale* in `status`, and `run` starts it again.
- Some failures are not retried, because the same thing would happen again: no Twinmotion driver installed (give
  the job a `.udatasmith` instead), or a project folder that already exists and was not made by this batch.

## Drop folder

`watch` checks `<data_root>\inbox` every 10 s. Each item that has not changed for 30 s is moved to
`<data_root>\jobs\inbox-<date-time>\<name>\input\` and started as a new batch, with results copied to
`<data_root>\out\<name>\`. These items are picked up:

- a `.tm` file;
- a `.udatasmith` file (its `<name>_Assets` folder is moved with it);
- a `.blend` or a `.usd` / `.usdc` (the file alone is moved: a `.blend` that links other files, or a USD with
  textures, goes in a batch.json job instead, pointing at where those files are);
- a folder holding exactly one `.udatasmith`: a whole Twinmotion export folder, with its `Content` folder.

`<data_root>\inbox\defaults.json` (the same keys as a `defaults` block) is applied to every dropped item. Leave
`watch` running in a scheduled task on the build node.

## Notes

- The export stage needs Twinmotion on an unlocked desktop (see the plan, W3). Every stage after it runs headless.
- The import stage creates each project from the installed WebXR (WebShip) template: Blueprint-only, nothing to
  compile, no Visual Studio needed. Without the template installed it falls back to a C++ project (Visual Studio).
- The bake time limit taken from the scene size (1 h, plus 1 h per 2 million triangles placed, 12 h at most) is an
  estimate. Set `timeout_min.bake` when you know better.
