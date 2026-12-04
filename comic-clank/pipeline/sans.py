"""S2 / A1 Latin core: Comic Neue made Comic Clank. OWNER: S2 worker.

Contract:
  latin_core(weight, italic, s, emb) -> GlyphSet
    Every Neue glyph for (weight, italic). Glyphs keep Neue names and unicodes;
    origin="neue". Marks keep adv 0. `s` picks the look:
      0 < s < 1  THE BASE (config.BASE; Sans, Serif, Mono): x-height 530, embolden 7,
                 track 7.5, dynamics.cone bottoms (+16 from 0.6 xh), dynamics.top_flare
                 at C.top_s(s). `emb` is ignored.
      s >= 1     Dyslexic: x-height 545, embolden emb + 4, track 30, bulb bands
                 (28/14 with eased ramps) at C.band_s(s), top_flare at C.top_s(s).
      s == 0     flat monoline (Slab's input): embolden emb only; no lift, growth or tracking.
    Light and Bold scale embolden, cone, bands and flare by r = NEUE_STEM[w] / NEUE_STEM['Regular'].

Per glyph, in order (italics: everything but the embolden runs unslanted):
  1. narrow_h: H and its accented forms (owner: "too wide, almost square").
  2. x-height lift: Unicode lowercase letters (incl. accented, l, ß), plus glyphs whose
     ink tops out at XH (< > ¿ ¡), plus above-accents (shift only). Caps and digits never lift.
  3. embolden; inward growth into counters is capped at HOLE_CAP.
  4. level(): vertical compensation. Emboldening pushes bottoms down and tops up; a
     piecewise y map puts them back, so heights don't grow with weight.
  5. bottoms, then tops: sideways growth only (dynamics.cone / side_growth / top_flare).
     Damped (half, quarter, none) for a glyph whose pieces or counters it would change.
  Every ink-adding step is guarded (area, winding, cover); if pathops fails twice the
  same profile is drawn by sideways(), which moves edges directly and needs no unions.
  Spacing: glyphs shift right by embolden + tracking and the advance grows by twice that,
  so the body keeps Neue's sidebearings + track on both sides. Cone feet and flared tops
  overhang into the sidebearings; they never shift the glyph.
"""
import math
import unicodedata
from collections import Counter
from functools import lru_cache

from fontTools.misc.bezierTools import splitCubicAtT
from fontTools.pens.basePen import BasePen
from pathops import PathOpsError

from . import config as C
from . import glyphs
from .dynamics import side_growth, top_amounts, top_flare
from .geom import Path, bounds, clean, copy, difference, embolden, intersect, is_empty, rect, remap, thin, translate, union

FAR = 5000
HOLE_CAP = 13  # inward growth cap; only the heaviest emboldens (Dyslexic Bold, ~17) exceed it; keeps e's eye open
HOLE_MIN = 0.25  # x stem: narrowest counter an embolden may leave (4's eye in ¼, the R in ®)
HOLE_KEEP = 0.6  # bottoms + tops must leave this share of the counter area, else they are damped
DUST = 30        # units^2: specks below this are not pieces or holes (same as topology.DUST)
FLOOR = 0.98     # a glyph under this share of its ink one weight lighter is drawn with Regular's flare groups


def _path(c):
    q = Path()
    c.draw(q.getPen())
    return q


def components(p):
    """Connected ink groups: each outer contour with its own holes. A hole goes to the
    smallest outer that really contains it. (dynamics.components goes by bounds: the slash
    of % got both rings' holes and the ring of ® got the R's counter, and those stray
    holes filled the real counters as soon as the groups moved apart.)"""
    cs = list(clean(p).contours)
    if not cs:
        return []
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    outers = sorted((c for c in cs if c.clockwise == cw), key=lambda c: abs(c.area))
    solid = [_path(c) for c in outers]
    out = [_path(c) for c in outers]
    for h in cs:
        if h.clockwise == cw:
            continue
        hp, hb = _path(h), h.bounds
        for c, fill, comp in zip(outers, solid, out):  # smallest first
            b = c.bounds
            if hb[0] >= b[0] and hb[1] >= b[1] and hb[2] <= b[2] and hb[3] <= b[3] and (
                    len(outers) == 1 or abs(intersect(hp, fill).area) > 0.5 * abs(h.area)):
                comp.addPath(hp)
                break
    return out


