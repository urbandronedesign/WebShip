"""WebShip batch runner (Docs/PLAN_PIPELINE.md W4): Twinmotion projects -> export -> import -> prepare -> bake -> web
-> Quest app, unattended, one report per batch. Engine Python, stdlib only. Operator guide: Tools/batch/README.md.

    python runner.py run <batch.json|batch.csv> [--defaults defaults.json] [--from STAGE] [--only STAGE] [--dry-run]
                         [--collect]
    python runner.py status <batch name | batch folder>
    python runner.py watch [--poll 10] [--settle 30] [--once]

Scheduling (machine-wide: every runner on this machine shares the slot files in <data_root>/jobs/.slots/<host>/):
  export   one at a time (one Twinmotion per machine)
  import, prepare, web   at most machine.json max_editors at once
  bake     at most machine.json gpus at once
  never two stages of one project at once, never two editors on one .uproject (a lock per .uproject).
A stage gets its job's timeout (state.DEFAULT_TIMEOUT_MIN otherwise; the bake's from the imported scene's size), one
automatic retry (not after a timeout: it would only time out again), then FAILED; the other projects go on.
Ctrl+C: the running stages' processes are stopped and the stages go back to pending; a runner killed outright leaves
its lock behind with its pid, and the next runner sees that pid is gone and does the same. Re-running resumes at the
first stage not done (inside prepare / bake: at the first tm-step step not done, as tm-step -From).
Exit code: 0 when every project is done, 1 otherwise (130 after Ctrl+C).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
WEBSHIP = HERE.parents[1]
sys.path.insert(0, str(WEBSHIP / "Plugins" / "WebShip" / "Content" / "Python"))

import helpers  # noqa: E402
import jobspec  # noqa: E402
import report  # noqa: E402
import stages as stagemod  # noqa: E402
from state import (FINISHED, STAGES, ProjectLock, ProjectState, atomic_write_json, lock_is_stale, now,  # noqa: E402
                   read_json, try_lock, unlock)
from webship import machine  # noqa: E402

RUNNER_VERSION = "1"
MAX_TRIES = 2                                   # the first run + one automatic retry


def say(msg: str = "") -> None:
    print(msg, flush=True)


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop a stage's process AND its children (tm-step -> powershell -> UnrealEditor-Cmd): killing only the
    PowerShell would leave an editor writing the project."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass


def versions(ctx: stagemod.Context) -> dict:
    """What produced the results (plan W5: a result is reproducible). Best effort: a missing file = None."""
    v = {"runner": RUNNER_VERSION, "python": platform.python_version(), "host": socket.gethostname(),
         "twinmotion": ctx.settings.get("twinmotion_version"), "driver": helpers.driver_version(), "webship": None,
         "engine": None}
    up = read_json(ctx.webship_root / "Plugins" / "WebShip" / "WebShip.uplugin")
    if up:
        v["webship"] = up.get("VersionName")
    bv = read_json(Path(ctx.engine_dir) / "Build" / "Build.version")
    if bv:
        v["engine"] = f"{bv.get('MajorVersion')}.{bv.get('MinorVersion')}.{bv.get('PatchVersion')}" \
                      f" (CL {bv.get('Changelist')})"
    return v


def run_stage(plan: stagemod.StagePlan, log_path: Path, done_keys: list, stop: threading.Event, emit, procs: dict,
              key: str) -> dict:
    """Run one stage's commands in order (worker thread). Reports progress through emit(kind, payload); the result:
    {"ok", "exit_code", "reason", "retry", "notes"}."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + plan.timeout_s
    notes = []
    with open(log_path, "a", encoding="utf-8", errors="replace") as log:
        log.write(f"=== {now()} stage {plan.stage}, timeout {plan.timeout_s // 60} min\n")
        for c in plan.cmds:
            if c.key in done_keys:
                log.write(f"--- {c.key}: done in an earlier attempt, not run again\n")
                continue
            if c.when:
                why = c.when()
                if why:
                    log.write(f"--- {c.key}: skipped: {why}\n")
                    if why not in notes:
                        notes.append(why)
                    continue
            log.write(f"--- {now()} {c.key}: {subprocess.list2cmdline(c.argv)}\n")
            log.flush()
            env = dict(os.environ, **(c.env or {}))
            kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else \
                {"start_new_session": True}
            start_at = log.tell()
            try:
                p = subprocess.Popen(c.argv, cwd=c.cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT, **kw)
            except OSError as e:
                log.write(f"--- cannot start: {e}\n")
                return {"ok": False, "exit_code": None, "reason": f"{c.label}: cannot start ({e})", "retry": False,
                        "notes": notes}
            procs[key] = p
            timed_out = False
            while True:
                try:
                    p.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if stop.is_set():
                    kill_tree(p)
                    break
                if time.time() > deadline:
                    timed_out = True
                    kill_tree(p)
                    break
            procs.pop(key, None)
            code = p.returncode
            log.flush()
            if stop.is_set():
                log.write(f"--- {now()} {c.key}: stopped (runner interrupted)\n")
                return {"ok": False, "exit_code": code, "reason": "interrupted", "retry": False, "notes": notes,
                        "interrupted": True}
            if timed_out:
                log.write(f"--- {now()} {c.key}: TIMEOUT after {plan.timeout_s // 60} min: stopped\n")
                return {"ok": False, "exit_code": code, "retry": False, "notes": notes,
                        "reason": f"timeout: {c.label} still running after the stage's {plan.timeout_s // 60} min"}
            if code != 0:
                tail = _fail_line(log_path, start_at)
                log.write(f"--- {now()} {c.key}: exit code {code}\n")
                return {"ok": False, "exit_code": code, "retry": code not in c.no_retry_codes, "notes": notes,
                        "reason": f"{c.label}: exit code {code}" + (f": {tail}" if tail else "")}
            log.write(f"--- {now()} {c.key}: ok\n")
            emit("cmd_done", c.key)
    return {"ok": True, "exit_code": 0, "reason": "", "retry": False, "notes": notes}


