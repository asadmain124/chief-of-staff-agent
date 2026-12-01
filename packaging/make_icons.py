#!/usr/bin/env python3
"""Draw the app icon with the standard library only and write icon.png, icon.ico and (on a Mac) icon.icns.

The mark: a dark rounded tile with three separate bars, one per sealed role.
Run: python packaging/make_icons.py
"""
from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent / "icons"
BG = (27, 42, 74)                                         # deep navy
BARS = [((0.25, 0.33, 0.75, 0.43), (94, 162, 255)),       # x0, y0, x1, y1 as fractions; colour
        ((0.25, 0.47, 0.66, 0.57), (72, 199, 142)),
        ((0.25, 0.61, 0.56, 0.71), (255, 196, 84))]


def _rounded_rect_cover(px: float, py: float, x0, y0, x1, y1, r) -> float:
    """Coverage (0..1) of the pixel centred at (px, py) by a rounded rectangle, with a one-pixel soft edge."""
    cx = min(max(px, x0 + r), x1 - r)
    cy = min(max(py, y0 + r), y1 - r)
    d = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5 - r
    return max(0.0, min(1.0, 0.5 - d))


def draw(size: int) -> bytes:
    s = float(size)
    pad = s * 0.08                       # macOS icons leave a margin around the tile
    tile = (pad, pad, s - pad, s - pad, s * 0.19)
    bars = [((x0 * s, y0 * s, x1 * s, y1 * s, (y1 - y0) * s / 2), col) for (x0, y0, x1, y1), col in BARS]
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            a = _rounded_rect_cover(px, py, *tile)
            if a == 0.0:
                rows += b"\0\0\0\0"
                continue
            r, g, b = BG
            for rect, col in bars:
                c = _rounded_rect_cover(px, py, *rect)
                if c:
                    r, g, b = (r + (col[0] - r) * c, g + (col[1] - g) * c, b + (col[2] - b) * c)
            rows += bytes((int(r), int(g), int(b), int(a * 255)))
    return _png(size, size, bytes(rows))


def _png(w: int, h: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _ico(pngs: dict[int, bytes]) -> bytes:
    """Windows .ico holding PNG images (supported since Windows Vista)."""
    sizes = sorted(pngs)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries, blobs = b"", b""
    for n in sizes:
        data = pngs[n]
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    return header + entries + blobs


def main() -> int:
    OUT.mkdir(exist_ok=True)
    cache: dict[int, bytes] = {}

    def png(n: int) -> bytes:
        if n not in cache:
            cache[n] = draw(n)
        return cache[n]

    (OUT / "icon.png").write_bytes(png(512))
    (OUT / "icon.ico").write_bytes(_ico({n: png(n) for n in (16, 24, 32, 48, 64, 128, 256)}))
    if sys.platform == "darwin" and shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "icon.iconset"
            iconset.mkdir()
            for n in (16, 32, 128, 256, 512):
                (iconset / f"icon_{n}x{n}.png").write_bytes(png(n))
                (iconset / f"icon_{n}x{n}@2x.png").write_bytes(png(n * 2))
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(OUT / "icon.icns")], check=True)
    print("\n".join(str(p) for p in sorted(OUT.iterdir())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
