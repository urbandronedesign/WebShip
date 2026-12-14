"""Stage -> commands. One function per stage, all called through build(); the runner executes what they return, the
tests and --dry-run inspect it. Every command is an existing, tested entry point (Docs/PLAN_PIPELINE.md W4: "No logic
duplicated"); the only conditions repeated here are the two tm-step.ps1 "all" reads from intake.json at run time
(ship only with "prep_stage": "edit"; nothing to bake when lighting chose "exterior-dynamic"), because "all" cannot
stop before the bake (it has -From, no -To) and the bake must wait for a GPU slot.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from state import DEFAULT_TIMEOUT_MIN, read_json

HERE = Path(__file__).resolve().parent
EXIT_NO_RETRY = 3                       # a helper's "retrying cannot help" (no driver, a project folder in the way)

# which machine-wide slot a stage holds while it runs (machine.json: max_editors, gpus; Twinmotion: one)
RESOURCE = {"export": "twinmotion", "import": "editor", "prepare": "editor", "bake": "gpu", "web": "editor",
            "app": None, "publish": None}
# stages that open an editor on the project's .uproject (never two at once on one project, across runners too)
EDITOR_STAGES = ("import", "prepare", "bake", "web")
# tm-step.ps1 "all", up to (not including) the bake: the prepare stage. survey, density, bakelayers, refshots stay
# manual, as in "all".
PREPARE_STEPS = ("plan", "optimize", "materials", "impostors", "lighting", "audit", "effects", "start", "vr", "ship")
APK_CONTAINER = "w2n"                   # Docs/THREE_NATIVE.md section 3


@dataclass
class Cmd:
    key: str                                    # unique in its stage: a resumed stage skips the keys already done
    label: str
    argv: list[str]
    cwd: str | None = None
    env: dict | None = None                     # added to os.environ
    when: Callable[[], str | None] | None = None   # at run time: a reason to skip this command, or None to run it
    when_text: str = ""                         # the condition, for --dry-run
    no_retry_codes: tuple = ()
    optional: bool = False                      # a skip (when) is a note, the stage still passes


@dataclass
class StagePlan:
    stage: str
    cmds: list[Cmd] = field(default_factory=list)
    resource: str | None = None
    timeout_s: int = 3600
    skip: str | None = None                     # known now: the stage does not apply to this job
    skip_at_run: Callable[[], str | None] | None = None   # decided when the stage starts (intake.json)
    skip_at_run_text: str = ""
    uproject: str | None = None                 # the project lock (editor stages)


@dataclass
class Context:
    settings: dict                              # machine.json (webship.machine.load)
    webship_root: Path
    batch_dir: Path
    python: str
    powershell: str = "powershell.exe"
    node: str = "node"
    docker: str = "docker"
    extra: dict = field(default_factory=dict)

    @property
    def engine_dir(self) -> str:
        return self.settings["engine_dir"]

    @property
    def projects_root(self) -> Path:
        return Path(self.settings["projects_root"])


def engine_python(engine_dir: str) -> str | None:
    """The engine's python.exe, or None: Python3/Win64 before the 5.9 hotfix (CL 61469031), Python3/<version>/Win64
    (3.13) since; the newest versioned folder wins (webship.machine.engine_python, Get-EnginePython)."""
    base = Path(engine_dir) / "Binaries" / "ThirdParty" / "Python3"
    cands = [base / "Win64" / "python.exe"]
    try:
        vers = [d for d in base.iterdir() if d.is_dir() and all(x.isdigit() for x in d.name.split("."))]
        cands += [d / "Win64" / "python.exe" for d in sorted(vers, key=lambda d: tuple(int(x) for x in d.name.split(".")), reverse=True)]
    except OSError:
        pass
    return next((str(p) for p in cands if p.is_file()), None)


def project_dir(ctx: Context, ps) -> Path:
    return Path(ps.data.get("project_dir") or (ctx.projects_root / ps.name))


def intake(ctx: Context, ps) -> dict:
    return read_json(project_dir(ctx, ps) / "WebShip" / "intake.json", {}) or {}


def timeout_s(stage: str, ps) -> int:
    """The job's timeout_min, else for the bake one from the scene size the import logged, else the default."""
    job = ps.data["job"]
    t = (job.get("timeout_min") or {}).get(stage)
    if t:
        return int(float(t) * 60)
    if stage == "bake":
        tris = (ps.data.get("scene") or {}).get("triangles")
        if tris:
            # A heuristic, not a measurement: 1 h + 1 h per 2 M placed triangles, 1..12 h. Lightmass time follows the
            # lightmapped surface more than triangles; the bakes of the first batches should replace this
            hours = min(12.0, max(1.0, 1.0 + tris / 2e6))
            return int(hours * 3600)
    return DEFAULT_TIMEOUT_MIN[stage] * 60


