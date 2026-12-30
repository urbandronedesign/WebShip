"""Tools/batch: job spec, state machine, scheduler, report, export driver bridge, drop folder. No Unreal, no Twinmotion:
the stages run small python -c processes from an injected command builder. About 30 s.
Run: python Tests/test_batch.py   (the engine Python)
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Tools" / "batch"))
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

import helpers  # noqa: E402
import jobspec  # noqa: E402
import report  # noqa: E402
import runner  # noqa: E402
import stages as stagemod  # noqa: E402
import state  # noqa: E402
from webship import machine  # noqa: E402

FAILS = []
PY = sys.executable


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def spec_error(raw, **kw):
    try:
        jobspec.normalise(raw, source="t.json", check_files=False, **kw)
    except jobspec.JobSpecError as e:
        return str(e)
    return None


def settings_for(tmp: Path, editors=2, gpus=1) -> dict:
    s = dict(machine.DEFAULTS)
    s.update(data_root=str(tmp / "data"), projects_root=str(tmp / "projects"), max_editors=editors, gpus=gpus)
    return s


# ------------------------------------------------------------------------------------------------ fake stages
FAKE = r"""
import json, os, sys, time
f, n, s, r, t, mode = sys.argv[1:7]
# one file per process: Windows loses lines when several processes append to the same file
mine = os.path.join(f, f"{os.getpid()}-{time.time_ns()}.jsonl")
def ev(k):
    with open(mine, "a") as h:
        h.write(json.dumps([k, n, s, r, time.time(), os.getpid()]) + "\n")
ev("start")
time.sleep(float(t))
ev("end")
if mode == "fail":
    sys.exit(1)
if mode == "fail_once":
    marker = f + "." + n + "." + s + ".failed"
    if not os.path.exists(marker):
        open(marker, "w").close()
        print("WEBSHIP_FAKE FAIL first try")
        sys.exit(1)
sys.exit(0)
"""


def make_builder(events: Path, behaviour: dict | None = None, secs: float = 0.3, timeouts: dict | None = None,
                 multi: dict | None = None):
    """The real stage -> slot mapping, fake commands. behaviour[(name, stage)] = mode (ok, fail, fail_once,
    sleep:<s>); multi[(name, stage)] = [modes] runs several commands in the stage (resume inside a stage)."""
    behaviour, timeouts, multi = behaviour or {}, timeouts or {}, multi or {}
    events.mkdir(exist_ok=True)

    def build(stage, ctx, ps):
        job = ps.data["job"]
        res = stagemod.RESOURCE[stage]
        plan = stagemod.StagePlan(stage, resource=res, timeout_s=timeouts.get((ps.name, stage), 60),
                                  uproject=str(ctx.projects_root / ps.name / f"{ps.name}.uproject")
                                  if stage in stagemod.EDITOR_STAGES else None)
        if stage == "export" and job["source"] == "udatasmith":
            plan.skip = "the job gives a .udatasmith"
            return plan
        if stage == "publish":
            plan.skip = "off (D8)"
            return plan
        modes = multi.get((ps.name, stage)) or [behaviour.get((ps.name, stage), "ok")]
        for i, mode in enumerate(modes):
            t = secs
            if mode.startswith("sleep:"):
                t, mode = float(mode.split(":")[1]), "ok"
            plan.cmds.append(stagemod.Cmd(f"c{i}", f"fake {stage} {i}",
                                          [PY, "-c", FAKE, str(events), ps.name, f"{stage}#{i}", str(res), str(t), mode]))
        return plan
    return build


def read_events(events: Path) -> list:
    """Every process's events, in time order. A last line still being written (no newline yet) is left out."""
    evs = [json.loads(l) for f in events.glob("*.jsonl") for l in f.read_text().splitlines(True) if l.endswith("\n")]
    return sorted(evs, key=lambda e: e[4])


def clear_events(events: Path) -> None:
    for f in events.glob("*.jsonl"):
        f.unlink()


def wait_for(cond, secs: float = 20):
    """The first true value of cond(), or its last value after secs."""
    end = time.time() + secs
    while not (v := cond()) and time.time() < end:
        time.sleep(0.05)
    return v


def max_overlap(evs, key) -> int:
    """Most intervals open at once among the events whose key(ev) is true."""
    pts = sorted(((e[4], 1 if e[0] == "start" else -1) for e in evs if key(e)), key=lambda x: (x[0], x[1]))
    cur = best = 0
    for _t, d in pts:
        cur += d
        best = max(best, cur)
    return best


def run_quiet(r: runner.Runner) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = r.run()
    return rc, buf.getvalue()


def make_spec(tmp: Path, names, kind=".tm", extra=None) -> dict:
    src = tmp / "src"
    src.mkdir(exist_ok=True)
    projects = []
    for n in names:
        f = src / f"{n}{kind}"
        f.write_text("x")
        projects.append({"tm": str(f), "name": n, **((extra or {}).get(n, {}))})
    return jobspec.normalise({"batch": "B1", "projects": projects}, source="b1.json")


