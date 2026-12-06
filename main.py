"""World News front page for Saturday, 5 December 2026.

Draws a complete one-page newspaper front page (masthead, snapshot strip,
four illustrated hero scenes, an annotated world map and sixteen regional
dispatch cards) into a 1024 x 1024 RGB canvas and writes it as a PNG to
/output/entry.png. Pure Python standard library: the canvas is a bytearray,
text is rasterised from the embedded subset fonts in font_data.py, and the
PNG is encoded with zlib. No network, no files read, deterministic output.
"""

import base64
import math
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import font_data

W = 1024
H = 1024

PAPER = (247, 243, 234)
INK = (18, 18, 22)
SOFT_INK = (52, 52, 58)
BAND = (12, 12, 16)
RED = (178, 28, 32)
NAVY = (16, 32, 64)
STEEL = (90, 100, 112)
CARD_BG = (255, 254, 250)
STRIP_BG = (233, 228, 216)
HAIRLINE = (196, 188, 172)

CHIP_COLORS = {
    "CONFIRMED": (22, 96, 52),
    "REPORTED": (24, 70, 140),
    "OFFICIAL": (96, 60, 140),
    "CLAIM": (168, 92, 12),
}


def new_canvas():
    buf = bytearray(W * H * 3)
    fill_rect(buf, 0, 0, W, H, PAPER)
    return buf


def set_px(buf, x, y, color):
    if 0 <= x < W and 0 <= y < H:
        i = (y * W + x) * 3
        buf[i] = color[0]
        buf[i + 1] = color[1]
        buf[i + 2] = color[2]


def fill_rect(buf, x, y, w, h, color):
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = min(W, int(x) + int(w))
    y1 = min(H, int(y) + int(h))
    if x1 <= x0 or y1 <= y0:
        return
    row = bytes(color) * (x1 - x0)
    for yy in range(y0, y1):
        i = (yy * W + x0) * 3
        buf[i:i + len(row)] = row


def fill_poly(buf, pts, color):
    """Scanline polygon fill using the nonzero winding rule."""
    fill_polys(buf, [pts], color)


def fill_polys(buf, polys, color):
    """Fill several contours in ONE winding pass, so holes stay holes."""
    edges = []
    y_lo = H - 1
    y_hi = 0
    for pts in polys:
        if len(pts) < 3:
            continue
        ys = [p[1] for p in pts]
        y_lo = min(y_lo, int(math.floor(min(ys))))
        y_hi = max(y_hi, int(math.ceil(max(ys))))
        n = len(pts)
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            if y0 != y1:
                edges.append((x0, y0, x1, y1))
    if not edges:
        return
    y_lo = max(0, y_lo)
    y_hi = min(H - 1, y_hi)
    r, g, b = color
    for yy in range(y_lo, y_hi + 1):
        yc = yy + 0.5
        hits = []
        for (x0, y0, x1, y1) in edges:
            if (y0 <= yc < y1) or (y1 <= yc < y0):
                t = (yc - y0) / (y1 - y0)
                hits.append((x0 + t * (x1 - x0), 1 if y1 > y0 else -1))
        if not hits:
            continue
        hits.sort()
        wind = 0
        start = None
        for (hx, d) in hits:
            if wind == 0 and start is None:
                start = hx
            wind += d
            if wind == 0 and start is not None:
                xa = max(0, int(math.floor(start)))
                xb = min(W - 1, int(math.ceil(hx)) - 1)
                for xx in range(xa, xb + 1):
                    i = (yy * W + xx) * 3
                    buf[i] = r
                    buf[i + 1] = g
                    buf[i + 2] = b
                start = None


def fill_circle(buf, cx, cy, rad, color):
    r, g, b = color
    y_lo = max(0, int(cy - rad))
    y_hi = min(H - 1, int(cy + rad))
    for yy in range(y_lo, y_hi + 1):
        dy = yy + 0.5 - cy
        rem = rad * rad - dy * dy
        if rem < 0:
            continue
        dx = math.sqrt(rem)
        xa = max(0, int(math.ceil(cx - dx)))
        xb = min(W - 1, int(math.floor(cx + dx)))
        for xx in range(xa, xb + 1):
            i = (yy * W + xx) * 3
            buf[i] = r
            buf[i + 1] = g
            buf[i + 2] = b


def draw_line(buf, x0, y0, x1, y1, color, width=2):
    steps = max(1, int(max(abs(x1 - x0), abs(y1 - y0))))
    rad = max(0.6, width / 2.0)
    for s in range(steps + 1):
        t = s / steps
        fill_circle(buf, x0 + t * (x1 - x0), y0 + t * (y1 - y0), rad, color)


def rect_outline(buf, x, y, w, h, color, width=2):
    fill_rect(buf, x, y, w, width, color)
    fill_rect(buf, x, y + h - width, w, width, color)
    fill_rect(buf, x, y, width, h, color)
    fill_rect(buf, x + w - width, y, width, h, color)


