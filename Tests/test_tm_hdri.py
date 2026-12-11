"""Twinmotion HDRI sky (webship/tm_hdri.py, plan item 9 of Docs/TWINMOTION_FIDELITY.md), no Unreal. Run with the engine
Python:

    python Tests/test_tm_hdri.py

The payload is built the way Serre_GRP01's was measured: a TMDA data blob holding {1: {803: {1: {902: texture},
2: source size, 3: sun direction, 4: sun colour, 7: {902: texture}, 8: average colour}}}, the texture being six square
BC6H faces in UE's face order. A small BC6H encoder (mode 11 only: one subset, 10-bit endpoints) writes known pixels;
the decoder must give them back. The decoder's other 13 modes are pinned by real blocks from Serre's sky (CC0 Poly
Haven image data) whose decoded values were checked against Pillow's independent BC6H decoder (8-bit, at most 1 off).
The real .tm is never read here.
"""

import json
import math
import os
import sqlite3
import struct
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))
sys.path.insert(0, str(ROOT / "Tools"))

os.environ["WEBSHIP_OODLE_DLL"] = "none"      # every synthetic blob is uncompressed

from webship import tm_hdri as th, tmfile  # noqa: E402
import hdri_sun  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


# ---------------------------------------------------------------------------------------------- BC6H mode 11 encoder
def half_bits(v: float) -> int:
    return struct.unpack("<H", struct.pack("<e", v))[0]


def finish(q: int) -> int:                     # 10-bit endpoint -> the half bits the decoder interpolates from
    return th._unquantize(q, 10)


def best_q(h: int) -> int:
    return min(range(1024), key=lambda q: abs(((finish(q) * 31) >> 6) - h))


def encode_block(px: list) -> bytes:
    """16 (r, g, b) floats -> a mode-11 BC6H block (two 10-bit endpoints, 4-bit indices)."""
    hs = [[half_bits(p[c]) for c in range(3)] for p in px]
    # the two texels farthest apart are the ends of the line (a per-channel min / max would pair the low end of a
    # falling channel with the low end of a rising one)
    lo, hi = max(((p, q) for p in hs for q in hs), key=lambda pq: sum((pq[0][c] - pq[1][c]) ** 2 for c in range(3)))
    e0, e1 = [best_q(lo[c]) for c in range(3)], [best_q(hi[c]) for c in range(3)]
    a, b = [finish(q) for q in e0], [finish(q) for q in e1]

    def err(i, h):
        w = th.W4[i]
        return sum(abs((((a[c] * (64 - w) + b[c] * w + 32) >> 6) * 31 >> 6) - h[c]) for c in range(3))
    idx = [min(range(16), key=lambda i: err(i, h)) for h in hs]
    if idx[0] >= 8:                            # texel 0's index has 3 bits: swap the ends (W4 is symmetric)
        e0, e1 = e1, e0
        idx = [15 - i for i in idx]
    x, pos, e = 3, 5, (e0, e1)                 # mode bits 00011
    for ep, ch, bit in th.LAYOUT[11]:
        x |= ((e[ep][ch] >> bit) & 1) << pos
        pos += 1
    pos = 65
    for i, v in enumerate(idx):
        nb = 3 if i == 0 else 4
        x |= v << pos
        pos += nb
    return x.to_bytes(16, "little")


