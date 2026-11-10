"""S7 mono: every glyph 600 wide (marks 0). OWNER: S7 worker.

Contract:
  monospace(gs, weight, dyslexic) -> GlyphSet   (new set; input untouched)

Rules by origin:
  - "fira": already drawn for 600 cells. Geometry and advance kept, so box drawing,
    ligatures, spacers and .seq pieces stay where S6 expects them.
  - "neue" (and "built" glyphs whose base is Neue): proportional, so fitted.
      * wider than ROOM: condensed about the ink's left edge, then the vertical-stem
        weight lost to condensing is put back with a horizontal-only embolden (outline
        stretched STRETCH x vertically, emboldened, unstretched: horizontals gain ~1/STRETCH).
      * i j l r (and dotless/Cyrillic/accented forms): Fira-style mono forms, drawn
        as round-capped strokes (flag, foot, l tail) sized from the glyph's own stem.
      * everything else keeps its sidebearing balance: the advance box is centred.
    Italics are fitted in unslanted space so the slant angle survives condensing.
  - "built" accented glyphs reuse their base's fit (same scale, shift, slabs), so marks
    stay aligned. If that spills out of the cell they are shifted in, else refitted alone.
  - "built" ligatures (.liga made of Neue parts) are rebuilt from the fitted parts at
    Fira's component offsets, keeping Fira's negative-LSB placement.
  - Neue/built combining marks: adv 0, recentred over the previous 600 cell (x = -300).
"""
import math

from . import config as C
from pathops import PathOpsError

from .geom import (Path, _stroked, bounds, clean, difference, embolden, intersect, is_empty, rect,
                   remap, scale, translate, union)

ADV = C.MONO_ADV
ROOM = 530        # widest ink before condensing (mockup value: 35 units each side)
STRETCH = 8.0     # vertical stretch for the horizontal-only embolden
FAR = 5000
SPILL = (-20, ADV + 20)
GAP_KEEP = 0.5   # stem regain may use at most this share of the mean mid-height counter (Bold M W)
ITALIC_MID = 300  # italic ink is judged deslanted about this height
CELL_FIXED = (".liga", ".spacer", ".seq")
MID_Y = 250       # stem probe height (below every x-height, above every descender)

# Root Neue glyph -> mono form. Accented/Cyrillic forms resolve to these through components.
SLAB = {"i": "i", "dotlessi": "i", "j": "j", "uni0237": "j", "l": "l", "r": "r"}
# Stroke lengths (centreline, from the stem centre), from Fira 400's i j l r scaled to CC.
FLAG = {"i": 150, "j": 180, "l": 165, "r": 90}
FOOT = {"i": (160, 160), "r": (90, 115)}
TAIL_R, TAIL_X, TAIL_RISE = 85, 205, 18


def _shear(p, t):
    return p if not t else remap(p, lambda x, y: (x + y * t, y))


def hbolden(p, d):
    """Grow vertical edges outward by d per side; horizontals gain only ~d/STRETCH."""
    if d <= 0 or is_empty(p):
        return p
    for st in (STRETCH, STRETCH * 0.97, STRETCH * 1.03):  # skia's union sometimes fails on one exact geometry
        try:
            return scale(embolden(clean(scale(p, 1, st)), d), 1, 1 / st)
        except PathOpsError:
            continue
    return embolden(p, d * 0.6)  # shortcut: uniform fallback (never hit in the checked styles)


def _stroke(pts, w):
    """Round-capped stroke of width w along a polyline/curve spec: [(x, y) | ((c1), (c2), (p))]."""
    p = Path()
    pen = p.getPen()
    pen.moveTo(pts[0])
    for q in pts[1:]:
        if isinstance(q[0], tuple):
            pen.curveTo(*q)
        else:
            pen.lineTo(q)
    pen.endPath()
    return _stroked(p, w / 2)


def _runs(p, y):
    return sorted((c.bounds[0], c.bounds[2]) for c in intersect(p, rect(-FAR, y - 1, FAR, y + 1)).contours)


def slab(p, kind, tail=True):
    """Add Fira-style mono flag/foot/tail to an i j l r outline (unslanted, upright coords)."""
    runs = _runs(p, MID_Y)
    if not runs:
        return p  # shape we don't recognise (e.g. a replaced dyslexic form): leave it
    x0, x1 = runs[-1] if kind == "j" else runs[0]
    cx, sw = (x0 + x1) / 2, x1 - x0
    col = [c.bounds for c in intersect(p, rect(cx - 3, -FAR, cx + 3, FAR)).contours]
    stem = next((b for b in col if b[1] <= MID_Y <= b[3]), None)
    if stem is None:
        return p
    ybot, ytop = stem[1], stem[3]
    low = [r for r in _runs(p, ybot + 30) if r[0] <= cx <= r[1]]
    swb = low[0][1] - low[0][0] if low else sw  # bottom-weighted stem width
    swb = min(swb, 1.4 * sw)
    out = union(p, _stroke([(cx, ytop - sw / 2), (cx - FLAG[kind], ytop - sw / 2)], sw))
    if kind in FOOT:
        a, b = FOOT[kind]
        out = union(out, _stroke([(cx - a, ybot + swb / 2), (cx + b, ybot + swb / 2)], swb))
    elif kind == "l" and tail:
        yb = ybot + swb / 2
        ycut = yb + TAIL_R + 20
        out = difference(out, rect(cx - sw, ybot - 60, cx + sw, ycut))
        k = TAIL_R * 0.5523
        out = union(out, _stroke([(cx, ycut + 20), (cx, yb + TAIL_R),
                                  ((cx, yb + TAIL_R - k), (cx + TAIL_R - k, yb), (cx + TAIL_R, yb)),
                                  (cx + TAIL_X, yb + TAIL_RISE)], swb))
    return out


