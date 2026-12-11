"""Twinmotion HDRI sky -> a Radiance .hdr WebShip lights with (plan item 9, Docs/TWINMOTION_FIDELITY.md). Plain Python
(no `unreal`, no numpy: the engine Python has none).

A Twinmotion HDRI is an object of class 1028 whose own field names a data blob, "Embedded:<sha1>" (DataBlobs.hash).
Twinmotion does NOT keep the imported .hdr/.exr: the blob holds the GPU texture it built from it (measured on Serre,
spiaggia_di_mondello_2k, Twinmotion 2025.2):

    TMDA blob, Oodle Kraken -> 00 + varint + {1: {803: payload}}
    payload 1 / 7: {902: texture}  two cube maps. 1 = the sky as imported; 7 = the same with the sun's core removed
                   (63 texels around the sun differ; the sun-matched directional light replaces it)
    texture        1 size (1024: UE's long-lat cube size for a 2048-wide source), 2 size, 3 pixel format (55 = PF_BC6H in
                   UE 5.9 PixelFormat.h), 4 mips (1), 5 + 6 a size (3,145,728; what it counts is not known: it is twice
                   the stored bytes), 7 the BC6H blocks: 1,572,864 bytes = 6 faces x 512 x 512 x 1 byte (BC6H is 16
                   bytes per 4 x 4 block). The faces are stored at half the declared size, in UE's cube face order
                   (+X, -X, +Y, -Y, +Z, -Z), blocks row-major per face.
    payload 2      {1, 2}: the source image size as two fixed32 ints (2048 x 1024)
    payload 3      {1, 2, 3}: the sun direction Twinmotion found in the image (doubles, UE world axes, Z up)
    payload 4      sun colour (rgb + a 4th float, ~2e-5: a solid angle?); 5, 6: two floats (5 = the environment's
                   field 104); 8: an average sky colour (rgba)

Evidence for that layout (the full story is in the doc): no reserved BC6H mode in any of the 98,304 blocks (random
or Oodle-Texture data would hit them 1 time in 8); decoded as 6 faces of 512 the faces are a coherent beach sky
(sky on +Z, sand on -Z); the brightest texel (BC6H's max, 65504, on -Y) lies 0.1 degree from the stored sun
direction through UE's own face mapping; and Pillow's independent BC6H decoder agrees with decode_bc6h on every
sampled texel.

The cube is turned back into the 2:1 equirectangular image hdri.py imports (UE's own long-lat <-> cube mapping, so
the re-import gives the same cube), written as <project>/WebShip/hdri/<name>.hdr, with <name>.json beside it in the
form Tools/hdri_sun.py writes (hdri.apply aims the sun with it; lights_export hands its u, v to the viewer).
"""

from __future__ import annotations

import json
import math
import re
import struct
from pathlib import Path

from webship import tmfile