def tm_step(ctx: Context, pdir: Path, step: str, *extra: str) -> list[str]:
    return [ctx.powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(ctx.webship_root / "Tools" / "tm-step.ps1"), "-Project", str(pdir), "-Step", step,
            *extra, "-EngineDir", ctx.engine_dir]


def helper(ctx: Context, *args: str) -> list[str]:
    return [ctx.python, "-B", str(HERE / "helpers.py"), *args]


def export_dir(ps) -> Path:
    return ps.folder / "export"


# ------------------------------------------------------------------------------------------------ the stages
def build_export(ctx: Context, ps) -> StagePlan:
    job = ps.data["job"]
    plan = StagePlan("export", resource=RESOURCE["export"], timeout_s=timeout_s("export", ps))
    if job["source"] == "udatasmith":
        plan.skip = "the job gives a .udatasmith: no Twinmotion export"
        return plan
    if job["source"] == "usd":
        plan.skip = "the job gives a USD file: no Blender export"
        return plan
    out = export_dir(ps)
    if job["source"] == "blend":
        # Blender headless (-b -Y) through blender_intake.py --export-only: its own slot (one Blender at a time: the
        # export is CPU / GPU heavy) and its own timeout (timeout_min.export). The result file carries the reason.
        plan.resource = "blender"
        argv = [ctx.python, "-I", "-B", str(ctx.webship_root / "Tools" / "blender_intake.py"), job["tm"],
                "--export-only", "--out", str(out), "--result", str(out / "result.json"), "--engine", ctx.engine_dir]
        blender = ctx.settings.get("blender_exe")
        if blender:
            argv += ["--blender", str(blender)]
        if job.get("profile"):                       # its density bands size the wsLightmap UVs (lightmap_uv.py)
            argv += ["--profile", str(job["profile"])]
        plan.cmds.append(Cmd("export", "Blender export (headless, blender_intake.py --export-only)", argv,
                             no_retry_codes=(EXIT_NO_RETRY,)))
        return plan
    # the driver gets the stage's time minus 2 min, so it can stop Twinmotion and say why before the runner kills it
    plan.cmds.append(Cmd("export", "Twinmotion export (driver)",
                         helper(ctx, "export", "--tm", job["tm"], "--out", str(out),
                                "--timeout", str(max(60, plan.timeout_s - 120)), "--result", str(out / "result.json")),
                         no_retry_codes=(EXIT_NO_RETRY,)))
    return plan


def udatasmith_for(ps) -> str:
    job = ps.data["job"]
    if job["source"] == "udatasmith":
        return job["tm"]
    return ps.data.get("udatasmith") or str(export_dir(ps) / f"{ps.name}.udatasmith")


def usd_for(ps) -> str:
    """The USD a Blender job imports: the .usd/.usdc the job gave, or the export stage's result."""
    job = ps.data["job"]
    if job["source"] == "usd":
        return job["tm"]
    return ps.data.get("usd") or str(export_dir(ps) / f"{Path(job['tm']).stem}.usdc")


def build_import(ctx: Context, ps) -> StagePlan:
    job = ps.data["job"]
    pdir = ctx.projects_root / ps.name
    plan = StagePlan("import", resource=RESOURCE["import"], timeout_s=timeout_s("import", ps),
                     uproject=str(pdir / f"{ps.name}.uproject"))
    if job["source"] in ("blend", "usd"):
        # The scene is imported from USD (USDImporter in the new project), flattened and given lightmap UVs; a .blend
        # job names the .blend as the source and hands over the USD its export stage wrote (--usd: no second Blender run)
        argv = [ctx.python, "-I", "-B", str(ctx.webship_root / "Tools" / "blender_intake.py"), job["tm"]]
        if job["source"] == "blend":
            argv += ["--usd", usd_for(ps)]
        argv += ["--name", ps.name, "--projects", str(ctx.projects_root), "--engine", ctx.engine_dir, "--no-open"]
        plan.cmds.append(Cmd("intake", "new project + headless USD import (blender_intake.py)", argv))
        return plan
    argv = [ctx.python, "-I", "-B", str(ctx.webship_root / "Tools" / "tm_intake.py")]
    if job["source"] == "tm":
        argv.append(job["tm"])           # with --udatasmith: no Twinmotion, but the .tm feeds the fidelity inventory
    elif job.get("source_tm"):
        argv.append(job["source_tm"])    # a .udatasmith job that names the .tm it came from: same, and the sounds
    argv += ["--udatasmith", udatasmith_for(ps), "--name", ps.name, "--projects", str(ctx.projects_root),
             "--engine", ctx.engine_dir, "--no-open"]      # the batch machine's engine; no report window on a build node
    plan.cmds.append(Cmd("intake", "check + new project + headless import (tm_intake.py)", argv))
    return plan


