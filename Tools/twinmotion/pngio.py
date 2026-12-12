"""Minimal PNG writer / reader (stdlib only: zlib + struct) for the Twinmotion driver's screenshots and reference crops.

An image here is (width, height, rgb) with rgb = bytes of width*height*3, rows top to bottom. The writer emits 8-bit
RGB, filter 0 (none). The reader takes what this writer and common tools write: 8-bit, colour type 2 (RGB) or 6 (RGBA,
alpha dropped), non-interlaced, every row filter (0-4). Anything else raises ValueError: the reference crops are ours.
"""

from __future__ import annotations

import struct
import zlib

SIG = b"\x89PNG\r\n\x1a\n"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def encode(width: int, height: int, rgb: bytes, level: int = 6) -> bytes:
    stride = width * 3
    if len(rgb) != stride * height:
        raise ValueError(f"rgb is {len(rgb)} bytes, expected {stride * height} for {width}x{height}")
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(height))
    return (SIG + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(raw, level)) + _chunk(b"IEND", b""))


def write(path, width: int, height: int, rgb: bytes) -> str:
    with open(path, "wb") as f:
        f.write(encode(width, height, rgb))
    return str(path)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode(data: bytes) -> tuple[int, int, bytes]:
    if data[:8] != SIG:
        raise ValueError("not a PNG")
    i, idat, ihdr = 8, [], None
    while i < len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        body = data[i + 8:i + 8 + n]
        i += 12 + n
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if not ihdr:
        raise ValueError("PNG without IHDR")
    w, h, depth, ctype, _comp, _filt, interlace = ihdr
    if depth != 8 or ctype not in (2, 6) or interlace:
        raise ValueError(f"unsupported PNG (depth {depth}, colour type {ctype}, interlace {interlace})")
    bpp = 3 if ctype == 2 else 4
    stride = w * bpp
    raw = zlib.decompress(b"".join(idat))
    out = bytearray()
    prev = bytearray(stride)
    pos = 0
    for _y in range(h):
        f = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 0xFF
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif f == 3:
            for x in range(stride):
                left = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif f == 4:
            for x in range(stride):
                left = line[x - bpp] if x >= bpp else 0
                up_left = prev[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + _paeth(left, prev[x], up_left)) & 0xFF
        elif f != 0:
            raise ValueError(f"bad PNG row filter {f}")
        out += line
        prev = line
    if bpp == 4:
        rgb = bytearray(w * h * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = out[0::4], out[1::4], out[2::4]
        return w, h, bytes(rgb)
    return w, h, bytes(out)


def read(path) -> tuple[int, int, bytes]:
    with open(path, "rb") as f:
        return decode(f.read())


def bgra_to_rgb(bgra: bytes) -> bytes:
    """32-bit BGRA (GetDIBits) -> packed RGB, by slicing (fast enough for a 4K frame in pure Python)."""
    n = len(bgra) // 4
    rgb = bytearray(n * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    return bytes(rgb)


def crop(width: int, height: int, rgb: bytes, x: int, y: int, w: int, h: int) -> tuple[int, int, bytes]:
    """The part of an image inside (x, y, w, h), clamped to the image."""
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(width, x + w), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return 0, 0, b""
    rows = [rgb[(yy * width + x0) * 3:(yy * width + x1) * 3] for yy in range(y0, y1)]
    return x1 - x0, y1 - y0, b"".join(rows)


def mean_abs_diff(a: bytes, b: bytes) -> float:
    """Mean absolute difference per channel (0-255) of two same-size RGB buffers; 255 when sizes differ."""
    if len(a) != len(b) or not a:
        return 255.0
    return sum(abs(p - q) for p, q in zip(a, b)) / len(a)