def ctx_for(settings, spec) -> stagemod.Context:
    return stagemod.Context(settings=settings, webship_root=ROOT,
                            batch_dir=Path(settings["data_root"]) / "jobs" / spec["batch"], python=PY)


# ------------------------------------------------------------------------------------------------ tests
def test_jobspec(tmp: Path):
    ok = jobspec.normalise({"defaults": {"quality": "Medium", "intake": {"lighting": {"preset": "day", "bake": "fast"}}},
                            "projects": [{"tm": "D:/a/Serre.tm"},
                                         {"tm": "D:/b/Loft Big.udatasmith", "name": "Loft",
                                          "intake": {"lighting": {"preset": "golden_hour"}}}]},
                           source="w50.json", check_files=False)
    p1, p2 = ok["projects"]
    check("spec: batch name from the file", ok["batch"] == "w50")
    check("spec: name from the .tm", p1["name"] == "Serre" and p1["source"] == "tm")
    check("spec: .udatasmith source", p2["source"] == "udatasmith")
    check("spec: defaults applied", p1["quality"] == "Medium" and p1["outputs"] == ["web", "quest_app"]
          and p1["publish"] is False)
    check("spec: intake deep-merged", p2["intake"]["lighting"] == {"preset": "golden_hour", "bake": "fast"},
          str(p2["intake"]))
    check("spec: name from an awkward file name", jobspec.name_from_path("D:/x/12 Big-House (v2).tm") == "TM_12_Big_House__v2"[:20])
    e = spec_error({"projects": [{"tm": "a.tm", "name": "Serre"}, {"tm": "b.tm", "name": "serre"}]})
    check("spec: duplicate names refused (case-insensitive), row named", e and "project 2" in e and "already used" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "name": "1bad"}]})
    check("spec: bad name refused", e and "project 1" in e and "name" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "name": "ThisNameIsWayTooLong21"}]})
    check("spec: name > 20 refused", e and "20 characters" in e, e)
    e = spec_error({"projects": [{"tm": "a.fbx"}]})
    check("spec: neither .tm nor .udatasmith", e and ".udatasmith" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "qualty": "High"}]})
    check("spec: unknown key named with its row", e and "project 1" in e and "qualty" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "quality": "Ultra"}]})
    check("spec: bad quality", e and "Production" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "profile": "castle"}]})
    check("spec: unknown profile lists the known ones", e and "interior" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "outputs": ["web", "apk"]}]})
    check("spec: bad outputs", e and "outputs" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "intake": "x"}]})
    check("spec: intake must be an object", e and "intake" in e, e)
    e = spec_error({"projects": [{"tm": "a.tm", "timeout_min": {"bakes": 10}}]})
    check("spec: timeout of an unknown stage", e and "bakes" in e, e)
    e = spec_error({"defaults": {"tm": "a.tm"}, "projects": [{"tm": "a.tm"}]})
    check("spec: tm in defaults explained", e and "belong to a project" in e, e)
    e = spec_error({"projects": []})
    check("spec: empty projects", e and "non-empty" in e, e)
    try:
        jobspec.normalise({"projects": [{"tm": str(tmp / "missing.tm")}]}, source="t.json")
        e = None
    except jobspec.JobSpecError as x:
        e = str(x)
    check("spec: missing file named", e and "file not found" in e, e)
    csvf = tmp / "jobs.csv"
    (tmp / "A.tm").write_text("x")
    (tmp / "B.udatasmith").write_text("x")
    csvf.write_text(f"tm,name,profile,quality,outputs\n{tmp / 'A.tm'},Alpha,interior,High,web\n"
                    f"{tmp / 'B.udatasmith'},,,,web;quest_app\n", encoding="utf-8")
    d = tmp / "defaults.json"
    d.write_text(json.dumps({"quality": "Preview"}))
    c = jobspec.load(csvf, d)
    a, b = c["projects"]
    check("csv: columns read", a["name"] == "Alpha" and a["profile"] == "interior" and a["quality"] == "High"
          and a["outputs"] == ["web"], str(a))
    check("csv: empty cells take the defaults file", b["name"] == "B" and b["quality"] == "Preview"
          and b["outputs"] == ["web", "quest_app"], str(b))
    csvf.write_text("tm,colour\nx.tm,red\n", encoding="utf-8")
    try:
        jobspec.load(csvf)
        e = None
    except jobspec.JobSpecError as x:
        e = str(x)
    check("csv: unknown column", e and "columns are" in e, e)


