"""S3 comicify: Fira Code glyphs restyled to Comic Clank. OWNER: S3 worker.

Contract:
  fira_glyphs(weight, s, target_stem) -> GlyphSet
    All Fira glyphs (UPM 1000, Fira names, origin="fira"), stem-matched to
    config.stem(weight[, dyslexic]), corners/terminals rounded, dynamics at
    strength `s`. Box drawing / blocks / braille / powerline stay sharp and
    keep their tiling geometry. Widths stay Fira's (600 per cell); S4/S7 respace.

Round 3 (config.BASE): the stem follows the new Latin base (Regular 77), not `target_stem`.
Per glyph: pick the Fira wght whose stems match (thin below wght 300), map Fira's vertical
proportions onto CC's (cap, x-height 530, math axis; operators sized to Neue's), add the
base look's cone bottoms and lean-in tops (Dyslexic, s = 1: bulb bands and flare 1.7),
then round corners (morphological open + close) with a guard that backs off the radius
when rounding would erase or fill a feature. Ink-adding steps are area/winding guarded.
Cell-tiling edges (ligature .seq joins, full-height bars) are extruded before and
clipped after, so they stay flush. Exempt cell-filling glyphs only get the line-box map.
Classes and tile cuts are read off Fira at wght 400, so a glyph is treated alike at every
weight; a glyph a guard held back never ends lighter than at the weight below (_styled).

  uv run python -m pipeline.comicify     # S3 self-check tables + proofs (.clanker/artifacts/proofs/s3/)
"""
import math
import unicodedata
from functools import lru_cache
from types import SimpleNamespace

import pathops
from fontTools.pens.basePen import BasePen

from . import config as C, glyphs
from .dynamics import components, cone, top_flare
from .geom import (bounds, clean, difference, embolden, intersect, is_empty, offset, rect, remap,
                   stem_widths, thin, translate, union)
from .glyphs import GlyphSet

# Fira `l` stem (UPM 1000) per wght, measured at y=250 (S1 audit: UPM 2000 values halved).
FIRA_STEM = {300: 62.0, 400: 84.0, 500: 112.0, 700: 158.0}

# Fira vertical landmarks at UPM 1000 (measured: H top, x top, l top, -/= centre).
FIRA_CAP, FIRA_XH, FIRA_ASC, FIRA_AXIS = 687.0, 525.0, 737.0, 312.0
# Neue landmarks the Latin core keeps: l ascender, math axis (centre of - = < > ~).
NEUE_ASC, NEUE_AXIS = 681.0, 244.0
# Fira cell box (full block U+2588 spans -300..900) -> CC line box.
FIRA_BOX = (-300.0, 900.0)

ROUND_K = 0.35        # corner radius = ROUND_K * target stem
LOW_W = 28.0          # bottom weight per side at the foot, s=1, Regular (mockup)
BAND = (0.10, 0.52)   # foot ramp as fractions of the x-height (mirrors sans.BAND)
BAND_STEPS = 20
NEUE_LHO = 1.016      # Neue mean(l, H, o) / l stem, all weights (measured)

OPS = {"hyphen", "equal", "less", "greater", "plus", "asciitilde"}  # ligature parts on the math axis
# Operator sizing (round 2): Fira's operators are bigger than Neue's. Skeleton ratios
# Neue/Fira, (x, y), measured on = < > (relations) and + (plus); weight-independent.
# Stroke weight lost to the scale is put back by an offset (see _op_boost).
OP_SCALE = (0.935, 0.875)
PLUS_SCALE = (0.71, 0.675)
# Ligature parts that are text, not operators: they keep their baseline/cap position.
TEXT_PARTS = {"exclam", "question", "numbersign", "dollar", "period"}
FLARE_CATS = ("L", "N", "P", "Sc")  # top flare: letters, digits, punctuation, currency (not Sm/So/Sk)

EXEMPT_RANGES = [
    (0x2500, 0x259F),    # box drawing, blocks, shades
    (0x2800, 0x28FF),    # braille
    (0xE0A0, 0xE0D4),    # powerline
    (0x1FB00, 0x1FBFF),  # legacy computing (cell fractions)
    (0xEE00, 0xEE0B),    # Fira progress bar / spinner cells
    (0x239B, 0x23AD),    # bracket extension pieces
    (0x2320, 0x2321),    # integral top/bottom pieces
]


def _exempt_u(u):
    return any(a <= u <= b for a, b in EXEMPT_RANGES)


def xh_target(s):
    """Lowercase x-height, as sans.xh_for: base look, Dyslexic at s >= 1, Neue's at s <= 0 (flat)."""
    return C.XH if s <= 0 else C.xh(s >= 1)


def pick_wght(stem):
    """Fira wght whose `l` stem is `stem` (piecewise linear in FIRA_STEM), clamped to 300..700."""
    ks = sorted(FIRA_STEM)
    if stem <= FIRA_STEM[ks[0]]:
        return ks[0]
    for a, b in zip(ks, ks[1:]):
        if stem <= FIRA_STEM[b]:
            return a + (b - a) * (stem - FIRA_STEM[a]) / (FIRA_STEM[b] - FIRA_STEM[a])
    return ks[-1]


def l_stem(gs, ch="l"):
    g = gs[gs.by_unicode()[ord(ch)]]
    return max(stem_widths(g.path, 250), default=0)


def lho_stem(gs):
    return sum(l_stem(gs, ch) for ch in "lHo") / 3


# ---------- vertical maps ----------

def _pwl(knots):
    """Piecewise-linear y map through (src, dst) knots, end slopes extended."""
    knots = sorted(knots)

    def f(y):
        for (a, fa), (b, fb) in zip(knots, knots[1:]):
            if y <= b or b == knots[-1][0]:
                return fa + (y - a) * (fb - fa) / (b - a)
    return f


def _line_map():
    (a, b), (c, d) = FIRA_BOX, (C.DESCENT, C.ASCENT)
    return lambda y: c + (y - a) * (d - c) / (b - a)


def _maps(s):
    k = C.CAP / FIRA_CAP
    xh = xh_target(s)
    return {
        "other": lambda y: y * k,
        "text": lambda y: y * k,
        "lower": _pwl([(0, 0), (FIRA_XH, xh), (FIRA_ASC, NEUE_ASC + xh - C.XH)]),
        "vtile": _line_map(),
        "exempt": _line_map(),
    }


# ---------- classification ----------

def _classify(fira):
    """name -> exempt | vtile | lower | axis | other (vtile filled per glyph later)."""
    cls = {}

    def own(g):
        if g.unicodes:
            u = g.unicodes[0]
            if _exempt_u(u):
                return "exempt"
            cat = unicodedata.category(chr(u))
            if cat == "Ll":
                return "lower"
            if cat[0] in "LN":
                return "other"
        x0, y0, x1, y1 = g.bounds
        if not is_empty(g.path) and abs((y0 + y1) / 2 - FIRA_AXIS) < 20 and y0 > 5 and y1 < FIRA_CAP - 20:
            return "axis"
        return "other"

    for n, g in fira.items():
        base = n.split(".")[0]
        if _is_lig(n):
            cls[n] = "axis" if OPS & set(base.split("_")) else "other"
        elif not g.unicodes and base in fira and base != n and fira[base].unicodes:
            cls[n] = own(fira[base])
        else:
            cls[n] = own(g)
    return cls


def _near_cell(v, unit=600.0, offs=(0.0, 10.0, -10.0)):
    return any(abs((v - o) / unit - round((v - o) / unit)) * unit < 0.5 for o in offs)


def tile_edges(p, min_run):
    """Edges where ink is cut flat to join a neighbour cell: ('l'|'r'|'b'|'t', coord)."""
    if is_empty(p):
        return []
    x0, y0, x1, y1 = bounds(p)
    out = []
    # a cut is one straight run: the two horns of a breve that reach the line top at Bold (Ў) are not
    for side, v in (("l", x0), ("r", x1)):
        if _near_cell(v):
            a = v if side == "l" else v - 1
            sec = intersect(p, rect(a, -5000, a + 1, 5000))
            if max((c.bounds[3] - c.bounds[1] for c in sec.contours), default=0) >= min_run:
                out.append((side, v))
    for side, v in (("b", y0), ("t", y1)):
        if abs(v - FIRA_BOX[side == "t"]) < 0.5:
            a = v if side == "b" else v - 1
            sec = intersect(p, rect(-5000, a, 5000, a + 1))
            if max((c.bounds[2] - c.bounds[0] for c in sec.contours), default=0) >= min_run:
                out.append((side, v))
    return out


