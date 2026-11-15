"""S7 mono: every glyph 600 wide (marks 0). OWNER: S7 worker.

Contract:
  monospace(gs, weight, dyslexic) -> GlyphSet   (new set; input untouched)

Rules by origin:
  - "fira": already drawn for 600 cells. Geometry and advance kept, so box drawing,
    ligatures, spacers and .seq pieces stay where S6 expects them.
  - "neue" (and "built" glyphs whose base is Neue): proportional, so fitted.
      * wider than ROOM: condensed, then the vertical-stem weight lost to condensing is
        put back with a horizontal-only embolden (outline stretched STRETCH x vertically,
        emboldened, unstretched: horizontals gain ~1/STRETCH). Very wide glyphs may use
        the cell up to ROOM_MAX. When full stems would close the counters (Bold M W m w),
        the inner strokes get lighter and the outer strokes are stretched back towards
        full weight (see _Fitter.condense).
      * i j l r ł (and dotless/Cyrillic/accented forms): Fira-style mono forms, drawn
        as round-capped strokes (flag, foot, l tail) sized from the glyph's own stem.
      * everything else keeps its sidebearing balance: the advance box is centred,
        then nudged so the ink keeps MARGIN to the cell edge (neighbours never touch).
    Italics are fitted in unslanted space so the slant angle survives condensing.
  - "built" accented glyphs reuse their base's fit (same scale, shift, slabs), so marks
    stay aligned. If that spills out of the cell they are shifted in, else refitted alone.
  - "built" ligatures (.liga made of Neue parts) are rebuilt from the fitted parts at
    Fira's component offsets, keeping Fira's negative-LSB placement.
  - Combining marks: adv 0, outline untouched (features.mark_features places them).
"""
import math
import unicodedata

from . import config as C
from pathops import PathOpsError

from .dynamics import components
from .topology import REDRAWN, of_path
from .unweld import TIGHT_FLOOR, tight
from .geom import (Path, _stroked, bounds, clean, difference, embolden, intersect, is_empty, rect,
                   remap, scale, thin, translate, union)

ADV = C.MONO_ADV
ROOM = 530        # widest ink before condensing (mockup value: 35 units each side)
ROOM_MAX = 575    # very wide glyphs (M W m) may use the cell up to this ink width
ROOM_TIGHT = 585  # ... and glyphs whose strokes can't all stay full weight (Bold M W w) up to this
ROOM_GROW = 0.3   # share of the excess over ROOM a wide glyph keeps
MARGIN = 12       # clear space kept between fitted ink and the cell edge
COUNTER = 0.4     # mean mid-height counter >= this x the inner stroke weight
INNER_DROP = 0.42  # most weight the inner strokes may lose (share of the stem)
OUTER_DROP = (0.0, 0.12)  # most weight an outer stroke may lose: upright stem, diagonal
FOOT_GAP = 0.2    # feet of neighbouring strokes stay this x the stem apart
BLEND = 0.4       # easing band of an outer-stroke stretch, x the stroke width
STRETCH = 8.0     # vertical stretch for the horizontal-only embolden
BAR_FOLLOW = 0.8  # clogged squeezed glyphs: share of the weight the uprights lost that the bars give up too
FAR = 5000
SPILL = (-20, ADV + 20)
ITALIC_MID = 300  # italic ink is judged deslanted about this height
CELL_FIXED = (".liga", ".spacer", ".seq")
# Stroke weight a condensed glyph gets back, tried in order until the fit keeps the glyph's pieces
# and holes: the embolden can weld slabs, accents and tight joins (serifed Bold Ω, Greek capitals
# with breathings). 0 is a plain squeeze, which cannot change them.
REGAIN = (1.0, 0.6, 0.3, 0.0)
MID_Y = 250       # stem probe height (below every x-height, above every descender)
PROBES = (130, 190, 250)