# ------------------------------------------------------------------------------------------------------------- BC6H
# Block layout from the D3D11 BC6H specification ("BC6H Format", the per-mode endpoint bit tables), written as the spec
# lists them so each line can be checked against it: e.g. "g2[4]" = bit 4 of endpoint 2's green; [9:0] is read low bit
# first, [10:15] (reversed in the spec) high bit first. Endpoints 0..3 = w, x, y, z (the second subset's are y, z).
# Only the unsigned variant (BC6H_UF16): UE's PF_BC6H is DXGI_FORMAT_BC6H_UF16.
_LAYOUT = {
    1: "g2[4],b2[4],b3[4],r0[9:0],g0[9:0],b0[9:0],r1[4:0],g3[4],g2[3:0],g1[4:0],b3[0],g3[3:0],b1[4:0],b3[1],b2[3:0],"
       "r2[4:0],b3[2],r3[4:0],b3[3]",
    2: "g2[5],g3[4],g3[5],r0[6:0],b3[0],b3[1],b2[4],g0[6:0],b2[5],b3[2],g2[4],b0[6:0],b3[3],b3[5],b3[4],r1[5:0],g2[3:0],"
       "g1[5:0],g3[3:0],b1[5:0],b2[3:0],r2[5:0],r3[5:0]",
    3: "r0[9:0],g0[9:0],b0[9:0],r1[4:0],r0[10],g2[3:0],g1[3:0],g0[10],b3[0],g3[3:0],b1[3:0],b0[10],b3[1],b2[3:0],r2[4:0],"
       "b3[2],r3[4:0],b3[3]",
    4: "r0[9:0],g0[9:0],b0[9:0],r1[3:0],r0[10],g3[4],g2[3:0],g1[4:0],g0[10],g3[3:0],b1[3:0],b0[10],b3[1],b2[3:0],r2[3:0],"
       "b3[0],b3[2],r3[3:0],g2[4],b3[3]",
    5: "r0[9:0],g0[9:0],b0[9:0],r1[3:0],r0[10],b2[4],g2[3:0],g1[3:0],g0[10],b3[0],g3[3:0],b1[4:0],b0[10],b2[3:0],r2[3:0],"
       "b3[1],b3[2],r3[3:0],b3[4],b3[3]",
    6: "r0[8:0],b2[4],g0[8:0],g2[4],b0[8:0],b3[4],r1[4:0],g3[4],g2[3:0],g1[4:0],b3[0],g3[3:0],b1[4:0],b3[1],b2[3:0],"
       "r2[4:0],b3[2],r3[4:0],b3[3]",
    7: "r0[7:0],g3[4],b2[4],g0[7:0],b3[2],g2[4],b0[7:0],b3[3],b3[4],r1[5:0],g2[3:0],g1[4:0],b3[0],g3[3:0],b1[4:0],b3[1],"
       "b2[3:0],r2[5:0],r3[5:0]",
    8: "r0[7:0],b3[0],b2[4],g0[7:0],g2[5],g2[4],b0[7:0],g3[5],b3[4],r1[4:0],g3[4],g2[3:0],g1[5:0],g3[3:0],b1[4:0],b3[1],"
       "b2[3:0],r2[4:0],b3[2],r3[4:0],b3[3]",
    9: "r0[7:0],b3[1],b2[4],g0[7:0],b2[5],g2[4],b0[7:0],b3[5],b3[4],r1[4:0],g3[4],g2[3:0],g1[4:0],b3[0],g3[3:0],b1[5:0],"
       "b2[3:0],r2[4:0],b3[2],r3[4:0],b3[3]",
    10: "r0[5:0],g3[4],b3[0],b3[1],b2[4],g0[5:0],g2[5],b2[5],b3[2],g2[4],b0[5:0],g3[5],b3[3],b3[5],b3[4],r1[5:0],g2[3:0],"
        "g1[5:0],g3[3:0],b1[5:0],b2[3:0],r2[5:0],r3[5:0]",
    11: "r0[9:0],g0[9:0],b0[9:0],r1[9:0],g1[9:0],b1[9:0]",
    12: "r0[9:0],g0[9:0],b0[9:0],r1[8:0],r0[10],g1[8:0],g0[10],b1[8:0],b0[10]",
    13: "r0[9:0],g0[9:0],b0[9:0],r1[7:0],r0[10:11],g1[7:0],g0[10:11],b1[7:0],b0[10:11]",
    14: "r0[9:0],g0[9:0],b0[9:0],r1[3:0],r0[10:15],g1[3:0],g0[10:15],b1[3:0],b0[10:15]",
}
# mode: (deltas from endpoint 0, endpoint bits, delta bits r g b)
_INFO = {1: (1, 10, (5, 5, 5)), 2: (1, 7, (6, 6, 6)), 3: (1, 11, (5, 4, 4)), 4: (1, 11, (4, 5, 4)),
         5: (1, 11, (4, 4, 5)), 6: (1, 9, (5, 5, 5)), 7: (1, 8, (6, 5, 5)), 8: (1, 8, (5, 6, 5)),
         9: (1, 8, (5, 5, 6)), 10: (0, 6, (6, 6, 6)), 11: (0, 10, (10, 10, 10)), 12: (1, 11, (9, 9, 9)),
         13: (1, 12, (8, 8, 8)), 14: (1, 16, (4, 4, 4))}
# the mode field: 2 bits (00, 01) for modes 1-2, else 5 bits; 10011, 10111, 11011, 11111 are reserved (a black block)
MODE_OF = {0: 1, 1: 2, 2: 3, 6: 4, 10: 5, 14: 6, 18: 7, 22: 8, 26: 9, 30: 10, 3: 11, 7: 12, 11: 13, 15: 14}
# two-subset shapes 0-31 as 16-bit masks (bit i = texel i is in subset 1) and the subset-1 anchor texel (BC7 tables)
_P2 = (0xCCCC, 0x8888, 0xEEEE, 0xECC8, 0xC880, 0xFEEC, 0xFEC8, 0xEC80, 0xC800, 0xFFEC, 0xFE80, 0xE800, 0xFFE8, 0xFF00,
       0xFFF0, 0xF000, 0xF710, 0x008E, 0x7100, 0x08CE, 0x008C, 0x7310, 0x3100, 0x8CCE, 0x088C, 0x3110, 0x6666, 0x366C,
       0x17E8, 0x0FF0, 0x718E, 0x399C)
