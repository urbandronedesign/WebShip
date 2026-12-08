"""WebShip: ship one Unreal project as a web build (Wasm/WebGPU) and a Meta Quest 3 VR APK.

Plain-Python modules (``doctor``, ``project``) don't import ``unreal`` at module level, so they also run outside the
editor with the engine Python. Only ``toolsets`` needs the editor.
"""

__version__ = "0.1"
