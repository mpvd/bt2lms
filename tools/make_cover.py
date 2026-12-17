"""Renders app/static/favicon.svg's shapes to cover.png (pure Python, no dependencies).
Usage: python3 tools/make_cover.py <out.png> [size in px, default 300]"""
import math, struct, sys, zlib

N = int(sys.argv[2]) if len(sys.argv) > 2 else 300
SS = 3 if N <= 300 else 2
K = N * SS / 64.0

def rrect(x, y, x0, y0, x1, y1, r):
    dx = max(x0 + r - x, 0, x - (x1 - r)); dy = max(y0 + r - y, 0, y - (y1 - r))
    return x0 <= x <= x1 and y0 <= y <= y1 and dx * dx + dy * dy <= r * r

def circ(x, y, cx, cy, r): return (x - cx) ** 2 + (y - cy) ** 2 <= r * r

def arc(x, y, p0, p1, r, w=3.2):
    (x0, y0), (x1, y1) = p0, p1
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2; half = math.hypot(x1 - x0, y1 - y0) / 2
    cx = mx - math.sqrt(r * r - half * half)           # centre left of the chord (sweep clockwise)
    d = math.hypot(x - cx, y - my)
    if abs(d - r) <= w / 2 and x >= cx and abs(y - my) <= half * r / r:
        return True
    return circ(x, y, x0, y0, w / 2) or circ(x, y, x1, y1, w / 2)

def px(x, y):
    if not rrect(x, y, 4, 4, 60, 60, 12): return (0, 0, 0, 0)
    t = (y - 4) / 56; bg = (int(61 + (29 - 61) * t), int(174 + (127 - 174) * t), int(233 + (184 - 233) * t))
    W, B = (252, 252, 252), (29, 127, 184)
    if arc(x, y, (41, 25), (41, 39), 10) or arc(x, y, (46.5, 20), (46.5, 44), 17): return W + (255,)
    if rrect(x, y, 15, 16, 35, 48, 4):
        if circ(x, y, 25, 38, 2.2): return W + (255,)
        if circ(x, y, 25, 38, 6) or circ(x, y, 25, 24.5, 3): return B + (255,)
        return W + (255,)
    return bg + (255,)

rows = bytearray()
for j in range(N):
    rows.append(0)
    for i in range(N):
        acc = [0, 0, 0, 0]
        for b in range(SS):
            for a in range(SS):
                p = px((i * SS + a + .5) / K, (j * SS + b + .5) / K)
                for c in range(3): acc[c] += p[c] * p[3]
                acc[3] += p[3]
        n = SS * SS
        rows += bytes([acc[0] // acc[3] if acc[3] else 0, acc[1] // acc[3] if acc[3] else 0,
                       acc[2] // acc[3] if acc[3] else 0, acc[3] // n])
def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
open(sys.argv[1], "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", N, N, 8, 6, 0, 0, 0))
                              + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))