def _fail_line(log_path: Path, start_at: int) -> str:
    """The command's last line saying why (a FAIL / WebShip: / error line), else its last line, for the report."""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            f.seek(start_at)
            lines = [l.strip() for l in f.read().splitlines() if l.strip()]
    except OSError:
        return ""
    for l in reversed(lines):
        if " FAIL" in l or l.startswith(("WebShip", "FAILED", "Error", "error")):
            return l[:300]
    return lines[-1][:300] if lines else ""


class Runner:
    def __init__(self, spec: dict, settings: dict, *, ctx: stagemod.Context | None = None, builder=None,
                 from_stage: str | None = None, only: str | None = None, dry_run: bool = False,
                 collect: bool = False, tick: float = 0.2, max_tries: int = MAX_TRIES):
        if from_stage and only:
            raise ValueError("--from and --only together: pick one")
        for s in (from_stage, only):
            if s and s not in STAGES:
                raise ValueError(f"unknown stage {s!r} (stages: {', '.join(STAGES)})")
        self.spec, self.settings = spec, settings
        self.batch = spec["batch"]
        self.jobs_root = Path(settings["data_root"]) / "jobs"
        self.batch_dir = self.jobs_root / self.batch
        self.slots_dir = self.jobs_root / ".slots" / socket.gethostname()
        self.ctx = ctx or stagemod.default_context(settings, self.batch_dir)
        self.builder = builder or stagemod.build
        self.from_stage, self.only, self.dry_run, self.collect = from_stage, only, dry_run, collect
        self.tick, self.max_tries = tick, max_tries
        self.caps = {"twinmotion": 1, "blender": 1, "editor": int(settings["max_editors"]), "gpu": int(settings["gpus"])}
        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.procs: dict = {}
        self.states: list[ProjectState] = []         # every project of the batch (report)
        self.mine: dict[str, ProjectState] = {}      # the ones this runner holds the lock of
        self.locks: dict[str, ProjectLock] = {}
        self.active: dict = {}                       # name -> {"stage", "thread", "slots"}
        self.tries: dict = {}
        self.blocked: set = set()

    # ------------------------------------------------------------------ helpers
    def folder(self, name: str) -> Path:
        return self.batch_dir / name

    def write_report(self) -> None:
        try:
            report.write(self.batch_dir, self.batch, self.states, self.settings)
        except Exception as e:  # noqa: BLE001 - the report never stops the batch
            say(f"(report not written: {type(e).__name__}: {e})")

    def _acquire(self, plan: stagemod.StagePlan, ps: ProjectState) -> list[Path] | None:
        got: list[Path] = []
        info = {"batch": self.batch, "project": ps.name, "stage": plan.stage}
        if plan.resource:
            for i in range(self.caps[plan.resource]):
                p = self.slots_dir / f"{plan.resource}-{i}.lock"
                if try_lock(p, info):
                    got.append(p)
                    break
            else:
                return None
        if plan.uproject:
            h = hashlib.sha1(os.path.normcase(os.path.abspath(plan.uproject)).encode()).hexdigest()[:16]
            p = self.slots_dir / f"uproject-{h}.lock"
            if not try_lock(p, {**info, "uproject": plan.uproject}):
                for g in got:
                    unlock(g)
                return None
            got.append(p)
        return got

    def _release(self, slots: list[Path]) -> None:
        for p in slots or []:
            unlock(p)

    def _import_precheck(self, ps: ProjectState) -> str | None:
        """tm_intake reuses a project folder that exists: in a batch that would import into somebody's project. The
        batch only writes into a folder it created (or one the job says to reuse)."""
        pdir = self.ctx.projects_root / ps.name
        if not ps.data.get("owns_project") and not ps.data["job"].get("reuse_project"):
            if pdir.exists() and any(pdir.iterdir()):
                return (f"{pdir} exists and was not created by this batch: give the project another name, or set "
                        "\"reuse_project\": true in the job")
            ps.data["owns_project"] = True
        ps.data["project_dir"] = str(pdir)
        ps.save()
        return None

    # ------------------------------------------------------------------ open the projects
    def _open(self) -> None:
        self.batch_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.batch_dir / "spec.json", self.spec)
        ver = versions(self.ctx)
        for job in self.spec["projects"]:
            folder = self.folder(job["name"])
            lock = ProjectLock(folder)
            if not lock.acquire():
                h = lock.holder() or {}
                say(f"{job['name']}: another runner has it (pid {h.get('pid')} on {h.get('host')}, since "
                    f"{h.get('since')}): left alone")
                try:
                    self.states.append(ProjectState(folder))
                except FileNotFoundError:
                    pass
                continue
            ps = ProjectState(folder, job, self.batch)
            back = ps.recover()
            if back:
                say(f"{ps.name}: {', '.join(back)} was running when its runner stopped: back to pending")
            if self.from_stage:
                ps.reset(STAGES[STAGES.index(self.from_stage):])
            if self.only:
                ps.reset([self.only])
            ps.data["versions"] = ver
            ps.save()
            self.states.append(ps)
            self.mine[ps.name] = ps
            self.locks[ps.name] = lock

    # ------------------------------------------------------------------ scheduling
    def _start_ready(self) -> bool:
        """Start every stage that can start now (projects in job order: the first project gets a free slot first, so
        projects flow through the stages instead of all waiting at the same one). True when anything changed."""
        changed = False
        for ps in self.mine.values():
            if ps.name in self.active or ps.name in self.blocked or self.stop.is_set():
                continue
            while True:
                s = ps.next_stage(self.only)
                if s is None:
                    break
                plan = self.builder(s, self.ctx, ps)
                if plan.skip:
                    ps.skip(s, plan.skip)
                    changed = True
                    continue
                slots = self._acquire(plan, ps)
                if slots is None:
                    break                                    # wait for a slot
                why = None
                if s == "import":
                    why = self._import_precheck(ps)
                    if why:
                        self._release(slots)
                        ps.set(s, "failed", reason=why, end=now(), exit_code=None)
                        self.blocked.add(ps.name)
                        say(f"{ps.name}: import FAILED: {why}")
                        changed = True
                        break
                skip = plan.skip_at_run() if plan.skip_at_run else None
                if skip:
                    self._release(slots)
                    ps.skip(s, skip)
                    changed = True
                    continue
                self._launch(ps, s, plan, slots)
                changed = True
                break
        return changed

    def _launch(self, ps: ProjectState, s: str, plan: stagemod.StagePlan, slots: list[Path]) -> None:
        n = ps.stage(s)["attempts"] + 1
        log = ps.log_dir() / f"{s}-{n}.log"
        done = list(ps.stage(s).get("done_cmds") or [])
        ps.start(s, str(log))
        ps.stage(s)["done_cmds"] = done
        ps.save()
        self.tries[(ps.name, s)] = self.tries.get((ps.name, s), 0) + 1
        say(f"{now()} {ps.name}: {s} started (try {self.tries[(ps.name, s)]}, slot {plan.resource or '-'}, "
            f"timeout {plan.timeout_s // 60} min)")
        name = ps.name

        def emit(kind, payload):
            self.q.put((kind, name, s, payload))

        def work():
            try:
                res = run_stage(plan, log, done, self.stop, emit, self.procs, name)
            except Exception as e:  # noqa: BLE001 - a runner bug fails the stage, not the batch
                res = {"ok": False, "exit_code": None, "reason": f"runner error: {type(e).__name__}: {e}",
                       "retry": False, "notes": []}
            self.q.put(("end", name, s, res))

        t = threading.Thread(target=work, name=f"{name}-{s}", daemon=True)
        self.active[name] = {"stage": s, "thread": t, "slots": slots}
        t.start()
        self.write_report()

    def _handle(self, ev) -> None:
        kind, name, s, payload = ev
        ps = self.mine[name]
        if kind == "cmd_done":
            ps.stage(s).setdefault("done_cmds", []).append(payload)
            ps.save()
            return
        a = self.active.pop(name, None)
        if a:
            self._release(a["slots"])
        if payload.get("interrupted"):
            return                                           # _interrupt puts the stage back to pending
        res = payload
        notes = res.get("notes") or []
        if res["ok"]:
            self._after_success(ps, s, notes)
            ps.finish(s, True, 0, notes=notes)
            say(f"{now()} {name}: {s} done" + (f" ({'; '.join(notes)})" if notes else ""))
            if ps.finished():
                say(f"{now()} {name}: all stages finished")
                if self.collect:
                    self._collect(ps)
        else:
            reason = res["reason"]
            if s == "export":
                reason = (read_json(stagemod.export_dir(ps) / "result.json", {}) or {}).get("reason") or reason
            if res.get("retry") and self.tries.get((name, s), 0) < self.max_tries:
                ps.set(s, "pending", reason=f"retrying after: {reason}", end=now(), exit_code=res.get("exit_code"))
                say(f"{now()} {name}: {s} failed ({reason}): one more try")
            else:
                ps.finish(s, False, res.get("exit_code"), reason=reason, notes=notes)
                self.blocked.add(name)
                say(f"{now()} {name}: {s} FAILED: {reason}")
        self.write_report()

    def _after_success(self, ps: ProjectState, s: str, notes: list) -> None:
        if s == "export":
            r = read_json(stagemod.export_dir(ps) / "result.json", {}) or {}
            ps.data["udatasmith"] = r.get("udatasmith")
            ps.data["usd"] = r.get("usd")                      # a .blend job: what blender_intake.py --export-only wrote
            ps.data["export"] = {k: r.get(k) for k in ("assisted", "seconds", "reason")}
            if r.get("assisted"):
                notes.append("exported in assisted mode")
        elif s == "import":
            pdir = Path(ps.data.get("project_dir") or self.ctx.projects_root / ps.name)
            ps.data["project_dir"] = str(pdir)
            ps.data["scene"] = helpers.import_stats(pdir, ps.name)
            if ps.data["scene"].get("triangles"):
                notes.append(f"{ps.data['scene']['triangles']:,} triangles placed")
        elif s == "prepare":
            # The profile decides the lighting (every profile bakes; exterior_mode dynamic does not). A guess the job did not confirm is
            # said loudly: the first end-to-end batch (Serre, 2026-12-12) was guessed "exterior" and silently not baked.
            pdir = Path(ps.data.get("project_dir") or self.ctx.projects_root / ps.name)
            intake = read_json(pdir / "WebShip" / "intake.json", {}) or {}
            ps.data["profile"] = {"profile": intake.get("profile"), "source": intake.get("profile_source")}
            kind = ((intake.get("steps") or {}).get("lighting_setup") or {}).get("kind")
            if not ps.data["job"].get("profile") and str(intake.get("profile_source") or "").startswith("auto"):
                notes.append(f"CHECK: profile guessed as '{intake.get('profile')}' (set \"profile\" in the job to choose)"
                             + (": dynamic lighting, nothing will be baked" if kind == "exterior-dynamic" else ""))
        ps.save()

    def _collect(self, ps: ProjectState) -> None:
        dest = machine.data_dir("out", self.settings) / ps.name
        try:
            got = helpers.collect(ps.data.get("project_dir") or "", ps.name, dest)
            ps.data["collected"] = {"dest": str(dest), "at": now(), **got}
            say(f"{ps.name}: results copied to {dest}")
        except Exception as e:  # noqa: BLE001 - the results stay in the project; the report says so
            ps.data["collected"] = {"dest": str(dest), "error": f"{type(e).__name__}: {e}"}
            say(f"{ps.name}: copying the results to {dest} failed: {e}")
        ps.save()

    def _interrupt(self) -> None:
        say("\nStopping: the running stages are stopped and go back to pending (re-run to resume).")
        self.stop.set()
        for p in list(self.procs.values()):
            kill_tree(p)
        for name, a in list(self.active.items()):
            a["thread"].join(timeout=60)
            ps = self.mine[name]
            ps.set(a["stage"], "pending", reason="interrupted (runner stopped): resumes here", end=now())
            self._release(a["slots"])
        self.active.clear()

    def _loop(self) -> None:
        while True:
            changed = self._start_ready()
            if not self.active and not changed:
                break
            try:
                ev = self.q.get(timeout=self.tick)
            except queue.Empty:
                continue
            self._handle(ev)
            while True:
                try:
                    self._handle(self.q.get_nowait())
                except queue.Empty:
                    break

    # ------------------------------------------------------------------ entry points
    def dry(self) -> int:
        """Print what would run; write nothing."""
        say(f"DRY RUN batch {self.batch}: {len(self.spec['projects'])} project(s), folder {self.batch_dir}")
        say(f"slots: twinmotion 1, blender 1, editor {self.caps['editor']}, gpu {self.caps['gpu']}; projects in "
            f"{self.ctx.projects_root}")
        for job in self.spec["projects"]:
            folder = self.folder(job["name"])
            ps = ProjectState(folder, job, self.batch)                 # read-only: nothing saved
            if self.from_stage:
                first = self.from_stage
            elif self.only:
                first = self.only
            else:
                first = ps.next_stage()
            say("")
            say(f"{job['name']}  ({job['tm']})  -> starts at: {first or 'nothing (all done)'}"
                + (" [only]" if self.only else ""))
            for s in STAGES:
                if self.only and s != self.only:
                    continue
                st = ps.status(s)
                lines = stagemod.describe(self.builder(s, self.ctx, ps))
                if st != "pending":
                    lines[0] += f"   (now: {st})"
                for l in lines:
                    say(l)
        return 0

    def run(self) -> int:
        if self.dry_run:
            return self.dry()
        self._open()
        self.write_report()
        rc = None
        old = {}
        for sig in ("SIGTERM", "SIGBREAK"):                          # taskkill without /F, a closed console
            if hasattr(signal, sig) and threading.current_thread() is threading.main_thread():
                old[sig] = signal.signal(getattr(signal, sig), _raise_interrupt)
        try:
            self._loop()
        except KeyboardInterrupt:
            self._interrupt()
            rc = 130
        finally:
            for sig, h in old.items():
                signal.signal(getattr(signal, sig), h)
            for lock in self.locks.values():
                lock.release()
            self.write_report()
        rep = report.build(self.batch, self.states, self.settings)
        say("")
        for r in rep["projects"]:
            failed = next((s for s in STAGES if r["stages"][s]["status"] == "failed"), None)
            say(f"  {r['name']:<20} {r['status']:<8} " + (f"{failed}: {r['stages'][failed]['reason']}" if failed else ""))
        say(f"Report: {self.batch_dir / 'report.html'}")
        if rc is not None:
            return rc
        if self.only:                                    # --only: did that stage finish everywhere
            ok = len(self.mine) == len(self.spec["projects"]) and all(
                ps.status(self.only) in FINISHED for ps in self.mine.values())
            return 0 if ok else 1
        return report.exit_code(rep)


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


