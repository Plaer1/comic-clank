"""What a pipeline/drawn recipe draws with: this font's own pen, parts, metrics and spacing.

A recipe is a function of a Kit that returns a Shape. It draws upright in font units (UPM 1000,
baseline 0, y up); the kit slants italics and spaces the result afterwards:

  k.stroke("M 100 0 L 100 487", ..., w=None)   SVG path data drawn with this font's round pen:
                                                round caps and joins, width w (default k.stem;
                                                k.t is the accents' stroke). Open or closed (Z).
                                                move=f(x, y) -> (x, y): applied to the centre
                                                lines first (Ლ: ლ on the capital height).
  k.fill("M ... Z", ...)                        SVG path data filled as it is
  k.spline((x, y), ..., closed=False)           SVG path data of a smooth curve through the points
  k.ellipse(cx, cy, rx, ry)                     SVG path data of a closed ellipse (stroke it: a ring)
  k.dot(x, y, d=None)                           a round dot, the period's size unless d is given
  k.part("o")                                   an existing glyph of this font, upright
  geometry: union, intersect, difference, translate, scale, rot, fliph, flipv, rect, bounds, put

Metrics: k.xh, k.cap, k.asc, k.desc (this font's x, H, l and p), k.stem, k.t, k.dot_d, k.cell
(the width a glyph should fill: 600 or 1200 in mono, the o's advance otherwise), k.TOP and k.BELOW
(where marks above start / marks below end), k.oy (height of the stroke overlays). Flags: k.mono,
k.serif, k.dys, k.italic, k.weight, k.family.

Shapes: Shape(path) is a spacing glyph (mono: centred in its cell; proportional: this font's
sidebearings). k.top(p), k.bottom(p), k.overlay(p) make zero-width marks drawn centred on x = 0,
placed the way pipeline/marks.py places its marks; features.mark_features gives them anchors.
Pieces must stay apart (or joined) at every weight: compat.py pairs contours across the five
masters and remakes a glyph whose pieces weld or split.
"""
import math
from dataclasses import dataclass

from fontTools.svgLib.path import parse_path

from .. import config as C
from ..geom import Path, _stroked, bounds, clean, difference, intersect, rect, remap, scale, stem_widths, translate, union
from ..italic import OY
from ..marks import BELOW, fliph, flipv, put, rot
from ..mono import ITALIC_MID, _runs

__all__ = ["Kit", "Shape", "union", "intersect", "difference", "translate", "scale", "rot", "fliph", "flipv", "rect", "bounds", "put"]

K = 0.5523  # cubic handle for a quarter ellipse


@dataclass
class Shape:
    path: Path
    cls: str = ""        # "" spacing glyph; "top" | "bottom" | "overlay": zero-width mark
    ax: float = 0        # upright anchor x of a mark (its ink is centred on x = 0)
    ay: float = None     # anchor y of a mark; None: the height marks of that class use
    base: str = ""       # a glyph drawn on k.part(base) left where it is: keeps that glyph's advance and place,
                         # as accented letters keep their base's (no respacing, slanted back exactly)


