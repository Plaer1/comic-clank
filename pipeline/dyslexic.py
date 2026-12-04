"""S9 dyslexic: the Comic Clank Dyslexic design (owner-approved 2026-11-13). OWNER: S9 worker.

Contract:
  dyslexify(base_of, weight, italic) -> GlyphSet
    base_of(weight_name) returns the flat merged base of that weight for this slope
    (family._base(w, italic, False, flat=True): monoline, Neue's x-height, no cone, no
    flare). A GlyphSet is accepted in its place (older callers): the bases are then
    fetched from family. Names, order and glyph count are those of base_of(weight).

The design, per letter, in unslanted space (italics: deslant, apply, reslant):
  - Stroke: one smooth wedge, thin at the top and heavy at the foot (`ballast`). Each
    weight starts from a LIGHTER flat base (C.DYS_SRC) and grows to C.DYS_STEMS (top,
    foot); the growth is lifted, so ink stands on the baseline and bowl bottoms get
    thick. Feet are sliced flat. Tops lean in (dynamics.top_flare).
  - Mirror letters unlike by shape: leans (b d p q n m), b's bowl swells at the baseline,
    toes (d l t u), q tail, entry spurs (n m p), tucked joins (b d u at the baseline,
    n m at the top), u w wide, n m narrow.
  - Mirror letters unlike by length: b f h k l long ascenders, d t short; g j p y long
    descenders, q short. Lengths are fitted to the shared line metrics.
  - Dots of i j . : ; ? ! are one squat wedge (after OpenDyslexic's, with round marker
    corners; į and the i alternates composed with the dot accent take i's, `_wedge_dotted`);
    the comma and the foot of ; are a slanted bar. Dotted, narrow zero.
  - Capitals and figures taller and a little heavier; E F narrower with lower bars, H's
    crossbar low. Quote marks and . , : ; ? ! bigger. Everything C.DYS_SIZE bigger,
    lowercase wider, wide letter and word spacing.

Which glyphs get what (`_kind`):
  design  every Neue glyph (letters, figures, punctuation, operators); Fira letters
          (Greek, Cyrillic, extended Latin). Letter-specific cues follow `base_letter`
          (accented forms, and the Cyrillic letters that are the Latin shape).
          Fira letters keep their 600 cell: S4 / S7 space them.
  plain   a Neue glyph the design breaks: the same-weight flat glyph, sized and
          tracked, no wedge.
  keep    marks, cell glyphs (box drawing, braille, powerline), ligature pieces, other
          Fira symbols: the same-weight flat glyph, untouched.
  Composites built by compose are redrawn from the new parts (compose.recompose).
A glyph whose pieces or holes change under the design falls back: design without the
letter cues, then plain (FALLBACKS counts them).

Self-check renders: uv run python -m pipeline.dyslexic [Family] [Weight] [italic]
"""
import math
import unicodedata
from collections import Counter

from fontTools.misc.bezierTools import splitCubicAtT
from fontTools.pens.basePen import BasePen
from pathops import LineCap, LineJoin, PathOpsError

from . import comicify, compose, config as C, dynamics, sans, topology, unweld
from .geom import (Path, bounds, clean, difference, embolden, intersect, is_empty, rect, remap,
                   scale, thin, translate, union)
from .glyphs import GlyphSet
from .sans import counters

FAR = 5000
SIZE = C.DYS_SIZE
XH = C.DYS_HEIGHT / SIZE             # working x-height: everything is drawn at this size, then scaled by SIZE
PROBES = (0.30, 0.45, 0.60, 0.75)  # x XH: stem search heights; the narrowest run is the bare stem

# ---- the approved values (mock-up round 5), at Regular, before SIZE ----
TOP0, FOOT0 = C.DYS_STEMS["Regular"]
POWER = 1.25                     # wedge profile: growth rises as depth ** POWER
DESC_SHARE = 0.16                # growth down the descender, as a share of the way from top to foot
DIRS = 16                        # directions the wedge growth is pushed out in (a 16-gon for a disc: within 2%)
FLAT = 12                        # units sliced off the round bottom (x weight ratio)
TOP_FLARE = 0.6                  # dynamics.top_flare strength
ASC = 1.5                        # long ascenders: stretch above the x-height
ASC_LINE = 230                   # ... up to this far above the x-height; accents above ride along
DESC = 1.13                      # long descenders: stretch below DESC_FROM (as long as C.DESCENT allows)
DESC_SHORT = 0.82                # q: shorter than drawn, so long and short still differ clearly
DESC_FROM = -20
EASE = (30, 200)                 # units under the baseline where the foot's growth starts to ease to the descender's, and over how many
EASE_HOOK = 110                  # ... over how many in g from Medium up, where the full growth shut the hook on the bowl
HOOKED = set("çÇşŞ¸ҫҪҙҘąĄęĘ˛")  # letters with a cedilla (ţ ķ ļ ņ ŗ ģ have a comma) or an ogonek of their own (į ų are composed)
SEAM = 7.0                       # fillet where a hook hangs from its foot
HOOK = 0.26                      # g: share of the weight ratio over Regular's its descender gets longer by
ASC_LONG, DESC_LONG = set("bfhklþßﬁﬂ"), set("gjpyþ")
LEAN = {"d": 4.5, "b": -2, "p": 4, "q": -3, "m": 3, "n": -2}   # degrees to the right
PEAR = {"b": 0.2}
WIDE = {"u": 1.095, "n": 0.925, "w": 1.085, "m": 0.95, "0": 0.89, "O": 1.055, "E": 0.8, "F": 0.82}
LOWER_WIDE = 1.05
CAP_TALL = 1.12
CAP_HEAVY = 7                    # extra growth per side on capitals and . , : ; ? ! ' "
PUNCT_BIG, QUOTE_BIG = 1.15, 1.3
BAR_LOW = {"H": 0.74, "E": 0.86, "F": 0.86}
TOES, FLAGS, FLAG_K = set("dltu"), set("nmp"), 1.35
TUCKS = {"b": "bl", "d": "br", "u": "br", "n": "tl", "m": "tl2"}
DOTTED = set("ijįіј")            # letters whose top piece is a dot (not an accent)
WEDGE = dict(W=188, h=0.8, top=0.6, r=26, gap=118, comic=1.0)
BIG_PUNCT = set(".,:;?!")
TUCK = 0.5                       # share of a toe / spur overhang added to the advance

# all x the stroke (mean of top and foot stem):
FOOT_W, FOOT_E, FOOT_L, FOOT_LIFT = 0.80, 0.10, 0.50, 0.38
Q_L, Q_LIFT = 0.85, 0.55         # q's tail is longer: nothing sits right of it
FLAG_W, FLAG_L, FLAG_DROP = 0.60, 0.62, 0.30
DOT_W, DOT_H = 0.80, 1.7         # zero dot: width x stroke, height x dot width
BASE_FLOOR = -30                 # lowest stem bottom for d/l/t toes (an attached cedilla hangs lower)
RAISED = 40                      # a letter or figure starting this far over the baseline is raised (Fira's Љ: 10, x.multiply: 77)

LGC = ((0x41, 0x2AF), (0x370, 0x52F), (0x1C80, 0x1C8F), (0x1D00, 0x1DBF), (0x1E00, 0x1FFF),
       (0x2C60, 0x2C7F), (0xA640, 0xA69F), (0xA720, 0xA7FF), (0xAB30, 0xAB6F), (0xFB00, 0xFB06))