# Root Neue glyph -> mono form. Accented/Cyrillic forms resolve to these through components.
SLAB = {"i": "i", "dotlessi": "i", "j": "j", "uni0237": "j", "l": "l", "lslash": "l", "r": "r"}
# Stroke lengths (centreline, from the stem centre), from Fira 400's i j l r scaled to CC.
FLAG = {"i": 150, "j": 180, "l": 165, "r": 90}
FOOT = {"i": (160, 160), "r": (90, 115)}
TAIL_R, TAIL_X, TAIL_RISE = 85, 205, 18


def _shear(p, t):
    return p if not t else remap(p, lambda x, y: (x + y * t, y))


UNIFORM = []  # hbolden calls that fell back to a uniform embolden (should stay empty)


def hbolden(p, d):
    """Grow vertical edges outward by d per side; horizontals gain only ~d/STRETCH."""
    if d <= 0 or is_empty(p):
        return p
    # skia's union sometimes fails on one exact geometry. Condensed AE at Medium fails near 8x
    # at every offset the fit tries, and passes at 6x and 10x.
    for st in (STRETCH, STRETCH * 0.97, STRETCH * 1.03, STRETCH * 0.75, STRETCH * 1.25):
        try:
            return scale(embolden(clean(scale(p, 1, st)), d), 1, 1 / st)
        except PathOpsError:
            continue
    UNIFORM.append(d)
    for k in (0.6, 0.57, 0.63):  # uniform fallback: horizontals get heavier too. Not hit in any built style.
        try:
            return embolden(clean(p), d * k)
        except PathOpsError:
            continue
    return p  # shortcut: this glyph keeps lighter stems after condensing; redraw it if it shows


def vthin(p, d):
    """Shrink horizontal edges inward by d per side (bars get 2 d lighter); uprights lose only
    ~d/STRETCH. Drawn to the same height. p itself when skia fails or pieces or holes change."""
    if d < 1.5 or is_empty(p):
        return p
    _, y0, _, y1 = bounds(p)
    for st in (STRETCH, STRETCH * 0.97, STRETCH * 1.03):
        try:
            q = clean(scale(thin(clean(scale(p, st, 1)), d), 1 / st, 1))
        except PathOpsError:
            continue
        _, b0, _, b1 = bounds(q)
        if of_path(q) != of_path(p) or b1 - b0 < 0.5 * (y1 - y0) or not 0.4 < abs(q.area) / abs(clean(p).area) < 1:
            continue
        ky = (y1 - y0) / (b1 - b0)
        return remap(q, lambda x, y: (x, y0 + (y - b0) * ky))
    return p


def widen(u, side):
    """Stretch one outer stroke to full weight. side = (t, ym, lo, hi, a, left): in
    coordinates sheared so the stroke stands upright (x - t*(y - ym)), x in [lo, hi] is
    scaled by a, eased back to 1 over BLEND x the stroke width on both sides. The glyph's
    interior stays put, so the stroke grows outward and no counter closes."""
    t, ym, lo, hi, a, left = side
    b = BLEND * (hi - lo)
    n = 120
    x0, x1 = lo - b, hi + b
    step = (x1 - x0) / n

    def slope(x):
        e = (lo - x) / b if x < lo else (x - hi) / b if x > hi else 0.0
        e = min(1.0, max(0.0, e))
        return a + (1 - a) * e * e * (3 - 2 * e)

    acc = [0.0]  # integral of (slope - 1) from x0
    for i in range(n):
        acc.append(acc[-1] + step * (slope(x0 + (i + 0.5) * step) - 1))
    total = acc[-1]

    def grow(x):  # extra length accumulated between x0 and x
        if x <= x0:
            return 0.0
        if x >= x1:
            return total
        q = (x - x0) / step
        i = min(n - 1, int(q))
        return acc[i] + (acc[i + 1] - acc[i]) * (q - i)

    def f(x, y):
        off = t * (y - ym)
        xs = x - off
        return (xs + grow(xs) - (total if left else 0.0) + off, y)
    return remap(u, f)


