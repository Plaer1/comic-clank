"""S7 mono: every glyph 600 wide (marks 0; East Asian wide characters two cells, 1200). OWNER: S7 worker.

Contract:
  monospace(gs, weight, dyslexic, serif=True) -> GlyphSet   (new set; input untouched)
    serif: the family's config.FAMILIES flag. The serif families (Serif Mono, Serif Dyslexic
    Mono) get the mono forms of i j l r below; the sans ones (Mono, Dyslexic Mono) keep the
    letters as Sans draws them.

Rules by origin:
  - "fira": already drawn for 600 cells. Geometry and advance kept, so box drawing,
    ligatures, spacers and .seq pieces stay where S6 expects them. East Asian wide characters
    (「 」 🌐) take two cells, Fira's drawing moved to their middle.
  - "neue" (and "built" glyphs whose base is Neue): proportional, so fitted.
      * wider than ROOM: condensed, then the vertical-stem weight lost to condensing is
        put back with a horizontal-only embolden (outline stretched STRETCH x vertically,
        emboldened, unstretched: horizontals gain ~1/STRETCH). Very wide glyphs may use
        the cell up to ROOM_MAX. When full stems would close the counters (Bold M W m w),
        the inner strokes get lighter and the outer strokes are stretched back towards
        full weight (see _Fitter.condense).
      * i j l r ł (and dotless/Cyrillic/accented forms), serif families only: Fira-style mono
        forms, drawn as round-capped strokes (flag, foot, l tail) sized from the glyph's own stem.
      * everything else keeps its sidebearing balance: the advance box is centred,
        then nudged so the ink keeps MARGIN to the cell edge (neighbours never touch).
    Italics are fitted in unslanted space so the slant angle survives condensing.
  - "built" accented glyphs reuse their base's fit (same scale, shift, slabs), so marks
    stay aligned. If that spills out of the cell they are shifted in. Wider than the cell, the
    base keeps its fit and the marks that stick out move in towards it, then narrow
    (_Fitter.tuck); only when they can't is the letter refitted alone or squeezed. Fira's
    accented letters that leave the cell (Ӂ Ў Ѝ) take their base's fit the same way.
  - "built" ligatures (.liga made of Neue parts) are rebuilt from the fitted parts at
    Fira's component offsets, keeping Fira's negative-LSB placement.
  - Combining marks: adv 0, outline untouched (features.mark_features places them).
  - Sans families: Fira art of slabbed i j l is drawn with the plain fitted letters, as Sans
    draws it: ι and its accented forms (ı and their own marks), the calt forms i j l take after
    f F I T (i.salt_low) and the ss10 letter ligatures (f_i.liga.ss10, each letter in its cell).
    ĳ Ĳ: the plain i + j / I + J as typed, in the one cell; wider than ROOM, condensed letter by
    letter at full stroke weight (_Fitter.digraph).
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
CROSSING = 2.2       # a lone run at mid height narrower than this x the stem: two strokes crossing (X) or meeting (Y)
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
IOTA, DOTLESS_I = "ι", 0x131  # sans families: Fira's ι is a mono form with flags; Sans draws it as ı
IOTA_CAP, OMEGA_CAP = 0x399, 0x3A9  # Ι Ω
DIGRAPHS = {0x132: "IJ", 0x133: "ij"}  # sans families: Fira draws Ĳ ĳ with its slabbed letters; set from the plain pair
DIGRAPH_GAP = 2 * MARGIN  # least white between the two letters of Ĳ ĳ: what two neighbouring cells keep
MARK_GAP = 2 * MARGIN  # least white a mark moved in towards its letter keeps from it (unless it had less)
NARROW = 0.7  # a mark that cannot move far enough may be narrowed to this share of its width
LIFT = 0.5  # a mark the fit welds to its letter may be lifted off it by at most this x the stem
MARK_HOLE = 0.6  # a mark's counter (Ů's ring) kept under this share of its own size by the fit counts as filled
BESIDE_LETTER = 0.75  # Greek capitals with marks beside them: the letter keeps this share of its own fit's width
BESIDE_MARKS = 0.6    # ... and the marks this share of their size


def _shear(p, t):
    return p if not t else remap(p, lambda x, y: (x + y * t, y))


UNIFORM = []  # hbolden calls that fell back to a uniform embolden (should stay empty)


def hbolden(p, d):
    """Grow vertical edges outward by d per side; horizontals gain only ~d/STRETCH."""
    if d <= 0 or is_empty(p):
        return p
    box, a0 = bounds(p), abs(clean(p).area)

    def whole(q):  # grown, and none of it lost: skia came back without Ԩ's hook (Serif Dyslexic Mono Light), a piece
        b = bounds(q)  # of Œ's outline, ... and raised no error
        return abs(q.area) >= a0 and b[0] <= box[0] and b[1] <= box[1] + 1 and b[2] >= box[2] and b[3] >= box[3] - 1
    # skia's union sometimes fails on one exact geometry. Condensed AE at Medium fails near 8x
    # at every offset the fit tries, and passes at 6x and 10x; Œ Medium Italic passes only a hair off.
    for st, dx in [(k * STRETCH, e) for e in (0.0, 0.013, 0.029) for k in (1.0, 0.97, 1.03, 0.75, 1.25)]:
        try:
            q = scale(embolden(clean(scale(translate(p, dx, dx / 2) if dx else p, 1, st)), d), 1, 1 / st)
        except PathOpsError:
            continue
        q = translate(q, -dx, -dx / 2) if dx else q
        if whole(q):
            return q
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
    try:
        q = intersect(p, rect(-FAR, y - 1, FAR, y + 1))
    except PathOpsError:  # skia refuses a line now and then (Dyslexic Mono Italic): a hair higher
        q = intersect(p, rect(-FAR, y - 0.63, FAR, y + 1.37))
    return sorted((c.bounds[0], c.bounds[2]) for c in q.contours)


def _foot_gap(p):
    """Smallest white between neighbouring strokes of p on scanlines low on the letter (2 units up to a quarter of its
    height), or None when there is one stroke: Ω's feet."""
    x0, y0, x1, y1 = bounds(p)
    lo = max(y0, 0.0)
    gaps = [b[0] - a[1] for i in range(1, 16) for r in [_runs(p, lo + 2 + i * 0.016 * (y1 - lo))] for a, b in zip(r, r[1:])]
    return min(gaps) if gaps else None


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
SLIVER_R = 0.2   # x the stem: an opening by this takes the slivers (ink thinner than 2 x it), as the glyph audit's spike measure
SLIVER = 0.01    # share of the ink a thinning step may add to what that opening takes
HAIR = 1.0       # a foot gap under this (units) is closed by the later passes (integer grid, curve refit) ...
HAIR_PLAIN = 8.0  # ... letter_beside refuses a regain that leaves one where the plain condense has at least this
FEET = 4.0       # Η's slab feet under this apart (units) look joined ...
FEET_REGAIN = 0.8  # ... the letter then takes back this share of what it would (Serif Dyslexic Mono SemiBold: 0.9 > 20 units)