def shape(p):
    """(ink pieces, holes, hole area) of a clean path, ignoring dust."""
    cs = [c for c in p.contours if abs(c.area) >= DUST]
    if not cs:
        return 0, 0, 0.0
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    hs = [abs(c.area) for c in cs if c.clockwise != cw]
    return len(cs) - len(hs), len(hs), sum(hs)


def flared(p, stem):
    """Which ink groups (components, in their order) top_flare grows: 2.2 stems and taller."""
    return tuple(bounds(c)[3] - bounds(c)[1] >= 2.2 * stem for c in components(p))


def flare(p, s, xh, r, stem, decide=None):
    """dynamics.top_flare, one real ink group at a time (see components). decide: one flag per
    group, in place of the 2.2-stem cut-off (a glyph drawn with Regular's groups, latin_core)."""
    comps = components(p)
    if decide is not None and len(decide) == len(comps):
        out = p
        for comp, on in zip(comps, decide):
            if on:
                out = union(out, top_flare(comp, s, xh, r, 0.0))
        return out
    if len(comps) < 2:
        return top_flare(p, s, xh, r, stem)
    out = p
    for comp in comps:
        out = union(out, top_flare(comp, s, xh, r, stem))
    return out


def xh_for(s):
    """Lowercase x-height at dynamics strength s."""
    return C.DYS_XH if s >= 1 else (C.BASE["xh"] if s > 0 else C.XH)


def x_tall(p):
    """Ink tops out at the x-height (< > ¿ ¡). Glyphs that merely cross XH (C, X, 6) don't count."""
    _, _, _, ymax = bounds(p)
    return C.XH - 15 <= ymax <= C.XH + 30


def lift_kind(g, p):
    """'x': x-height glyph (stretch below XH, shift above). 'shift': above-accent. None: keep."""
    _, ymin, _, _ = bounds(p)
    accentish = g.mark or any(unicodedata.category(chr(u)) == "Sk" for u in g.unicodes)
    if accentish:
        return "shift" if ymin > C.XH + 20 and ".case" not in g.name else None
    if any(unicodedata.category(chr(u)) == "Ll" for u in g.unicodes) or x_tall(p):
        return "x"
    return None


def taller_x(p, xh):
    k = xh / C.XH
    return remap(p, lambda x, y: (x, y * k if y <= C.XH else y + (k - 1) * C.XH))  # ascenders ride up


BASE_OV = 12         # deepest baseline overshoot kept (Neue's `a` sits at -14..-16)
SMALL = 0.45         # ink groups shorter than this (x main height) are dots/accents: moved rigidly
H_RATIO = 0.73       # H: ink width at mid height / cap height (Neue: 0.83)
H_LIKE = {0x48, 0x124}  # H, Hcircumflex: every H-shaped glyph Neue has