def test_state(tmp: Path):
    job = {"name": "Serre", "tm": "x.tm", "source": "tm"}
    folder = tmp / "jobs" / "B" / "Serre"
    ps = state.ProjectState(folder, job, "B")
    ps.save()
    check("state: new = all pending, resume at export", ps.next_stage() == "export"
          and all(ps.status(s) == "pending" for s in state.STAGES))
    ps.start("export", "log1")
    ps.finish("export", True, 0)
    ps.skip("import", "test")
    check("state: resume after done + skipped", ps.next_stage() == "prepare")
    ps.start("prepare", "l")
    ps.stage("prepare")["done_cmds"] = ["plan"]
    ps.finish("prepare", False, 1, reason="boom")
    again = state.ProjectState(folder)
    check("state: persisted (failed stage is the resume point)", again.next_stage() == "prepare"
          and again.stage("prepare")["reason"] == "boom" and again.stage("prepare")["attempts"] == 1)
    check("state: atomic write leaves no temp file", not list(folder.glob(".*.tmp")))
    again.reset(["prepare"])
    check("state: reset clears done_cmds, keeps attempts", "done_cmds" not in again.stage("prepare")
          and again.stage("prepare")["attempts"] == 1 and again.status("prepare") == "pending")
    check("state: next_stage(only)", again.next_stage("export") is None and again.next_stage("bake") == "bake")
    # stale lock: a pid that has exited
    p = subprocess.Popen([PY, "-c", "pass"])
    p.wait()
    lock = folder / state.LOCK_FILE
    lock.write_text(json.dumps({"pid": p.pid, "start": 1, "host": __import__("socket").gethostname()}))
    again.start("bake", "l")
    pl = state.ProjectLock(folder)
    check("state: stale lock (dead pid) taken over", pl.acquire())
    back = state.ProjectState(folder).recover()
    check("state: running -> pending after a stale lock", back == ["bake"]
          and state.ProjectState(folder).status("bake") == "pending")
    pl.release()
    check("state: lock released", not lock.exists())
    live = subprocess.Popen([PY, "-c", "import time; time.sleep(20)"])
    try:
        lock.write_text(json.dumps({"pid": live.pid, "start": state.process_start(live.pid),
                                    "host": __import__("socket").gethostname()}))
        check("state: live lock refused", not state.ProjectLock(folder).acquire())
        lock.write_text(json.dumps({"pid": live.pid, "start": 12345, "host": __import__("socket").gethostname()}))
        check("state: reused pid (other start time) = stale", state.ProjectLock(folder).acquire())
    finally:
        live.kill()
        live.wait()
    check("state: own pid is alive", state.pid_alive(os.getpid(), state.process_start(os.getpid())))


def test_scheduler(tmp: Path):
    settings = settings_for(tmp, editors=2, gpus=1)
    names = ["P1", "P2", "P3", "P4"]
    spec = make_spec(tmp, names)
    events = tmp / "events"
    r = runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=make_builder(events, secs=0.4), tick=0.05)
    t0 = time.time()
    rc, out = run_quiet(r)
    evs = read_events(events)
    check("sched: all done, exit 0", rc == 0, out[-400:])
    check("sched: every stage ran once", len([e for e in evs if e[0] == "start"]) == 4 * 6, str(len(evs)))
    check("sched: export serial (Twinmotion)", max_overlap(evs, lambda e: e[3] == "twinmotion") == 1)
    ed = max_overlap(evs, lambda e: e[3] == "editor")
    check("sched: editors <= max_editors and in parallel", ed == 2, f"max {ed}")
    check("sched: bake <= gpus", max_overlap(evs, lambda e: e[3] == "gpu") == 1)
    per = max(max_overlap(evs, lambda e, n=n: e[1] == n) for n in names)
    check("sched: one stage per project at a time", per == 1, f"max {per}")
    order_ok = True
    for n in names:
        seq = [e[2].split("#")[0] for e in evs if e[0] == "start" and e[1] == n]
        order_ok &= seq == ["export", "import", "prepare", "bake", "web", "app"]
    check("sched: stages in order per project", order_ok)
    check("sched: pipelined (faster than serial)", time.time() - t0 < 4 * 6 * 0.4 + 2, f"{time.time() - t0:.1f} s")
    st = state.ProjectState(Path(settings["data_root"]) / "jobs" / "B1" / "P1")
    check("sched: publish skipped (D8) and logs recorded", st.status("publish") == "skipped"
          and Path(st.stage("bake")["log"]).is_file())
    rep = json.loads((Path(settings["data_root"]) / "jobs" / "B1" / "report.json").read_text())
    html = (Path(settings["data_root"]) / "jobs" / "B1" / "report.html").read_text(encoding="utf-8")
    check("report: json all done, one row per project", rep["all_done"] and len(rep["projects"]) == 4)
    check("report: html rows, no external resource", html.count("<tr>") == 5 and "http" not in html.replace(
        'lang="en"', ""), "")
    check("report: slot files released", not list((Path(settings["data_root"]) / "jobs" / ".slots").rglob("*.lock")))