def _extrude(p, edges, length=150.0):
    """Stretch the 1-unit cross-section at each tile edge outward, so later ops see a continuing stroke."""
    for side, v in edges:
        if side in "lr":
            a = v if side == "l" else v - 1
            sec = intersect(p, rect(a, -5000, a + 1, 5000))
            sign, ref = (-1, a + 1) if side == "l" else (1, a)
            p = _grow(union, p, remap(sec, lambda x, y, ref=ref, sign=sign: (ref + sign * abs(x - ref) * length, y)))
        else:
            a = v if side == "b" else v - 1
            sec = intersect(p, rect(-5000, a, 5000, a + 1))
            sign, ref = (-1, a + 1) if side == "b" else (1, a)
            p = _grow(union, p, remap(sec, lambda x, y, ref=ref, sign=sign: (x, ref + sign * abs(y - ref) * length)))
    return p


def _parts(name):
    return name.split(".")[0].split("_")


def _is_lig(name):
    return "." in name and (name.endswith((".liga", ".seq")) or ".liga." in name or ".seq." in name)


def _groups(p):
    """Raw contours grouped as outer + its holes (hole -> outer whose bounds overlap it most)."""
    cs = [(c, c.bounds) for c in p.contours]
    if len(cs) < 2:
        return [p]
    cw = max(cs, key=lambda c: abs(c[0].area))[0].clockwise
    outers = [[c, b, [c]] for c, b in cs if c.clockwise == cw]
    for c, b in cs:
        if c.clockwise != cw:
            def overlap(o, b=b):
                ob = o[1]
                return max(0.0, min(b[2], ob[2]) - max(b[0], ob[0])) * max(0.0, min(b[3], ob[3]) - max(b[1], ob[1]))
            max(outers, key=overlap)[2].append(c)
    out = []
    for _, _, members in outers:
        q = pathops.Path()
        for c in members:
            c.draw(q.getPen())
        out.append(q)
    return out


def _group_kinds(groups, vt, text):
    """axis | text | vtile per contour group of an operator ligature.
    vtile: spans to the cell top/bottom (cv30 bars). text: an uncentred part that sits on the
    baseline, descends, or reaches cap height (! ? # $ .), and doesn't touch operator ink."""
    kinds = []
    for q in groups:
        x0, y0, x1, y1 = bounds(q)
        if vt and (y0 < FIRA_BOX[0] + 0.5 or y1 > FIRA_BOX[1] - 0.5):
            kinds.append("vtile")
        elif (text and abs((y0 + y1) / 2 - FIRA_AXIS) > 12 and x1 - x0 < C.MONO_ADV
              and (-25 <= y0 <= 5 or y0 < -120 or y1 >= FIRA_CAP - 0.5)):
            kinds.append("text")
        else:
            kinds.append("axis")
    ops = [q for q, k in zip(groups, kinds) if k == "axis"]
    for i, (q, k) in enumerate(zip(groups, kinds)):
        if k == "text" and any(not is_empty(intersect(q, o)) for o in ops):
            kinds[i] = "axis"  # merged with operator ink (e.g. $ ticks in ss04): move together
    return kinds


def _flare_ok(name, g, fira, c):
    """Top flare goes on letter-like glyphs only: every part is a letter, digit, punctuation
    or currency sign. Operators, arrows, shapes (Sm/So), accents and marks stay symmetric."""
    if c not in ("lower", "other") or g.mark:
        return False

    def cat(part):
        us = fira[part].unicodes if part in fira else []
        return unicodedata.category(chr(us[0])) if us else ""

    if g.unicodes:
        cats = [unicodedata.category(chr(g.unicodes[0]))]
    else:
        cats = [cat(part) for part in _parts(name)]
    return all(k.startswith(FLARE_CATS) for k in cats)


# ---------- styling ----------