# Letters that are the shape of a Latin letter with a cue. The last three are stroked
# letters without an NFD form.
LOOKALIKE = {"ԁ": "d", "ԛ": "q", "р": "p", "у": "y", "һ": "h", "ԝ": "w",
             "đ": "d", "ł": "l", "ƚ": "l"}
CELL_PARTS = (".liga", ".seq", ".spacer")
DUST, POCKET = 60, 1600          # units^2: specks and pinholes dropped; largest pocket filled under a letter (Italic ç ş: 1518)
BELOW = set("\u0326\u0327\u0328\u0345")  # marks below that may touch their letter
MARK_ST = (TOP0 + FOOT0) / 2     # spacing ¸ ˛: flared as at Regular (Bold's stroke left ¸ unflared, lighter than SemiBold's)
GROWTHS = (1.0, 0.7, 0.45)       # share of the wedge growth tried when the full one welds a dense letter (Ж Ш ю)
FALLBACKS = Counter()            # "no cues" / "growth 0.7" / "plain" -> glyphs that fell back
FELL = {}                        # glyph name -> what it fell back to (last run)


def base_letter(u):
    b = unicodedata.normalize("NFD", chr(u))[0]
    return LOOKALIKE.get(b, b)


def _char(gs, g):
    """The character a glyph stands for: its own, or its base name's (zero.tf, a.ss01)."""
    if g.unicodes:
        return chr(g.unicodes[0])
    b = gs.get(g.name.split(".")[0])
    return chr(b.unicodes[0]) if b is not None and b.unicodes and b is not g else ""


def is_lgc_letter(gs, g):
    ch = _char(gs, g)
    return bool(ch) and unicodedata.category(ch).startswith("L") and any(a <= ord(ch) <= z for a, z in LGC)


def _kind(gs, g):
    """'design' | 'plain' | 'keep' (see module doc)."""
    if g.mark or g.origin == "built" or is_empty(g.path) or any(t in g.name for t in CELL_PARTS):
        return "keep"
    ch = _char(gs, g)
    if not ch or comicify._exempt_u(ord(ch)) or 0xE000 <= ord(ch) <= 0xF8FF:
        return "keep"
    cat = unicodedata.category(ch)
    letter = cat in ("Lu", "Ll", "Lt") and any(a <= ord(ch) <= z for a, z in LGC)
    if g.origin == "fira":
        return "design" if letter else "keep"
    return "design"  # every Neue glyph, as in the approved mock-up (a glyph the wedge breaks falls back to plain)


class _W:
    """Numbers of one weight (all before SIZE)."""

    def __init__(self, weight):
        self.top, self.foot = C.DYS_STEMS[weight]
        self.src = C.DYS_SRC[weight]
        self.mono = False                             # bound for the mono cell
        self.r = self.top / TOP0                      # weight ratio to Regular
        self.st = (self.top + self.foot) / 2          # stroke the cues are sized from
        self.heavy = CAP_HEAVY * self.r
        self.flat = FLAT * self.r
        k = self.r ** 0.6                             # dots grow slower than stems
        self.wedge = dict(WEDGE, W=WEDGE["W"] * k, r=WEDGE["r"] * k)
        # source stems and embolden of the flat base (Latin; Fira is drawn at C.stem)
        self.emb = {"neue": C.SANS_EMBOLDEN[self.src], "fira": 0.0}
        self.s0 = {"neue": C.stem(self.src, flat=True), "fira": C.stem(self.src)}

    def growth(self, origin, extra=0.0, k=1.0):
        """(d_top, d_foot, d_desc) per side for a glyph of this origin; k = share of the growth."""
        s0 = self.s0.get(origin, self.s0["neue"])
        dt, db = k * max(0.0, (self.top - s0) / 2) + extra, k * max(1.0, (self.foot - s0) / 2) + extra
        return dt, db, dt + (db - dt) * DESC_SHARE

    def heights(self, origin, dt, cap_extra):
        """(x-height to stretch to, capital stretch) so every weight ends at Regular's heights:
        the wedge raises a top by twice its top growth, and the flat bases differ in embolden."""
        e = self.emb.get(origin, 0.0)
        ref_dt, ref_e = (TOP0 - C.stem("Light", flat=True)) / 2, C.SANS_EMBOLDEN["Light"]
        xh = XH + 2 * ref_dt + ref_e - 2 * dt - e
        cap = (C.CAP * CAP_TALL + ref_e + 2 * (ref_dt + (CAP_HEAVY if cap_extra else 0)) - e - 2 * (dt + cap_extra)) / C.CAP
        return xh, cap


# ---------- guards ----------

def area(p):
    return abs(p.area) if not is_empty(p) else 0.0


def keep(q, p):
    """Guard: an ink-adding step must not lose ink (skia can drop contours)."""
    try:
        return q if area(clean(q)) >= 0.99 * area(clean(p)) else p
    except PathOpsError:
        return p


def _holes(p):
    cs = list(p.contours)
    out = max(cs, key=lambda c: abs(c.area)).clockwise if cs else None
    return sum(abs(c.area) for c in cs if c.clockwise != out)


PINHOLE = 400.0  # units^2: a counter under this that was three times as large in the flat glyph has filled
NO_COUNTER = 0.5  # fractions, superiors: least share of the same-weight flat glyph's counter (the 4 of ¼ ¾)


def _hole_areas(p):
    cs = [c for c in clean(p).contours if abs(c.area) >= DUST]
    out = max(cs, key=lambda c: abs(c.area)).clockwise if cs else None
    return sorted(abs(c.area) for c in cs if c.clockwise != out)


ACCENT = (0.52, 255)  # x the tallest piece's height (accents: up to 0.5; the figures of ¾: 0.55), and units (ˇ ˆ, the bars of Ξ): a
# lower piece of a letter is not flared, at any weight. By the weight's own stroke every accent was at Light, the left stroke
# of Ő at Regular, and º was not at Bold


def flare(q, W, stem=None):
    """dynamics.top_flare, guarded: skia now and then fills a counter in the union (Regular g).
    A sideways flare never takes a fifth of the counters; retry on shifted bands, else no flare.
    stem: the stroke top_flare measures "too short to flare" by (default this weight's)."""
    for xh in (XH, XH + 7, XH - 7):
        try:
            r = keep(dynamics.top_flare(q, TOP_FLARE, xh, W.r, stem or W.st), q)
        except PathOpsError:
            continue
        if r is q or _holes(clean(r)) >= 0.8 * _holes(clean(q)):
            return r
    FALLBACKS["no flare"] += 1
    return q


def keep_cut(q, p):
    """Guard for a cut: it must not split the letter or remove more than a nick."""
    try:
        return q if topology.of_path(q) == topology.of_path(p) and area(clean(q)) >= 0.9 * area(clean(p)) else p
    except PathOpsError:
        return p


# ---------- shape ----------

def extend(p, xh, ka, kd):
    """Longer ascenders (the stretch between the x-height and the ascender line; accents
    above it ride along) and descenders (below DESC_FROM)."""
    top = xh + ASC_LINE

    def f(x, y):
        if y > top:
            return x, y + ASC_LINE * (ka - 1)
        if y > xh:
            return x, xh + (y - xh) * ka
        return x, y + (y - DESC_FROM) * (kd - 1) if y < DESC_FROM else y
    return remap(p, f)


def lean(p, deg):
    t = math.tan(math.radians(deg))
    return remap(p, lambda x, y: (x + y * t, y))


