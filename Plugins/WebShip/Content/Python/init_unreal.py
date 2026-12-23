"""Runs at editor start (WebShip is editor-only). Adds the WebShip menu and panel, registers the MCP toolsets."""

import unreal

_ui = False   # True once the menu is in: an editor with a Level Editor (never a commandlet / headless run)
try:
    from webship import menu
    if menu.register():
        _ui = True
        unreal.log("WebShip: menu added")
        from webship import panel
        panel.ensure_tick()   # binds the panel if the editor layout restores its tab
except Exception as e:  # never block editor start
    unreal.log_warning(f"WebShip: menu/panel not added ({e!r})")

try:
    from webship import firstrun
    if _ui and firstrun.on_startup():
        unreal.log("WebShip: first run of a WebXR template project: welcome shown")
except Exception as e:  # never block editor start
    unreal.log_warning(f"WebShip: first-run welcome not shown ({e!r})")

try:
    from webship import prepare
    if _ui and prepare.on_startup():
        unreal.log("WebShip: the result of Prepare was shown")
except Exception as e:  # never block editor start
    unreal.log_warning(f"WebShip: result of Prepare not shown ({e!r})")

try:
    from webship import projectsetup
    if _ui and projectsetup.on_startup():
        unreal.log("WebShip: the result of Set up project for Quest was shown")
except Exception as e:  # never block editor start
    unreal.log_warning(f"WebShip: result of Set up project for Quest not shown ({e!r})")

try:
    from webship import toolsets
except ImportError as e:  # ToolsetRegistry plugin not enabled: the menu and plain-Python modules still work
    unreal.log_warning(f"WebShip: toolsets not registered ({e})")
else:
    if not toolsets.register():
        unreal.log_warning("WebShip: toolset registry not available, toolsets not registered")
    else:
        unreal.log("WebShip: toolsets registered")