def build_prepare(ctx: Context, ps) -> StagePlan:
    pdir = project_dir(ctx, ps)
    plan = StagePlan("prepare", resource=RESOURCE["prepare"], timeout_s=timeout_s("prepare", ps),
                     uproject=str(pdir / f"{ps.name}.uproject"))
    plan.cmds.append(Cmd("intake_overrides", "job's profile + intake overrides -> intake.json",
                         helper(ctx, "merge-intake", "--project-dir", str(pdir), "--state", str(ps.file))))
    for s in PREPARE_STEPS:
        c = Cmd(s, f"tm-step {s}", tm_step(ctx, pdir, s))
        if s == "ship":
            c.when = lambda: None if intake(ctx, ps).get("prep_stage") == "edit" else \
                "ship skipped (one map, optimized in place: intake.json has no \"prep_stage\": \"edit\")"
            c.when_text = "only if intake.json prep_stage = edit (as tm-step all)"
            c.optional = True
        plan.cmds.append(c)
    return plan


def _dynamic(ctx: Context, ps) -> str | None:
    kind = ((intake(ctx, ps).get("steps") or {}).get("lighting_setup") or {}).get("kind")
    return "dynamic lighting (exterior-dynamic): nothing to bake" if kind == "exterior-dynamic" else None


def build_bake(ctx: Context, ps) -> StagePlan:
    job = ps.data["job"]
    pdir = project_dir(ctx, ps)
    plan = StagePlan("bake", resource=RESOURCE["bake"], timeout_s=timeout_s("bake", ps),
                     uproject=str(pdir / f"{ps.name}.uproject"))
    plan.skip_at_run = lambda: _dynamic(ctx, ps)
    plan.skip_at_run_text = "skipped when intake.json steps.lighting_setup.kind = exterior-dynamic (as tm-step all)"
    measured = lambda: None if ((intake(ctx, ps).get("lighting") or {}).get("bake_gate") == "measured") else \
        "no measured gate (intake.json lighting.bake_gate is not \"measured\")"
    for s in ("testbake", "testbake_gate"):
        plan.cmds.append(Cmd(s, f"tm-step {s}", tm_step(ctx, pdir, s), when=measured, optional=True,
                             when_text="only if intake.json lighting.bake_gate = measured (as tm-step all)"))
    q = ("-Quality", job["quality"]) if job.get("quality") else ()
    plan.cmds.append(Cmd("bake", "tm-step bake" + (f" ({job['quality']})" if q else ""), tm_step(ctx, pdir, "bake", *q)))
    plan.cmds.append(Cmd("bakereport", "tm-step bakereport", tm_step(ctx, pdir, "bakereport")))
    return plan


def build_web(ctx: Context, ps) -> StagePlan:
    job = ps.data["job"]
    pdir = project_dir(ctx, ps)
    plan = StagePlan("web", resource=RESOURCE["web"], timeout_s=timeout_s("web", ps),
                     uproject=str(pdir / f"{ps.name}.uproject"))
    outs = job.get("outputs") or []
    if not outs:
        plan.skip = "no outputs asked (outputs: [])"
        return plan
    plan.cmds.append(Cmd("export_all", "three.js / WebXR export (export-all.ps1)",
                         [ctx.powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                          str(ctx.webship_root / "Tools" / "three" / "export-all.ps1"), "-Project", str(pdir),
                          "-EngineDir", ctx.engine_dir]))
    if "web" in outs:
        three = ctx.webship_root / "Plugins" / "WebShip" / "Content" / "Python" / "webship" / "three.py"
        plan.cmds.append(Cmd("site", "site folder (three.py site)", [ctx.python, "-B", str(three), "site", str(pdir)]))
    return plan


def apk_slug(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum()) or "app"


