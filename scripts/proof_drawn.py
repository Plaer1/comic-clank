"""Proof sheet for pipeline/drawn: the new glyphs of each family next to a system-font reference.

  uv run --with pillow python scripts/proof_drawn.py OUT.png [-f Sans -f Mono ...] [-w Regular -w Bold]
      [--italic] [--only 0F64,0F65] [--size 160]

Draws on the release fonts in fonts/<family>/TTF/ (their final outlines, as features_for sees
them in the build); a family with no release font yet is skipped and named. Each row: the
reference (the first macOS font that has the character; cached in build/proof_drawn_refs.json),
then per font the new glyph between two o's (a mark sits on an o), with baseline, x-height and
cap-height lines. Overflow of a mono cell shows as a red cell edge.
"""
import argparse
import json
import math
import sys
import unicodedata
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTCollection, TTFont
from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline import config as C, drawn  # noqa: E402
from pipeline.geom import bounds, remap  # noqa: E402
from pipeline.mono import ITALIC_MID  # noqa: E402
from pipeline.glyphs import _load  # noqa: E402

REFS = ROOT / "build" / "proof_drawn_refs.json"
SYSTEM = [Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
PREFER = ("Kailasa", "Kohinoor", "Sangam", "Mshtakan", "Kefa", "Euphemia", "Hiragino", "AppleSDGothic", "Geeza", "Noto", "STIX", "Apple Symbols", "Menlo")


class Flat(BasePen):
    """Outline as polygons (curves cut into straight pieces)."""

    def __init__(self):
        super().__init__(None)
        self.polys, self.cur = [], []

    def _moveTo(self, p):
        self.cur = [p]

    def _lineTo(self, p):
        self.cur.append(p)

    def _curveToOne(self, a, b, c):
        p0 = self.cur[-1]
        for i in range(1, 13):
            t = i / 12
            m = 1 - t
            self.cur.append((m ** 3 * p0[0] + 3 * m * m * t * a[0] + 3 * m * t * t * b[0] + t ** 3 * c[0],
                             m ** 3 * p0[1] + 3 * m * m * t * a[1] + 3 * m * t * t * b[1] + t ** 3 * c[1]))

    def _qCurveToOne(self, a, b):
        p0 = self.cur[-1]
        for i in range(1, 9):
            t = i / 8
            m = 1 - t
            self.cur.append((m * m * p0[0] + 2 * m * t * a[0] + t * t * b[0], m * m * p0[1] + 2 * m * t * a[1] + t * t * b[1]))

    def _closePath(self):
        if len(self.cur) > 2:
            self.polys.append(self.cur)
        self.cur = []

    _endPath = _closePath


def raster(path, scale, w, h, ox, oy):
    """Even-odd fill of a skia path: font units -> an L image w x h, origin at (ox, oy) pixels."""
    pen = Flat()
    path.draw(pen)
    out = Image.new("L", (w, h), 0)
    for poly in pen.polys:
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).polygon([(ox + x * scale, oy - y * scale) for x, y in poly], fill=255)
        out = ImageChops.logical_xor(out.convert("1"), m.convert("1")).convert("L")
    return out


