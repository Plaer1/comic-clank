"""Images for the README and the social preview, drawn from the release fonts in fonts/.

  uv run python scripts/make_branding.py        # writes docs/img/*.svg and *.png (PNG: headless Google Chrome or Chromium)

Text is shaped with HarfBuzz (ligatures, the eye shortcut, stacked marks) and written as outlines,
so the images do not depend on the fonts being installed. The colours and the window style are
Open Clank's (design standard 1.0.0, clanker-dark); everything is drawn here from
the Comic Clank fonts and plain geometry.
"""
import math
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import uharfbuzz as hb  # noqa: E402
from fontTools.pens.boundsPen import BoundsPen  # noqa: E402
from fontTools.pens.recordingPen import DecomposingRecordingPen  # noqa: E402
from fontTools.pens.svgPathPen import SVGPathPen  # noqa: E402
from fontTools.pens.transformPen import TransformPen  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402

from pipeline import config as C  # noqa: E402

FONTS, OUT = ROOT / "fonts", ROOT / "docs" / "img"
EYE, EYE_DARK = chr(0xE100), chr(0xE101)
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


# palettes -----------------------------------------------------------------------------------------------------------


DARK = SimpleNamespace(
    bg="#191A1E", fg="#FFF4D6", panel="#25272C", border="#555A62", raised="#34373E", well="#15161A",
    outline="#0E0F12", muted="#C5BFAF", ground="#292B30", trace="#373A41", node="#44474F", rim="#494D55",
    code="#101114", comment="#AEB5BD", grid="#FFFFFF", grid_o=0.025, ink="#0E0F12", side="#202227",
    gold="#F6BE48", sky="#62C7E8", lime="#A8DE53", coral="#FF776E", pink="#ED6AB0", lilac="#B7A7E8")


def spectrum(p):
    """The six accents in the order of Open Clank's wordmark."""
    return [p.sky, p.gold, p.lime, p.coral, p.pink, p.lilac]


def mark_colours(p):
    """One colour per character of "Comic Clank"; Clank as in Open Clank's wordmark."""
    return [p.sky, p.gold, p.gold, p.lime, p.lime, None, p.coral, p.coral, p.pink, p.lilac, p.lilac]


def num(v):
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# text ---------------------------------------------------------------------------------------------------------------


_faces = {}


class Face:
    """A static style (weight name), or the variable font at a number."""

    def __init__(self, fam, weight, italic):
        name = C.FAMILIES[fam]["name"]
        if isinstance(weight, str):
            path = FONTS / name / "TTF" / f"{C.file_stem(fam, weight, italic)}.ttf"
        else:
            stem = name.replace(" ", "") + ("-Italic" if italic else "")
            path = FONTS / name / "Variable" / f"{stem}[wght].ttf"
        self.hb = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
        if not isinstance(weight, str):
            self.hb.set_variations({"wght": float(weight)})
        self.upm = self.hb.face.upem
        self._rec = {}

    def rec(self, gid):
        if gid not in self._rec:
            pen = DecomposingRecordingPen(None)
            self.hb.draw_glyph_with_pen(gid, pen)
            self._rec[gid] = pen
        return self._rec[gid]

    def shape(self, text, lig=True, features=None):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        feats = dict(features or {})
        if not lig:
            feats.update({"liga": False, "calt": False, "clig": False})
        hb.shape(self.hb, buf, feats)
        return [(i.codepoint, i.cluster, q.x_advance, q.x_offset, q.y_offset) for i, q in zip(buf.glyph_infos, buf.glyph_positions)]


def face(fam, weight="Regular", italic=False):
    key = (fam, weight, italic)
    if key not in _faces:
        _faces[key] = Face(*key)
    return _faces[key]


def width(fam, weight, text, size, italic=False, lig=True, track=0.0):
    run = face(fam, weight, italic).shape(text, lig)
    return sum(g[2] for g in run) * size / face(fam, weight, italic).upm + track * max(0, len(run) - 1)


def glyphs(fam, weight, text, size, x, y, anchor="start", italic=False, lig=True, track=0.0, fit=None, turn=None, features=None):
    """[(cluster, path d, pen x, advance)] in absolute coordinates; baseline at y."""
    f = face(fam, weight, italic)
    run = f.shape(text, lig, features)
    k = size / f.upm
    total = sum(g[2] for g in run) * k + track * max(0, len(run) - 1)
    if fit and total > fit:
        return glyphs(fam, weight, text, size * fit / total, x, y, anchor, italic, lig, track, None, turn, features)
    pen_x = x - (total / 2 if anchor == "middle" else total if anchor == "end" else 0)
    out = []
    for gid, cluster, adv, xo, yo in run:
        svg = SVGPathPen(None, ntos=num)
        f.rec(gid).replay(TransformPen(svg, (k, 0, 0, -k, pen_x + xo * k, y - yo * k)))
        out.append((cluster, svg.getCommands(), pen_x, adv * k))
        pen_x += adv * k + track
    return out


