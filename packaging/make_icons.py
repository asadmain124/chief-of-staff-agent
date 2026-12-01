#!/usr/bin/env python3
"""Draw the app icon with the standard library only: icon.png, icon.ico, icon.icns (on a Mac) and the SVGs.

The geometry lives in packaging/brand/mark.py (see packaging/brand/design-philosophy.md).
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "brand"))
import mark  # noqa: E402

OUT = HERE / "icons"
INK = (21, 21, 27)
ARC = (244, 244, 246)
DOT = (124, 124, 240)
TILE_RADIUS = 23.0          # grid units, matches mark.svg()


def _clamp(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def _tile_distance(x: float, y: float) -> float:
    r = TILE_RADIUS
    cx = min(max(x, r), 100 - r)
    cy = min(max(y, r), 100 - r)
    return ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 - r


def draw(size: int, pad: float) -> bytes:
    """`pad` is the empty margin around the tile, as a fraction of the canvas (macOS icons use about 10%)."""
    tile_px = size * (1 - 2 * pad)
    unit = tile_px / 100.0                     # pixels per grid unit
    off = size * pad
    rows = bytearray()
    for py in range(size):
        rows.append(0)
        gy = (py + 0.5 - off) / unit
        for px in range(size):
            gx = (px + 0.5 - off) / unit
            a = _clamp(0.5 - _tile_distance(gx, gy) * unit)
            if a == 0.0:
                rows += b"\0\0\0\0"
                continue
            r, g, b = INK
            c = _clamp(0.5 - mark.arc_distance(gx, gy) * unit)
            if c:
                r, g, b = r + (ARC[0] - r) * c, g + (ARC[1] - g) * c, b + (ARC[2] - b) * c
            d = _clamp(0.5 - mark.dot_distance(gx, gy) * unit)
            if d:
                r, g, b = r + (DOT[0] - r) * d, g + (DOT[1] - g) * d, b + (DOT[2] - b) * d
            rows += bytes((int(r + 0.5), int(g + 0.5), int(b + 0.5), int(a * 255 + 0.5)))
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
    mac: dict[int, bytes] = {}

    def mac_png(n: int) -> bytes:
        if n not in mac:
            mac[n] = draw(n, pad=0.1)
        return mac[n]

    (OUT / "icon.png").write_bytes(mac_png(512))
    # Windows and small sizes: the tile fills more of the square, and tiny sizes skip the margin entirely.
    (OUT / "icon.ico").write_bytes(_ico({n: draw(n, pad=0.0 if n <= 32 else 0.03) for n in (16, 24, 32, 48, 64, 128, 256)}))
    if sys.platform == "darwin" and shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "icon.iconset"
            iconset.mkdir()
            for n in (16, 32, 128, 256, 512):
                (iconset / f"icon_{n}x{n}.png").write_bytes(mac_png(n))
                (iconset / f"icon_{n}x{n}@2x.png").write_bytes(mac_png(n * 2))
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(OUT / "icon.icns")], check=True)
    brand = HERE / "brand"
    (brand / "mark.svg").write_text(mark.svg(), encoding="utf-8")
    (brand / "mark-on-light.svg").write_text(mark.svg(tile=False, arc="#15151b"), encoding="utf-8")
    (brand / "mark-on-dark.svg").write_text(mark.svg(tile=False), encoding="utf-8")
    public = HERE.parent / "frontend" / "public"
    public.mkdir(exist_ok=True)
    (public / "favicon.svg").write_text(mark.svg(), encoding="utf-8")
    print("\n".join(str(p) for p in sorted(OUT.iterdir())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