def _ease(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def band_width(y, s, xh, k=1.0):
    """Sideways growth per side at height y: LOW_W*s*k at the foot, easing (smoothstep) to 0
    over BAND. Same ramp as the Latin core (sans.band_width), so both halves of the family
    carry the same bottom weight."""
    return LOW_W * s * k * (1 - _ease((y - BAND[0] * xh) / ((BAND[1] - BAND[0]) * xh)))


def bottom_weight(p, s, xh, k=1.0):
    """Extra ink toward the baseline, grown sideways only (left, right, into counters).
    The band is cut into BAND_STEPS slices; each slice is sheared by +-w(y), w linear in the
    slice, so straight stems and curves follow the same eased ramp and slices meet exactly.
    Pure x shifts: nothing moves below the glyph's bottom or above the band."""
    if s <= 0 or is_empty(p):
        return p
    _, ymin, _, _ = bounds(p)
    ya, yb = BAND[0] * xh, BAND[1] * xh
    if ymin >= yb:
        return p
    ys = [min(ymin, ya) - 1] + [ya + (yb - ya) * i / BAND_STEPS for i in range(BAND_STEPS + 1)]
    shifted = {t: pathops.Path() for t in (-1.0, -0.5, 0.5, 1.0)}  # half shifts keep thin parts whole
    for a, b in zip(ys, ys[1:]):
        if b <= ymin:
            continue
        piece = intersect(p, rect(-5000, a, 5000, b))
        if is_empty(piece):
            continue
        wa, wb = band_width(a, s, xh, k), band_width(b, s, xh, k)
        for t, q in shifted.items():
            q.addPath(remap(piece, lambda x, y, t=t: (x + t * (wa + (wb - wa) * (y - a) / (b - a)), y)))
    for q in shifted.values():
        if not is_empty(q):
            p = _grow(union, p, q)
    return p


def _bar(p):
    """Thickness of the thinnest horizontal stroke crossed by the vertical line through the middle."""
    x0, _, x1, _ = bounds(p)
    sec = intersect(p, rect((x0 + x1) / 2 - 1, -5000, (x0 + x1) / 2 + 1, 5000))
    return min((c.bounds[3] - c.bounds[1] for c in sec.contours), default=0.0)


def _bar_cap(q, bar):
    """Most vertical growth per side that keeps BAR_GAP between this glyph's parallel bars
    (vertical pockets of near-constant width); no such pockets: no limit."""
    _, pks = pockets(q, horiz=False)
    gaps_ = [min(b - a for _, a, b in pk) for pk in pks
             if len(pk) >= 6 and min(b - a for _, a, b in pk) >= 0.75 * max(b - a for _, a, b in pk)]
    return (min(gaps_) - BAR_GAP * bar) / (2 + 2 * BAR_GAP) if gaps_ else 1e9


def _lift_maps(s, d):
    """Vertical maps for letters that get `d` of vertical growth per side afterwards."""
    xh = xh_target(s)
    return {"other": lambda y: d + y * (C.CAP - 2 * d) / FIRA_CAP,
            "lower": _pwl([(0, d), (FIRA_XH, xh - d), (FIRA_ASC, NEUE_ASC + xh - C.XH - d)])}


def _offset(p, d, keep=0.0):
    """geom.offset -> (path, d applied). Thinning (d < 0, Light) works on the merged outline:
    Fira draws a bar and its stem as overlapping contours, and thin() strokes every contour,
    so the edges buried inside a join were cut out too (white notches round each crossing;
    the letter fell apart). The offset is halved, then dropped, while it would change the
    pieces or the holes (thinning cuts a hairline join, growth joins two pieces or walls in a
    pocket) or, thinning, eat over 40% of the ink (the small letters of control pictures).
    Thinning also leaves each piece of at least `keep` units^2 at least that big (_kept)."""
    base = clean(p)
    t0, a0 = (_topo(base, HOLE_MIN), _holes(base)), _area(base)
    for dd in (d, d / 2):
        try:
            q = thin(base, -dd) if d < 0 else clean(embolden(p, dd))
            if d < 0 and _area(q) > a0:
                q = thin(base, -0.994 * dd)  # skia put ink in (U+E001, Light Italic: the beak filled)
            if d < 0 and keep:
                q = _kept(base, q, -dd, keep)
        except pathops.PathOpsError:
            continue
        if (_topo(q, HOLE_MIN), _holes(q)) == t0 and (d > 0 or _area(q) >= 0.6 * a0) and _sound(q, 0.6 * a0):
            return q, dd
    return p, 0.0


def _kept(base, q, d, keep):
    """q (base thinned by d) with each piece of base of at least `keep` units^2 that q leaves smaller
    thinned by d / 2 instead, or not at all. The callers pass round_safe's own guard (0.25 r^2): it
    erases smaller pieces. Flat Light U+E000: a 1,572-unit sliver thinned by 8 left a 43-unit hairline
    that the rounding erased (3 pieces; 4 at every other weight and in Sans Light)."""
    for c in components(base):
        if _area(c) >= keep and _area(intersect(q, c)) < keep:
            t = thin(c, d / 2)
            q = union(q, t if _area(t) >= keep else c)
    return q


def _vsweep(p, d):
    """Grow ink up and down by d (sideways not at all): thickens bars, leaves stems alone."""
    for t in (-1.0, 1.0):
        p = union(p, translate(p, 0, t * d))
    return p


GAP_STRIPS = 24
POCKET_MIN = 0.25   # a pocket kept through growth/rounding stays at least this x stem wide
BAR_GAP = 0.5       # white between parallel bars (=, ≡) is planned at this x the bar thickness;
                    # rounding takes a little, and the floor to hold is 0.45


def _scan(p, levels, horiz=True):
    """Ink intervals on thin strips across the glyph: per level, sorted (a, b) along the axis.
    One small intersect with a comb of 2-unit strips; no strokes, no stretched coordinates."""
    comb = pathops.Path()
    for v in levels:
        comb.addPath(rect(-5000, v - 1, 5000, v + 1) if horiz else rect(v - 1, -5000, v + 1, 5000))
    rows = [[] for _ in levels]
    try:
        cut = intersect(p, comb)
    except pathops.PathOpsError:
        return None  # skia refused: callers treat the scan as "no evidence"
    for c in cut.contours:
        x0, y0, x1, y1 = c.bounds
        mid, iv = ((y0 + y1) / 2, (x0, x1)) if horiz else ((x0 + x1) / 2, (y0, y1))
        rows[min(range(len(levels)), key=lambda i: abs(levels[i] - mid))].append(iv)
    out = []
    for row in rows:
        merged = []
        for a, b in sorted(row):
            if merged and a <= merged[-1][1] + 0.5:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        out.append(merged)
    return out


def pockets(p, horiz=True, n=GAP_STRIPS):
    """White pockets enclosed by ink on both sides along one axis (left/right when `horiz`,
    else above/below): counters, the notches between a stem and a bowl (ю), crotches.
    Returns (levels, [pocket]); a pocket is its white intervals [(strip, a, b)], linked
    across neighbouring strips where they overlap. One-strip pockets are noise and dropped."""
    if is_empty(p):
        return [], []
    x0, y0, x1, y1 = bounds(p)
    lo, hi = (y0, y1) if horiz else (x0, x1)
    levels = [lo + (hi - lo) * (i + 0.5) / n for i in range(n)]
    rows = _scan(p, levels, horiz)
    if rows is None:
        return levels, []
    whites = [[(a[1], b[0]) for a, b in zip(r, r[1:])] for r in rows]
    found, prev = [], []            # prev: (white interval, pocket) on the strip before
    for i, row in enumerate(whites):
        cur = []
        for a, b in row:
            hit = []
            for (pa, pb), pk in prev:
                if min(b, pb) - max(a, pa) > 0 and not any(pk is h for h in hit):
                    hit.append(pk)
            pk = hit[0] if hit else []
            for other in hit[1:]:   # two pockets that join: merge into the first
                pk.extend(other)
                cur = [(iv, pk if q is other else q) for iv, q in cur]
                prev = [(iv, pk if q is other else q) for iv, q in prev]
                found = [q for q in found if q is not other]
            if not hit:
                found.append(pk)
            pk.append((i, a, b))
            cur.append(((a, b), pk))
        prev = cur
    return levels, [pk for pk in found if len({i for i, _, _ in pk}) >= 2]


def gaps(p, horiz=True):
    """How many enclosed white pockets the glyph has along the axis (see pockets())."""
    return len(pockets(p, horiz)[1])


def lost_pockets(before, after, horiz=True, min_strips=4):
    """Pockets of `before` (at least min_strips strips tall) with no white left in `after`.
    Each path is scanned at its own strips, so a vertical remap between the two is fine."""
    _, pks = pockets(before, horiz)
    levels, _ = pockets(after, horiz)
    rows = _scan(after, levels, horiz) if levels else []
    if not rows:
        return len([pk for pk in pks if len({i for i, _, _ in pk}) >= min_strips])
    whites = [[(a[1], b[0]) for a, b in zip(r, r[1:])] for r in rows]
    lost = 0
    for pk in pks:
        if len({i for i, _, _ in pk}) < min_strips:
            continue
        lost += not any(min(b, wb) - max(a, wa) > 1.0 for i, a, b in pk
                        for j in (i - 1, i, i + 1) if 0 <= j < len(whites) for wa, wb in whites[j])
    return lost


def shut(before, after, horiz=True):
    """Longest run of neighbouring strips (of GAP_STRIPS) on which a white interval of `before`, enclosed along the axis,
    has nothing left in `after`: a notch filled from end to end (the white between the bars of €). lost_pockets counts a
    notch with the white it opens into. `before` is laid over `after` box to box, so a growth or a remap may lie between."""
    if is_empty(before) or is_empty(after):
        return 0
    (x0, y0, x1, y1), (u0, v0, u1, v1) = bounds(before), bounds(after)
    kx, ky = (u1 - u0) / max(x1 - x0, 1.0), (v1 - v0) / max(y1 - y0, 1.0)
    _, pks = pockets(remap(before, lambda x, y: (u0 + (x - x0) * kx, v0 + (y - y0) * ky)), horiz)
    levels, _ = pockets(after, horiz)
    rows = _scan(after, levels, horiz)
    if not rows:
        return 0
    whites = [[(a[1], b[0]) for a, b in zip(r, r[1:])] for r in rows]
    lost = [[] for _ in whites]
    for pk in pks:
        for i, a, b in pk:
            if not any(min(b, wb) - max(a, wa) > 1.0 for j in (i - 1, i, i + 1) if 0 <= j < len(whites) for wa, wb in whites[j]):
                lost[i].append((a, b))
    best, prev = 0, []
    for row in lost:
        prev = [(a, b, 1 + max((n for pa, pb, n in prev if min(b, pb) > max(a, pa)), default=0)) for a, b in row]
        best = max([best] + [n for *_, n in prev])
    return best


def _keeps_gaps(q, sig, horiz=True, need=0.5, min_w=0.0, outer=False):
    """Every pocket of `sig` (= pockets() before the step) is still open in q: on at least
    `need` of its strips, 30% or more of the white is left and at least `min_w` units of it.
    Strips where the pocket was already narrower than min_w (a crotch's tip) don't count
    either way. A step that narrows or shortens a pocket passes; one that fills it or
    leaves a hairline fails. outer: white past the outermost stroke counts as left (an open may
    round off the tip that walled a pocket in; counted as lost, SemiBold ͅ kept three sharp corners)."""
    levels, pks = sig
    if not pks:
        return True
    rows = _scan(q, levels, horiz)
    if rows is None:
        return True
    ends = [(-9e4, -9e4)], [(9e4, 9e4)]
    whites = [[(a[1], b[0]) for a, b in zip(r, r[1:])] for r in ([ends[0] + r + ends[1] for r in rows] if outer else rows)]
    for pk in pks:
        wide = [(i, a, b) for i, a, b in pk if b - a >= min_w] or pk
        ok = sum(any(min(b, wb) - max(a, wa) >= max(0.3 * (b - a), min(b - a - 0.5, min_w))
                     for wa, wb in whites[i]) for i, a, b in wide)
        # of a pocket two or three strips high (the crotch of ч, the corner over ρ's bowl, under the flag of ¹) one may go:
        # the rest is under `need`, and whether the cone and the flare were refused for it was chance (Regular ρ, SemiBold ч
        # and ², Medium ¹ had neither)
        if ok < min(need * len(wide), max(1, len(wide) - 1)):
            return False
    return True


def _area(p):
    return 0.0 if is_empty(p) else abs(clean(p).area)


DAMPING = (1.0, 0.85, 0.7, 0.5, 0.25)  # shares of the growth tried, so that a guard that just refuses it costs little
DAMPED = dict.fromkeys(DAMPING + (0.0,), 0)  # glyphs by the share of cone/band/flare growth they kept
FAILS = {"retried": 0, "kept": 0}  # skia ops that lost ink: fixed by a nudged retry / input kept


def _sound(q, a0, tol=0.01):
    """Op output is trustworthy: rendered area kept (>= 99% of input), and net signed area
    agrees with rendered area (a counter wound like its outer renders filled, area goes UP)."""
    a = _area(q)
    return a >= (1 - tol) * a0 and abs(abs(q.area) - a) <= tol * max(a, 1.0)


def _grow(fn, p, *a):
    """Run an op that can only ADD ink to p. If the result is unsound (skia sometimes drops
    contours or mis-winds a counter), retry once on a simplified copy nudged by ~0.01; else keep p."""
    a0 = _area(p)
    for dx, dy in ((0.0, 0.0), (0.013, 0.007)):
        try:
            src = translate(clean(p), dx, dy) if dx else p
            q = fn(src, *a)
            q = translate(q, -dx, -dy) if dx else q
        except pathops.PathOpsError:
            continue
        if not _sound(q, a0):
            q = clean(q)  # a mis-wound but correctly filled result: simplifying rewinds it
        if _sound(q, a0):
            FAILS["retried"] += bool(dx)
            return q
    FAILS["kept"] += 1
    return p


def _shape(p):
    """(pieces, holes) from HOLE_MIN up, of any path."""
    q = clean(p)
    return _topo(q, HOLE_MIN) - _holes(q), _holes(q)


def _apart(fn, p, gap, *a):
    """fn(p, *a), a growth step, run piece by piece: the growth of one piece stops `gap` short
    of every other piece, so what the source keeps apart stays apart (an accent over its
    letter, the cross inside ⊠) while the rest of the glyph still gets the full growth.
    None for a one-piece glyph, a crowd of pieces, or when skia fails."""
    parts = sorted(components(p), key=lambda c: -_area(c))
    if not 2 <= len(parts) <= 8:
        return None
    try:
        done = []
        for i, part in enumerate(parts):
            g = _grow(fn, part, *a)
            if g is not part:
                rest = pathops.Path()
                for o in done + parts[i + 1:]:
                    rest.addPath(o)
                g = union(part, difference(g, embolden(rest, gap)))
            done.append(g)
        out = done[0]
        for g in done[1:]:
            out = union(out, g)
        return out
    except pathops.PathOpsError:
        return None


JUMP = 3


def jump(before, after, low, horiz=True, ink=False):
    """Has `after` lost a notch of `before` (`ink`: a limb) that low(), the drawing one weight lighter, has? A run of JUMP or
    more neighbouring strips (of GAP_STRIPS) on which under 30% of the white enclosed along the axis (the stroke) is left,
    where low(), laid over `before` box to box, has half of it. Whether a close fills a notch between near-parallel edges
    (⌧'s cross at SemiBold, the bars of ⇞ at Bold) or an open eats a limb (the bar of Ұ at Bold) hangs on a unit more or less
    than its diameter; _keeps_gaps counts by pocket, and whites that meet at one strip are one pocket."""
    if is_empty(before) or is_empty(after):
        return False
    x0, y0, x1, y1 = bounds(before)
    lo, hi = (y0, y1) if horiz else (x0, x1)
    levels = [lo + (hi - lo) * (i + 0.5) / GAP_STRIPS for i in range(GAP_STRIPS)]

    def read(p):
        rows = _scan(p, levels, horiz)
        return rows if rows is None or ink else [[(u[1], v[0]) for u, v in zip(r, r[1:])] for r in rows]

    def lost(rows):
        """Is there a run of JUMP strips among these intervals (per strip)?"""
        prev = []
        for row in rows:
            prev = [(a, b, 1 + max((n for u, v, n in prev if min(b, v) > max(a, u)), default=0)) for a, b in row]
            if any(n >= JUMP for *_, n in prev):
                return True
        return False

    was, now = read(before), read(after)
    if was is None or now is None:
        return False
    gone = [[(a, b) for a, b in r if not any(min(b, d) - max(a, c) >= 0.3 * (b - a) for c, d in q)] for r, q in zip(was, now)]
    if not lost(gone):
        return False
    q = low()
    if is_empty(q):
        return False
    u0, v0, u1, v1 = bounds(q)
    light = read(remap(q, lambda x, y: (x0 + (x - u0) * (x1 - x0) / max(u1 - u0, 1.0), y0 + (y - v0) * (y1 - y0) / max(v1 - v0, 1.0))))
    return light is not None and lost([[(a, b) for a, b in r if any(min(b, d) - max(a, c) >= 0.5 * (b - a) for c, d in q)]
                                       for r, q in zip(gone, light)])


def _topo(p, tiny):
    """Contour count ignoring slivers smaller than `tiny` area."""
    return sum(1 for c in p.contours if abs(c.area) > tiny)


HOLE_MIN = 20.0  # units^2; the topology audit counts holes from 30 up


def _holes(p):
    """Enclosed holes of an overlap-free path. The strip scan in pockets() cannot see a hole
    that growth makes by joining two pieces round a white patch (accent to accent, ⊠'s cross
    to its box), and the contour count stays the same there: 2 outers -> 1 outer + 1 hole."""
    cs = list(p.contours)
    if not cs:
        return 0
    outer = max(cs, key=lambda c: abs(c.area)).clockwise
    return sum(c.clockwise != outer and abs(c.area) >= HOLE_MIN for c in cs)


def _tidy(p):
    """Overlap-free copy without zero-area slivers. thin() strokes every contour it is given,
    so a sliver costs a disc of ink: the Light thinning leaves 5.6-unit fillets in the joins,
    the close's embolden folds each into a sliver contour, and the erode then bit a round
    notch into the stem beside the join instead of rounding it (Light P, J, к, ж, л)."""
    return _drop(clean(p), 0.5)


def _drop(p, min_area):
    """p without contours smaller than min_area."""
    out = pathops.Path()
    for c in p.contours:
        if abs(c.area) >= min_area:
            c.draw(out.getPen())
    return out


def _morph(p, r, grow_first):
    """Close (grow_first) or open by r. Ink-adding steps are area-guarded; a close
    that comes out smaller than its input is treated as a skia failure (None)."""
    for rr in (r, r * 0.93):  # skia ops occasionally fail on near-degenerate input; nudge r once
        try:
            if grow_first:
                e = _grow(embolden, p, rr)
                q = thin(_tidy(e), rr) if e is not p else None
                # a close rounds joins, it never adds corners: more sharp corners than before
                # is the erode biting a disc out at a degenerate spot of the grown outline
                # (Light J's tail). Unioning the input back is no cure: skia misfires on
                # near-coincident outlines (it fattened Regular o by 22 units on one side).
                if q is not None and sharp_corners(q) > sharp_corners(p):
                    continue
                if q is not None and _sound(q, _area(p)):
                    return q
            else:
                t = _tidy(thin(p, rr))
                q = _grow(embolden, t, rr) if not is_empty(t) else None
                if q is not None and q is not t:
                    return q
        except pathops.PathOpsError:
            pass
    return None


CLOT = 1.33           # a close leaves no spot more than this x as thick as the thickest one before it


def thickest(p, top=320.0):
    """Diameter of the largest circle of ink in p, to about 2 units."""
    lo, hi = 0.0, top / 2
    while hi - lo > 1.0:
        r = (lo + hi) / 2
        lo, hi = (r, hi) if _core(p, r) else (lo, r)
    return 2 * lo


def _core(p, r):
    """Is there ink more than r from every edge? skia leaves specks (ink under 10 units^2 is none), now and then nothing
    at all (SemiBold Д: a no is asked again of a nudged copy), and has handed the shape back whole (ѝ: ink nearer than r
    to the box is no core)."""
    for dx, dy in ((0.0, 0.0), (0.37, 0.23), (-0.21, 0.53)):
        try:
            q = _drop(clean(thin(translate(p, dx, dy) if dx else p, r)), 10.0)
        except pathops.PathOpsError:
            continue
        if not is_empty(q):
            (x0, y0, x1, y1), (u0, v0, u1, v1) = bounds(p), bounds(q)
            if min(u0 - x0, v0 - y0, x1 - u1, y1 - v1) > r - 1.5:
                return True
    return False


LAST_R = [0.0, 0.0]   # radius the last round_safe call applied: [open, close]; 0 = step skipped
LAST_SHORT = [0.0]    # ink the last round_safe's close left out by shrinking its radius (the fillets
                      # of a hatched or framed glyph: Bold ▥ had 3% less ink than SemiBold)


def round_safe(p, r, g0=((), ()), r_min=4.0, min_w=0.0, low=None):
    """Open (rounds convex corners), then close (rounds concave ones), each by up to r.
    Each step shrinks its radius (x0.7) while it would change topology (erase a thin part,
    fill a narrow gap), lose >5% or add >12% of the area; the close also must keep every
    enclosed gap (g0 = pockets() before growth) and must not clot: a notch between near-parallel
    edges, narrower than the fillets on its two sides, fills from end to end, and which weights it
    does that at is chance (ю at Medium, Ҝ at Regular and Medium, ŧ at Bold). low(): this glyph one
    weight lighter; a step must not take a notch or a limb that one has kept (jump). Below r_min the
    step is skipped."""
    if r <= 0 or is_empty(p):
        return p
    base = clean(p)
    # h0, p0: holes and pieces counted from HOLE_MIN up. `tiny` forgives a lost sliver, but an
    # open that cuts a terminal's tip off (Bold c) leaves a speck below `tiny`: a new piece
    n0, h0, p0 = _topo(base, 0.25 * r * r), _holes(base), _topo(base, HOLE_MIN)
    gv = pockets(base, horiz=False)  # white between bars (=, E): a close must not fill it either
    radius, short = [0.0, 0.0], 0.0  # LAST_R and LAST_SHORT are set at the end: low() comes through here too
    for grow_first in (False, True):
        if grow_first and not _keeps_gaps(base, g0, need=0.5, min_w=min_w):
            g0 = pockets(base)  # the open has rounded the tip off that walled one in: the close keeps what there is now
        rr, a0, full, thick = r, _area(base), 0.0, None
        while rr >= r_min:
            q = _morph(base, rr, grow_first)
            q = clean(q) if q is not None else None   # winding fixed: _holes reads holes off the winding
            a1 = _area(q) if q is not None else 0.0
            clot = False
            if grow_first and q is not None and a1 - a0 > 0.9 * rr * rr:  # less ink than that fills no notch
                thick = thick or thickest(base)
                clot = _core(q, CLOT * thick / 2)
            # an open can only remove ink: a result with more ink is a skia misfire (it once
            # filled Bold Ю's notch with a wedge), so the open has an area ceiling too
            took = low is not None and q is not None and any(jump(base, q, low, horiz, not grow_first) for horiz in (True, False))
            if (q is not None and not clot and not took and _topo(q, 0.25 * r * r) == n0 and _holes(q) == h0 and _topo(q, HOLE_MIN) <= p0
                    and 0.95 * a0 <= a1 <= (1.12 if grow_first else 1.002) * a0
                    and abs(abs(q.area) - a1) <= 0.01 * a1 and _keeps_gaps(q, g0, need=0.5, min_w=min_w, outer=not grow_first)
                    and (not grow_first or _keeps_gaps(q, gv, horiz=False, need=0.5, min_w=min_w))):
                base = q
                radius[grow_first] = rr
                break
            if grow_first and rr == r and a1 >= a0:
                full = a1   # what the refused full-radius close had (more than 12% more, Bold ▥)
            rr *= 0.7
        if grow_first:
            short = max(0.0, full - _area(base))
    LAST_R[:], LAST_SHORT[0] = radius, short
    return base


class _SegPen(BasePen):
    """Collects per-contour (start tangent, end tangent) of each segment."""

    def __init__(self, min_seg):
        super().__init__(None)
        self.min_seg, self.contours, self.segs = min_seg, [], []

    def _seg(self, *pts):
        a, z = self._getCurrentPoint(), pts[-1]
        ok = [q for q in pts if math.dist(q, a) >= self.min_seg / 4]
        if math.dist(a, z) < self.min_seg or not ok:
            return
        last = next((q for q in reversed([a, *pts[:-1]]) if math.dist(q, z) >= self.min_seg / 4), a)
        self.segs.append(((ok[0][0] - a[0], ok[0][1] - a[1]), (z[0] - last[0], z[1] - last[1])))

    def _moveTo(self, p):
        self.start = p
    def _lineTo(self, p): self._seg(p)
    def _curveToOne(self, a, b, c): self._seg(a, b, c)
    def _qCurveToOne(self, a, b): self._seg(a, b)

    def _closePath(self):
        self._seg(self.start)
        self.contours.append(self.segs)
        self.segs = []
    _endPath = _closePath


def sharp_corners(p, max_angle=100.0, min_seg=2.0):
    """Count on-curve joints whose interior angle is < max_angle (convex and concave)."""
    pen = _SegPen(min_seg)
    p.draw(pen)
    n = 0
    for segs in pen.contours:
        for (_, u), (v, _) in zip(segs, segs[1:] + segs[:1]):
            cos = (u[0] * v[0] + u[1] * v[1]) / (math.hypot(*u) * math.hypot(*v))
            n += 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos)))) < max_angle
    return n


