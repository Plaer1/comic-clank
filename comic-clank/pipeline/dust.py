"""ufo2ft filter: drop dust contours, round to the grid, cut the zig-zags rounding leaves.
Runs after fontmake's overlap removal (TrueType: also after the quadratic conversion), so it
sees the outline as it is compiled.

- Dust: overlap removal leaves specks of ~0 area (a few per font). They are invisible, but
  otfautohint asserts on a one-segment contour, and they are junk in any case.
- Zig-zags: rounded to the grid, a few tiny segments (overlap removal cutting a little kink, the
  quadratic conversion of a short curve) can leave a point and come back to it a unit or two
  later. The doubled segment is an "overlapping path segment" to checkers (fontbakery) and to
  some rasterizers. Every stretch that comes back to where it started without leaving a LOOP box
  round that point is cut out, zero-length segments included.
- Two segments with the same two ends (a small counter drawn as one curve and its chord): the
  later one is split in two.

  fontmake ... --filter "..." --filter "pipeline.dust::DustFilter"
"""
from fontTools.misc.bezierTools import splitCubicAtT, splitQuadraticAtT
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.recordingPen import RecordingPen
from ufo2ft.filters import BaseFilter

AREA = 30  # units^2. The smallest real shapes (Light dots, kept hairline pockets) are > 300.
LOOP = 6   # units: a stretch of outline that ends where it starts inside this box is a zig-zag


class DustFilter(BaseFilter):
    def filter(self, glyph):
        dust = []
        for contour in glyph:
            pen = AreaPen()
            contour.draw(pen)
            if abs(pen.value) < AREA:
                dust.append(contour)
        for contour in dust:
            glyph.contours.remove(contour)
        rec = RecordingPen()
        glyph.draw(rec)
        old = [(op, pts) for op, pts in rec.value if op not in ("addComponent", "addVarComponent")]
        ops = old
        for _ in range(3):  # rounding a point the cut made explicit can, rarely, leave another zig-zag
            new = _clean(ops)
            if new == ops:
                break
            ops = new
        if ops == old and not dust:
            return False
        glyph.clearContours()  # components stay
        _replay(ops, glyph.getPen())
        return True


def _replay(ops, pen):
    for op, pts in ops:
        getattr(pen, op)(*pts)


def _r(p):
    return (round(p[0]), round(p[1]))


def _mid(a, b):
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


def _clean(ops):
    """Pen ops of a glyph -> the same outline on the grid, zig-zags cut, doubled segments split."""
    contours, cur = [], []
    for op, pts in ops:
        cur.append((op, pts))
        if op in ("closePath", "endPath"):
            contours.append(cur)
            cur = []
    out, seen = [], set()
    for c in contours + ([cur] if cur else []):
        segs = _fine(c)
        if segs is None:  # open, unterminated or unusual (no on-curve point): rounded only
            out += [(op, tuple(p if p is None else _r(p) for p in pts)) for op, pts in c]
            continue
        cut = _unloop(segs)
        split = _split(cut, seen)
        out += _ops(split) if (cut is not segs or split is not cut) else [(op, tuple(_r(p) for p in pts)) for op, pts in c]
    return out


def _fine(c):
    """A closed contour's segments [(start, off-curves, end, end is implied)], rounded to the grid.
    A quadratic run with several off-curves is cut at its implied on-curves, as checkers read it."""
    if c[0][0] != "moveTo" or c[-1][0] != "closePath" or any(p is None for _, pts in c for p in pts):
        return None
    start = cur = _r(c[0][1][0])
    segs = []
    for op, pts in c[1:-1]:
        pts = [_r(p) for p in pts]
        if op == "lineTo" or (op == "qCurveTo" and len(pts) == 1):
            segs.append((cur, (), pts[0], False))
        elif op == "curveTo" and len(pts) == 3:
            segs.append((cur, tuple(pts[:2]), pts[2], False))
        elif op == "qCurveTo":
            offs = pts[:-1]
            for k, o in enumerate(offs):
                last = k == len(offs) - 1
                b = pts[-1] if last else _mid(o, offs[k + 1])
                segs.append((cur, (o,), b, not last))
                cur = b
            continue
        else:
            return None
        cur = pts[-1]
    if cur != start:
        segs.append((cur, (), start, False))  # the closing line closePath implies
    return segs


def _unloop(segs):
    """segs without every stretch that leaves a point and comes back to it inside a LOOP box
    (the same list when there is none)."""
    out, i = segs, 0
    while i < len(out) and len(out) > 3:
        a, n = out[i][0], len(out)
        for k in range(i, i + n - 1):
            _, offs, b, _ = out[k % n]
            if any(abs(x - a[0]) > LOOP or abs(y - a[1]) > LOOP for x, y in (*offs, b)):
                break
            if b == a:
                drop = {j % n for j in range(i, k + 1)}
                out = [s for j, s in enumerate(out) if j not in drop]
                i = -1
                break
        i += 1
    return out


def _halve(seg):
    """A segment cut in two halves (None if too short to split on the grid)."""
    a, offs, b, imp = seg
    if len(offs) == 1:
        (_, c0, _), (_, c1, _) = splitQuadraticAtT(a, offs[0], b, 0.5)
        c0, c1 = _r(c0), _r(c1)
        m = _mid(c0, c1)  # implied: the halves stay one quadratic run
        return None if m in (a, b) else [(a, (c0,), m, True), (m, (c1,), b, imp)]
    if len(offs) == 2:
        (_, c0, c1, m), (_, c2, c3, _) = splitCubicAtT(a, *offs, b, 0.5)
        m = _r(m)
        return None if m in (a, b) else [(a, (_r(c0), _r(c1)), m, False), (m, (_r(c2), _r(c3)), b, imp)]
    m = _r(_mid(a, b))
    return None if m in (a, b) else [(a, (), m, False), (m, (), b, imp)]


def _split(segs, seen):
    """segs with each segment whose two ends an earlier segment of the glyph also joins cut in
    two; `seen` collects the (start, end) pairs, glyph-wide (the same list when nothing is cut)."""
    out, k = segs, 0
    while k < len(out):
        a, _, b, _ = out[k]
        if (a, b) in seen or (b, a) in seen:
            halves = _halve(out[k])
            if halves:
                out = out[:k] + halves + out[k + 1:]
                continue
        seen.add((a, b))
        k += 1
    return out


def _ops(segs):
    """Segments -> pen ops of one closed contour. Quadratic segments whose joint is still the
    implied midpoint of their off-curves go back into one qCurveTo; other joints are on-curve
    points, rounded to the grid."""
    n = len(segs)
    # joins[k]: the end of segs[k] is an implied point between it and the next segment
    joins = [imp and len(o) == 1 and len(segs[(k + 1) % n][1]) == 1 and b == _mid(o[0], segs[(k + 1) % n][1][0])
             for k, (_, o, b, imp) in enumerate(segs)]
    first = next((k + 1 for k in range(n) if not joins[k]), 0) % n  # start on an on-curve point
    segs, joins = segs[first:] + segs[:first], joins[first:] + joins[:first]
    ops, offs = [("moveTo", (_r(segs[0][0]),))], []
    for k, (_, o, b, _) in enumerate(segs):
        if len(o) == 1:
            offs.append(o[0])
            if k < n - 1 and joins[k]:
                continue
            ops.append(("qCurveTo", (*offs, _r(b))))
            offs = []
        elif o:
            ops.append(("curveTo", (*o, _r(b))))
        else:
            ops.append(("lineTo", (_r(b),)))
    ops.append(("closePath", ()))
    return ops