def _ease(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def bottom_profile(s, xh, r=1.0):
    """[(y, units per side)] of the sideways growth toward the foot.
    Base: a cone, 0 at 0.6 xh to 16*r at the baseline. Dyslexic: the bulb bands."""
    if s >= 1:
        d1, d2 = 28 * C.band_s(s) * r, 14 * C.band_s(s) * r
        return [(-FAR, d1), (0.12 * xh, d1), (0.28 * xh, d2), (0.34 * xh, d2), (0.50 * xh, 0.0)]
    return [(-FAR, C.BASE["cone"] * r), (0.0, C.BASE["cone"] * r), (C.BASE["cone_top"] * xh, 0.0)]


def eased(knots):
    """(w, dw): the profile dynamics.side_growth draws (smoothstep between knots), as
    functions of y, and its slope."""
    def find(y):
        for (ya, wa), (yb, wb) in zip(knots, knots[1:]):
            if y <= yb:
                return ya, wa, yb, wb
        return knots[-1] + knots[-1]

    def w(y):
        ya, wa, yb, wb = find(max(y, knots[0][0]))
        return wa if yb <= ya else wa + (wb - wa) * _ease((y - ya) / (yb - ya))

    def dw(y):
        ya, wa, yb, wb = find(max(y, knots[0][0]))
        t = (y - ya) / (yb - ya) if yb > ya else 0.0
        return 0.0 if not 0 < t < 1 else (wb - wa) * 6 * t * (1 - t) / (yb - ya)
    return w, dw


class _Pieces(BasePen):
    """Collects each contour as y-monotone pieces: (a, b) lines and (a, c1, c2, b) cubics."""

    def __init__(self):
        super().__init__(None)
        self.contours = []

    def _moveTo(self, pt):
        self.contours.append([])
        self.start = pt

    def _lineTo(self, b):
        a = self._getCurrentPoint()
        if a != b:
            self.contours[-1].append((a, b))

    def _curveToOne(self, c1, c2, b):
        a = self._getCurrentPoint()
        # y'(t) = 0: split there so every piece runs only up or only down
        qa, qb, qc = b[1] - 3 * c2[1] + 3 * c1[1] - a[1], 2 * (c2[1] - 2 * c1[1] + a[1]), c1[1] - a[1]
        ts = []
        if abs(qa) < 1e-9:
            if abs(qb) > 1e-9:
                ts = [-qc / qb]
        else:
            disc = qb * qb - 4 * qa * qc
            if disc > 0:
                ts = [(-qb - math.sqrt(disc)) / (2 * qa), (-qb + math.sqrt(disc)) / (2 * qa)]
        ts = sorted(t for t in ts if 1e-4 < t < 1 - 1e-4)
        self.contours[-1].extend(splitCubicAtT(a, c1, c2, b, *ts))

    def _closePath(self):
        if self._getCurrentPoint() != self.start:
            self._lineTo(self.start)

    _endPath = _closePath


def _dir(piece):
    dy = piece[-1][1] - piece[0][1]
    return 0 if abs(dy) < 1e-6 else (1 if dy > 0 else -1)


def _cut(q, *levels):
    """Split a y-monotone piece at the given heights (those strictly inside its span)."""
    up = q[-1][1] > q[0][1]
    out = [q]
    for y in sorted(levels, reverse=not up):  # in travel order, so the rest is always out[-1]
        q = out[-1]
        a, b = q[0], q[-1]
        if not min(a[1], b[1]) + 1e-6 < y < max(a[1], b[1]) - 1e-6:
            continue
        if len(q) == 2:
            m = (a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), y)
            out[-1:] = [(a, m), (m, b)]
            continue
        lo, hi = 0.0, 1.0
        for _ in range(40):  # bisection: y(t) is monotone
            t = (lo + hi) / 2
            mt = 1 - t
            yt = mt ** 3 * a[1] + 3 * mt * mt * t * q[1][1] + 3 * mt * t * t * q[2][1] + t ** 3 * b[1]
            if (yt < y) == up:
                lo = t
            else:
                hi = t
        out[-1:] = splitCubicAtT(*q, (lo + hi) / 2)
    return out