def outer_stroke(u, x0, y0, x1, y1, s, left):
    """(t, ym, lo, hi, perpendicular weight) of the outermost stroke on one side, or None
    when that side isn't a clean stroke. Probed where the run is narrow: joins (M's vertex,
    m's arches, W's feet) make the run wide and are skipped."""
    h = y1 - y0
    hits = []
    for f in (0.28, 0.4, 0.5, 0.6, 0.7):
        runs = _runs(u, y0 + f * h)
        if len(runs) >= 2:
            hits.append((y0 + f * h, runs[0] if left else runs[-1]))
    if len(hits) < 2:
        return None
    wmin = min(r[1] - r[0] for _, r in hits)
    clean_ = [(y, r) for y, r in hits if r[1] - r[0] < 1.25 * wmin]
    if len(clean_) < 2 or wmin > 1.8 * s:
        return None
    (ya, ra), (yb, rb) = clean_[0], clean_[-1]
    t = ((rb[0] + rb[1]) - (ra[0] + ra[1])) / 2 / (yb - ya)
    ym = (ya + yb) / 2
    lo = (ra[0] - t * (ya - ym) + rb[0] - t * (yb - ym)) / 2
    hi = (ra[1] - t * (ya - ym) + rb[1] - t * (yb - ym)) / 2
    return t, ym, lo, hi, (hi - lo) / math.sqrt(1 + t * t)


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


def _stem(p, kind):
    """(x0, x1) of the main stem: the narrowest run over a few low probe heights (ł's slash
    and r's arm make some of them wide). j's stem is its rightmost run. The lowest probe says
    which run is the stem: higher up, the tip of ł's slash can be a run of its own beside it
    (SemiBold), and the flag and tail must not hang from that."""
    best = cx = None
    for y in PROBES:
        runs = _runs(p, y)
        if cx is not None:
            runs = [r for r in runs if r[0] <= cx <= r[1]]
        if runs:
            r = runs[-1] if kind == "j" else runs[0]
            if cx is None:
                cx = (r[0] + r[1]) / 2
            if best is None or r[1] - r[0] < best[1] - best[0]:
                best = r
    return best


DYS_TOP = 0.735      # Dyslexic: stem at the x-height / stem at mid height (all weights within 1%)
DYS_DOT_GAP = 2.0    # Dyslexic i j: white between the flag's roof and the wedge dot, x the top stem
DYS_MARK_GAP = 0.6   # ... and between the roof and any other mark above it (accents)


def dys_marks(u, kind, top):
    """Dyslexic Mono i j (and their accented forms), after the flag is on. The flag makes a roof
    under the wedge dot, and a wide squat dot close over a roof reads as a circumflex. So the
    dot is lifted to DYS_DOT_GAP x the top stem above the roof and set over the stem, not over
    roof + stem; accents keep at least DYS_MARK_GAP. Nothing goes above the ascent line."""
    if kind not in ("i", "j"):
        return u
    comps = sorted(components(u), key=lambda c: bounds(c)[1])
    if len(comps) < 2:
        return u
    body = max(comps, key=lambda c: abs(c.area)) if kind == "i" else comps[0]
    roof = bounds(body)[3]
    marks = [c for c in comps if c is not body and bounds(c)[1] >= roof - 2]
    if not marks:
        return u
    low, high = min(bounds(c)[1] for c in marks), max(bounds(c)[3] for c in marks)
    b = bounds(marks[0])
    foot = _runs(marks[0], b[1] + 0.15 * (b[3] - b[1]))  # above the round corners
    # the wedge dot: squat, standing on a flat foot most of its width (an acute stands on a point)
    # (and a circumflex on two)
    dot = len(marks) == 1 and b[3] - b[1] < 1.1 * (b[2] - b[0]) and len(foot) == 1 and foot[0][1] - foot[0][0] > 0.6 * (b[2] - b[0])
    lift = max(0.0, (DYS_DOT_GAP if dot else DYS_MARK_GAP) * top - (low - roof))
    lift = min(lift, max(0.0, C.ASCENT - 5 - high))
    dx = 0.0
    run = _stem(u, kind)
    if dot and run:
        dx = (run[0] + run[1]) / 2 - (foot[0][0] + foot[0][1]) / 2
    if abs(dx) < 5:  # already over the stem (the wedge leans a little by design)
        dx = 0.0
    if not lift and not dx:
        return u
    out = Path()
    for c in comps:
        out.addPath(translate(c, dx, lift) if any(c is m for m in marks) else c)
    return out


