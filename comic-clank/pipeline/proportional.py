"""S4 proportional: natural widths for non-mono families. OWNER: S4 worker.

Contract:
  proportionalize(gs, family) -> GlyphSet   (new set; input untouched)
    Fira-derived glyphs get proportional spacing; mono-squeezed glyphs widened;
    ligatures sized to their proportional components. Cell glyphs (box drawing,
    blocks, braille, powerline, legacy computing, Fira progress cells) keep 600.
    Tall-bracket and integral pieces are spaced per bracket (BRACKETS), so they still stack.
  add_homoglyph_kerning(gs) -> GlyphSet     (run AFTER features_for: Neue kern groups
    and pairs extended to the Greek/Cyrillic homoglyphs, which share Latin outlines)
    It also adds clearance_kerning: positive pairs where two letters crowd (г + у), and sets
    ĳ Ĳ from the finished letters (pair_letters).

Rules (notes: .clanker/robonotes/comic-clank/s4-proportional.md):
  - Spacing: per side, sb = B + K * mean(min(depth(y), c)) over N scanlines of a band
    (lowercase 0..x-height, caps/figures 0..cap, symbols their own ink range); depth =
    distance of the side profile from its extreme. B, K, c are least-squares fitted per
    case on this GlyphSet's own Latin (A-Z a-z 0-9), so Sans/Serif share the fit and
    Dyslexic inherits its Latin's 30*s tracking automatically.
  - Widening: WIDE letters (Ш Ж Ю Љ ... and their WITH-variants) are scaled to a
    target body width (multiple of H or n) with stem-preserving horizontal scaling.
  - Homoglyphs copy the Latin glyph (outline + advance).
  - Composites whose base is a respaced Fira glyph inherit the base's transform.
  - Recomposed ("built") letters move and grow as this stage moved their base (Ὠ follows the
    respaced Ω, ᾨ follows Ὠ); marks sticking out of the base's body (Greek breathings, ldot)
    get the base's sidebearing on that side. The base's own offset inside the composite
    (compose shifts it right for a mark overhanging on the left) is not a mark: it had been
    counted as one on the right (Ἒ rsb 322). Built symbols still in Fira's 600 cell (control
    pictures) or overflowing their box are autospaced.
  - Bracket pieces (BRACKETS: ⎛⎜⎝ ⎞⎟⎠ ⎡⎢⎣ ⎤⎥⎦, both braces with ⎪, ⌠⎮⌡) stack on successive
    lines: each is measured as a symbol (upright: S5 keeps them so), and its group takes one
    shift and one advance, the least that gives every member its own sidebearings.
  - No other Fira glyph keeps the cell: an outline that happens to reach both cell edges
    (␥'s hatching, the Dyslexic Ю, the Slab Ф) is a letter or symbol like any other.
  - calt glyphs (S6 contract): adv = adv(source); X.spacer empty; a_b_c.liga artwork
    mapped piecewise-linearly from Fira's 600 cells onto the proportional cells
    (-(adv a + adv b) .. adv c); .seq pieces from [0, 600] to [0, adv]. Small pieces
    (dots, bars, whole components that fit their new cell) move without scaling;
    others are scaled with stem compensation. Tile edges stay flush.
  - Round 3 (new base): H relatives (Ħ Ң Ҥ Ӈ Ӊ) take the Latin H's stem-to-stem width;
    ι is the Latin dotless i; accented forms of copied bases (Ќ ί ΐ) = Latin base + own
    marks; letter ligatures (www, ss10 fi fl) are the plain letters; Fira's oversize
    ligature dots shrink to the period's size. Every skia op runs guarded (see GUARD_FAILS).
  - Whole font (2026-11-28): the calt forms i j l take after f F I T (i.salt_low ...) are the plain
    letters. Fira's letter ligatures ĳ Ĳ are the plain letters side by side here, and the family's
    finished letters (serifs, slabs), kerned as the pair, at the end (pair_letters, called by
    add_homoglyph_kerning); their sides kern as their first and last letter.
"""
import math
import unicodedata as ud
from collections import Counter
from functools import lru_cache

from fontTools.pens.basePen import BasePen
from pathops import PathOpsError

from . import comicify, compose, config as C, features, glyphs, topology
from .geom import Path, bounds, clean, embolden, intersect, is_empty, rect, remap, thin, translate, union
from .glyphs import GlyphSet
from .sans import ink

CELL = C.MONO_ADV
N = 24  # scanlines per side profile
CLEAR = 0.175  # x stem: least sidebearing left to in-band ink that overhangs the body
FIT_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
SYM_CHARS = "+=<>*#&?!$()[]{}/\\|~"

# Body-band ink width as a multiple of H (caps) / n (lowercase) ink width. A "WITH ..." variant
# (Җ, Ӂ ...) takes its base letter's value.
WIDE = {
    "Ш": 1.30, "Щ": 1.30, "Ж": 1.45, "Ю": 1.25, "Ы": 1.15, "Љ": 1.45, "Њ": 1.40, "Ѭ": 1.70, "Ѫ": 1.35,
    "Ѩ": 1.45, "Ԫ": 1.45, "Ѿ": 1.45,
    "ш": 1.65, "щ": 1.65, "ж": 1.80, "ю": 1.50, "ы": 1.40, "љ": 1.55, "њ": 1.50, "ѭ": 1.95, "ѫ": 1.55,
    "ѩ": 1.70, "ԫ": 1.70, "ѿ": 1.70, "м": 1.20,
}
HOMOGLYPHS = dict(zip(
    "АВЕКМНОРСТХаеорсухЅІЈѕіјҮΑΒΕΖΗΙΚΜΝΟΡΤΥΧοι",   # ι: Fira's is a 487-wide mono form with flags
    "ABEKMHOPCTXaeopcyxSIJsijYABEZHIKMNOPTYXoı"))
H_RELATIVES = {"Hbar", "uni04A2", "uni04A4", "uni04C7", "uni04C9"}  # own-outline H shapes: Ħ Ң Ҥ Ӈ Ӊ
# Letters pipeline/drawn adds are in no Comic Neue kern group: they kern as their base letter, its own
# pairs included (Te -80 where the T/o groups say -95). Ƒ only as the left glyph of a pair: its hook
# reaches under the letter before it.
KERN_AS = dict(zip("‐‑ẽẼǹǸɵȮḿḾȯƟ", "--eEnNoOmMoO"))
KERN1_AS = {"Ƒ": "F"}
SPACES = {  # Fira's 600 spaces -> proportional (em fractions; figure/punctuation spaces by glyph)
    0x2000: 500, 0x2001: 1000, 0x2002: 500, 0x2003: 1000, 0x2004: 333, 0x2005: 250, 0x2006: 167,
    0x2009: 200, 0x200A: 100, 0x202F: 200, 0x205F: 222, 0x3000: 1000, 0x2007: "zero", 0x2008: "period",
}
# Pieces that stack into one tall bracket (U+239B-23AD, U+2320-2321, U+23AE if drawn). Both braces
# share the extension ⎪, so they are one group.
BRACKETS = ("⎛⎜⎝", "⎞⎟⎠", "⎡⎢⎣", "⎤⎥⎦", "⎧⎨⎩⎪⎫⎬⎭", "⌠⎮⌡")
BRACKET_U = {ord(c) for grp in BRACKETS for c in grp}


# ---------- scanline profiles ----------

class _Flat(BasePen):
    """Polyline edges of a path (curves sampled)."""

    def __init__(self):
        super().__init__(None)
        self.e, self.p, self.s = [], None, None

    def _moveTo(self, p): self.p = self.s = p
    def _lineTo(self, p): self.e.append((*self.p, *p)); self.p = p

    def _curveToOne(self, a, b, c):
        p0 = self.p
        for i in range(1, 9):
            t = i / 8
            self._lineTo(tuple((1 - t) ** 3 * p0[k] + 3 * (1 - t) ** 2 * t * a[k] + 3 * (1 - t) * t * t * b[k] + t ** 3 * c[k]
                               for k in (0, 1)))

    def _qCurveToOne(self, a, b):
        p0 = self.p
        for i in range(1, 7):
            t = i / 6
            self._lineTo(tuple((1 - t) ** 2 * p0[k] + 2 * (1 - t) * t * a[k] + t * t * b[k] for k in (0, 1)))

    def _closePath(self):
        if self.p != self.s:
            self._lineTo(self.s)
    _endPath = _closePath


def runs(path, ys):
    """Per y: sorted ink runs [(x0, x1)] (even-odd), [] when no ink."""
    f = _Flat()
    path.draw(f)
    out = []
    for y in ys:
        xs = sorted(x0 + (y - y0) * (x1 - x0) / (y1 - y0) for x0, y0, x1, y1 in f.e if y0 <= y < y1 or y1 <= y < y0)
        out.append([(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)])
    return out