# ---------- main ----------

def latin_stem(weight, s):
    """The Latin core's mid `l` stem (config.stem): base look 77*r, Dyslexic at s >= 1,
    the flat Slab base at s <= 0."""
    return C.stem(weight, s >= 1, flat=s <= 0)


def plan(weight, s, target_stem=None):
    """(per-weight scale, stem to match, Fira wght). `target_stem` is ignored: the stem
    follows the new base (config.BASE) or Dyslexic, not the old config.stem()."""
    k_w = C.NEUE_STEM[weight] / C.NEUE_STEM["Regular"]
    eff = latin_stem(weight, s)
    return k_w, eff, pick_wght(eff)


WEIGHTS = tuple(C.NEUE_STEM)  # Light .. Bold: the order of the ink floor (_styled)
FLOOR = 0.99  # a glyph held back at one weight keeps at least this share of its ink one weight lighter
FLOORED = {}  # (weight, s) -> glyphs that took the drawing one weight lighter, or the union with it


@lru_cache(maxsize=None)
def _reference():
    """(glyph classes, tile edges) read once off Fira at wght 400. Read off each weight's own
    outline they flipped where a glyph's ink crossed a limit: ⟸ ⟹ « » sat on the math axis up to
    Medium and were letters from SemiBold on (another size and height); Bold Ӽ ends at x 590.4,
    within half a unit of a cell line, and lost its lift and flare as a tile. A join to the next
    cell is at the same place at every weight."""
    src = glyphs.fira(400.0)
    run = 0.5 * l_stem(src)

    def letter(n, g):  # Д Ъ Љ Њ Ѣ Ҵ ҵ Ԋ end on a cell line by chance: as tiles they had no flare, at some weights no lift
        g = g if g.unicodes else src.get(n.split(".")[0], g)
        return bool(g.unicodes) and unicodedata.category(chr(g.unicodes[0]))[0] == "L"
    return _classify(src), {n: tuple(tile_edges(g.path, run)) for n, g in src.items() if not is_empty(g.path) and not letter(n, g)}