PINHOLE = 400.0  # units^2: a counter under this that was more than three times as large before the fit has filled


def _counters(p):
    cs = [c for c in clean(p).contours if abs(c.area) >= 30]
    out = max(cs, key=lambda c: abs(c.area)).clockwise if cs else None
    return sorted(abs(c.area) for c in cs if c.clockwise != out)


def _worse(a, b):
    """Did b lose or gain a hole, or break into more pieces than a? (Fewer pieces is an
    accent touching its letter: topology.py lists that as "merged", not as a defect.)
    Or did a counter fill: still a hole, but a pinhole (Dyslexic Mono Bold ᾋ: the stroke weight
    put back after condensing left 45 units^2 of A's 2905; ¼ ¾ Æ Ů likewise)."""
    ta, tb = of_path(a), of_path(b)
    if not (ta and tb):
        return False
    if tb[1] != ta[1] or tb[0] > ta[0]:
        return True
    try:
        return bool(ta[1]) and any(y < PINHOLE and y < 0.3 * x for x, y in zip(_counters(a), _counters(b)))
    except PathOpsError:
        return False


def slab(p, kind, tail=True, flag=True, flag_w=None):
    """Add Fira-style mono flag/foot/tail to an i j l r outline (unslanted, upright coords).
    flag_w (Dyslexic): thickness of the flag; default the stem's own at mid height."""
    run = _stem(p, kind)
    if run is None:
        return p  # shape we don't recognise (e.g. a replaced dyslexic form): leave it
    cx, sw = (run[0] + run[1]) / 2, run[1] - run[0]
    col = [c.bounds for c in intersect(p, rect(cx - 3, -FAR, cx + 3, FAR)).contours]
    stem = next((b for b in col if b[1] <= MID_Y <= b[3]), None)
    if stem is None:
        return p
    ybot, ytop = stem[1], stem[3]
    fw = min(sw, flag_w or sw)
    # a thinner flag has a smaller round tip: it runs that much further, so it ends where the full one did
    out = p if not flag else union(p, _stroke([(cx, ytop - fw / 2), (cx - FLAG[kind] - (sw - fw) / 2, ytop - fw / 2)], fw))
    if kind in FOOT:
        a, b = FOOT[kind]
        out = union(out, _stroke([(cx - a, ybot + sw / 2), (cx + b, ybot + sw / 2)], sw))
    elif kind == "l" and tail:
        ycut = ybot + sw / 2 + TAIL_R + 30
        at = [r for r in _runs(p, ycut + 20) if r[0] <= cx <= r[1]]  # the cone-widened stem where the tail takes over
        tx, tw = ((at[0][0] + at[0][1]) / 2, min(at[0][1] - at[0][0], 1.35 * sw)) if at else (cx, sw)
        yb = ybot + tw / 2
        out = difference(out, rect(cx - 1.3 * sw, ybot - 60, cx + 1.3 * sw, ycut))
        k = TAIL_R * 0.5523
        out = union(out, _stroke([(tx, ycut + 20), (tx, yb + TAIL_R),
                                  ((tx, yb + TAIL_R - k), (tx + TAIL_R - k, yb), (tx + TAIL_R, yb)),
                                  (tx + TAIL_X, yb + TAIL_RISE)], tw))
    return out