_ANCHOR = (15,) * 16 + (15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2)
W3 = (0, 9, 18, 27, 37, 46, 55, 64)
W4 = (0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64)


def _compile(spec: str) -> list:
    out = []
    for tok in spec.split(","):
        m = re.fullmatch(r"([rgb])(\d)\[(\d+)(?::(\d+))?\]", tok)
        ch, ep, a, b = "rgb".index(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        if b is None:
            bits = [a]
        else:
            b = int(b)
            bits = list(range(b, a + 1)) if a > b else list(range(b, a - 1, -1))
        out += [(ep, ch, bit) for bit in bits]
    return out


LAYOUT = {mode: _compile(s) for mode, s in _LAYOUT.items()}
# a typo in the tables above would shift every later bit: the header is 77 bits with the partition (two subsets) or
# 65 (one subset), mode bits included
for _m, _p in LAYOUT.items():
    assert len(_p) + (2 if _m <= 2 else 5) == (77 if _m <= 10 else 65), _m
_HALF = [struct.unpack("<e", struct.pack("<H", i))[0] for i in range(65536)]   # BC6H interpolates half-float bits


def _unquantize(v: int, bits: int) -> int:
    if bits >= 15:
        return v
    if v == 0:
        return 0
    if v == (1 << bits) - 1:
        return 0xFFFF
    return ((v << 16) + 0x8000) >> bits


def _sext(v: int, bits: int) -> int:
    v &= (1 << bits) - 1
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def decode_block(blk: bytes) -> list:
    """16 bytes of BC6H_UF16 -> 16 (r, g, b) linear floats, texel i = (x = i % 4, y = i // 4)."""
    x = int.from_bytes(blk, "little")
    mode = MODE_OF.get(x & 3 if x & 3 < 2 else x & 31)
    if mode is None:
        return [(0.0, 0.0, 0.0)] * 16             # reserved mode: the spec decodes it as black
    pos = 2 if mode <= 2 else 5
    e = [[0, 0, 0] for _ in range(4)]
    for ep, ch, bit in LAYOUT[mode]:
        e[ep][ch] |= ((x >> pos) & 1) << bit
        pos += 1
    delta, epb, db = _INFO[mode]
    two = mode <= 10
    n = 4 if two else 2
    if delta:                                     # endpoints 1..3 are signed deltas from endpoint 0
        for i in range(1, n):
            for c in range(3):
                e[i][c] = (e[0][c] + _sext(e[i][c], db[c])) & ((1 << epb) - 1)
    q = [[_unquantize(v, epb) for v in p] for p in e[:n]]
    out = []
    if two:
        part = (x >> 77) & 31
        mask, anchor, pos = _P2[part], _ANCHOR[part], 82
        for i in range(16):
            nb = 2 if i == 0 or i == anchor else 3     # an anchor's top index bit is implied 0
            w = W3[(x >> pos) & ((1 << nb) - 1)]
            pos += nb
            s = (mask >> i) & 1
            a, b = q[2 * s], q[2 * s + 1]
            out.append(tuple(_HALF[(((a[c] * (64 - w) + b[c] * w + 32) >> 6) * 31) >> 6] for c in range(3)))
    else:
        a, b = q
        pos = 65
        for i in range(16):
            nb = 3 if i == 0 else 4
            w = W4[(x >> pos) & ((1 << nb) - 1)]
            pos += nb
            out.append(tuple(_HALF[(((a[c] * (64 - w) + b[c] * w + 32) >> 6) * 31) >> 6] for c in range(3)))
    return out


def decode_bc6h(data: bytes, w: int, h: int) -> list:
    """BC6H_UF16 blocks (row-major, w and h multiples of 4) -> a flat row-major list of w * h (r, g, b) floats."""
    if w % 4 or h % 4 or len(data) < w * h:
        raise ValueError(f"BC6H {w} x {h} needs {w * h} bytes, has {len(data)}")
    img = [None] * (w * h)
    k = 0
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            px = decode_block(data[k:k + 16])
            k += 16
            for i in range(16):
                img[(by + i // 4) * w + bx + i % 4] = px[i]
    return img


# ------------------------------------------------------------------------------------- cube <-> equirectangular (UE)
# UE's TextureCompressorModule.cpp (5.9): a long-lat source becomes a cube through TransformSideToWorldSpace (D3D's
# face table, then Y/Z swapped into UE's Z-up world) and LookupLongLatFloat. In UE world axes that is:
#   u = (1 + atan2(X, -Y) / pi) / 2,  v = acos(Z) / pi        (Tools/hdri_sun.py uses the same)
# and per face, s, t in [-1, 1] across the texel grid (x right, y down):
#   0 +X: (1, -t, -s)   1 -X: (-1, -t, s)   2 +Y: (s, 1, t)   3 -Y: (s, -1, -t)   4 +Z: (s, -t, 1)   5 -Z: (-s, -t, -1)

def face_dir(face: int, s: float, t: float) -> tuple:
    return ((1.0, -t, -s), (-1.0, -t, s), (s, 1.0, t), (s, -1.0, -t), (s, -t, 1.0), (-s, -t, -1.0))[face]


def dir_to_face(x: float, y: float, z: float) -> tuple:
    """The inverse of face_dir: (face, s, t)."""
    ax, ay, az = abs(x), abs(y), abs(z)
    if ax >= ay and ax >= az:
        return (0, -z / ax, -y / ax) if x > 0 else (1, z / ax, -y / ax)
    if ay >= az:
        return (2, x / ay, z / ay) if y > 0 else (3, x / ay, -z / ay)
    return (4, x / az, -y / az) if z > 0 else (5, -x / az, -y / az)


def equirect_dir(u: float, v: float) -> tuple:
    """(u, v) in [0, 1] (v from the top) -> UE world direction."""
    th, ph = (2.0 * u - 1.0) * math.pi, v * math.pi
    return (math.sin(th) * math.sin(ph), -math.cos(th) * math.sin(ph), math.cos(ph))


def dir_to_equirect(x: float, y: float, z: float) -> tuple:
    n = math.sqrt(x * x + y * y + z * z) or 1.0
    return (1.0 + math.atan2(x, -y) / math.pi) / 2.0, math.acos(max(-1.0, min(1.0, z / n))) / math.pi


def equirect_from_cube(faces: list, n: int, w: int, h: int) -> list:
    """Six n x n faces (flat row-major (r, g, b) lists) -> a w x h equirectangular image, bilinear inside a face (the
    texel nearest a face edge is clamped: a half-texel seam, invisible at 512 texels a face)."""
    out = [None] * (w * h)
    lim = n - 1
    for py in range(h):
        v = (py + 0.5) / h
        for px in range(w):
            f, s, t = dir_to_face(*equirect_dir((px + 0.5) / w, v))
            fx = min(max((s + 1.0) * 0.5 * n - 0.5, 0.0), lim)
            fy = min(max((t + 1.0) * 0.5 * n - 0.5, 0.0), lim)
            x0, y0 = int(fx), int(fy)
            x1, y1 = min(x0 + 1, lim), min(y0 + 1, lim)
            ax, ay = fx - x0, fy - y0
            face = faces[f]
            p00, p10, p01, p11 = face[y0 * n + x0], face[y0 * n + x1], face[y1 * n + x0], face[y1 * n + x1]
            out[py * w + px] = tuple((p00[c] * (1 - ax) + p10[c] * ax) * (1 - ay) + (p01[c] * (1 - ax) + p11[c] * ax) * ay
                                     for c in range(3))
    return out


# ------------------------------------------------------------------------------------------------- Radiance .hdr
def _rgbe(r: float, g: float, b: float) -> tuple:
    v = max(r, g, b)
    if v < 1e-32:
        return 0, 0, 0, 0
    m, e = math.frexp(v)
    k = m * 256.0 / v
    return int(r * k), int(g * k), int(b * k), e + 128


def write_hdr(path, w: int, h: int, pixels: list) -> None:
    """Radiance RGBE, new-style run-length scanlines (what UE's importer and three's HDRLoader both read)."""
    out = bytearray(b"#?RADIANCE\n# WebShip: a Twinmotion HDRI sky\nFORMAT=32-bit_rle_rgbe\n\n")
    out += f"-Y {h} +X {w}\n".encode("ascii")
    rle = 8 <= w < 32768
    for y in range(h):
        row = [_rgbe(*pixels[y * w + x]) for x in range(w)]
        if not rle:
            out += bytes(c for p in row for c in p)
            continue
        out += bytes((2, 2, w >> 8, w & 255))
        for ch in range(4):
            data = [p[ch] for p in row]
            i = 0
            while i < w:
                j = i                                     # a run of >= 3 equal bytes
                while j < w and j - i < 127 and data[j] == data[i]:
                    j += 1
                if j - i >= 3:
                    out += bytes((128 + j - i, data[i]))
                    i = j
                    continue
                j = i                                     # else literals up to the next run of 3
                while j < w and j - i < 128 and not (j + 2 < w and data[j] == data[j + 1] == data[j + 2]):
                    j += 1
                out += bytes((j - i,)) + bytes(data[i:j])
                i = j
    Path(path).write_bytes(bytes(out))


# ------------------------------------------------------------------------------------------------------ the payload
def _fields(b: bytes) -> list:
    """One protobuf level, values left raw ((field, wire type, int | float | bytes)): tmfile.pb_parse would try to
    read the 1.5 MB of texture blocks as text and as messages."""
    out, i = [], 0
    while i < len(b):
        key, i = tmfile._varint(b, i)
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v, i = tmfile._varint(b, i)
        elif wt == 1:
            v = b[i:i + 8]
            i += 8
        elif wt == 5:
            v = b[i:i + 4]
            i += 4
        elif wt == 2:
            ln, i = tmfile._varint(b, i)
            v = b[i:i + ln]
            i += ln
        else:
            raise ValueError(f"wire type {wt}")
        if i > len(b):
            raise ValueError("truncated field")
        out.append((fn, wt, v))
    return out


def _f(fields, fn, default=None):
    return next((v for f, _w, v in fields if f == fn), default)


def _floats(raw, fmt: str, keys) -> list | None:
    if not isinstance(raw, bytes):
        return None
    m = _fields(raw)
    vals = [_f(m, k) for k in keys]
    if any(not isinstance(v, bytes) or len(v) != struct.calcsize(fmt) for v in vals):
        return None
    return [struct.unpack("<" + fmt, v)[0] for v in vals]


def parse_texture(raw: bytes) -> dict:
    t = _fields(_f(_fields(raw), 902, b""))
    return {"size": [_f(t, 1), _f(t, 2)], "format": _f(t, 3), "mips": _f(t, 4), "declared": _f(t, 5),
            "data": _f(t, 7, b"")}


def parse_payload(body: bytes) -> dict:
    """The decompressed TMDA body (tmfile.blob_body's "message") -> {"sky", "sky_no_sun": texture dicts, "source_size",
    "sun_direction", "sun_color", "average_color"}. Raises ValueError when it isn't an HDRI payload."""
    p = _fields(_f(_fields(_f(_fields(body), 1, b"")), 803, b""))
    if not p:
        raise ValueError("not an HDRI payload (no {1: {803: ...}})")
    src = _floats(_f(p, 2), "I", (1, 2))
    sun = _floats(_f(p, 3), "d", (1, 2, 3))
    return {"sky": parse_texture(_f(p, 1, b"")), "sky_no_sun": parse_texture(_f(p, 7, b"")) if _f(p, 7) else None,
            "source_size": src, "sun_direction": sun, "sun_color": _floats(_f(p, 4), "f", (1, 2, 3, 4)),
            "average_color": _floats(_f(p, 8), "f", (1, 2, 3, 4))}


PF_BC6H = 55


def cube_faces(tex: dict) -> tuple:
    """A texture record -> (face size, six decoded faces). The face size comes from the stored bytes, not from the
    declared size: Serre's says 1024 and stores 512 (6 x 512 x 512 x 1 byte)."""
    if tex.get("format") != PF_BC6H:
        raise ValueError(f"pixel format {tex.get('format')} (only 55, BC6H, is decoded)")
    data = tex["data"]
    n = int(math.isqrt(len(data) // 6))
    if n < 4 or n % 4 or 6 * n * n != len(data):
        raise ValueError(f"{len(data)} bytes are not six square BC6H faces")
    fb = n * n
    return n, [decode_bc6h(data[i * fb:(i + 1) * fb], n, n) for i in range(6)]


MAX_PIXELS = 16 * 1024 * 1024     # 8192 x 2048 at most: the size comes FROM the file, never trusted


def output_size(source_size, n: int, size: tuple | None = None) -> tuple:
    """(w, h) of the rebuilt image: `size` when given, else the source size the payload records when it is a sane 2 : 1
    (positive, at most MAX_PIXELS), else 4 face widths by 2. A 0 x 0 or absurd size never reaches the writer."""
    for cand in (size, source_size):
        if cand and len(cand) == 2:
            w, h = (int(c) for c in cand)
            if w > 0 and h > 0 and w * h <= MAX_PIXELS and (cand is size or w == 2 * h):
                return w, h
    return 4 * n, 2 * n


def payload_image(body: bytes, size: tuple | None = None) -> dict:
    """Decoded equirectangular sky: {"w", "h", "pixels", "face", "payload"} (size: output_size)."""
    pl = parse_payload(body)
    n, faces = cube_faces(pl["sky"])
    w, h = output_size(pl["source_size"], n, size)
    return {"w": w, "h": h, "pixels": equirect_from_cube(faces, n, w, h), "face": n, "faces": faces, "payload": pl}


def sun_info(direction, w: int, h: int, pixels: list | None = None) -> dict:
    """The <hdr>.json Tools/hdri_sun.py writes (u, v, elevation, azimuth, sun_yaw, sun_pitch, peak, size), from the
    sun direction Twinmotion stored; "measured" = the brightest texel of the upper half, as hdri_sun.py finds it."""
    def entry(u, v):
        x, y, z = equirect_dir(u, v)
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, z))))
        azimuth = math.degrees(math.atan2(y, x))          # UE yaw towards the sun
        return {"u": round(u, 4), "v": round(v, 4), "elevation": round(elevation, 1), "azimuth": round(azimuth, 1),
                "sun_yaw": round((azimuth + 180.0) % 360.0, 1), "sun_pitch": round(-elevation, 1)}
    out = {}
    if pixels:
        best, bi = -1.0, 0
        for i in range(w * (h // 2)):
            r, g, b = pixels[i]
            lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
            if lum > best:
                best, bi = lum, i
        out["measured"] = {**entry((bi % w + 0.5) / w, (bi // w + 0.5) / h), "peak": round(best, 1)}
    if direction and any(direction):
        out.update(entry(*dir_to_equirect(*direction)))
        out["sun_direction"] = [round(c, 6) for c in direction]
    elif "measured" in out:
        out.update({k: v for k, v in out["measured"].items() if k != "peak"})
    out["size"] = [w, h]
    return out


def angle_between(a, b) -> float:
    na = math.sqrt(sum(c * c for c in a)) or 1.0
    nb = math.sqrt(sum(c * c for c in b)) or 1.0
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (na * nb)))))


def mean_color(pixels: list, w: int, h: int, solid_angle: bool = True) -> list:
    """Mean of an equirect image; solid_angle weights each row by sin(polar angle) (a plain mean over-counts the
    poles)."""
    acc, tot = [0.0, 0.0, 0.0], 0.0
    for y in range(h):
        wt = math.sin((y + 0.5) / h * math.pi) if solid_angle else 1.0
        for x in range(w):
            p = pixels[y * w + x]
            for c in range(3):
                acc[c] += p[c] * wt
        tot += wt * w
    return [a / tot for a in acc]


# ------------------------------------------------------------------------------------------------ the settings
# Property names measured on Serre's media tracks (all on "Environment Resource"). What mHDRIMode's values mean is NOT
# measured (Serre: 0, nothing used): 1 = sky dome and 2 = backdrop is a guess, and whichever image reference is set
# decides when the number is something else.
SETTING_KEYS = ("mHDRIMode", "mSkyDomeHDRI", "mSkyDomeAngle", "mSkyDomeIntensity", "mSecondarySkyDomeIntensity",
                "mSkyLightSkydomeIntensityFactor", "mBackdropHDRI", "mBackdropAngle", "mBackdropIntensity",
                "mSecondaryBackdropIntensity", "mBackdropSize", "mBackdropOrigin", "mBackdropHeightOffset",
                "mBackdropProjectionOffset", "mBackdropProjectionTilt", "mBackdropLightingDistanceFactor",
                "mBackdropWeatherToggle", "mSkyLightBackdropIntensityFactor", "mHDRISunMatchingEnabled",
                "mSunHDRIIntensityFactor", "mSunHDRIColor", "mSunHDRITemperature", "mSunHDRIUseTemperature",
                "mSunHDRISourceAngle", "mSunHDRIRoughness")
MODE_KIND = {1: "sky_dome", 2: "backdrop"}
# hdri_exposure (UE manual exposure bias, EV) for an intensity of 1: the "day" preset's starting point, tuned on
# Serre_GRP01. Twinmotion's sky intensity multiplies the sky's radiance; an exposure bias of +1 EV doubles what the
# camera sees, so intensity k -> EXPOSURE_AT_1 + log2(k). A starting point like the presets' values, not a measurement.
EXPOSURE_AT_1 = 1.5


def _pick(v):
    """A setting that differs per image ({"by_media": {...}}) -> the value most images share (the viewport's own state
    is not stored by name)."""
    if isinstance(v, dict) and "by_media" in v:
        vals = list(v["by_media"].values())
        return max(vals, key=lambda x: sum(1 for y in vals if y == x)) if vals else None
    return v


def settings(inv: dict) -> dict:
    env = ((inv or {}).get("settings") or {}).get("environment") or {}
    return {k: _pick(env[k]) for k in SETTING_KEYS if k in env}


def in_use(s: dict) -> tuple:
    """(kind "sky_dome" | "backdrop" | None, the image reference {"ref", "guid"} | None, reason)."""
    mode = s.get("mHDRIMode")
    dome, back = s.get("mSkyDomeHDRI"), s.get("mBackdropHDRI")
    if not mode:
        return None, None, f"not used as the sky (mHDRIMode {mode})"
    kind = MODE_KIND.get(mode) or ("backdrop" if back and not dome else "sky_dome")
    ref = back if kind == "backdrop" else dome
    if not ref:
        ref = dome or back
        kind = "sky_dome" if ref is dome else "backdrop"
    if not ref:
        return None, None, f"mHDRIMode {mode} but no image referenced"
    return kind, ref, f"used as the {kind.replace('_', ' ')} (mHDRIMode {mode}{', mode value not verified' if mode not in MODE_KIND else ''})"


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name or "twinmotion_hdri").strip("._") or "twinmotion_hdri"


def extract(tm_path, inv: dict, out_dir, oodle=True, force: bool = False, size: tuple | None = None) -> dict:
    """The intake record {"mode", "kind", "name", "angle_deg", "intensity", "extracted", "reason", ...}; writes
    <out_dir>/<name>.hdr + .json when the scene uses an HDRI as its sky (or force). Never raises for a .tm that
    doesn't fit: the reason says what stopped it, and the lighting step keeps its preset."""
    try:
        return _extract(tm_path, inv, out_dir, oodle, force, size)
    except Exception as e:  # noqa: BLE001 - a malformed setting or a locked file: a reason in intake, never a failed step
        return {"extracted": None, "kind": None, "reason": f"not extracted ({type(e).__name__})"}


def _extract(tm_path, inv, out_dir, oodle, force, size) -> dict:
    s = settings(inv)
    kind, ref, reason = in_use(s)
    objs = (inv or {}).get("hdri_objects") or []
    if ref is None and force and objs:
        ref, kind = {"ref": objs[0]["name"], "guid": objs[0]["guid"]}, "sky_dome"
    angle = s.get("mBackdropAngle" if kind == "backdrop" else "mSkyDomeAngle") or 0.0
    inten = s.get("mBackdropIntensity" if kind == "backdrop" else "mSkyDomeIntensity")
    rec = {"mode": s.get("mHDRIMode"), "kind": kind, "name": (ref or {}).get("ref"), "angle_deg": angle,
           "intensity": inten, "sun_matching": s.get("mHDRISunMatchingEnabled"), "extracted": None, "reason": reason,
           "images": sorted({o["name"] for o in objs})}
    if kind == "backdrop":
        rec["backdrop"] = {k[9:]: s[k] for k in s if k.startswith("mBackdrop") and k != "mBackdropHDRI"}
        rec["note"] = "ground projection not reproduced: the image is used as a sky dome"
    if ref is None:
        return rec
    obj = next((o for o in objs if o["guid"] == ref.get("guid")), None) or \
        next((o for o in objs if o["name"] == ref.get("ref")), None)
    if obj is None or not obj.get("data"):
        rec["reason"] = "the referenced HDRI object has no embedded image"
        return rec
    try:
        body = data_blob_body(tm_path, obj["data"], oodle)
        img = payload_image(body, size)
    except ValueError as e:              # our own messages (format, sizes): no path in them
        rec["reason"] = f"not decoded ({e})"[:300]
        return rec
    except Exception as e:  # noqa: BLE001 - sqlite / OS errors carry the file path: the class only (intake.json)
        rec["reason"] = f"not decoded ({type(e).__name__})"
        return rec
    name = _safe_name(obj["name"])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    hdr = out / f"{name}.hdr"
    write_hdr(hdr, img["w"], img["h"], img["pixels"])
    pl = img["payload"]
    meta = sun_info(pl["sun_direction"], img["w"], img["h"], img["pixels"])
    meta.update({"source": "twinmotion", "name": obj["name"], "kind": kind, "angle_deg": angle, "intensity": inten,
                 "sun_color": pl["sun_color"], "average_color": pl["average_color"], "face": img["face"],
                 "settings": s})
    hdr.with_suffix(".json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    rec.update({"extracted": str(hdr), "size": [img["w"], img["h"]], "face": img["face"]})
    if "sun_direction" in meta and "measured" in meta:
        rec["sun_check_deg"] = round(angle_between(pl["sun_direction"], equirect_dir(meta["measured"]["u"],
                                                                                         meta["measured"]["v"])), 2)
    if ref is not None and rec["reason"].startswith("not used"):
        rec["reason"] += "; extracted on request"
    return rec


def data_blob_body(tm_path, data_ref: str, oodle=True) -> bytes:
    """"Embedded:<sha1>" -> the decompressed message of that DataBlobs row (parts joined in order)."""
    m = re.fullmatch(r"Embedded:([0-9A-Fa-f]{40})", data_ref or "")
    if not m:
        raise ValueError("not an embedded data reference")
    if oodle is True:
        oodle = tmfile._Oodle(tmfile.oodle_dll())
    con = tmfile._connect_ro(tm_path)
    try:
        rows = con.execute("select data from DataBlobs where hash = ? order by part", (m.group(1).upper(),)).fetchall()
    finally:
        con.close()
    if not rows:
        raise ValueError("the data blob is missing")
    kind, body = tmfile.blob_body(b"".join(bytes(r[0]) for r in rows), oodle or None)
    if kind == "compressed":
        raise ValueError("compressed and no Oodle DLL found")
    if kind != "message":
        raise ValueError("the data blob is not a message")
    return body


# the values a user may tune by hand after the intake: written only while absent or still what WebShip wrote last time
# (remembered under "twinmotion_auto"), so a re-run never undoes a hand-tuned exposure
TUNABLE = ("hdri_exposure", "hdri_sun_matching")
OWNED = ("hdri", "twinmotion_sky_angle_deg", "hdri_source", "twinmotion_auto")


def _rel(path, project_dir) -> str:
    """The .hdr as intake stores it: relative to the project folder when inside it (a moved or copied project keeps its
    sky; hdri.resolve_hdr turns it back), else as given."""
    if project_dir is None:
        return str(path)
    try:
        return Path(path).resolve().relative_to(Path(project_dir).resolve()).as_posix()
    except ValueError:
        return str(path)


def lighting_for(rec: dict, lighting: dict | None, project_dir=None) -> tuple:
    """(the intake "lighting" keys to set, or None, why). Set only when the HDRI is the sky, it was extracted, and the
    user chose no sky of their own: a preset ("preset") or an "hdri" WebShip did not write ("hdri_source"). The TUNABLE
    keys keep a hand-set value (see TUNABLE)."""
    lighting = lighting or {}
    if not rec.get("extracted") or not rec.get("kind") or rec.get("reason", "").startswith("not used"):
        return None, "no Twinmotion sky to use"
    if lighting.get("preset") or (lighting.get("hdri") and lighting.get("hdri_source") != "twinmotion"):
        return None, "the lighting already has a sky chosen by the user (preset or hdri): kept"
    inten = rec.get("intensity")
    ev = EXPOSURE_AT_1 + (math.log2(inten) if isinstance(inten, (int, float)) and inten > 0 else 0.0)
    want = {"hdri_exposure": round(min(max(ev, -4.0), 8.0), 2),
            "hdri_sun_matching": rec.get("sun_matching") is not False}
    before = lighting.get("twinmotion_auto") or {}
    auto, keys, kept = {}, {}, []
    for k, v in want.items():
        if k not in lighting or (k in before and lighting[k] == before[k]):
            keys[k] = auto[k] = v
        else:
            kept.append(k)                              # set by hand: left alone, and no longer WebShip's
    # the angle goes in its own key, not "hdri_rotation_deg" (the user's hand-set override, which outranks it):
    # hdri.rotation_for turns it into the sky's turn, lighting.sky_turn_args passes it only while this is the sky
    keys.update({"hdri": _rel(rec["extracted"], project_dir), "twinmotion_sky_angle_deg": float(rec.get("angle_deg") or 0.0),
                 "hdri_source": "twinmotion", "twinmotion_auto": auto})
    return keys, (f"Twinmotion {rec['kind'].replace('_', ' ')} {rec['name']}"
                  + (f" (kept your {', '.join(kept)})" if kept else ""))


def record(data: dict, inv: dict | None, tm_path, project_dir, oodle=True) -> dict | None:
    """Fill intake data in place: "twinmotion"."inventory"."hdri" (the record) and "lighting" (lighting_for). The
    inventory summary must already be in data (tm_intake and tm_survey both write it first). Returns the record."""
    tw = data.get("twinmotion")
    if not isinstance(tw, dict) or not isinstance(tw.get("inventory"), dict) or inv is None:
        return None
    rec = extract(tm_path, inv, Path(project_dir) / "WebShip" / "hdri", oodle)
    lighting = data.get("lighting") or {}
    keys, why = lighting_for(rec, lighting, project_dir)
    if keys:
        data.setdefault("lighting", {}).update(keys)
    elif lighting.get("hdri_source") == "twinmotion":
        # the sky this module set earlier is no longer the scene's: back to the default sky; a tunable value goes only
        # if it is still the one WebShip wrote
        auto = lighting.get("twinmotion_auto") or {}
        for k in TUNABLE:
            if k in auto and lighting.get(k) == auto[k]:
                lighting.pop(k, None)
        for k in OWNED:
            lighting.pop(k, None)
    rec["lighting"] = why
    tw["inventory"]["hdri"] = rec
    return rec