# ------------------------------------------------------------------------------------------------ status
def batch_folder(arg: str, settings: dict) -> Path:
    p = Path(arg)
    if p.is_dir():
        return p
    return Path(settings["data_root"]) / "jobs" / arg


def status(arg: str, settings: dict) -> int:
    d = batch_folder(arg, settings)
    if not d.is_dir():
        say(f"no batch folder {d}")
        return 2
    states = []
    for sub in sorted(d.iterdir()):
        if (sub / "state.json").is_file():
            states.append(ProjectState(sub))
    if not states:
        say(f"no projects in {d}")
        return 2
    say(f"Batch {d.name} ({d})")
    say(f"{'project':<20} " + " ".join(f"{s:<8}" for s in STAGES))
    for ps in states:
        lock = ProjectLock(ps.folder).holder()
        live = lock and not lock_is_stale(lock)
        cells = []
        for s in STAGES:
            st = ps.status(s)
            if st == "running" and not live:
                st = "stale"                             # its runner is gone: the next run resumes it
            cells.append(f"{st:<8}")
        say(f"{ps.name:<20} " + " ".join(cells))
        bad = ps.failed_stage()
        if bad:
            say(f"{'':<20} {bad}: {ps.stage(bad)['reason']}  (log: {ps.stage(bad)['log']})")
    rep = d / "report.html"
    if rep.is_file():
        say(f"Report: {rep}")
    return 0 if all(ps.finished() for ps in states) else 1