def pear(p, xh, a, xs):
    """Bowl right of x = xs gets wider toward the baseline (a = share at y 0, none at the x-height)."""
    def f(x, y):
        k = 1 + a * min(1.0, max(0.0, 1 - y / xh))
        return (xs + (x - xs) * k, y) if x > xs else (x, y)
    return remap(p, f)


def widen(p, k, ox=None):
    ox = bounds(p)[0] if ox is None else ox
    return remap(p, lambda x, y: (ox + (x - ox) * k, y))


def low_bar(p, k, y1):
    """Move the crossbar of a capital down (k < 1) without touching its feet or head:
    heights below the middle are squeezed, above it (up to y1, the cap line) stretched."""
    y0 = bounds(p)[1]
    mid = (y0 + y1) / 2

    def f(x, y):
        if y <= y0 or y >= y1:
            return x, y
        if y < mid:
            return x, y0 + (y - y0) * k
        return x, y1 - (y1 - y) * (y1 - (y0 + (mid - y0) * k)) / (y1 - mid)
    return remap(p, f)


class _Dense(BasePen):
    """Forward to `out` with long segments cut into pieces at most STEP tall, so a warp that
    varies with height bends straight stems too."""
    STEP = 55.0

    def __init__(self, out):
        super().__init__(None)
        self.out, self.cur = out, (0.0, 0.0)

    def _moveTo(self, p):
        self.out.moveTo(p)
        self.cur = p

    def _lineTo(self, p):
        (x0, y0), n = self.cur, max(1, math.ceil(abs(p[1] - self.cur[1]) / self.STEP))
        for i in range(1, n + 1):
            self.out.lineTo((x0 + (p[0] - x0) * i / n, y0 + (p[1] - y0) * i / n))
        self.cur = p

    def _curveToOne(self, a, b, c):
        ys = (self.cur[1], a[1], b[1], c[1])
        n = max(1, math.ceil((max(ys) - min(ys)) / self.STEP))
        for _, p1, p2, p3 in splitCubicAtT(self.cur, a, b, c, *[i / n for i in range(1, n)]):
            self.out.curveTo(p1, p2, p3)
        self.cur = c

    def _closePath(self):
        self.out.closePath()

    def _endPath(self):
        self.out.endPath()


def _banded(p, xh, d_top, d_base, d_desc, n=40, m=12, ease=EASE):
    """The wedge in thin level bands, each grown evenly and lifted by its own amount. Exact
    and sturdy, but it leaves small steps and many points: the fallback of `ballast`."""
    _, y0, _, y1 = bounds(p)

    def piece(d, lo, hi):
        lo, hi = max(lo, y0 - 1), min(hi, y1 + 2 * d + 1)
        if hi <= lo:
            return None
        src = intersect(p, rect(-FAR, lo - 2 * d - 2, FAR, hi + 2))  # ink within reach of the band
        if is_empty(src):
            return None
        return intersect(translate(embolden(src, d) if d > 0 else src, 0, d), rect(-FAR, lo, FAR, hi))

    bands = [(d_top, xh, FAR)]
    for i in range(n):
        d = d_top + (d_base - d_top) * ((i + 1) / n) ** POWER
        bands.append((d, xh * (1 - (i + 1) / n) - (ease[0] if i == n - 1 else 0), xh * (1 - i / n)))
    for i in range(m):  # under the baseline: ease to d_desc over `ease` units
        d = d_base + (d_desc - d_base) * (i + 1) / m
        bands.append((d, -ease[0] - ease[1] / m * (i + 1) if i < m - 1 else -FAR, -ease[0] - ease[1] / m * i))
    out = None
    for d, lo, hi in bands:
        q = piece(d, lo, hi)
        if q is not None and not is_empty(q):
            out = q if out is None else union(out, q)
    return p if out is None else out


BANDED = Counter()  # glyph ballasts that needed the banded fallback (skia mis-joined the smooth one)


def _sure_union(a, b):
    """union that loses nothing of a and b: skia drops a piece now and then, not from b a hair off."""
    for dx, dy in ((0, 0), (0.013, 0.007), (-0.017, 0.011), (0.029, -0.023), (0.051, 0.037)):
        t = translate(b, dx, dy) if dx else b
        try:
            u = union(a, t)
            if area(difference(a, u)) < 5 and area(difference(t, u)) < 5:
                return u
        except PathOpsError:
            pass
    return union(a, b)


def ballast(p, xh, d_top, d_base, d_desc, ease=EASE):
    """Weight that pools at the baseline as one smooth wedge: every edge grows by d_top at
    the x-height and d_base at the baseline, rising as depth ** POWER, easing to d_desc down
    the descender. The growth is lifted by its own amount, so the ink still stands on the
    baseline and the extra weight goes up into the letter (thick bowl bottoms), not below
    the line.
    Drawn without steps: the outline is grown evenly by d_top, then copies of its lower part
    are pushed out in DIRS directions by the extra growth at their height (a smooth warp) and
    joined. skia now and then mis-joins near-coincident copies, so the result is checked
    against what the growth can reach; the banded construction is the fallback."""
    base = translate(embolden(p, d_top), 0, d_top) if d_top > 0 else p
    a, b = d_base - d_top, d_desc - d_top
    if a <= 0.5:
        return base

    def extra(y):
        if y >= xh:
            return 0.0
        if y >= 0:
            return a * (1 - y / xh) ** POWER
        if y >= -ease[0]:
            return a
        return a + (b - a) * min(1.0, (-ease[0] - y) / ease[1])

    low = intersect(base, rect(-FAR, -FAR, FAR, xh))  # above the x-height nothing grows: no copies there
    if is_empty(low):
        return base
    dense = Path()
    low.draw(_Dense(dense.getPen()))
    reaches = {}

    def within(out):
        """out stays within what the copies can reach: each level slab of the base, grown by its largest extra and lifted.
        skia loses a slab, or a wedge of its growth, now and then (Regular O U a d, Bold O G were given the banded steps for
        it): the unions are checked, and what still sticks out is measured against copies of the slab, not its growth."""
        for copies in (False, True):
            if copies not in reaches:
                r = base
                for lo, hi, e in [(-FAR, 0.0, a)] + [(xh * k / 6, xh * (k + 1) / 6, extra(xh * k / 6)) for k in range(6)]:
                    part = intersect(base, rect(-FAR, lo - 1, FAR, hi + 1))
                    if not is_empty(part):
                        r = _sure_union(r, translate(embolden(part, e + 1.5), 0, e))
                        for t in range(16 if copies else 0):
                            r = _sure_union(r, translate(part, (e + 2) * math.cos(t * math.pi / 8), e + (e + 2) * math.sin(t * math.pi / 8)))
                reaches[copies] = r
            if area(difference(out, reaches[copies])) < 40:
                return True
        return False

    for join, phase in ((j, f) for j in (union, _sure_union) for f in (0.31, 0.11, 0.43)):
        try:
            out = base
            for i in range(DIRS):
                # turned off the axes: no two copies then share an upright or level edge
                t = 2 * math.pi * (i + phase) / DIRS
                c, sn = math.cos(t), math.sin(t)

                def warp(x, y, c=c, sn=sn):
                    e = extra(y)
                    for _ in range(3):  # the growth at the height the lifted copy lands on: e = extra(y + e)
                        e = extra(y + e)
                    return x + e * c, y + e * (1 + sn)
                out = join(out, remap(dense, warp))
            if area(difference(base, out)) >= 40:
                continue
            if topology.of_path(out)[1] > topology.of_path(base)[1]:
                break  # a pocket closed: the other phases close it too
            if within(out):
                return out
        except (PathOpsError, TypeError):
            pass
    BANDED["ballast"] += 1
    return _banded(p, xh, d_top, d_base, d_desc, ease=ease)


