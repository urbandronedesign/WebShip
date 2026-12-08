"""Quest horizon panorama, in the OPEN editor (a capture needs engine ticks):
    Output Log > Cmd >  py "E:/UE5Projects/WebShip/Tools/editor/tm_horizon.py"
A dialog says when it's done (about a second later). Same code as the panel's Horizon step (webship.horizon).
"""
import importlib

import webship.horizon as horizon

importlib.reload(horizon)   # pick up edits without restarting the editor
horizon.capture()