@lru_cache(maxsize=None)
def _setup(weight, s):
    """What fira_glyphs draws one weight with (cached: the weight above reads it for its floor)."""
    k_w, eff, wght = plan(weight, s)
    src = glyphs.fira(wght)
    want = eff * NEUE_LHO
    if wght > 300:  # Fira's o is relatively heavier than Neue's: match the l/H/o mean, not l alone
        wght = pick_wght(eff * NEUE_LHO * l_stem(src) / lho_stem(src))
        src = glyphs.fira(wght)
    delta = (want - lho_stem(src)) / 2               # thin below wght 300; mops up table error
    if abs(delta) < 0.75:
        delta = 0.0
    # operator stroke boost: CC bar thickness (Neue hyphen + this weight's embolden) minus
    # what Fira's bar keeps after the vertical scale. Per side.
    neue = glyphs.neue(weight, False)
    hy = neue[neue.by_unicode()[0x2D]].bounds
    fy = src[src.by_unicode()[0x2D]].bounds
    # `=`: the white between its bars must stay >= BAR_GAP x the bar. With growth g per side the
    # bar is T + 2g and the gap G - 2g, so g <= (G - BAR_GAP*T) / (2 + 2*BAR_GAP). Unscaled here.
    eb = [v for iv in _scan(src[src.by_unicode()[0x3D]].path, [300.0], horiz=False)[0] for v in iv]
    # Letters: Fira's crossbars are ~20% thinner than its stems; Neue is monoline. `lift` is
    # the vertical-only growth per side that brings H's bar to the Latin H's bar, and the
    # vertical maps squeeze by the same amount so cap, x-height and baseline don't move.
    hb_cc = _bar(neue[neue.by_unicode()[0x48]].path) + eff - C.NEUE_STEM[weight]
    hb_fira = _bar(src[src.by_unicode()[0x48]].path)
    return SimpleNamespace(
        s=s, k_w=k_w, eff=eff, wght=wght, src=src, delta=delta,
        sharp_src=glyphs.fira(300.0) if wght == 300 else src,  # exempt glyphs: never thinned
        xh=xh_target(s), maps=_maps(s), r=ROUND_K * eff, cls=_reference()[0], min_run=0.5 * l_stem(src),
        keep=0.25 * (ROUND_K * eff) ** 2,  # thinning leaves a piece this big (round_safe's guard: it erases smaller)
        moat=POCKET_MIN * eff,   # white kept between pieces that a growth step would join
        bar_cc=hy[3] - hy[1] + eff - C.NEUE_STEM[weight], bar_fira=fy[3] - fy[1], stem_fira=l_stem(src),
        eq_cap=((eb[2] - eb[1]) - BAR_GAP * (eb[1] - eb[0])) / (2 + 2 * BAR_GAP) if len(eb) >= 4 else 1e9,
        lift=max(0.0, (hb_cc - hb_fira * C.CAP / FIRA_CAP) / (2 * (1 - hb_fira / FIRA_CAP))),
        # top_flare leaves ink groups under 2.2 stems alone (dots, accents); a group between 2.2 of
        # Regular's stem and 2.2 of this one is flared at Regular but not here (Bold ʼ, SemiBold caron.alt)
        short=(2.2 * latin_stem("Regular", s), 2.2 * eff))