def sideways(p, wl, dwl, wr, dwr, ya, yb, step=30.0):
    """Grow ink sideways: left-facing edges move left by wl(y), right-facing ones right by
    wr(y) (dwl, dwr = their derivatives; both widths are constant outside ya..yb).

    Exact and smooth, with no boolean ops on near-coincident copies (which pathops gets
    wrong): every edge is moved on its own. Pieces are split every `step` units of height
    inside ya..yb and redrawn as cubics whose end tangents follow the map (Hermite), so no
    corner appears. Where the outline turns from one side to the other (bottom of a bowl,
    end of a stem) a horizontal join is added; in counters and notches the two sides cross
    instead, and the nonzero-winding cleanup fills exactly what a horizontal sweep would.
    p must be clean (consistent winding). Never moves ink up or down.
    """
    pen = _Pieces()
    p.draw(pen)
    cs = [c for c in pen.contours if c]
    if not cs:
        return p
    # ink is on the left of travel when outer contours run counter-clockwise (y up)
    area = lambda c: sum(a[0] * b[1] - b[0] * a[1] for a, b in ((q[0], q[-1]) for q in c)) / 2
    left = 1 if area(max(cs, key=lambda c: abs(area(c)))) > 0 else -1

    def shift(pt, d):  # d: +1 right-facing, -1 left-facing
        return (pt[0] + (wr(pt[1]) if d > 0 else -wl(pt[1])), pt[1])

    def slope(y, d):
        return dwr(y) if d > 0 else -dwl(y)

    out = Path()
    o = out.getPen()
    for c in cs:
        dirs = [left * _dir(q) for q in c]
        if not any(dirs):
            dirs = [1] * len(c)
        n = len(c)
        face_in, face_out = [], []
        for i, d in enumerate(dirs):  # a flat piece takes its ends' facing from its neighbours
            face_in.append(d or next(dirs[(i - k) % n] for k in range(1, n + 1) if dirs[(i - k) % n]))
            face_out.append(d or next(dirs[(i + k) % n] for k in range(1, n + 1) if dirs[(i + k) % n]))
        cur = first = shift(c[0][0], face_in[0])
        o.moveTo(first)
        for q, d, fi, fo in zip(c, dirs, face_in, face_out):
            a, b = q[0], q[-1]
            a2, b2 = shift(a, fi), shift(b, fo)
            if abs(a2[0] - cur[0]) > 1e-6:
                o.lineTo(a2)  # the outline turned to the other side
            if d == 0:  # flat: a plain shift, stretched by its neighbours' facings
                if len(q) == 2:
                    o.lineTo(b2)
                else:
                    o.curveTo((q[1][0] + a2[0] - a[0], q[1][1]), (q[2][0] + b2[0] - b[0], q[2][1]), b2)
            else:
                for sub in _cut(q, ya, yb):
                    u, v = sub[0], sub[-1]
                    lo, hi = min(u[1], v[1]), max(u[1], v[1])
                    if hi <= ya + 1e-6 or lo >= yb - 1e-6:  # outside the ramp: constant shift
                        dx = shift(u, d)[0] - u[0]
                        if len(sub) == 2:
                            o.lineTo((v[0] + dx, v[1]))
                        else:
                            o.curveTo((sub[1][0] + dx, sub[1][1]), (sub[2][0] + dx, sub[2][1]), (v[0] + dx, v[1]))
                        continue
                    k = max(1, min(16, math.ceil((hi - lo) / step)))
                    if len(sub) == 2:
                        sub = (u, (u[0] + (v[0] - u[0]) / 3, u[1] + (v[1] - u[1]) / 3),
                               (v[0] - (v[0] - u[0]) / 3, v[1] - (v[1] - u[1]) / 3), v)
                    for u, c1, c2, v in splitCubicAtT(*sub, *[i / k for i in range(1, k)]):
                        u2, v2 = shift(u, d), shift(v, d)
                        o.curveTo((u2[0] + (c1[0] - u[0]) + slope(u[1], d) * (c1[1] - u[1]), c1[1]),
                                  (v2[0] + (c2[0] - v[0]) + slope(v[1], d) * (c2[1] - v[1]), c2[1]), v2)
            cur = b2
        if abs(cur[0] - first[0]) > 1e-6:
            o.lineTo(first)
        o.closePath()
    return clean(out)


def smooth_bottom(p, knots):
    """The bottom profile drawn edge by edge (fallback for dynamics.side_growth)."""
    w, dw = eased(knots)
    return sideways(p, w, dw, w, dw, knots[1][0], knots[-1][0])