# ------------------------------------------------------------------------------------------------ watch
def _signature(p: Path) -> tuple:
    if p.is_file():
        st = p.stat()
        return (st.st_size, int(st.st_mtime))
    count, size, newest = 0, 0, 0
    for root, _d, names in os.walk(p):
        for n in names:
            try:
                st = os.stat(os.path.join(root, n))
            except OSError:
                continue
            count, size, newest = count + 1, size + st.st_size, max(newest, int(st.st_mtime))
    return (count, size, newest)


def inbox_items(inbox: Path) -> list[tuple[Path, list[Path], Path]]:
    """What was dropped: (the file to run, everything to move with it, the item's signature root list).
    A top-level .tm / .udatasmith (a .udatasmith takes its <stem>_Assets folder along) / .blend / .usd / .usdc (a USD
    file stands alone: its textures are next to it, so give a folder for those), or a folder holding one
    .udatasmith (a whole export folder: its Content/ goes with it, tm_intake copies Content/Twinmotion)."""
    out = []
    for p in sorted(inbox.iterdir()):
        if p.name.startswith(".") or p.name.lower() == "defaults.json":
            continue
        if p.is_file() and p.suffix.lower() == ".tm":
            out.append((p, [p], p))
        elif p.is_file() and p.suffix.lower() in (".blend", ".usd", ".usdc", ".usda", ".usdz"):
            out.append((p, [p], p))
        elif p.is_file() and p.suffix.lower() == ".udatasmith":
            group = [p] + [q for q in (p.with_name(p.stem + "_Assets"),) if q.is_dir()]
            out.append((p, group, p))
        elif p.is_dir():
            found = list(p.glob("*.udatasmith")) + list(p.glob("*.tm"))
            if len(found) == 1:
                out.append((found[0], [p], p))
    return out