MOAT = 0.22  # x stem: white the weight leaves between two pieces of one glyph


def ballast_apart(p, xh, d_top, d_base, d_desc, gap, ease=EASE):
    """ballast, piece by piece: the largest piece grows freely, the growth of every other piece
    stops `gap` short of the rest (grown or not yet). Grown together, a comma or iota fused into the foot above it, the dots
    of a dieresis into a bar, the dots of ÷ into its bar. One-piece glyphs and crowds: plain."""
    parts = sorted(sans.components(p), key=lambda c: -area(c))
    if not 2 <= len(parts) <= 8:
        return ballast(p, xh, d_top, d_base, d_desc, ease)
    try:
        done = []
        for i, part in enumerate(parts):
            g = ballast(part, xh, d_top, d_base, d_desc, ease)
            if i == 0:  # the letter itself always gets its full weight: the marks give way
                done.append(g)
                continue
            rest = Path()
            for o in done + parts[i + 1:]:
                rest.addPath(o)
            cut = difference(g, embolden(clean(rest), gap))
            # the piece must survive whole: if the others crowd it out, it keeps its ungrown shape
            done.append(cut if not is_empty(cut) and topology.of_path(cut) == topology.of_path(part) and area(cut) >= 0.85 * area(part) else part)
        out = Path()
        for g in done:
            out.addPath(g)
        out = clean(out)
        return out if topology.of_path(out) == topology.of_path(p) else ballast(p, xh, d_top, d_base, d_desc, ease)
    except PathOpsError:
        return ballast(p, xh, d_top, d_base, d_desc, ease)


def twins_apart(p, grow, gap, alike=True):
    """p with its like pieces (the two strokes of „ " ˝, the chevrons of « », the dots of … ¨), standing side by
    side, moved apart until they can all grow in full, `gap` of white between them. ballast_apart has the first
    grow and the others give way: from Medium „ was one quote and a bitten one (0.63 of the other at Bold)."""
    parts = sans.components(p)
    areas = [area(c) for c in parts]
    if not 2 <= len(parts) <= 4 or alike and min(areas) < 0.97 * max(areas):
        return p
    parts.sort(key=lambda c: bounds(c)[0])
    box = [bounds(c) for c in parts]
    if any(min(a[3], b[3]) - max(a[1], b[1]) < 0.6 * min(a[3] - a[1], b[3] - b[1]) for a, b in zip(box, box[1:])):
        return p  # one over the other: the dots of :, the bars of =
    try:
        grown = [grow(c) for c in parts]
        if all(map(unweld.blob, grown)):  # the white unweld leaves between dots, here: the advance is counted on it (Regular „)
            gap = max(gap, unweld.DOT_GAP * min(bounds(c)[2] - bounds(c)[0] for c in grown))
        fat = [embolden(c, gap / 2) for c in grown]
        need = []
        for a, b in zip(fat, fat[1:]):
            d = 0
            while d < 240 and not is_empty(intersect(a, translate(b, d))):
                d += 4
            need.append(d)
    except PathOpsError:
        return p
    if not any(need):
        return p
    out, x = Path(), -sum(need) / 2
    for c, d in zip(parts, need + [0]):
        out.addPath(translate(c, x))
        x += d
    return out


TWIN_MARKS = {"\u0308", "\u030B"}  # dieresis, double acute


def marks_apart(p, grow, gap):
    """Letter p with the two marks over it (Ä Ő) moved apart as twins_apart moves the dots of ¨. ballast_apart grows the one in
    full and cuts the other back to keep the moat: from Medium up the right dot of Ä Ë Ï Ö Ü Ÿ had a bite out of it."""
    parts = sorted(sans.components(p), key=area)
    marks, rest = Path(), Path()
    for c in parts:
        (marks if c is not parts[-1] and bounds(c)[1] > bounds(parts[-1])[3] - 60 else rest).addPath(c)
    if len(sans.components(marks)) != 2:
        return p
    rest.addPath(twins_apart(marks, grow, gap))
    return rest


def hooked(p, grow, d, letter):
    """p, a letter with a cedilla or ogonek (or one standing alone): grow(the letter), and the hook grown as the tops are, d
    all round. With the foot's growth the cedilla was a blob from Regular up, the ogonek one from SemiBold."""
    if not letter:
        return translate(embolden(p, d), 0, d)
    width = lambda y: sum(b - a for a, b in _hruns(p, y))  # noqa: E731
    neck = next((y for y in range(8, -44, -2) if width(y) <= 1.4 * width(-45)), -12)  # the foot ends, the hook begins
    low = translate(embolden(intersect(p, rect(-FAR, -FAR, FAR, neck + 2)), d), 0, d)
    q = union(grow(intersect(p, rect(-FAR, neck, FAR, FAR))), low)
    seam = intersect(q, rect(-FAR, neck - 30, FAR, neck + 40))  # the copies ballast makes of the cut edge leave small teeth
    r = union(q, thin(embolden(seam, SEAM), SEAM))
    return r if 0 <= area(r) - area(q) < 300 else q  # more or less is skia's (Ş Bold: a wedge of 941 units^2)


def flat_foot(q, cut, raised=False):
    """Slice the round bottom off and stand the letter on the cut, so heavy bottoms read as
    weight resting on the line, not as round bulbs. A raised glyph (ª º ¹ ² ³ ⁴ ˆ ˇ, the x
    between figures) has no line to stand on: its bottom stays where it was."""
    y = bounds(q)[1] + cut
    return translate(intersect(q, rect(-FAR, y, FAR, FAR)), 0, -(cut if raised else y))


def _hruns(p, y, h=1.0):
    return sorted((c.bounds[0], c.bounds[2]) for c in intersect(p, rect(-FAR, y - h, FAR, y + h)).contours)


def _nick(pts, r):
    """A triangular notch with a round tip."""
    tri = Path()
    pen = tri.getPen()
    pen.moveTo(pts[0])
    for pt in pts[1:]:
        pen.lineTo(pt)
    pen.closePath()
    return embolden(clean(tri), r)


def tuck(q, kind, xh, foot, head, shift):
    """A tucked join: a round-tipped nick where a bowl or arch meets its stem, so the round
    part visibly tucks in behind the stem and the stem end stands clear.
    kind: 'bl' / 'br' = nick up from the baseline beside the left / right stem (b / d u);
          'tl' = nick down from the top beside the left stem (n); 'tl2' = beside the first
          two stems (m).
    shift(y) = sideways offset of the letter's lean at height y (stems are probed at mid
    height). foot / head = stroke thickness at the baseline / at the x-height."""
    ym = 0.45 * xh
    rs = _hruns(q, ym)
    if not rs:
        return q
    _, y0, _, y1 = bounds(q)
    nicks = []
    if kind in ("bl", "br"):
        w, h = 0.62 * foot, 0.74 * foot
        a, b = rs[0] if kind == "bl" else rs[-1]
        s = 1 if kind == "bl" else -1
        e = (b if kind == "bl" else a) - shift(ym) + s * 0.1 * foot   # the stem's inner edge at the baseline; the stem keeps its foot
        nicks.append(([(e, y0 - 30), (e + s * w, y0 - 30), (e + s * 0.22 * w, y0 + h)], 5))
    else:
        # Cut after the top flare (see _design): the flare grows sideways and would half refill
        # the nick, leaving a ragged slit. Steep on the stem side, slanting toward the arch.
        top = min(y1, xh + 40)
        w, h = 0.8 * head, 1.3 * head
        for a, b in rs[:2 if kind == "tl2" else 1]:
            # the stem's inner edge at the x-height: the wedge is narrower there than at the probe
            e = b + shift(xh) - shift(ym) - (1 - ym / xh) ** POWER * (foot - head) / 2 + 0.03 * head
            nicks.append(([(e, top + 30), (e + w, top + 30), (e + 0.22 * w, top - h)], 5))
    for pts, r in nicks:
        for k in (1.0, 0.8, 0.6):  # the first size that leaves the letter whole
            base_y = pts[0][1]
            tip = (pts[2][0], base_y + (pts[2][1] - base_y) * k)
            cut = keep_cut(difference(q, _nick([pts[0], pts[1], tip], r)), q)
            if cut is not q:
                q = cut
                break
    return q