def path(d, fill, extra=""):
    return f'<path d="{d}" fill="{fill}"{" " + extra if extra else ""}/>' if d else ""


def text(fam, weight, s, size, x, y, fill, anchor="start", italic=False, lig=True, track=0.0, fit=None, extra="", features=None):
    return path("".join(d for _, d, _, _ in glyphs(fam, weight, s, size, x, y, anchor, italic, lig, track, fit, features=features)), fill, extra)


def coloured(fam, weight, s, size, x, y, colours, anchor="start", italic=False, track=0.0, fit=None, lig=True):
    """One colour per character (None: skip)."""
    out = ""
    for cluster, d, _, _ in glyphs(fam, weight, s, size, x, y, anchor, italic, lig, track, fit):
        if colours[cluster]:
            out += path(d, colours[cluster])
    return out


def wordmark(p, size, x, y, fam="Sans", weight="Bold", anchor="start", s="Comic Clank", fit=None, track=0.0):
    cols = mark_colours(p)
    if s == "Comic":
        cols = cols[:5]
    elif s == "Clank":
        cols = cols[6:]
    return coloured(fam, weight, s, size, x, y, cols, anchor, fit=fit, track=track)


def ink(fam, weight, s, size, italic=False):
    """(x0, y0, x1, y1) of the ink, baseline at 0, y down."""
    f = face(fam, weight, italic)
    k = size / f.upm
    pen_x, box = 0.0, None
    for gid, _, adv, xo, yo in f.shape(s):
        b = BoundsPen(None)
        f.rec(gid).replay(TransformPen(b, (k, 0, 0, -k, pen_x + xo * k, -yo * k)))
        if b.bounds:
            box = b.bounds if box is None else (min(box[0], b.bounds[0]), min(box[1], b.bounds[1]), max(box[2], b.bounds[2]), max(box[3], b.bounds[3]))
        pen_x += adv * k
    return box


def eye(p, h, cx, cy, fill, weight="Regular", solid=False):
    """The font's own eye, ink height h, ink centred at (cx, cy)."""
    g = EYE_DARK if solid else EYE
    x0, y0, x1, y1 = ink("Sans", weight, g, 1000)
    size = h * 1000 / (y1 - y0)
    k = size / 1000
    return text("Sans", weight, g, size, cx - (x0 + x1) / 2 * k, cy - (y0 + y1) / 2 * k, fill)


# grounds and windows ------------------------------------------------------------------------------------------------


_ids = [0]


def uid(stem):
    _ids[0] += 1
    return f"{stem}{_ids[0]}"


def rect(x, y, w, h, fill, rx=0, extra=""):
    return f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="{num(rx)}" fill="{fill}"{" " + extra if extra else ""}/>'


def circle(x, y, r, fill, extra=""):
    return f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(r)}" fill="{fill}"{" " + extra if extra else ""}/>'


def line(d, stroke, w, extra='stroke-linecap="round" stroke-linejoin="round"'):
    return f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{num(w)}" {extra}/>'


def traces(p, w, h, scale=1.0, opacity=1.0):
    """A quiet circuit ground. Every line that leaves the tile enters it again on the other side."""
    i = uid("pcb")
    d = ("M0 48H44L68 72H124L148 48H208 M0 136H40L60 116V96L84 72 M104 0V24L128 48 M104 176V148L128 124H172L188 108V68L208 48 "
         "M24 0V24L48 48 M24 176V156L40 140 M128 124V96L148 76H172 M60 116H92L104 128V148 M208 136H188L176 124")
    dots = ((68, 72), (148, 48), (60, 116), (172, 124), (172, 76), (104, 148))
    return (f'<defs><pattern id="{i}" width="208" height="176" patternUnits="userSpaceOnUse" patternTransform="scale({scale})">'
            f'<path d="{d}" fill="none" stroke="{p.trace}" stroke-width="1.6" stroke-linejoin="round"/>'
            + "".join(f'<circle cx="{x}" cy="{y}" r="2.6" fill="{p.node}"/>' for x, y in dots)
            + f'</pattern></defs><rect width="{w}" height="{h}" fill="url(#{i})" opacity="{opacity}"/>')


