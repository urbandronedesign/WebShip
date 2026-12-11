"""Find the sun in an equirectangular Radiance .hdr (plain Python, no Unreal) and write <file>.json next to it:
{"sun_yaw": deg, "sun_pitch": deg (negative = above the horizon, the DirectionalLight convention), "u": .., "v": ..}

    python hdri_sun.py <file.hdr>

Yaw: from UE's own long-lat -> cubemap mapping (see main), valid for a sky light / sky dome that samples the imported
TextureCube with the world direction and no rotation. --yaw-offset adds degrees if the cubemap is rotated.
"""
import json
import math
import sys
from pathlib import Path


def read_hdr(path: Path):
    data = path.read_bytes()
    pos = 0
    while True:                                   # header lines up to an empty line
        end = data.index(b"\n", pos)
        line = data[pos:end]
        pos = end + 1
        if not line.strip():
            break
    end = data.index(b"\n", pos)
    dims = data[pos:end].split()
    pos = end + 1
    h, w = int(dims[1]), int(dims[3])             # "-Y h +X w"
    rows = []
    for _ in range(h):
        if data[pos] == 2 and data[pos + 1] == 2:  # new-style RLE scanline
            pos += 4
            chans = []
            for _c in range(4):
                out = bytearray()
                while len(out) < w:
                    n = data[pos]
                    pos += 1
                    if n > 128:
                        out += bytes([data[pos]]) * (n - 128)
                        pos += 1
                    else:
                        out += data[pos:pos + n]
                        pos += n
                chans.append(out)
            rows.append(chans)
        else:                                     # flat RGBE
            chans = [bytearray(data[pos + c:pos + 4 * w:4]) for c in range(4)]
            pos += 4 * w
            rows.append(chans)
    return w, h, rows


def analyze(path: Path, yaw_offset: float = 0.0) -> dict:
    """The sun of an equirectangular .hdr as the sidecar dict (also used in the editor by webship.hdri.ensure_sidecar)."""
    w, h, rows = read_hdr(path)
    best, bu, bv = -1.0, 0, 0
    for y in range(h // 2):                       # the sun is above the horizon
        r, g, b, e = rows[y]
        for x in range(w):
            ex = e[x]
            if ex:
                lum = (0.2126 * r[x] + 0.7152 * g[x] + 0.0722 * b[x]) * 2.0 ** (ex - 136)
                if lum > best:
                    best, bu, bv = lum, x, y
    u, v = (bu + 0.5) / w, (bv + 0.5) / h
    elevation = 90.0 - v * 180.0
    # UE's long-lat -> cube import (TextureCompressorModule.cpp LookupLongLatFloat + TransformSideToWorldSpace):
    # u = (1 + atan2(X, -Y) / pi) / 2, v = acos(Z) / pi, in UE world axes (Z up). So theta = (2u - 1) pi gives the
    # horizontal direction X = sin(theta), Y = -cos(theta); u = 0.5 looks along -Y.
    theta = (2.0 * u - 1.0) * math.pi
    azimuth = math.degrees(math.atan2(-math.cos(theta), math.sin(theta))) + yaw_offset   # UE yaw towards the sun
    # a DirectionalLight points FROM the sun: yaw + 180, pitch = -elevation
    out = {"u": round(u, 4), "v": round(v, 4), "elevation": round(elevation, 1), "azimuth": round(azimuth, 1),
           "sun_yaw": round((azimuth + 180.0) % 360.0, 1), "sun_pitch": round(-elevation, 1), "peak": best,
           "size": [w, h]}
    return out


def main():
    path = Path(sys.argv[1])
    yaw_offset = float(sys.argv[sys.argv.index("--yaw-offset") + 1]) if "--yaw-offset" in sys.argv else 0.0
    out = analyze(path, yaw_offset)
    path.with_suffix(".json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