class _Fitter:
    def __init__(self, gs, stem, tan, dyslexic):
        self.gs, self.stem, self.tan, self.dys = gs, stem, tan, dyslexic
        self.params, self.out = {}, {}

    def ink(self, p):
        """Ink box; italics measured deslanted about ITALIC_MID so the lean itself isn't spill."""
        return bounds(remap(p, lambda x, y: (x - (y - ITALIC_MID) * self.tan, y)) if self.tan else p)

    def kind(self, name, seen=()):
        """Slab form of a glyph: its own, or its base's through components."""
        if name in SLAB:
            return SLAB[name]
        g = self.gs.get(name)
        b = self.base(g) if g else None
        return self.kind(b, seen + (name,)) if b and b not in seen else None

    def base(self, g):
        for c, _, _ in g.components:
            if c in self.gs and c != g.name and not self.gs[c].mark:
                return c
        return None

    def transform(self, p, prm):
        """prm = (k, x0, d, kind, dx): condense about x0 by k, regain d, slabs, reshear, shift."""
        k, x0, d, kind, dx = prm
        if k == 1 and not kind:
            return translate(p, dx)
        u = _shear(p, -self.tan)
        if k != 1:
            u = hbolden(remap(u, lambda x, y: (x0 + (x - x0) * k, y)), d / 2)
        if kind:
            u = slab(u, kind, tail=not self.dys)  # S9 already gives dyslexic l a foot curl
        return translate(_shear(u, self.tan), dx)

    def own_params(self, g, kind):
        u = _shear(g.path, -self.tan)
        x0, y0, x1, y1 = bounds(u)
        ink, s = x1 - x0, self.stem
        k = (ROOM - s) / (ink - s) if ink > ROOM else 1.0
        d = (1 - k) * s
        if k != 1:  # keep counters open: 4 full Bold strokes don't fit in ROOM, so M/W regain less
            runs = _runs(remap(u, lambda x, y: (x0 + (x - x0) * k, y)), (y0 + y1) / 2)
            gaps = [b[0] - a[1] for a, b in zip(runs, runs[1:])]
            if gaps:
                d = min(d, GAP_KEEP * sum(gaps) / len(gaps))
        prm = (k, x0, d, kind, 0)
        if k == 1 and not kind:
            return prm[:4] + ((ADV - g.adv) / 2,)  # keep the designed sidebearing balance
        bx0, _, bx1, _ = self.ink(self.transform(g.path, prm))
        return prm[:4] + (ADV / 2 - (bx0 + bx1) / 2,)

    def param_for(self, name):
        if name not in self.params:
            g = self.gs[name]
            if g.origin == "fira" and g.adv == ADV:
                self.params[name] = (1.0, 0, 0, None, 0)
            elif g.origin == "fira":  # Fira glyph a later stage (S9) respaced: refit, no mono forms
                self.params[name] = self.own_params(g, None)
            else:
                b = self.base(g)
                self.params[name] = self.param_for(b) if b else self.own_params(g, self.kind(name))
        return self.params[name]

    def fit(self, name):
        if name in self.out:
            return self.out[name]
        g = self.gs[name]
        if g.origin == "fira" and (g.adv == ADV or g.mark):
            r = g
        elif g.origin == "fira" and any(t in name for t in CELL_FIXED):
            r = g.with_(adv=ADV)  # S6 places these by exact negative LSB: never move
        elif g.mark:
            r = g
            if not is_empty(g.path):
                x0, _, x1, _ = bounds(g.path)
                r = g.with_(path=translate(g.path, -ADV / 2 - (x0 + x1) / 2), adv=0)
        elif ".liga" in name and g.components:
            parts = [translate(self.fit(c).path, dx + dy * self.tan, dy) for c, dx, dy in g.components]
            p = parts[0]
            for q in parts[1:]:
                p = union(p, q)
            r = g.with_(path=p, adv=ADV)
        elif is_empty(g.path):
            r = g.with_(adv=ADV)
        else:
            p = self.transform(g.path, self.param_for(name))
            x0, _, x1, _ = self.ink(p)
            if x1 - x0 > SPILL[1] - SPILL[0]:  # too wide even shifted: fit this glyph on its own
                p = self.transform(g.path, self.own_params(g, None))  # plain condense: mono forms would widen it again
                x0, _, x1, _ = self.ink(p)
            if x0 < SPILL[0] or x1 > SPILL[1]:  # shift in, keeping the base's shape
                lo, hi = (0, ADV) if x1 - x0 <= ADV else SPILL
                p = translate(p, lo - x0 if x0 < lo else hi - x1)
            r = g.with_(path=p, adv=ADV)
        self.out[name] = r
        return r


def _italic_tan(gs):
    """Slant of the Neue `l` stem; italics are fitted unslanted. 0 for uprights."""
    l = gs.get("l")
    if l is None:
        return 0.0
    a, b = _runs(l.path, 150), _runs(l.path, 450)
    if not a or not b:
        return 0.0
    t = (sum(b[0]) - sum(a[0])) / 2 / 300
    return math.tan(math.radians(-C.ITALIC_ANGLE)) if t > 0.1 else 0.0


def target_stem(weight, dyslexic):
    """Stem the fit restores: config.stem plus S2's unscaled +4*s/side base boost (measured l: 72 Sans, 88 Dys)."""
    return C.stem(weight, dyslexic) + 8 * (C.DYS_DYNAMICS if dyslexic else C.SANS_DYNAMICS)


def monospace(gs, weight, dyslexic):
    f = _Fitter(gs, target_stem(weight, dyslexic), _italic_tan(gs), dyslexic)
    return gs.mapped(lambda g: f.fit(g.name))