def ground(p, w, h, scale=1.0):
    return rect(0, 0, w, h, p.ground) + traces(p, w, h, scale)


def band(p, x, y, w, h):
    """Open Clank's title band: gold, then slivers of the other five."""
    out, stops = "", ((0, 0.82, p.gold), (0.82, 0.86, p.sky), (0.86, 0.90, p.lime), (0.90, 0.93, p.coral), (0.93, 0.97, p.pink), (0.97, 1, p.lilac))
    for a, b, c in stops:
        out += rect(x + w * a, y, w * (b - a) + 0.4, h, c)
    return out


def window(p, x, y, w, h, title, sub=None, right=None, menu=None, bar=64, k=1.0, shadow=True, icon=True):
    """An Open Clank applet frame. -> (svg, inner x, inner y, inner w, inner h)"""
    rx, o = 12 * k, ""
    cid = uid("clip")
    if shadow:
        o += rect(x, y + 6 * k, w, h, p.outline, rx)
    o += f'<defs><clipPath id="{cid}"><rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="{num(rx)}"/></clipPath></defs><g clip-path="url(#{cid})">'
    o += rect(x, y, w, h, p.panel) + rect(x, y, w, bar * k, p.raised) + band(p, x, y + bar * k, w, 4 * k)
    tx = x + 22 * k
    if icon:
        o += eye(p, 30 * k, x + 38 * k, y + bar * k * 0.5, p.gold, "SemiBold")
        tx = x + 66 * k
    ty = y + bar * k * (0.5 if not sub else 0.42) + 9 * k
    o += text("Mono", "Bold", title, 27 * k, tx, ty, p.gold)
    if sub:
        o += text("Mono", "Regular", sub, 15 * k, tx, y + bar * k * 0.80, p.muted)
    bx = x + w - 30 * k
    s = p.fg
    for sh in ("M-6 -6L6 6M6 -6L-6 6", "M-1 -7H7V1M7 -7L-7 7M1 7H-7V-1", "M-7 0H7"):
        o += f'<g transform="translate({num(bx)} {num(y + bar * k / 2)}) scale({num(k)})">' + line(sh, s, 2.2) + "</g>"
        bx -= 44 * k
    if right:
        o += text("Mono", "Regular", right, 17 * k, bx - 4 * k, y + bar * k / 2 + 6 * k, p.muted, "end")
    iy = y + bar * k + 4 * k
    if menu:
        mx = x + 22 * k
        for m in menu:
            o += text("Mono", "Medium", m, 19 * k, mx, iy + 29 * k, p.fg)
            mx += width("Mono", "Medium", m, 19 * k) + 26 * k
        iy += 44 * k
        o += rect(x, iy - 1, w, 1.5 * k, p.border, extra='opacity="0.6"')
    o += "</g>"
    frame = f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="{num(rx)}" fill="none" stroke="{p.outline}" stroke-width="{num(3 * k)}"/>'
    return o, frame, x, iy, w, y + h - iy


def chip(p, x, y, s, size, fg, bg, border, pad=0.7, fam="Mono", weight="Medium", rx=None):
    """A small control face. -> (svg, width)"""
    w = width(fam, weight, s, size) + 2 * pad * size
    h = size * 1.9
    r = size * 0.35 if rx is None else rx
    return (rect(x, y + size * 0.12, w, h, p.outline, r) + rect(x, y, w, h, bg, r, f'stroke="{border}" stroke-width="{num(size * 0.08)}"')
            + text(fam, weight, s, size, x + w / 2, y + h * 0.5 + size * 0.34, fg, "middle")), w


# hero and social preview --------------------------------------------------------------------------------------------


N_FAM = len(C.FAMILIES)


N_FONT = 10 * N_FAM


N_CHAR = len(TTFont(FONTS / "Comic Clank" / "TTF" / "ComicClank-Regular.ttf", lazy=True).getBestCmap())


def facts(p, size, x, y, items=None, fill=None, anchor="start", gap=0.9, weight="Medium"):
    """Facts in a row with coloured dots between them."""
    items = items or [f"{N_FAM} families", f"{N_FONT} fonts", f"{N_CHAR} characters"]
    cols, out = spectrum(p), ""
    ws = [width("Sans", weight, s, size) for s in items]
    total = sum(ws) + len(items) * size * 0.72 + (len(items) - 1) * size * gap
    cx = x - (total / 2 if anchor == "middle" else total if anchor == "end" else 0)
    for i, (s, wd) in enumerate(zip(items, ws)):
        out += circle(cx + size * 0.2, y - size * 0.25, size * 0.2, cols[i % 6])
        out += text("Sans", weight, s, size, cx + size * 0.72, y, fill or p.fg)
        cx += wd + size * (gap + 0.72)
    return out