def _unique_name(base: str, taken: set) -> str:
    name, n = base, 2
    while name.lower() in taken:
        suffix = f"_{n}"
        name = base[:20 - len(suffix)] + suffix
        n += 1
    return name


def watch(settings: dict, poll: float = 10, settle: float = 30, once: bool = False, spawn: bool = True,
          extra_args: list[str] | None = None, machine_file: str | None = None) -> list[Path]:
    """Poll <data_root>/inbox; each item unchanged for `settle` seconds is moved to jobs/<auto batch>/<name>/input/ and
    run by a runner of its own (results to <data_root>/out/<name>/). Returns the batch files made (tests: once=True)."""
    inbox = machine.data_dir("inbox", settings)
    jobs = machine.data_dir("jobs", settings)
    inbox.mkdir(parents=True, exist_ok=True)
    say(f"Watching {inbox} (an item runs once unchanged for {settle:.0f} s; Ctrl+C to stop)")
    seen: dict = {}
    made = []
    while True:
        stable = []
        for target, group, root in inbox_items(inbox):
            sig = _signature(root)
            prev = seen.get(root)
            if not prev or prev[0] != sig:
                seen[root] = (sig, time.time())
            elif time.time() - prev[1] >= settle:
                stable.append((target, group, root))
        if stable:
            made.append(_make_batch(stable, inbox, jobs, settings, spawn, extra_args, machine_file))
            for _t, _g, root in stable:
                seen.pop(root, None)
            if once:
                return made
        time.sleep(poll)