# ---------- cues drawn as marker strokes ----------

def _stroke(start, curves, w):
    """Open centreline (cubic segments) stroked at width w with round caps."""
    p = Path()
    pen = p.getPen()
    pen.moveTo(start)
    for c in curves:
        pen.curveTo(*c)
    pen.endPath()
    p.stroke(w, LineCap.ROUND_CAP, LineJoin.ROUND_JOIN, 4)
    p.convertConicsToQuads()
    return p


def _stem(p, right):
    """(x0, x1, y) of the bare stem: the outermost run at each probe height, narrowest wins
    (a probe that crosses a bowl join or a crossbar gives a wider run)."""
    best = None
    for f in PROBES:
        runs = _hruns(p, f * XH)
        if runs:
            x0, x1 = runs[-1] if right else runs[0]
            if best is None or x1 - x0 < best[1] - best[0]:
                best = (x0, x1, f * XH)
    return best


def _column_end(p, x0, x1, y, down):
    """Lowest (down) / highest ink of the stem piece that crosses y (skips detached marks)."""
    part = intersect(p, rect(x0, -FAR, x1, y) if down else rect(x0, y, x1, FAR))
    best = None
    for c in part.contours:
        b = c.bounds
        if (b[3] >= y - 1.5) if down else (b[1] <= y + 1.5):
            v = b[1] if down else b[3]
            best = v if best is None else (min(best, v) if down else max(best, v))
    return best


def foot(p, st, q=False):
    """Toe out of the foot of the rightmost stem: level with its underside, FOOT_E past its
    right edge, then turned up (q: a longer tail)."""
    stem = _stem(p, True)
    if stem is None:
        return p
    x0, x1, y = stem
    cx = (x0 + x1) / 2
    ybot = _column_end(p, x0, x1, y, True)
    if ybot is None:
        return p
    if not q:
        ybot = max(ybot, BASE_FLOOR)  # t-cedilla, d-line-below: the mark must not carry the toe down
        if not is_empty(intersect(p, rect(x0, -FAR, x1 + 2 * st, ybot - 0.25 * st))):
            return p  # a cedilla/comma/line sits under the stem: it needs the toe's room
    wf = FOOT_W * st
    L, lift = (Q_L if q else FOOT_L) * st, (Q_LIFT if q else FOOT_LIFT) * st
    yb = ybot + wf / 2
    low = _hruns(intersect(p, rect(x0 - 2 * st, -FAR, x1 + 2 * st, FAR)), yb)
    edge = max((b for a, b in low if a <= cx <= b), default=x1)   # the foot's right edge
    ex = edge + FOOT_E * st
    toe = _stroke((cx, yb), [((cx + 0.3 * (ex - cx), yb), (cx + 0.7 * (ex - cx), yb), (ex, yb)),
                             ((ex + 0.55 * L, yb), (ex + 0.9 * L, yb + 0.35 * lift), (ex + L, yb + lift))], wf)
    return union(p, toe)


def flag(p, st):
    """Entry spur off the top-left of the leftmost stem: a slim stroke that starts inside
    the flared top and runs out of its corner, down-left."""
    stem = _stem(p, False)
    if stem is None:
        return p
    x0, x1, y = stem
    cx = (x0 + x1) / 2
    ytop = _column_end(p, x0, x1, y, False)
    if ytop is None:
        return p
    wf = FLAG_W * st
    y0 = ytop - wf / 2
    top = _hruns(intersect(p, rect(x0 - 2 * st, -FAR, x1, FAR)), y0)
    xl = min((a for a, b in top if b >= x0), default=x0)   # the flare's left edge
    ex, ey = xl - FLAG_L * st + wf / 2, y0 - FLAG_DROP * st
    tick = _stroke((cx, y0), [((xl + 0.3 * (cx - xl), y0), (ex + 0.35 * st, y0), (ex, ey))], wf)
    return union(p, tick)


def zero_dot(p, st):
    """Pill-shaped dot centred in the counter of 0."""
    h = counters(p)
    if is_empty(h):
        return p
    hx0, hy0, hx1, hy1 = bounds(h)
    cx, cy = (hx0 + hx1) / 2, (hy0 + hy1) / 2
    dw = min(DOT_W * st, 0.42 * (hx1 - hx0))
    dh = min(DOT_H * dw, 0.42 * (hy1 - hy0))
    return union(p, rect(cx - dw / 2, cy - dh / 2, cx + dw / 2, cy + dh / 2, dw / 2))


# ---------- dots ----------

def poly(pts, r):
    """Closed polygon with corners rounded to radius r (drawn r smaller, then grown by r)."""
    cx, cy = sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)
    p = Path()
    pen = p.getPen()
    inset = [(x + (cx - x) * r / max(abs(x - cx), abs(y - cy), 1), y + (cy - y) * r / max(abs(x - cx), abs(y - cy), 1)) for x, y in pts]
    pen.moveTo(inset[0])
    for pt in inset[1:]:
        pen.lineTo(pt)
    pen.closePath()
    return embolden(clean(p), r)


def wedge(cx, yb, w):
    """The dot of this face: OpenDyslexic's squat trapezoid (flat foot, narrow top), drawn
    by hand: fat round marker corners, a slight lean, and a top that tips to one side."""
    W, H, t, r, k = w["W"], w["W"] * w["h"], w["top"], w["r"], w["comic"]
    ln = (0.05 + 0.04 * k) * W
    return poly([(cx - W / 2, yb), (cx + W / 2, yb), (cx + t * W / 2 + ln, yb + H * (1 - 0.05 * k)),
                 (cx - t * W / 2 + ln, yb + H * (1 + 0.03 * k))], r)


def comma(cx, w):
    """Slanted bar: the wedge's top on the baseline line, leaning down to the left."""
    W, H, r, k = w["W"], w["W"] * w["h"], w["r"], w["comic"]
    return poly([(cx - 0.25 * W, H * (1 + 0.03 * k)), (cx + 0.45 * W, H * (1 - 0.05 * k)), (cx + 0.05 * W, -0.75 * H), (cx - 0.5 * W, -0.75 * H)], r)