def smooth_top(p, s, xh, r, stem, decide=None):
    """dynamics.top_flare's profile drawn edge by edge (its fallback): same amounts, same
    zone (top 0.30 xh of each ink group, held through the top 0.08 xh), same size cut-off
    (or `decide`, as in flare)."""
    wl, wr = top_amounts(s, r)
    out = Path()
    comps = components(p)
    on = decide if decide is not None and len(decide) == len(comps) else flared(p, stem)
    for comp, f in zip(comps, on):
        _, y0, _, y1 = bounds(comp)
        if f:
            ya, yb = y1 - 0.30 * xh, y1 - 0.08 * xh
            e = lambda y: _ease((y - ya) / (yb - ya))
            de = lambda y: 0.0 if not ya < y < yb else 6 * (y - ya) * (yb - y) / (yb - ya) ** 3
            comp = sideways(comp, lambda y: wl * e(y), lambda y: wl * de(y), lambda y: wr * e(y), lambda y: wr * de(y), ya, yb)
        out.addPath(comp)
    return clean(out)


def narrow_h(p, width):
    """Narrow an (unslanted) H to `width` between its outer stem edges: the stems move
    together rigidly and only the bar shortens, so stems and bar keep their weight.
    Accents ride along, centred. Returns (path, units removed)."""
    runs = sorted((c.bounds[0], c.bounds[2]) for c in intersect(p, rect(-FAR, 0.2 * C.CAP - 2, FAR, 0.2 * C.CAP + 2)).contours)
    if len(runs) != 2:
        return p, 0.0
    (a0, a1), (b0, b1) = runs
    cut = (b1 - a0) - width
    if cut <= 0 or cut >= (b0 - a1) - 20:
        return p, 0.0
    f = (b0 - a1 - cut) / (b0 - a1)
    body = lambda x: x if x <= a1 else (x - cut if x >= b0 else a1 + (x - a1) * f)
    out = Path()
    for comp in components(p):
        _, y0, _, y1 = bounds(comp)
        if y1 - y0 < SMALL * C.CAP:
            out.addPath(translate(comp, -cut / 2))
        else:
            out.addPath(remap(comp, lambda x, y: (body(x), y)))
    return out, cut


def level(p, y0, y1, b, main):
    """Vertical compensation after an embolden of b (unslanted space).

    p's outer edges sit b below/above where the un-emboldened glyph (y0..y1) had them.
    The y map: at and below the baseline shift up by b; at and above the main top
    (x-height for lowercase, cap height otherwise) shift down by b; in between compress.
    So overshoots, descenders, ascenders and accents keep their exact heights and only
    the body squeezes (by main / (main + 2b)). Only control points are mapped: straight
    diagonals crossing a zone edge stay straight.
    Ink groups shorter than SMALL*xh (dots, accents) move rigidly so they stay round;
    inside the body zone they don't move at all (the dot of ! ? : stays level with period).
    Glyphs made only of small groups (period, comma, quotes, hyphen, marks) are left alone.
    """
    if b <= 0 or is_empty(p):
        return p
    if y0 <= 0 < y1:
        lo = (y0 - b, -float(BASE_OV)) if -25 <= y0 < -BASE_OV else (-b, 0.0)
    else:
        lo = (y0 - b, y0)
    hi = (main + b, main) if y1 >= main else (y1 + b, y1)
    if hi[0] - lo[0] <= 2 * b + 1:
        return p
    f = (hi[1] - lo[1]) / (hi[0] - lo[0])

    def m(y):
        if y <= lo[0]:
            return y - lo[0] + lo[1]
        if y >= hi[0]:
            return y - hi[0] + hi[1]
        return lo[1] + (y - lo[0]) * f

    small = SMALL * main + 2 * b
    cs = list(p.contours)
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    if sum(c.clockwise == cw for c in cs) == 1:
        groups = [p]
    else:
        groups = components(p)
    big = [g for g in groups if bounds(g)[3] - bounds(g)[1] >= small]
    if not big:
        return p
    body = Path()
    for g in big:
        body.addPath(remap(g, lambda x, y: (x, m(y))))
    dots = Path()
    for g in groups:
        _, g0, _, g1 = bounds(g)
        if g1 - g0 >= small:
            continue
        mid = (g0 + g1) / 2
        dots.addPath(translate(g, 0, m(mid) - mid if (mid <= lo[0] or mid >= hi[0]) else 0.0))
    if is_empty(dots):
        return body
    return grow_guarded(lambda q: union(q, dots), clean(body), "level")