def meet(a, b):
    """Area a and b share. skia fails now and then on outlines that coincide exactly (Mono SemiBold Ώ's Ω and the
    Ω it is built on): then measured a hair off."""
    try:
        return abs(intersect(a, b).area)
    except PathOpsError:
        return abs(intersect(a, translate(b, 0.013, 0.007)).area)


def grown(p, d):
    """embolden(p, d), tried a hair off where skia fails on one exact geometry (Serif Mono SemiBold Italic Ἆ's
    marks); None when it fails each time."""
    for dx, k in ((0.0, 1.0), (0.013, 1.0), (0.0, 1.02), (0.029, 0.98)):
        try:
            return translate(embolden(translate(p, dx, dx / 2), d * k), -dx, -dx / 2) if dx else embolden(p, d * k)
        except PathOpsError:
            continue
    return None


def white(a, b, w):
    """At least w of white between a and b: a grown by w misses b. skia's offset now and then returns rubbish
    (Dyslexic Mono Bold Ἄ's A grown by 12 came back as its counter alone); grown smaller, or not at all, they count
    as touching."""
    if meet(a, b) > 0:
        return False
    e = grown(a, w)
    return e is not None and abs(e.area) >= abs(a.area) and meet(e, b) == 0


def slivers(p, r):
    """Share of p's ink an opening by r takes: strokes thinner than 2 r. Measured two ways, the smaller counts
    (skia's offsets now and then return rubbish), as scripts/inspect_glyphs.py does; 0 when skia fails."""
    try:
        q = clean(p)
        a = abs(q.area)
        o = embolden(thin(q, r), r)
        return min(1 - abs(o.area) / a, abs(difference(q, embolden(o, 0.5)).area) / a) if a else 0.0
    except PathOpsError:
        return 0.0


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