def wedge_dots(q, ch, w, xh):
    """Every dot of i j . : ; ? ! becomes the wedge; , and the foot of ; become the slanted bar."""
    H = w["W"] * w["h"]
    if ch in "!?":
        # the weight step can fuse the dot to the stroke above it: cut a clear gap, then set the wedge
        low = intersect(q, rect(-FAR, -FAR, FAR, 0.6 * H))
        if is_empty(low):
            return q
        b = bounds(low)
        return union(intersect(q, rect(-FAR, 1.55 * H, FAR, FAR)), wedge((b[0] + b[2]) / 2, 0.0, w))
    comps = dynamics.components(q)
    out = Path()
    if ch in DOTTED:
        if len(comps) < 2:
            return q
        dot = max(comps, key=lambda c: bounds(c)[1])
        b = bounds(dot)
        if b[1] < 0.8 * xh or b[3] - b[1] > 2.5 * (b[2] - b[0]):  # Neue Light's dot is a pill, 1.8 x its width
            return q  # not a dot (the stem itself)
        for c in comps:
            out.addPath(wedge((b[0] + b[2]) / 2, xh + w["gap"], w) if c is dot else c)
        return out
    for c in comps:
        b = bounds(c)
        bw, bh = b[2] - b[0], b[3] - b[1]
        cx = (b[0] + b[2]) / 2
        if bw < 280 and bh < 330:
            if ch == "," or (ch == ";" and b[1] < 60):
                c = comma(cx, w)
            elif bh < 1.4 * bw:
                c = wedge(cx, 0.0 if b[1] < 60 else b[1], w)
        out.addPath(c)
    return out


# ---------- one glyph ----------

def _design(g, ch, W, cues=True, k=1.0, even=False):
    """The design on one flat glyph (upright path), before SIZE. -> (path, advance).
    Fira glyphs keep their advance (600 cell) and their centre."""
    cue = base_letter(ord(ch)) if cues else ""
    fira = g.origin == "fira"
    lower, upper, digit = ch.islower(), ch.isupper(), unicodedata.category(ch) == "Nd"
    punct = ch if ch in BIG_PUNCT or ch in "\"'" else base_letter(ord(ch)) if base_letter(ord(ch)) in BIG_PUNCT else ""
    extra = W.heavy if upper or punct else 0.0
    # a cedilla, ogonek or iota under it (NFKD: the spacing cedilla and ogonek too)
    below = bool(set(unicodedata.normalize("NFKD", ch)) & BELOW)
    if unicodedata.category(ch) == "No":
        k *= 0.5  # fractions, superiors: small figures with thin strokes. The full wedge made a blob of the 3 in ¾
    dt, db, dd = W.growth(g.origin, extra, k)
    ease, desc = EASE, DESC
    if cue == "g" and W.r > 1:  # continuous in the weight: Regular's g is the approved one
        t = min(1.0, (W.r - 1) / 0.15)
        ease, dd, desc = (EASE[0], EASE[1] + (EASE_HOOK - EASE[1]) * t), dd + (dt - dd) * t, DESC + HOOK * (W.r - 1)
    xh, cap_k = W.heights(g.origin, dt - extra, extra if upper else 0.0)
    p = g.path
    if sans.lift_kind(g, p):
        p = sans.taller_x(p, xh)
        if xh != XH:  # the per-weight x-height correction must not lengthen what hangs under the baseline
            p = remap(p, lambda x, y: (x, y * XH / xh if y < 0 else y))
    if lower:
        p = extend(p, xh, ASC if cue in ASC_LONG or ch in ASC_LONG else 1.0,
                   desc if cue in DESC_LONG else DESC_SHORT if cue == "q" else 1.0)
    ox0, _, ox1, _ = bounds(p)
    lsb, rsb = ox0, g.adv - ox1
    mid = (ox0 + ox1) / 2
    anchor = mid if fira else None  # Fira glyphs stay centred in their cell
    if lower:
        p = widen(p, LOWER_WIDE, anchor)
    if upper or digit:
        p = remap(p, lambda x, y: (x, y * cap_k))
    if cue in BAR_LOW and upper:
        p = low_bar(p, BAR_LOW[cue], C.CAP * cap_k)
    tab = 0.0  # width a tabular figure gives up to its cue: it keeps the advance of the other .tf figures
    if cue in WIDE and (cue != "0" or g.name.startswith("zero")):
        if g.name.endswith(".tf"):
            tab = (bounds(p)[2] - bounds(p)[0]) * (1 - WIDE[cue])
        p = widen(p, WIDE[cue], anchor)
    if cue in PEAR:
        p = pear(p, xh, PEAR[cue], ox0 + W.s0.get(g.origin, W.s0["neue"]))
    if cue in LEAN:
        p = lean(p, LEAN[cue])
    if punct:
        if ch in "\"'":  # quote marks: bigger, scaled about their top so they stay at cap height
            top = bounds(p)[3]
            p = remap(p, lambda x, y: (mid + (x - mid) * QUOTE_BIG, top + (y - top) * QUOTE_BIG))
        else:
            p = remap(p, lambda x, y: (mid + (x - mid) * PUNCT_BIG, y * PUNCT_BIG))
    # weight
    if not ch.isalnum():
        h = XH if lower else C.CAP * 0.8 * CAP_TALL
        p = twins_apart(p, lambda c: flare(ballast(c, h, dt, db, dd), W, MARK_ST if below else None), MOAT * W.st)
    elif ch in "ыЫ" and not W.mono:  # two strokes side by side: the second gave way to the bowl's growth, a bite at Bold
        p = twins_apart(p, lambda c: ballast(c, XH if lower else C.CAP * 0.8 * CAP_TALL, dt, db, dd), MOAT * W.st, False)
    elif set(unicodedata.normalize("NFD", ch)) & TWIN_MARKS:
        p = marks_apart(p, lambda c: ballast(c, XH if lower else C.CAP * 0.8 * CAP_TALL, dt, db, dd), MOAT * W.st)
    body = embolden(p, dt + (db - dt) * 0.5 ** POWER)  # spacing reference: the mid-height body
    if even:
        # last resort before the plain glyph: the same weight put on evenly, no wedge. A dense
        # letter whose wedge closes a pocket (Ĳ, ẞ, Ѭ) still gets the family's weight.
        q = body
        if unicodedata.category(ch) == "No" and -60 < bounds(p)[1] <= RAISED:
            q = translate(q, 0, -bounds(q)[1])  # a fraction stands on the line as its wedge form does (¾ Bold Italic: 66 under)
    else:
        grow = lambda c: ballast_apart(c, XH if lower else C.CAP * 0.8 * CAP_TALL, dt, db, dd, MOAT * W.st, ease)  # noqa: E731
        q = keep(hooked(p, grow, dt - extra, ch.isalnum()) if ch in HOOKED else grow(p), p)
        if ch.isalnum() and bounds(p)[1] > -60:
            q = flat_foot(q, W.flat, bounds(p)[1] > RAISED)
        t = math.tan(math.radians(LEAN.get(cue, 0)))
        if TUCKS.get(cue, "t")[0] == "b":
            q = tuck(q, TUCKS[cue], XH, W.foot, W.top, lambda y: y * t)
        tall = max(y1 - y0 for _, y0, _, y1 in map(bounds, dynamics.components(q)))
        q = flare(q, W, max(ACCENT[0] * tall, ACCENT[1]) / 2.2 if ch.isalnum() else MARK_ST if below else None)
        if TUCKS.get(cue, "b")[0] == "t":
            q = tuck(q, TUCKS[cue], XH, W.foot, W.top, lambda y: y * t)
    # letter cues, drawn after the weight as round marker strokes
    pre = bounds(q)
    if cue in TOES:
        q = keep(foot(q, W.st), q)
    if cue == "q":
        q = keep(foot(q, W.st, True), q)
    if cue in FLAGS:
        q = keep(flag(q, W.st * FLAG_K), q)
    if cue == "0" and g.name.startswith("zero"):
        q = keep(zero_dot(q, W.st), q)
    if (cues and ch in DOTTED) or punct in BIG_PUNCT:
        q = wedge_dots(q, ch if ch in DOTTED else punct, W.wedge, XH)
    post = bounds(q)
    q = _tidy(q, below)  # the spacing cedilla's hook: the weight closed a pocket at Regular and Medium
    if fira:
        return q, g.adv
    # spacing on the body: the flat glyph's sidebearings + track; half of a toe / spur overhang is given room
    bx0, _, bx1, _ = bounds(body)
    over_l, over_r = max(0.0, pre[0] - post[0]), max(0.0, post[2] - pre[2])
    shift = lsb + C.DYS_TRACK - bx0 + TUCK * over_l + tab / 2  # (a narrowed zero.tf sits in the middle)
    return translate(q, shift), lsb + (bx1 - bx0) + rsb + 2 * C.DYS_TRACK + TUCK * (over_l + over_r) + tab