class Kit:
    def __init__(self, gs, family, weight, italic):
        f = C.FAMILIES[family]
        self.gs, self.family, self.weight, self.italic = gs, family, weight, italic
        self.mono, self.serif, self.dys = f["mono"], f["serif"], f["dyslexic"]
        self.tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
        self.xh = bounds(self.part("x"))[3]
        self.cap = bounds(self.part("H"))[3]
        self.asc = bounds(self.part("l"))[3]
        self.desc = bounds(self.part("p"))[1]
        self.stem = max(stem_widths(self.part("l"), self.xh / 2))
        mb = bounds(self.part("uni0304"))
        self.t = mb[3] - mb[1]                          # the macron: the accents' stroke
        db = bounds(self.part("period"))
        self.dot_d = min(db[2] - db[0], db[3] - db[1])
        self.cell = C.MONO_ADV if self.mono else round(gs["o"].adv)
        self.TOP = bounds(self.part("uni0302"))[1]     # where the ink of a mark above starts
        self.BELOW = -BELOW                              # where the ink of a mark below ends
        sb_ = bounds(self.part("uni0335")) if "uni0335" in gs else None
        self.oy = (sb_[1] + sb_[3]) / 2 if sb_ else self.xh / 2
        o = self.part("o")
        ob = bounds(o)
        self.sb = ((ob[0]) + (gs["o"].adv - ob[2])) / 2   # proportional: the o's sidebearings, so Dyslexic's wider tracking follows
        self.min_adv = gs["period"].adv                   # proportional: no glyph narrower than the period

    # -- this font's parts and pen
    def part(self, name):
        return remap(self.gs[name].path, lambda x, y: (x - y * self.tan, y))

    def _path(self, data):
        p = Path()
        pen = p.getPen()
        for d in data:
            parse_path(d, pen)
        return p

    def stroke(self, *data, w=None, move=None):
        # one subpath at a time: skia strokes heavily overlapping subpaths into specks (lam + yeh at pen 144)
        out = Path()
        p = self._path(data)
        for c in (remap(p, move) if move else p).contours:
            q = Path()
            c.draw(q.getPen())
            out = union(out, _stroked(q, (w or self.stem) / 2))
        return clean(out)

    def fill(self, *data):
        return clean(self._path(data))

    def spline(self, *pts, closed=False):
        """Catmull-Rom curve through the points, as SVG path data."""
        n = len(pts)
        at = (lambda i: pts[i % n]) if closed else (lambda i: pts[min(max(i, 0), n - 1)])
        out = [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"]
        for i in range(n if closed else n - 1):
            p0, p1, p2, p3 = at(i - 1), at(i), at(i + 1), at(i + 2)
            c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
            c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
            out.append(f"C {c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}")
        return " ".join(out) + (" Z" if closed else "")

    def ellipse(self, cx, cy, rx, ry):
        kx, ky = rx * K, ry * K
        return (f"M {cx + rx} {cy} C {cx + rx} {cy + ky} {cx + kx} {cy + ry} {cx} {cy + ry} "
                f"C {cx - kx} {cy + ry} {cx - rx} {cy + ky} {cx - rx} {cy} "
                f"C {cx - rx} {cy - ky} {cx - kx} {cy - ry} {cx} {cy - ry} "
                f"C {cx + kx} {cy - ry} {cx + rx} {cy - ky} {cx + rx} {cy} Z")

    def dot(self, x, y, d=None):
        r = (d or self.dot_d) / 2
        return self.fill(self.ellipse(x, y, r, r))

    # -- marks, placed as pipeline/marks.py places its own
    def top(self, p, ax=0):
        return Shape(put(p, bottom=self.TOP), "top", ax)

    def bottom(self, p, ax=0):
        return Shape(put(p, top=self.BELOW), "bottom", ax)

    def overlay(self, p, cy=None):
        return Shape(put(p, cy=self.oy if cy is None else cy), "overlay")

    # -- after the recipe: spacing and slant (the module calls these)
    def space(self, p, wide):
        x0, y0, x1, y1 = bounds(p)
        if self.mono:
            cell = C.MONO_ADV * (2 if wide else 1)
            # centred as mono.py's middle() centres the font's own glyphs: on the mid-height body
            xs = [v for f in (0.3, 0.5, 0.7) for r in _runs(p, y0 + f * (y1 - y0)) for v in r]
            mid = (min(xs) + max(xs)) / 2 if xs else (x0 + x1) / 2
            return cell, translate(p, cell / 2 - mid)
        adv = max(round(x1 - x0 + 2 * self.sb), self.min_adv)
        return adv, translate(p, (adv - (x1 - x0)) / 2 - x0)

    def slant(self, p, oy=None):
        """Italic shear about the height this family's own italics are centred at: mono.ITALIC_MID in a
        mono cell, italic.OY otherwise. Marks pass oy=0, as marks.py slants them."""
        if oy is None:
            oy = ITALIC_MID if self.mono else OY
        return remap(p, lambda x, y: (x + (y - oy) * self.tan, y)) if self.tan else p
