"""Shared stroke dynamics. Parent-owned; sans.py (Neue) and comicify.py (Fira) both call it.

top_flare: the owner-approved "lean-in" top (2026-11-10). Bottoms are heavy on both
sides; tops flare mostly to the LEFT, like a marker's entry stroke. That offbeat is the
"syncopation" the owner asked for so tops stop looking like plain Comic Neue.
"""
from .geom import Path, bounds, clean, intersect, is_empty, rect, remap, union

FAR = 5000


def top_amounts(s, r=1.0):
    """(left, right) sideways growth at a stroke top, in units. s = dynamics strength
    (0.25 Sans, 1 Dyslexic), r = weight ratio (NEUE_STEM[w] / NEUE_STEM['Regular']).
    s <= 0 (the flat base the Slab families use) means no flare."""
    if s <= 0:
        return 0.0, 0.0
    return (16 + 18 * s) * r, (2.5 + 3 * s) * r


def components(p):
    """Connected ink groups: each outer contour with the holes inside its bounds."""
    cs = []
    for c in clean(p).contours:
        q = Path()
        c.draw(q.getPen())
        cs.append((q, c.bounds, c.clockwise, abs(c.area)))
    if not cs:
        return []
    cw = max(cs, key=lambda c: c[3])[2]
    out = []
    for q, b, w, _ in cs:
        if w != cw:
            continue
        comp = Path()
        comp.addPath(q)
        for hq, hb, hw, _ in cs:
            if hw != cw and hb[0] >= b[0] and hb[2] <= b[2] and hb[1] >= b[1] and hb[3] <= b[3]:
                comp.addPath(hq)
        out.append(comp)
    return out


def _ease(t):
    return t * t * (3 - 2 * t)  # smoothstep: no corner where the flare starts or ends


def top_flare(p, s, xh, r=1.0, stem=72.0, steps=5):
    """Grow ink sideways toward the top of every connected ink group.

    The band is the top 0.30*xh of each group (so n's stem, h's ascender and a cap each
    flare at their own top). Growth eases in from 0 and holds through the top 0.08*xh.
    Groups shorter than 2.2 stems (dots, accents, punctuation bits) are left alone.
    Pure x shifts: never raises a top or lowers a bottom. Wrap calls in the caller's
    ink guard (area + winding), as with any other growth step.
    """
    wl, wr = top_amounts(s, r)
    if is_empty(p) or (wl <= 0 and wr <= 0):
        return p
    out = p
    for comp in components(p):
        _, y0, _, y1 = bounds(comp)
        if y1 - y0 < 2.2 * stem:
            continue
        ya, yb = y1 - 0.30 * xh, y1 - 0.08 * xh
        knots = [(ya + (yb - ya) * i / steps, _ease(i / steps)) for i in range(steps + 1)] + [(y1 + 10, 1.0)]
        for (a, fa), (b, fb) in zip(knots, knots[1:]):
            piece = intersect(comp, rect(-FAR, a, FAR, b))
            if is_empty(piece):
                continue
            k = (fb - fa) / (b - a)
            for f, w in ((1, wr), (0.5, wr), (-0.5, wl), (-1, wl)):  # half shifts keep thin parts whole
                if w > 0:
                    out = union(out, remap(piece, lambda x, y, f=f, w=w, a=a, fa=fa, k=k:
                                           (x + f * w * (fa + k * (y - a)), y)))
    return out


def side_growth(p, profile, steps=6):
    """Grow ink sideways (both sides) by an eased profile [(y, units)], y ascending.
    Pure x shifts: never moves a top or a bottom. Guard the call like any growth step."""
    out = p
    for (ya, wa), (yb, wb) in zip(profile, profile[1:]):
        if wa <= 0 and wb <= 0:
            continue
        for i in range(steps):
            y0, y1 = ya + (yb - ya) * i / steps, ya + (yb - ya) * (i + 1) / steps
            w0, w1 = wa + (wb - wa) * _ease(i / steps), wa + (wb - wa) * _ease((i + 1) / steps)
            piece = intersect(p, rect(-FAR, y0, FAR, y1))
            if is_empty(piece):
                continue
            k = (w1 - w0) / (y1 - y0)
            for f in (1, 0.5, -0.5, -1):
                out = union(out, remap(piece, lambda x, y, f=f, y0=y0, w0=w0, k=k: (x + f * (w0 + k * (y - y0)), y)))
    return out


def cone(p, xh, d, top=0.6):
    """The base look's bottoms: strokes widen smoothly from 0 at top*xh to d per side at
    the baseline and below. No bulb, no step."""
    if d <= 0 or is_empty(p):
        return p
    return side_growth(p, [(-FAR, d), (0, d), (top * xh, 0)])
