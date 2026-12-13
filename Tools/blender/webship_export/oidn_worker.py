"""OpenImageDenoise through ctypes, for the light bake (light_bake.py, Docs/PLAN_BLENDER_BAKE.md 6e item 1 / L2).

Two uses, one binding:
  - in Blender's own process, on Blender's own library (light_bake imports this module);
  - as a separate process on ANOTHER OpenImageDenoise build, when Blender's lacks the weights we want.  Blender 5.3
    ships OIDN 2.5 without the RTLightmap weights (its build turns the lightmap filter off: committing one fails with
    "unsupported combination of input features"); Unreal Engine ships OIDN with them (GPU Lightmass denoises with
    RTLightmap).  Two OpenImageDenoise.dll of different builds cannot live in one process (the second load resolves
    OpenImageDenoise_core.dll to the first one's), hence a child process:

        <python with numpy> oidn_worker.py <oidn dir> --probe <filter>
            prints `OIDN_PROBE OK <version>` or `OIDN_PROBE FAIL <reason>`
        <python with numpy> oidn_worker.py <oidn dir> <in.npz> <out.npz>
            in: data (float32, the crops' RGB texels one after the other), shapes (int64 n x 2: height, width),
                filter (str), input_scale (float); out: data (the same layout, denoised)
            prints `OIDN_WORKER OK <crops> <seconds>` or `OIDN_WORKER FAIL <reason>`

Only numpy and ctypes: Blender's bundled Python runs it (sys.executable inside Blender).

RTLightmap (OIDN's filter for HDR lightmaps): colour only, no albedo / normal auxiliaries (the filter accepts none),
HDR implied.  `inputScale` is set EXPLICITLY (one value for the whole bake): left to OIDN, each crop would get its own
auto-exposure and two neighbouring charts would be denoised at different strengths (a seam).
"""
import ctypes
import os
import sys
import time

OIDN_FORMAT_FLOAT3 = 3
OIDN_DEVICE_CPU = 1
OIDN_QUALITY_HIGH = 6


def _names():
    if sys.platform == "win32":
        return ["OpenImageDenoise.dll"]
    if sys.platform == "darwin":
        return ["libOpenImageDenoise.2.dylib", "libOpenImageDenoise.dylib"]
    return ["libOpenImageDenoise.so.2", "libOpenImageDenoise.so"]


def library_file(d):
    """The OpenImageDenoise library in folder d (or d/lib), or None."""
    for sub in ("", "lib", "bin"):
        for n in _names():
            f = os.path.join(d, sub, n)
            if os.path.isfile(f):
                return f
    return None


def load(path_or_dir):
    """ctypes handle on the library (a file, or a folder holding it), with its argument types set."""
    f = path_or_dir if os.path.isfile(path_or_dir) else library_file(path_or_dir)
    if not f:
        raise RuntimeError("no OpenImageDenoise library in %s" % path_or_dir)
    d = os.path.dirname(os.path.abspath(f))
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(d)
    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")      # its core / device modules and tbb
    lib = ctypes.CDLL(f, winmode=0) if sys.platform == "win32" else ctypes.CDLL(f)
    V, C, S, I = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int
    lib.oidnNewDevice.restype = V
    lib.oidnNewDevice.argtypes = [I]
    lib.oidnCommitDevice.argtypes = [V]
    lib.oidnGetDeviceInt.argtypes = [V, C]
    lib.oidnGetDeviceInt.restype = I
    lib.oidnNewFilter.restype = V
    lib.oidnNewFilter.argtypes = [V, C]
    lib.oidnSetSharedFilterImage.argtypes = [V, C, V, I, S, S, S, S, S]
    lib.oidnSetFilterBool.argtypes = [V, C, ctypes.c_bool]
    lib.oidnSetFilterInt.argtypes = [V, C, I]
    lib.oidnSetFilterFloat.argtypes = [V, C, ctypes.c_float]
    lib.oidnCommitFilter.argtypes = [V]
    lib.oidnExecuteFilter.argtypes = [V]
    lib.oidnGetDeviceError.argtypes = [V, ctypes.POINTER(C)]
    lib.oidnGetDeviceError.restype = I
    lib.oidnReleaseFilter.argtypes = [V]
    lib.oidnReleaseDevice.argtypes = [V]
    lib._ws_file = f
    return lib