def encode_image(pixels: list, w: int, h: int) -> bytes:
    out = bytearray()
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            out += encode_block([pixels[(by + i // 4) * w + bx + i % 4] for i in range(16)])
    return bytes(out)


def close(a, b, rel=0.06, abs_=0.004):
    return all(abs(x - y) <= abs_ + rel * max(abs(x), abs(y)) for x, y in zip(a, b))


# ---------------------------------------------------------------------------------------------- BC6H
def test_gradient_round_trip():
    w, h = 8, 4
    # one ramp through the image, each channel inside one power-of-two range: BC6H interpolates half-float BITS, which
    # are linear in the value only within such a range, and one subset stores one line. So this ramp is representable
    # and the round trip tests the codec, not BC6H's own loss (independent or range-crossing ramps would)
    ramp = [(y * w + x) / (w * h - 1) for y in range(h) for x in range(w)]
    grad = [(0.52 + 0.46 * t, 0.27 + 0.21 * t, 1.9 - 0.85 * t) for t in ramp]
    data = encode_image(grad, w, h)
    check("bc6h: 8x4 = two blocks", len(data) == 32, len(data))
    back = th.decode_bc6h(data, w, h)
    # 4 %: a block spans 87 % of the ramp in 16 index steps, so half a step is up to ~2.6 % of a channel's value here
    bad = [(i, grad[i], back[i]) for i in range(w * h) if not close(grad[i], back[i], 0.04, 0.0)]
    check("bc6h: 8x4 gradient round trip (4 %)", not bad, bad[:3])
    check("bc6h: mode 11 recognised", th.MODE_OF[data[0] & 31] == 11)
    check("bc6h: a reserved mode decodes black", th.decode_block(bytes([0b10011]) + b"\xff" * 15) == [(0.0, 0.0, 0.0)] * 16)


# real Serre blocks, one per mode seen there (mode 14 does not occur): (mode, block, texel 0, texel 15)
GOLDEN = [
    (1, "60afd4a0f32288203e0f4e9b6ccbb9a5", (0.09143, 0.23669, 0.53711), (0.09058, 0.23889, 0.5415)),
    (2, "8185165a39acc0a29424843d60232fbb", (0.06348, 0.07434, 0.07434), (0.28271, 0.20105, 0.17932)),
    (3, "225c9e1dff22004104c1b9f1e57ecab7", (0.07239, 0.19312, 0.44751), (0.07458, 0.19385, 0.45093)),
    (4, "e6db9d1d2fe0830708c0b89806c3e8ef", (0.07214, 0.19006, 0.44434), (0.073, 0.19067, 0.44531)),
    (5, "cadb72ff15be3c24bad11463712d5f51", (0.07013, 0.07715, 0.10211), (0.06781, 0.0766, 0.10333)),
    (6, "ae155a7859e894618c41913e99f4adcb", (0.04703, 0.06027, 0.08832), (0.05597, 0.06995, 0.09644)),
    (7, "528baeb85ab0f4329b08c45cc6642cc5", (0.07159, 0.08795, 0.08038), (0.21716, 0.19958, 0.19958)),
    (8, "566cb1cbd677478eb55a2c027198efb3", (0.10132, 0.10449, 0.13574), (0.06439, 0.07623, 0.10651)),
    (9, "da6cb6e7ca4b1216761c585bbdd555c5", (0.14661, 0.20764, 0.32617), (0.10333, 0.10333, 0.12164)),
    (10, "9edb8e3dfd10e410b10ddefb19230388", (0.7085, 0.95068, 1.38574), (0.15942, 0.17651, 0.19348)),
    (11, "033deda0a36e39e144343046746bb87f", (0.85156, 0.65039, 0.50098), (0.75195, 0.57568, 0.46582)),
    (12, "c75b9e23476080ff66ca44da25b74694", (0.07135, 0.19373, 0.45605), (0.07434, 0.19592, 0.45459)),
    (13, "ab4060a54690400275eb94ec74a95587", (0.10468, 0.27148, 0.59521), (0.10614, 0.27441, 0.60107)),
]


# modes 12-14 (one subset, endpoint 1 a signed delta) packed by pack_single below and checked against Pillow's BC6H
# decoder when written (8-bit, at most 1 off; endpoints chosen inside 0..1 so no channel clips): mode 14 never occurs
# in Serre's sky, so this is its only independent check
SYNTH = [
    (12, "0764b881a7c534e2705e3c1af8d6b492", (0.13953, 0.33179, 0.76904), (0.43359, 0.18982, 0.49976)),
    (13, "0b4884d9c6935319715e3c1af8d6b492", (0.13904, 0.40649, 0.69141), (0.20654, 0.29419, 0.80371)),
    (14, "0f32a4303a139df2705e3c1af8d6b492", (0.16223, 0.4292, 0.83154), (0.16248, 0.42871, 0.83252)),
]
SYNTH_ENDPOINTS = {12: ((800, 880, 960), (980, 790, 900)), 13: ((1600, 1800, 1900), (1720, 1700, 1950)),
                   14: ((26000, 29000, 31000), (26007, 28992, 31005))}
SYNTH_INDEX = [i % 8 if i == 0 else (i * 7) % 16 for i in range(16)]


def pack_single(mode, e0, e1, idx) -> bytes:
    """A one-subset block (modes 11-14): endpoint 1 stored as a delta in the transformed modes."""
    tr, epb, db = th._INFO[mode]
    stored1 = [((e1[c] - e0[c]) & ((1 << db[c]) - 1)) if tr else e1[c] for c in range(3)]
    x, pos, e = {11: 3, 12: 7, 13: 11, 14: 15}[mode], 5, (e0, stored1)
    for ep, ch, bit in th.LAYOUT[mode]:
        x |= ((e[ep][ch] >> bit) & 1) << pos
        pos += 1
    pos = 65
    for i, v in enumerate(idx):
        x |= v << pos
        pos += 3 if i == 0 else 4
    return x.to_bytes(16, "little")


def test_modes_12_to_14_round_trip():
    for mode, hexs, t0, t15 in SYNTH:
        e0, e1 = SYNTH_ENDPOINTS[mode]
        blk = pack_single(mode, e0, e1, SYNTH_INDEX)
        check(f"bc6h: mode {mode} packs to its golden block", blk.hex() == hexs, blk.hex())
        epb = th._INFO[mode][1]
        a, b = [th._unquantize(v, epb) for v in e0], [th._unquantize(v, epb) for v in e1]
        want = []
        for i in SYNTH_INDEX:                       # the interpolation, written out again from the spec
            w = th.W4[i]
            want.append(tuple(th._HALF[(((a[c] * (64 - w) + b[c] * w + 32) >> 6) * 31) >> 6] for c in range(3)))
        got = th.decode_block(blk)
        check(f"bc6h: mode {mode} round trip exact", got == want, (got[:2], want[:2]))
        check(f"bc6h: mode {mode} matches the Pillow-checked values", close(got[0], t0, 0.0, 6e-5)
              and close(got[15], t15, 0.0, 6e-5), (got[0], got[15]))


def test_every_mode_golden():
    for mode, hexs, t0, t15 in GOLDEN:
        blk = bytes.fromhex(hexs)
        m = th.MODE_OF.get(blk[0] & 3 if blk[0] & 3 < 2 else blk[0] & 31)
        px = th.decode_block(blk)
        ok = m == mode and close(px[0], t0, 0.0, 6e-5) and close(px[15], t15, 0.0, 6e-5)
        check(f"bc6h: mode {mode} golden block", ok, (m, px[0], px[15]))


# ---------------------------------------------------------------------------------------------- mapping, .hdr
def test_mapping_round_trips():
    worst = 0.0
    for f in range(6):
        for s, t in ((-0.7, 0.3), (0.2, -0.9), (0.5, 0.5)):
            d = th.face_dir(f, s, t)
            f2, s2, t2 = th.dir_to_face(*d)
            worst = max(worst, abs(s - s2) + abs(t - t2) + (f != f2))
    check("cube: face_dir / dir_to_face invert", worst < 1e-9, worst)
    u, v = th.dir_to_equirect(*th.equirect_dir(0.6, 0.36))
    check("equirect: dir <-> uv", abs(u - 0.6) < 1e-9 and abs(v - 0.36) < 1e-9, (u, v))
    # UE's convention (Tools/hdri_sun.py): u = 0.5 looks along -Y, the top row is +Z
    x, y, z = th.equirect_dir(0.5, 0.5)
    check("equirect: u 0.5 = -Y", abs(x) < 1e-9 and abs(y + 1) < 1e-9 and abs(z) < 1e-9, (x, y, z))
    check("cube: +Z face is up", th.dir_to_face(0, 0, 1)[0] == 4 and th.dir_to_face(0, -1, 0)[0] == 3)


def test_output_size_is_capped():
    check("size: the payload's 2:1 source size", th.output_size([2048, 1024], 512) == (2048, 1024))
    check("size: 0 x 0 -> 4n x 2n", th.output_size([0, 0], 512) == (2048, 1024))
    check("size: absurd -> 4n x 2n", th.output_size([1 << 20, 1 << 19], 16) == (64, 32))
    check("size: not 2:1 -> 4n x 2n", th.output_size([300, 7], 16) == (64, 32))
    check("size: none recorded -> 4n x 2n", th.output_size(None, 16) == (64, 32))
    check("size: an explicit size wins, if sane", th.output_size([2048, 1024], 16, (40, 20)) == (40, 20)
          and th.output_size([2048, 1024], 16, (0, 0)) == (2048, 1024))


def test_hdr_written_and_read_back():
    w, h = 40, 20
    px = [(0.01 * x, 0.5 if y < 10 else 0.25, 3.0 if (x, y) == (7, 3) else 0.1) for y in range(h) for x in range(w)]
    p = Path(tempfile.mkdtemp()) / "t.hdr"
    th.write_hdr(p, w, h, px)
    rw, rh, rows = hdri_sun.read_hdr(p)
    worst = 0.0
    for y in range(h):
        r, g, b, e = rows[y]
        for x in range(w):
            back = [c * 2.0 ** (e[x] - 136) for c in (r[x], g[x], b[x])] if e[x] else [0.0] * 3
            want = px[y * w + x]
            worst = max(worst, max(abs(a - b_) / max(max(want), 1e-3) for a, b_ in zip(back, want)))
    check("hdr: RLE scanlines read back by hdri_sun.read_hdr", (rw, rh) == (w, h) and worst < 0.01, (rw, rh, worst))


# ---------------------------------------------------------------------------------------------- synthetic .tm
def vint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def f_var(fn, v):
    return vint(fn << 3) + vint(v)


def f_f32(fn, v):
    return vint(fn << 3 | 5) + struct.pack("<f", v)


def f_i32(fn, v):
    return vint(fn << 3 | 5) + struct.pack("<I", v)


def f_f64(fn, v):
    return vint(fn << 3 | 1) + struct.pack("<d", v)


def f_len(fn, b):
    b = b.encode() if isinstance(b, str) else b
    return vint(fn << 3 | 2) + vint(len(b)) + b


def gref(g):
    return f_len(1, uuid.UUID(g).bytes if g else b"\x00" * 16)


def obj(cid, guid, name="", own=b"", parents=()):
    inner = f_len(1000, f_len(1, "") + f_len(2, gref(guid)) + f_len(4, name))
    for pid, pbody in parents:
        inner += f_len(pid, pbody)
    return f_len(1, f_len(cid, inner + f_len(cid, own)))


def blob(message, magic=b"TMBL"):
    body = b"\x00" + vint(len(message)) + message
    head = b"\x08\x46\x10\x0f\x18\x00"
    return magic + bytes([len(head)]) + head + vint(len(body)) + body


def g(n):
    return f"{n:08x}-0000-4000-8000-000000000000"


ENV, HDRI, HDRI2, IMG = g(1), g(2), g(3), g(4)
SHA = "AB" * 20
SUN = [0.534487, -0.729053, 0.427557]
N = 16                                          # face size of the synthetic cube


def sky_value(d):
    """A sky with a sun: brighter up, a 400x disk within 8 degrees of SUN."""
    if th.angle_between(d, SUN) < 8.0:
        return (400.0, 390.0, 360.0)
    k = 0.5 + 0.5 * d[2]
    return (0.2 + 0.3 * k, 0.3 + 0.4 * k, 0.5 + 0.6 * k)


def texture(fmt=55, n=N):
    faces = b""
    for f in range(6):
        px = []
        for y in range(n):
            for x in range(n):
                d = th.face_dir(f, (x + 0.5) / n * 2 - 1, (y + 0.5) / n * 2 - 1)
                px.append(sky_value(d))
        faces += encode_image(px, n, n)
    size = 2 * n
    t = f_var(1, size) + f_var(2, size) + f_var(3, fmt) + f_var(4, 1) + f_var(5, 2 * len(faces)) + \
        f_len(6, vint(2 * len(faces))) + f_len(7, faces)
    return f_len(902, t)


def payload(fmt=55, src=(64, 32)):
    p = f_len(1, texture(fmt)) + f_len(2, f_i32(1, src[0]) + f_i32(2, src[1])) + \
        f_len(3, f_f64(1, SUN[0]) + f_f64(2, SUN[1]) + f_f64(3, SUN[2])) + \
        f_len(4, f_f32(1, 0.97) + f_f32(2, 1.0) + f_f32(3, 0.91) + f_f32(4, 2e-5)) + f_f32(5, 3.8) + f_f32(6, 0.57) + \
        f_len(7, texture(fmt)) + f_len(8, f_f32(1, 0.76) + f_f32(2, 0.91) + f_f32(3, 1.07) + f_f32(4, 1.0))
    return f_len(1, f_len(803, p))


def track_and_value(tid, vid, prop, value_msg):
    track = obj(1114, tid, own=f_len(1, gref(ENV)) + f_len(2, prop) + f_var(3, 7),
                parents=[(1137, f_var(1, 1) + f_len(2, gref(vid)))])
    value = obj(1112, vid, own=f_f32(1, 0.0) + f_len(2, value_msg))
    return [(tid, track), (vid, value)]


def make_tm(mode=1, ref=HDRI, fmt=55, src=(64, 32), angle_value=None) -> Path:
    rows, tracks, n = [], [], [100]
    for prop, val in (("mHDRIMode", f_var(4, mode)), ("mSkyDomeHDRI", f_len(22, gref(ref))),
                      ("mBackdropHDRI", f_len(22, gref(None))),
                      ("mSkyDomeAngle", angle_value if angle_value is not None else f_f32(12, 30.0)),
                      ("mSkyDomeIntensity", f_f32(12, 2.0)), ("mHDRISunMatchingEnabled", f_var(3, 1))):
        tid, vid = g(n[0] + 1), g(n[0] + 2)
        n[0] += 2
        rows += track_and_value(tid, vid, prop, val)
        tracks.append(tid)
    rows.append((ENV, obj(1027, ENV, "Environment Resource")))
    embedded = f_len(2, f_len(1, f_len(2, f_len(1, "Embedded:" + SHA))))
    rows.append((HDRI, obj(1028, HDRI, "beach_2k", own=embedded)))
    rows.append((HDRI2, obj(1028, HDRI2, "beach_2k", own=embedded)))      # Serre imports its HDRI twice
    rows.append((IMG, obj(1062, IMG, "Image1", parents=[(1134, f_len(2, f_i32(1, 1920) + f_i32(2, 1080))),
                                                         (1135, b"".join(f_len(1, gref(t)) for t in tracks))])))
    p = Path(tempfile.mkdtemp()) / "scene.tm"
    con = sqlite3.connect(p)
    con.execute("create table ObjectBlobs (guid text, part integer, data blob)")
    con.execute("create table DataBlobs (hash text, part integer, data blob)")
    for guid, msg in rows:
        con.execute("insert into ObjectBlobs values (?, 0, ?)", (guid, blob(msg)))
    data = blob(payload(fmt, src), b"TMDA")
    con.execute("insert into DataBlobs values (?, 0, ?)", (SHA, data[:100]))        # stored in two parts
    con.execute("insert into DataBlobs values (?, 1, ?)", (SHA, data[100:]))
    con.commit()
    con.close()
    return p


def test_inventory_names_the_hdri_objects():
    inv = tmfile.inventory(make_tm(), oodle=False)
    objs = inv["hdri_objects"]
    check("inv: two hdri objects with their data blob", len(objs) == 2 and all(o["data"] == "Embedded:" + SHA for o in objs),
          objs)
    ref = inv["settings"]["environment"]["mSkyDomeHDRI"]
    check("inv: a reference keeps its guid", ref == {"ref": "beach_2k", "guid": HDRI.replace("-", "")}, ref)


def test_extract_used_sky():
    tm = make_tm()
    inv = tmfile.inventory(tm, oodle=False)
    out = Path(tempfile.mkdtemp())
    rec = th.extract(tm, inv, out, oodle=False)
    check("extract: kind sky dome", rec["kind"] == "sky_dome" and rec["name"] == "beach_2k", rec)
    check("extract: settings", rec["angle_deg"] == 30.0 and rec["intensity"] == 2.0 and rec["mode"] == 1, rec)
    hdr = out / "beach_2k.hdr"
    check("extract: .hdr written at the source size", rec["extracted"] == str(hdr) and hdr.is_file()
          and rec["size"] == [64, 32] and rec["face"] == N, rec)
    meta = json.loads(hdr.with_suffix(".json").read_text(encoding="utf-8"))
    u, v = th.dir_to_equirect(*SUN)
    check("sidecar: hdri_sun.py keys from the stored sun", abs(meta["u"] - u) < 1e-3 and abs(meta["v"] - v) < 1e-3
          and {"sun_yaw", "sun_pitch", "elevation", "azimuth", "size"} <= set(meta), meta)
    check("sidecar: sun pitch = -elevation", abs(meta["sun_pitch"] + math.degrees(math.asin(SUN[2]))) < 0.1, meta)
    check("extract: brightest texel within 8 deg of the stored sun", rec.get("sun_check_deg", 99) < 8.0, rec)
    # the .hdr itself: hdri_sun.py's own search lands on the same sun
    w, h, rows = hdri_sun.read_hdr(hdr)
    best, bu, bv = -1, 0, 0
    for y in range(h // 2):
        r, gg, b, e = rows[y]
        for x in range(w):
            lum = (r[x] + gg[x] + b[x]) * 2.0 ** (e[x] - 136) if e[x] else 0
            if lum > best:
                best, bu, bv = lum, x, y
    d = th.equirect_dir((bu + 0.5) / w, (bv + 0.5) / h)
    check("hdr: its brightest pixel is the sun", th.angle_between(d, SUN) < 8.0, (bu, bv, th.angle_between(d, SUN)))
    # the sky (not the sun) comes back within the encoder's error: a texel straight up
    up = th.decode_bc6h(th.parse_payload(th.data_blob_body(tm, "Embedded:" + SHA, False))["sky"]["data"][4 * N * N:5 * N * N],
                        N, N)[(N // 2) * N + N // 2]
    check("payload: the +Z face is the zenith sky", close(up, sky_value((0.0, 0.0, 1.0)), 0.08), up)


def test_lighting_from_record():
    tm = make_tm()
    inv = tmfile.inventory(tm, oodle=False)
    rec = th.extract(tm, inv, Path(tempfile.mkdtemp()), oodle=False)
    keys, why = th.lighting_for(rec, {"bake": "final"})
    check("lighting: hdri + exposure from intensity + the Twinmotion angle (not the hand-set key)", keys == {
        "hdri": rec["extracted"], "hdri_exposure": 2.5, "twinmotion_sky_angle_deg": 30.0, "hdri_sun_matching": True,
        "hdri_source": "twinmotion", "twinmotion_auto": {"hdri_exposure": 2.5, "hdri_sun_matching": True}},
        (keys, why))
    # a hand-tuned exposure survives a re-run; an untouched auto value is refreshed
    tuned = {**keys, "hdri_exposure": 3.2}
    k2, why2 = th.lighting_for(rec, tuned)
    check("lighting: a hand-tuned exposure is kept", "hdri_exposure" not in k2 and "hdri_exposure" not in k2["twinmotion_auto"]
          and "kept your hdri_exposure" in why2, (k2, why2))
    k3, _ = th.lighting_for(rec, {**keys, "hdri_sun_matching": False})
    check("lighting: a hand-set sun matching is kept", "hdri_sun_matching" not in k3, k3)
    stale = {**keys, "hdri_exposure": 1.0, "twinmotion_auto": {"hdri_exposure": 1.0, "hdri_sun_matching": True}}
    k4, _ = th.lighting_for(rec, stale)
    check("lighting: WebShip's own earlier value is refreshed", k4["hdri_exposure"] == 2.5, k4)
    check("lighting: a preset is kept", th.lighting_for(rec, {"preset": "day", "hdri": "x.hdr"})[0] is None)
    check("lighting: the user's own hdri is kept", th.lighting_for(rec, {"hdri": "C:/sky.hdr"})[0] is None)
    check("lighting: its own earlier sky is replaced",
          th.lighting_for(rec, {"hdri": "old.hdr", "hdri_source": "twinmotion"})[0] is not None)


def test_record_in_intake():
    tm = make_tm()
    inv = tmfile.inventory(tm, oodle=False)
    proj = Path(tempfile.mkdtemp())
    data = {"twinmotion": {"path": str(tm), "inventory": tmfile.inventory_summary(inv)}, "lighting": {"bake": "fast"}}
    rec = th.record(data, inv, tm, proj, oodle=False)
    h = data["twinmotion"]["inventory"]["hdri"]
    check("record: intake inventory hdri", h is rec and h["extracted"] == str(proj / "WebShip" / "hdri" / "beach_2k.hdr")
          and h["images"] == ["beach_2k"], h)
    check("record: lighting set, the .hdr relative to the project", data["lighting"]["hdri"] == "WebShip/hdri/beach_2k.hdr"
          and data["lighting"]["bake"] == "fast"
          and data["lighting"]["twinmotion_sky_angle_deg"] == 30.0 and "hdri_rotation_deg" not in data["lighting"],
          data["lighting"])
    # re-run with a hand-tuned exposure: kept
    data["lighting"]["hdri_exposure"] = 3.2
    th.record(data, inv, tm, proj, oodle=False)
    check("record: a hand-tuned exposure survives a re-run", data["lighting"]["hdri_exposure"] == 3.2, data["lighting"])
    del data["lighting"]["hdri_exposure"]
    th.record(data, inv, tm, proj, oodle=False)
    # the scene no longer uses its HDRI: the sky WebShip set goes, the user's other keys stay
    tm0 = make_tm(mode=0)
    inv0 = tmfile.inventory(tm0, oodle=False)
    data["twinmotion"]["inventory"] = tmfile.inventory_summary(inv0)
    rec0 = th.record(data, inv0, tm0, proj, oodle=False)
    check("record: mode 0 extracts nothing", rec0["extracted"] is None and rec0["reason"].startswith("not used"), rec0)
    check("record: its own sky removed", data["lighting"] == {"bake": "fast"}, data["lighting"])


def test_unused_and_undecodable():
    tm = make_tm(mode=0)
    inv = tmfile.inventory(tm, oodle=False)
    out = Path(tempfile.mkdtemp())
    rec = th.extract(tm, inv, out, oodle=False)
    check("unused: nothing written", rec["extracted"] is None and not list(out.iterdir()), rec)
    forced = th.extract(tm, inv, out, oodle=False, force=True)
    check("unused: force extracts, lighting refuses", forced["extracted"] and th.lighting_for(forced, {})[0] is None,
          forced)
    tm7 = make_tm(fmt=7)                                       # DXT5: not decoded
    inv7 = tmfile.inventory(tm7, oodle=False)
    out7 = Path(tempfile.mkdtemp())
    rec7 = th.extract(tm7, inv7, out7, oodle=False)
    check("format 7: reason, no file, no lighting", rec7["extracted"] is None and "pixel format 7" in rec7["reason"]
          and not list(out7.iterdir()) and th.lighting_for(rec7, {})[0] is None, rec7)
    tm0 = make_tm(src=(0, 0))                                   # a 0 x 0 source size: the face size decides
    rec0 = th.extract(tm0, tmfile.inventory(tm0, oodle=False), Path(tempfile.mkdtemp()), oodle=False)
    check("0 x 0 source: 4n x 2n, a real file", rec0["size"] == [4 * N, 2 * N] and Path(rec0["extracted"]).stat().st_size > 1000,
          rec0)
    bad = tmfile.inventory(make_tm(), oodle=False)
    bad["settings"]["environment"]["mHDRIMode"] = {"weird": [1, 2]}    # a malformed setting: a reason, never a raise
    recb = th.extract(make_tm(), bad, Path(tempfile.mkdtemp()), oodle=False)
    check("malformed setting: a reason", recb["extracted"] is None and "not extracted" in recb["reason"], recb)
    tmx = make_tm(ref=g(99))                                   # a reference to an object that isn't an HDRI
    recx = th.extract(tmx, tmfile.inventory(tmx, oodle=False), Path(tempfile.mkdtemp()), oodle=False)
    check("dangling reference: by name, else a reason", recx["extracted"] is None or recx["name"] == "beach_2k", recx)


def test_one_rotation_precedence():
    """hdri.rotation_for is the one place that decides the sky's turn: hand-set > the Twinmotion angle (only while the
    Twinmotion HDRI is the sky: lighting.sky_turn_args) > the sun-alignment turn from the HDRI's sidecar > 0. And with
    Twinmotion's sun matching on, sun.resolve leaves the sun to the image (no date aim)."""
    from unittest import mock
    sys.modules.setdefault("unreal", mock.MagicMock())
    from webship import hdri, lighting, sun
    tm = make_tm()
    inv = tmfile.inventory(tm, oodle=False)
    out = Path(tempfile.mkdtemp())
    rec = th.extract(tm, inv, out, oodle=False)
    hdr = rec["extracted"]
    side = hdri.sidecar(hdr)
    aim = (-30.0, (side["azimuth"] + 180.0 + 40.0) % 360.0)       # a sun 40 deg further round than the image's
    check("turn: hand-set wins", hdri.rotation_for(hdr, 12.0, aim, 30.0)[0] == 12.0)
    check("turn: Twinmotion angle next (-angle)", hdri.rotation_for(hdr, None, aim, 30.0)[0] == -30.0)
    check("turn: then the sun alignment, from the extraction's sidecar",
          abs(hdri.rotation_for(hdr, None, aim, None)[0] - 40.0) < 0.01, hdri.rotation_for(hdr, None, aim, None))
    check("turn: else 0", hdri.rotation_for(hdr, None, None, None)[0] == 0.0)
    keys, _ = th.lighting_for(rec, {})
    args = lighting.sky_turn_args({**keys, "aim_sun": True, "sun_pitch": -30.0, "sun_yaw": aim[1]})
    check("sky_turn_args: the Twinmotion angle while its sky is used", args["twinmotion_angle"] == 30.0
          and args["rotation_deg"] is None, args)
    user = lighting.sky_turn_args({**keys, "sun_source": "user", "aim_sun": True, "sun_pitch": -30.0, "sun_yaw": aim[1]})
    check("sky_turn_args: a hand-aimed sun beats the Twinmotion angle (the sky follows it)",
          user["twinmotion_angle"] is None and user["aim"] is not None
          and abs(hdri.rotation_for(hdr, **user)[0] - 40.0) < 0.01, user)
    check("hdri_applies: baked, any sky", lighting.hdri_applies({"hdri": "x.hdr"}, dynamic=False))
    check("hdri_applies: dynamic exterior, the Twinmotion sky", lighting.hdri_applies(keys, dynamic=True))
    check("hdri_applies: dynamic exterior, a preset sky too (the panel's Lighting card)",
          lighting.hdri_applies({"hdri": "x.hdr", "preset": "day"}, dynamic=True))
    check("hdri_applies: no hdri = the engine sky, baked or dynamic",
          not lighting.hdri_applies({}, dynamic=True) and not lighting.hdri_applies({"hdri": None}, dynamic=False))
    proj = Path(tempfile.mkdtemp())
    (proj / "WebShip" / "hdri").mkdir(parents=True)
    (proj / "WebShip" / "hdri" / "a.hdr").write_bytes(b"#?RADIANCE")
    check("resolve_hdr: relative = the project's own file", hdri.resolve_hdr("WebShip/hdri/a.hdr", str(proj))
          == os.path.join(str(proj), "WebShip/hdri/a.hdr"))
    check("resolve_hdr: else a preset in Templates/HDRI", hdri.resolve_hdr("x.hdr", str(proj)).endswith(
        os.path.join("Templates", "HDRI", "x.hdr")))
    check("resolve_hdr: absolute stays, True is the default sky", hdri.resolve_hdr("C:/a.hdr", str(proj)) == "C:/a.hdr"
          and hdri.resolve_hdr(True, str(proj)) is None)
    other = lighting.sky_turn_args({**keys, "hdri_source": None})
    check("sky_turn_args: no Twinmotion angle for another sky", other["twinmotion_angle"] is None, other)
    r = sun.resolve(keys, {"scene_environment": {"mDate": "2016-07-20T10:30:00",
                                                 "mCoordinates": {"latitude": 48.0, "longitude": 2.0}}})
    check("sun: matching on -> the image's sun, not the date's", r == {"sun_source": "twinmotion_hdri", "aim_sun": False}, r)
    r2 = sun.resolve({**keys, "hdri_sun_matching": False},
                     {"scene_environment": {"mDate": "2016-07-20T10:30:00",
                                            "mCoordinates": {"latitude": 48.0, "longitude": 2.0}}})
    check("sun: matching off -> the date's sun", r2.get("sun_source") == "twinmotion" and r2.get("aim_sun"), r2)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'all passed'}")
    sys.exit(1 if failures else 0)