def _restyle(st, n, low=None):
    """Glyph n drawn at one weight (low(): its drawing one weight lighter) -> (path, |area| before bottom weight and rounding, share of
    the corner radius applied (open, close), held, ok, joins). held: a step gave ink up to keep a
    gap, a counter or the pieces (lift or cone/flare damped, an operator offset halved, the close
    shrunk at a cost over 1 - FLOOR of the ink), or a group too short for this weight's flare that
    Regular flares. ok(q): q may stand for the result (this weight's gaps, shape and joins)."""
    g, c, s, eff, delta, lift, maps = st.src[n], st.cls[n], st.s, st.eff, st.delta, st.lift, st.maps
    p = g.path
    ref = _reference()[1].get(n, ())
    edges = [(side, v) for side, v in tile_edges(p, st.min_run) if any(side == a and abs(v - b) < 0.5 for a, b in ref)]
    vt = any(e in "bt" for e, _ in edges)
    lig, parts = _is_lig(n), set(_parts(n))
    sx, sy = (PLUS_SCALE if parts == {"plus"} else OP_SCALE) if c == "axis" else (1.0, 1.0)
    if edges:
        sx = 1.0  # joins to neighbour cells must stay put
    cx = C.MONO_ADV - C.MONO_ADV / 2 * len(_parts(n)) if lig else g.adv / 2
    if c == "axis" and lig and (vt or parts & TEXT_PARTS):
        groups = _groups(p)
        kinds = _group_kinds(groups, vt, bool(parts & TEXT_PARTS))
    else:
        groups, kinds = [p], ["vtile" if vt else c]
    line = maps["vtile"]
    medges = [(side, line(v) if side in "bt" else v) for side, v in edges]
    acc, held = None, False
    for q, kind in zip(groups, kinds):
        gb = bounds(q)
        mine = [m for (side, v), m in zip(edges, medges) if abs(gb["lbrt".index(side)] - v) < 0.5]
        if kind == "axis":
            q = remap(q, lambda x, y: (cx + (x - cx) * sx, NEUE_AXIS + (y - FIRA_AXIS) * sy))
            # Fira's bars are thinner than its stems and Neue is monoline: stems get `d`
            # all round, bars the rest as a vertical-only sweep
            grow_v = (st.bar_cc - st.bar_fira * sy) / 2    # per side, to reach the Latin bar
            cap = st.eq_cap * sy                           # same on every piece of a run and on `equal`
            if not edges:                                  # tighter bar stacks (≡, ===): their own gap rules
                cap = min(cap, _bar_cap(q, st.bar_fira * sy))
            grow_v = min(grow_v, max(cap, 0.0))
            d = min((eff - st.stem_fira * sx) / 2, grow_v)
            up = max(0.0, grow_v - d)
        elif kind in ("lower", "other") and not edges and not g.mark and lift - delta >= 0.75:
            raw, q = q, None
            for d_up in (lift, lift / 2):   # thicker bars, unless that closes e's eye or a gap between bars
                f = _lift_maps(s, d_up)[kind]
                t = remap(raw, lambda x, y: (x, f(y)))
                t, dl = _offset(t, delta, st.keep) if abs(delta) >= 0.75 else (t, 0.0)
                # the sweep also undoes the height the stem offset took (Light) or added
                gt, sh = pockets(t, horiz=False), _shape(t)
                for t2 in (_grow(_vsweep, t, max(0.0, d_up - dl)),
                           lambda: _apart(_vsweep, t, st.moat, max(0.0, d_up - dl))):
                    t2 = t2() if callable(t2) else t2   # piece by piece only if the plain sweep joins pieces
                    if (t2 is not None and t2 is not t and _keeps_gaps(t2, gt, horiz=False)
                            and _shape(t2) == sh):
                        q = t2
                        break
                if q is not None:
                    held = held or d_up < lift
                    break
            if q is None:
                held = True
                f = maps[kind]
                q = remap(raw, lambda x, y: (x, f(y)))
                q = _offset(q, delta, st.keep)[0] if abs(delta) >= 0.75 else q
            acc = q if acc is None else _grow(union, acc, q)
            continue
        else:
            f, dx = maps[kind], ((gb[0] + gb[2]) / 2 - cx) * (sx - 1)
            q = remap(q, lambda x, y: (x + dx, f(y)))
            d, up = delta, 0.0
        if mine:
            q = _extrude(q, mine)
        if abs(d) >= 0.75:
            q, dd = _offset(q, d, st.keep)
            held = held or abs(dd) < abs(d)
        if up >= 0.75:
            q = _grow(_vsweep, q, up)
        acc = q if acc is None else _grow(union, acc, q)
    p = acc
    box = None
    if medges:
        box = [-5000, -5000, 5000, 5000]
        for side, v in medges:
            box["lbrt".index(side)] = v
        box = rect(*box)
    pre = _area(intersect(p, box) if box else p)
    g0, s0 = pockets(p), _shape(p)

    def fits(q):
        return (q is not None and _keeps_gaps(q, g0, need=0.75, min_w=POCKET_MIN * eff)
                and _shape(q) == s0)

    def leaves(q):  # pockets narrower than min_w count nothing in fits(): the slit beside Bold ⊮'s slash was grown shut
        return low is None or not jump(p, q, low)

    if "vtile" not in kinds and s > 0:  # s <= 0 is the flat Slab base: no bottom growth, no flare
        flare = not edges and _flare_ok(n, g, st.src, c)

        def grown(q, m):
            if s >= 1:   # Dyslexic keeps the bulb bands; the base look has the soft cone
                q = bottom_weight(q, C.band_s(s), st.xh, st.k_w * m)
            else:
                q = _grow(cone, q, st.xh, C.BASE["cone"] * st.k_w * m, C.BASE["cone_top"])
            return _grow(top_flare, q, C.top_s(s), st.xh, st.k_w * m, eff) if flare else q

        for m in DAMPING:               # damp the sideways growth where it would fill a gap (Bold ю)
            q = grown(p, m)
            if not (fits(q) and leaves(q)):  # it joins pieces or walls in a pocket: grow piece by piece
                q = _apart(grown, p, st.moat, m)
            if fits(q) and leaves(q):
                p = q
                DAMPED[m] += 1
                break
        else:
            m = 0.0
            DAMPED[0.0] += 1
        held = held or m < 1.0 or (flare and any(st.short[0] <= b[3] - b[1] < st.short[1] for b in map(bounds, components(p))))
    r = st.r
    p = round_safe(p, r, g0, r_min=min(4.0, 0.12 * eff), min_w=POCKET_MIN * eff, low=low)
    held = held or LAST_SHORT[0] > (1 - FLOOR) * _area(p)
    rr = (LAST_R[0] / r, LAST_R[1] / r)
    if box:
        p = intersect(p, box)
    # specks the ops leave behind (0-17 units^2): invisible here, but the italic stage's
    # embolden grew them into counted pieces (Bold Italic xi, Abkhasian che)
    p = _drop(p, HOLE_MIN)
    joins = [v + 0.5 if side == "l" else v - 0.5 for side, v in edges if side in "lr"]  # to the next cell
    at = _scan(p, joins, horiz=False) if joins else []

    def ok(q):
        """q may stand for p: this weight's gaps and shape, and the same ink where it joins the next cell."""
        if not fits(q):
            return False
        cut = _scan(q, joins, horiz=False) if joins else []
        return cut is not None and at is not None and all(
            len(a) == len(b) and all(abs(u - v) <= 0.5 for x, y in zip(a, b) for u, v in zip(x, y)) for a, b in zip(cut, at))
    return p, pre, rr, held, ok, bool(joins)


