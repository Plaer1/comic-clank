"""S2 sans-weight: Comic Neue Latin core, made Comic Clank weight. OWNER: S2 worker.

Contract:
  latin_core(weight, italic, s, emb) -> GlyphSet
    Every Neue glyph for (weight, italic), emboldened by `emb` per side plus the
    dyslexic dynamics at strength `s` (x-height lift, bottom weight, tracking), as
    approved in the mockup (.clanker/artifacts/mockup/mockup.py: dynamics()).
    Glyphs keep Neue names and unicodes; origin="neue". Marks keep adv 0.

Port of mockup dynamics(), generalised:
  - band offsets (28/14 at s=1) and the +4*s base boost scale with the Neue stem
    ratio of the weight, so Light stays light;
  - x-height lift picks glyphs by outline (an ink top at XH), plus Unicode
    lowercase letters without one (l, ß, ł), plus above-accents (shift only);
  - italics lift in unslanted space so the slant angle is kept;
  - the +4*s base boost stays unscaled (canon "base +4"); inward growth into counters
    is capped at HOLE_CAP so Dyslexic Bold e/a/o stay open;
  - glyphs shift right by base + tracking, so both sidebearings grow evenly
    (the mockup shifted by tracking only, leaving the left side `base` tighter).
"""
import math
import unicodedata

from . import config as C
from . import glyphs
from .geom import Path, bounds, clean, copy, difference, embolden, intersect, is_empty, rect, remap, thin, translate, union

FAR = 5000
HOLE_CAP = 15  # only Dyslexic Bold (base ~17) exceeds it; keeps Bold e's eye >= 60% of Neue's


def xh_for(s):
    return C.XH + (C.DYS_XH - C.XH) * s


def has_x_top(p):
    """True if some ink run near the x-height ends there (a, n, b's bowl, t's bar, i's stem)."""
    for c in intersect(p, rect(-FAR, C.XH - 22, FAR, C.XH - 18)).contours:
        x0, _, x1, _ = c.bounds
        above = intersect(p, rect(x0, C.XH + 28, x1, C.XH + 32))
        covered = sum(a.bounds[2] - a.bounds[0] for a in above.contours)
        if (x1 - x0) - covered > 25:
            return True
    return False


def lift_kind(g, p):
    """'x': x-height glyph (stretch below XH, shift above). 'shift': above-accent. None: keep."""
    _, ymin, _, _ = bounds(p)
    accentish = g.mark or any(unicodedata.category(chr(u)) == "Sk" for u in g.unicodes)
    if accentish:
        return "shift" if ymin > C.XH + 20 and ".case" not in g.name else None
    if any(unicodedata.category(chr(u)) == "Ll" for u in g.unicodes) or has_x_top(p):
        return "x"
    return None


def taller_x(p, xh):
    k = xh / C.XH
    return remap(p, lambda x, y: (x, y * k if y <= C.XH else y + (k - 1) * C.XH))  # ascenders ride up


def band_profile(s, xh, r=1.0):
    """[(y, w)] knots of the sideways growth per side: 28/14 bands (mockup) joined by ramps
    centred on the mockup band tops (0.20/0.42 xh), so there's no step and no shelf."""
    d1, d2 = 28 * s * r, 14 * s * r
    return [(-FAR, d1), (0.12 * xh, d1), (0.28 * xh, d2), (0.34 * xh, d2), (0.50 * xh, 0.0)]


def bottom_weight(p, s, xh, r=1.0):
    """Extra ink toward the baseline, grown sideways only (left, right, into counters).

    Each horizontal slice between profile knots is sheared by +-w(y), w linear in the
    slice, so outlines map exactly and adjacent slices meet. Pure x shifts never move
    ink below the glyph's bottom or above the band.
    """
    if s <= 0 or is_empty(p):
        return p
    knots = band_profile(s, xh, r)
    out = p
    for (ya, wa), (yb, wb) in zip(knots, knots[1:]):
        if wa <= 0 and wb <= 0:
            continue
        piece = intersect(p, rect(-FAR, ya, FAR, yb))
        if is_empty(piece):
            continue
        k = (wb - wa) / (yb - ya)
        for f in (1, 0.5, -0.5, -1):  # intermediate shifts keep thin parts from splitting
            out = union(out, remap(piece, lambda x, y, f=f: (x + f * (wa + k * (y - ya)), y)))
    return out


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


def keep_counters(bold, p, base):
    """Cap inward growth into counters at HOLE_CAP, so a heavy embolden can't choke e's eye."""
    if base <= HOLE_CAP:
        return bold
    h = counters(p)
    return bold if is_empty(h) else difference(bold, thin(h, HOLE_CAP))


def _glyph(g, s, base, track, r, xh, tan):
    p = g.path
    up = remap(p, lambda x, y: (x - y * tan, y)) if tan else p  # unslanted view of an italic
    kind = lift_kind(g, up)
    if kind:
        p = taller_x(up, xh)
        if tan:
            p = remap(p, lambda x, y: (x + y * tan, y))
    p = keep_counters(embolden(p, base), p, base)
    p = bottom_weight(p, s, xh, r)
    if g.mark:
        return g.with_(path=p, adv=0)
    return g.with_(path=translate(p, base + track), adv=g.adv + 2 * (base + track) if g.adv else 0)


def latin_core(weight, italic, s, emb):
    r = C.NEUE_STEM[weight] / C.NEUE_STEM["Regular"]
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    base, track, xh = emb + 4 * s, 30 * s, xh_for(s)
    return glyphs.neue(weight, italic).mapped(lambda g: _glyph(g, s, base, track, r, xh, tan))