def counters(p):
    """Filled holes of p (the white inside o, e, a)."""
    cs = list(p.contours)
    if len(cs) < 2:
        return Path()
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    fill = Path()
    for c in cs:
        c = copy(c)
        if c.clockwise != cw:
            c.reverse()
        fill.addPath(c)
    return difference(clean(fill), p)


def keep_counters(bold, p, base, min_w=0.0):
    """Cap inward growth into counters at HOLE_CAP, so a heavy embolden can't choke e's eye.
    A counter that would end up narrower than min_w takes less growth (half, a quarter,
    none) until it stays that wide; one that was narrower to begin with is kept as drawn."""
    cap = min(base, HOLE_CAP)
    out = bold
    for h in components(counters(p)):
        t = cap
        for m in (1.0, 0.5, 0.25, 0.0):
            t = cap * m
            if not t or abs(thin(h, t + min_w / 2).area) >= DUST:
                break
        if t < base:
            out = difference(out, thin(h, t))
    return out


# skia boolean/stroke ops occasionally drop contours (an `s` lost its top half in comicify).
GUARD_FAILS = Counter()  # step -> glyphs kept un-grown after a failed retry
GUARD_RETRIES = Counter()  # step -> glyphs fixed by the retry
GUARD_FALLBACKS = Counter()  # step -> glyphs drawn by the union-free fallback
DAMPED = Counter()  # growth factor -> glyphs (1.0 = full bottoms and tops, 0.0 = none)


def ink(p):
    """Rendered (nonzero) area. Path.area alone is fooled by a mis-wound hole."""
    return abs(clean(p).area)


def _sound(q, p, a0):
    """q grew from p: no lost ink, no mis-wound contour, and q still covers p (an op once
    returned a `9` as its filled counter plus a stray piece, with the area about right)."""
    a = ink(q)
    if a < 0.99 * a0 or abs(q.area) > 1.01 * a:
        return False
    (p0, p1, p2, p3), (q0, q1, q2, q3) = bounds(p), bounds(q)
    if q0 > p0 + 1.5 or q1 > p1 + 1.5 or q2 < p2 - 1.5 or q3 < p3 - 1.5:
        return False
    return ink(intersect(q, p)) >= 0.99 * a0


def grow_guarded(step, p, tag, fallback=None, reach=None):
    """Run an ink-adding step and check the result (_sound). On failure (or a pathops
    error) retry once on a tiny shift of the input, then try `fallback`; if nothing is
    sound keep the input and count it.
    Too much ink is not sound either: skia now and then fills white it should leave (the wedge in
    the a of Regular @, the whole ring of Slab Medium @), and such a result has every bit of p's
    ink. The limit is p grown evenly by `reach` (the most the step grows an edge) where that is
    given, else what the fallback draws."""
    a0 = ink(p)
    most = None
    if reach is not None:
        try:
            most = ink(embolden(p, reach + 2.0))
            most = most * 1.01 + 50.0 if most >= a0 else None  # (a limit skia got wrong is no limit)
        except PathOpsError:
            pass
    elif fallback is not None:
        # the fallback draws the same growth another way: the two agree within 0.4% of the ink on every
        # Comic Neue glyph but the one skia got wrong (Regular @: 10.9% more)
        try:
            most = ink(fallback(p)) + 0.02 * a0
        except PathOpsError:
            pass
    for fn, dx, dy, bucket in ((step, 0.0, 0.0, None), (step, 0.013, 0.007, GUARD_RETRIES), (fallback, 0.0, 0.0, GUARD_FALLBACKS)):
        if fn is None:
            continue
        try:
            q = fn(translate(p, dx, dy) if dx else p)
            q = translate(q, -dx, -dy) if dx else q
            if _sound(q, p, a0) and (most is None or ink(q) <= most):
                if bucket is not None:
                    bucket[tag] += 1
                return q
        except PathOpsError:
            pass
    GUARD_FAILS[tag] += 1
    return p