def test_failures(tmp: Path):
    settings = settings_for(tmp, editors=2, gpus=1)
    names = ["Good", "Bad", "Flaky", "Slow"]
    spec = make_spec(tmp, names, kind=".udatasmith")
    events = tmp / "events"
    beh = {("Bad", "prepare"): "fail", ("Flaky", "bake"): "fail_once", ("Slow", "web"): "sleep:5"}
    b = make_builder(events, beh, secs=0.2, timeouts={("Slow", "web"): 1})
    rc, out = run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=b, tick=0.05))
    evs = read_events(events)
    starts = lambda n, s: len([e for e in evs if e[0] == "start" and e[1] == n and e[2].startswith(s)])  # noqa: E731
    jobs = Path(settings["data_root"]) / "jobs" / "B1"
    st = {n: state.ProjectState(jobs / n) for n in names}
    check("fail: exit 1 when a project failed", rc == 1)
    check("fail: export skipped for a .udatasmith job", st["Good"].status("export") == "skipped")
    check("fail: the good project finished", st["Good"].finished())
    check("fail: a failing stage is retried once, then failed", starts("Bad", "prepare") == 2
          and st["Bad"].status("prepare") == "failed" and st["Bad"].stage("prepare")["attempts"] == 2)
    check("fail: failed project stops at its stage", starts("Bad", "bake") == 0 and st["Bad"].status("bake") == "pending")
    check("fail: reason carries the exit code", "exit code 1" in st["Bad"].stage("prepare")["reason"],
          st["Bad"].stage("prepare")["reason"])
    check("fail: one retry rescues a flaky stage", starts("Flaky", "bake") == 2 and st["Flaky"].finished())
    check("fail: timeout -> failed, no retry", starts("Slow", "web") == 1 and st["Slow"].status("web") == "failed"
          and "timeout" in st["Slow"].stage("web")["reason"], st["Slow"].stage("web")["reason"])
    log = Path(st["Slow"].stage("web")["log"]).read_text(encoding="utf-8")
    check("fail: timeout written in the stage log", "TIMEOUT" in log)
    rep = json.loads((jobs / "report.json").read_text())
    check("report: failed rows", not rep["all_done"] and {r["name"]: r["status"] for r in rep["projects"]}
          == {"Good": "done", "Bad": "failed", "Flaky": "done", "Slow": "failed"})

    # resume: fix Bad, run again -> it starts at prepare, nothing before re-runs; Good is not touched
    clear_events(events)
    b2 = make_builder(events, {}, secs=0.1)
    rc, out = run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=b2, tick=0.05))
    evs = read_events(events)
    firsts = {n: next((e[2].split("#")[0] for e in evs if e[0] == "start" and e[1] == n), None) for n in names}
    check("resume: exit 0 once fixed", rc == 0, out[-300:])
    check("resume: each project resumes at its first stage not done",
          firsts == {"Good": None, "Bad": "prepare", "Flaky": None, "Slow": "web"}, str(firsts))
    # --from / --only
    clear_events(events)
    rc, _ = run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=b2, only="bake", tick=0.05))
    evs = read_events(events)
    check("--only bake: only bakes ran", rc == 0 and {e[2].split("#")[0] for e in evs} == {"bake"}
          and len([e for e in evs if e[0] == "start"]) == 4)
    clear_events(events)
    run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=b2, from_stage="web", tick=0.05))
    evs = read_events(events)
    check("--from web: web and app again", {e[2].split("#")[0] for e in evs} == {"web", "app"})


def test_resume_inside_stage(tmp: Path):
    settings = settings_for(tmp)
    spec = make_spec(tmp, ["Multi"], kind=".udatasmith")
    events = tmp / "events"
    b = make_builder(events, multi={("Multi", "prepare"): ["ok", "ok", "fail"]}, secs=0.05)
    run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=b, tick=0.05))
    clear_events(events)
    b2 = make_builder(events, multi={("Multi", "prepare"): ["ok", "ok", "ok"]}, secs=0.05)
    rc, _ = run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=b2, tick=0.05))
    evs = [e[2] for e in read_events(events) if e[0] == "start" and e[2].startswith("prepare")]
    check("resume: inside a stage, only the step that failed and after (as tm-step -From)",
          rc == 0 and evs == ["prepare#2"], str(evs))


def test_import_guard(tmp: Path):
    settings = settings_for(tmp)
    spec = make_spec(tmp, ["Taken", "Free"], kind=".udatasmith", extra={"Free": {}})
    (tmp / "projects" / "Taken").mkdir(parents=True)
    (tmp / "projects" / "Taken" / "Taken.uproject").write_text("{}")
    events = tmp / "events"
    rc, _ = run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec), builder=make_builder(events, secs=0.05),
                                    tick=0.05))
    st = state.ProjectState(Path(settings["data_root"]) / "jobs" / "B1" / "Taken")
    check("import guard: a project folder the batch didn't make is refused",
          st.status("import") == "failed" and "not created by this batch" in st.stage("import")["reason"]
          and not any(e[1] == "Taken" and e[2].startswith("import") for e in read_events(events)))
    check("import guard: the other project went through",
          state.ProjectState(Path(settings["data_root"]) / "jobs" / "B1" / "Free").finished())
    spec2 = make_spec(tmp, ["Taken"], kind=".udatasmith", extra={"Taken": {"reuse_project": True}})
    rc, _ = run_quiet(runner.Runner(spec2, settings, ctx=ctx_for(settings, spec2), builder=make_builder(events, secs=0.05),
                                    tick=0.05))
    check("import guard: reuse_project lets it through", rc == 0)