def syntax(p):
    return {"k": p.pink, "f": p.sky, "s": p.gold, "n": p.coral, "c": p.comment, "b": p.lime, "o": p.lilac, "v": p.fg, "": p.fg}


def code_line(p, parts, size, x, y, fam="Mono", weight="Regular", fit=None):
    """Shaped as one run so ligatures hold; coloured by part."""
    s = "".join(a for a, _ in parts)
    key, cm = [], syntax(p)
    for a, k in parts:
        key += [cm[k]] * len(a)
    return coloured(fam, weight, s, size, x, y, key, fit=fit)


def editor(w, h, p):
    """An Open Clank window: the families in the explorer, the name in the document."""
    u = h / 640
    b = ground(p, w, h, scale=u)
    m = 30 * u
    W, frame, ix, iy, iw, ih = window(p, m, m - 4 * u, w - 2 * m, h - 2 * m, "Comic Clank", right=f"{N_FONT} fonts", menu=["File", "Edit", "View", "Type", "Window", "Help"], bar=58, k=u)
    b += W
    side = 392 * u
    cid = uid("in")
    b += f'<defs><clipPath id="{cid}"><rect x="{num(ix)}" y="{num(iy)}" width="{num(iw)}" height="{num(ih)}" rx="{num(11 * u)}"/></clipPath></defs><g clip-path="url(#{cid})">'
    b += rect(ix, iy, side, ih, p.side) + rect(ix + side, iy, iw - side, ih, p.bg) + rect(ix + side - 1, iy, 2, ih, p.border)
    b += text("Mono", "Bold", "FAMILIES", 17 * u, ix + 22 * u, iy + 30 * u, p.muted)
    cols = spectrum(p)
    rh = (ih - 48 * u) / N_FAM
    for i, f in enumerate(C.FAMILIES):
        y = iy + 42 * u + i * rh
        if i == 0:
            b += rect(ix + 10 * u, y + 1, side - 20 * u, rh - 2, p.gold, 6 * u, f'fill-opacity="0.16" stroke="{p.gold}" stroke-width="{num(1.6 * u)}"')
        b += circle(ix + 30 * u, y + rh / 2, 6 * u, cols[i % 6])
        b += text(f, "Regular" if "Slab" in f else "Medium", C.FAMILIES[f]["name"], 24 * u, ix + 50 * u, y + rh / 2 + 8 * u, p.fg, fit=side - 72 * u)
    dx0, dw = ix + side, iw - side
    b += rect(dx0, iy, dw, 46 * u, p.panel) + rect(dx0, iy + 45 * u, dw, 1.5 * u, p.border)
    tabw = 250 * u
    b += rect(dx0, iy, tabw, 46 * u, p.bg) + rect(dx0, iy, tabw, 2.5 * u, p.gold) + rect(dx0 + tabw, iy, 1.5, 46 * u, p.border)
    b += text("Mono", "Medium", "specimen.txt", 19 * u, dx0 + 24 * u, iy + 30 * u, p.fg) + text("Mono", "Regular", "ligatures.ts", 19 * u, dx0 + tabw + 24 * u, iy + 30 * u, p.muted)
    cx = dx0 + dw / 2
    b += wordmark(p, 178 * u, cx, iy + 208 * u, anchor="middle", fit=dw - 70 * u)
    b += text("Sans", "Medium", "there is a war going on for your mind", 46 * u, cx, iy + 286 * u, p.fg, "middle", fit=dw - 70 * u)
    cy = iy + 314 * u
    b += rect(dx0 + 36 * u, cy, dw - 72 * u, 92 * u, p.code, 8 * u, f'stroke="{p.border}" stroke-width="{num(1.6 * u)}"')
    b += code_line(p, [("const", "k"), (" ", ""), ("clank", "f"), (" = (", ""), ("a", "v"), (", ", ""), ("b", "v"), (") ", ""), ("=>", "o"), (" ", ""), ("a", "v"), (" !== ", "o"), ("b", "v"), (" && ", "o"), ("a", "v"), (" >= ", "o"), ("0", "n"), ("  // <=> |> ->", "c")],
                   32 * u, dx0 + 62 * u, cy + 57 * u, fit=dw - 124 * u)
    sy = iy + ih - 40 * u
    b += rect(dx0, sy, dw, 40 * u, p.panel) + rect(dx0, sy, dw, 1.5 * u, p.border)
    b += text("Mono", "Regular", "Comic Clank  700", 17 * u, dx0 + 22 * u, sy + 26 * u, p.muted)
    b += text("Mono", "Regular", f"{N_FAM} families   {N_CHAR} characters   OFL 1.1", 17 * u, dx0 + dw - 22 * u, sy + 26 * u, p.muted, "end")
    b += "</g>" + frame
    return b