class _Fitter:
    def __init__(self, gs, stem, tan, dyslexic):
        self.gs, self.stem, self.tan, self.dys = gs, stem, tan, dyslexic
        self.params, self.out = {}, {}

    def ink(self, p):
        """Ink box; italics measured deslanted about ITALIC_MID so the lean itself isn't spill."""
        return bounds(remap(p, lambda x, y: (x - (y - ITALIC_MID) * self.tan, y)) if self.tan else p)

    def fixed(self, g):
        """A Fira glyph that keeps its cell as drawn. Not a letter whose ink leaves the cell
        (Greek capitals with breathings hang 200 units out; Dyslexic growth pushes wide Cyrillic
        out): those are fitted like any other letter. Symbols may spill by design (box drawing)."""
        if g.origin != "fira" or g.adv != ADV:
            return False
        if not any(unicodedata.category(chr(u))[0] == "L" or unicodedata.category(chr(u)) == "No"
                   for u in g.unicodes) or is_empty(g.path):  # No: fractions, which grow past the cell too
            return True
        x0, _, x1, _ = self.ink(g.path)
        return SPILL[0] <= x0 and x1 <= SPILL[1]

    def squeezed(self, g):
        # also the two-letter Cyrillic glyphs (pipeline/rare.py): regaining stroke weight in half the
        # room fills their counters; squeezed, their uprights thin as Fira's own drawing does
        return any(unicodedata.category(chr(u)) == "No" or unicodedata.normalize("NFKD", chr(u)) != chr(u)
                   or u in REDRAWN for u in g.unicodes)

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
        """prm = (shape, kind, dx): reshape the unslanted outline (None = keep), mono forms,
        reshear, shift."""
        shape, kind, dx = prm
        if shape is None and not kind:
            return translate(p, dx)
        u = _shear(p, -self.tan)
        if shape is not None:
            u = shape(u)
        if kind:
            # S9 already gives dyslexic l a foot curl. "l'" = l with a caron beside the stem top
            # (lcaron): a flag on the other side would read as a T-bar, so it gets the tail only
            if self.dys:
                top = DYS_TOP * self.stem  # the Dyslexic stroke is a wedge: its top is this share of the mid stem
                u = dys_marks(slab(u, kind[0], tail=False, flag=kind != "l'", flag_w=top), kind[0], top)
            else:
                u = slab(u, kind[0], tail=True, flag=kind != "l'")
        return translate(_shear(u, self.tan), dx)

    def condense(self, u, room, regain=1.0):
        """-> shape(u): condense u's ink to `room`, strokes back at their own weight where
        the counters allow. Otherwise (Bold M W w) the inner strokes get lighter, down to
        1 - INNER_DROP of that weight, and the outer strokes are stretched back towards
        full weight (upright stems all the way, diagonals to 1 - OUTER_DROP)."""
        x0, y0, x1, y1 = bounds(u)
        ink, h = x1 - x0, y1 - y0

        def mid(v, vy0, vh):  # the mid-height scanline with the most strokes, and its counters
            runs = max((_runs(v, vy0 + f * vh) for f in (0.5, 0.4, 0.6)), key=len)
            return runs, [b[0] - a[1] for a, b in zip(runs, runs[1:])]

        def feet(v, vy0, vh):  # strokes standing apart just above the baseline (cones, dyslexic bulbs)
            r = _runs(v, vy0 + 0.12 * vh)
            return len(r) if all(b[0] - a[1] >= FOOT_GAP * self.stem for a, b in zip(r, r[1:])) else 0

        runs, gaps = mid(u, y0, h)
        nfeet = feet(u, y0, h)
        widths = sorted(b - a for a, b in runs)
        s = widths[len(widths) // 2] if widths else self.stem  # this glyph's own stroke weight
        s = self.stem if s > 1.8 * self.stem else min(max(s, 0.75 * self.stem), 1.5 * self.stem)
        g = sum(gaps) / len(gaps) if gaps else 0.0
        sides = [outer_stroke(u, x0, y0, x1, y1, s, left) for left in (True, False)] if len(runs) > 2 else [None, None]
        drop = [OUTER_DROP[abs(sd[0]) > 0.25] if sd else None for sd in sides]

        def plan(lam, room_):
            inner = s * (1 - INNER_DROP * lam)
            outer = [(sd[4] * (1 - dr * lam), math.sqrt(1 + sd[0] ** 2)) for sd, dr in zip(sides, drop) if sd and lam]
            k = (room_ - inner - sum((o - inner) * r for o, r in outer)) / (ink - s)
            if k * s > inner:  # plain condensing already leaves more than `inner`: never thin strokes
                k = (room_ - sum(o * r for o, r in outer)) / (ink - s * sum(r for _, r in outer))
                inner = k * s
            return inner, k

        def make(lam, room_):
            inner, k = plan(lam, room_)
            d = (inner - k * s) * regain

            def stage1(v):
                v = remap(v, lambda x, y: (x0 + (x - x0) * k, y))
                # a hairline offset buys nothing and skia can fill a notch on it
                return hbolden(v, d / 2) if d > 1.5 else v

            c = stage1(u)
            todo = []
            if lam > 0:
                for sd, dr, left in zip(sides, drop, (True, False)):
                    now = sd and outer_stroke(c, *bounds(c), s, left)
                    if now:
                        a = min(2.2, sd[4] * (1 - dr * lam) / now[4])
                        if a > 1.03:
                            todo.append(now[:4] + (a, left))

            def shape(v):
                v = stage1(v)
                for side in todo:
                    v = widen(v, side)
                return v
            return shape

        lam = 0.0
        while lam < 1 and gaps:  # estimate: counters after condensing and regain
            inner, k = plan(lam, room)
            if k * (g + s) - inner >= COUNTER * inner:
                break
            lam = min(1.0, lam + 0.05)
        tight = False
        while True:
            shape = make(lam, room)
            c = shape(u)
            bx0, by0, bx1, by1 = bounds(c)
            if abs(bx1 - bx0 - room) > 2:  # the plan is close, not exact: one correction
                shape = make(lam, room + room - (bx1 - bx0))
                c = shape(u)
                bx0, by0, bx1, by1 = bounds(c)
            cruns, cgaps = mid(c, by0, by1 - by0)
            inner = plan(lam, room)[0]
            # measured: no stroke merged, the counters breathe, and none lost more than
            # half of its plainly scaled size (M's slots beside the vertex are small to begin with)
            if lam >= 1 or not gaps or (len(cruns) == len(runs) and sum(cgaps) / len(cgaps) >= COUNTER * inner
                                        and all(c >= 0.5 * v * room / ink for c, v in zip(cgaps, gaps))
                                        and feet(c, by0, by1 - by0) >= nfeet):
                if lam and not tight and room < min(ROOM_TIGHT, ink):
                    tight, room, lam = True, min(ROOM_TIGHT, ink), 0.0  # strokes had to give: take the last of the cell, start over
                    continue
                if bx1 - bx0 <= room + 2:
                    return shape
                over = room / (bx1 - bx0)  # the outer stretch overshot its plan (Dyslexic Bold N w): plain squeeze back
                return lambda v, shape=shape: remap(shape(v), lambda x, y: (x0 + (x - x0) * over, y))
            lam = min(1.0, lam + 0.1)

    def own_params(self, g, kind, regains=REGAIN):
        u = _shear(g.path, -self.tan)
        x0, _, x1, _ = bounds(u)
        ink = x1 - x0
        if ink <= ROOM:
            if not kind:
                return (None, None, (ADV - g.adv) / 2)  # keep the designed sidebearing balance
            prm = (None, kind, 0)
        else:
            for regain in regains:
                prm = (self.condense(u, min(ROOM_MAX, ROOM + ROOM_GROW * (ink - ROOM)), regain), kind, 0)
                if not _worse(g.path, self.transform(g.path, prm)):
                    break
        return prm[:2] + (ADV / 2 - self.middle(self.transform(g.path, prm), kind),)

    def place(self, g, prm):
        """The glyph under prm, brought into the cell."""
        p = self.transform(g.path, prm)
        x0, _, x1, _ = self.ink(p)
        if x1 - x0 > SPILL[1] - SPILL[0]:  # too wide even shifted: fit this glyph on its own
            p = self.transform(g.path, self.own_params(g, None))  # plain condense: mono forms would widen it again
            x0, _, x1, _ = self.ink(p)
            if x1 - x0 > SPILL[1] - SPILL[0]:  # odd shape the stroke logic overshot on (onehalf): plain squeeze
                p = _shear(scale(_shear(p, -self.tan), ROOM_MAX / (x1 - x0), 1), self.tan)
                x0, _, x1, _ = self.ink(p)
        if ADV < x1 - x0:  # a little wider than the cell (Aogonek, Greek caps with breathings):
            # squeeze by at most 6%, too little to deform (unslanted, so an italic keeps its angle)
            p = _shear(scale(_shear(p, -self.tan), (ADV - 1) / (x1 - x0), 1), self.tan)
            x0, _, x1, _ = self.ink(p)
        # shift in, keeping the base's shape: clear of the neighbours when the ink allows
        lo, hi = next(((a, b) for a, b in ((MARGIN, ADV - MARGIN), (MARGIN / 2, ADV - MARGIN / 2), (0, ADV), SPILL) if x1 - x0 <= b - a), SPILL)
        if x0 < lo or x1 > hi:
            p = translate(p, lo - x0 if x0 < lo else hi - x1)
        return p

    def unweld(self, g, p, kind, n):
        """The letter from p, its other pieces from the plain condense (no weight regained),
        which keeps every gap: lighter marks beat welded ones."""
        q = self.place(g, self.own_params(g, kind, (0.0,)))
        if of_path(q) != n:
            return p  # the pieces touch even unweighted: leave it

        def body(v):
            return max(components(v), key=lambda c: abs(c.area))
        bp, bq = body(p), body(q)
        dx = (bounds(bp)[0] + bounds(bp)[2] - bounds(bq)[0] - bounds(bq)[2]) / 2
        out = Path()
        out.addPath(bp)
        for c in components(q):
            if c is not bq:
                out.addPath(translate(c, dx))
        return out if of_path(out) == n else q

    def middle(self, p, kind):
        """x the cell centres on: the mid-height body, so a left-leaning top flare or a
        one-sided foot doesn't push the letter off-centre. Mono forms centre on their ink."""
        u = remap(p, lambda x, y: (x - (y - ITALIC_MID) * self.tan, y)) if self.tan else p
        x0, y0, x1, y1 = bounds(u)
        xs = [] if kind else [v for f in (0.3, 0.5, 0.7) for r in _runs(u, y0 + f * (y1 - y0)) for v in r]
        return (min(xs) + max(xs)) / 2 if xs else (x0 + x1) / 2

    def param_for(self, name):
        if name not in self.params:
            g = self.gs[name]
            if self.fixed(g):
                self.params[name] = (None, None, 0)
            elif g.origin == "fira":  # Fira glyph a later stage (S9) respaced: refit, no mono forms
                self.params[name] = self.own_params(g, None)
            else:
                b = self.base(g)
                prm = self.param_for(b) if b else self.own_params(g, self.kind(name))
                if prm[1] == "l" and any(c.startswith("caron.alt") for c, _, _ in g.components):
                    prm = (prm[0], "l'", prm[2])
                self.params[name] = prm
        return self.params[name]

    def fit(self, name):
        if name in self.out:
            return self.out[name]
        g = self.gs[name]
        if g.mark or self.fixed(g):
            r = g
        elif g.origin == "fira" and any(t in name for t in CELL_FIXED):
            r = g.with_(adv=ADV)  # S6 places these by exact negative LSB: never move
        elif ".liga" in name and g.components:
            parts = [translate(self.fit(c).path, dx + dy * self.tan, dy) for c, dx, dy in g.components]
            p = parts[0]
            for q in parts[1:]:
                p = union(p, q)
            r = g.with_(path=p, adv=ADV)
        elif is_empty(g.path):
            r = g.with_(adv=ADV)
        elif g.origin == "fira" and self.squeezed(g):
            # a Fira composite or fraction that left the cell: squeezed as a whole. The stroke
            # logic misreads marks as strokes (it made Greek capitals with breathings bold in Light)
            x0, _, x1, _ = self.ink(g.path)
            u = _shear(g.path, -self.tan)
            k = min(1.0, (ADV - MARGIN) / (x1 - x0))
            u = remap(u, lambda x, y: (x * k, y))
            # the squeeze thins the uprights to k of their weight and leaves the bars as they were. Where
            # that clogs the glyph (Bold Ѭ ԫ: counters closed to hairlines, a blot), the bars are thinned
            # towards the uprights' new weight, as Fira draws these. Glyphs that stay open are not touched.
            if k < 0.9 and (tight(u) or 0) >= TIGHT_FLOOR:
                u = vthin(u, (1 - k) * self.stem * BAR_FOLLOW / 2)
            # squeezed hard at a heavy weight, the letter's counter closes (Dyslexic Mono Ἇ: a solid
            # wedge). The squeezed outline is thinned until its counters are back at 0.6 of their
            # squeezed size, as long as pieces and holes stay as they are.
            def holes(v):
                cs = [c for c in clean(v).contours]
                out = max(cs, key=lambda c: abs(c.area)).clockwise if cs else None
                return sum(abs(c.area) for c in cs if c.clockwise != out)
            want, t0 = 0.6 * k * holes(g.path), of_path(u)
            if k < 0.9 and want > 0:
                u0 = u
                for d in (6, 12, 18, 26, 34):
                    if holes(u) >= want:
                        break
                    try:
                        v = thin(u0, d)
                    except PathOpsError:
                        break
                    # never at the cost of a piece: the tonos of Light Ό was thinned to a sliver
                    if of_path(v) != t0 or d > 0.22 * self.stem or any(
                            abs(c.area) < 0.6 * abs(o.area) for c, o in zip(sorted(components(v), key=lambda c: bounds(c)),
                                                                           sorted(components(u0), key=lambda c: bounds(c)))):
                        break
                    u = v
            p = _shear(u, self.tan)
            x0, _, x1, _ = self.ink(p)
            r = g.with_(path=translate(p, (ADV - x0 - x1) / 2), adv=ADV)
        else:
            p = self.place(g, self.param_for(name))
            if _worse(g.path, p):  # the base's fit welds this glyph's accents (or its own fit did): fit it alone
                for regain in REGAIN:
                    q = self.place(g, self.own_params(g, None, (regain,)))
                    if not _worse(g.path, q):
                        p = q
                        break
            n = of_path(g.path)
            if n and (of_path(p) or n)[0] < n[0]:  # pieces welded: dieresis dots into a bar read as a macron
                p = self.unweld(g, p, self.param_for(name)[1], n)
            r = g.with_(path=p, adv=ADV)
        self.out[name] = r
        return r


def _italic_tan(gs):
    """Slant of the Neue `l` stem; italics are fitted unslanted. 0 for uprights."""
    l = gs.get("l")
    if l is None:
        return 0.0
    a, b = _runs(l.path, 250), _runs(l.path, 450)
    if not a or not b:
        return 0.0
    t = (sum(b[0]) - sum(a[0])) / 2 / 200
    return math.tan(math.radians(-C.ITALIC_ANGLE)) if t > 0.1 else 0.0


def target_stem(weight, dyslexic):
    """Mid-height stem the fit restores."""
    return C.stem(weight, dyslexic)


def monospace(gs, weight, dyslexic):
    f = _Fitter(gs, target_stem(weight, dyslexic), _italic_tan(gs), dyslexic)
    return gs.mapped(lambda g: f.fit(g.name))
