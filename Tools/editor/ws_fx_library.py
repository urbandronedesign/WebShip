"""Build the WebShip Niagara library (webship/fx_library.py) into the plugin content, then read it back from disk.

Headless (editor closed; the systems land in Plugins/WebShip/Content/FX, shared by every junctioned project):
    UnrealEditor-Cmd <WebShip>/WebShipHost.uproject -run=pythonscript -script="<WebShip>/Tools/editor/ws_fx_library.py [--force]"
        -nullrhi -unattended -nop4 -nosplash -DisablePlugins=Fab -stdout -FullStdOutLogOutput -abslog=<log>
(env WEBSHIP_FX_FORCE=1 is the same as --force; with an argument after it, -script's path must use forward slashes:
the commandlet then parses backslashes as escapes). Open editor: WebShip > Rebuild Niagara library.
Idempotent: a system already built by this library version is kept; --force rebuilds all of them.

The PASS line is written only after every system was saved and passed fx_library.check() (exists, loads as a
NiagaraSystem, every emitter CPUSim, the four user variables, the spawn ceiling under quest.max_particles, material and a
Size/Speed input as SPEC asks), and the log has no Niagara compile error for them. In this one process check() reads
the saved objects still in memory, not a fresh load: Tools/editor/ws_fx_check.py is the proof from a new process
(and, run as an editor, the compile state).
    WS_FX_LIBRARY PASS <n> systems / WS_FX_LIBRARY FAIL <why>
"""

import os
import re
import sys
import traceback

import unreal

from webship import fx_library


def _log_path() -> str | None:
    m = re.search(r'-abslog="?([^"\s]+)', unreal.SystemLibrary.get_command_line())
    return m.group(1) if m else None


def _compile_errors(names: list) -> list:
    """Niagara compile errors / warnings that name one of our systems, from this run's log (-abslog)."""
    path = _log_path()
    if not path or not os.path.isfile(path):
        return []
    pat = re.compile(r"(LogNiagara\w*: (Error|Warning)).*(" + "|".join(re.escape(n) for n in names) + r")")
    with open(path, encoding="utf-8", errors="replace") as f:
        return [ln.strip() for ln in f if pat.search(ln) and "ompil" in ln]


try:
    force = "--force" in sys.argv[1:] or os.environ.get("WEBSHIP_FX_FORCE") == "1"
    res = fx_library.build(force=force)
    for b in res["built"]:
        unreal.log(f"WS_FX built {b['type']}: {b['path']} from {b['template']} ({b['inputs']} inputs)")
    rows = fx_library.check()
    for r in rows:
        unreal.log(f"WS_FX {r['type']:<10} {'ok ' if r['ok'] else 'BAD'} template={r['template']} cpu_only={r['cpu_only']} "
                   f"user={r['user']} ceiling={r['ceiling']}/{r['max_particles']} rate={r.get('spawn_rate')!r} "
                   f"life_max={r.get('life_max')} {'; '.join(r['why'])}")
    errs = _compile_errors([r["path"].rsplit("/", 1)[-1] for r in rows])
    bad = [r for r in rows if not r["ok"]]
    if res["failed"] or bad or errs:
        why = [f"{f['type']}: {f['error']}" for f in res["failed"]] + [f"{r['type']}: {'; '.join(r['why'])}" for r in bad] \
            + errs[:5]
        unreal.log_error(f"WS_FX_LIBRARY FAIL {len(rows) - len(bad)}/{len(rows)} systems ok: {' | '.join(why)}")
    else:
        unreal.log(f"WS_FX_LIBRARY PASS {len(rows)} systems (built {len(res['built'])}, kept {len(res['kept'])}) "
                   f"in {fx_library.FX_DIR}")
except Exception as e:  # noqa: BLE001 - one FAIL line with the traceback
    unreal.log_error(f"WS_FX_LIBRARY FAIL {e!r} {traceback.format_exc()!r}")