def docker_ready(ctx: Context, container: str = APK_CONTAINER) -> str | None:
    """None when the webxr-to-native container exists (Docs/THREE_NATIVE.md section 3), else why not."""
    if not shutil.which(ctx.docker):
        return "Docker is not installed (the APK is packed in the w2n Linux container, Docs/THREE_NATIVE.md)"
    try:
        r = subprocess.run([ctx.docker, "inspect", "-f", "{{.State.Status}}", container], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"docker did not answer ({e})"
    if r.returncode != 0:
        return f"no '{container}' container (set it up once: Docs/THREE_NATIVE.md section 3)"
    return None


def build_app(ctx: Context, ps) -> StagePlan:
    job = ps.data["job"]
    pdir = project_dir(ctx, ps)
    plan = StagePlan("app", resource=RESOURCE["app"], timeout_s=timeout_s("app", ps))
    if "quest_app" not in (job.get("outputs") or []):
        plan.skip = "quest_app not in outputs"
        return plan
    native = pdir / "WebShip" / "three" / "native"
    plan.cmds.append(Cmd("native", "native app folder (native/build.mjs)",
                         [ctx.node, str(ctx.webship_root / "Tools" / "three" / "native" / "build.mjs"),
                          "--project", str(pdir), "--name", ps.name]))
    # The APK (Docs/THREE_NATIVE.md section 4): only where the build container exists; elsewhere the stage still
    # passes with the app folder and a note saying why there is no APK (pack it later by hand, same commands)
    slug, c = apk_slug(ps.name), APK_CONTAINER
    ready = lambda: (lambda r: f"APK not packed: {r}" if r else None)(docker_ready(ctx, c))
    steps = [
        ("docker_start", [ctx.docker, "start", c]),
        ("apk_clean", [ctx.docker, "exec", c, "rm", "-rf", f"/work/apps-in/{slug}"]),
        ("apk_dirs", [ctx.docker, "exec", c, "mkdir", "-p", "/work/apps-in", "/work/out"]),
        ("apk_copy_in", [ctx.docker, "cp", str(native), f"{c}:/work/apps-in/{slug}"]),
        ("apk_pack", [ctx.docker, "exec", c, "bash", "-c",
                      f"cd /work/webxr-to-native && source tools/env.sh && node tools/pack.mjs "
                      f"/work/apps-in/{slug}/host.json --out /work/out/{slug}.apk"]),
        ("apk_copy_out", [ctx.docker, "cp", f"{c}:/work/out/{slug}.apk", str(native / f"{slug}.apk")]),
    ]
    for key, argv in steps:
        plan.cmds.append(Cmd(key, f"APK: {key}", argv, when=ready, optional=True,
                             when_text=f"only if Docker has the '{c}' container"))
    return plan


def build_publish(ctx: Context, ps) -> StagePlan:
    job = ps.data["job"]
    pdir = project_dir(ctx, ps)
    plan = StagePlan("publish", resource=RESOURCE["publish"], timeout_s=timeout_s("publish", ps))
    if not job.get("publish"):
        plan.skip = "off (decision D8: publishing to GitHub Pages stays manual)"
        return plan
    if "web" not in (job.get("outputs") or []):
        plan.skip = "publish needs the web output"
        return plan
    if not job.get("publish_command"):
        plan.skip = "publish asked but no publish_command in the job: publish the site folder by hand"
        return plan
    site = pdir / "Saved" / "WebShip" / "Three-Site"          # three.py default_site_dir
    subst = {"site": str(site), "project": str(pdir), "name": ps.name}
    plan.cmds.append(Cmd("publish", "publish_command", [a.format(**subst) for a in job["publish_command"]]))
    return plan


BUILDERS = {"export": build_export, "import": build_import, "prepare": build_prepare, "bake": build_bake,
            "web": build_web, "app": build_app, "publish": build_publish}


def build(stage: str, ctx: Context, ps) -> StagePlan:
    return BUILDERS[stage](ctx, ps)


def describe(plan: StagePlan) -> list[str]:
    """--dry-run lines for one stage."""
    head = f"  [{plan.stage}] slot={plan.resource or '-'} timeout={plan.timeout_s // 60} min"
    if plan.skip:
        return [f"  [{plan.stage}] SKIP: {plan.skip}"]
    lines = [head]
    if plan.skip_at_run_text:
        lines.append(f"      ({plan.skip_at_run_text})")
    for c in plan.cmds:
        cond = f"   [{c.when_text}]" if c.when_text else ""
        lines.append(f"      {c.key}: {subprocess.list2cmdline(c.argv)}{cond}")
        if c.env:
            lines.append(f"         env: {json.dumps(c.env)}")
    return lines


def default_context(settings: dict, batch_dir: Path, webship_root: Path | None = None) -> Context:
    root = webship_root or HERE.parents[1]
    py = engine_python(settings["engine_dir"]) or sys.executable
    return Context(settings=settings, webship_root=Path(root), batch_dir=Path(batch_dir), python=py,
                   powershell=shutil.which("powershell.exe") or "powershell.exe", node=shutil.which("node") or "node",
                   docker=shutil.which("docker") or "docker")