def _raised(st, n):
    """The superscript that subscript n is a lowered copy of (Fira sets ⁵ and ₅ from one part), or None. The subscript is
    drawn as that one, lowered: the bottom growth is for feet on the baseline, and below it the whole figure counted as
    one (₁ up to 37% more ink than ¹; none in the Dyslexic and Slab families, which start from the flat base)."""
    us = st.src[n].unicodes
    name = unicodedata.name(chr(us[0]), "") if us else ""
    if not name.startswith("SUBSCRIPT "):
        return None
    up = st.src.by_unicode().get(ord(unicodedata.lookup("SUPER" + name[3:])))
    return up if up and [c[0] for c in st.src[up].components] == [c[0] for c in st.src[n].components] else None


@lru_cache(maxsize=None)
def _styled(weight, s, n):
    """Glyph n as fira_glyphs(weight, s) draws it: (path, |area| before bottom weight and
    rounding, round share). Ink never falls from one weight to the next by more than 1 - FLOOR:
    a glyph that a guard held back (a gap or a counter at the limit, so the cone, the flare or
    the lift was refused here and granted one weight lighter) or whose Fira outline has less ink
    at this wght gets its drawing one weight lighter added outside its own filled outline (its
    counters stay as this weight drew them; a plain union kept only the white both share), if
    that keeps this weight's gaps, shape and joins to the next cell and reaches the floor; else
    it takes the lighter drawing as it is. In flat Bold (s <= 0), the input of every Slab weight,
    which the Slab families grow much further, the result must also leave each gap they can
    shut as this weight drew it (within NARROW): a mouth the floor had narrowed (⅜ ⅝ ⅞) shut
    into a slit there; such a glyph stays as drawn, and the floored drawing is handed back as
    the fourth value: the Dyslexic families take it (dyslexic_floor). Nor does a glyph take ink from a lighter
    drawing of other pieces or holes: Fira's two cv30 || bars cross near wght 466 (one bar at
    SemiBold, two at Medium), and Medium's bars made SemiBold's join its hyphen in a later
    stage. Each weight still guards itself."""
    st = _setup(weight, s)
    up = _raised(st, n)
    if up:
        p, pre, rr, alt = _styled(weight, s, up)
        f = _lift_maps(s, st.lift)["other"]
        dy = f(bounds(st.src[n].path)[1]) - f(bounds(st.src[up].path)[1])
        return translate(p, 0, dy), pre, rr, None if alt is None else translate(alt, 0, dy)
    i = WEIGHTS.index(weight)
    p, pre, rr, held, ok, tiles = _restyle(st, n, (lambda: _styled(WEIGHTS[i - 1], s, n)[0]) if i else None)
    alt = None
    if i:
        lo = _setup(WEIGHTS[i - 1], s)
        if held or _area(st.src[n].path) < _area(lo.src[n].path):
            low = _styled(WEIGHTS[i - 1], s, n)[0]
            if _area(p) < FLOOR * _area(low) and _shape(low) == _shape(p):  # not another structure (cv30 ||)
                u = _grow(lambda q: union(q, difference(low, _filled(q))), p)
                u = _drop(clean(u), HOLE_MIN) if u is not p else None
                got = u if ok(u) and _area(u) >= FLOOR * _area(low) else low if ok(low) or not tiles else None
                if s <= 0 and weight == WEIGHTS[-1] and got is not None and _narrows(got, p):
                    got, alt = None, got
                if got is not None:
                    p = got
                    FLOORED.setdefault((weight, s), []).append(n)
    return p, pre, rr, alt


def dyslexic_floor(weight, s):
    """{name: path}: the floored drawings flat Bold's gap rule kept from the Slab families (see
    _styled). The Dyslexic families show flat Bold's Fira symbols as they are (dyslexic.py keeps
    them) and grow them no further, so they take these (family._dys_base): ⅗ ⅜ ⅝ ⅞ U+E000 U+E001
    then keep the ink of SemiBold (␇ ␈ are drawn from letters in the base, compose.recompose: these
    do not apply there). Empty for every other weight and base."""
    fira_glyphs(weight, s)  # fills the per-glyph cache
    st = _setup(weight, s)
    return {n: alt for n, g in st.src.items() if st.cls[n] != "exempt" and not is_empty(g.path)
            for alt in [_styled(weight, s, n)[3]] if alt is not None}


NARROW = 4.0  # units an open gap of flat Bold (the Slab input) may lose to the ink floor
# gaps the Slab growth can shut: its Bold growth across a gap, plus the audit's slit width (2 x unweld.TIGHT)
SHUTS = C.SLAB["stem"]["Bold"] - C.stem("Bold", flat=True) * C.SLAB["width"] + 8.0


def _narrows(q, p):
    """q takes more than NARROW units off an open white run of p (left/right or above/below)
    narrower than SHUTS."""
    for horiz in (True, False):
        levels, pks = pockets(p, horiz)
        rows = _scan(q, levels, horiz) if pks else []
        if rows is None:
            return True  # skia refused: no evidence the gaps are kept
        for pk in pks:
            for i, a, b in pk:
                if b - a >= SHUTS:
                    continue
                left = max((min(b, wb) - max(a, wa) for wa, wb in zip([r[1] for r in rows[i]], [r[0] for r in rows[i][1:]])),
                           default=0.0)
                if left < b - a - NARROW:
                    return True
    return False


def _filled(p):
    """p with its holes filled: its outer contours only."""
    q = clean(p)
    cs = list(q.contours)
    out = pathops.Path()
    if cs:
        outer = max(cs, key=lambda c: abs(c.area)).clockwise
        for c in cs:
            if c.clockwise == outer:
                c.draw(out.getPen())
    return clean(out)


@lru_cache(maxsize=None)
def fira_glyphs(weight, s, target_stem=None):
    st = _setup(weight, s)
    out, pre_area, round_r = GlyphSet(), {}, {}
    for n, g in st.src.items():
        if st.cls[n] == "exempt":
            f = st.maps["exempt"]
            out[n] = st.sharp_src[n].with_(path=remap(st.sharp_src[n].path, lambda x, y: (x, f(y))))
        elif is_empty(g.path):
            out[n] = g
        else:
            p, pre_area[n], round_r[n] = _styled(weight, s, n)[:3]
            out[n] = g.with_(path=p)
    out.order = list(st.src.order)
    out.fira_wght, out.fira_delta = st.wght, st.delta  # provenance for proofs/tests
    out.pre_area = pre_area                             # |area| before bottom weight + rounding
    out.round_r = round_r                               # share of the corner radius applied: (open, close)
    return out


# ---------- self-check + proofs ----------

CATS = {
    "arrows": [*range(0x2190, 0x21FF + 1), *range(0x27F0, 0x27FF + 1), *range(0x2B00, 0x2B0F + 1)],
    "math": [*range(0x2200, 0x22FF + 1), 0xB1, 0xD7, 0xF7],
    "greek": [*range(0x391, 0x3A9 + 1), *range(0x3B1, 0x3C9 + 1)],
    "cyrillic": [*range(0x410, 0x44F + 1), *range(0x450, 0x45F + 1)],
    "currency": [*range(0x20A0, 0x20C0 + 1), 0x24, 0xA2, 0xA3, 0xA5],
    "box": [*range(0x2500, 0x259F + 1), *range(0xE0B0, 0xE0B3 + 1), *range(0x2800, 0x2810)],
}
SAMPLES = {
    "arrows": "←↑→↓↔↕⇐⇒⇔⟵⟶⟹",
    "math": "∀∂∃∅∇∈∉∑−∘√∞∧∨∩∪∫≈≠≡≤≥⊂⊃⊕⊗",
    "greek": "Ηλεκτρονικός υπολογιστής ΑΒΓΔ αβγδ",
    "cyrillic": "Съешь же ещё этих мягких булок",
    "currency": "€£¥₹₽₿$¢",
    "box": "┌─┬─┐│█▓▒░│└─┴─┘",
}


def _wide(gs, names):
    """Proof helper: ligature glyphs draw leftward over earlier cells; shift them into view."""
    out = GlyphSet()
    for n in names:
        x0 = min(0.0, bounds(gs[n].path)[0])
        cells = math.ceil(-x0 / C.MONO_ADV - 1e-6)
        out[n] = gs[n].with_(path=translate(gs[n].path, cells * C.MONO_ADV), adv=gs[n].adv + cells * C.MONO_ADV)
    return out