def slab(p, kind, tail=True, flag=True, flag_w=None, floor=None):
    """Add Fira-style mono flag/foot/tail to an i j l r outline (unslanted, upright coords).
    flag_w (Dyslexic): thickness of the flag; default the stem's own at mid height.
    floor: where the plain letter's stem ends; a stem that runs on below it is a mark joined under it (į's ogonek),
    and the foot stays on the floor (it was drawn at the ogonek's bottom, hidden in it)."""
    run = _stem(p, kind)
    if run is None:
        return p  # shape we don't recognise (e.g. a replaced dyslexic form): leave it
    cx, sw = (run[0] + run[1]) / 2, run[1] - run[0]
    col = [c.bounds for c in intersect(p, rect(cx - 3, -FAR, cx + 3, FAR)).contours]
    stem = next((b for b in col if b[1] <= MID_Y <= b[3]), None)
    if stem is None:
        return p
    ybot, ytop = stem[1], stem[3]
    if floor is not None and ybot < floor - 20:
        ybot = floor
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
    def __init__(self, gs, stem, tan, dyslexic, serif=True):
        self.gs, self.stem, self.tan, self.dys, self.serif = gs, stem, tan, dyslexic, serif
        self.params, self.out, self.cache = {}, {}, {}
        self.cmap = gs.by_unicode()

    def ink(self, p):
        """Ink box; italics measured deslanted about ITALIC_MID so the lean itself isn't spill."""
        return bounds(remap(p, lambda x, y: (x - (y - ITALIC_MID) * self.tan, y)) if self.tan else p)

    def fixed(self, g):
        """A Fira glyph that keeps its cell as drawn. Not a letter whose ink leaves the cell
        (Greek capitals with breathings hang 200 units out; Dyslexic growth pushes wide Cyrillic
        out): those are fitted like any other letter. Symbols may spill by design (box drawing)."""
        if g.origin != "fira" or g.adv != ADV:
            return False
        frac = fraction(g)  # fractions grow past the cell too
        if is_empty(g.path) or not (frac or any(unicodedata.category(chr(u))[0] == "L" for u in g.unicodes)):
            return True
        x0, _, x1, _ = self.ink(g.path)
        # half a unit over is gone on the masters' grid (Dyslexic Mono Bold Italic ⅞: 620.3, squeezed by 4%; SemiBold's 618.4 kept)
        grid = 0.5 if frac else 0.0
        return SPILL[0] - grid <= x0 and x1 <= SPILL[1] + grid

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
        # no recipe (Fira draws ḿ Ḿ as one glyph): the letter it decomposes to
        b = self.cmap.get(ord(unicodedata.normalize("NFD", chr(g.unicodes[0]))[0])) if accented(g) else None
        return b if b and b != g.name and not self.gs[b].mark else None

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
            floor = self.floor(kind[0])
            if self.dys:
                top = DYS_TOP * self.stem  # the Dyslexic stroke is a wedge: its top is this share of the mid stem
                u = dys_marks(slab(u, kind[0], tail=False, flag=kind != "l'", flag_w=top, floor=floor), kind[0], top)
            else:
                u = slab(u, kind[0], tail=True, flag=kind != "l'", floor=floor)
        return translate(_shear(u, self.tan), dx)

    def floor(self, kind):
        """Bottom of the stem of the plain letter a footed mono form is made from (ı for i, r), or None."""
        name = {"i": "dotlessi" if "dotlessi" in self.gs else "i", "r": "r"}.get(kind)
        if name not in self.gs:
            return None
        if ("floor", name) not in self.cache:
            u = _shear(self.gs[name].path, -self.tan)
            run, b = _stem(u, kind), None
            if run:
                cx = (run[0] + run[1]) / 2
                b = next((c.bounds[1] for c in intersect(u, rect(cx - 3, -FAR, cx + 3, FAR)).contours
                          if c.bounds[1] <= MID_Y <= c.bounds[3]), None)
            self.cache["floor", name] = b
        return self.cache["floor", name]

    def condense(self, u, room, regain=1.0, grow=True, lighter=True):
        """-> shape(u): condense u's ink to `room`, strokes back at their own weight where
        the counters allow. Otherwise (Bold M W w) the inner strokes get lighter, down to
        1 - INNER_DROP of that weight, and the outer strokes are stretched back towards
        full weight (upright stems all the way, diagonals to 1 - OUTER_DROP). grow=False: the room
        is not widened to ROOM_TIGHT when strokes have to give. lighter=False: no stroke is made lighter (beside():
        a Greek capital's two strokes are both "inner"; Medium Ὀ's O came out lighter than Regular's)."""
        x0, y0, x1, y1 = bounds(u)
        ink, h = x1 - x0, y1 - y0

        # strokes that cross or meet at mid height (X, Y, x): a scanline there reads the tip of a crotch, or one stroke, and
        # which of the two is chance (Regular X was thinned by a 17 unit tip, Medium X, one stroke, not at all). They are
        # read clear of it, where the white is widest
        lines = [_runs(u, y0 + f * h) for f in (0.5, 0.4, 0.6)]

        def taper(fs):  # the white of v and Λ narrowing to its tip: read there at Medium, clear of it at SemiBold and Bold
            rows = [_runs(u, y0 + f * h) for f in fs]
            if any(len(r) != 2 for r in rows) or max(b - a for a, b in rows[0]) > 1.6 * self.stem:  # (w: two strokes in one)
                return False
            (l0, r0), (l1, r1) = [(r[0][0], r[1][1]) for r in (rows[0], rows[-1])]
            w = [r[1][0] - r[0][1] for r in rows]
            return (w[0] < COUNTER * self.stem and all(a < b for a, b in zip(w, w[1:]))
                    and min(abs(l1 - l0), abs(r1 - r0)) > 0.25 * (w[-1] - w[0]))  # both strokes lean (not ĸ's stem)

        meet_ = any(len(r) == 1 and r[0][1] - r[0][0] < CROSSING * self.stem and abs(r[0][0] + r[0][1] - x0 - x1) < 0.4 * ink
                    for r in lines)
        meet_ = meet_ or any(map(taper, ((0.4, 0.5, 0.6, 0.7, 0.8), (0.5, 0.6, 0.7, 0.8), (0.6, 0.5, 0.4, 0.3, 0.2), (0.5, 0.4, 0.3, 0.2))))
        breathe = COUNTER * (0.5 if meet_ else 1)  # between such strokes is no counter, only the white of a crotch

        def mid(v, vy0, vh):  # the mid-height scanline with the most strokes, and its counters
            white_ = lambda r: [b[0] - a[1] for a, b in zip(r, r[1:])]  # noqa: E731
            rows = [_runs(v, vy0 + f * vh) for f in (0.5, 0.4, 0.6) + ((0.3, 0.7) if meet_ else ())]
            rows[3:] = [r for r in rows[3:] if all(b - a >= 0.35 * self.stem for a, b in r)]  # not through the tip of a bar (ł)
            runs = max(rows, key=(lambda r: (len(r), sum(white_(r)))) if meet_ else len)
            return runs, white_(runs)

        def feet(v, vy0, vh):  # strokes standing apart just above the baseline (cones, dyslexic bulbs)
            top = vy0 + vh  # from the baseline, not in a descender (Medium Ԩ's hook was a foot: stems at -42%)
            r = _runs(v, max(vy0, 0.0) + 0.12 * (top - max(vy0, 0.0)))
            return len(r) if all(b[0] - a[1] >= FOOT_GAP * self.stem for a, b in zip(r, r[1:])) else 0

        runs, gaps = mid(u, y0, h)
        nfeet = feet(u, y0, h)
        widths = sorted(b - a for a, b in runs)
        s = widths[len(widths) // 2] if widths else self.stem  # this glyph's own stroke weight
        s = self.stem if s > 1.8 * self.stem else min(max(s, 0.75 * self.stem), 1.5 * self.stem)
        g = sum(gaps) / len(gaps) if gaps else 0.0
        sides = [outer_stroke(u, x0, y0, x1, y1, s, left) for left in (True, False)] if len(runs) > 2 else [None, None]
        drop = [OUTER_DROP[abs(sd[0]) > 0.25] if sd else None for sd in sides]

        def plan(lam, room_, use=(True, True)):
            inner = s * (1 - INNER_DROP * lam)
            outer = [(sd[4] * (1 - dr * lam), math.sqrt(1 + sd[0] ** 2)) for sd, dr, ok in zip(sides, drop, use) if sd and ok and lam]
            k = (room_ - inner - sum((o - inner) * r for o, r in outer)) / (ink - s)
            if k * s > inner:  # plain condensing already leaves more than `inner`: never thin strokes
                k = (room_ - sum(o * r for o, r in outer)) / (ink - s * sum(r for _, r in outer))
                inner = k * s
            return inner, k

        def make(lam, room_, use=(True, True)):
            inner, k = plan(lam, room_, use)
            d = (inner - k * s) * regain

            def stage1(v):
                v = remap(v, lambda x, y: (x0 + (x - x0) * k, y))
                # a hairline offset buys nothing and skia can fill a notch on it
                return hbolden(v, d / 2) if d > 1.5 else v

            c = stage1(u)
            todo = []
            if lam > 0:
                for sd, dr, left, ok in zip(sides, drop, (True, False), use):
                    now = sd and ok and outer_stroke(c, *bounds(c), s, left)
                    if now:
                        a = min(2.2, sd[4] * (1 - dr * lam) / now[4])
                        if a > 1.03:
                            todo.append(now[:4] + (a, left))
                    elif sd and ok:
                        # the plan left room to stretch a stroke the condensed shape no longer shows as one
                        # (Serif Dyslexic Mono Bold Ж: 812 units condensed to 411, not 575): plan without it
                        return make(lam, room_, (use[0] and not left, use[1] and left))

            def shape(v):
                v = stage1(v)
                for side in todo:
                    v = widen(v, side)
                return v
            return shape

        if nfeet:  # what some weight can keep: Œ's O and E meet at the foot however light (Mono Medium Italic: every
            def stand(v):  # weight was tried and the lightest taken, under Regular's)
                _, v0, _, v1 = bounds(v)
                return feet(v, v0, v1 - v0)
            nfeet = min(nfeet, max(stand(make(v, room)(u)) for v in (0.0, 0.5, 1.0)))
        lam = 0.0
        while lighter and lam < 1 and gaps:  # estimate: counters after condensing and regain
            inner, k = plan(lam, room)
            if k * (g + s) - inner >= breathe * inner:
                break
            lam = min(1.0, lam + 0.05)
        tight = False
        while True:
            shape = make(lam, room)
            c = shape(u)
            bx0, by0, bx1, by1 = bounds(c)
            want = room
            for _ in range(4):  # the plan is close, not exact: corrected (a bowl read as an outer stroke
                if abs(bx1 - bx0 - room) <= 2:  # stretches less than planned: Serif Mono Medium Њ came out 432)
                    break
                want += room - (bx1 - bx0)
                shape = make(lam, want)
                c = shape(u)
                bx0, by0, bx1, by1 = bounds(c)
            cruns, cgaps = mid(c, by0, by1 - by0)
            inner = plan(lam, room)[0]
            # measured: no stroke merged, the counters breathe, and none lost more than
            # half of its plainly scaled size (M's slots beside the vertex are small to begin with)
            if not lighter or lam >= 1 or not gaps or (len(cruns) == len(runs) and sum(cgaps) / len(cgaps) >= breathe * inner
                                        and all(c >= 0.5 * v * room / ink for c, v in zip(cgaps, gaps))
                                        and feet(c, by0, by1 - by0) >= nfeet):
                if lam and grow and not tight and room < min(ROOM_TIGHT, ink):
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
            room = min(ROOM_MAX, ROOM + ROOM_GROW * (ink - ROOM))
            least = None
            if len(regains) > 1 and fraction(g) and _counters(g.path):  # ¼ ¾: what the plain condense leaves
                p = self.transform(g.path, (self.condense(u, room, 0.0), kind, 0))
                least = [0.5 * c for c in _counters(p)], abs(clean(p).area)
            for regain in regains:
                prm = (self.condense(u, room, regain), kind, 0)
                p = self.transform(g.path, prm)
                # ¼ ¾: the weight put back takes no more than half of the 4's counter (Dyslexic Mono SemiBold: 421 units^2 of
                # 1587, starved against Bold's 1110) and adds ink (there ¼ at regain 1 and 0.6 had lost most of its 1: skia)
                if not _worse(g.path, p) and not (least and (abs(clean(p).area) < least[1]
                                                             or any(a < b for a, b in zip(_counters(p), least[0])))):
                    break
        return prm[:2] + (ADV / 2 - self.middle(self.transform(g.path, prm), kind),)

    def root(self, g):
        """The letter under all of g's accents (ᾚ is built on Ἢ, Ἢ on Η: Η), or None."""
        b, seen = self.base(g), {g.name}
        while b and b not in seen and accented(self.gs[b]) and self.base(self.gs[b]):
            seen.add(b)
            b = self.base(self.gs[b])
        return b

    def drawn(self, b, prm):
        """Glyph b under prm, deslanted (cached: every accented letter on b asks for it)."""
        if (b, prm) not in self.cache:
            self.cache[b, prm] = _shear(self.transform(self.gs[b].path, prm), -self.tan)
        return self.cache[b, prm]

    def carried(self, g, p, prm):
        """(p, its base under prm), deslanted, the base where p has it; None when p does not carry its
        base whole (a weld, or skia failing on the reweighted letter: Dyslexic Mono ὥ lost half its ω).
        Neue draws some accented letters with the base moved (ĥ ď): found from the mid-height runs."""
        b = self.root(g)
        if b is None:
            return None
        u = _shear(p, -self.tan)
        base = self.drawn(b, prm)
        _, by0, _, by1 = bounds(base)
        ra, ru = _runs(base, (by0 + by1) / 2), _runs(u, (by0 + by1) / 2)
        shifts = {0.0} | ({ru[0][0] - ra[0][0], ru[-1][1] - ra[-1][1]} if ra and ru else set())
        # 0.9: the serif stage draws some accented letters' slabs a little apart from the base's (Serif Mono Ѝ 0.96), and
        # Fira's ᾮ has an Ω of its own (Bold 0.92, the other weights 0.94 and more)
        least = 0.9 * abs(clean(base).area)
        got, dx = max((meet(u, translate(base, s)), s) for s in shifts)
        if got < least:  # skia lost a part of the overlap (Mono SemiBold Italic ᾫ: 0.91 of its Ω; 0.95 a hair off)
            got, dx = max((meet(u, translate(base, s + 0.013, 0.007)), s) for s in shifts)
        return (u, translate(base, dx)) if got >= least else None

    def apart(self, g, p, prm):
        """p: accented letter g under its base's fit, where that fit welded a mark to the letter or filled
        a mark's counter (Serif Dyslexic Mono Bold Ù Û Ů: grave against the U's arm, circumflex between its
        arms, ring a blot). -> the base as fitted, each mark put through the same fit on its own (where that fills
        or welds marks, they keep their own drawing, centred where the fit puts them), the marks above lifted
        (below: lowered) together until MARK_GAP / 2 of white, or the white they had, shows; at most LIFT x the
        stem. None where that fails."""
        if prm[0] is None:
            return None  # moved, not reshaped: nothing to weld
        n = of_path(g.path)
        welded = bool(n) and ((of_path(p) or n)[0] < n[0] or _worse(g.path, p))
        dots = any("\u0308" in unicodedata.normalize("NFD", chr(u)) for u in g.unicodes)
        if not n or not (welded or n[1] or dots):  # neither welded nor a mark's counter nor a dieresis to look after
            return None
        b = self.root(g)
        on, on_in = self.carried(g, p, prm), self.carried(g, g.path, (None, None, 0))
        if b is None or on is None or on_in is None:
            return None
        (_, base), (u_in, base_in) = on, on_in
        # the marks: g's pieces off its base (a little overlap: g's own slabs are not the base's, Serif Û)
        pieces = components(u_in)
        marks = [c for c in pieces if meet(c, base_in) < 0.2 * abs(c.area)]
        if len(pieces) - len(marks) != (of_path(base_in) or (0,))[0]:
            return None  # a mark joined to the letter in g itself
        din = bounds(base_in)[0] - bounds(self.drawn(b, (None, None, 0)))[0]
        dout = bounds(base)[0] - bounds(self.drawn(b, prm))[0]
        _, by0, _, by1 = bounds(base)
        if not welded and not dots and not any(_counters(c) for c in marks):
            return None
        srcs = [_shear(translate(c, -din), self.tan) for c in marks]
        fitted = [translate(_shear(self.transform(q, prm), -self.tan), dout) for q in srcs]
        both = Path()
        for m in fitted:
            both.addPath(m)

        def shrunk(q, m):  # a mark's counter that stays open but loses most of itself (Medium Ů's ring: 1814 of 5970)
            a, z = _counters(q), _counters(m)
            return len(a) == len(z) and any(y < MARK_HOLE * x for x, y in zip(a, z))
        filled = any(_worse(q, m) or shrunk(q, m) for q, m in zip(srcs, fitted))
        if not welded and not filled and not dots:
            return None
        # the weight put back fills a mark (Ů's ring) or welds two (Ẅ's dots, Ű's acutes): the marks above (and those
        # below) keep their own drawing, centred where the fit puts them. Plainly condensed, Bold Ẅ's dots were slivers;
        # a ring kept at some weights and shrunk at others jumped between weights (starved).
        # A dieresis keeps its own drawing at every weight: Ẅ's dots were ovals up to SemiBold and, where they welded (Serif
        # Dyslexic Mono Bold), round and twice as wide; Ü's, welded and cut apart again, had bites out of them.
        if filled or dots or (of_path(both) or (0,))[0] < len(marks):
            side = [(bounds(m)[1] + bounds(m)[3]) / 2 > (by0 + by1) / 2 for m in fitted]
            moved = {}
            for up in set(side):
                a = [bounds(c) for c, s_ in zip(marks, side) if s_ == up]
                z = [bounds(m) for m, s_ in zip(fitted, side) if s_ == up]
                moved[up] = ((min(b[0] for b in z) + max(b[2] for b in z)) - (min(b[0] for b in a) + max(b[2] for b in a))) / 2
            fitted = [translate(c, moved[s_]) for c, s_ in zip(marks, side)]
        groups = {}
        for c, m in zip(marks, fitted):
            gap = next((w for w in (MARK_GAP / 2, MARK_GAP / 4, 2.0) if white(c, base_in, w)), 1.0)
            up = (bounds(m)[1] + bounds(m)[3]) / 2 > (by0 + by1) / 2
            q, w0 = groups.get(up, (Path(), gap))
            q.addPath(m)
            groups[up] = (q, min(w0, gap))
        out = base
        for up, (m, want) in groups.items():
            def clear(t):
                return white(translate(m, 0, t if up else -t), out, want)
            if not clear(0):
                if not clear(LIFT * self.stem):
                    return None
                a, z = 0.0, LIFT * self.stem
                for _ in range(8):
                    a, z = (a, (a + z) / 2) if clear((a + z) / 2) else ((a + z) / 2, z)
                m = translate(m, 0, z if up else -z)
            out = union(out, m)
        return _shear(out, self.tan) if of_path(out) == n else None

    def tuck(self, g, p, prm):
        """p: the accented letter g under its base's fit (prm), wider than the cell. The base keeps that
        fit, its width and weight: the marks that stick out past it move in towards it, as far as
        MARK_GAP of white from the letter allows (an attached ogonek moves whole), then narrow to NARROW
        of their width, until the letter is as wide as the cell, or as its base where that alone is
        wider (Fira's У). -> (path, that width): wider than that when the marks could not go all the way.
        None when p is not its base plus marks, or moving them would change its pieces."""
        try:
            on = self.carried(g, p, prm)
            if on is None:
                return None
            u, base = on
            bx0, _, bx1, _ = bounds(base)
            x0, _, x1, _ = bounds(u)
            room = max(ADV - 1.0, min(bx1 - bx0, SPILL[1] - SPILL[0]))
            excess = x1 - x0 - room
            if excess <= 0:
                return p, room
            left, right = max(0.0, bx0 - x0), max(0.0, x1 - bx1)
            if left + right < excess:
                return None
            lo, hi = x0 + excess * left / (left + right), x1 - excess * right / (left + right)

            def need(m):  # how far m must move to lie in lo..hi
                mx0, _, mx1, _ = bounds(m)
                return lo - mx0 if mx0 < lo else hi - mx1 if mx1 > hi else 0.0
            pieces = components(u)
            apart = [c for c in pieces if meet(c, base) < 1]
            out = Path()
            for c in pieces:
                if not any(c is a for a in apart):
                    out.addPath(c)
            # marks joined to the letter (ogonek, cedilla): what the letter has past its base, not the
            # slivers where its own drawing of the base differs. One that has to move moves whole, on
            # the base as fitted alone.
            hooks = [intersect(out, embolden(c, 2)) for c in components(clean(difference(out, embolden(base, 1))))
                     if not is_empty(thin(c, 0.1 * self.stem))]  # with the white cut between it and the base
            if any(need(c) for c in hooks):
                out = base
                for c in hooks:
                    out = union(out, translate(c, need(c)))

            def clear(a, w):  # at least w of white between a and what is placed
                return white(a, out, w)
            _, by0, _, by1 = bounds(base)
            sides = {}  # the marks above the letter move together (ѷ's double grave), and those below
            for c in apart:
                sides.setdefault(bounds(c)[1] + bounds(c)[3] > by0 + by1, Path()).addPath(c)
            for m in sides.values():
                mx0, _, mx1, _ = bounds(m)
                d = need(m)
                if mx1 - mx0 > hi - lo:
                    return None
                if d:
                    want = next((w for w in (MARK_GAP, MARK_GAP / 2, MARK_GAP / 4) if clear(m, w)), 1.0)
                    a, z = (1.0, 1.0) if clear(translate(m, d), want) else (0.0, 1.0)
                    for _ in range(8 if z > a else 0):
                        a, z = ((a + z) / 2, z) if clear(translate(m, d * (a + z) / 2), want) else (a, (a + z) / 2)
                    m = translate(m, d * a)
                    rest = abs(d) * (1 - a)
                    if rest > 0.5:  # it would come too close: narrowed, the edge towards the letter kept
                        k = max(NARROW, 1 - rest / (mx1 - mx0))  # what that leaves, place() squeezes (<= 6%)
                        pivot = bounds(m)[0 if d < 0 else 2]
                        m = remap(m, lambda x, y, pivot=pivot, k=k: (pivot + (x - pivot) * k, y))
                out = union(out, m)
            if of_path(out) != of_path(u):
                return None
            return _shear(out, self.tan), room
        except PathOpsError:
            return None

    def beside(self, g):
        """A Greek capital with its breathings and accents beside it, at its left (Ἄ ᾋ Ὦ Ώ), set the same way at
        every weight: the marks keep their own drawing and the white they had from the letter (up to MARK_GAP), and
        the letter is condensed, its stroke weight put back (letter_beside), until the two fit ROOM_TIGHT; never wider
        than the letter's own fit, never under BESIDE_LETTER of it: then the marks are scaled down evenly (to BESIDE_MARKS).
        Squeezed as a whole, letter and marks thinned together (slivers at Bold); refitted at some weights and
        squeezed at others, its ink fell between weights. Marks under the letter (ͅ) move with it.
        -> path, or None (not such a letter; pieces change)."""
        ch = chr(g.unicodes[0]) if len(g.unicodes) == 1 else ""
        if not (greek(g) and accented(g) and unicodedata.category(ch) in ("Lu", "Lt")):
            return None
        b = self.root(g)
        try:
            on = self.carried(g, g.path, (None, None, 0)) if b else None
            if on is None:
                return None
            u, letter = on
            pieces = components(u)
            marks = [c for c in pieces if meet(c, letter) < 0.2 * abs(c.area)]
            if len(pieces) - len(marks) != (of_path(letter) or (0,))[0]:
                return None
            lx0, ly0, lx1, ly1 = bounds(letter)
            # beside the letter's body: left of its middle, at a height where the letter has ink (not over its top:
            # Ᾰ's breve, Ϊ's dots stay where the usual fit puts them)
            # (0.4 of the height, not half: Serif Mono Bold Italic Ἦ's psili hangs to 333 of 675, and was left out)
            side = [c for c in marks if bounds(c)[1] > ly0 + 0.4 * (ly1 - ly0) and bounds(c)[0] + bounds(c)[2] < lx0 + lx1
                    and meet(letter, rect(-FAR, bounds(c)[1], FAR, bounds(c)[3])) > 0]
            if not side:
                return None
            grp = Path()
            for c in side:
                grp.addPath(c)
            gx0, gy0, gx1, gy1 = bounds(grp)
            want = next((w for w in (MARK_GAP, MARK_GAP / 2, MARK_GAP / 4) if white(grp, letter, w)), 2.0)

            def edge(v):  # leftmost ink of v beside the marks
                band = intersect(v, rect(-FAR, gy0 - want, FAR, gy1 + want))
                return bounds(band)[0] if not is_empty(band) else bounds(v)[2]
            root = _shear(self.gs[b].path, -self.tan)
            rw = bounds(root)[2] - bounds(root)[0]
            own = self.param_for(b)
            ow = bounds(self.drawn(b, own))
            k_own = (ow[2] - ow[0]) / rw
            reach = lx1 - edge(letter)  # letter ink right of the marks' band edge, as drawn
            gw = gx1 - gx0
            k = min(k_own, (ROOM_TIGHT - want - gw) / reach) if reach > 0 else k_own
            # the letter keeps BESIDE_LETTER of its own fit's width (narrower, Bold Ἢ's counter closed); the marks
            # are scaled down evenly for the rest, to BESIDE_MARKS at most (what is still over, place() squeezes)
            k = max(k, BESIDE_LETTER * k_own)
            m = max(BESIDE_MARKS, min(1.0, (ROOM_TIGHT - want - reach * k) / gw))
            if m < 1:  # about its foot by the letter, the stroke grown back to its weight (scaled, Bold's were slivers)
                a, e = abs(clean(grp).area), grown(grp, 1)
                t = 2 * a / max(1.0, abs(e.area) - a) if e is not None else 0.0  # thickness: twice the area over the outline's length
                small = scale(grp, m, m, gx1, gy0)

                def kept_apart(v):  # the marks stay pieces of their own, 8.5 units apart (the audit's "near" is 8)
                    cs, cs0 = components(v), components(small)
                    return len(cs) == len(cs0) and all(white(a, b_, 8.5) for i, a in enumerate(cs) for b_ in cs[i + 1:])
                full_grp, rs = grp, SLIVER_R * self.stem
                grp = next((v for v in (grown(small, f * (1 - m) * t / 2) for f in (1, 0.5, 0.25) if t)
                            if v is not None and kept_apart(v)), small)
                # slivers where the growth was refused, to keep the marks 8.5 apart (Bold Ἷ: the perispomeni and the
                # psili): each mark grown on its own, the marks then moved apart. Ι only: the capitals the glyph audit
                # flags for it (Ἷ, with Ἶ); Ἦ Ἧ Ὗ and the others keep the marks they had, so the fix stays small
                if b == self.cmap.get(IOTA_CAP) and grp is small and slivers(grp, rs) > slivers(full_grp, rs) + SLIVER:
                    v = self.regrown([scale(c, m, m, gx1, gy0) for c in side], side, m)
                    if v is not None and slivers(v, rs) < slivers(grp, rs):
                        grp = v
                gx0, gy0, gx1, gy1 = bounds(grp)
            for _ in range(3):
                if k >= k_own - 1e-3:
                    new = self.drawn(b, own)
                else:
                    key = ("beside", b, round(k * rw))
                    if key not in self.cache:
                        self.cache[key] = self.letter_beside(b, root, k * rw)
                    new = self.cache[key]
                nx0, _, nx1, _ = bounds(new)
                new = translate(new, lx0 - nx0)  # condensed about its left edge, where g has the letter
                g_new = translate(grp, edge(new) - want - gx1)
                for _ in range(20):  # a curve the band edge misses: further left until the white is there
                    if white(g_new, new, want):
                        break
                    g_new = translate(g_new, -2)
                kk = (nx1 - nx0) / (lx1 - lx0)
                out = union(new, g_new)
                for c in marks:
                    if not any(c is s_ for s_ in side):  # under the letter: moves with it
                        cx = (bounds(c)[0] + bounds(c)[2]) / 2
                        out = union(out, translate(c, lx0 + (cx - lx0) * kk - cx))
                x0, _, x1, _ = bounds(out)
                if x1 - x0 <= ROOM_TIGHT + 1 or k <= BESIDE_LETTER * k_own + 1e-3:
                    break
                k = max(BESIDE_LETTER * k_own, k * (1 - (x1 - x0 - ROOM_TIGHT) / (nx1 - nx0)))
            x0, _, x1, _ = bounds(out)
            if x1 - x0 > ADV - MARGIN:  # both at their floor, still too wide (Serif Mono Bold Ἢ: 648): squeezed, as Fira's are
                out = scale(out, (ADV - MARGIN) / (x1 - x0), 1, x0)
            if of_path(out) != of_path(u):
                return None
        except (PathOpsError, ZeroDivisionError):
            return None
        p = _shear(out, self.tan)
        ix0, _, ix1, _ = self.ink(p)
        # into the cell as any glyph, not as an accented letter: tuck would move the marks again
        p = self.place(g.with_(path=p, unicodes=[]), (None, None, (ADV - ix0 - ix1) / 2))
        return p if of_path(p) == of_path(g.path) else None

    def regrown(self, small, full, m):
        """The marks beside a Greek capital scaled by m (small), each grown on its own until the slivers an opening by
        SLIVER_R x stem takes from it are no more than its own at full size (full), plus SLIVER; then moved apart until
        8.5 units of white lie between them (the audit's near is 8): the upper of two stacked marks up, the left of two side
        by side left. -> Path, or None when they cannot be moved apart."""
        rs = SLIVER_R * self.stem
        out = []
        for s, o in zip(small, full):
            a, e = abs(clean(o).area), grown(o, 1)
            t = 2 * a / max(1.0, abs(e.area) - a) if e is not None else 0.0  # the full mark's mean thickness
            goal, best = slivers(o, rs) + SLIVER, s
            for f in (0.6, 0.8, 1.0, 1.25, 1.5) if t else ():
                v = grown(s, f * (1 - m) * t / 2)
                if v is None or of_path(v) != of_path(s):
                    continue
                best = v
                if slivers(v, rs) <= goal:
                    break
            out.append(best)
        pairs = [(i, j) for i in range(len(out)) for j in range(i + 1, len(out))]
        for _ in range(60):
            close = [(i, j) for i, j in pairs if not white(out[i], out[j], 8.5)]
            if not close:
                break
            for i, j in close:
                (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = bounds(out[i]), bounds(out[j])
                dx, dy = (ax0 + ax1 - bx0 - bx1) / 2, (ay0 + ay1 - by0 - by1) / 2
                if abs(dx) > abs(dy):  # side by side: the left one further left
                    k = i if dx < 0 else j
                    out[k] = translate(out[k], -2, 0)
                else:  # stacked: the upper one further up
                    k = i if dy > 0 else j
                    out[k] = translate(out[k], 0, 2)
        else:
            return None
        p = Path()
        for c in out:
            p.addPath(c)
        return p

    def letter_beside(self, b, root, width):
        """beside()'s letter: root (deslanted) condensed to `width`, stroke weight put back. At full weight where its
        counters keep at least half of what they keep with the condense's own counter guard (inner strokes lighter);
        else with that guard (Serif Dyslexic Mono SemiBold Ἂ: the A's counter 572 units^2 at full weight, 3418 guarded;
        Ο keeps full weight). Letters without counters (Η Ε Ι Υ Ω) at full weight, unless it closes a gap to a hairline
        (hairline; Η: FEET). The first regain in REGAIN that keeps the letter's pieces and holes."""
        holes = bool((of_path(self.gs[b].path) or (0, 0))[1])
        out, plain = None, []

        def hairline(v):
            """A foot gap under HAIR that the plain condense of this width does not have. Ω of the serif monos only: its slab
            feet face each other over a long run, and Serif Mono Bold Italic Ω's 0.25 units came out closed (Ὡ ᾩ got a
            hole); the sans monos' Ω with 0.3 units came out apart, as did Η of Serif Dyslexic Mono SemiBold with 0.9."""
            if not self.serif or b != self.cmap.get(OMEGA_CAP):
                return False
            if not plain:
                plain.append(_foot_gap(self.condense(root, width, 0.0, grow=False, lighter=False)(root)))
            gap = _foot_gap(v)
            return gap is not None and gap < HAIR and plain[0] is not None and plain[0] >= HAIR_PLAIN
        for regain in REGAIN:
            full = self.condense(root, width, regain, grow=False, lighter=False)(root)
            if not holes:  # no counter to keep (Η Ε Ι Υ Ω): full weight, as far as pieces allow
                out = full
                if not _worse(self.gs[b].path, _shear(full, self.tan)) and not hairline(full):
                    gap = _foot_gap(full)
                    if b != self.cmap.get(OMEGA_CAP) and gap is not None and gap < FEET:  # Η
                        v = self.condense(root, width, regain * FEET_REGAIN, grow=False, lighter=False)(root)
                        if not _worse(self.gs[b].path, _shear(v, self.tan)):
                            return v
                    return full
                continue
            guarded = self.condense(root, width, regain, grow=False, lighter=True)(root)
            ok = [v for v in (full, guarded) if not _worse(self.gs[b].path, _shear(v, self.tan))]
            if not ok:
                out = guarded
                continue
            if full in ok and all(x >= 0.5 * y for x, y in zip(_counters(full), _counters(guarded))) \
                    and len(_counters(full)) == len(_counters(guarded)):
                return full
            return ok[-1]
        return out

    def place(self, g, prm, keep=False):
        """The glyph under prm, brought into the cell. An accented letter wider than the cell keeps its
        base as prm draws it and tucks its marks in. keep: None where it would be refitted on its own."""
        p = self.transform(g.path, prm)
        if accented(g):
            try:
                p = self.apart(g, p, prm) or p
            except PathOpsError:
                pass
        x0, _, x1, _ = self.ink(p)
        room, tucked = ADV, False
        if picture(g):  # two in a row stay apart (␆ is 603 wide at Bold)
            room, tucked = ADV - MARGIN, True
        if x1 - x0 > ADV and accented(g):
            t = self.tuck(g, p, prm)
            if t:
                p, room, tucked = t[0], t[1] + 0.5, True
                x0, _, x1, _ = self.ink(p)
        # too wide even shifted: fit this glyph on its own. Not an accented letter whose marks went in as far
        # as they could: the rest is squeezed below, the same way at every weight (polytonic capitals took a
        # refit at some weights and a squeeze at others, so their ink fell with weight)
        if x1 - x0 > SPILL[1] - SPILL[0] and not tucked:
            if keep:
                return None
            p = self.transform(g.path, self.own_params(g, None))  # plain condense: mono forms would widen it again
            x0, _, x1, _ = self.ink(p)
            if x1 - x0 > SPILL[1] - SPILL[0]:  # odd shape the stroke logic overshot on (onehalf): plain squeeze
                p = _shear(scale(_shear(p, -self.tan), ROOM_MAX / (x1 - x0), 1), self.tan)
                x0, _, x1, _ = self.ink(p)
        if room < x1 - x0:  # a little wider than the cell (or the room tuck allowed): squeezed, unslanted
            # so an italic keeps its angle; at most 6% unless an accented letter's letter would not give room
            p = _shear(scale(_shear(p, -self.tan), (room - 0.5 if tucked else ADV - 1) / (x1 - x0), 1), self.tan)
            x0, _, x1, _ = self.ink(p)
        # shift in, keeping the base's shape: clear of the neighbours when the ink allows
        lo, hi = next(((a, b) for a, b in ((MARGIN, ADV - MARGIN), (MARGIN / 2, ADV - MARGIN / 2), (0, ADV), SPILL) if x1 - x0 <= b - a), SPILL)
        if x0 < lo or x1 > hi:
            p = translate(p, lo - x0 if x0 < lo else hi - x1)
        return p

    def on_base(self, g):
        """A Fira accented letter that left the cell, set as the Neue ones are: its base's fit, the marks
        tucked in (Dyslexic Mono Ӂ, squeezed as a whole, came out narrower than Ж); what they leave over is
        squeezed as place() does. None where the letter does not carry its base whole or would change its pieces."""
        b = self.root(g) if accented(g) else None
        if b is None or self.squeezed(self.gs[b]):
            return None
        prm = self.param_for(b)
        try:
            if self.carried(g, self.transform(g.path, prm), prm) is None:
                return None
        except PathOpsError:
            return None
        p = self.place(g, prm, keep=True)
        return None if p is None or _worse(g.path, p) else p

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
            if self.fixed(g) or picture(g):  # a picture is no form of its first letter (␇ took B's condense and B's shift)
                self.params[name] = (None, None, 0)
            elif g.origin == "fira":  # Fira glyph a later stage (S9) respaced: refit, no mono forms
                self.params[name] = self.own_params(g, None)
            else:
                b = self.base(g)
                prm = self.param_for(b) if b else self.own_params(g, self.kind(name) if self.serif else None)
                if prm[1] == "l" and any(c.startswith("caron.alt") for c, _, _ in g.components):
                    prm = (prm[0], "l'", prm[2])
                self.params[name] = prm
        return self.params[name]

    def three_dots(self, g):
        """The Dyslexic … where its dots outgrow the cell: each dot scaled evenly about the baseline, the three
        spread over the cell. Condensed like a letter, the middle dot was an inner stroke and gave up its weight
        (SemiBold: 0.58 of the other two)."""
        if not self.dys or g.unicodes != [0x2026]:
            return None
        parts = sorted(components(_shear(g.path, -self.tan)), key=lambda c: bounds(c)[0])
        if len(parts) != 3 or bounds(parts[2])[2] - bounds(parts[0])[0] <= ROOM:
            return None
        w = max(bounds(c)[2] - bounds(c)[0] for c in parts)
        room = ADV - 2 * MARGIN
        k = min(1.0, room / (3 * w + 2 * 0.25 * w))  # a quarter of a dot between two dots at least
        out = Path()
        for c, x in zip(parts, (MARGIN + k * w / 2, ADV / 2, ADV - MARGIN - k * w / 2)):
            x0, y0, x1, _ = bounds(c)
            out.addPath(remap(c, lambda a, b: (x + (a - (x0 + x1) / 2) * k, y0 + (b - y0) * k)))
        p = _shear(out, self.tan)
        x0, _, x1, _ = self.ink(p)
        return translate(p, (ADV - x0 - x1) / 2)

    def plain_art(self, g):
        """Sans families: Fira art of slabbed i j l drawn with the plain fitted letters, as Sans
        draws it, or None for any other glyph. ι and its accented forms: ı, and the glyph's own
        marks moved with the stem. The calt forms i j l take after f F I T (i.salt_low) and the
        ss10 letter ligatures (f_i.liga.ss10): the letters, each in its own cell. ĳ Ĳ: i + j and
        I + J set side by side, fitted together into the one cell."""
        base, _, sfx = g.name.partition(".")
        parts = base.split("_") if sfx.startswith("liga") else [base] if sfx == "salt_low" else []
        if g.origin == "fira" and not g.unicodes and parts and all(c in self.gs for c in parts) \
                and any(self.kind(c) for c in parts):
            p = None
            for k, c in enumerate(parts):  # Fira's art starts at -600 x (cells - 1)
                q = translate(self.fit(c).path, ADV * (k + 1 - len(parts)))
                p = q if p is None else union(p, q)
            return p
        ch = chr(g.unicodes[0]) if len(g.unicodes) == 1 else ""
        pair = DIGRAPHS.get(ord(ch)) if ch else None
        if pair and all(ord(c) in self.cmap for c in pair):
            return self.digraph(g, *(self.gs[self.cmap[ord(c)]] for c in pair))
        d = unicodedata.normalize("NFD", ch)
        # U+1FBE prosgegrammeni decomposes to ι alone: its own drawing, as in Sans
        if not d or d[0] != IOTA or (len(d) == 1 and ch != IOTA) \
                or ord(IOTA) not in self.cmap or DOTLESS_I not in self.cmap:
            return None
        body = self.fit(self.cmap[DOTLESS_I]).path
        if ch == IOTA:
            return body
        iota = self.gs[self.cmap[ord(IOTA)]].path
        pieces = components(g.path)
        marks = [q for q in pieces if is_empty(intersect(q, iota))]
        if len(marks) != len(pieces) - len(components(iota)):
            return None  # a mark touches the letter: Fira's drawing stays
        old = Path()
        for q in pieces:
            if not any(q is m for m in marks):
                old.addPath(q)
        # the stems at MID_Y: lower down, Fira's ι runs into its tail (Dyslexic Mono SemiBold Italic: one run 154..500 at
        # y 130, so ϊ ῐ ῖ ῗ's marks went 80 units left, out of the cell)
        new_run, old_run = ((_runs(_shear(q, -self.tan), MID_Y) or [None])[0] for q in (body, old))
        if new_run is None or old_run is None:
            return None
        out = Path()
        out.addPath(body)
        for q in marks:
            out.addPath(translate(q, (new_run[0] + new_run[1] - old_run[0] - old_run[1]) / 2))
        return out

    def digraph(self, g, a, b):
        """ĳ Ĳ in the sans families: a then b as typed (b at a's advance), fitted into the cell. Wider than
        ROOM, both letters are condensed alike (the wide-letter room), each on its own with its stroke weight
        put back, and keep their scaled places: condensed as one glyph, the weight put back welds I to J.
        Then b moves right until DIGRAPH_GAP of white lies between them (the italic j's hook meets the i)."""
        us = [_shear(a.path, -self.tan), translate(_shear(b.path, -self.tan), a.adv)]
        x0 = min(bounds(u)[0] for u in us)
        ink = max(bounds(u)[2] for u in us) - x0
        k = 1.0 if ink <= ROOM else min(ROOM_MAX, ROOM + ROOM_GROW * (ink - ROOM)) / ink
        parts = []
        for u in us:
            ux0, _, ux1, _ = bounds(u)
            v = u
            for regain in REGAIN if k < 1 else ():
                v = self.condense(u, k * (ux1 - ux0), regain)(u)
                if not _worse(u, v):
                    break
            parts.append(translate(v, x0 + (ux0 - x0) * k - bounds(v)[0]))
        fa, fb = (embolden(q, DIGRAPH_GAP / 2) for q in parts)
        dx = 0
        while dx < 200 and not is_empty(intersect(fa, translate(fb, dx))):
            dx += 2
        p = _shear(union(parts[0], translate(parts[1], dx)), self.tan)
        ix0, _, ix1, _ = self.ink(p)
        return self.place(g.with_(path=p), (None, None, (ADV - ix0 - ix1) / 2))

    def fit(self, name):
        if name in self.out:
            return self.out[name]
        g = self.gs[name]
        plain = None if self.serif or g.mark else self.plain_art(g)
        if plain is not None:
            r = g.with_(path=plain, adv=ADV)
        elif g.mark or self.fixed(g):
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
        elif (p := self.three_dots(g)) is not None or (p := self.beside(g)) is not None:
            r = g.with_(path=p, adv=ADV)
        elif g.origin == "fira" and self.squeezed(g) and (p := self.on_base(g)) is not None:
            r = g.with_(path=p, adv=ADV)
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
            # Thinned no further than leaves the slivers an opening by SLIVER_R x the stem takes (the audit's spike
            # measure) within SLIVER of the squeezed glyph's: the full amount left Serif Dyslexic Mono Bold Ԫ's slabs
            # hairlines (0.002 -> 0.071 of its ink).
            rs = SLIVER_R * self.stem
            least = slivers(u, rs) + SLIVER if k < 0.9 else 0.0
            if k < 0.9 and (tight(u) or 0) >= TIGHT_FLOOR:
                u = next((v for v in (vthin(u, f * (1 - k) * self.stem * BAR_FOLLOW / 2) for f in (1, 0.5, 0.25))
                          if slivers(v, rs) <= least), u)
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
                    if of_path(v) != t0 or d > 0.22 * self.stem or slivers(v, rs) > least or any(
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
        if not g.mark and wide(g):  # Fira draws 「 」 🌐 in one cell: two, as terminals lay them out, Fira's cell centred in them
            r = r.with_(path=translate(r.path, ADV / 2), adv=2 * ADV)
        self.out[name] = r
        return r


def accented(g):
    """A letter that decomposes into a base and combining marks (ų Ӂ ḿ), not a ligature or fraction."""
    ch = chr(g.unicodes[0]) if len(g.unicodes) == 1 else ""
    d = unicodedata.normalize("NFD", ch) if unicodedata.category(ch or " ")[0] == "L" else ""
    return len(d) > 1 and all(unicodedata.category(c)[0] == "M" for c in d[1:])


def greek(g):
    return len(g.unicodes) == 1 and unicodedata.name(chr(g.unicodes[0]), "").startswith("GREEK")


def fraction(g):
    return any(unicodedata.category(chr(u)) == "No" for u in g.unicodes)


def picture(g):
    """A control picture (␇ ␤) drawn from small letters: compose has already set them on the cell, where Fira's stand."""
    return g.origin == "built" and g.adv == ADV and bool(g.unicodes) and all(0x2400 <= u <= 0x243F for u in g.unicodes)


def wide(g):
    """East Asian wide or fullwidth: two cells, as terminals lay these characters out."""
    return any(unicodedata.east_asian_width(chr(u)) in "WF" for u in g.unicodes)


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


def monospace(gs, weight, dyslexic, serif=True):
    f = _Fitter(gs, target_stem(weight, dyslexic), _italic_tan(gs), dyslexic, serif)
    return gs.mapped(lambda g: f.fit(g.name))