def ring_text(fam, weight, s, size, cx, cy, r, colour, start=-90.0, italic=False, centre=None):
    """Text round a circle, repeated to close the ring. With centre (degrees), the first copy is centred there."""
    f = face(fam, weight, italic)
    k = size / f.upm
    run = f.shape(s)
    one = sum(g[2] for g in run) * k
    times = max(1, round(2 * math.pi * r / one))
    stretch = 2 * math.pi * r / (one * times)
    if centre is not None:
        start = centre - math.degrees(sum(g[2] for g in f.shape(s.rstrip())) * k * stretch / 2 / r)
    out, pos = "", 0.0
    for _ in range(times):
        for gid, _c, adv, xo, yo in run:
            mid = pos + adv * k * stretch / 2
            a = math.radians(start) + mid / r
            ca, sa = math.cos(a), math.sin(a)
            # local frame: x along the tangent, y towards the centre
            tx, ty = -sa, ca
            ox, oy = cx + r * ca - tx * adv * k / 2, cy + r * sa - ty * adv * k / 2
            svg_pen = SVGPathPen(None, ntos=num)
            f.rec(gid).replay(TransformPen(svg_pen, (k * tx, k * ty, k * ca, k * sa, ox, oy)))
            out += svg_pen.getCommands()
            pos += adv * k * stretch
    return path(out, colour)


def lens(w, h, p):
    """The round Clank eye; its iris is six rings of type. Laid out for 2:1 (the social preview)."""
    u = h / 640
    b = ground(p, w, h, scale=u)
    cx, cy, R = w - 325 * u, h / 2, 306 * u
    dark = "#15161A"
    b += circle(cx, cy + 8 * u, R, p.outline) + circle(cx, cy, R, "#34373E") + circle(cx, cy, R * 0.965, "#202227")
    b += circle(cx, cy, R * 0.885, "#0E0F12") + circle(cx, cy, R * 0.865, "#FFF4D6") + circle(cx, cy, R * 0.80, "#0E0F12") + circle(cx, cy, R * 0.785, dark)
    # the two outer rings carry the lines, one copy centred on top; spaces chosen so the copies close the ring evenly
    rings = [("Sans", "Bold", "there is a war going on for your mind  "), ("SerifMono", "Bold", "beat the system with chains and whips   "), ("Mono", "Bold", "=> != >= |> <=> :: -> && "),
             ("Dyslexic", "Bold", "bdpq nu mw 0123456789 "), ("Slab", "Bold", "ΑΒΓΔΕΖΗΘ ЖЗИЙЛФЯ "), ("Serif", "Bold", "Comic Clank ")]
    sp = [DARK.gold, DARK.sky, DARK.lime, DARK.coral, DARK.pink, DARK.lilac]
    r = R * 0.715
    step = R * 0.076
    for i, (f, wt, s) in enumerate(rings):
        b += ring_text(f, wt, s, step * 1.06, cx, cy, r, sp[i], start=-90 + 23 * i, centre=-90 if i < 2 else None)
        r -= step
    pr = r + step * 0.45
    b += circle(cx, cy, pr, "#0E0F12") + circle(cx + pr * 0.36, cy - pr * 0.36, pr * 0.26, "#FFFFFF") + circle(cx + pr * 0.66, cy + pr * 0.02, pr * 0.11, "#FFFFFF")
    b += wordmark(p, 190 * u, 50 * u, 270 * u, s="Comic") + wordmark(p, 190 * u, 50 * u, 442 * u, s="Clank")
    b += facts(p, 28 * u, 56 * u, 530 * u, items=[f"{N_FAM} families", f"{N_FONT} fonts"])
    return b


# README pictures ----------------------------------------------------------------------------------------------------


P = DARK


def page(w, h, title, right=None, sub=None, menu=None, bar=72):
    """The window alone on a clear ground. -> (body so far, frame, x, y, w, h of the inside)"""
    m = 4
    win, frame, x, y, iw, ih = window(P, m, m, w - 2 * m, h - 2 * m - 6, title, sub=sub, right=right, menu=menu, bar=bar, k=1.0)
    return win, frame, x, y, iw, ih