SPECIMEN = [
    ("Latin (Neue-derived, sans.latin_core)", "Hamburgefonstiv jazz 0123456789"),
    ("Greek", "Ηλεκτρονικός υπολογιστής ΑΒΓΔΕΖΗΘ"),
    ("Greek", "ΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ αβγδεζηθικλμνξοπρστυφχψω"),
    ("Cyrillic", "Съешь же ещё этих мягких булок"),
    ("Cyrillic", "АБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"),
    ("Cyrillic", "абвгдежзийклмнопрстуфхцчшщъыьэюя"),
    ("Latin | Greek | Cyrillic lookalikes", "HΗН nηп oοо pρр TΤТ EΕЕ KΚК aа eе cс xх yу MΜМ"),
    ("Symbols", "←↑→↓↔ ∀∂∃∅∇∈∑∏√∞∫≈≠≡≤≥ €£¥₹₽₿ ±×÷−+=<>~"),
]
SPEC_LIGS = ["hyphen_greater", "equal_greater", "less_hyphen", "equal_equal", "equal_equal_equal", "exclam_equal",
             "less_equal", "greater_equal", "plus_plus", "plus_plus_plus", "less_exclam_hyphen_hyphen",
             "question_equal", "numbersign_equal", "less_dollar_greater", "period_period_equal", "colon_equal",
             "less_bar_greater", "bar_greater", "less_slash_greater", "slash_slash", "asterisk_asterisk",
             "ampersand_ampersand", "bar_bar", "w_w_w", "less_asciitilde", "hyphen_hyphen_greater"]
SPEC_SEQS = [["equal_start.seq", "equal_middle.seq", "bar_equal_middle.seq", "equal_middle.seq", "greater_equal_end.seq"],
             ["less_hyphen_start.seq", "hyphen_middle.seq", "bar_hyphen_middle.seq", "hyphen_middle.seq", "hyphen_end.seq"],
             ["equal_start.seq", "bar_equal_middle.seq.cv30", "bar_bar_equal_middle.seq.cv30", "equal_end.seq"],
             ["hyphen_start.seq", "bar_hyphen_middle.seq.cv30", "bar_bar_hyphen_middle.seq.cv30", "hyphen_end.seq"],
             ["exclam_equal_middle.seq", "equal_middle.seq", "slash_equal_middle.seq", "equal_end.seq"]]


def _latin_ref(weight, s):
    """The Latin core the specimen sets the Fira glyphs beside."""
    from . import sans
    return sans.latin_core(weight, False, s, (C.DYS_EMBOLDEN if s >= 1 else C.SANS_EMBOLDEN)[weight])


def specimen(weight, s, px=130):
    """Big-type page: Fira-derived Greek, Cyrillic, symbols and ligatures beside the Latin core."""
    from fontTools.pens.svgPathPen import SVGPathPen
    from . import proof, sans
    cc = fira_glyphs(weight, s)
    lat = _latin_ref(weight, s)
    cm, lm = cc.by_unicode(), lat.by_unicode()
    top, bottom, xh = 1000, 300, xh_target(s)

    def d(path):
        pen = SVGPathPen(None)
        path.draw(pen)
        return pen.getCommands()

    def line(items):
        """items: (GlyphSet, name, cells drawn leftward before the glyph's own cell)."""
        parts, x = [], 0.0
        for gs, n, back in items:
            g = gs[n]
            x += back * C.MONO_ADV
            if not is_empty(g.path):
                parts.append(f'<path transform="translate({x:.1f},0) scale(1,-1)" d="{d(g.path)}"/>')
            x += g.adv
        guides = "".join(f'<line x1="0" x2="{x:.0f}" y1="{-y:.0f}" y2="{-y:.0f}"/>' for y in (0, xh, C.CAP))
        h = px * (top + bottom) / C.UPM
        return (f'<svg viewBox="0 {-top} {max(x, 1):.0f} {top + bottom}" height="{h:.0f}" '
                f'width="{h * x / (top + bottom):.0f}"><g class="guides">{guides}</g>{"".join(parts)}</svg>')

    rows = []
    for label, text in SPECIMEN:
        items = []
        for ch in text:
            u = ord(ch)
            if u in lm and not (0x370 <= u <= 0x52F):
                items.append((lat, lm[u], 0))
            elif u in cm:
                items.append((cc, cm[u], 0))
            elif ch == " ":
                items.append((cc, "space", 0))
        rows.append((label, line(items)))
    for i in range(0, len(SPEC_LIGS), 9):
        names = [f"{n}.liga" for n in SPEC_LIGS[i:i + 9] if f"{n}.liga" in cc]
        items = []
        for n in names:
            items += [(cc, n, len(_parts(n)) - 1), (cc, "space", 0)]
        rows.append(("Ligatures", line(items)))
    for seq in SPEC_SEQS:
        rows.append(("Sequence pieces (joins must be flush): " + " ".join(seq), line([(cc, n, 0) for n in seq if n in cc])))
    body = "".join(f"<section><h2>{label}</h2><div class='scroll'>{svg}</div></section>" for label, svg in rows)
    out = proof.PROOFS / "s3" / f"specimen-{weight.lower()}-s{s:g}.html"
    out.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>S3 specimen {weight} s={s:g}</title>
<style>
:root{{--bg:#fbf8f2;--ink:#1d1b18;--muted:#6d665c;--line:#d9d0c0}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16151a;--ink:#f1ede6;--muted:#a39d93;--line:#3a3742}}}}
body{{margin:0;padding:16px;background:var(--bg);color:var(--ink);font:14px/1.4 system-ui,sans-serif}}
h1{{font-size:18px}} h2{{font-size:12px;margin:14px 0 0;color:var(--muted);font-weight:500}}
.scroll{{overflow-x:auto}} svg{{display:block;fill:var(--ink)}}
.guides line{{stroke:var(--line);stroke-width:3}}
</style></head><body><h1>S3 specimen: {weight}, s={s:g} (Fira wght {cc.fira_wght:.0f}); guides at baseline, x-height, cap</h1>
{body}</body></html>""")
    return out


def _main():
    import time
    from . import proof

    print("weight  s     wght  target  l     H     o    (stem at y=350, H at 450: above the cone/bands, below the flare)")
    for weight in C.NEUE_STEM:
        for s in (C.SANS_DYNAMICS, C.DYS_DYNAMICS):
            dys = s == C.DYS_DYNAMICS
            tgt = latin_stem(weight, s)
            t = time.time()
            fira_glyphs.cache_clear(), _styled.cache_clear()
            cc = fira_glyphs(weight, s)
            dt = time.time() - t
            cm = cc.by_unicode()
            m = [max(stem_widths(cc[cm[ord(ch)]].path, 450 if ch == "H" else 350), default=0) for ch in "lHo"]
            print(f"{weight:7} {s:4} {cc.fira_wght:6.1f} {tgt:6.1f} "
                  + " ".join(f"{v:5.1f}" for v in m) + f"   {dt:5.1f}s")
            if dys:
                continue
            raw = glyphs.fira(cc.fira_wght)
            cls = _classify(raw)
            pre = sum(sharp_corners(raw[n].path) for n in raw if cls[n] != "exempt")
            post = sum(sharp_corners(cc[n].path) for n in cc if cls[n] != "exempt")
            print(f"        corners<100deg non-exempt: Fira {pre} -> CC {post}")
            neue = glyphs.neue(weight, False)
            rows = []
            for cat, us in CATS.items():
                names = [raw.by_unicode()[u] for u in us if u in raw.by_unicode()]
                rows += [(f"{cat}: Fira wght {cc.fira_wght:.0f}", raw, names), (f"{cat}: CC", cc, names)]
            lig = [n for n in cc if ".liga" in n or ".seq" in n]
            alt = [n for n in cc if any(f".{t}" in n for t in ("cv", "ss", "zero", "onum"))]
            rows += [("ligatures: Fira", _wide(raw, lig), lig), ("ligatures: CC", _wide(cc, lig), lig),
                     ("alternates: Fira", raw, alt), ("alternates: CC", cc, alt)]
            latin = "Hamburgefonstiv 0123 -=<>+~"
            nl = proof.names_for_text(neue, latin)
            fl = proof.names_for_text(cc, latin)
            rows = [("Latin: Neue (raw, S2 not applied here)", neue, nl), ("Latin: CC from Fira", cc, fl)] + rows
            path = proof.write_proof(f"s3/{weight.lower()}.html", f"S3 comicify {weight}", rows,
                                     sample="Hamburgefonstiv -> == <= ≠ → ∑ Ωλ Жж €")
            print("        proof", path)
            print("        specimen", specimen(weight, s))


if __name__ == "__main__":
    _main()