def _stand_off(g, p):
    """p, and for an accented letter p with its accent 12 and 24 units further off (up; the caron of ď to the right): the
    full growth is tried on those before it is damped. Bold Italic Á, its accent 0 units over the apex, was the one letter
    of the font without flare and cone; Medium ď had half of them."""
    out, ch = [p], chr(g.unicodes[0]) if g.unicodes else " "
    parts = components(p)
    if len(parts) > 1 and unicodedata.category(ch)[0] == "L" and len(unicodedata.normalize("NFD", ch)) > 1:
        x0, _, x1, y1 = bounds(parts[-1])
        for d in (12.0, 24.0):
            q = parts[-1]
            for c in parts[:-1]:
                b = bounds(c)
                q = union(q, translate(c, 0, d) if b[1] >= y1 - 40 else translate(c, d, 0) if b[0] >= (x0 + x1) / 2 else c)
            out.append(clean(q))
    return out


def _glyph(g, s, base, track, r, xh, tan, stem, ref, decide=None, seen=None):
    if is_empty(g.path):
        return g.with_(adv=0) if g.mark else g.with_(adv=g.adv + 2 * (base + track) if g.adv else 0)
    slant = (lambda q: remap(q, lambda x, y: (x + y * tan, y))) if tan else (lambda q: q)
    unslant = (lambda q: remap(q, lambda x, y: (x - y * tan, y))) if tan else (lambda q: q)
    up, cut = unslant(g.path), 0.0  # upright view of an italic
    if H_LIKE & set(g.unicodes):
        up, cut = narrow_h(up, H_RATIO * C.CAP - 2 * base)
    kind = lift_kind(g, up)
    if kind and xh != C.XH:
        up = taller_x(up, xh)
    _, y0, _, y1 = bounds(up)
    p = slant(up)
    p = unslant(grow_guarded(lambda q: keep_counters(embolden(q, base), q, base, HOLE_MIN * stem), p, "embolden", reach=base))
    if s > 0:
        p = clean(level(p, y0, y1, base, xh if kind == "x" else C.CAP))
        ts, (n0, h0, a0) = C.top_s(s), shape(p)
        # Light: the flare's zone (0.30 xh, held through the top 0.08 xh) shrinks with the stem. At full
        # size the hold is taller than Light's round cap, which left straight sides under a boxy top.
        fz = xh * min(1.0, r)
        if seen is not None:
            seen[g.name] = flared(p, stem)
        # damp the sideways growth where it would fill a counter or close a gap (Bold % ¶)
        for m, p0 in [(1.0, q) for q in _stand_off(g, p)] + [(0.5, p), (0.25, p)]:
            knots = bottom_profile(s, xh, r * m)
            q = grow_guarded(lambda q: side_growth(q, knots), p0, "bottom", lambda q: smooth_bottom(q, knots))
            q = clean(grow_guarded(lambda q: flare(q, ts, fz, r * m, stem, decide), q, "top",
                                   lambda q: smooth_top(q, ts, fz, r * m, stem, decide)))
            n, h, a = shape(q)
            # the Regular upright master is what a glyph should be: growth may also mend toward it (Medium Italic eth)
            if ((n, h) == (n0, h0) or (n, h) == shape(clean(ref[g.name].path))[:2]) and a >= HOLE_KEEP * a0:
                p = q
                DAMPED[m] += 1
                break
        else:
            DAMPED[0.0] += 1
    if g.mark:
        return g.with_(path=slant(p), adv=0)
    # Spacing is set on the emboldened body: Neue's sidebearings + track on both sides.
    # Cone feet and flared tops overhang evenly into the sidebearings; they never shift the glyph.
    return g.with_(path=translate(slant(p), base + track), adv=g.adv - cut + 2 * (base + track) if g.adv else 0)