def inside(x, y, w, h, body, fill=None):
    """Clip to the window's rounded foot."""
    i = uid("in")
    return (f'<defs><clipPath id="{i}"><path d="M{x} {y}H{x + w}V{y + h - 12}Q{x + w} {y + h} {x + w - 12} {y + h}H{x + 12}Q{x} {y + h} {x} {y + h - 12}Z"/></clipPath></defs>'
            f'<g clip-path="url(#{i})">' + (rect(x, y, w, h, fill) if fill else "") + body + "</g>")


SAMPLE = "Sphinx of black quartz, judge my vow."


def name_w(f):
    return "Regular" if "Slab" in f else "SemiBold"


def families():
    w, row = 1600, 96
    head = 62
    h = 72 + 4 + head + row * N_FAM + 4 * 2 + 6
    b, frame, x, y, iw, ih = page(w, h, "Families", right=f"{N_FAM} families, {N_FONT} fonts")
    sp = spectrum(P)
    c1, c2 = x + 34, x + 590
    ns = min(30, 100 * 486 / max(width(f, name_w(f), C.FAMILIES[f]["name"], 100) for f in C.FAMILIES))
    body = rect(x, y, iw, head, P.side) + rect(x, y + head - 1.5, iw, 1.5, P.border)
    body += text("Mono", "Medium", "Name", 24, c1 + 34, y + 39, P.muted) + text("Mono", "Medium", "Sample", 24, c2, y + 39, P.muted)
    body += text("Mono", "Medium", "Spacing", 24, x + iw - 34, y + 39, P.muted, "end")
    y += head
    for i, f in enumerate(C.FAMILIES):
        yy = y + i * row
        if i == 0:
            body += rect(x + 10, yy + 7, iw - 20, row - 14, P.gold, 8, f'fill-opacity="0.13" stroke="{P.gold}" stroke-width="2"')
        elif i % 2 == 0:
            body += rect(x, yy, iw, row, P.panel)
        mono = C.FAMILIES[f]["mono"]
        body += circle(c1 + 10, yy + row / 2, 9, sp[i % 6])
        body += text(f, name_w(f), C.FAMILIES[f]["name"], ns, c1 + 34, yy + row / 2 + 9, P.fg)
        body += text(f, "Regular", SAMPLE, 46, c2, yy + row / 2 + 15, P.fg, fit=770)
        body += text("Mono", "Regular", "mono" if mono else "proportional", 20, x + iw - 34, yy + row / 2 + 8, P.muted, "end")
    return w, h, b + inside(x, y - head, iw, ih, body, P.bg) + frame


def weights():
    w, h = 1600, 576
    b, frame, x, y, iw, ih = page(w, h, "Weights", right=f"{2 * N_FAM} variable fonts, wght 300 to 700")
    sp = spectrum(P)
    body = ""
    names = list(C.WEIGHTS)
    cw = (iw - 60) / 5
    for i, n in enumerate(names):
        cx = x + 30 + cw * (i + 0.5)
        body += rect(x + 30 + cw * i + 8, y + 26, cw - 16, 258, P.panel, 10, f'stroke="{P.border}" stroke-width="2"') + rect(x + 30 + cw * i + 8, y + 26, cw - 16, 8, sp[i], 4)
        body += text("Sans", n, "Clank", 94, cx, y + 142, P.fg, "middle", fit=cw - 40) + text("Sans", n, "Clank", 94, cx, y + 252, sp[i], "middle", italic=True, fit=cw - 40)
    ty, x0, x1 = y + 350, x + 30 + cw * 0.5, x + 30 + cw * 4.5
    body += rect(x0 - 16, ty - 16, x1 - x0 + 32, 32, P.well, 16, f'stroke="{P.border}" stroke-width="2.5"')
    body += rect(x0 - 8, ty - 8, (x1 - x0) * 0.25 + 8, 16, sp[0], 8)
    for i in range(4):
        body += rect(x0 + (x1 - x0) * i / 4, ty - 8, (x1 - x0) / 4 + 0.6, 16, sp[i])
    body += rect(x1 - 1, ty - 8, 9, 16, sp[3], 4) + rect(x0 - 8, ty - 8, 12, 16, sp[0], 4)
    for i, (n, v) in enumerate(C.WEIGHTS.items()):
        tx = x0 + (x1 - x0) * i / 4
        body += circle(tx, ty, 15, P.outline) + circle(tx, ty, 11, sp[i])
        body += text("Sans", n, n, 34, tx, y + 418, P.fg, "middle") + text("Mono", "Regular", str(v), 24, tx, y + 452, P.muted, "middle")
    return w, h, b + inside(x, y, iw, ih, body, P.bg) + frame