def _make_batch(items, inbox: Path, jobs: Path, settings: dict, spawn: bool, extra_args,
                machine_file: str | None = None) -> Path:
    batch = time.strftime("inbox-%Y%m%d-%H%M%S")
    bdir = jobs / batch
    taken = {p.name.lower() for p in Path(settings["projects_root"]).glob("*")} if Path(
        settings["projects_root"]).is_dir() else set()
    projects = []
    for target, group, root in items:
        name = _unique_name(jobspec.name_from_path(str(target)), taken)
        taken.add(name.lower())
        dest = bdir / name / "input"
        dest.mkdir(parents=True, exist_ok=True)
        moved = dest / target.relative_to(root.parent) if root.is_dir() else dest / target.name
        for g in group:
            shutil.move(str(g), str(dest / g.name))
        projects.append({"tm": str(moved), "name": name})
        say(f"{now()} inbox: {root.name} -> batch {batch}, project {name}")
    defaults = read_json(inbox / "defaults.json", {}) or {}
    spec_file = bdir / "batch.json"
    atomic_write_json(spec_file, {"batch": batch, "defaults": defaults, "projects": projects})
    if spawn:
        argv = [sys.executable, "-B", str(Path(__file__).resolve()),
                *(["--machine", machine_file] if machine_file else []), "run", str(spec_file), "--collect",
                *(extra_args or [])]
        log = open(bdir / "runner.log", "a", encoding="utf-8")       # noqa: SIM115 - kept open by the child
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {}
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **kw)
        say(f"{now()} batch {batch} started (log {bdir / 'runner.log'}, report {bdir / 'report.html'})")
    return spec_file


