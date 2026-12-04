"""Six Cyrillic letters that Fira squeezes into one 600 cell as two letters side by side.

Their strokes have no room to carry weight: at Light they stayed heavy, at Bold light, the
Dyslexic wedge left them plain, and the widening step tore a wedge out of Ѭ. They are set
again from this family's own finished letters, so they get the family's weight, slabs and
wedge for free, and the width two letters need:

  Ԫ ԫ  dzzhe: Д / д, with the right half of Ж / ж on its right stem
  Ѭ ѭ  iotified big yus: the left stem and bar of Н / н, joined to Ѫ / ѫ
  Ѩ ѩ  iotified little yus: the same with Ѧ / ѧ

Called right before unweld in every family (in the mono families before the cell fit, which
then fits the wide result like any other wide letter).
"""
import math

from pathops import PathOpsError

from . import config as C, topology
from .geom import Path, bounds, clean, difference, embolden, intersect, is_empty, rect, remap, thin, translate, union
from .proportional import runs
from .sans import components

FAR = 5000
DZZHE = {0x52A: (0x414, 0x416), 0x52B: (0x434, 0x436)}
IOTIFIED = {0x46C: (0x41D, 0x46A), 0x46D: (0x43D, 0x46B), 0x468: (0x41D, 0x466), 0x469: (0x43D, 0x467)}
LEFT = {}  # code point -> why it was not rebuilt (last run)


def _join(*parts):
    """Union that is checked: skia now and then drops a piece (it lost the whole stem of the
    Dyslexic Bold Ѭ). Each step must keep the ink of both sides; else it is retried a hair off."""
    out = clean(parts[0])
    for q in parts[1:]:
        q = clean(q)
        need = 0.98 * max(abs(out.area), abs(q.area))
        for dx, dy in ((0.0, 0.0), (0.013, 0.007), (-0.011, 0.009)):
            try:
                r = clean(union(out, translate(q, dx, dy)))
            except PathOpsError:
                continue
            if abs(r.area) >= need and bounds(r)[0] <= min(bounds(out)[0], bounds(q)[0]) + 1 \
                    and bounds(r)[2] >= max(bounds(out)[2], bounds(q)[2]) - 1:
                out = r
                break
        else:
            raise PathOpsError("join lost ink")
    return out


def _stems(p, y):
    r = runs(p, [y])[0]
    return [(a, b) for a, b in r if b - a > 8]


def _uprights(p, least):
    """(left, right) of each vertical stroke of p: the columns, 2 units apart, where one vertical piece of ink runs
    at least `least` long (a stem; never the crossbar or an arm, which are short in every column)."""
    x0, _, x1, _ = bounds(p)
    xs = [x0 + 2 * i for i in range(int((x1 - x0) / 2) + 1)]
    cols = [x for x, r in zip(xs, runs(remap(p, lambda x, y: (y, x)), xs)) if r and max(b - a for a, b in r) >= least]
    groups = []
    for x in cols:
        if groups and x - groups[-1][1] <= 2.5:
            groups[-1][1] = x
        else:
            groups.append([x, x])
    return groups


def _mid(p):
    x0, y0, x1, y1 = bounds(p)
    return (x0 + x1) / 2, (y0 + y1) / 2


FILL_POCKET = 3000.0  # a pocket smaller than this (units^2) is filled, not opened: a sliver of white in a corner


def _open(p, width, most=1):
    """p with every hole beyond the `most` largest undone. A small one (under FILL_POCKET) is a sliver of white in a
    corner where two strokes meet: filled. A larger one is a counter two strokes close: opened to the white outside, a
    slot `width` wide cut through the thinnest wall between the hole and the outside, where that keeps the pieces and
    takes one hole away. None where one cannot be (a wall the cut would have to take too much of the glyph to reach)."""
    p = clean(p)
    while True:
        t = topology.of_path(p)
        if t is None or t[1] <= most:
            return p if t is not None and t[1] <= most else None
        cs = [c for c in p.contours if abs(c.area) >= topology.DUST]
        outer = max(cs, key=lambda c: abs(c.area)).clockwise
        solid = Path()
        for c in cs:
            if c.clockwise == outer:
                c.draw(solid.getPen())
        solid = clean(solid)
        holes = sorted((c for c in cs if c.clockwise != outer), key=lambda c: abs(c.area))
        h = holes[0]  # the smallest of the extra ones: the largest hole is the letter's own counter
        if len(holes) <= most:
            return p
        hole = Path()
        h.draw(hole.getPen())
        hole = clean(hole)
        got = None
        try:
            if abs(h.area) < FILL_POCKET:
                got = clean(union(p, embolden(hole, 1.0)))
            else:
                for d in range(4, 200, 4):
                    leak = difference(embolden(hole, d), solid)
                    if is_empty(leak) or abs(leak.area) < 1:
                        continue
                    (lx, ly), tip = _mid(leak), intersect(embolden(leak, d + 3), hole)
                    if is_empty(tip):
                        break
                    hx, hy = _mid(tip)
                    n = math.hypot(lx - hx, ly - hy) or 1.0
                    ux, uy = (lx - hx) / n, (ly - hy) / n
                    (ax, ay), (bx, by) = (hx - 4 * ux, hy - 4 * uy), (lx + 4 * ux, ly + 4 * uy)
                    slot = Path()
                    pen = slot.getPen()
                    pen.moveTo((ax - uy * width / 2, ay + ux * width / 2))
                    pen.lineTo((bx - uy * width / 2, by + ux * width / 2))
                    pen.lineTo((bx + uy * width / 2, by - ux * width / 2))
                    pen.lineTo((ax + uy * width / 2, ay - ux * width / 2))
                    pen.closePath()
                    got = clean(difference(p, slot))
                    break
        except PathOpsError:
            return None
        if got is None or topology.of_path(got) != (t[0], t[1] - 1) or abs(got.area) < 0.985 * abs(p.area):
            return None
        p = got


