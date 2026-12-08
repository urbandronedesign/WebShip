"""M0 headless check: the WebShip toolset is registered and doctor() runs inside the editor.

Run (editor closed or not, any project with WebShip installed):
    UnrealEditor-Cmd.exe <project>.uproject -run=pythonscript -script="E:/UE5Projects/WebShip/Tests/test_m0.py" -unattended -nop4 -nosplash -nullrhi
Prints lines starting with "WEBSHIP_TEST"; the last one is PASS or FAIL.
"""

import json

import unreal

failures = []


def report(name, ok, detail=""):
    unreal.log(f"WEBSHIP_TEST {'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        failures.append(name)


try:
    from webship import toolsets
    from toolset_registry._registry_interface import get_toolset_registry
    report("import webship.toolsets", True)

    registry = get_toolset_registry()
    report("registry available", registry.is_available())
    report("WebShipTools registered", registry.is_toolset_class_registered(toolsets.WebShipTools))

    result = json.loads(toolsets.WebShipTools.doctor(False))
    report("doctor returns JSON", isinstance(result, dict) and "android" in result)
    for section in ("android", "web", "project"):
        for c in result.get(section, []):
            unreal.log(f"WEBSHIP_TEST   {section}: {c['status']} {c['name']}: {c['detail']}")
except Exception as e:  # report, don't crash the commandlet
    report("exception", False, repr(e))

unreal.log(f"WEBSHIP_TEST {'PASS' if not failures else 'FAIL ' + ', '.join(failures)}")
