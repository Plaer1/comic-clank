"""Branding images for the README and for social previews, drawn from the release fonts in fonts/.

  uv run python scripts/make_branding.py        # writes docs/img/*.svg and *.png (PNG needs ImageMagick's `magick`)

Text is shaped with HarfBuzz (ligatures, the eye shortcut, stacked marks) and written as outlines,
so the images do not depend on the fonts being installed.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import uharfbuzz as hb  # noqa: E402
from fontTools.pens.svgPathPen import SVGPathPen  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402

from pipeline import config as C  # noqa: E402

FONTS, OUT = ROOT / "fonts", ROOT / "docs" / "img"
PAPER, INK, ORANGE, YELLOW, TEAL, NIGHT, CREAM, GREY = "#FBF6EC", "#1B1A17", "#F26B21", "#FFC93C", "#1FA2A6", "#15141A", "#F4EEDF", "#8A8375"
EYE, EYE_DARK = "", ""
_faces = {}


class Face:
    def __init__(self, fam, weight="Regular", italic=False):
        path = FONTS / C.FAMILIES[fam]["name"] / "TTF" / f"{C.file_stem(fam, weight, italic)}.ttf"
        self.tt = TTFont(path)
        self.gs = self.tt.getGlyphSet()
        self.hb = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
        self.upm = self.tt["head"].unitsPerEm
        self.d = {}

    def run(self, text, size, x, y, fill=INK, anchor="start", lig=True):
        """-> (svg, width). Baseline at y; anchor start | middle | end. lig=False: text as typed."""
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb, buf, None if lig else {"liga": False, "calt": False, "clig": False})
        k, pen_x, parts = size / self.upm, 0.0, []
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            name = self.tt.getGlyphName(info.codepoint)
            if name not in self.d:
                p = SVGPathPen(self.gs)
                self.gs[name].draw(p)
                self.d[name] = p.getCommands()
            if self.d[name]:
                parts.append((pen_x + pos.x_offset * k, pos.y_offset * k, self.d[name]))
            pen_x += pos.x_advance * k
        x0 = x - (pen_x / 2 if anchor == "middle" else pen_x if anchor == "end" else 0)
        svg = "".join(f'<path transform="translate({x0 + gx:.1f},{y - gy:.1f}) scale({k:.5f},{-k:.5f})" d="{d}"/>' for gx, gy, d in parts)
        return f'<g fill="{fill}">{svg}</g>', pen_x


def face(fam, weight="Regular", italic=False):
    key = (fam, weight, italic)
    if key not in _faces:
        _faces[key] = Face(*key)
    return _faces[key]


def t(fam, weight, text, size, x, y, fill=INK, anchor="start", italic=False, lig=True, fit=None):
    if fit:  # shrink to fit this width
        size = min(size, size * fit / face(fam, weight, italic).run(text, size, 0, 0, lig=lig)[1])
    return face(fam, weight, italic).run(text, size, x, y, fill, anchor, lig)[0]


def width(fam, weight, text, size, italic=False):
    return face(fam, weight, italic).run(text, size, 0, 0)[1]


def shadowed(fam, weight, text, size, x, y, fill, shade, off, anchor="start"):
    return t(fam, weight, text, size, x + off, y + off, shade, anchor) + t(fam, weight, text, size, x, y, fill, anchor)


def dots(ident, colour, step=22, r=4.2, opacity=1.0):
    return (f'<pattern id="{ident}" width="{step}" height="{step}" patternUnits="userSpaceOnUse" patternTransform="rotate(28)">'
            f'<circle cx="{step / 2}" cy="{step / 2}" r="{r}" fill="{colour}" fill-opacity="{opacity}"/></pattern>')


def burst(cx, cy, r_out, r_in, n, fill, turn=0.0):
    import math
    pts = []
    for i in range(2 * n):
        a, r = math.pi * i / n + turn, r_out if i % 2 == 0 else r_in
        pts.append(f"{cx + r * math.cos(a):.1f},{cy + r * math.sin(a):.1f}")
    return f'<polygon points="{" ".join(pts)}" fill="{fill}"/>'


def chips(items, x, y, size, fill, text_fill, gap=14, pad=18, fam="Mono", weight="Medium"):
    out = ""
    for s in items:
        w = width(fam, weight, s, size)
        out += f'<rect x="{x}" y="{y - size * 1.12}" width="{w + 2 * pad}" height="{size * 1.75}" rx="{size * 0.875}" fill="{fill}"/>'
        out += t(fam, weight, s, size, x + pad, y + size * 0.1, text_fill)
        x += w + 2 * pad + gap
    return out


def eye2(cx, cy, size, frame, iris):
    """The open eye in two tones: pyramid and lids in `frame`, the iris in `iris`."""
    import pathops
    from pipeline.geom import intersect, rect
    f = face("Sans", "Bold")
    name = f.tt.getBestCmap()[0xE100]
    p = pathops.Path()
    f.gs[name].draw(p.getPen(glyphSet=f.gs))
    p.simplify(fix_winding=True)
    white = sorted((c for c in p.contours), key=lambda c: -abs(c.area))[3]   # the white of the eye: the iris sits in it
    x0, y0, x1, y1 = white.bounds
    r = (y1 - y0) / 2
    ball = intersect(p, rect((x0 + x1) / 2 - r, y0, (x0 + x1) / 2 + r, y1, r))
    k, adv = size / f.upm, f.tt["hmtx"][name][0]
    out = ""
    for path, fill in ((p, frame), (ball, iris)):
        pen = SVGPathPen(None)
        path.draw(pen)
        out += f'<path transform="translate({cx - adv * k / 2:.1f},{cy:.1f}) scale({k:.5f},{-k:.5f})" fill="{fill}" d="{pen.getCommands()}"/>'
    return out


def tags(items, x, y, size, fill, text_fill, shade, tilt=2.5, gap=26, pad=30, skew=16):
    """Pills as comic caption tags: slanted ends, a block shadow, each tilted the other way."""
    out = ""
    for i, s in enumerate(items):
        w = width("Sans", "Bold", s, size) + 2 * pad
        h, top = size * 1.7, y - size * 1.16
        box = f"{x + skew},{top} {x + w + skew},{top} {x + w},{top + h} {x},{top + h}"
        a = tilt if i % 2 == 0 else -tilt
        out += (f'<g transform="rotate({-a} {x + w / 2} {top + h / 2})"><polygon points="{box}" fill="{shade}" transform="translate({size * 0.16},{size * 0.16})"/>'
                f'<polygon points="{box}" fill="{fill}"/>' + t("Sans", "Bold", s, size, x + pad + skew / 2, y + size * 0.06, text_fill) + '</g>')
        x += w + skew + gap
    return out


def save(name, w, h, body, defs=""):
    OUT.mkdir(parents=True, exist_ok=True)
    svg = OUT / f"{name}.svg"
    svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><defs>{defs}</defs>{body}</svg>')
    subprocess.run(["magick", "-background", "none", "-density", "96", str(svg), "-resize", f"{w}x{h}!", str(OUT / f"{name}.png")], check=True)
    print(OUT / f"{name}.png")


STATS = ["8 families", "5 weights", "italics", "80 fonts", "code ligatures", "OFL 1.1"]
TAG = "A comic-hand type family for prose, code and tired eyes."


def paper(w, h, title, dark=False):
    """The name with a block shadow, the eye in a yellow burst. Light on paper, or dark."""
    s = min(h / 640, w / 1600)
    oy = (h - 640 * s) / 2          # the 1600 x 640 layout, scaled to fit and centred
    cx, cy = w * 0.81, oy + 300 * s
    bg, fg, disc = (NIGHT, CREAM, "#22212A") if dark else (PAPER, INK, PAPER)
    b = f'<rect width="{w}" height="{h}" fill="{bg}"/><rect x="{w * 0.56}" y="0" width="{w * 0.44}" height="{h}" fill="url(#d1)"/>'
    b += burst(cx, cy, 250 * s, 205 * s, 18, YELLOW, 0.1) + f'<circle cx="{cx}" cy="{cy}" r="{170 * s}" fill="{disc}"/>'
    b += eye2(cx, cy + 92 * s, 285 * s, "#FFFFFF" if dark else INK, YELLOW if dark else ORANGE)
    b += shadowed("Sans", "Bold", title, 150 * s, 70 * s, oy + 232 * s, fg, ORANGE, 7 * s)
    b += t("Sans", "Medium", TAG, 34 * s, 74 * s, oy + 304 * s, fg)
    shade = "#000000" if dark else INK
    b += tags(["8 families", "80 fonts"], 78 * s, oy + 430 * s, 46 * s, YELLOW, NIGHT, shade, 2.5, 26 * s, 30 * s, 16 * s)
    b += tags(["code ligatures", "OFL 1.1"], 78 * s, oy + 546 * s, 46 * s, ORANGE, NIGHT, shade, -2.5, 26 * s, 30 * s, 16 * s)
    return b, dots("d1", ORANGE if not dark else YELLOW, 24 * s, 4.6 * s, 0.35 if not dark else 0.16)


def ink(w, h):
    """Dark: the solid eye, the name in cream, a line of code with ligatures."""
    b = f'<rect width="{w}" height="{h}" fill="{NIGHT}"/><rect width="{w}" height="{h}" fill="url(#d2)"/>'
    b += f'<circle cx="250" cy="300" r="190" fill="{YELLOW}"/>' + t("Sans", "Bold", EYE_DARK, 300, 250, 398, NIGHT, "middle")
    b += t("Sans", "Bold", "Comic Clank", 128, 500, 250, CREAM)
    b += t("Sans", "Medium", "Friendly letters that mean business.", 40, 504, 322, YELLOW)
    b += f'<rect x="500" y="372" width="700" height="150" rx="18" fill="#22212A"/>'
    b += t("Mono", "Regular", "if (clank != null) => ship();", 33, 528, 432, CREAM)
    b += t("Mono", "Regular", "// -> www.  <=  >=  ===  |>", 33, 528, 486, GREY)
    b += chips(["Sans", "Serif", "Mono", "Slab", "Dyslexic"], 500, 580, 24, ORANGE, NIGHT)
    return b, dots("d2", "#FFFFFF", 26, 2.2, 0.07)


def pop(w, h):
    """Loud: orange, halftone, the Slab at full size."""
    b = f'<rect width="{w}" height="{h}" fill="{ORANGE}"/><rect width="{w}" height="{h}" fill="url(#d3)"/>'
    b += shadowed("Slab", "Bold", "COMIC", 196, 60, 258, PAPER, INK, 10)
    b += shadowed("Slab", "Bold", "CLANK!", 196, 60, 470, YELLOW, INK, 10)
    b += burst(1078, 300, 205, 166, 14, INK, 0.2) + f'<circle cx="1078" cy="300" r="142" fill="{PAPER}"/>'
    b += t("Sans", "Bold", EYE, 236, 1078, 377, INK, "middle")
    b += t("Mono", "SemiBold", "8 families / 80 fonts / open source", 30, 64, 575, INK)
    return b, dots("d3", INK, 20, 3.6, 0.16)


def specimen(w, h):
    """Specimen: Aa in every family."""
    b = f'<rect width="{w}" height="{h}" fill="{CREAM}"/>'
    fams = list(C.FAMILIES)
    cw, ch, x0, y0 = 272, 205, 60, 150
    for i, fam in enumerate(fams):
        x, y = x0 + (i % 4) * (cw + 22), y0 + (i // 4) * (ch + 22)
        dark = i in (2, 5)
        b += f'<rect x="{x}" y="{y}" width="{cw}" height="{ch}" rx="20" fill="{INK if dark else PAPER}" stroke="{INK}" stroke-width="3"/>'
        heavy = C.FAMILIES[fam].get("slab")
        b += t(fam, "Bold" if not heavy else "Regular", "Aa", 118, x + cw / 2, y + 128, YELLOW if dark else INK, "middle")
        b += t("Mono", "Medium", C.FAMILIES[fam]["name"].replace("Comic Clank", "").strip() or "Sans", 21, x + cw / 2, y + 180, PAPER if dark else GREY, "middle")
    b += shadowed("Sans", "Bold", "Comic Clank", 84, 60, 108, INK, ORANGE, 5)
    b += t("Sans", "Bold", EYE, 150, w - 110, 125, INK, "middle")
    b += t("Sans", "Medium", "One comic hand, eight families.", 30, 600, 100, INK)
    return b, ""


def families():
    w, row = 1600, 118
    b = f'<rect width="{w}" height="{row * 8 + 60}" fill="{PAPER}"/>'
    for i, fam in enumerate(C.FAMILIES):
        y = 30 + i * row
        if i % 2:
            b += f'<rect x="0" y="{y}" width="{w}" height="{row}" fill="{CREAM}"/>'
        b += t("Mono", "Medium", C.FAMILIES[fam]["name"], 22, 50, y + 68, ORANGE if i % 2 == 0 else TEAL)
        b += t(fam, "Regular", "Sphinx of black quartz, judge my vow. 0123456789", 46, 400, y + 76, INK, fit=1150)
    return w, row * 8 + 60, b


def weights():
    w, h = 1600, 430
    b = f'<rect width="{w}" height="{h}" fill="{NIGHT}"/>'
    x = 50
    for wt in C.WEIGHTS:
        b += t("Sans", wt, wt, 74, x, 150, CREAM) + t("Sans", wt, wt, 74, x, 270, YELLOW, italic=True)
        b += t("Mono", "Regular", str(C.WEIGHTS[wt]), 22, x, 340, GREY)
        x += max(width("Sans", wt, wt, 74), width("Sans", wt, wt, 74, True)) + 56
    return w, h, b


def code():
    w, h = 1600, 520
    b = f'<rect width="{w}" height="{h}" fill="{NIGHT}"/><rect x="40" y="40" width="{w - 80}" height="{h - 80}" rx="22" fill="#22212A"/>'
    b += "".join(f'<circle cx="{84 + 34 * i}" cy="84" r="10" fill="{c}"/>' for i, c in enumerate((ORANGE, YELLOW, TEAL)))
    lines = [(GREY, "// Comic Clank Mono: every Fira Code ligature, in a friendlier hand"),
             (CREAM, "const clank = (a, b) => a !== b && a >= 0 ? a ->> b : b <=> a;"),
             (YELLOW, "x |> f |> g   ::   <!-- www -->   0xFF   1..=9   /* === */"),
             (CREAM, f"print(\"eyes open {EYE}  eyes shut {EYE_DARK}\")"),
             (TEAL, "Il1 0O  {[()]}  <= >= != == ~= ++ -- ** //")]
    for i, (c, s) in enumerate(lines):
        b += t("Mono", "Regular", s, 34, 84, 168 + i * 66, c)
    return w, h, b


def dyslexic():
    w, h = 1600, 560
    b = f'<rect width="{w}" height="{h}" fill="{PAPER}"/>'
    for i, (fam, label, c) in enumerate((("Sans", "Comic Clank", GREY), ("Dyslexic", "Comic Clank Dyslexic", ORANGE))):
        y = 70 + i * 250
        b += t("Mono", "Medium", label, 24, 50, y, c)
        b += t(fam, "Regular", "bdpq  nu  mw  Il1  0O  ij", 104, 50, y + 125, INK, fit=1500)
        b += t(fam, "Regular", "Was it a bad pub quiz? No: dab, bad, pad, qat.", 36, 50, y + 190, INK, fit=1500)
    return w, h, b


def world():
    w, h = 1600, 560
    b = f'<rect width="{w}" height="{h}" fill="{CREAM}"/>'
    rows = [("Latin", "Žluťoučký kůň, Grüße, ¿Qué niño? Łódź, Ærøskøbing, İstanbul"),
            ("Cyrillic", "Широкая электрификация южных губерний даст толчок"),
            ("Greek", "Ξεσκεπάζω την ψυχοφθόρα βδελυγμία. Ὀδυσσεύς"),
            ("Marks", "Z\u0351\u0306a\u030a\u0304l\u035bg\u0308\u0301o\u0303\u0307 stacks: ạ̈ ệ ṏ ṝ ǖ   ½ ¼ ¾ ⅝   © ® ™   → ≠ ≤ ≥"),
            ("Eyes", f"{EYE} {EYE_DARK}   typed as  :clanker_eyeluminatti:  and  :clanker_eyeluminatti_dark:")]
    for i, (label, s) in enumerate(rows):
        y = 92 + i * 98
        b += t("Mono", "Medium", label, 22, 50, y, ORANGE)
        if i == 4:  # the eyes shaped, the shortcut text as typed
            eyes, rest = s[:3], s[3:]
            b += t("Sans", "Regular", eyes, 44, 230, y + 4, INK) + t("Mono", "Regular", rest, 30, 230 + width("Sans", "Regular", eyes, 44), y, INK, lig=False, fit=1150)
        else:
            b += t("Serif" if i < 3 else "Sans", "Regular", s, 44, 230, y + 4, INK, fit=1320)
    return w, h, b


def main():
    for name, dark in (("hero", False), ("hero-dark", True)):
        b, d = paper(1600, 640, "Comic Clank", dark)
        save(name, 1600, 640, b, d)
    for name, (b, d) in (("social-paper", paper(1280, 640, "Comic Clank")), ("social-paper-dark", paper(1280, 640, "Comic Clank", True)),
                         ("social-ink", ink(1280, 640)),
                         ("social-pop", pop(1280, 640)), ("social-specimen", specimen(1280, 640))):
        save(name, 1280, 640, b, d)
    for name, fn in (("families", families), ("weights", weights), ("code", code), ("dyslexic", dyslexic), ("world", world)):
        w, h, b = fn()
        save(name, w, h, b)


if __name__ == "__main__":
    main()