def lcg_points(seed, count, x0, y0, x1, y1):
    """Deterministic pseudo-random points (fixed seed, stable across runs)."""
    pts = []
    state = seed & 0x7FFFFFFF
    for _ in range(count):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        fx = state / 2147483648.0
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        fy = state / 2147483648.0
        pts.append((x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)))
    return pts


# ---------------------------------------------------------------------------
# Minimal TrueType renderer: parses the embedded subset fonts from memory,
# flattens glyph outlines to polygons and fills them on the canvas.
# ---------------------------------------------------------------------------

def _u16(data, off):
    return struct.unpack_from(">H", data, off)[0]


def _i16(data, off):
    return struct.unpack_from(">h", data, off)[0]


def _u32(data, off):
    return struct.unpack_from(">I", data, off)[0]


class Font:
    def __init__(self, data):
        self.data = data
        tables = {}
        num = _u16(data, 4)
        for i in range(num):
            off = 12 + i * 16
            tag = data[off:off + 4].decode("latin-1")
            tables[tag] = (_u32(data, off + 8), _u32(data, off + 12))
        self.tables = tables
        head = tables["head"][0]
        self.units_per_em = _u16(data, head + 18)
        self.loc_format = _i16(data, head + 50)
        hhea = tables["hhea"][0]
        self.ascent = _i16(data, hhea + 4)
        self.num_h_metrics = _u16(data, hhea + 34)
        maxp = tables["maxp"][0]
        self.num_glyphs = _u16(data, maxp + 4)
        self.cmap = self._parse_cmap()
        self.advances = self._parse_hmtx()
        self._outline_cache = {}

    def _parse_cmap(self):
        data = self.data
        off = self.tables["cmap"][0]
        n = _u16(data, off + 2)
        fmt4 = None
        fmt12 = None
        for i in range(n):
            sub = off + _u32(data, off + 8 + i * 8)
            fmt = _u16(data, sub)
            if fmt == 4 and fmt4 is None:
                fmt4 = sub
            elif fmt == 12 and fmt12 is None:
                fmt12 = sub
        mapping = {}
        if fmt12 is not None:
            groups = _u32(data, fmt12 + 12)
            for g in range(groups):
                go = fmt12 + 16 + g * 12
                start = _u32(data, go)
                end = _u32(data, go + 4)
                base = _u32(data, go + 8)
                for cp in range(start, end + 1):
                    mapping[cp] = base + (cp - start)
            return mapping
        if fmt4 is not None:
            seg_count = _u16(data, fmt4 + 6) // 2
            end_off = fmt4 + 14
            start_off = end_off + 2 * seg_count + 2
            delta_off = start_off + 2 * seg_count
            range_off = delta_off + 2 * seg_count
            for s in range(seg_count):
                end_cp = _u16(data, end_off + 2 * s)
                start_cp = _u16(data, start_off + 2 * s)
                delta = _i16(data, delta_off + 2 * s)
                ro = _u16(data, range_off + 2 * s)
                for cp in range(start_cp, end_cp + 1):
                    if ro == 0:
                        gid = (cp + delta) & 0xFFFF
                    else:
                        glyph_index_off = range_off + 2 * s + ro + 2 * (cp - start_cp)
                        gid = _u16(data, glyph_index_off)
                        if gid != 0:
                            gid = (gid + delta) & 0xFFFF
                    if gid:
                        mapping[cp] = gid
        return mapping

    def _parse_hmtx(self):
        data = self.data
        off = self.tables["hmtx"][0]
        adv = []
        for gid in range(self.num_glyphs):
            if gid < self.num_h_metrics:
                adv.append(_u16(data, off + gid * 4))
            else:
                adv.append(adv[-1] if adv else self.units_per_em // 2)
        return adv

    def glyph_id(self, ch):
        return self.cmap.get(ord(ch), 0)

    def _glyph_range(self, gid):
        data = self.data
        loca = self.tables["loca"][0]
        if self.loc_format == 0:
            start = _u16(data, loca + gid * 2) * 2
            end = _u16(data, loca + (gid + 1) * 2) * 2
        else:
            start = _u32(data, loca + gid * 4)
            end = _u32(data, loca + (gid + 1) * 4)
        glyf = self.tables["glyf"][0]
        return glyf + start, glyf + end

    def outline(self, gid):
        """Flattened polygons (list of point lists) in font units."""
        if gid in self._outline_cache:
            return self._outline_cache[gid]
        polys = self._raw_outline(gid, 0)
        self._outline_cache[gid] = polys
        return polys

    def _raw_outline(self, gid, depth):
        if depth > 4 or gid >= self.num_glyphs:
            return []
        start, end = self._glyph_range(gid)
        if end <= start:
            return []
        data = self.data
        num_contours = _i16(data, start)
        if num_contours < 0:
            return self._composite_outline(start, depth)
        end_pts_off = start + 10
        end_pts = [_u16(data, end_pts_off + 2 * i) for i in range(num_contours)]
        total_pts = end_pts[-1] + 1 if end_pts else 0
        pos = end_pts_off + 2 * num_contours
        ins_len = _u16(data, pos)
        pos += 2 + ins_len
        flags = []
        while len(flags) < total_pts:
            flag = data[pos]
            pos += 1
            flags.append(flag)
            if flag & 0x08:
                rep = data[pos]
                pos += 1
                flags.extend([flag] * rep)
        xs = []
        value = 0
        for flag in flags:
            if flag & 0x02:
                step = data[pos]
                pos += 1
                value += step if flag & 0x10 else -step
            elif not (flag & 0x10):
                value += _i16(data, pos)
                pos += 2
            xs.append(value)
        ys = []
        value = 0
        for flag in flags:
            if flag & 0x04:
                step = data[pos]
                pos += 1
                value += step if flag & 0x20 else -step
            elif not (flag & 0x20):
                value += _i16(data, pos)
                pos += 2
            ys.append(value)
        contours = []
        first = 0
        for last in end_pts:
            pts = []
            for i in range(first, last + 1):
                pts.append((xs[i], ys[i], bool(flags[i] & 0x01)))
            contours.append(pts)
            first = last + 1
        polys = []
        for pts in contours:
            polys.append(_flatten_contour(pts))
        return [p for p in polys if len(p) >= 3]

    def _composite_outline(self, start, depth):
        data = self.data
        pos = start + 10
        polys = []
        while True:
            flags = _u16(data, pos)
            comp_gid = _u16(data, pos + 2)
            pos += 4
            if flags & 0x0001:
                dx = _i16(data, pos)
                dy = _i16(data, pos + 2)
                pos += 4
            else:
                dx = struct.unpack_from(">b", data, pos)[0]
                dy = struct.unpack_from(">b", data, pos + 1)[0]
                pos += 2
            scale = 1.0
            if flags & 0x0008:
                scale = _i16(data, pos) / 16384.0
                pos += 2
            elif flags & 0x0040:
                pos += 4
            elif flags & 0x0080:
                pos += 8
            for poly in self._raw_outline(comp_gid, depth + 1):
                polys.append([(x * scale + dx, y * scale + dy) for (x, y) in poly])
            if not (flags & 0x0020):
                break
        return polys


def _quad(poly, cur, ctrl, end):
    for step in range(1, 7):
        t = step / 6.0
        mt = 1.0 - t
        qx = mt * mt * cur[0] + 2 * mt * t * ctrl[0] + t * t * end[0]
        qy = mt * mt * cur[1] + 2 * mt * t * ctrl[1] + t * t * end[1]
        poly.append((qx, qy))
    return end


def _flatten_contour(pts):
    """Turn a TrueType contour (with off-curve points) into a polygon."""
    if not pts:
        return []
    if pts[0][2]:
        start = (pts[0][0], pts[0][1])
        seq = pts[1:]
    elif pts[-1][2]:
        start = (pts[-1][0], pts[-1][1])
        seq = pts[:-1]
    else:
        start = ((pts[0][0] + pts[-1][0]) / 2.0,
                 (pts[0][1] + pts[-1][1]) / 2.0)
        seq = list(pts)
    poly = [start]
    cur = start
    ctrl = None
    for (px, py, on) in seq:
        if on:
            if ctrl is not None:
                cur = _quad(poly, cur, ctrl, (px, py))
                ctrl = None
            else:
                poly.append((px, py))
                cur = (px, py)
        else:
            if ctrl is not None:
                mid = ((ctrl[0] + px) / 2.0, (ctrl[1] + py) / 2.0)
                cur = _quad(poly, cur, ctrl, mid)
            ctrl = (px, py)
    if ctrl is not None:
        _quad(poly, cur, ctrl, start)
    return poly


FONT_REG = Font(base64.b64decode(font_data.FONT_REG_B64))
FONT_BOLD = Font(base64.b64decode(font_data.FONT_BOLD_B64))


def text_width(text, font, size):
    scale = size / font.units_per_em
    total = 0
    for ch in text:
        total += font.advances[font.glyph_id(ch)]
    return total * scale


def draw_text(buf, x, y, text, font, size, color):
    """Draw text with its line box top at y; returns the drawn width."""
    scale = size / font.units_per_em
    baseline = y + font.ascent * scale
    pen = float(x)
    for ch in text:
        gid = font.glyph_id(ch)
        polys = [[(pen + px * scale, baseline - py * scale) for (px, py) in poly]
                 for poly in font.outline(gid)]
        if polys:
            fill_polys(buf, polys, color)
        pen += font.advances[gid] * scale
    return pen - x


def draw_text_right(buf, right_x, y, text, font, size, color):
    w = text_width(text, font, size)
    return draw_text(buf, right_x - w, y, text, font, size, color)


def draw_text_center(buf, cx, y, text, font, size, color):
    w = text_width(text, font, size)
    return draw_text(buf, cx - w / 2.0, y, text, font, size, color)


def wrap_text(text, font, size, max_width):
    words = text.split()
    lines = []
    cur = ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if text_width(trial, font, size) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_block(buf, x, y, text, font, size, color, max_width, line_gap=1.22,
               max_lines=None):
    lines = wrap_text(text, font, size, max_width)
    if max_lines is not None:
        lines = lines[:max_lines]
    step = size * line_gap
    for i, line in enumerate(lines):
        draw_text(buf, x, y + i * step, line, font, size, color)
    return len(lines)


# ---------------------------------------------------------------------------
# PNG encoding (filter 0 rows, zlib) and output.
# ---------------------------------------------------------------------------

def _chunk(tag, payload):
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


def encode_png(buf):
    raw = bytearray()
    stride = W * 3
    for yy in range(H):
        raw.append(0)
        raw += buf[yy * stride:(yy + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _chunk(b"IEND", b""))


def save_entry(png_bytes):
    """Write /output/entry.png first; a local copy is best-effort."""
    written = False
    try:
        os.makedirs("/output", exist_ok=True)
        with open("/output/entry.png", "wb") as fh:
            fh.write(png_bytes)
        written = True
    except OSError:
        written = False
    try:
        local = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "entry.png")
        with open(local, "wb") as fh:
            fh.write(png_bytes)
    except OSError:
        pass
    return written


# ---------------------------------------------------------------------------
# Hero scenes. Each painter draws inside a 476 x 72 scene box at (x, y).
# ---------------------------------------------------------------------------

def scene_ukraine(buf, x, y):
    for i in range(6):
        shade = (26 + i * 7, 34 + i * 6, 66 + i * 7)
        fill_rect(buf, x, y + i * 9, 476, 9, shade)
    fill_rect(buf, x, y + 54, 476, 18, (24, 58, 96))
    for i in range(5):
        fill_rect(buf, x + 18 + i * 26, y + 34 - (i % 3) * 5, 18, 20 + (i % 3) * 5,
                  (14, 16, 26))
    fill_poly(buf, [(x + 168, y + 72), (x + 196, y + 40), (x + 300, y + 40),
                    (x + 330, y + 72)], (120, 126, 134))
    for i in range(5):
        lx = x + 208 + i * 22
        draw_line(buf, lx, y + 44, lx + 6, y + 70, (70, 76, 88), 3)
    fill_rect(buf, x + 168, y + 38, 162, 4, (88, 94, 104))
    for (fx, fy, sx, sy) in ((60, 6, 210, 34), (150, 2, 268, 30), (250, 10, 330, 36)):
        steps = 26
        for s in range(steps + 1):
            t = s / steps
            px = x + fx + (sx - fx) * t
            py = y + fy + (sy - fy) * t - math.sin(t * math.pi) * 10
            fill_circle(buf, px, py, 1.6, (244, 178, 64))
        fill_circle(buf, x + sx, y + sy, 4, (250, 214, 110))
    for (bx, by) in ((222, 40), (292, 44)):
        for k in range(8):
            ang = k * math.pi / 4
            draw_line(buf, x + bx, y + by, x + bx + math.cos(ang) * 9,
                      y + by + math.sin(ang) * 9, (246, 130, 40), 2)
        fill_circle(buf, x + bx, y + by, 3.2, (250, 190, 80))
    fill_circle(buf, x + 446, y + 12, 7, (226, 228, 210))


def scene_pakistan(buf, x, y):
    for i in range(6):
        shade = (240 - i * 3, 216 - i * 5, 168 - i * 6)
        fill_rect(buf, x, y + i * 9, 476, 9, shade)
    fill_circle(buf, x + 420, y + 14, 10, (244, 168, 60))
    fill_poly(buf, [(x, y + 52), (x + 90, y + 22), (x + 190, y + 52)],
              (166, 124, 84))
    fill_poly(buf, [(x + 300, y + 52), (x + 400, y + 18), (x + 476, y + 52)],
              (150, 108, 72))
    fill_rect(buf, x, y + 52, 476, 20, (172, 132, 86))
    steel = (42, 38, 34)
    cx = x + 238
    draw_line(buf, cx - 26, y + 66, cx - 4, y + 14, steel, 4)
    draw_line(buf, cx + 26, y + 66, cx + 4, y + 14, steel, 4)
    draw_line(buf, cx - 20, y + 44, cx + 20, y + 44, steel, 3)
    draw_line(buf, cx - 12, y + 14, cx + 12, y + 14, steel, 4)
    fill_circle(buf, cx, y + 20, 7, steel)
    draw_line(buf, cx, y + 27, cx, y + 58, steel, 2)
    fill_rect(buf, cx - 9, y + 58, 18, 10, (70, 60, 50))
    draw_line(buf, cx + 8, y + 22, cx + 74, y + 58, steel, 3)
    fill_poly(buf, [(x + 296, y + 72), (x + 322, y + 54), (x + 348, y + 72)],
              (140, 104, 70))
    fill_rect(buf, x + 60, y + 58, 30, 10, (58, 62, 70))
    fill_rect(buf, x + 84, y + 52, 12, 16, (58, 62, 70))
    fill_circle(buf, x + 68, y + 69, 4, (24, 24, 28))
    fill_circle(buf, x + 88, y + 69, 4, (24, 24, 28))
    for (hx, hy) in ((150, 62), (160, 62), (340, 64), (352, 64), (364, 64)):
        fill_circle(buf, x + hx, y + hy - 8, 3, (30, 30, 34))
        fill_rect(buf, x + hx - 2, y + hy - 5, 4, 6, (30, 30, 34))


def scene_forthood(buf, x, y):
    for i in range(6):
        shade = (148 + i * 8, 186 + i * 6, 224 + i * 3)
        fill_rect(buf, x, y + i * 9, 476, 9, shade)
    fill_circle(buf, x + 36, y + 12, 9, (250, 214, 92))
    fill_rect(buf, x, y + 54, 476, 18, (98, 132, 82))
    wood = (110, 84, 56)
    gx = x + 238
    fill_rect(buf, gx - 88, y + 22, 12, 40, wood)
    fill_rect(buf, gx + 76, y + 22, 12, 40, wood)
    fill_rect(buf, gx - 96, y + 16, 192, 10, wood)
    fill_rect(buf, gx - 40, y + 28, 80, 14, (226, 220, 204))
    draw_line(buf, gx, y + 2, gx, y + 16, (60, 60, 66), 3)
    fx, fy = gx - 1, y + 2
    fill_rect(buf, fx, fy, 48, 26, (240, 240, 240))
    for i in range(7):
        fill_rect(buf, fx, fy + i * 4, 48, 2, (178, 34, 52))
    fill_rect(buf, fx, fy, 21, 14, (40, 50, 110))
    for r_i in range(3):
        for c_i in range(4):
            fill_circle(buf, fx + 3 + c_i * 5, fy + 3 + r_i * 4, 1.1,
                        (245, 245, 245))
    for i in range(9):
        px = x + 16 + i * 56
        fill_rect(buf, px, y + 50, 3, 14, (80, 84, 90))
    draw_line(buf, x + 8, y + 54, x + 468, y + 54, (80, 84, 90), 2)
    fill_rect(buf, x + 330, y + 44, 44, 18, (70, 76, 84))
    fill_rect(buf, x + 366, y + 38, 14, 24, (70, 76, 84))
    fill_circle(buf, x + 340, y + 64, 5, (26, 26, 30))
    fill_circle(buf, x + 366, y + 64, 5, (26, 26, 30))


def scene_tianwen(buf, x, y):
    fill_rect(buf, x, y, 476, 72, (8, 10, 26))
    for (sx, sy) in lcg_points(20261205, 80, x + 4, y + 3, x + 470, y + 66):
        fill_circle(buf, sx, sy, 1.1, (220, 226, 245))
    for (sx, sy) in lcg_points(777, 14, x + 4, y + 3, x + 470, y + 66):
        fill_circle(buf, sx, sy, 1.9, (245, 248, 255))
    rock = [(388, 14), (420, 8), (452, 20), (466, 40), (452, 60), (420, 66),
            (392, 58), (380, 36)]
    fill_poly(buf, [(x + px, y + py) for (px, py) in rock], (148, 146, 140))
    fill_circle(buf, x + 424, y + 30, 7, (116, 114, 108))
    fill_circle(buf, x + 404, y + 48, 5, (116, 114, 108))
    fill_circle(buf, x + 444, y + 48, 4, (122, 120, 114))
    px, py = x + 210, y + 36
    fill_rect(buf, px - 52, py - 10, 34, 20, (36, 70, 170))
    fill_rect(buf, px + 18, py - 10, 34, 20, (36, 70, 170))
    for i in range(3):
        draw_line(buf, px - 52 + i * 12, py - 10, px - 52 + i * 12, py + 10,
                  (20, 44, 110), 1)
        draw_line(buf, px + 18 + i * 12, py - 10, px + 18 + i * 12, py + 10,
                  (20, 44, 110), 1)
    fill_rect(buf, px - 17, py - 12, 34, 24, (216, 170, 66))
    rect_outline(buf, px - 17, py - 12, 34, 24, (150, 116, 40), 2)
    draw_line(buf, px + 17, py - 6, px + 44, py - 18, (200, 200, 205), 2)
    fill_circle(buf, px + 52, py - 21, 9, (232, 234, 238))
    fill_circle(buf, px + 52, py - 21, 4, (170, 176, 186))
    draw_line(buf, px - 4, py + 12, px - 26, py + 24, (200, 200, 205), 2)
    fill_circle(buf, px - 30, py + 26, 2.4, (240, 70, 60))
    draw_line(buf, px + 30, py + 20, x + 384, y + 34, (250, 214, 110), 2)
    ex, ey = x + 40, y + 52
    fill_circle(buf, ex, ey, 13, (52, 110, 200))
    fill_poly(buf, [(ex - 8, ey - 4), (ex - 1, ey - 9), (ex + 4, ey - 3),
                    (ex - 2, ey + 3), (ex - 9, ey + 2)], (74, 160, 92))
    fill_poly(buf, [(ex + 3, ey + 5), (ex + 10, ey + 3), (ex + 9, ey + 10),
                    (ex + 2, ey + 10)], (74, 160, 92))
    fill_rect(buf, ex - 13, ey - 13, 26, 5, (238, 242, 248))


# ---------------------------------------------------------------------------
# World map with numbered pins matching the dispatch cards.
# ---------------------------------------------------------------------------

MAP_X = 36
MAP_W = 564
MAP_H = 66

CONTINENTS = [
    [(0.03, 0.28), (0.08, 0.16), (0.16, 0.08), (0.26, 0.10), (0.33, 0.18),
     (0.34, 0.30), (0.30, 0.36), (0.27, 0.33), (0.24, 0.42), (0.18, 0.40),
     (0.12, 0.42), (0.06, 0.36)],
    [(0.25, 0.47), (0.31, 0.48), (0.35, 0.58), (0.34, 0.72), (0.30, 0.88),
     (0.27, 0.90), (0.26, 0.74), (0.23, 0.58)],
    [(0.44, 0.20), (0.46, 0.10), (0.52, 0.08), (0.56, 0.14), (0.55, 0.24),
     (0.51, 0.30), (0.50, 0.24), (0.47, 0.30), (0.44, 0.27)],
    [(0.458, 0.13), (0.472, 0.13), (0.470, 0.18), (0.459, 0.17)],
    [(0.455, 0.36), (0.50, 0.33), (0.56, 0.35), (0.585, 0.42),
     (0.575, 0.56), (0.545, 0.72), (0.515, 0.78), (0.50, 0.64),
     (0.465, 0.52), (0.45, 0.43)],
    [(0.565, 0.16), (0.64, 0.08), (0.78, 0.06), (0.92, 0.10), (0.97, 0.20),
     (0.93, 0.30), (0.86, 0.33), (0.82, 0.42), (0.76, 0.47), (0.71, 0.40),
     (0.66, 0.38), (0.63, 0.30), (0.585, 0.26), (0.565, 0.20)],
    [(0.755, 0.46), (0.79, 0.50), (0.785, 0.60), (0.755, 0.55)],
    [(0.80, 0.56), (0.86, 0.55), (0.86, 0.59), (0.80, 0.59)],
    [(0.88, 0.54), (0.93, 0.54), (0.92, 0.58), (0.88, 0.57)],
    [(0.90, 0.24), (0.925, 0.22), (0.93, 0.26), (0.905, 0.27)],
    [(0.83, 0.68), (0.90, 0.65), (0.96, 0.70), (0.94, 0.80), (0.86, 0.82),
     (0.815, 0.74)],
]

PINS = {
    1: (0.285, 0.50), 2: (0.315, 0.72), 3: (0.565, 0.40), 4: (0.605, 0.25),
    5: (0.645, 0.36), 6: (0.540, 0.31), 7: (0.520, 0.57), 8: (0.465, 0.46),
    9: (0.562, 0.58), 10: (0.685, 0.44), 11: (0.550, 0.21), 12: (0.490, 0.28),
    13: (0.245, 0.26), 14: (0.075, 0.28), 15: (0.465, 0.16), 16: (0.598, 0.45),
}


def _legend_cell(buf, x, y, chip, note):
    fill_rect(buf, x, y, 76, 18, CHIP_COLORS[chip])
    w = text_width(chip, FONT_BOLD, 11)
    draw_text(buf, x + (76 - w) / 2.0, y + 3, chip, FONT_BOLD, 11,
              (255, 255, 255))
    draw_text(buf, x + 84, y + 1, note, FONT_REG, 14, INK)


def draw_map(buf, x, y):
    fill_rect(buf, x, y, 976, 92, (158, 186, 208))
    rect_outline(buf, x, y, 976, 92, HAIRLINE, 2)
    draw_text(buf, x + 12, y + 5, "THE DAY ON THE MAP", FONT_BOLD, 15, INK)
    map_y = y + 24
    land = (198, 168, 112)
    coast = (148, 130, 94)
    for shape in CONTINENTS:
        pts = [(MAP_X + u * MAP_W, map_y + v * MAP_H) for (u, v) in shape]
        fill_poly(buf, pts, land)
        for i in range(len(pts)):
            (ax, ay) = pts[i]
            (bx, by) = pts[(i + 1) % len(pts)]
            draw_line(buf, ax, ay, bx, by, coast, 1.4)
    for num in sorted(PINS):
        (u, v) = PINS[num]
        cx = MAP_X + u * MAP_W
        cy = map_y + v * MAP_H
        fill_circle(buf, cx, cy, 9, RED)
        label = str(num)
        w = text_width(label, FONT_BOLD, 12)
        draw_text(buf, cx - w / 2.0, cy - 6, label, FONT_BOLD, 12,
                  (255, 255, 255))
    lx = x + 612
    draw_text(buf, lx, y + 5, "READING THE CHIPS", FONT_BOLD, 15, INK)
    _legend_cell(buf, lx, y + 27, "CONFIRMED", "wires agree")
    _legend_cell(buf, lx + 196, y + 27, "REPORTED", "wire reports")
    _legend_cell(buf, lx, y + 51, "OFFICIAL", "state source")
    _legend_cell(buf, lx + 196, y + 51, "CLAIM", "one source")
    draw_text(buf, lx, y + 73, "EVERY PIN IS A 5 DEC STORY", FONT_BOLD, 14,
              RED)


# ---------------------------------------------------------------------------
# Page content: hero stories and dispatch cards (all Saturday 5 Dec 2026).
# ---------------------------------------------------------------------------

HEROES = [
    (scene_ukraine,
     "RUSSIA'S BARRAGE KILLS 12 IN UKRAINE",
     "25 cruise missiles and 123 drones; Kaniv dam on the Dnipro shut to traffic"),
    (scene_pakistan,
     "MINE SIEGE ENDS: 8 HOSTAGES DEAD",
     "Troops kill all 7 gunmen at Reko Diq; 950+ workers brought out safe"),
    (scene_forthood,
     "FORT HOOD GUNMAN EXECUTED",
     "Firing squad for Nidal Hasan; first US military execution since 1961"),
    (scene_tianwen,
     "CHINA PROBE SAMPLES AN ASTEROID",
     "Tianwen-2 scooped Kamo'oalewa at 03:59 UTC; third nation ever"),
]

TEAL = (0, 120, 120)
ORANGE = (196, 104, 18)
GREEN = (30, 116, 58)
BRICK = (172, 58, 38)
PURPLE = (92, 62, 160)
GRAY = (70, 70, 80)
BLUE = (28, 88, 158)
SPORT = (14, 102, 138)

# (number, region, chip, headline, support line, spine colour)
CARDS = [
    (1, "VENEZUELA", "CONFIRMED", "STONES THROWN AT MACHADO CONVOY",
     "Opposition leader unhurt on shrine pilgrimage", TEAL),
    (2, "BOLIVIA", "REPORTED", "FUEL STRIKE ENTERS DAY 6",
     "Diesel strike blocks 3 regions", TEAL),
    (3, "SAUDI ARABIA", "OFFICIAL", "SAUDI DOWNS HOUTHI MISSILE",
     "Riyadh-bound missile destroyed in flight", ORANGE),
    (4, "IRAN", "CLAIM", "IRAN CLAIMS 5 TANKERS ABLAZE",
     "Hormuz ship-transfer fires not yet verified", ORANGE),
    (5, "THE GULF", "REPORTED", "TANKER HIT OFF FUJAIRAH",
     "Indian-flagged ship struck; 3 crew hurt", ORANGE),
    (6, "GAZA", "REPORTED", "STORMS FLOOD TENT CAMPS",
     "12 camps swamped; 570 meningitis cases", ORANGE),
    (7, "SUDAN", "REPORTED", "DRONE KILLS 25 OF ONE FAMILY",
     "West Kordofan truck hit; 27 wounded", GREEN),
    (8, "GAMBIA", "CONFIRMED", "GAMBIA VOTES WITH MARBLES",
     "Barrow seeks third term against six rivals", GREEN),
    (9, "UGANDA", "CONFIRMED", "BUS CRASH KILLS 10",
     "School bus, taxi collide head-on in Kassanda", GREEN),
    (10, "INDIA", "REPORTED", "SPICEJET GROUNDS ALL FLIGHTS",
     "Six-day halt in cash crunch; 6 aircraft left", BRICK),
    (11, "ZAPORIZHZHIA", "REPORTED", "STRIKE KILLS 4 IN ZAPORIZHZHIA",
     "Afternoon attack on the frontline city", PURPLE),
    (12, "VATICAN", "CONFIRMED", "POPE HOSTS CONCERT FOR POOR",
     "Hudson sings; 3,000 guests facing hardship", PURPLE),
    (13, "MARKETS", "CONFIRMED", "BITCOIN CRASHES TO $40,833",
     "Lowest since Jan 2024; $1.92B liquidated", GRAY),
    (14, "TECH", "REPORTED", "AI FINDS CRYPTO WEAK SPOTS",
     "Google, Mozilla set post-quantum deadlines", BLUE),
    (15, "FOOTBALL", "CONFIRMED", "CHELSEA ROUT LIVERPOOL 3-0",
     "Caicedo, Emegha, Estêvão score at the Bridge", SPORT),
    (16, "FORMULA 1", "CONFIRMED", "HADJAR TAKES MAIDEN POLE",
     "1:23.956 beats Antonelli; Verstappen fourth", SPORT),
]

SNAPSHOT = [
    ("148", "projectiles hit Ukraine"),
    ("950+", "rescued at Pakistan mine"),
    ("$40,833", "bitcoin low of the day"),
    ("1:23.956", "Hadjar pole lap Abu Dhabi"),
]


def draw_fit_headline(buf, x, y, text, max_width, start_size, min_size):
    size = start_size
    lines = wrap_text(text, FONT_BOLD, size, max_width)
    while len(lines) > 2 and size > min_size:
        size -= 1
        lines = wrap_text(text, FONT_BOLD, size, max_width)
    lines = lines[:2]
    for i, line in enumerate(lines):
        draw_text(buf, x, y + i * size * 1.18, line, FONT_BOLD, size, INK)
    return size, len(lines)


def draw_masthead(buf):
    fill_rect(buf, 0, 0, W, 94, BAND)
    draw_text(buf, 28, 12, "WORLD NEWS", FONT_BOLD, 56, (250, 250, 248))
    draw_text(buf, 30, 72, "ONE DAY • ONE PAGE • THE WHOLE WORLD",
              FONT_REG, 16, (198, 198, 205))
    fill_rect(buf, 688, 12, 308, 70, RED)
    draw_text_center(buf, 842, 16, "SATURDAY", FONT_BOLD, 29,
                     (255, 255, 255))
    draw_text_center(buf, 842, 47, "5 DECEMBER 2026", FONT_BOLD, 29,
                     (255, 255, 255))
    fill_rect(buf, 0, 94, W, 5, RED)


def draw_snapshot(buf):
    fill_rect(buf, 24, 107, 976, 62, STRIP_BG)
    rect_outline(buf, 24, 107, 976, 62, HAIRLINE, 2)
    for i, (num, label) in enumerate(SNAPSHOT):
        cx = 24 + i * 244
        if i:
            fill_rect(buf, cx, 113, 1, 50, HAIRLINE)
        draw_text(buf, cx + 14, 111, num, FONT_BOLD, 27, INK)
        draw_text(buf, cx + 14, 142, label, FONT_REG, 16, SOFT_INK)


def draw_hero(buf, x, y, painter, headline, support):
    fill_rect(buf, x, y, 476, 140, CARD_BG)
    rect_outline(buf, x, y, 476, 140, HAIRLINE, 2)
    painter(buf, x, y)
    size = 21
    while text_width(headline, FONT_BOLD, size) > 452 and size > 15:
        size -= 1
    draw_text(buf, x + 12, y + 76, headline, FONT_BOLD, size, INK)
    support_y = y + 76 + size + 7
    draw_block(buf, x + 12, support_y, support, FONT_REG, 16, SOFT_INK, 452,
               line_gap=1.14, max_lines=2)


def draw_card(buf, x, y, card):
    (num, region, chip, headline, support, color) = card
    fill_rect(buf, x, y, 238, 107, CARD_BG)
    rect_outline(buf, x, y, 238, 107, HAIRLINE, 2)
    fill_rect(buf, x, y, 5, 107, color)
    fill_circle(buf, x + 22, y + 15, 10, color)
    label = str(num)
    w = text_width(label, FONT_BOLD, 13)
    draw_text(buf, x + 22 - w / 2.0, y + 8.5, label, FONT_BOLD, 13,
              (255, 255, 255))
    draw_text(buf, x + 38, y + 7, region, FONT_BOLD, 14, INK)
    chip_w = text_width(chip, FONT_BOLD, 12) + 14
    fill_rect(buf, x + 238 - 6 - chip_w, y + 6, chip_w, 18,
              CHIP_COLORS[chip])
    draw_text(buf, x + 238 - 6 - chip_w + 7, y + 9, chip, FONT_BOLD, 12,
              (255, 255, 255))
    size, n_lines = draw_fit_headline(buf, x + 12, y + 27, headline, 214,
                                      17, 13)
    support_y = y + 27 + n_lines * size * 1.18 + 6
    draw_block(buf, x + 12, support_y, support, FONT_REG, 16, SOFT_INK, 206,
               line_gap=1.16, max_lines=2)


def compose():
    buf = new_canvas()
    draw_masthead(buf)
    draw_snapshot(buf)
    spots = [(24, 177), (524, 177), (24, 325), (524, 325)]
    for (x, y), (painter, headline, support) in zip(spots, HEROES):
        draw_hero(buf, x, y, painter, headline, support)
    draw_map(buf, 24, 468)
    for i, card in enumerate(CARDS):
        gx = 24 + (i % 4) * 246
        gy = 566 + (i // 4) * 115
        draw_card(buf, gx, gy, card)
    return buf


def main():
    png = encode_png(compose())
    save_entry(png)


if __name__ == "__main__":
    main()
