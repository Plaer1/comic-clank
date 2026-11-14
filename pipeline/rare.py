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
from .geom import bounds, clean, intersect, is_empty, rect, remap, translate, union
from .proportional import runs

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


def _dzzhe(d, zh):
    """Д with the right half of Ж: Ж's middle stem lands on Д's right stem."""
    _, y0, _, y1 = bounds(zh)
    y = y0 + 0.5 * (y1 - y0)
    zs = _stems(zh, y)
    cx = (bounds(zh)[0] + bounds(zh)[2]) / 2
    mid = min(zs, key=lambda s: abs((s[0] + s[1]) / 2 - cx))
    ds = _stems(d, y)
    if not zs or not ds:
        return None
    half = intersect(zh, rect(mid[0], -FAR, FAR, FAR))
    half = translate(half, ds[-1][0] - mid[0])
    return _join(d, half), bounds(half)[2]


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