def profile(path, y0, y1):
    """Left/right ink extremes per scanline (None = no ink) over [y0, y1]."""
    r = runs(path, [y0 + (y1 - y0) * (i + 0.5) / N for i in range(N)])
    return [rr[0][0] if rr else None for rr in r], [rr[-1][1] if rr else None for rr in r]


def _feat(xs, extreme, sign, c):
    return sum(c if x is None else min(sign * (x - extreme), c) for x in xs) / len(xs)


# ---------- spacing model ----------

def _case(gs, g):
    us = g.unicodes or (gs[g.name.split(".")[0]].unicodes if g.name.split(".")[0] in gs else [])
    cat = ud.category(chr(us[0])) if us else "So"
    return "Ll" if cat == "Ll" else "Lu" if cat in ("Lu", "Lt", "Lo", "Nd") else "S"


class Spacing:
    def __init__(self, gs, tan=0.0):
        self.tan = tan
        self.xh = gs["x"].bounds[3]
        self.cap = gs["H"].bounds[3]
        self.oy = C.XH / 2  # slant origin = S5 italic.OY: unslanted Fira cells sit back on the 600 grid
        lp = self.up(gs["l"].path)
        self.stem = max(b - a for a, b in runs(lp, [0.65 * self.xh])[0])
        # How far the base look's cone foot / flared top stick out past the mid-height stem edge
        # (left side of `l`; the Dyslexic l has a foot on its right).
        lb = bounds(lp)
        self.over = 2 + runs(lp, [0.65 * self.xh])[0][0][0] - min(
            r[0][0] for r in runs(lp, [lb[1] + (lb[3] - lb[1]) * (i + 0.5) / 40 for i in range(40)]) if r)
        cm = gs.by_unicode()
        sides = {"Lu": [], "Ll": [], "S": []}
        for ch in FIT_CHARS + SYM_CHARS:
            n = cm.get(ord(ch))
            if not n:
                continue
            g = gs[n]
            k = "S" if ch in SYM_CHARS else _case(gs, g)
            p = self.up(g.path)
            L, R, lx, rx = self.measure(p, k)
            if lx is None:
                continue
            sides[k] += [(L, lx, 1, lx), (R, rx, -1, g.adv - rx)]
        # Letters: one fit per side (near-symmetric on the Sans Latin; the Dyslexic feet are not).
        self.params = {(k, sgn): self._fit([r for r in v if r[2] == sgn]) for k, v in sides.items() if k != "S" for sgn in (1, -1)}
        _, K, c = self._fit(sides["Lu"])  # symbols: pooled Lu shape response, own base
        res = sorted(sb - K * _feat(xs, e, s, c) for xs, e, s, sb in sides["S"])
        self.params[("S", 1)] = self.params[("S", -1)] = (res[len(res) // 2] if res else 80.0, K, c)

    @staticmethod
    def _fit(rows):
        best = None
        for c in range(80, 310, 10):  # small clips overfit the flare tips
            X = [_feat(xs, e, s, c) for xs, e, s, _ in rows]
            Y = [sb for *_, sb in rows]
            mx, my = sum(X) / len(X), sum(Y) / len(Y)
            K = sum((a - mx) * (b - my) for a, b in zip(X, Y)) / (sum((a - mx) ** 2 for a in X) or 1)
            B = my - K * mx
            err = sum(abs(B + K * a - b) for a, b in zip(X, Y)) / len(X)
            if best is None or err < best[0]:
                best = (err, B, K, c)
        return best[1:]

    def up(self, p):
        return remap(p, lambda x, y: (x - (y - self.oy) * self.tan, y)) if self.tan else p

    def down(self, p):
        return remap(p, lambda x, y: (x + (y - self.oy) * self.tan, y)) if self.tan else p

    def band(self, p, case):
        if case == "Ll":
            return 0.0, self.xh
        if case == "Lu":
            return 0.0, self.cap
        b = bounds(p)
        return b[1], b[3]

    def measure(self, p, case):
        """(L, R, lx, rx) profiles + extremes in the case band; symbols' band = ink range.
        Glyphs that barely touch their band (superiors, numerators) use their ink range.
        Letters are measured on their body (see body)."""
        if is_empty(p):
            return None, None, None, None
        y0, y1 = self.band(p, case)
        if y1 - y0 < 4:
            b = bounds(p)
            y0, y1 = b[1], b[3] + 0.01
        L, R = profile(p, y0, y1)
        if sum(x is not None for x in L) < 0.6 * N and case != "S":
            b = bounds(p)
            L, R = profile(p, b[1], b[3])
        elif case != "S":
            L, R = self.body(p, L, R, case)
        xs = [x for x in L if x is not None]
        if not xs:
            return L, R, None, None
        return L, R, min(xs), max(x for x in R if x is not None)

    def body(self, p, L, R, case):
        """Profiles as the Latin core spaces them: sidebearings belong to the mid-height body, and
        cone feet and flared tops overhang into them. Ink sticking out past the mid-zone extreme
        (between the cone's top and the flare's start) by up to `over` does not count; a real
        feature (г's arm, L's foot) counts with `over` taken off."""
        top = self.xh if case == "Ll" else self.cap
        y0, y1 = C.BASE["cone_top"] * self.xh, max(top - 0.30 * self.xh, C.BASE["cone_top"] * self.xh + 30)
        mid = [r for r in runs(p, [y0 + (y1 - y0) * (i + 0.5) / 4 for i in range(4)]) if r]
        if not mid:
            return L, R
        lm, rm = min(r[0][0] for r in mid), max(r[-1][1] for r in mid)
        return ([x if x is None or x >= lm else lm - max(0.0, lm - x - self.over) for x in L],
                [x if x is None or x <= rm else rm + max(0.0, x - rm - self.over) for x in R])

    def sbs(self, p, case):
        """(lsb, rsb, lx, rx) for an upright (unslanted) path."""
        L, R, lx, rx = self.measure(p, case)
        if lx is None:
            return None
        k = "S" if case == "S" or sum(x is not None for x in L) < 0.6 * N else case
        (B, K, c), (B2, K2, c2) = self.params[(k, 1)], self.params[(k, -1)]
        lsb, rsb = B + K * _feat(L, lx, 1, c), B2 + K2 * _feat(R, rx, -1, c2)
        if k != "S":  # overhangs (feet, flares, arms) keep CLEAR inside the advance: any two such
            rl, rr = profile(p, *self.band(p, case))  # glyphs then stay 2*CLEAR apart at every height
            floor = CLEAR * self.stem
            lsb = max(lsb, floor + lx - min((x for x in rl if x is not None), default=lx))
            rsb = max(rsb, floor + max((x for x in rr if x is not None), default=rx) - rx)
        return lsb, rsb, lx, rx


# ---------- stem-preserving horizontal scaling ----------

# skia boolean ops sometimes raise or drop/mis-wind contours (Sans Bold: a `.seq` piece raised
# in the dilation unions). Every op below runs guarded: check the result, retry on a tiny
# shift of the input, else keep the un-processed input and count it here.
GUARD_RETRIES = Counter()  # step -> results fixed by the retry
GUARD_FAILS = Counter()    # step -> inputs kept as they were


def _shrunk(q, p, a0):
    """q was eroded from p: still most of the ink, no mis-wound contour, inside p's box."""
    a = ink(q)
    if not 0.35 * a0 <= a <= 1.001 * a0 or abs(q.area) > 1.01 * a:
        return False
    (p0, p1, p2, p3), (q0, q1, q2, q3) = bounds(p), bounds(q)
    if not (q0 >= p0 - 1.5 and q1 >= p1 - 1.5 and q2 <= p2 + 1.5 and q3 <= p3 + 1.5):
        return False
    # no stroke may vanish or wither: the erosion ate one end of a thin diagonal of Light Ѭ and
    # left a wedge. Scanline by scanline, the same strokes, each at least 0.4 as wide as before.
    ys = [p1 + (p3 - p1) * (i + 0.5) / 40 for i in range(40)]
    bad = sum(len(a) != len(b) or any(d - c < 0.4 * (f - e) for (c, d), (e, f) in zip(a, b))
              for a, b in zip(runs(q, ys), runs(p, ys)))
    return bad <= 2


def _dilated(d):
    """Soundness of a horizontal dilation by d: no lost ink, no mis-wound contour, box grown by
    at most d sideways and not at all vertically. (sans._sound's cover test is not used: skia's
    intersect of the near-identical before/after shapes came back 28% short on a sound `~`.)"""
    def sound(q, p, a0):
        a = ink(q)
        if a < 0.99 * a0 or abs(q.area) > 1.01 * a:
            return False
        (p0, p1, p2, p3), (q0, q1, q2, q3) = bounds(p), bounds(q)
        if not (p0 - d - 1.5 <= q0 <= p0 + 1.5 and p2 - 1.5 <= q2 <= p2 + d + 1.5 and abs(q1 - p1) <= 1.5 and abs(q3 - p3) <= 1.5):
            return False
        # no more ink on a scanline than d at either end of its strokes (a union of the copies filled the notch under `#[` at SemiBold)
        ys = [p1 + (p3 - p1) * (i + 0.5) / 40 for i in range(40)]
        length = lambda r: sum(b - a for a, b in r)  # noqa: E731
        return sum(length(b) > length(a) + 2 * d * len(a) + 6 for a, b in zip(runs(p, ys), runs(q, ys))) <= 1
    return sound


def guarded(steps, p, tag, sound):
    """First sound result of step(p) over `steps` (the same job phrased differently for skia),
    each also retried on a slightly shifted input; else p, counted in GUARD_FAILS."""
    a0 = ink(p)
    for i, step in enumerate(steps):
        for dx, dy in ((0.0, 0.0), (0.013, 0.007)):
            try:
                q = step(translate(p, dx, dy) if dx else p)
                q = translate(q, -dx, -dy) if dx else q
                if sound(q, p, a0):
                    if i or dx:
                        GUARD_RETRIES[tag] += 1
                    return q
            except PathOpsError:
                pass
    GUARD_FAILS[tag] += 1
    return p


def _clean(p):
    try:
        return clean(p)
    except PathOpsError:
        GUARD_FAILS["clean"] += 1
        return p


def _hshift_union(p, d, order=1):
    """Horizontal dilation by d per side: union of copies spread over [-d, d]."""
    n = max(2, math.ceil(2 * d / 4)) + 1
    acc = translate(p, -d * order)
    for i in range(1, n):
        acc = union(acc, translate(p, order * (-d + 2 * d * i / (n - 1))))
    return acc


def hcompensate(p, a, stem):
    """After an x-scale by a, restore vertical-stem thickness (erode/dilate horizontally)."""
    d = abs(1 - a) * stem / 2
    if d < 1 or is_empty(p):
        return p
    if a > 1:  # exact for runs separated by gaps > d
        return guarded([lambda q: intersect(intersect(translate(q, -d), q), translate(q, d)),
                        lambda q: intersect(q, intersect(translate(q, -d), translate(q, d)))], p, "erode", _shrunk)
    return guarded([lambda q: _hshift_union(q, d), lambda q: _hshift_union(q, d, -1)], p, "dilate", _dilated(d))


SLIVER = 0.2        # x stem: an opening this wide finds strokes thinned to slivers (inspect_glyphs.py's spike)
SLIVER_GAIN = 0.01  # share of the ink the Dyslexic widening may turn into slivers


def _slivers(p, stem):
    """Share of p's ink an opening by SLIVER * stem removes, read twice (the second a hair off and a little
    wider: skia's offsets now and then return rubbish) and the smaller kept; None if skia fails both."""
    out = []
    for k, d in ((1.0, 0.0), (1.06, 0.013)):
        try:
            q = clean(translate(p, d, d / 2) if d else p)
            a, r = abs(q.area), SLIVER * k * stem
            out.append(1 - abs(embolden(thin(q, r), r).area) / a if a else 0.0)
        except PathOpsError:
            pass
    return min(out) if out else None


def dys_thin(r, f, stem, sliver_stem, want):
    """The Dyslexic widening after its plain x-scale r (by f): thinned all round by k * (f - 1) * stem, k = 0.3,
    else 0.15 where 0.3 breaks the pieces and holes (`want`), else r. All round thins the bars and marks too:
    a k that leaves them slivers (Bold ы ӹ њ: the bowl's top; ӂ: the breve) steps down to 0.25, 0.2, 0.15,
    then to r. Those in-between steps are tried only after slivers, so the topology rule is as it was."""
    plain, slivered = None, False
    for k in (0.3, 0.25, 0.2, 0.15):
        if k not in (0.3, 0.15) and not slivered:
            continue
        try:
            t = thin(r, k * (f - 1) * stem)
        except PathOpsError:
            continue
        if topology.of_path(t) != want:
            continue
        s = _slivers(t, sliver_stem)
        if s is not None and s > SLIVER_GAIN:
            plain = _slivers(r, sliver_stem) if plain is None else plain
            if plain is not None and s > plain + SLIVER_GAIN:
                slivered = True
                continue
        return t
    # every even step broke the pieces: the x-scale made the uprights heavier and the bars not, and thinned all
    # round a bar snaps (Dyslexic Bold ю, its stem and bowl: 1.5 x SemiBold's ink, left as it was). Thinned
    # `up` times less up and down than sideways.
    for k in () if slivered else (0.3, 0.25, 0.2, 0.15):
        for up in (2.0, 3.0, 4.0):
            try:
                t = remap(thin(remap(r, lambda x, y: (x, y * up)), k * (f - 1) * stem), lambda x, y: (x, y / up))
            except PathOpsError:
                continue
            s = _slivers(t, sliver_stem)
            if topology.of_path(t) == want and s is not None and s <= SLIVER_GAIN + max(_slivers(r, sliver_stem) or 0.0, 0.0):
                return t
    return r


def hscale(p, f, stem, ox=0.0):
    if abs(f - 1) < 1e-3:
        return p
    return hcompensate(remap(p, lambda x, y: (ox + (x - ox) * f, y)), f, stem)


H_Y = 0.3 * C.CAP  # below the crossbar: two stem runs


def h_fit(p, width):
    """Give an (unslanted) H-shaped glyph the Latin H's width between its outer stem edges at
    H_Y: the stems move rigidly and only the bar between them stretches or shrinks
    (as sans.narrow_h does for the Latin H). Parts right of the second stem (Ҥ's arm) ride along."""
    r = runs(p, [H_Y])[0]
    if len(r) < 2:
        return p
    (a0, a1), (b0, b1) = r[0], r[1]
    cut = (b1 - a0) - width
    if abs(cut) < 1 or cut >= (b0 - a1) - 20:
        return p
    f = (b0 - a1 - cut) / (b0 - a1)
    return remap(p, lambda x, y: (x if x <= a1 else x - cut if x >= b0 else a1 + (x - a1) * f, y))


# ---------- pieces (outer contour + its holes) ----------

def pieces(p):
    cs = [c for c in p.contours]
    if not cs:
        return []
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    outers = [c for c in cs if c.clockwise == cw]
    groups = {id(o): [o] for o in outers}

    def inside(h, o):
        a, b = h.bounds, o.bounds
        return a[0] >= b[0] - 1 and a[1] >= b[1] - 1 and a[2] <= b[2] + 1 and a[3] <= b[3] + 1

    for h in cs:
        if h.clockwise != cw:
            hosts = [o for o in outers if inside(h, o)]
            host = min(hosts, key=lambda o: abs(o.area)) if hosts else max(outers, key=lambda o: abs(o.area))
            groups[id(host)].append(h)
    out = []
    for grp in groups.values():
        q = Path()
        pen = q.getPen()
        for c in grp:
            c.draw(pen)
        out.append(q)
    return out


def clusters(ps, gap):
    """Merge pieces whose boxes come within `gap` (a glyph broken into fragments, e.g. Light ≠)."""
    groups = [[q, bounds(q)] for q in ps]
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b = groups[i][1], groups[j][1]
                if a[0] - gap < b[2] and b[0] - gap < a[2] and a[1] - gap < b[3] and b[1] - gap < a[3]:
                    q = Path()
                    pen = q.getPen()
                    groups[i][0].draw(pen)
                    groups[j][0].draw(pen)
                    groups[i] = [q, (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))]
                    del groups[j]
                    merged = True
                    break
            if merged:
                break
    return [q for q, _ in groups]


PART_GAP = 45  # units: pieces of a ligature that Fira draws (at wght 400) closer than this are one drawing


@lru_cache(maxsize=None)
def reference_parts():
    """calt glyph -> the boxes of its parts in Fira's own drawing at wght 400, pieces closer than PART_GAP as one. Not cv30:
    its bars cross each other at wghts of their own."""
    return {n: [bounds(q) for q in clusters(pieces(g.path), PART_GAP)]
            for n, g in glyphs.fira(400.0).items() if not g.unicodes and ".cv30" not in n and not is_empty(g.path)}


def by_part(ps, parts):
    """Pieces ps joined as the reference's parts (reference_parts) they belong to: the part whose box, laid over ps box to
    box, is nearest to the piece's middle. Read off each weight's own gaps, `>>` was two pieces at Light, each moved whole,
    and from Regular on one drawing, stretched to the new cells (`***` `<*>` `#=` `%%` likewise)."""
    bs = [bounds(q) for q in ps]
    x0, y0, x1, y1 = (f(b[i] for b in bs) for i, f in enumerate((min, min, max, max)))
    u0, v0, u1, v1 = (f(b[i] for b in parts) for i, f in enumerate((min, min, max, max)))
    out = {}
    for q, b in zip(ps, bs):
        x = u0 + ((b[0] + b[2]) / 2 - x0) * (u1 - u0) / max(x1 - x0, 1.0)
        y = v0 + ((b[1] + b[3]) / 2 - y0) * (v1 - v0) / max(y1 - y0, 1.0)
        k = min(range(len(parts)), key=lambda i: (math.hypot(max(parts[i][0] - x, 0, x - parts[i][2]), max(parts[i][1] - y, 0, y - parts[i][3])),
                                                  math.hypot(x - (parts[i][0] + parts[i][2]) / 2, y - (parts[i][1] + parts[i][3]) / 2)))
        out.setdefault(k, Path()).addPath(q)
    return list(out.values())


def _pwl(old, new):
    def f(x):
        i = 0 if x < old[0] else len(old) - 2 if x >= old[-1] else max(j for j in range(len(old) - 1) if old[j] <= x)
        return new[i] + (x - old[i]) * (new[i + 1] - new[i]) / (old[i + 1] - old[i])
    return f


PULL = 0.25  # share of Fira's mono pull-together kept for pieces that move as a whole


def _map_cells(p, old, new, stem, plain=None, overhang=False, joins=None, parts=None):
    """Map artwork drawn on `old` cell boundaries onto `new` boundaries (x only).
    plain: per new cell, the plain character's ink span (x0, x1); Fira's cell centre maps to its
    centre. None = cell boxes. Pieces that fit one cell move as a whole: centred on the plain
    character, keeping PULL of Fira's offset; a piece Fira centred on a cell joint stays on the
    joint. Wider pieces are remapped and stem-compensated. Moved pieces are nudged off collisions.
    overhang: a piece that sticks out of its one cell (at.ss05 at Medium: past 640) is that cell's all
    the same and moves as a whole, instead of being stretched to the new cell.
    joins: the (side, x) where Fira's own drawing joins the next cell; ink that only happens to end on a
    cell line at one weight (Medium's at.ss05) is no join, and drawn on to the new cell it left a spur.
    None: every tile edge found is taken for a join.
    parts: the boxes of the reference's parts (by_part); None: pieces closer than 0.3 stem are one."""
    if is_empty(p):
        return p
    plain = plain or list(zip(new, new[1:]))
    mids = [(a + b) / 2 for a, b in plain]
    oldk = sorted(old + [(a + b) / 2 for a, b in zip(old, old[1:])])
    newk = [v for pair in zip(new, mids) for v in pair] + [new[-1]]
    f = _pwl(oldk, newk)
    edges = [(s, v) for s, v in comicify.tile_edges(p, 0.5 * stem) if s in "lr"
             and (joins is None or any(s == a and abs(v - b) < 1 for a, b in joins))]
    if edges:
        p = comicify._extrude(p, edges)
    placed, moved = [], []
    for q in sorted(by_part(pieces(p), parts) if parts else clusters(pieces(p), 0.3 * stem), key=lambda q: bounds(q)[0]):
        x0, _, x1, _ = bounds(q)
        cx = (x0 + x1) / 2
        j = min(range(len(old) - 1), key=lambda j: abs((old[j] + old[j + 1]) / 2 - cx))
        # one cell (at.ss05, the .seq pieces): the piece is that cell's whatever it overhangs (Medium's @
        # reached past 640, was stretched to the @'s width instead of moved whole: ink 343k against 296k)
        in_old = overhang or (x0 >= old[j] - 40 and x1 <= old[j + 1] + 40)
        pw = plain[j][1] - plain[j][0]
        # Fira's ligature dots are bigger than our period. 3 stems held them at Regular and up only: Light's
        # (180-200 wide, its stem 53) kept Fira's size, so `..=` and colon.uc lost ink Light -> Regular.
        # A round, full piece (no star: the cv16 asterisks) up to twice the plain character's width is a dot too.
        w, h = x1 - x0, bounds(q)[3] - bounds(q)[1]
        round_ = w < 2 * pw and 0.6 * w < h < 1.4 * w and abs(q.area) > 0.7 * w * h
        dot = in_old and 1.15 * pw < w and (w < 3 * stem or round_)
        in_cell = in_old and (dot or x1 - x0 <= new[j + 1] - new[j] + 20)
        if x1 - x0 <= CELL / 2 and any(abs(cx - b) < 0.15 * CELL for b in old[1:-1]):
            moved.append((j, translate(q, f(cx) - cx)))  # Fira centred it on a cell joint (`!` hugging `<`)
        elif x1 - x0 <= 1.6 * stem or in_cell:
            oc = (old[j] + old[j + 1]) / 2
            slope = (new[j + 1] - new[j]) / (old[j + 1] - old[j])
            if dot:
                k, y0 = pw / (x1 - x0), bounds(q)[1]
                oy = y0 if y0 < 20 else (y0 + bounds(q)[3]) / 2  # sits on the baseline: stays there
                q = remap(q, lambda x, y: (cx + (x - cx) * k, oy + (y - oy) * k))
                slope = 0.0  # ...and sit exactly where the plain periods do (pulled together they touch in Bold)
            moved.append((j, translate(q, mids[j] + (cx - oc) * slope * PULL - cx)))
        else:
            a = (f(x1) - f(x0)) / (x1 - x0)
            r = remap(q, lambda x, y: (f(x), y))
            # a stem compensation that changes the remapped piece's pieces and holes (Slab italic `]#`: the
            # dilation bridged the bracket, set close to the #, to the #) or that hcompensate refuses (a stroke
            # would wither: Dyslexic Bold `~@` kept all the ink its wide cells gave it, 1.6 x SemiBold's) is
            # made smaller step by step, then left off, unless that takes a quarter of the ink (bars of `||=`
            # cv30: thin again, and only half apart at Medium)
            want, full = topology.of_path(r), hcompensate(r, a, stem)
            comp = full
            if want is not None and (full is r or topology.of_path(full) != want):
                for k in (0.9, 0.75, 0.6, 0.5, 0.35, 0.25, 0.0):
                    c = hcompensate(r, a, k * stem) if k else r
                    if (c is not r or not k) and topology.of_path(c) == want and abs(c.area) >= 0.75 * abs(full.area):
                        comp = c
                        break
            placed.append(comp)
    # Whole pieces keep their width while cells shrink: nudge off any collision. Right to left, so
    # a dot pushed away from the remapped `=` of `..=` in turn pushes its left neighbour. Pieces of one cell that stand
    # over each other go together (the two bars of the last `=` of Bold Italic `==` ss08 were pushed 16 and 64 units).
    stacks = []
    for j, q in moved:
        a, _, b, _ = bounds(q)
        for k, st in stacks:
            c, d = min(bounds(o)[0] for o in st), max(bounds(o)[2] for o in st)
            if k == j and min(b, d) - max(a, c) > 0.5 * min(b - a, d - c):
                st.append(q)
                break
        else:
            stacks.append((j, [q]))
    for _, st in reversed(stacks):
        for _ in range(20):
            hit = [o for o in placed for q in st if not is_empty(intersect(embolden(q, 0.25 * stem), o))]
            if not hit:
                break
            qc, oc = (bounds(st[0])[0] + bounds(st[0])[2]) / 2, (bounds(hit[0])[0] + bounds(hit[0])[2]) / 2
            st = [translate(q, 8 if qc >= oc else -8) for q in st]
        placed += st
    out = Path()
    pen = out.getPen()
    for q in placed:
        q.draw(pen)
    out = _clean(out)
    if edges:
        box = [-1e5, -1e5, 1e5, 1e5]
        for s, v in edges:
            box["lbrt".index(s)] = f(v)
        out = intersect(out, rect(*box))
    return out


def map_cells(p, old, new, stem, plain=None, overhang=False, joins=None, parts=None):
    """_map_cells, or (if skia still raises somewhere in it) the bare x remap: right place, right
    advance, stems un-compensated."""
    try:
        return _map_cells(p, old, new, stem, plain, overhang, joins, parts)
    except PathOpsError:
        GUARD_FAILS["map_cells"] += 1
        f = _pwl(old, new)
        return remap(p, lambda x, y: (f(x), y))


# ---------- the stage ----------

def _base_offset(q, bq, band):
    """How far right of its own place the base bq sits inside the composite q (compose shifts a
    composite right for a mark overhanging on the left): the value most scanline edges of the two
    agree on over the band, 0 if fewer than half agree."""
    ys = [band[0] + (band[1] - band[0]) * (i + 0.5) / N for i in range(N)]
    diffs = [v for a, b in zip(runs(q, ys), runs(bq, ys)) if a and b for v in (a[0][0] - b[0][0], a[-1][1] - b[-1][1])]
    if not diffs:
        return 0.0
    m = Counter(round(v) for v in diffs).most_common(1)[0][0]
    near = sorted(v for v in diffs if abs(v - m) <= 1)
    return near[len(near) // 2] if 2 * len(near) >= len(diffs) else 0.0


def _wide_k(g):
    if not g.unicodes:
        return None
    ch = chr(g.unicodes[0])
    if ch in WIDE:
        return WIDE[ch]
    name = ud.name(ch, "")
    for w, k in WIDE.items():
        if name.startswith(ud.name(w) + " WITH "):
            return k
    return None


def _letters(g, cm):
    """Glyph names of the letters an encoded letter ligature stands for (ĳ: i j; Ĳ: I J), else None.
    Ligatures of a letter and a modifier or dot (ŉ Ŀ) are letters of their own. A symbol is no letter
    ligature, whatever its NFKC form (№ is "No"): it keeps its own drawing."""
    if len(g.unicodes) != 1 or ud.category(chr(g.unicodes[0])) not in ("Lu", "Ll", "Lt"):
        return None
    k = ud.normalize("NFKC", chr(g.unicodes[0]))
    if len(k) < 2 or not all(ud.category(c) in ("Lu", "Ll") and ord(c) in cm for c in k):
        return None
    return [cm[ord(c)] for c in k]


def _is_cell(g, base):
    us = g.unicodes or (base.unicodes if base is not None else [])
    return any(comicify._exempt_u(u) and u not in BRACKET_U for u in us)


def calt_parts(n, calt):
    """Component characters a calt glyph stands for (cells it spans), or None if not calt."""
    if ".liga" in n:
        return n.split(".liga")[0].split("_")
    if n in calt:
        return [calt[n]]
    if ".seq" in n or ".spacer" in n:
        return [n.split(".")[0]]
    return None


def proportionalize(gs, family):
    dys = C.FAMILIES[family]["dyslexic"]
    italic = compose._is_italic(gs)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    sp = Spacing(gs, tan)
    upright = getattr(gs, "upright", set())
    joins = comicify._reference()[1]
    calt = features.calt_sources()
    out = GlyphSet(gs).copy_meta(gs)
    T = {}  # respaced Fira glyph -> (f, ox, dx, adv): new = translate(hscale(p, f, ox), dx)
    cm = gs.by_unicode()
    space_adv = gs["space"].adv if "space" in gs else 250

    hr = runs(sp.up(gs["H"].path), [H_Y])[0]
    lr = runs(sp.up(gs["l"].path), [300])[0]  # the stem scripts/inspect_glyphs.py sizes its sliver test by
    sliver_stem = lr[0][1] - lr[0][0] if lr else sp.stem
    h_width = hr[-1][1] - hr[0][0] if len(hr) == 2 else 0.0

    def parts_of(n):  # encoded glyphs (Alpha <- Alphatonos in Greek caps calt) keep their own width
        return None if gs[n].unicodes else calt_parts(n, calt)

    def widen(q, f, ox):
        """hscale that keeps the pieces and holes: the stem compensation erodes, and thin joints
        (Bold ӝ, Ѭ) snap. Compensate less until the topology holds (0 = plain x-scale)."""
        if abs(f - 1) < 1e-3:
            return q
        want = topology.of_path(q)
        if dys:
            # The Dyslexic stroke is a wedge with flat feet and tucked joins: the sideways erosion
            # scallops it (Ю Ж). Scale plainly, then take the stems' gain off all round, in part.
            return dys_thin(remap(q, lambda x, y: (ox + (x - ox) * f, y)), f, sp.stem, sliver_stem, want)
        for k in (1, 0.75, 0.5, 0.25, 0):
            r = hscale(q, f, sp.stem * k, ox)
            if topology.of_path(r) == want:
                break
        return r

    def slant(n):
        """(unslant, slant back) for a glyph: nothing to undo for the full-height tiles italicize kept upright
        (‖, cv30 bars). Unslanted they leaned left: ‖ got 149 units of white in Sans Italic, and mapped to
        narrower cells and slanted again the cv30 bars leaned, or were cut to a third (Dyslexic `|||`)."""
        return (lambda q: q, lambda q: q) if n in upright else (sp.up, sp.down)

    def apply(g, t, b=None):
        """g spaced as t. b: the letter g is built on: marks that stand clear above or below it keep their drawing and move
        with it (widened, the breve and dots of Dyslexic ӂ ӝ ӹ were ovals, and those of Sans Bold ӝ broke the stem
        compensation: every stroke came out 1.6 times as thick as ж's)."""
        f, ox, dx, adv = t
        up, down = slant(g.name)
        q, marks = up(g.path), []
        if b is not None and abs(f - 1) >= 1e-3:
            _, lo, _, hi = bounds(up(b.path))
            ps = [(p, bounds(p)) for p in pieces(clean(q))]
            groups = [[x for x in ps if x[1][1] >= hi - 20], [x for x in ps if x[1][3] <= lo + 20]]
            rest = [x for x in ps if not any(x in grp for grp in groups)]
            if rest and any(groups):
                q = Path()
                for p, _ in rest:
                    q.addPath(p)
                for grp in filter(None, groups):
                    c = (min(k[0] for _, k in grp) + max(k[2] for _, k in grp)) / 2
                    marks += [translate(p, (ox - c) * (1 - f), 0) for p, _ in grp]
        q = widen(q, f, ox)
        for p in marks:
            q.addPath(p)
        return g.with_(path=down(translate(q, dx)), adv=adv)

    def body(n, case):
        _, _, lx, rx = sp.measure(sp.up(gs[n].path), case)
        return rx - lx

    wide_ref = {"Ll": body("n", "Ll"), "Lu": body("H", "Lu")}  # what the WIDE factors multiply
    own = [cm[ord(c)] for c in "нпилцчкья" if ord(c) in cm]
    if dys and own:
        # n is drawn wider there (1.17 x the mean plain Cyrillic letter, in Sans 0.99 x): measured by it, ж ш щ ы ю м came
        # out a fifth too wide beside н п и
        wide_ref["Ll"] = sum(body(n, "Ll") for n in own) / len(own)

    def autospace(n, g, k=None):
        q = slant(n)[0](g.path)
        case = _case(gs, g)
        f, ox = 1.0, 0.0
        if k:
            L, R, lx, rx = sp.measure(q, case)
            target = k * wide_ref["Ll" if case == "Ll" else "Lu"]
            if rx - lx < 0.95 * target:
                f, ox = min(1.8, (target - sp.stem) / (rx - lx - sp.stem)), lx
                q = widen(q, f, ox)
        s = sp.sbs(q, case)
        if s is None:
            return None
        lsb, rsb, lx, rx = s
        T[n] = (f, ox, lsb - lx, lsb + (rx - lx) + rsb)
        return T[n]

    def regular(n):
        if n in done:
            return out[n]
        g = gs[n]
        base_name = n.split(".")[0]
        base = gs.get(base_name) if base_name != n else None
        new = g
        if g.mark or not g.adv or _is_cell(g, base):
            pass
        elif g.origin == "fira" and is_empty(g.path):
            v = next((SPACES[u] for u in g.unicodes if u in SPACES), space_adv if g.adv == CELL else g.adv)
            new = g.with_(adv=gs[v].adv if isinstance(v, str) else v)
        elif g.origin in ("fira", "built") and g.components and gs.get(g.components[0][0]) is not None \
                and gs[g.components[0][0]].origin == "fira" and abs(g.adv - gs[g.components[0][0]].adv) < 1 \
                and not beside(g, gs[g.components[0][0]]):
            b = g.components[0][0]
            regular(b)
            if before(g, gs[b]) or b not in T and out[b] is not gs[b]:  # (ᾩ, on Ὡ)
                new = built(n, g)
            else:
                new = apply(g, T[b], gs[b]) if b in T else g
                if b in T:
                    T[n] = T[b]
        elif g.origin == "fira" and (lig := _letters(g, cm)):
            # the plain letters, unkerned (no kerning yet); pair_letters sets them again at the end
            acc, x = Path(), 0.0
            for c in lig:
                acc.addPath(translate(regular(c).path, x))
                x += out[c].adv
            new = g.with_(path=acc, adv=x)
        elif g.origin == "fira":
            sq = sp.up(g.path)
            if n in H_RELATIVES and h_width:
                sq = h_fit(sq, h_width)
                g = g.with_(path=sp.down(sq))
            if autospace(n, g, _wide_k(g)):
                new = apply(g, T[n])
        elif g.origin == "built" and not is_empty(g.path):
            new = built(n, g)
        out[n] = new
        done.add(n)
        return new

    def before(g, b):
        """A capital with a mark left of its base b (Ὠ Ώ): it needs room of its own, as Ἐ and Ὀ have (built). Ὡ to Ὧ and, where
        compose gave it Ω's advance (Light, the italics), Ὠ got Ω's box and hung 25 units out of it."""
        if _case(gs, g) != "Lu":  # (nor ⇤, ⇥ mirrored: at SemiBold it was set 52 units further right)
            return False
        ys = [sp.cap * (i + 0.5) / 24 for i in range(24)]
        a, c = ([r[0][0] for r in runs(sp.up(q.path), ys) if r] for q in (g, b))
        return bool(a and c) and min(a) < min(c) - 20

    def beside(g, b):
        """A letter with ink right of its base b at the letter's height (the dot of ŀ's alternates): it needs room of
        its own. Given the base's advance (Light to Medium, where Fira's cell comes out within a unit of it), the dot
        lay over the next letter."""
        if _case(gs, g) != "Ll":
            return False
        ys = [(sp.xh + 20) * (i + 0.5) / 24 for i in range(24)]
        a, c = ([r[-1][1] for r in runs(sp.up(q.path), ys) if r] for q in (g, b))
        return bool(a and c) and max(a) > max(c) + 20

    def built(n, g):
        q = sp.up(g.path)
        x0, _, x1, _ = bounds(q)
        case = _case(gs, g)
        b = gs.get(g.components[0][0]) if g.components else None
        if not case.startswith("L") or b is None or b.mark:
            # Fira composite symbols placed in a 600 cell: still that wide (control pictures), or overflowing.
            # Not a copy of a glyph that is spaced already: Dyslexic Italic hyphen.case, the hyphen's 599 wide, was set 96
            # wider at Regular; cedilla.case, hanging 16 left of its box as ¸ does, twice as wide from SemiBold.
            # A spacing accent (´ ῀ of Greek) stands 10 to 35 left of its box when unslanted: the same rule at every weight
            copy = len(g.components) == 1 and b is not None and b.origin == "neue" and abs(b.adv - g.adv) < 1
            if not copy and (abs(g.adv - CELL) < 1 or x0 < (0 if b is not None and b.mark else -15) or x1 > g.adv + 15):
                if autospace(n, g):
                    return apply(g, T[n])
            return g
        # letters: the base part goes where this stage put the base (Ὠ follows the respaced Ω, ᾨ
        # follows Ὠ). Marks sticking out of the base body (band) get the base's sidebearing on that
        # side; other ink may overhang the box by compose.OVERHANG, compose's own rule, applied
        # after its left shift s (compose counted s once more on the right: Ἒ had rsb 322).
        nb, bq = b if parts_of(b.name) is not None else regular(b.name), sp.up(b.path)  # calt pieces: their own pass
        band = (0.0, sp.xh + 20) if case == "Ll" else (0.0, sp.cap)
        L, R = profile(q, *band)
        bL, bR = profile(bq, *band)
        xs, bxs = [x for x in L if x is not None], [x for x in bL if x is not None]
        if not xs or not bxs:
            return g
        lx, rx = min(xs), max(x for x in R if x is not None)
        blx, brx = min(bxs), max(x for x in bR if x is not None)
        (b0, _, b1, _), (n0, _, n1, _) = bounds(bq), bounds(sp.up(nb.path))
        if abs((n1 - n0) - (b1 - b0)) >= 1:  # a widened base (WIDE): not followed
            nb, n0 = b, b0
        d, s, o = n0 - b0, _base_offset(q, bq, band), compose.OVERHANG
        (X0, _, X1, _), (B0, _, B1, _) = bounds(g.path), bounds(b.path)  # compose's limits hold as drawn (slanted)
        past = X0 + d - s < min(0.0, B0 + d) - o  # ink beyond compose's limit on the left
        e = max(0.0, blx + s - lx if lx < blx + s - 20 else 0.0, s - d - o - X0 if past else 0.0)  # room left of the base
        t = d - s + e
        adv = nb.adv + e + (rx - brx - s if rx > brx + s + 20 else 0.0)
        adv += max(0.0, X1 + t - max(adv, B1 + s + t) - o)
        if abs(t) < 1e-3 and abs(adv - g.adv) < 1e-3:
            return g
        return g.with_(path=sp.down(translate(q, t)), adv=adv)

    done = set()
    for grp in BRACKETS:  # one shift and one advance per bracket; pieces are upright, so no sp.up
        s = {n: sp.sbs(gs[n].path, "S") for n in (cm.get(ord(c)) for c in grp) if n and not is_empty(gs[n].path)}
        s = {n: v for n, v in s.items() if v}
        if s:
            dx = max(lsb - lx for lsb, _, lx, _ in s.values())
            adv = max(rx + dx + rsb for _, rsb, _, rx in s.values())
            for n in s:
                out[n] = gs[n].with_(path=translate(gs[n].path, dx), adv=adv)
                done.add(n)
    for n in gs:
        if parts_of(n) is None:
            try:
                regular(n)
            except PathOpsError:  # keep the glyph as it came
                GUARD_FAILS["regular"] += 1
                out[n] = gs[n]
                done.add(n)

    for n, g in gs.items():  # homoglyphs: exactly the Latin glyph
        if len(g.unicodes) == 1 and chr(g.unicodes[0]) in HOMOGLYPHS:
            lat = cm.get(ord(HOMOGLYPHS[chr(g.unicodes[0])]))
            if lat:
                out[n] = g.with_(path=out[lat].path, adv=out[lat].adv)

    for n, g in gs.items():  # accented forms of a copied base (Ќ, ί, ΐ): Latin base + their own marks
        if len(g.unicodes) != 1 or parts_of(n) is not None or g.origin not in ("fira", "built"):
            continue
        nfd = ud.normalize("NFD", chr(g.unicodes[0]))
        ch = nfd[0]
        b = cm.get(ord(ch))
        # len 1: a singleton (U+1FBE prosgegrammeni -> ι) is its own drawing, not ι plus a mark
        if len(nfd) < 2 or ch not in HOMOGLYPHS or b is None or b == n or gs[b].origin != "fira" or out[b].path is gs[b].path:
            continue
        try:
            fb, lb = sp.up(gs[b].path), sp.up(out[b].path)
            dx = (bounds(lb)[0] + bounds(lb)[2] - bounds(fb)[0] - bounds(fb)[2]) / 2
            acc = Path()
            acc.addPath(lb)
            for q in pieces(sp.up(g.path)):
                if is_empty(intersect(q, fb)):
                    acc.addPath(translate(q, dx))
            out[n] = g.with_(path=sp.down(acc), adv=out[b].adv)
        except PathOpsError:
            GUARD_FAILS["homoglyph composite"] += 1

    def adv_of(c):
        return out[c].adv if c in out and parts_of(c) is None else CELL

    def cells(parts):
        advs = [adv_of(c) for c in parts]
        k = len(parts)
        return advs, [CELL * (j - k + 1) for j in range(k + 1)], [sum(advs[:j]) - sum(advs[:-1]) for j in range(k + 1)]

    def calt_glyph(n):
        if n in done:
            return out[n]
        done.add(n)
        g = gs[n]
        advs, old, new = cells(parts_of(n))
        if ".spacer" in n:
            out[n] = g.with_(path=Path(), adv=advs[-1])
        elif (".liga" in n or ".salt_low" in n) and all(c in out and out[c].unicodes and chr(out[c].unicodes[0]).isalpha()
                                                         for c in parts_of(n)):
            # letter ligatures (www, ss10 fi fl) and the i j l calt puts after f F I T (i.salt_low: Fira
            # lowers the flag that would hit the f): Fira squeezes its own letterforms into cells.
            # Proportional text has room, so they are the family's plain letters.
            acc = Path()
            items = [translate(out[c].path, x) for c, x in zip(parts_of(n), new)]
            if n == "w_w_w.liga":
                items = _apart(items, PAIR_GAP * sp.stem)  # italic w's touch at Regular and up, not at Light
            for q in items:
                acc.addPath(q)
            out[n] = g.with_(path=acc, adv=advs[-1])
        elif g.origin == "built" and ".liga" in n and g.components and all(c in gs for c, _, _ in g.components):
            out[n] = g.with_(path=rebuild(g, old, new), adv=advs[-1])
        else:
            pl = None if ".seq" in n else plain_spans(parts_of(n), new)
            up, down = slant(n)
            out[n] = g.with_(path=down(map_cells(up(g.path), old, new, sp.stem, pl, n == "at.ss05", joins.get(n, ()),
                                                 reference_parts().get(n))), adv=advs[-1])
        return out[n]

    def plain_spans(parts, new):
        """Ink span of each plain character in the new cells (cell box if it has no ink)."""
        spans = []
        for c, a in zip(parts, new):
            g = out.get(c)
            if g is None or is_empty(g.path) or parts_of(c) is not None:
                spans.append((a, a + adv_of(c)))
            else:
                x0, _, x1, _ = bounds(sp.up(g.path))
                spans.append((a + x0, a + x1))
        return spans

    def rebuild(g, old, new):
        """Recomposed ligature (Neue components at Fira cell offsets): each final component is
        centred on its plain character (liga components: aligned to their cell), keeping PULL of
        Fira's offset."""
        acc = Path()
        pen = acc.getPen()
        mids = [(a + b) / 2 for a, b in plain_spans(parts_of(g.name), new)]
        for c, dx, dy in g.components:
            cg = calt_glyph(c) if parts_of(c) else out[c]
            j = min(range(len(old) - 1), key=lambda j: (abs(old[j] - dx), j))
            pull = (dx - old[j]) * (new[j + 1] - new[j]) / CELL * PULL
            cq = sp.up(cg.path)
            if parts_of(c) or is_empty(cq):
                ox = new[j] + pull
            else:
                x0, _, x1, _ = bounds(cq)
                ox = mids[j] + pull - (x0 + x1) / 2
            sp.down(translate(cq, ox, dy)).draw(pen)
        return _clean(acc)

    done = set()
    for n in gs:
        if parts_of(n) is not None:
            calt_glyph(n)
    return out


PAIR_GAP = 0.25  # x stem: white the letters of ĳ Ĳ keep between them


TOUCH = 6  # units: letters closer than this are set PAIR_GAP apart


def _apart(items, gap):
    """Letters that touch their neighbour (closer than TOUCH) step right until `gap` of white lies between
    them; the run is centred on its old place, half the extra on each side."""
    out, extra = [], 0.0
    for q in items:
        q = translate(q, extra)
        if out and not is_empty(out[-1]) and not is_empty(intersect(embolden(out[-1], TOUCH), q)):
            for _ in range(60):
                q, extra = translate(q, 2), extra + 2
                if is_empty(intersect(embolden(out[-1], gap), q)):
                    break
        out.append(q)
    return [translate(q, -extra / 2) for q in out] if extra else out


def pair_letters(gs):
    """Fira's letter ligatures (ĳ Ĳ, see _letters): the family's finished letters side by side, kerned
    as the pair. Run last (from add_homoglyph_kerning), so serifs and slabs are the letters' own and
    the inner gap is the pair's: serifize and the Slab transform treat the ligature as one letter.
    proportionalize sets them from the plain letters already, for the stages in between. Where the
    letters come closer than PAIR_GAP (italic j under i's foot: touching from Regular up) the second steps
    right to PAIR_GAP clear: welded, the ligature changed its pieces from one weight to the next."""
    cm, kv = gs.by_unicode(), kern(gs)
    lr = runs(gs["l"].path, [300])[0] if "l" in gs else []
    gap = PAIR_GAP * ((lr[0][1] - lr[0][0]) if lr else 80.0)
    out = GlyphSet(gs).copy_meta(gs)
    for n, g in gs.items():
        lig = _letters(g, cm) if g.origin == "fira" else None
        if lig:
            acc, x = Path(), 0.0
            for a, b in zip(lig, lig[1:] + [None]):
                q = translate(gs[a].path, x)
                # closer than `gap` (italic j's tail under i's foot or its slab, touching at Regular and up): the
                # letter steps right until `gap` clear; the same rule at every weight, so the spacing steps evenly
                if not (is_empty(acc) or is_empty(q)):
                    reach = embolden(acc, gap)
                    for _ in range(40):
                        if is_empty(intersect(reach, q)):
                            break
                        q, x = translate(q, 4), x + 4
                acc.addPath(q)
                x += gs[a].adv + (kv(a, b) if b else 0)
            out[n] = g.with_(path=acc, adv=x)
    return out


def add_homoglyph_kerning(gs):
    """Extend kern groups/pairs to homoglyphs (Cyrillic А kerns as A) and to the drawn letters (KERN_AS:
    ẽ kerns as e). Run after features_for.
    Letter ligatures are set again from the finished letters (pair_letters) and kern as their first
    letter on the left side and their last letter on the right (DĲ as DI, ĲU as JU)."""
    gs = pair_letters(gs)
    cm = gs.by_unicode()
    twins = {"kern1": {}, "kern2": {}}  # side -> glyph -> glyphs that kern as it on that side
    for h, lat in HOMOGLYPHS.items():
        if ord(h) in cm and ord(lat) in cm:
            for side in twins.values():
                side.setdefault(cm[ord(lat)], []).append(cm[ord(h)])
    for n, g in gs.items():
        lig = _letters(g, cm) if g.origin == "fira" else None
        if lig:
            twins["kern2"].setdefault(lig[0], []).append(n)
            twins["kern1"].setdefault(lig[-1], []).append(n)
    exact = set()  # drawn letters: their base's own pairs too, though they join its groups
    for sides, table in ((("kern1", "kern2"), KERN_AS), (("kern1",), KERN1_AS)):
        for h, lat in table.items():
            if ord(h) in cm and ord(lat) in cm:
                for s in sides:
                    twins[s].setdefault(cm[ord(lat)], []).append(cm[ord(h)])
                exact.add(cm[ord(h)])
    out = GlyphSet(gs).copy_meta(gs)
    grouped = set()
    for k, members in out.groups.items():
        add = [t for m in members for t in twins.get(k.split(".")[1], {}).get(m, [])]
        if add:
            out.groups[k] = list(members) + add
            grouped |= {(k.split(".")[1], t) for t in add}  # (kern1|kern2, glyph)
    for (l, r), v in list(gs.kerning.items()):
        ls = [l] + ([] if l.startswith("@") else [t for t in twins["kern1"].get(l, []) if ("kern1", t) not in grouped or t in exact])
        rs = [r] + ([] if r.startswith("@") else [t for t in twins["kern2"].get(r, []) if ("kern2", t) not in grouped or t in exact])
        for a in ls:
            for b in rs:
                out.kerning.setdefault((a, b), v)
    kerning, groups = clearance_kerning(out)
    out.kerning.update(kerning)
    out.groups.update(groups)
    return out


KERN_BELOW = 0.25  # x stem: letters closer than this in the top zone get kerned (г + у touched) ...
KERN_CLEAR = 0.4   # ... apart to this. Ordinary pairs keep 0.35 or more (2 x CLEAR) and are left alone.
KERN_STEP = 10     # scanline pitch
KERN_ZONE = 0.4    # top share of the x-height / cap height that is measured
KERN_TOP = 40      # above the x-height / cap height: flared tops, overshoot
# Latin + Latin is Comic Neue's own spacing and kerning (its r + y touch by design): left alone.
KERN_SCRIPTS = ("CYRILLIC", "GREEK")


def _script(g):
    """CYRILLIC / GREEK for an upper- or lowercase letter, else None."""
    if not g.unicodes or g.mark or ud.category(chr(g.unicodes[0])) not in ("Lu", "Ll"):
        return None
    s = ud.name(chr(g.unicodes[0]), "").split(" ")[0]
    return s if s in KERN_SCRIPTS else None


def clearance_kerning(gs, below=KERN_BELOW, clear=KERN_CLEAR):
    """(kerning, groups) to add: positive kerning for letter pairs of one script whose inks come
    closer than below x stem on some scanline at their current spacing (advance + kerning): an
    arm over empty space followed by a diagonal leaning into it (г т + у), two flared diagonal
    tips (х + у). The value opens the pair to clear x stem; nothing is ever tightened.
    Measured where arms and tips are, the top KERN_ZONE of the bodies: of the x-height if either
    letter is lowercase, else of the cap height (feet, tails, accents and ascenders are not this
    rule's business). Not lowercase + capital, and not before a Greek capital with a breathing
    or tonos at its left (word-initial forms). The right letter's edge is taken over +-1
    scanline, so an arm just above a tip counts too.
    Sides are the existing kern groups where a glyph is in one, written as glyph pairs when the
    group also holds Latin letters (Latin + Latin keeps Comic Neue's values); other glyphs share a new group per base letter (г ѓ, у's accented forms) and per equal edge
    in the zone (г ӷ)."""
    stem = max(b - a for a, b in runs(gs["l"].path, [0.65 * C.XH])[0])
    xh, cap = gs["x"].bounds[3], gs["H"].bounds[3]
    ys = list(range(int((1 - KERN_ZONE) * xh), int(cap) + KERN_TOP, KERN_STEP))
    zones = [slice(sum(y < (1 - KERN_ZONE) * t for y in ys), sum(y < t + KERN_TOP for y in ys)) for t in (xh, cap)]
    side = {("kern1" in k, m): k for k, ms in gs.groups.items() for m in ms}
    inf = 1e9
    left, right = {}, {}  # key -> [scripts, sidebearing per scanline (worst member), members, lowercase]
    for n, g in gs.items():
        s = _script(g)
        if not s or is_empty(g.path):
            continue
        rr = runs(g.path, ys)
        lsb = [r[0][0] if r else inf for r in rr]
        lsb = [min(lsb[max(i - 1, 0):i + 2]) for i in range(len(lsb))]
        ch = chr(g.unicodes[0])
        lead = s == "GREEK" and ch.isupper() and len(ud.normalize("NFD", ch)) > 1
        for first, store, prof in ((True, left, [g.adv - r[-1][1] if r else inf for r in rr]),
                                   (False, right, lsb))[:1 if lead else 2]:
            key = side.get((first, n)) or (ch.islower(), ud.normalize("NFD", ch)[0])  # group, else base letter
            e = store.setdefault(key, [set(), prof, [], False])
            e[0].add(s)
            e[1] = [min(a, b) for a, b in zip(e[1], prof)]
            e[2].append(n)
            e[3] |= ch.islower()
    groups = {}
    for store, kind in ((left, "kern1"), (right, "kern2")):
        shapes = {}
        for key in [k for k in store if not isinstance(k, str)]:  # base-letter classes: merge equal edges, name
            e = store.pop(key)
            o = shapes.setdefault((key[0], *(round(v) for v in e[1])), e)
            if o is not e:
                o[0] |= e[0]
                o[2] += e[2]
        for e in shapes.values():
            name = e[2][0] if len(e[2]) == 1 else f"@public.{kind}.cc_{e[2][0]}"
            if len(e[2]) > 1:
                groups[name] = e[2]
            store[name] = e
        for e in store.values():  # per zone: (profile, its minimum)
            e[1] = [(e[1][z], min(e[1][z])) for z in zones]
    kv, out = kern(gs), {}
    script = {n for e in list(left.values()) + list(right.values()) for n in e[2]}
    shared = {k for k, ms in gs.groups.items() if set(ms) - script}  # groups with members this rule must not touch
    for lk, (ls, lp, ln, llow) in left.items():
        for rk, (rs, rp, rn, rlow) in right.items():
            if not ls & rs or (llow and not rlow):
                continue
            z = not (llow or rlow)
            k0 = kv(ln[0], rn[0])
            if lp[z][1] + rp[z][1] + k0 >= below * stem:
                continue
            gap = min(a + b for a, b in zip(lp[z][0], rp[z][0])) + k0
            if gap < below * stem:
                # a side that is a Latin kern group (Т sits in T's, У in Y's) is written out as its
                # Cyrillic / Greek members: a pair on the group itself re-kerned Latin too (Bold ET +55, YY +77)
                for a in (ln if lk in shared else [lk]):
                    for b in (rn if rk in shared else [rk]):
                        out[(a, b)] = math.ceil(k0 + clear * stem - gap)
    used = {k for pair in out for k in pair}
    return out, {k: v for k, v in groups.items() if k in used}


# ---------- self-check + proofs: uv run python -m pipeline.proportional ----------

CODE = ["->", "=>", "!=", "===", "<=>", "www", "/*", "::", "||", ">>=", "<!--", "|>"]


def squeeze_report(before, after):
    """[(glyph, char, adv before, adv after, body width / target)] for WIDE letters, and the
    cell-filling Fira letters (body ink >= 85% of the 600 cell) with their new widths."""
    sp = Spacing(after)
    rows = []
    for n, g in before.items():
        if g.origin != "fira" or not g.unicodes or not ud.category(chr(g.unicodes[0])).startswith("L"):
            continue
        case = _case(before, g)
        _, _, lx, rx = sp.measure(sp.up(g.path), case)
        k = _wide_k(g)
        if lx is None or (k is None and rx - lx < 0.85 * CELL):
            continue
        _, _, nlx, nrx = sp.measure(sp.up(after[n].path), case)
        ratio = None
        if k:
            ref = after["n" if case == "Ll" else "H"]
            _, _, a, b = sp.measure(sp.up(ref.path), "Ll" if case == "Ll" else "Lu")
            ratio = (nrx - nlx) / (k * (b - a))
        rows.append((n, chr(g.unicodes[0]), round(g.adv), round(after[n].adv), ratio))
    return rows


def hb_font(gs):
    """Shaping-only TTF (empty outlines) with gs's advances and GSUB."""
    from io import BytesIO

    import uharfbuzz as hb
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    fb = FontBuilder(C.UPM, isTTF=True)
    fb.setupGlyphOrder(gs.order)
    fb.setupCharacterMap({u: n for n in gs.order for u in gs[n].unicodes})
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({n: empty for n in gs.order})
    fb.setupHorizontalMetrics({n: (round(gs[n].adv), 0) for n in gs.order})
    fb.setupHorizontalHeader()
    fb.setupMaxp()
    addOpenTypeFeaturesFromString(fb.font, gs.fea)
    bio = BytesIO()
    fb.font.save(bio)
    return hb.Font(hb.Face(hb.Blob(bio.getvalue()))), fb.font.getGlyphOrder()


def shaped(hbf, order, text, ligs=True, glyph_bounds=None):
    """[(glyph name, x)] after shaping; ligs=False turns calt/liga off."""
    import uharfbuzz as hb
    b = hb.Buffer()
    b.add_str(text)
    b.guess_segment_properties()
    hb.shape(hbf, b, {} if ligs else {"calt": False, "liga": False})
    out, x = [], 0
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        out.append((order[i.codepoint], x + p.x_offset))
        x += p.x_advance
    return out


def run_bbox(bounds_of, run):
    xs = [(x + b[0], x + b[2]) for n, x in run if (b := bounds_of(n)) and b[2] > b[0]]
    return min(a for a, _ in xs), max(b for _, b in xs)


PROOF_STYLES = [("Sans", "Regular", False), ("Sans", "Bold", False), ("Sans", "Regular", True),
                ("Dyslexic", "Regular", False), ("Dyslexic", "Bold", False)]


def _main(only=None):
    """Proofs: big specimens + a self-check log per style in .clanker/artifacts/proofs/b1/
    (glyph level, no font build). `only` = index into PROOF_STYLES, to run one style per job."""
    from . import family, proof
    out = proof.PROOFS / "b1"
    for fam, w, it in PROOF_STYLES if only is None else [PROOF_STYLES[int(only)]]:
        tag = f"{fam}-{C.style_name(w, it).replace(' ', '')}"
        GUARD_FAILS.clear()
        GUARD_RETRIES.clear()
        base = family._base(w, it, fam == "Dyslexic")
        gs = family.build(fam, w, it)
        sp = Spacing(base, math.tan(math.radians(-C.ITALIC_ANGLE)) if it else 0.0)
        log = [f"== {tag}: guard fails {dict(GUARD_FAILS)} retries {dict(GUARD_RETRIES)}",
               f"fit (case, side): (B, K, c) {({k: tuple(round(v, 2) for v in p) for k, p in sp.params.items()})}; overhang {sp.over:.0f}"]
        if not it:
            log.append("WIDE letters (glyph char adv before->after, body width/target):")
            log += [f"  {n} {c} {a}->{b} {r:.2f}" for n, c, a, b, r in squeeze_report(base, gs) if r]
        hbf, order = hb_font(gs)
        log.append("ligature run bbox vs plain (x0 shift, width ratio):")
        for t in CODE:
            lig, plain = shaped(hbf, order, t), shaped(hbf, order, t, ligs=False)
            (a0, a1), (b0, b1) = run_bbox(lambda n: gs[n].bounds, lig), run_bbox(lambda n: gs[n].bounds, plain)
            log.append(f"  {t!r}: dx0 {a0 - b0:+.0f} ratio {(a1 - a0) / (b1 - b0):.3f}")
        print(specimen(gs, out / f"specimen-{tag}"), flush=True)
        (out / f"selfcheck-{tag}.txt").write_text("\n".join(log) + "\n")
        print("\n".join(log))


SPECIMEN = [
    "Hamburgefonstiv quick brown fox",
    "Illinois ll il Hl rn lH billiard",
    "Ψυχή Ωμέγα λόγος ήλιος αβγδεζηθ",
    "Широкая электрификация южных",
    "губерний Жюль Щётка Љубав Њива Ќ",
    "x -> y => z != w === <=> www",
    "/* :: || >>= <!-- |> ..= 0xFF */",
]


def kern(gs):
    """(left, right) -> kern value from gs.kerning/groups (glyph pairs beat group pairs)."""
    side = {}
    for k, members in gs.groups.items():
        for m in members:
            side[("kern1" in k, m)] = k
    def value(l, r):
        for a in (l, side.get((True, l))):
            for b in (r, side.get((False, r))):
                if a and b and (a, b) in gs.kerning:
                    return gs.kerning[(a, b)]
        return 0
    return value


def specimen(gs, path, lines=SPECIMEN, px=130):
    """Big shaped + kerned specimen: writes <path>.svg and, with rsvg-convert, <path>.png."""
    import subprocess

    from .proof import _d
    hbf, order = hb_font(gs)
    kv = kern(gs)
    lh, parts, width = 1350, [], 0
    for i, t in enumerate(lines):
        run, shift, prev = shaped(hbf, order, t), 0, None
        for n, x in run:
            shift += kv(prev, n) if prev else 0
            prev = n
            if not is_empty(gs[n].path):
                parts.append(f'<path transform="translate({x + shift:.0f},{i * lh + 1000}) scale(1,-1)" d="{_d(gs[n].path)}"/>')
        width = max(width, run[-1][1] + shift + gs[run[-1][0]].adv)
    k = px / 1000
    w, h = (width + 200) * k, (len(lines) * lh + 200) * k
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="-100 0 {width + 200:.0f} {len(lines) * lh + 200}">'
           f'<rect x="-100" width="100%" height="100%" fill="#fff"/>{"".join(parts)}</svg>')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".svg").write_text(svg)
    subprocess.run(["rsvg-convert", str(path.with_suffix(".svg")), "-o", str(path.with_suffix(".png"))], check=False)
    return path.with_suffix(".png")


if __name__ == "__main__":
    import sys
    _main(*sys.argv[1:2])