def system_refs(cps):
    cache = json.loads(REFS.read_text()) if REFS.exists() else {}
    want = [u for u in cps if str(u) not in cache]
    if want:
        files = sorted({p for d in SYSTEM if d.exists() for p in d.iterdir() if p.suffix.lower() in (".ttf", ".otf", ".ttc")},
                       key=lambda p: (not any(k in p.name for k in PREFER), p.name))
        for path in files:
            try:
                fonts = TTCollection(str(path)).fonts if path.suffix.lower() == ".ttc" else [TTFont(str(path), lazy=True)]
            except Exception:
                continue
            for i, f in enumerate(fonts):
                cm = f.getBestCmap() or {}
                for u in [u for u in want if u in cm]:
                    cache[str(u)] = [str(path), i]
                want = [u for u in want if str(u) not in cache]
            if not want:
                break
        for u in want:
            cache[str(u)] = None
        REFS.parent.mkdir(exist_ok=True)
        REFS.write_text(json.dumps(cache))
    return {u: cache.get(str(u)) for u in cps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("-f", "--family", action="append", choices=list(C.FAMILIES))
    ap.add_argument("-w", "--weight", action="append", choices=list(C.WEIGHTS))
    ap.add_argument("--italic", action="store_true")
    ap.add_argument("--only", help="code points, hex, comma separated")
    ap.add_argument("--size", type=int, default=160)
    a = ap.parse_args()
    cps = sorted(int(x, 16) for x in a.only.split(",")) if a.only else sorted(drawn.recipes())
    cps = [u for u in cps if u in drawn.recipes()]
    if not cps:
        sys.exit("no recipes for those code points yet")
    fonts = []
    for fam in a.family or list(C.FAMILIES):
        for w in a.weight or ["Regular"]:
            p = ROOT / "fonts" / C.FAMILIES[fam]["name"] / "TTF" / f"{C.file_stem(fam, w, a.italic)}.ttf"
            if not p.exists():
                print("skipped, no release font yet:", p.relative_to(ROOT))
                continue
            gs = _load(TTFont(str(p)), "release")
            out, info = drawn.add(gs, fam, w, a.italic, only=set(cps))
            fonts.append((f"{C.FAMILIES[fam]['name'][12:] or 'Sans'} {w}{' Italic' if a.italic else ''}", fam, gs, out))
    refs = system_refs(cps)
    s, k = a.size, a.size / 1000
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if a.italic else 0.0
    colw = int(3.2 * s)
    rowh = int(1.75 * s)
    head = 28
    im = Image.new("RGB", (colw * (len(fonts) + 1) + 20, head + rowh * len(cps)), "white")
    d = ImageDraw.Draw(im)
    label = ImageFont.load_default(size=14)
    for j, (title, *_rest) in enumerate([("system reference",)] + fonts):
        d.text((10 + j * colw, 6), title, fill=(90, 90, 90), font=label)
    for i, u in enumerate(cps):
        y0 = head + i * rowh
        base = y0 + int(1.25 * s)
        name = f"U+{u:04X} {unicodedata.name(chr(u), '?').title()}"
        d.line([(0, y0), (im.width, y0)], fill=(225, 225, 225))
        d.text((10, y0 + 4), name[:46], fill=(90, 90, 90), font=label)
        r = refs[u]
        if r:
            f = ImageFont.truetype(r[0], s, index=r[1])
            bx0, _, bx1, _ = f.getbbox(chr(u), anchor="ls")
            d.text((10 + colw / 2 - (bx0 + bx1) / 2, base), chr(u), font=f, fill="black", anchor="ls")
            d.text((10, y0 + rowh - 18), Path(r[0]).stem[:40], fill=(150, 150, 150), font=label)
        else:
            d.text((10, base - 20), "(no system font has it)", fill=(150, 150, 150), font=label)
        for j, (title, fam, gs, out) in enumerate(fonts, start=1):
            x = 10 + j * colw
            for yy, col in ((0, (200, 200, 200)), (gs["x"].bounds[3], (230, 200, 200)), (gs["H"].bounds[3], (200, 200, 230))):
                d.line([(x, base - yy * k), (x + colw - 20, base - yy * k)], fill=col)
            n = f"uni{u:04X}"
            if n not in out:
                d.text((x, base - 20), "(not drawn)", fill="red", font=label)
                continue
            g, o = out[n], gs["o"]
            lead = x + 0.5 * s  # room on the left for marks wider than the o they sit on
            pen = lead
            parts = [(o.path, pen)]
            pen += o.adv * k
            if g.mark:
                ox0, _, ox1, _ = bounds(o.path)
                parts.append((g.path, lead + (ox0 + ox1) / 2 * k))
            else:
                # overflow judged as mono.py judges it: italic ink deslanted about ITALIC_MID
                ink = bounds(remap(g.path, lambda px, py: (px - (py - ITALIC_MID) * tan, py)) if tan else g.path)
                spill = C.FAMILIES[fam]["mono"] and (ink[0] < 0 or ink[2] > g.adv)
                d.rectangle([pen, base - C.ASCENT * k, pen + g.adv * k, base - C.DESCENT * k],
                            outline=(255, 120, 120) if spill else (235, 235, 235))
                parts.append((g.path, pen))
                pen += g.adv * k
                parts.append((o.path, pen))
            for path, px in parts:
                im.paste((0, 0, 0), (x, y0), raster(path, k, colw - 10, rowh, px - x, base - y0))
    im.save(a.out)
    print(a.out, f"{len(cps)} characters x {len(fonts)} fonts")


if __name__ == "__main__":
    main()
