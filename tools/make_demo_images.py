"""Draws the synthetic demo trays in data/images/demo/ (pure Python, no PIL). Re-run to regenerate."""
import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "images" / "demo"
BG, DARK, METAL = (172, 196, 202), (112, 118, 126), (214, 219, 224)


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(bytes(BG) * (w * h))
        for y in range(h):  # soft vertical gradient
            f = 1 - 0.08 * y / h
            for x in range(0, w, 1):
                i = 3 * (y * w + x)
                self.px[i:i + 3] = bytes(int(c * f) for c in BG)

    def disc(self, cx, cy, r, col):
        for y in range(max(0, int(cy - r)), min(self.h, int(cy + r) + 1)):
            dy = y - cy
            dx = math.sqrt(max(0.0, r * r - dy * dy))
            x0, x1 = max(0, int(cx - dx)), min(self.w - 1, int(cx + dx))
            if x1 >= x0:
                i = 3 * (y * self.w + x0)
                self.px[i:i + 3 * (x1 - x0 + 1)] = bytes(col) * (x1 - x0 + 1)

    def path(self, pts, r, col):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = max(1, int(math.hypot(x1 - x0, y1 - y0) / 2))
            for k in range(n + 1):
                self.disc(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n, r, col)

    def stroke(self, pts, r):
        self.path(pts, r + 3, DARK)
        self.path(pts, r, METAL)

    def save(self, path):
        raw = b"".join(b"\x00" + bytes(self.px[3 * y * self.w: 3 * (y + 1) * self.w]) for y in range(self.h))
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                         + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def curve(a, b, bulge, n=24):
    (x0, y0), (x1, y1) = a, b
    nx, ny = -(y1 - y0), x1 - x0
    L = math.hypot(nx, ny) or 1
    return [(x0 + (x1 - x0) * t + nx / L * bulge * math.sin(math.pi * t),
             y0 + (y1 - y0) * t + ny / L * bulge * math.sin(math.pi * t)) for t in (i / n for i in range(n + 1))]


def thumb_forceps(c, base, tip_a, tip_b):
    """Two arms joined at `base`, opening towards the tips (tips may coincide = closed)."""
    for tip, s in ((tip_a, 1), (tip_b, -1)):
        mid = ((base[0] + tip[0]) / 2, (base[1] + tip[1]) / 2)
        c.stroke(curve(base, mid, 14 * s) + curve(mid, tip, 4 * s)[1:], 7)
    c.disc(base[0], base[1], 11, DARK)
    c.disc(base[0], base[1], 8, METAL)


def ring_forceps(c, handle, tip, spread=70):
    """Ring-handled forceps: two rings around `handle`, shanks crossing at a box joint, jaws to `tip`."""
    hx, hy = handle
    dx, dy = tip[0] - hx, tip[1] - hy
    L = math.hypot(dx, dy)
    ux, uy, nx, ny = dx / L, dy / L, -dy / L, dx / L
    joint = (hx + ux * L * 0.62, hy + uy * L * 0.62)
    for s in (1, -1):
        ring = (hx + nx * spread * 0.55 * s, hy + ny * spread * 0.55 * s)
        start = (ring[0] + ux * 30, ring[1] + uy * 30)
        c.stroke([start, joint], 6)
        circ = [(ring[0] + 30 * math.cos(t / 30 * 2 * math.pi), ring[1] + 30 * math.sin(t / 30 * 2 * math.pi)) for t in range(31)]
        c.stroke(circ, 5)
    c.stroke([joint, tip], 7)
    c.disc(joint[0], joint[1], 12, DARK)
    c.disc(joint[0], joint[1], 9, METAL)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    c = Canvas(1200, 900)
    thumb_forceps(c, (230, 160), (1030, 300), (930, 520))      # open
    thumb_forceps(c, (180, 760), (930, 480), (920, 840))       # open, mirrored
    c.save(OUT / "2_thumb_forceps.png")

    c = Canvas(1200, 900)
    thumb_forceps(c, (200, 200), (980, 330), (980, 330))       # closed: tips coincide
    ring_forceps(c, (260, 640), (1040, 700))
    ring_forceps(c, (700, 120), (1080, 820), spread=64)
    c.save(OUT / "3_mixed_tray.png")

    c = Canvas(1200, 900)
    for i in range(4):                                          # packed, partially overlapping
        thumb_forceps(c, (180 + i * 30, 200 + i * 120), (1000 + i * 15, 260 + i * 110), (960 + i * 12, 330 + i * 110))
    c.save(OUT / "4_packed_thumb.png")
    print("wrote", sorted(p.name for p in OUT.glob("*.png")))


if __name__ == "__main__":
    main()