# ------------------------------------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--machine", help="another machine.json (default: %%ProgramData%%\\WebShip\\machine.json)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run (or resume) a batch")
    r.add_argument("job", help="batch.json or batch.csv")
    r.add_argument("--defaults", help="a defaults block in a file (a CSV has none of its own)")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--from", dest="from_stage", choices=STAGES, help="run again from this stage on")
    g.add_argument("--only", choices=STAGES, help="run this stage only (again)")
    r.add_argument("--dry-run", action="store_true", help="print the commands, change nothing")
    r.add_argument("--collect", action="store_true", help="copy finished results to <data_root>/out/<name>/")
    s = sub.add_parser("status", help="where a batch's projects are")
    s.add_argument("batch", help="batch name (folder under <data_root>/jobs) or the batch folder")
    w = sub.add_parser("watch", help="run what is dropped in <data_root>/inbox")
    w.add_argument("--poll", type=float, default=10)
    w.add_argument("--settle", type=float, default=30)
    w.add_argument("--once", action="store_true", help="stop after the first batch (tests)")
    a = ap.parse_args(argv)
    try:
        settings = machine.load(a.machine)
    except (OSError, ValueError) as e:
        say(f"WebShip batch: machine.json: {e}")
        return 2
    if a.cmd == "status":
        return status(a.batch, settings)
    if a.cmd == "watch":
        try:
            watch(settings, a.poll, a.settle, a.once, machine_file=a.machine)
        except KeyboardInterrupt:
            say("watch stopped")
        return 0
    try:
        spec = jobspec.load(a.job, a.defaults, check_files=True)
    except jobspec.JobSpecError as e:
        say(f"WebShip batch: {e}")
        return 2
    try:
        runner = Runner(spec, settings, from_stage=a.from_stage, only=a.only, dry_run=a.dry_run, collect=a.collect)
    except ValueError as e:
        say(f"WebShip batch: {e}")
        return 2
    return runner.run()


if __name__ == "__main__":
    sys.exit(main())