def _tidy(q, below):
    """Drop specks and pinholes (skia leaves a few where copies nearly coincide). `below`: the
    glyph has a cedilla, ogonek or comma under it; a small pocket the growth closes between
    that mark and its letter is filled too."""
    q = clean(q)
    cs = list(q.contours)
    if len(cs) < 2:
        return q
    outer = max(cs, key=lambda c: abs(c.area)).clockwise
    out, changed = Path(), False
    for c in cs:
        a = abs(c.area)
        if a < DUST or (below and c.clockwise != outer and a < POCKET and c.bounds[3] < 0):
            changed = True
            continue
        c.draw(out.getPen())
    return out if changed else q


def _sound(q, src, ch, strict=False):
    """Same pieces and holes as the flat glyph (dotted zero: one more piece; ! ?: rebuilt
    from stroke + wedge, so two pieces)."""
    a, b = topology.of_path(q), topology.of_path(src)
    if a is None or b is None:
        return a == b
    if a[1] == b[1] and any(x < PINHOLE and x < 0.3 * y for x, y in zip(_hole_areas(q), _hole_areas(src))):
        return False  # a counter grown shut to a pinhole (SemiBold: the 4 of ¼ ¾ kept 216 units^2 of 1700)
    if ch in "!?" or base_letter(ord(ch)) in ("!", "?"):
        return a == (2, b[1])
    if ch == "0":
        return a == (b[0] + 1, b[1])
    if a != b and a[0] == b[0] and len(ch) == 1 and (a == topology.reference().get(ord(ch)) or a in topology.also_ok().get(ord(ch), ())):
        return True  # a counter an upstream master also closes (Bold: the bowl of @). Pieces must match: fused stems of ¶ don't pass
    if not strict and a[1] == b[1] and a[0] == b[0] - 1 and set(unicodedata.normalize("NFD", ch)) & BELOW:
        return True  # a cedilla, ogonek, comma or iota below may join the foot it hangs from
    return a == b


def _one(g, src, ch, W, tan):
    """One design glyph: full design, else without the letter cues, else None (caller: plain)."""
    up = remap(src.path, lambda x, y: (x - y * tan, y)) if tan else src.path
    flat = src.with_(path=up)
    # The weight welds close pieces (an accent to its capital, a comma or iota to the foot above
    # it). Before a lighter growth is tried, the pieces start further apart; if that is not
    # enough, the weld is cut open (unweld.split). Only then may a mark below join its foot.
    ps = sans.components(up)
    tu = topology.of_path(up)

    def attempts(cues, k, even=False):
        q = adv = None
        for drop in (0, 10, 20, 30, 40, 50, 75, 100, 125):
            try:
                if drop:
                    moved = Path()
                    for c in unweld.spread(ps, drop):
                        moved.addPath(c)
                    apart = src.with_(path=moved)
                    if not ch.isalnum() and g.origin != "fira":  # (Regular ™: the T moved left took the space beside it)
                        (a0, _, a1, _), (b0, _, b1, _) = bounds(up), bounds(moved)
                        apart = src.with_(path=translate(moved, a0 - b0), adv=src.adv + (b1 - b0) - (a1 - a0))
                    q, adv = _design(apart, ch, W, cues, k, even)
                else:
                    q, adv = _design(flat, ch, W, cues, k, even)
            except PathOpsError:
                q = None
            yield q, adv, True
            tq = topology.of_path(q) if q is not None and not is_empty(q) else None
            welded = bool(tq and tu) and tq[0] < tu[0]
            if drop == 0:
                first = (q, adv) if welded else None
            if not welded or len(ps) < 2:
                break  # failed some other way: moving pieces won't help
        if first:
            r = unweld.split(first[0], tu[0])
            if r is not None:
                yield r, first[1], True
            yield first[0], first[1], False

    plans = ((True, 1.0, False), (False, 1.0, False)) + tuple((False, k, False) for k in GROWTHS[1:]) \
        + tuple((False, k, True) for k in GROWTHS + (0.25,))
    # Fractions, superiors: each counter keeps NO_COUNTER of the same-weight flat glyph's and does shrink
    # (a figure crowded by the others keeps its ungrown shape: Bold ¼'s 4 stayed lighter than SemiBold's)
    same, lighter = (_hole_areas(g.path), _hole_areas(up)) if unicodedata.category(ch) == "No" else ([], [])

    def open_enough(q):
        hs = _hole_areas(q)
        return not same or not len(hs) == len(same) == len(lighter) \
            or all(NO_COUNTER * a <= h < 0.98 * b for h, a, b in zip(hs, same, lighter))

    def bars_apart(q):  # € ¥: at Bold the full wedge made one bar of the two
        return unicodedata.category(ch) != "Sc" or comicify.shut(up, q, False) < 4
    for (cues, k, even), (q, adv, strict) in ((a, b) for a in plans for b in attempts(*a)):
        if q is not None and not is_empty(q) and _sound(q, up, ch, strict) and open_enough(q) and bars_apart(q):
            if not cues or k < 1 or even:
                FELL[g.name] = f"even {k}" if even else "no cues" if k == 1 else f"growth {k}"
                FALLBACKS[FELL[g.name]] += 1
            if g.origin == "fira":  # sized about the cell's own centre line
                cx = (bounds(up)[0] + bounds(up)[2]) / 2
                q = remap(q, lambda x, y: (cx + (x - cx) * SIZE, y * SIZE))
            else:
                q, adv = scale(q, SIZE), adv * SIZE
            return g.with_(path=remap(q, lambda x, y: (x + y * tan, y)) if tan else q, adv=adv)
    return None


def _plain(g):
    """Same-weight flat glyph, sized and tracked (Fira glyphs: untouched, S4 / S7 space them)."""
    if g.origin == "fira":
        return g
    return g.with_(path=scale(translate(g.path, C.DYS_TRACK), SIZE), adv=(g.adv + 2 * C.DYS_TRACK) * SIZE if g.adv else 0)


def _dotted(i, dotless):
    """i as the dotless i plus i's own dot. Comic Neue Light draws the two stems 2.5 units apart
    in weight; the accented forms are built on the dotless one, so i follows it."""
    comps = dynamics.components(i.path)
    if len(comps) != 2:
        return i
    dot = max(comps, key=lambda c: bounds(c)[1])
    stem = min(comps, key=lambda c: bounds(c)[1])
    (a0, _, a1, _), (b0, _, b1, _) = bounds(stem), bounds(dotless.path)
    out = Path()
    out.addPath(dotless.path)
    out.addPath(translate(dot, (b0 + b1 - a0 - a1) / 2))
    return i.with_(path=out, adv=dotless.adv)


