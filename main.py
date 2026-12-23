#!/usr/bin/env python3
"""Grooming the evidence: one original picture, drawn by this program.

An orange tabby sits primly on the table beside a freshly knocked-over
red mug, eyes closed in bliss, licking its raised front paw clean --
except the paw is coffee-brown and dripping, there is a coffee
moustache around its muzzle, and its tail tip is still dipped in the
puddle. It clearly never touched that mug. Pure standard library: a
small supersampled rasterizer plus a PNG encoder, so the entry runs
anywhere python3 does. Output: $MAKEFUN_OUTPUT_DIR/entry.png
(1024x1024), falling back to /output.
"""

import math
import os
import struct
import zlib

SIZE = 1024
SS = 2  # supersample factor; shapes are drawn big, then box-averaged


def C(text):
    return (int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16))


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self, size=SIZE, ss=SS):
        self.size = size
        self.ss = ss
        self.w = size * ss
        self.rows = [bytearray(self.w * 3) for _ in range(self.w)]

    def span(self, y, x0, x1, color, alpha=255):
        if y < 0 or y >= self.w:
            return
        x0 = max(0, int(math.floor(x0)))
        x1 = min(self.w - 1, int(math.ceil(x1)))
        if x1 < x0:
            return
        row = self.rows[y]
        if alpha >= 255:
            row[x0 * 3:(x1 + 1) * 3] = bytes(color) * (x1 - x0 + 1)
        else:
            inv = 255 - alpha
            r, g, b = color
            for x in range(x0, x1 + 1):
                i = x * 3
                row[i] = (r * alpha + row[i] * inv) // 255
                row[i + 1] = (g * alpha + row[i + 1] * inv) // 255
                row[i + 2] = (b * alpha + row[i + 2] * inv) // 255

    def rect(self, x0, y0, x1, y1, color, alpha=255):
        s = self.ss
        for y in range(int(y0 * s), int(y1 * s)):
            self.span(y, x0 * s, x1 * s - 1, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255, rot=0.0):
        s = self.ss
        reach = max(rx, ry)
        cosr, sinr = math.cos(rot), math.sin(rot)
        for yy in range(int((cy - reach) * s), int((cy + reach) * s) + 1):
            dy = (yy + 0.5) / s - cy
            # solve the rotated-ellipse row extent numerically by
            # scanning the unrotated span when rot is small; general
            # case: sample the quadratic for x.
            # (a x + b)^2/rx^2 + (c x + d)^2/ry^2 = 1 with a=cosr etc.
            a, b = cosr, dy * sinr
            cc, d = -sinr, dy * cosr
            qa = a * a / (rx * rx) + cc * cc / (ry * ry)
            qb = 2 * (a * b / (rx * rx) + cc * d / (ry * ry))
            qc = b * b / (rx * rx) + d * d / (ry * ry) - 1
            disc = qb * qb - 4 * qa * qc
            if disc < 0:
                continue
            root = math.sqrt(disc)
            xa = cx + (-qb - root) / (2 * qa)
            xb = cx + (-qb + root) / (2 * qa)
            self.span(yy, xa * s, xb * s, color, alpha)

    def circle(self, cx, cy, r, color, alpha=255):
        self.ellipse(cx, cy, r, r, color, alpha)

    def polygon(self, pts, color, alpha=255):
        s = self.ss
        ys = [p[1] for p in pts]
        for yy in range(int(min(ys) * s), int(max(ys) * s) + 1):
            y = (yy + 0.5) / s
            xs = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(yy, xs[i] * s, xs[i + 1] * s, color, alpha)

    def line(self, x0, y0, x1, y1, width, color, alpha=255):
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(dist * 2))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                        width / 2, color, alpha)

    def curve(self, pts, width, color, alpha=255):
        """Quadratic-bezier-ish smooth path through control points."""
        # Catmull-Rom through pts
        p = [pts[0]] + list(pts) + [pts[-1]]
        for i in range(len(p) - 3):
            p0, p1, p2, p3 = p[i], p[i + 1], p[i + 2], p[i + 3]
            steps = 40
            prev = None
            for j in range(steps + 1):
                t = j / steps
                t2, t3 = t * t, t * t * t
                x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                           (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                           (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                           (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                           (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                if prev is not None:
                    self.line(prev[0], prev[1], x, y, width, color, alpha)
                prev = (x, y)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color, alpha=255):
        steps = 60
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            x, y = cx + rx * math.cos(a), cy + ry * math.sin(a)
            if prev is not None:
                self.line(prev[0], prev[1], x, y, width, color, alpha)
            prev = (x, y)

    def ring(self, cx, cy, rx, ry, width, color, alpha=255, rot=0.0):
        self.ellipse(cx, cy, rx, ry, color, alpha, rot)
        # punch the middle by caller overpainting; here approximate by
        # drawing inner ellipse in the same call is impossible, so ring
        # is used only where the centre is repainted afterwards.

    def to_png(self):
        s, size = self.ss, self.size
        raw = bytearray()
        for y in range(size):
            raw.append(0)
            rows = self.rows[y * s:(y + 1) * s]
            for x in range(size):
                for ch in range(3):
                    total = 0
                    for r in rows:
                        base = x * s * 3 + ch
                        for k in range(s):
                            total += r[base + k * 3]
                    raw.append(total // (s * s))

        def chunk(kind, data):
            out = struct.pack(">I", len(data)) + kind + data
            out += struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
            return out

        ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
                chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
                chunk(b"IEND", b""))


# -- palette -------------------------------------------------------------
INK = C("#5d3418")
WALL_TOP, WALL_BOT = C("#f9ecd4"), C("#f0d3a4")
TABLE, TABLE_D = C("#b57e4e"), C("#96653a")
FUR, FUR_D, FUR_L = C("#f09a3e"), C("#d97c26"), C("#f7b563")
CREAM = C("#fff3e0")
PINK, PINK_D = C("#f49bb4"), C("#e56b8c")
RED, RED_D, RED_L = C("#d63a2f"), C("#b02a20"), C("#ef6a5c")
COFFEE, COFFEE_L = C("#5a3418"), C("#7c4a22")
WHITE = C("#ffffff")


def outline_ellipse(cv, cx, cy, rx, ry, color=INK, width=7):
    cv.arc(cx, cy, rx, ry, 0, 2 * math.pi, width, color)


def draw():
    cv = Canvas()
    # wall with a soft vertical fall of morning light
    for i in range(32):
        cv.rect(0, i * 24, SIZE, (i + 1) * 24,
                mix(WALL_TOP, WALL_BOT, i / 31))
    cv.ellipse(180, 150, 420, 300, C("#fff6df"), alpha=90)
    # crooked picture frame: something bumped the wall, too
    cv.polygon([(742, 92), (952, 128), (930, 318), (722, 282)], INK)
    cv.polygon([(758, 112), (934, 144), (916, 298), (740, 264)],
               C("#cfe4e8"))
    cv.ellipse(838, 212, 62, 30, C("#7fb3c8"), rot=0.18)   # fish body
    cv.polygon([(892, 196), (916, 178), (912, 228)], C("#7fb3c8"))
    cv.circle(800, 204, 7, INK)
    # tabletop
    cv.rect(0, 738, SIZE, SIZE, TABLE)
    cv.rect(0, 738, SIZE, 756, C("#c98f5c"))
    for y in (820, 902, 976):
        cv.line(0, y, SIZE, y - 14, 5, TABLE_D, alpha=150)
    for x, y in ((120, 870), (880, 950), (520, 985)):
        cv.ellipse(x, y, 46, 9, TABLE_D, alpha=90)

    # coffee puddle first: it spreads from the mug toward the cat
    cv.ellipse(712, 888, 312, 64, COFFEE)
    cv.ellipse(690, 880, 258, 48, COFFEE_L)
    cv.ellipse(640, 872, 150, 30, C("#8f5a2b"))
    for x, y, r in ((430, 902, 17), (986, 852, 14), (520, 934, 11),
                    (905, 928, 19), (372, 862, 10)):
        cv.circle(x, y, r, COFFEE)
    cv.ellipse(600, 862, 90, 16, WHITE, alpha=55)  # wet sheen

    # soft shadows
    cv.ellipse(415, 892, 262, 44, C("#7a4c24"), alpha=110)
    cv.ellipse(822, 852, 150, 30, C("#7a4c24"), alpha=110)

    # tail curling along the table, tip still dipped in the puddle
    tail = [(585, 830), (705, 892), (818, 902), (885, 878)]
    cv.curve(tail, 78, INK)
    cv.curve(tail, 64, FUR)
    for x, y in ((695, 888), (775, 900)):
        cv.line(x, y - 30, x + 16, y + 28, 15, FUR_D)
    cv.circle(885, 878, 33, COFFEE)          # coffee-dipped tip
    cv.circle(872, 864, 12, COFFEE_L)
    cv.circle(898, 918, 9, COFFEE)          # drip off the tip

    # sitting body: wide haunches, upright chest
    cv.ellipse(410, 722, 238, 192, FUR)
    outline_ellipse(cv, 410, 722, 238, 192)
    cv.ellipse(410, 566, 182, 218, FUR)
    cv.ellipse(410, 612, 118, 168, CREAM)   # cream chest bib
    for x, y, rot in ((252, 660, 0.5), (568, 660, -0.5),
                      (238, 752, 0.35), (582, 752, -0.35)):
        cv.ellipse(x, y, 52, 15, FUR_D, rot=rot)   # flank stripes
    # hind paws peeking out either side
    for x in (212, 608):
        cv.ellipse(x, 884, 74, 34, FUR)
        outline_ellipse(cv, x, 884, 74, 34, width=6)
        for dx in (-26, 0, 26):
            cv.line(x + dx, 866, x + dx, 888, 6, INK)

    # grounded front leg, planted with great innocence
    cv.ellipse(326, 728, 46, 158, FUR)
    cv.arc(326, 728, 46, 158, math.pi * 0.55, math.pi * 1.5, 7, INK)
    cv.ellipse(326, 876, 58, 32, CREAM)
    outline_ellipse(cv, 326, 876, 58, 32, width=6)
    for dx in (-20, 4):
        cv.line(326 + dx, 860, 326 + dx, 884, 6, INK)

    # raised front leg, bent up to the mouth for a wash
    arm = [(512, 640), (572, 548), (562, 462)]
    cv.curve(arm, 96, INK)
    cv.curve(arm, 82, FUR)
    cv.line(540, 560, 584, 540, 14, FUR_D)  # arm stripe

    # ears
    for pts, inner in (
            ([(282, 252), (258, 96), (408, 178)],
             [(296, 222), (284, 136), (368, 182)]),
            ([(538, 252), (562, 96), (412, 178)],
             [(524, 222), (536, 136), (452, 182)])):
        cv.polygon(pts, FUR)
        cv.polygon(inner, PINK)
        cv.line(pts[0][0], pts[0][1], pts[1][0], pts[1][1], 8, INK)
        cv.line(pts[1][0], pts[1][1], pts[2][0], pts[2][1], 8, INK)

    # head
    cv.circle(410, 338, 172, FUR)
    outline_ellipse(cv, 410, 338, 172, 172)
    cv.ellipse(410, 428, 104, 70, CREAM)    # muzzle
    for x in (362, 410, 458):               # forehead stripes
        cv.line(x, 182, x + (x - 410) // 6, 232, 15, FUR_D)
    for x, y, rot in ((268, 392, 0.25), (552, 392, -0.25),
                      (282, 448, 0.45), (538, 448, -0.45)):
        cv.ellipse(x, y, 40, 11, FUR_D, rot=rot)   # cheek stripes

    # the coffee moustache: the evidence is on its face
    cv.ellipse(352, 446, 44, 21, COFFEE, alpha=228, rot=0.35)
    cv.ellipse(468, 446, 44, 21, COFFEE, alpha=228, rot=-0.35)
    cv.ellipse(410, 470, 32, 15, COFFEE, alpha=190)
    cv.circle(338, 432, 10, COFFEE_L)
    cv.circle(484, 434, 9, COFFEE_L)
    cv.circle(452, 492, 8, COFFEE)          # drip on the chin
    cv.ellipse(392, 640, 26, 15, COFFEE, alpha=170, rot=0.4)
    cv.ellipse(448, 700, 18, 11, COFFEE, alpha=150, rot=-0.3)

    # blissfully closed eyes: nothing to see here
    for x in (332, 488):
        cv.arc(x, 344, 44, 34, math.pi * 1.08, math.pi * 1.92, 12, INK)
    cv.line(300, 292, 356, 282, 9, FUR_D)   # serene brows
    cv.line(464, 282, 520, 292, 9, FUR_D)
    # nose and small contented mouth
    cv.polygon([(392, 402), (428, 402), (410, 424)], PINK_D)
    cv.arc(392, 424, 19, 15, 0.15 * math.pi, 0.95 * math.pi, 7, INK)
    cv.arc(428, 424, 19, 15, 0.05 * math.pi, 0.85 * math.pi, 7, INK)
    # whiskers, unbothered
    for x0, y0, x1, y1 in ((300, 420, 168, 398), (302, 448, 176, 456),
                            (520, 420, 640, 396), (518, 448, 632, 452)):
        cv.line(x0, y0, x1, y1, 5, C("#a8763e"), alpha=200)

    # the raised paw, coffee-brown and dripping, being licked clean
    cv.ellipse(556, 420, 62, 54, FUR, rot=-0.3)
    outline_ellipse(cv, 556, 420, 62, 54, width=7)
    cv.ellipse(560, 448, 56, 34, COFFEE, rot=-0.25)   # soaked underside
    cv.ellipse(540, 428, 30, 18, COFFEE_L, rot=-0.3)
    for x, y in ((522, 392), (556, 380), (590, 394)):
        cv.line(x, y, x + 4, y + 26, 6, INK)          # toe lines
    cv.circle(556, 502, 10, COFFEE)                   # falling drips
    cv.polygon([(548, 478), (564, 478), (556, 498)], COFFEE)
    cv.circle(630, 552, 8, COFFEE)
    cv.polygon([(623, 532), (637, 532), (630, 549)], COFFEE)
    # tongue, hard at work on the evidence
    cv.line(448, 456, 506, 444, 25, PINK)
    cv.ellipse(512, 442, 21, 14, PINK_D, rot=-0.2)
    cv.line(458, 456, 502, 446, 5, PINK_D, alpha=160)

    # the mug, on its side, mouth toward the cat
    cv.arc(918, 706, 58, 72, -1.25, 1.65, 30, RED_D)  # handle
    cv.arc(918, 706, 58, 72, -1.25, 1.65, 19, RED)
    cv.polygon([(726, 682), (902, 656), (920, 806), (742, 836)], RED)
    cv.line(726, 682, 902, 656, 8, INK)
    cv.line(742, 836, 920, 806, 8, INK)
    cv.line(902, 656, 920, 806, 8, INK)
    cv.polygon([(748, 700), (788, 694), (800, 820), (762, 826)],
               RED_L, alpha=170)                      # glaze highlight
    cv.circle(848, 742, 37, CREAM)                    # emblem
    cv.ellipse(848, 742, 19, 26, COFFEE, rot=0.5)     # coffee bean
    cv.arc(848, 742, 9, 24, -1.2, 1.9, 6, CREAM)
    # open mouth of the mug, coffee still inside the rim
    cv.ellipse(732, 759, 42, 80, CREAM, rot=0.10)
    outline_ellipse(cv, 732, 759, 42, 80, width=7)
    cv.ellipse(734, 762, 30, 66, COFFEE, rot=0.10)
    cv.ellipse(728, 716, 16, 30, COFFEE_L, rot=0.10)
    # last of the coffee running out onto the table
    cv.polygon([(706, 800), (742, 812), (716, 872), (664, 866)], COFFEE)
    cv.circle(688, 884, 26, COFFEE)

    # steam curling off the spill: freshly knocked over
    for x, y in ((668, 800), (716, 656)):
        cv.curve([(x, y), (x - 22, y - 52), (x + 20, y - 104),
                  (x - 8, y - 156)], 11, WHITE, alpha=120)
    return cv


def main():
    png = draw().to_png()
    # gate self-check: whole PNG, 1024x1024, at most 1 MiB
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height = struct.unpack(">II", png[16:24])
    assert (width, height) == (SIZE, SIZE), f"{width}x{height}"
    assert len(png) <= 1024 * 1024, f"{len(png)} bytes over 1 MiB"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "entry.png"), "wb") as f:
        f.write(png)


if __name__ == "__main__":
    main()
