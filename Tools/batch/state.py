"""Per-project batch state: <data_root>/jobs/<batch>/<project>/state.json, written atomically. Stdlib only.

    {"name": "Serre", "batch": "Week50", "job": {...the normalised job...},
     "stages": {"export": {"status": "done", "start": "...", "end": "...", "exit_code": 0, "log": "...",
                           "attempts": 1, "reason": "", "notes": []}, ...},
     "versions": {...}, "project_dir": "...", "owns_project": true, "scene": {"triangles": ...}}

Stage status: pending -> running -> done | failed | skipped. A stage left "running" by a runner that is gone (killed,
Ctrl+C, power cut) is put back to "pending" the next time a runner opens the project: the project's lock file holds
the runner's pid and that process's start time, so a reused pid is not taken for the runner.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from pathlib import Path

# The stages, in order. Each maps onto existing, tested entry points (stages.py builds the commands):
#   export   Twinmotion driver (Tools/twinmotion/driver.py) .tm -> .udatasmith      [Twinmotion: 1 per machine]
#            a .blend: Blender headless (blender_intake.py --export-only) -> .usdc      [Blender: 1 per machine]
#   import   tm_intake.py --udatasmith: check, new project, headless import         [editor]
#            a .blend / .usd(c): blender_intake.py (USD import, flatten, lightmap UVs)
#   prepare  tm-step.ps1 plan .. ship, one step per call (the "all" chain up to bake) [editor]
#   bake     tm-step.ps1 [testbake, testbake_gate,] bake, bakereport                 [GPU]
#   web      export-all.ps1, then the site folder (three.py site)                    [editor]
#   app      node Tools/three/native/build.mjs (+ the APK in the w2n container)      [none]
#   publish  the job's publish_command (off by default: decision D8)                 [none]
STAGES = ("export", "import", "prepare", "bake", "web", "app", "publish")
STATUSES = ("pending", "running", "done", "failed", "skipped")
FINISHED = ("done", "skipped")
DEFAULT_TIMEOUT_MIN = {"export": 60, "import": 120, "prepare": 240, "bake": 240, "web": 120, "app": 30, "publish": 30}
STATE_FILE = "state.json"
LOCK_FILE = "runner.lock"


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def atomic_write_json(path: str | Path, data) -> None:
    """Temp file in the same folder + os.replace: a reader (status, report, a killed runner's successor) sees the old
    file or the new one, never half of one. Windows refuses the replace while another process has the target open
    (a virus scanner, a report reader): a few retries."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, default=str)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    for i in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.05 * (i + 1))


def read_json(path: str | Path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


# ------------------------------------------------------------------------------------------------ process identity
def _win_process_start(pid: int) -> int | None:
    """The process's creation time (FILETIME as an int), None when no such live process (Windows, ctypes)."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:     # 259 = STILL_ACTIVE
            return None
        ft = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(h, *[ctypes.byref(x) for x in ft]):
            return 0
        return (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime
    finally:
        k32.CloseHandle(h)


def process_start(pid: int) -> int | None:
    """A token for "this pid's process" (its start time), None when the pid is not running. Never signals the
    process: on Windows os.kill(pid, 0) would TERMINATE it."""
    if pid <= 0:
        return None
    if sys.platform == "win32":
        return _win_process_start(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        return 0
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as f:
            return int(f.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return 0


def pid_alive(pid: int, start: int | None = None) -> bool:
    s = process_start(pid)
    if s is None:
        return False
    return start is None or not s or not start or s == start


def my_identity() -> dict:
    return {"pid": os.getpid(), "start": process_start(os.getpid()), "host": socket.gethostname(), "since": now()}


def lock_is_stale(info: dict | None) -> bool:
    """A lock is stale when its process is gone (or its pid now belongs to another process). A lock written on
    ANOTHER host (a NAS data_root shared by build nodes) is never judged stale from here."""
    if not info:
        return True
    if info.get("host") and info["host"] != socket.gethostname():
        return False
    return not pid_alive(int(info.get("pid") or 0), info.get("start"))


def try_lock(path: Path, extra: dict | None = None) -> bool:
    """Create the lock file exclusively (O_EXCL: two runners racing for it get one winner). A stale lock (dead pid) is
    removed and taken. False when a live process holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if lock_is_stale(read_json(path)):
                try:
                    os.remove(path)
                except OSError:
                    return False
                continue
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({**my_identity(), **(extra or {})}, f)
        return True
    return False


def unlock(path: Path) -> None:
    info = read_json(path)
    if info and info.get("pid") == os.getpid() and info.get("host", socket.gethostname()) == socket.gethostname():
        try:
            os.remove(path)
        except OSError:
            pass


# ------------------------------------------------------------------------------------------------ project state
def new_stage() -> dict:
    return {"status": "pending", "start": None, "end": None, "exit_code": None, "log": None, "attempts": 0,
            "reason": "", "notes": []}


class ProjectState:
    """One project's state.json. Only the runner's main thread changes it (workers report through a queue)."""

    def __init__(self, folder: str | Path, job: dict | None = None, batch: str | None = None):
        self.folder = Path(folder)
        self.file = self.folder / STATE_FILE
        data = read_json(self.file)
        if data is None:
            if job is None:
                raise FileNotFoundError(f"no {STATE_FILE} in {self.folder}")
            data = {"name": job["name"], "batch": batch, "created": now(), "job": job,
                    "stages": {s: new_stage() for s in STAGES}, "versions": {}, "project_dir": None,
                    "owns_project": False, "scene": {}, "history": []}
        else:
            if job is not None:
                data["job"] = job                         # the job file may have been edited between runs
            for s in STAGES:                              # a state.json from an older runner: fill in new stages
                data["stages"].setdefault(s, new_stage())
        self.data = data

    # ---- access
    @property
    def name(self) -> str:
        return self.data["name"]

    def stage(self, s: str) -> dict:
        return self.data["stages"][s]

    def status(self, s: str) -> str:
        return self.stage(s)["status"]

    def save(self) -> None:
        self.data["updated"] = now()
        atomic_write_json(self.file, self.data)

    def log_dir(self) -> Path:
        return self.folder / "logs"

    # ---- transitions (each saves)
    def set(self, s: str, status: str, **fields) -> None:
        if status not in STATUSES:
            raise ValueError(f"bad status {status!r}")
        st = self.stage(s)
        st["status"] = status
        st.update(fields)
        self.data.setdefault("history", []).append([now(), s, status, fields.get("reason", "")])
        self.data["history"] = self.data["history"][-200:]
        self.save()

    def start(self, s: str, log: str) -> None:
        st = self.stage(s)
        self.set(s, "running", start=now(), end=None, exit_code=None, log=log, attempts=st["attempts"] + 1,
                 reason="", notes=[])

    def finish(self, s: str, ok: bool, exit_code: int | None, reason: str = "", notes: list | None = None) -> None:
        self.set(s, "done" if ok else "failed", end=now(), exit_code=exit_code, reason=reason,
                 notes=notes or self.stage(s).get("notes") or [])

    def skip(self, s: str, reason: str) -> None:
        self.set(s, "skipped", reason=reason, start=None, end=now(), exit_code=None)

    def reset(self, stages) -> None:
        for s in stages:
            st = self.stage(s)
            attempts = st["attempts"]
            st.clear()                                    # done_cmds too: a reset stage runs all its commands again
            st.update(new_stage(), attempts=attempts)
        self.save()

    def recover(self) -> list[str]:
        """running -> pending (the runner that set them is gone: call only after taking the project lock)."""
        back = [s for s in STAGES if self.status(s) == "running"]
        for s in back:
            self.set(s, "pending", reason="interrupted: the runner stopped while this stage ran", end=now())
        return back

    def next_stage(self, only: str | None = None) -> str | None:
        """The first stage not finished (resume), or `only` while it is not finished. A failed stage is returned too:
        the caller decides whether this run still retries it."""
        if only:
            return only if self.status(only) not in FINISHED else None
        for s in STAGES:
            if self.status(s) not in FINISHED:
                return s
        return None

    def finished(self) -> bool:
        return all(self.status(s) in FINISHED for s in STAGES)

    def failed_stage(self) -> str | None:
        return next((s for s in STAGES if self.status(s) == "failed"), None)


class ProjectLock:
    """jobs/<batch>/<project>/runner.lock: one runner per project. Stale (dead pid) = taken over, and the stages that
    runner left running go back to pending."""

    def __init__(self, folder: Path):
        self.path = Path(folder) / LOCK_FILE

    def acquire(self) -> bool:
        return try_lock(self.path)

    def release(self) -> None:
        unlock(self.path)

    def holder(self) -> dict | None:
        return read_json(self.path)
