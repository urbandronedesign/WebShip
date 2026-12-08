"""Runs at editor start (WebShip is editor-only). Adds the WebShip menu and panel, registers the MCP toolsets."""

import unreal

try:
    from webship import menu
    if menu.register():
        unreal.log("WebShip: menu added")
        from webship import panel
        panel.ensure_tick()   # binds the panel if the editor layout restores its tab
except Exception as e:  # never block editor start
    unreal.log_warning(f"WebShip: menu/panel not added ({e!r})")

try:
    from webship import toolsets
except ImportError as e:  # ToolsetRegistry plugin not enabled: the menu and plain-Python modules still work
    unreal.log_warning(f"WebShip: toolsets not registered ({e})")
else:
    if not toolsets.register():
        unreal.log_warning("WebShip: toolset registry not available, toolsets not registered")
    else:
        unreal.log("WebShip: toolsets registered")