class Denoiser:
    """One device + one filter, reused for every crop (a commit per crop size: ~0.2 ms for a small crop)."""

    def __init__(self, lib, filt="RTLightmap", input_scale=None, quality=OIDN_QUALITY_HIGH):
        self.lib, self.filt = lib, filt
        self.dev = lib.oidnNewDevice(OIDN_DEVICE_CPU)
        lib.oidnCommitDevice(self.dev)
        self._check("device")
        self.version = lib.oidnGetDeviceInt(self.dev, b"version")
        self.f = lib.oidnNewFilter(self.dev, filt.encode())
        self._check("filter %s" % filt)
        if filt == "RT":
            lib.oidnSetFilterBool(self.f, b"hdr", True)
        lib.oidnSetFilterInt(self.f, b"quality", quality)
        if input_scale is not None:
            lib.oidnSetFilterFloat(self.f, b"inputScale", float(input_scale))

    def _check(self, what):
        msg = ctypes.c_char_p()
        err = self.lib.oidnGetDeviceError(self.dev, ctypes.byref(msg))
        if err:
            raise RuntimeError("OpenImageDenoise %s: error %d: %s" % (what, err, (msg.value or b"").decode(errors="replace")))

    def run(self, rgb):
        """rgb: a C-contiguous float32 (h, w, 3) numpy array; returns the denoised copy."""
        import numpy as np
        src = np.ascontiguousarray(rgb, np.float32)
        dst = np.empty_like(src)
        h, w = src.shape[:2]
        lib = self.lib
        lib.oidnSetSharedFilterImage(self.f, b"color", src.ctypes.data, OIDN_FORMAT_FLOAT3, w, h, 0, 0, 0)
        lib.oidnSetSharedFilterImage(self.f, b"output", dst.ctypes.data, OIDN_FORMAT_FLOAT3, w, h, 0, 0, 0)
        lib.oidnCommitFilter(self.f)
        self._check("commit (%s, %dx%d)" % (self.filt, w, h))
        lib.oidnExecuteFilter(self.f)
        self._check("execute")
        return dst

    def close(self):
        self.lib.oidnReleaseFilter(self.f)
        self.lib.oidnReleaseDevice(self.dev)


def probe(lib, filt="RTLightmap"):
    """(ok, version or reason): does this library build run `filt` (its weights compiled in)?"""
    import numpy as np
    try:
        d = Denoiser(lib, filt, input_scale=1.0)
        try:
            d.run(np.full((8, 8, 3), 0.5, np.float32))
            return True, d.version
        finally:
            d.close()
    except Exception as e:
        return False, str(e)


def pack(crops):
    """[(h, w, 3) arrays] -> (flat float32, shapes int64 n x 2)."""
    import numpy as np
    shapes = np.array([c.shape[:2] for c in crops], np.int64).reshape(-1, 2)
    data = np.concatenate([np.ascontiguousarray(c, np.float32).ravel() for c in crops]) if crops else \
        np.zeros(0, np.float32)
    return data, shapes


def unpack(data, shapes):
    out, o = [], 0
    for h, w in shapes:
        n = int(h) * int(w) * 3
        out.append(data[o:o + n].reshape(int(h), int(w), 3))
        o += n
    return out


def denoise_all(lib, crops, filt, input_scale):
    d = Denoiser(lib, filt, input_scale)
    try:
        return [d.run(c) for c in crops]
    finally:
        d.close()


def main(argv):
    if len(argv) >= 3 and argv[1] == "--probe":
        try:
            ok, v = probe(load(argv[0]), argv[2])
        except Exception as e:
            ok, v = False, str(e)
        print("OIDN_PROBE %s %s" % ("OK" if ok else "FAIL", v), flush=True)
        return 0 if ok else 1
    if len(argv) == 3:
        import numpy as np
        t0 = time.time()
        try:
            z = np.load(argv[1], allow_pickle=False)
            crops = unpack(z["data"], z["shapes"])
            out = denoise_all(load(argv[0]), crops, str(z["filter"]), float(z["input_scale"]))
            data, shapes = pack(out)
            np.savez(argv[2], data=data, shapes=shapes)
        except Exception as e:
            print("OIDN_WORKER FAIL %s: %s" % (type(e).__name__, e), flush=True)
            return 1
        print("OIDN_WORKER OK %d %.2f" % (len(crops), time.time() - t0), flush=True)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