def code():
    w, h = 1600, 662
    b, frame, x, y, iw, ih = page(w, h, "Editor", right="Comic Clank Mono", menu=["File", "Edit", "Selection", "View", "Go", "Tools", "Window", "Help"])
    body = rect(x, y, iw, 54, P.panel) + rect(x, y + 53, iw, 1.5, P.border)
    body += rect(x, y, 290, 54, P.bg) + rect(x, y, 290, 3, P.gold) + rect(x + 290, y, 1.5, 54, P.border)
    body += text("Mono", "Medium", "clank.ts", 23, x + 30, y + 35, P.fg) + text("Mono", "Regular", "notes.md", 23, x + 320, y + 35, P.muted)
    lines = [
        [("// Comic Clank Mono: every Fira Code ligature, in a friendlier hand", "c")],
        [("const", "k"), (" clank", "f"), (" = (", ""), ("a", "p"), (", ", ""), ("b", "p"), (") ", ""), ("=>", "o"), (" a ", ""), ("!==", "o"), (" b ", ""), ("&&", "o"), (" a ", ""), (">=", "o"), (" ", ""), ("0", "n"), (" ? a ", ""), (">>", "o"), (" b : ", ""), ("null", "b"), (";", "")],
        [("const", "k"), (" pipe", "f"), (" = x ", ""), ("|>", "o"), (" f ", ""), ("|>", "o"), (" g;  ", ""), ("// -> => <=> ~> :: ... www", "c")],
        [("for", "k"), (" (", ""), ("let", "k"), (" i = ", ""), ("0", "n"), ("; i ", ""), ("<=", "o"), (" ", ""), ("0xFF", "n"), ("; i", ""), ("++", "o"), (") total ", ""), ("+=", "o"), (" i ", ""), ("**", "o"), (" ", ""), ("2", "n"), (";", "")],
        [("print", "f"), ("(", ""), (f'"eyes open {EYE}  eyes shut {EYE_DARK}"', "s"), (");", "")],
        [("Il1 0O  {[()]}  == === != ~= -- <!-- --> /* */", "v")],
    ]
    top = y + 54
    body += rect(x, top, iw, ih, P.code) + rect(x, top, 92, ih, P.side)
    cm = {"p": "#8AB7FF"}
    for i, parts in enumerate(lines):
        yy = top + 62 + i * 60
        body += text("Mono", "Regular", str(i + 1), 26, x + 66, yy, P.comment, "end")
        if i == 1:
            body += rect(x + 92, yy - 40, iw - 92, 58, P.gold, 0, 'fill-opacity="0.07"')
        s = "".join(a for a, _ in parts)
        key = []
        for a, k in parts:
            key += [cm.get(k) or syntax(P)[k]] * len(a)
        body += coloured("Mono", "Regular", s, 35, x + 122, yy, key, fit=iw - 160)
    sy = y + ih - 48
    body += rect(x, sy, iw, 60, P.panel) + rect(x, sy, iw, 1.5, P.border)
    body += text("Mono", "Regular", "Ln 2, Col 14", 20, x + 28, sy + 31, P.muted) + text("Mono", "Regular", "TypeScript", 20, x + iw - 28, sy + 31, P.muted, "end")
    return w, h, b + inside(x, y, iw, ih, body) + frame


def dyslexic():
    w, h = 1600, 676
    b, frame, x, y, iw, ih = page(w, h, "Reading", right="letters that stop being mirror images")
    body = ""
    half = ih / 2
    s = "bd pq nu mw Il1 0O ij"
    pair = {"b": P.sky, "d": P.coral, "p": P.sky, "q": P.coral, "n": P.gold, "u": P.lilac, "m": P.gold, "w": P.lilac, "I": P.lime, "l": P.pink, "1": P.sky, "0": P.gold, "O": P.coral, "i": P.lime, "j": P.pink, " ": None}
    for i, (fam, label) in enumerate((("Sans", "Comic Clank"), ("Dyslexic", "Comic Clank Dyslexic"))):
        yy = y + i * half
        if i == 1:
            body += rect(x, yy, iw, half + 10, P.gold, 0, 'fill-opacity="0.06"') + rect(x, yy, iw, 1.5, P.border) + rect(x, yy, 6, half, P.gold)
        body += text("Mono", "Bold", label, 27, x + 44, yy + 52, P.gold if i else P.muted)
        body += coloured(fam, "Regular", s, 112, x + 44, yy + 172, [pair[c] for c in s], fit=iw - 88)
        body += text(fam, "Regular", "Was it a bad pub quiz? No: dab, bad, pad, qat.", 46, x + 44, yy + 256, P.fg, fit=iw - 88)
    return w, h, b + inside(x, y, iw, ih, body, P.bg) + frame