KILL_SCRIPT = r"""
import sys, json
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import test_batch as tb, runner, jobspec
tmp = Path(sys.argv[2])
settings = json.loads(Path(sys.argv[3]).read_text())
spec = json.loads(Path(sys.argv[4]).read_text())
b = tb.make_builder(tmp / "events", {("K", "import"): "sleep:30"}, secs=0.05)
runner.Runner(spec, settings, ctx=tb.ctx_for(settings, spec), builder=b, tick=0.05).run()
"""


def test_killed_runner(tmp: Path):
    """A runner killed outright (no Ctrl+C handling) mid-stage: the next run sees the dead pid, puts the stage back
    to pending and finishes the project."""
    settings = settings_for(tmp)
    spec = make_spec(tmp, ["K"], kind=".udatasmith")
    (tmp / "settings.json").write_text(json.dumps(settings))
    (tmp / "spec.json").write_text(json.dumps(spec))
    script = tmp / "kill_me.py"
    script.write_text(KILL_SCRIPT)
    p = subprocess.Popen([PY, str(script), str(Path(__file__).parent), str(tmp), str(tmp / "settings.json"),
                          str(tmp / "spec.json")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    folder = Path(settings["data_root"]) / "jobs" / "B1" / "K"
    events = tmp / "events"
    # The state says "running" before the stage's process exists: a kill in between misses that process, which then
    # sleeps on with the stage log open. So wait for the process itself, and after the kill for its end.
    begun = wait_for(lambda: [e for e in read_events(events) if e[0] == "start" and e[2].startswith("import")])
    check("killed: the import was running", bool(begun))
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True) if sys.platform == "win32" \
        else p.kill()
    p.wait()
    check("killed: the stage's process is gone too", wait_for(lambda: not any(state.pid_alive(e[5]) for e in begun)))
    check("killed: left running with a lock", state.ProjectState(folder).status("import") == "running"
          and (folder / state.LOCK_FILE).exists())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rcs = runner.status(str(folder.parent), settings)
    check("status: a dead runner's stage shows as stale", "stale" in buf.getvalue() and rcs == 1, buf.getvalue())
    rc, out = run_quiet(runner.Runner(spec, settings, ctx=ctx_for(settings, spec),
                                      builder=make_builder(events, secs=0.05), tick=0.05))
    st = state.ProjectState(folder)
    check("killed: next run recovers and finishes", rc == 0 and st.finished() and "back to pending" in out, out[:300])
    check("killed: the stale slot files did not block", st.stage("import")["attempts"] == 2)


def test_dry_run(tmp: Path):
    settings = settings_for(tmp)
    spec = make_spec(tmp, ["Serre", "Loft"], extra={"Loft": {"quality": "Medium", "outputs": ["web"]}})
    r = runner.Runner(spec, settings, ctx=ctx_for(settings, spec), dry_run=True)
    rc, out = run_quiet(r)
    check("dry-run: exit 0, nothing written", rc == 0 and not Path(settings["data_root"]).exists())
    check("dry-run: prints the real commands", "tm-step.ps1" in out and "-Step bake -Quality Medium" in out
          and "export-all.ps1" in out and "tm_intake.py" in out and "build.mjs" in out and "helpers.py export" in out,
          out[:500])
    check("dry-run: conditions and skips shown", "prep_stage = edit" in out and "exterior-dynamic" in out
          and "[app] SKIP: quest_app not in outputs" in out and "[publish] SKIP" in out)
    # the stage builders, inspected directly
    ctx = ctx_for(settings, spec)
    ps = state.ProjectState(tmp / "x" / "Serre", spec["projects"][0], "B1")
    plan = stagemod.build("prepare", ctx, ps)
    keys = [c.key for c in plan.cmds]
    check("builder: prepare = intake overrides + tm-step all up to the bake",
          keys == ["intake_overrides", "plan", "optimize", "materials", "impostors", "lighting", "audit", "effects",
                   "start", "vr", "ship"] and plan.resource == "editor", str(keys))
    plan = stagemod.build("bake", ctx, ps)
    check("builder: bake = [testbake, gate,] bake, bakereport on a GPU slot",
          [c.key for c in plan.cmds] == ["testbake", "testbake_gate", "bake", "bakereport"] and plan.resource == "gpu")
    ps.data["scene"] = {"triangles": 10_000_000}
    check("builder: bake timeout from the scene size", stagemod.timeout_s("bake", ps) == 6 * 3600)
    ps.data["job"]["timeout_min"] = {"bake": 30}
    check("builder: job timeout wins", stagemod.timeout_s("bake", ps) == 1800)


def test_export_driver(tmp: Path):
    settings = settings_for(tmp)
    spec = make_spec(tmp, ["Drv"])
    ctx = ctx_for(settings, spec)
    drv = tmp / "fake_driver.py"
    drv.write_text('__version__ = "fake-1"\nimport os\n'
                   'def export(tm_path, out_dir, timeout_s, log):\n'
                   '    p = os.path.join(out_dir, "Drv.udatasmith")\n'
                   '    open(p, "w").write("<DatasmithUnrealScene/>")\n'
                   '    log("fake export of " + tm_path)\n'
                   '    return {"ok": True, "udatasmith": p, "reason": "", "assisted": False}\n')
    os.environ["WEBSHIP_TM_DRIVER"] = str(drv)
    try:
        rc, _ = run_quiet(runner.Runner(spec, settings, ctx=ctx, only="export", tick=0.05))
        st = state.ProjectState(Path(settings["data_root"]) / "jobs" / "B1" / "Drv")
        check("export: the driver's .udatasmith recorded", rc == 0 and st.status("export") == "done"
              and st.data.get("udatasmith", "").endswith("Drv.udatasmith"), str(st.stage("export")))
        check("export: import uses it", st.data["udatasmith"] in stagemod.build("import", ctx, st).cmds[0].argv)
        check("export: driver version read without importing it", helpers.driver_version() == "fake-1")
        os.environ["WEBSHIP_TM_DRIVER"] = str(tmp / "no_driver.py")
        rc, _ = run_quiet(runner.Runner(spec, settings, ctx=ctx, only="export", tick=0.05))
        st = state.ProjectState(Path(settings["data_root"]) / "jobs" / "B1" / "Drv")
        check("export: no driver -> failed, not retried, reason said",
              rc == 1 and st.status("export") == "failed" and "driver not installed" in st.stage("export")["reason"]
              and st.stage("export")["exit_code"] == 3 and st.stage("export")["attempts"] == 2,   # 1 ok run + 1 now
              str(st.stage("export")))
    finally:
        os.environ.pop("WEBSHIP_TM_DRIVER", None)


def test_helpers(tmp: Path):
    proj = tmp / "projects" / "Serre"
    (proj / "WebShip" / "reports").mkdir(parents=True)
    (proj / "WebShip" / "intake.json").write_text(json.dumps({"map": "/Game/Maps/Serre", "lighting": {"preset": "day",
                                                                                                       "bake": "fast"}}))
    keys = helpers.merge_intake(proj, {"profile": "interior", "intake": {"lighting": {"preset": "night"}, "web": {"x": 1}}})
    d = json.loads((proj / "WebShip" / "intake.json").read_text(encoding="utf-8"))
    check("merge-intake: deep merge + profile as the user's choice",
          d["lighting"] == {"preset": "night", "bake": "fast"} and d["profile"] == "interior"
          and d["profile_source"] == "user" and d["web"] == {"x": 1} and d["map"] == "/Game/Maps/Serre", str(keys))
    check("merge-intake: no BOM", not (proj / "WebShip" / "intake.json").read_bytes().startswith(b"\xef\xbb\xbf"))
    (proj / "Saved" / "Logs").mkdir(parents=True)
    stats = {"meshes": {"/a": {"tris_lod0": 1000, "instances": 3}, "/b": {"tris_lod0": 500, "instances": 0}}}
    (proj / "Saved" / "Logs" / "Serre.log").write_text("x\n[..]LogPython: WEBSHIP_IMPORT stats " + json.dumps(stats) + "\n")
    s = helpers.import_stats(proj, "Serre")
    check("import stats: triangles placed from the log", s.get("triangles") == 3500 and s.get("meshes") == 2, str(s))
    check("bake info: nothing yet = {}", helpers.bake_info(proj) == {})
    d["bake_last"] = {"backend": "gpu", "lightmass_seconds": 600, "result": "ok"}
    (proj / "WebShip" / "intake.json").write_text(json.dumps(d))
    (proj / "WebShip" / "reports" / "gpu_vram.jsonl").write_text(json.dumps({"peak_mb": 9000}) + "\n")
    b = helpers.bake_info(proj)
    check("bake info: backend + VRAM peak", b.get("backend") == "gpu" and b.get("vram_peak_mb") == 9000, str(b))
    site = proj / "Saved" / "WebShip" / "Three-Site"
    site.mkdir(parents=True)
    (site / "index.html").write_text("x" * 2048)
    got = helpers.collect(proj, "Serre", tmp / "out" / "Serre")
    check("collect: site + reports copied", (tmp / "out" / "Serre" / "site" / "index.html").is_file()
          and "reports" in got)


def test_watch(tmp: Path):
    settings = settings_for(tmp)
    inbox = machine.data_dir("inbox", settings)
    inbox.mkdir(parents=True)
    (inbox / "defaults.json").write_text(json.dumps({"quality": "Medium"}))
    (inbox / "Office 3.udatasmith").write_text("x")
    (inbox / "Office 3_Assets").mkdir()
    (inbox / "Office 3_Assets" / "t.png").write_text("x")
    exp = inbox / "Villa"
    (exp / "Content").mkdir(parents=True)
    (exp / "Villa.udatasmith").write_text("x")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        made = runner.watch(settings, poll=0.1, settle=0.3, once=True, spawn=False)
    spec = json.loads(made[0].read_text())
    names = sorted(p["name"] for p in spec["projects"])
    check("watch: stable items become one batch with the inbox defaults", names == ["Office_3", "Villa"]
          and spec["defaults"] == {"quality": "Medium"}, str(spec))
    moved = {p["name"]: Path(p["tm"]) for p in spec["projects"]}
    check("watch: moved to jobs/<batch>/<name>/input (with _Assets / the export folder)",
          moved["Office_3"].is_file() and (moved["Office_3"].parent / "Office 3_Assets" / "t.png").is_file()
          and moved["Villa"].is_file() and (moved["Villa"].parent / "Content").is_dir()
          and not (inbox / "Villa").exists() and (inbox / "defaults.json").exists())
    norm = jobspec.load(made[0])
    check("watch: its batch.json is a valid job", len(norm["projects"]) == 2 and norm["projects"][0]["quality"] == "Medium")


def test_blend_job(tmp: Path):
    """A .blend (or exported USD) job: validated, planned with the right stages and slots. No Blender is run."""
    sys.path.insert(0, str(ROOT / "Tools"))
    import blender_intake as bi
    spec = make_spec(tmp, ["Classroom"], kind=".blend",
                     extra={"Classroom": {"intake": {"lighting": {"drop_blender_lights": ["exterior_fillLight"]}},
                                          "timeout_min": {"export": 90}}})
    job = spec["projects"][0]
    check("blend: source kind and name", job["source"] == "blend" and job["name"] == "Classroom")
    check("blend: intake override kept", job["intake"]["lighting"]["drop_blender_lights"] == ["exterior_fillLight"])
    for kind in (".usdc", ".usd", ".usda", ".usdz"):
        check(f"usd: {kind} accepted as a source", make_spec(tmp, ["Hall"], kind=kind)["projects"][0]["source"] == "usd")
    e = spec_error({"projects": [{"tm": "a.blend", "source_tm": "x.tm"}]})
    check("blend: source_tm is for a .udatasmith job only", e and "source_tm" in e, e)
    settings = settings_for(tmp)
    ctx = ctx_for(settings, spec)
    ps = state.ProjectState(tmp / "x" / "Classroom", job, "B1")
    plan = stagemod.build("export", ctx, ps)
    cmd = plan.cmds[0].argv if plan.cmds else []
    check("blend: export stage runs blender_intake.py --export-only on the 'blender' slot, own timeout",
          plan.resource == "blender" and plan.timeout_s == 90 * 60 and "blender_intake.py" in " ".join(cmd)
          and "--export-only" in cmd and "--result" in cmd and job["tm"] in cmd, str(cmd))
    check("blend: blender slot is capped at 1", runner.Runner(spec, settings, ctx=ctx, dry_run=True).caps["blender"] == 1)
    plan = stagemod.build("import", ctx, ps)
    argv = plan.cmds[0].argv
    check("blend: import stage = blender_intake.py <blend> --usd <export> --name, on an editor slot",
          plan.resource == "editor" and "blender_intake.py" in " ".join(argv) and "tm_intake.py" not in " ".join(argv)
          and argv[argv.index("--usd") + 1].endswith(".usdc") and "--name" in argv and plan.uproject, str(argv))
    ps.data["usd"] = str(tmp / "exp" / "scene.usdc")
    check("blend: import takes the export stage's usd", stagemod.build("import", ctx, ps).cmds[0].argv[
        stagemod.build("import", ctx, ps).cmds[0].argv.index("--usd") + 1] == ps.data["usd"])
    check("blend: later stages are the usual ones", stagemod.build("prepare", ctx, ps).cmds[1].argv[-6:][0:1] != [])
    uspec = make_spec(tmp, ["Hall"], kind=".usdc")
    ups = state.ProjectState(tmp / "x" / "Hall", uspec["projects"][0], "B1")
    uctx = ctx_for(settings, uspec)
    uplan = stagemod.build("export", uctx, ups)
    uimp = stagemod.build("import", uctx, ups).cmds[0].argv
    check("usd: no export stage; import gets the file itself, no --usd",
          uplan.skip and "USD" in uplan.skip and uspec["projects"][0]["tm"] in uimp and "--usd" not in uimp, str(uimp))
    # the dry run prints the whole plan
    r = runner.Runner(spec, settings, ctx=ctx, dry_run=True)
    rc, out = run_quiet(r)
    check("blend: dry-run prints the Blender export and the USD import", rc == 0 and "slot=blender" in out
          and "--export-only" in out and "--usd" in out and "tm-step.ps1" in out, out[:600])
    # the inbox takes a .blend and a .usdc
    inbox = machine.data_dir("inbox", settings)
    inbox.mkdir(parents=True)
    (inbox / "Barcelona Pavilion.blend").write_text("x")
    (inbox / "hall.usdc").write_text("x")
    names = sorted(i[0].name for i in runner.inbox_items(inbox))
    check("watch: .blend and .usdc dropped in the inbox are picked up", names == ["Barcelona Pavilion.blend", "hall.usdc"], str(names))
    # blender_intake, no Blender: the command and the result parser
    cmd = bi.blender_command("C:/B/blender.exe", Path("a.blend"), Path("out"), scene="S", bake_variants="2", no_bake=True,
                             bake_cache="c")
    check("blender_intake: ALWAYS -b -Y, the script after --, options passed through",
          cmd[:4] == ["C:/B/blender.exe", "-b", "-Y", "a.blend"] and cmd[cmd.index("--") + 1:] ==
          ["--out", "out", "--scene", "S", "--bake-variants", "2", "--no-bake", "--bake-cache", "c"], str(cmd))
    cmd = bi.blender_command("C:/B/blender.exe", Path("a.blend"), Path("out"), lightmap_settings="P/interior.json")
    check("blender_intake: the profile's bands size the wsLightmap UVs (C1)",
          cmd[cmd.index("--") + 1:] == ["--out", "out", "--lightmap-settings", "P/interior.json"], str(cmd))
    cmd = bi.blender_command("C:/B/blender.exe", Path("a.blend"), Path("out"), lightmap_settings="x", no_lightmap_uvs=True)
    check("blender_intake: --no-lightmap-uvs wins over the settings", cmd[-1] == "--no-lightmap-uvs" and "x" not in cmd,
          str(cmd))
    check("blender_intake: a profile name -> its Templates/Profiles .json",
          bi.lightmap_settings_arg("exterior").endswith("exterior.json") and bi.lightmap_settings_arg("nope") is None)
    out_dir = tmp / "exp"
    out_dir.mkdir()
    (out_dir / "Scene.usdc").write_text("x")
    got = bi.export_result(["noise", "WEBSHIP_BLENDER_BAKE variants=2", "WEBSHIP_BLENDER_EXPORT PASS scene=Scene objects=3"],
                           out_dir, 0)
    check("blender_intake: PASS line -> the .usdc and the BAKE lines", got["usd"] == out_dir / "Scene.usdc" and len(got["bake"]) == 1)
    try:
        bi.export_result(["WEBSHIP_BLENDER_EXPORT FAIL linked library missing"], out_dir, 1)
        e = None
    except RuntimeError as x:
        e = str(x)
    check("blender_intake: FAIL line is the error", e and "linked library missing" in e, e)
    try:
        bi.export_result(["Blender quit"], out_dir, 1)
        e = None
    except RuntimeError as x:
        e = str(x)
    check("blender_intake: no export line at all is still an error", e and "no WEBSHIP_BLENDER_EXPORT" in e, e)
    fake = tmp / "m.json"
    fake.write_text(json.dumps({"blender_exe": str(tmp / "nope.exe")}))
    check("machine: blender_exe is a known key", machine.load(fake)["blender_exe"] == str(tmp / "nope.exe"))
    root = tmp / "pf" / "Blender Foundation"
    for v in ("4.1", "4.2", "5.3"):
        (root / f"Blender {v}").mkdir(parents=True)
        (root / f"Blender {v}" / "blender.exe").write_text("x")
    f = machine.find_blender({"blender_exe": None}, roots=[str(tmp / "pf")])
    check("machine: find_blender = the newest 4.2+", f and f["version"] == (5, 3) and f["source"] == "program files", str(f))
    (root / "Blender 5.3" / "blender.exe").unlink()
    (root / "Blender 4.2" / "blender.exe").unlink()
    check("machine: Blender older than 4.2 is not used", machine.find_blender({"blender_exe": None}, roots=[str(tmp / "pf")]) is None)
    pinned = tmp / "Blender 4.2" / "blender.exe"
    pinned.parent.mkdir()
    pinned.write_text("x")
    check("machine: blender_exe wins when it is a file", machine.find_blender({"blender_exe": str(pinned)})["source"] == "machine.json")


def main():
    t0 = time.time()
    for fn in (test_jobspec, test_state, test_scheduler, test_failures, test_resume_inside_stage, test_import_guard,
               test_killed_runner, test_dry_run, test_export_driver, test_helpers, test_watch, test_blend_job):
        with tempfile.TemporaryDirectory() as tmp:
            print(f"-- {fn.__name__}", flush=True)
            fn(Path(tmp))
    print(f"\n{len(FAILS)} failure(s) in {time.time() - t0:.0f} s" + (": " + ", ".join(FAILS) if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