def _wedge_dotted(res, own, tan):
    """i.loclTRK, the i alternates and į (with their alternates) are composed from a dotless i and
    the dot accent, so their dot came out round: give them i's wedge dot (ogonek kept), set over
    where the round dot was, at i's height."""
    i = res.get("i")
    if i is None or len(sans.components(i.path)) != 2:
        return res
    up = (lambda p: remap(p, lambda x, y: (x - y * tan, y))) if tan else (lambda p: p)
    dot = max(sans.components(i.path), key=lambda c: bounds(c)[1])
    db = bounds(up(dot))
    for n, g in own.items():
        if g.origin != "built" or _char(own, g) not in DOTTED or "dotaccent" not in [c for c, _, _ in g.components]:
            continue
        parts = sans.components(res[n].path)
        old = max(parts, key=lambda c: bounds(c)[1])
        ob = bounds(up(old))
        if len(parts) < 2 or ob[1] < XH * SIZE:  # no dot over the x-height: leave it
            continue
        p = Path()
        for c in parts:
            p.addPath(translate(dot, (ob[0] + ob[2] - db[0] - db[2]) / 2) if c is old else c)
        res[n] = res[n].with_(path=p)
    return res


def dyslexify(base_of, weight, italic, mono=False):
    if not callable(base_of):  # older callers pass a GlyphSet: the stage needs the flat bases
        from . import family
        base_of = lambda w: family._base(w, italic, False, flat=True)  # noqa: E731
    own, W = base_of(weight), _W(weight)
    W.mono = mono
    lite = base_of(W.src)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    out = GlyphSet(own).copy_meta(own)
    plain = []
    for n, g in own.items():
        if is_empty(g.path) and g.origin == "neue" and set(g.unicodes) & {0x20, 0xA0}:
            out[n] = g.with_(adv=(g.adv + 2 * C.DYS_TRACK + C.DYS_WORD) * SIZE)
            continue
        kind = _kind(own, g)
        if kind == "keep":
            continue
        src = lite.get(n)
        if n == "i" and "dotlessi" in lite and src is not None:
            src = _dotted(src, lite["dotlessi"])
        new = _one(g, src, _char(own, g), W, tan) if kind == "design" and src is not None else None
        if new is None:
            if kind == "design":
                FELL[n] = "plain"
                FALLBACKS["plain"] += 1
                plain.append(n)
            new = _plain(g)
        out[n] = new
    # a two-letter glyph that fell back (Ĳ: any weight closes the pocket between I and J) is set
    # from its designed letters instead of staying light
    by = out.by_unicode()
    for n in plain:
        ch = _char(own, own[n]) or ""
        parts = [by.get(ord(c)) for c in unicodedata.normalize("NFKD", ch)]
        if own[n].origin == "neue" and len(parts) > 1 and all(parts) and all(c.isalpha() for c in unicodedata.normalize("NFKD", ch)):
            p, x = Path(), 0.0
            for m in parts:
                p.addPath(translate(out[m].path, x))
                x += out[m].adv
            out[n] = own[n].with_(path=p, adv=x)
            FELL[n] = "letters"
            FALLBACKS["plain"] -= 1
    res = compose.recompose(out)
    # A composite whose cedilla / ogonek no longer reaches the redrawn letter (the foot was
    # sliced flat): draw the whole flat composite instead, as for Neue's own accented letters.
    for n, g in own.items():
        ch = _char(own, g)
        if g.origin != "built" or not ch or n not in lite or not set(unicodedata.normalize("NFD", ch)) & BELOW:
            continue
        a, b = topology.of_path(res[n].path), topology.of_path(g.path)
        if a and b and a[0] > b[0]:
            new = _one(g, lite[n], ch, W, tan)
            if new is not None:
                res[n] = new.with_(origin="built")
    res = _wedge_dotted(res, own, tan)
    # one advance for the tabular figures: their advances come from bounds of curves, which left them up to 0.05 apart in
    # the italics (SemiBold Italic 752.49 / 752.50), and rounding then split them 752 / 753 on the masters
    tf = [n for n in (f"{d}.tf" for d in ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")) if n in res]
    if tf:
        a = max(res[n].adv for n in tf)
        for n in tf:
            res[n] = res[n].with_(adv=a)
    return res


# ---------- self-check renders ----------

LINES = ("bdpq nu mw", "Il1 0O ij", "The quick brown fox jumps over the lazy dog.",
         "Was it a bad pub quiz? No: dab, bad, pad, qat.", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz",
         "0123456789 !\"#$%&'()*+,-./:;<=>?@[\\]^_{|}~", "Широкая южная ёлка", "Ψυχή Ωμέγα λόγος",
         "áčďéěíľńöřšťúůýž ĞİşÆæØøßđł")


def render(gs, path, lines=LINES, px=150):
    """Rows of text as one SVG file per call (path: .svg), TOP/BOTTOM generous for the long extenders."""
    from .proof import _d
    cm = gs.by_unicode()
    top, bottom, rows, width = 1100, 400, [], 1.0
    for i, t in enumerate(lines):
        x, parts = 0.0, []
        for ch in t:
            n = cm.get(ord(ch))
            if n is None:
                continue
            if not is_empty(gs[n].path):
                parts.append(f'<path transform="translate({x:.1f},{i * (top + bottom) + top}) scale(1,-1)" d="{_d(gs[n].path)}"/>')
            x += gs[n].adv
        rows.append("".join(parts))
        width = max(width, x)
    h = len(lines) * (top + bottom)
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {h}" '
                    f'width="{width * px / 1000:.0f}" height="{h * px / 1000:.0f}">{"".join(rows)}</svg>')
    return path


if __name__ == "__main__":
    import sys
    import time
    from pathlib import Path as FsPath

    from . import family

    args = [a for a in sys.argv[1:] if a != "italic"]
    fam, weight = (args + ["Dyslexic", "Regular"][len(args):])[:2]
    it = "italic" in sys.argv
    t0 = time.time()
    gs = family.build(fam, weight, it)
    out = C.ROOT / ".clanker" / "artifacts" / "proofs" / "s9"
    out.mkdir(parents=True, exist_ok=True)
    f = render(gs, FsPath(out / f"{fam}-{weight}{'-Italic' if it else ''}.svg"))
    d = topology.defects(gs)
    from . import dyslexic as D  # run as __main__, this module is a second copy: the counters live in the imported one
    print(f, f"{time.time() - t0:.0f}s", dict(D.FALLBACKS), {k: len(v) for k, v in d.items()})
    print("fell back:", D.FELL, "banded:", dict(D.BANDED))
    db = topology.defects(family._base(weight, it, False, True))
    print("defects the flat base does not have:", {k: sorted(set(v) - set(db[k]))[:40] for k, v in d.items() if k != "merged"})
    cm = gs.by_unicode()
    latin = [cm[ord(c)] for c in LINES[4] + LINES[5] + "0123456789"]
    print("latin outside the line metrics:", {n: [round(v) for v in gs[n].bounds] for n in latin
                                              if gs[n].bounds[1] < C.DESCENT or gs[n].bounds[3] > C.ASCENT})
    if C.FAMILIES[fam]["mono"]:
        print("advances not 600:", [n for n, g in gs.items() if g.adv != (0 if g.mark else C.MONO_ADV)][:10])