def world():
    rows = [("Latin", P.sky, "Žluťoučký kůň, Grüße, ¿Qué niño? Łódź, Ærøskøbing, İstanbul"),
            ("Cyrillic", P.gold, "Широкая электрификация южных губерний даст толчок"),
            ("Greek", P.lime, "Ξεσκεπάζω την ψυχοφθόρα βδελυγμία. Ὀδυσσεύς"),
            ("Marks", P.coral, "Z\u0351\u0306a\u030a\u0304l\u035bg\u0308\u0301o\u0303\u0307 stacks: ạ̈ ệ ṏ ṝ ǖ   ½ ¼ ¾ ⅝   © ® ™   → ≠ ≤ ≥"),
            ("Drawn", P.pink, "ʃ ɵ Ɵ Ʃ  ა ლ  Ծ ծ  Ḿ ḿ  ☆ ♡ ✧ ❁  ノ ㅇ ꆭ ꉂ  ᕗ  ༼ ཤ ༽  இ ఠ"),
            ("Eyes", P.lilac, None)]
    w, row = 1600, 98
    h = 72 + 4 + row * len(rows) + 4 * 2 + 6
    b, frame, x, y, iw, ih = page(w, h, "Languages", right=f"{N_CHAR} characters in every font")
    body = ""
    for i, (label, c, s) in enumerate(rows):
        yy = y + i * row
        if i % 2:
            body += rect(x, yy, iw, row, P.panel)
        ch, _ = chip(P, x + 30, yy + row / 2 - 24, label, 25, P.ink, c, P.outline)
        body += ch
        tx = x + 226
        if s is None:
            body += text("Sans", "Medium", f"{EYE} {EYE_DARK}", 52, tx, yy + row / 2 + 18, P.gold)
            body += text("Mono", "Regular", ":clanker_eyeluminatti:  :clanker_eyeluminatti_dark:", 31, tx + width("Sans", "Medium", f"{EYE} {EYE_DARK}", 52) + 40, yy + row / 2 + 10, P.fg, lig=False, fit=1120)
        else:
            body += text("Serif" if i < 3 else "Sans", "Regular", s, 44, tx, yy + row / 2 + 15, P.fg, fit=iw - 226 - 30)
    return w, h, b + inside(x, y, iw, ih, body, P.bg) + frame


PICTURES = {"families": families, "weights": weights, "code": code, "dyslexic": dyslexic, "world": world}


TITLE = {"families": "Comic Clank families", "weights": "Comic Clank weights", "code": "Comic Clank Mono in an editor", "dyslexic": "Comic Clank Dyslexic", "world": "Comic Clank languages"}


# output -------------------------------------------------------------------------------------------------------------


def svg(w, h, body, title=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">'
            + (f"<title>{title}</title>" if title else "") + body + "</svg>")


def chrome(exe, url, out, w, h):
    """SVG to PNG at 1:1, on a clear ground."""
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run([exe, "--headless", "--disable-gpu", f"--user-data-dir={profile}", "--hide-scrollbars", "--allow-file-access-from-files",
                        "--force-device-scale-factor=1", f"--window-size={w},{h}", f"--screenshot={out}", "--default-background-color=00000000", url],
                       check=True, capture_output=True, timeout=180)


def main():
    exe = str(CHROME) if CHROME.exists() else shutil.which("google-chrome") or shutil.which("chromium")
    if not exe:
        sys.exit("PNG needs Google Chrome or Chromium")
    jobs = [("hero", 1600, 640, editor(1600, 640, DARK), "Comic Clank"), ("social", 1280, 640, lens(1280, 640, DARK), "Comic Clank")]
    jobs += [(n, *fn(), TITLE[n]) for n, fn in PICTURES.items()]
    OUT.mkdir(parents=True, exist_ok=True)
    for n, w, h, b, title in jobs:
        (OUT / f"{n}.svg").write_text(svg(w, h, b, title))
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda j: chrome(exe, (OUT / f"{j[0]}.svg").resolve().as_uri(), OUT / f"{j[0]}.png", j[1], j[2]), jobs))
    print(len(jobs), "images in", OUT)


if __name__ == "__main__":
    main()
