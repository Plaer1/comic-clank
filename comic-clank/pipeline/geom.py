"""Outline geometry on skia-pathops paths. Shared by every stage."""
import math

import pathops
from fontTools.pens.basePen import BasePen
from pathops import LineCap, LineJoin, PathOp

Path = pathops.Path


class MapPen(BasePen):
    """Draws into `out` with every point mapped through fn(x, y)."""

    def __init__(self, out, fn):
        super().__init__(None)
        self.out, self.fn = out, fn

    def _moveTo(self, p): self.out.moveTo(self.fn(*p))
    def _lineTo(self, p): self.out.lineTo(self.fn(*p))
    def _curveToOne(self, a, b, c): self.out.curveTo(self.fn(*a), self.fn(*b), self.fn(*c))
    def _qCurveToOne(self, a, b): self.out.qCurveTo(self.fn(*a), self.fn(*b))
    def _closePath(self): self.out.closePath()
    def _endPath(self): self.out.endPath()


def remap(p, fn):
    q = Path()
    p.draw(MapPen(q.getPen(), fn))
    return q


def copy(p):
    return remap(p, lambda x, y: (x, y))


def translate(p, dx=0, dy=0):
    return remap(p, lambda x, y: (x + dx, y + dy))


def scale(p, sx, sy=None, ox=0, oy=0):
    sy = sx if sy is None else sy
    return remap(p, lambda x, y: (ox + (x - ox) * sx, oy + (y - oy) * sy))


def shear(p, angle_deg, oy=0):
    """Slant by angle (negative = italic lean right, as in post.italicAngle)."""
    t = math.tan(math.radians(-angle_deg))
    return remap(p, lambda x, y: (x + (y - oy) * t, y))


def union(a, b):
    return pathops.op(a, b, PathOp.UNION)


def intersect(a, b):
    return pathops.op(a, b, PathOp.INTERSECTION)


def difference(a, b):
    return pathops.op(a, b, PathOp.DIFFERENCE)


def clean(p):
    """Remove overlaps, fix winding."""
    q = copy(p)
    q.simplify()
    return q


def _stroked(p, d):
    s = copy(p)
    s.stroke(2 * d, LineCap.ROUND_CAP, LineJoin.ROUND_JOIN, 4)
    s.convertConicsToQuads()  # round joins emit conics; boolean ops reject them
    return s


def embolden(p, d):
    """Grow every edge outward by d (round joins). d <= 0 is a no-op; use thin() to shrink."""
    if d <= 0 or is_empty(p):
        return p
    return union(p, _stroked(p, d))


def thin(p, d):
    """Shrink every edge inward by d."""
    if d <= 0 or is_empty(p):
        return p
    return difference(clean(p), _stroked(p, d))


def offset(p, d):
    return embolden(p, d) if d >= 0 else thin(p, -d)


def round_corners(p, r):
    """Round convex and concave corners by radius ~r (morphological open + close)."""
    if r <= 0 or is_empty(p):
        return p
    opened = embolden(thin(p, r), r)        # rounds convex corners
    return thin(embolden(opened, r), r)     # rounds concave corners


def rect(x0, y0, x1, y1, r=0):
    p = Path()
    pen = p.getPen()
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    k = r * 0.5523
    pen.moveTo((x0 + r, y0))
    pen.lineTo((x1 - r, y0))
    if r:
        pen.curveTo((x1 - r + k, y0), (x1, y0 + r - k), (x1, y0 + r))
    pen.lineTo((x1, y1 - r))
    if r:
        pen.curveTo((x1, y1 - r + k), (x1 - r + k, y1), (x1 - r, y1))
    pen.lineTo((x0 + r, y1))
    if r:
        pen.curveTo((x0 + r - k, y1), (x0, y1 - r + k), (x0, y1 - r))
    pen.lineTo((x0, y0 + r))
    if r:
        pen.curveTo((x0, y0 + r - k), (x0 + r - k, y0), (x0 + r, y0))
    pen.closePath()
    return p


def is_empty(p):
    return not any(True for _ in p.contours)


def has_ink(p, x0, y0, x1, y1):
    return not is_empty(intersect(p, rect(x0, y0, x1, y1)))


def bounds(p):
    try:
        return p.bounds
    except Exception:
        return (0, 0, 0, 0)


def stem_widths(p, y):
    """Ink run widths along a 2-unit band at height y."""
    return [c.bounds[2] - c.bounds[0] for c in intersect(p, rect(-5000, y - 1, 5000, y + 1)).contours]


class CubicPen(BasePen):
    """Forward to `out`, converting quadratic segments to cubic (UFO/CFF friendly)."""

    def __init__(self, out):
        super().__init__(None)
        self.out = out

    def _moveTo(self, p): self.out.moveTo(p)
    def _lineTo(self, p): self.out.lineTo(p)
    def _curveToOne(self, a, b, c): self.out.curveTo(a, b, c)
    def _closePath(self): self.out.closePath()
    def _endPath(self): self.out.endPath()
