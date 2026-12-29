"""Run many short commands at the same time (Tools/test.ps1): python run_many.py <jobs.json> <results.json>

jobs.json: [[exe, arg, ...], ...]; results.json: [{"code": int, "out": str}, ...] in the same order. At most half the
processor's threads (and 12) at once, so the PC stays usable. A command over TIMEOUT_S is stopped and counts as failed.
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

TIMEOUT_S = 300


def run(cmd: list[str]) -> dict:
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT_S)
        return {"code": p.returncode, "out": p.stdout.decode("utf-8", "replace")}
    except subprocess.TimeoutExpired as e:
        return {"code": -1, "out": (e.stdout or b"").decode("utf-8", "replace") + f"\nstopped after {TIMEOUT_S} s"}


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        jobs = json.load(f)
    with ThreadPoolExecutor(min(12, max(2, (os.cpu_count() or 4) // 2))) as pool:
        results = list(pool.map(run, jobs))
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(results, f)