def _whole(g, weight, italic):
    """Medium and SemiBold are instanced, and where a master draws a glyph as a self-crossing
    contour (Regular Italic eth) the instance comes out in pieces with its counter inked.
    A glyph whose pieces and holes match neither master is redrawn from the Regular master,
    emboldened to the weight's stem; the instance's advance is kept."""
    if C.NEUE_MASTER[weight] == weight or is_empty(g.path):
        return g
    reg, bold = (glyphs.neue(w, italic)[g.name] for w in ("Regular", "Bold"))
    if shape(clean(g.path))[:2] in (shape(clean(reg.path))[:2], shape(clean(bold.path))[:2]):
        return g
    d = (C.NEUE_STEM[weight] - C.NEUE_STEM["Regular"]) / 2
    q = grow_guarded(lambda q: embolden(q, d), clean(reg.path), "whole")
    # its ink goes between the masters' as its stem does: grown by the full stem difference, the Regular drawing came
    # out heavier than Bold's own (italic eth: SemiBold 137.9k, Bold 136.3k), and the weights' ink fell at Bold
    a_r, a_b, a = ink(reg.path), ink(bold.path), ink(q)
    want = a_r + (a_b - a_r) * (C.NEUE_STEM[weight] - C.NEUE_STEM["Regular"]) / (C.NEUE_STEM["Bold"] - C.NEUE_STEM["Regular"])
    if a > want > a_r:
        q = grow_guarded(lambda q: embolden(q, d * (want - a_r) / (a - a_r)), clean(reg.path), "whole")
    return g.with_(path=q)


def latin_core(weight, italic, s, emb):
    return _core(weight, italic, s, 0.0 if 0 < s < 1 else emb)  # (the base ignores emb: one cache entry per weight)


@lru_cache(maxsize=None)
def _core(weight, italic, s, emb):
    """latin_core, kept: a weight above Regular reads the one below (the floor). Callers must not change it."""
    r = C.NEUE_STEM[weight] / C.NEUE_STEM["Regular"]
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    if s >= 1:
        base, track = emb + 4 * s, 30.0
    elif s > 0:
        base, track = C.BASE["emb"] * r, C.BASE["track"]
    else:
        base, track = emb, 0.0
    xh, stem = xh_for(s), C.NEUE_STEM[weight] + 2 * base
    ref = glyphs.neue("Regular", False)
    src, seen = glyphs.neue(weight, italic), {}
    draw = lambda g, decide=None: _glyph(_whole(g, weight, italic), s, base, track, r, xh, tan, stem, ref, decide, seen)  # noqa: E731
    out = src.mapped(draw)
    out.flared, out.floored = seen, set()
    ws = list(C.WEIGHTS)
    if 0 < s < 1 and ws.index(weight) > ws.index("Regular"):
        # The flare leaves groups under 2.2 stems alone (dots, accents), and the stem grows faster than a
        # quote: ’ ‘ “ ” ˇ.alt flared up to Medium, ' up to SemiBold, and lost more ink there than the weight
        # added. A glyph whose ink falls under FLOOR of the weight below (or was floored there) flares the
        # groups Regular flares.
        below, reg = _core(ws[ws.index(weight) - 1], italic, s, emb), _core("Regular", italic, s, emb)
        for n, g in out.items():
            if n in below.floored or (n in below and ink(g.path) < FLOOR * ink(below[n].path)):
                q = draw(src[n], reg.flared.get(n))
                if ink(q.path) > ink(g.path):
                    out[n] = q
                    out.floored.add(n)
    return out