CLEAR = 18  # white a cut opens between Ж's arm and Д's slab or foot (unweld's GAP)


def _dzzhe(d, zh):
    """Д with the right half of Ж: Ж's middle stem, cut at its middle, on Д's right stem, centre on centre. Read as
    the columns where the ink runs nearly the full height: at mid height the stems of Ж are joined to its arms by
    the crossbar, so a run there is the crossbar, not the stem (that put the half one bar length right of Д's stem,
    with a slot between the two that closed into a counter of its own: Sans Bold, every Serif Ԫ). Where Ж's arms run
    into Д's slabs and feet (Serif Mono, the Dyslexic monos), they close counters of their own: each is opened to
    the outside, a slot CLEAR wide. Two counters (Д's, and the one Ж's half leaves between the stems) are one shape
    only when the two stems lie on each other."""
    x0, y0, x1, y1 = bounds(zh)
    tall = 0.85 * (y1 - y0)
    zs, ds = _uprights(zh, tall), _uprights(d, tall)
    if not zs or not ds:
        return None
    cx = (x0 + x1) / 2
    mid = min(zs, key=lambda s: abs((s[0] + s[1]) / 2 - cx))
    zc, dc = (mid[0] + mid[1]) / 2, (ds[-1][0] + ds[-1][1]) / 2
    base = translate(intersect(zh, rect(zc, -FAR, FAR, FAR)), dc - zc)
    right = ds[-1][1]
    best = None
    for dx in SHIFTS:  # a little to the right, where the leg nearly closes on Д's foot: the pinch shuts in the curve refit
        half = translate(base, dx) if dx else base
        p = _join(d, half)
        t = topology.of_path(p)
        if t is not None and t[0] == 1 and t[1] > 1:
            q = _open(p, CLEAR)
            if q is not None:
                p = q
                t = topology.of_path(p)
        tight = _narrow(p, right, NARROW)
        if best is None:
            best = (p, half)
            if tight < PINCH:  # the first (no shift) is open enough: nothing to settle
                break
        if t == (1, 1) and tight < PINCH_GAP:
            best = (p, half)
            break
    p, half = best
    return p, bounds(half)[2]


SHIFTS = (0.0, 4.0, 8.0, 12.0, 16.0, 20.0)  # units the half is moved right, the least that opens the channel
NARROW = 6.0      # white narrower than 2 * NARROW between the half and Д's foot
PINCH = 250.0     # narrow white right of Д's right stem (units^2): over this the leg is near closing on Д's foot
PINCH_GAP = 100.0  # ... and under this a shift opened it


def _narrow(p, right, r):
    """Area of p's white narrower than 2 r right of x = `right` (the channels between Ж's arms and Д's foot)."""
    try:
        w = intersect(difference(thin(embolden(p, r), r), embolden(p, 0.3)), rect(right - 2, -FAR, FAR, FAR))
        return sum(abs(c.area) for c in components(w) if abs(c.area) >= 4)
    except PathOpsError:
        return 0.0


def _iotified(n, yus):
    """Н's left stem, then the yus a little clear of it, and Н's bar drawn across to the yus."""
    x0, y0, _, y1 = bounds(n)
    low = _stems(n, y0 + 0.2 * (y1 - y0))
    if len(low) < 2:
        return None
    (s0, s1), gap = low[0], low[-1][0] - low[0][1]
    stem = s1 - s0
    # the bar's top and bottom: the ink Н has half way between its stems
    across = [r for r in runs(remap(n, lambda x, y: (y, x)), [s1 + gap / 2])[0] if r[1] - r[0] < 0.5 * (y1 - y0)]
    if not across:
        return None
    b0, b1 = max(across, key=lambda r: r[1] - r[0])
    post = intersect(n, rect(-FAR, -FAR, s1 + 0.25 * gap, FAR))   # the stem with the start of Н's own bar
    moved = translate(yus, s1 + 0.6 * stem - bounds(yus)[0])
    hit = runs(moved, [(b0 + b1) / 2])[0]
    if not hit:
        return None
    out = _join(post, rect(s1 + 0.1 * gap, b0, hit[0][0] + 0.4 * stem, b1), moved)
    return out, bounds(moved)[2]


def rebuild(gs, italic):
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    by, new = gs.by_unicode(), {}
    LEFT.clear()

    def up(p):
        return remap(p, lambda x, y: (x - y * tan, y)) if tan else p

    for table, make in ((DZZHE, _dzzhe), (IOTIFIED, _iotified)):
        for u, (a, b) in table.items():
            if u not in by or a not in by or b not in by:
                LEFT[u] = "missing"
                continue
            ga, gb = gs[by[a]], gs[by[b]]
            if is_empty(ga.path) or is_empty(gb.path):
                LEFT[u] = "empty part"
                continue
            try:
                got = make(up(ga.path), up(gb.path))
            except PathOpsError:
                got = None
            if not got or topology.of_path(got[0]) is None or topology.of_path(got[0])[0] != 1:
                LEFT[u] = "could not join"
                continue
            p, right = got
            rsb = gb.adv - bounds(up(gb.path))[2]
            p = remap(p, lambda x, y: (x + y * tan, y)) if tan else p
            new[by[u]] = gs[by[u]].with_(path=p, adv=right + rsb)
    return gs.mapped(lambda g: new.get(g.name, g))
