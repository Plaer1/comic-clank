"""pipeline/drawn recipes: symbols. OWNER: worker KA (.clanker/futures/coverage.md).

  U+204E ⁎  LOW ASTERISK
  U+2117 ℗  SOUND RECORDING COPYRIGHT
  U+2280 ⊀  DOES NOT PRECEDE
  U+2281 ⊁  DOES NOT SUCCEED
  U+2296 ⊖  CIRCLED MINUS
  U+25B3 △  WHITE UP-POINTING TRIANGLE
  U+2606 ☆  WHITE STAR
  U+2661 ♡  WHITE HEART SUIT
  U+2727 ✧  WHITE FOUR POINTED STAR
  U+2741 ❁  EIGHT PETALLED OUTLINED BLACK FLORETTE
  U+274D ❍  SHADOWED WHITE CIRCLE
  U+275D ❝  HEAVY DOUBLE TURNED COMMA QUOTATION MARK ORNAMENT
  U+2981 ⦁  Z NOTATION SPOT
  U+2010 ‐  HYPHEN                    (audit 2026-11-29: neighbours of present characters)
  U+2011 ‑  NON-BREAKING HYPHEN
  U+2120 ℠  SERVICE MARK

Built on this font's own symbols where it has a near one (⁎ its asterisk, ℗ its ©, ⊖ its ⊜,
△ its ▲, ♡ its ♥, ❍ its ○, ❝ its “, ⦁ its •, ‐ ‑ its hyphen, ℠ its ™ with its S for the T);
the rest drawn with its round pen: ⊀ ⊁ at its minus' stroke, ☆ ✧ at the side of its ○ (the white
shapes' weight), ❁ with a finer pen.
"""
import math

from pathops import PathOpsError

from ..geom import Path, clean, embolden, intersect, is_empty, offset, rect, remap, thin
from ..mono import ITALIC_MID, hbolden
from .kit import Shape, bounds, difference, put, scale, translate, union
from .latin import (
    L,
    M,
    arc,
    at,
    away,
    biggest,
    disk,
    mid,
    one,
    outer_dir,
    pick,
    runs,
    tidy,
    touch,
    widen,
)

MARGIN = 30  # mono: white each side of the ink, like this font's ○ and ●


def outline(k):
    """Weight of this font's white shapes: the side of its ○."""
    c = k.part("circle")
    x0, y0, x1, y1 = bounds(c)
    left = runs(c, y=(y0 + y1) / 2)[0]
    return left[1] - left[0]


def fit(k, p, stroke):
    """Mono: p made small enough for the cell (MARGIN each side), its strokes grown back."""
    x0, y0, x1, y1 = bounds(p)
    room = k.cell - 2 * MARGIN
    if not k.mono or x1 - x0 <= room:
        return p
    s = room / (x1 - x0)
    q = scale(p, s, s, (x0 + x1) / 2, y0)
    return embolden(q, (1 - s) * stroke / 2)


def low_asterisk(k):
    """⁎: this font's asterisk set down on the baseline."""
    return Shape(put(k.part("asterisk"), bottom=0))


def pen_P(k, h, w):
    """A P drawn with the pen, `h` high: stem, bowl over the upper half, round joins."""
    w = min(w, 0.24 * h)                    # the bowl's eye stays open
    yt, yb = h / 2 - w / 2, -h / 2 + w / 2
    bh = 0.56 * (h - w)                     # bowl height, pen centre
    rb = bh / 2
    bw = max(0.62 * (h - w), rb + 0.2 * h)   # bowl reach from the stem, pen centre
    ym = yt - bh
    return k.stroke(f"{M(0, yb)} {L(0, yt)} {L(bw - rb, yt)} {arc(bw - rb, yt - rb, rb, rb, 90, -90)} {L(0, ym)}", w=w)


def phonogram(k):
    """℗: this font's ©, its C swapped for a P drawn with the pen at the C's height and weight."""
    c = k.part("copyright")
    hole = biggest(c, hole=True).bounds
    letter = pick(c, lambda q: hole[0] < q.bounds[0] and q.bounds[2] < hole[2] and hole[1] < q.bounds[1] and q.bounds[3] < hole[3])
    ring = difference(c, letter)
    lx0, ly0, lx1, ly1 = bounds(letter)
    weight = runs(letter, y=(ly0 + ly1) / 2)[0]
    P = pen_P(k, ly1 - ly0, weight[1] - weight[0])
    cx, cy = (hole[0] + hole[2]) / 2, (hole[1] + hole[3]) / 2
    px, py = mid(P)
    return Shape(union(ring, translate(P, cx - px, cy - py)), base="copyright")


def op_stroke(k):
    """This font's operator stroke: the minus."""
    b = bounds(k.part("minus"))
    return b[3] - b[1]


def slash_slant(k):
    """dx/dy of this font's steep negation slash (its ≢; its ≠ where that is missing), read
    above and below the bars where only the slash has ink."""
    name = "uni2262" if "uni2262" in k.gs else "notequal"
    p = k.part(name)
    x0, y0, x1, y1 = bounds(p)
    w = op_stroke(k)
    narrow = lambda rs: min(rs, key=lambda r: r[1] - r[0])
    lo, hi = narrow(runs(p, y=y0 + w)), narrow(runs(p, y=y1 - w))
    return ((hi[0] + hi[1]) / 2 - (lo[0] + lo[1]) / 2) / ((y1 - w) - (y0 + w))


def holes(p):
    """The holes of p (contours turning the other way from its biggest one)."""
    return [c for c in p.contours if c.clockwise != outer_dir(p) and abs(c.area) >= 30]


# ⊀ ⊁. In the heavy weights the <'s box has no room for the point, a white counter, the slash and
# the arms' ends past it (Sans Bold: the arms run together for 40 % of their length), so those
# weights draw them bigger, then lighter: the least change that keeps the counter open. Every
# weight then has the same contours (compatible masters).
LEAN = 1.0    # the slash leans as the font's own negation slash (≢) does
OPEN = 0.2    # the counter between point, arms and slash holds a circle of this radius, in strokes
CLEAR = 0.25  # white between the slash and each arm's end, in strokes
WIDE = 1.15   # the arms' box: this many times the <'s width (Apple Symbols' ≺ is as wide as high)
GROW, THIN = 0.15, 0.35   # most the heavy weights may grow (size) and then lose (stroke)


def precedes(k, kw, s, room=1e9):
    """≺ in the box of this font's < (s times it, WIDE times as wide, at most room wide; same
    middle), stroke kw times the minus': two
    arms from the corners to a point on the left, nearly straight by the point and bending out
    towards their ends (4 and 10 degrees off their chord), as Apple Symbols draws them.
    -> (arms, point x, length W, axis y, half opening h, stroke w, slash bottom y, slash top y)"""
    w = kw * op_stroke(k)
    lx0, ly0, lx1, ly1 = bounds(k.part("less"))
    cx, cy = (lx0 + lx1) / 2, (ly0 + ly1) / 2
    bw, bh = min(s * WIDE * (lx1 - lx0), room), s * (ly1 - ly0)
    x0, W, h = cx - bw / 2 + w / 2, bw - w, bh / 2 - w / 2
    th, hl = math.atan2(h, W), 0.36 * math.hypot(W, h)
    a0, a1 = th - math.radians(4), th + math.radians(10)
    d = []
    for sg in (1, -1):
        ex, ey = x0 + W, cy + sg * h
        c_end = (ex - hl * math.cos(a1), ey - sg * hl * math.sin(a1))
        c_pt = (x0 + hl * math.cos(a0), cy + sg * hl * math.sin(a0))
        d.append(((ex, ey), c_end, c_pt))
    (e, ce, cp), (f, fe, fp) = d
    path = (f"{M(*e)} C {ce[0]:.1f} {ce[1]:.1f} {cp[0]:.1f} {cp[1]:.1f} {x0:.1f} {cy:.1f} "
            f"C {fp[0]:.1f} {fp[1]:.1f} {fe[0]:.1f} {fe[1]:.1f} {f[0]:.1f} {f[1]:.1f}")
    return k.stroke(path, w=w), x0, W, cy, h, w, cy - 0.56 * bh, cy + 0.56 * bh


def crossed(k, t, force=False):
    """⊀ with room t (0: the <'s box and the minus' stroke; up to 1: GROW bigger, then THIN lighter),
    the slash in the middle of the arms or as near it as an OPEN counter and CLEAR arm ends allow.
    -> (path, centre of the arms' box), or None where room t is too little (force: the slash as
    far out as it goes instead)."""
    lb = bounds(k.part("less"))
    cx = (lb[0] + lb[2]) / 2 + ITALIC_MID * k.tan          # mono: the <'s middle, deslanted as mono.py judges a cell
    room = 2 * min(cx - MARGIN, k.cell - MARGIN - cx) if k.mono else 1e9
    arms, x0, W, cy, h, w, ya, yb = precedes(k, 1 - THIN * max(0, 2 * t - 1), 1 + GROW * min(1, 2 * t), room)
    lean = LEAN * slash_slant(k)

    def cross(f):
        sx = x0 + f * W
        return union(arms, k.stroke(f"{M(sx + (ya - cy) * lean, ya)} {L(sx + (yb - cy) * lean, yb)}", w=w))

    def open_(f):
        hs = holes(cross(f))
        return len(hs) == 1 and not is_empty(thin(clean(one(hs[0])), OPEN * w))

    hi = (W - h * lean - (1 + CLEAR) * w * math.hypot(lean, 1)) / W   # further out, the upper arm's end runs into the slash
    if hi < 0.4 or not open_(hi):
        return (cross(max(hi, 0.5)), (x0 + W / 2, cy)) if force else None
    if open_(min(0.5, hi)):
        return cross(min(0.5, hi)), (x0 + W / 2, cy)
    lo = 0.5
    for _ in range(5):
        lo, hi = (lo, (lo + hi) / 2) if open_((lo + hi) / 2) else ((lo + hi) / 2, hi)
    return cross(hi), (x0 + W / 2, cy)


def negated(k, succeeds):
    """⊀ ⊁ (as Apple Symbols draws them): ≺ the size of this font's < and as wide open, crossed by
    a negation slash in the middle of its arms (crossed()); the least room t that works, found by
    halving. ⊁ is ⊀ turned half round: its slash leans the same way."""
    got = crossed(k, 0)
    if got is None:
        lo, hi, got = 0.0, 1.0, crossed(k, 1)
        for _ in range(6):
            mid_ = crossed(k, (lo + hi) / 2)
            lo, hi, got = (lo, (lo + hi) / 2, mid_) if mid_ else ((lo + hi) / 2, hi, got)
    p, (cx, cy) = got or crossed(k, 1, force=True)   # a family heavier than any so far: compat will say so
    if succeeds:
        p = remap(p, lambda x, y: (2 * cx - x, 2 * cy - y))
    # mono: drawn on the <'s middle, so left where the < is (the kit's centring on the mid-height
    # runs would push this lopsided ink against the cell edge)
    return Shape(p, base="less" if k.mono else "")


def circled_minus(k):
    """⊖: this font's ⊜ with one of its bars, drawn out to 0.6 of the ring's inside (a minus
    reads longer than an equals' bars), set in the middle of the ring."""
    p = k.part("uni229C")
    outer = biggest(p, hole=False)
    hole = biggest(p, hole=True)
    ring = pick(p, lambda c: c.bounds in (outer.bounds, hole.bounds))
    bars = [c for c in p.contours if c.bounds not in (outer.bounds, hole.bounds)]
    bar = one(min(bars, key=lambda c: c.bounds[1]))
    hx0, hy0, hx1, hy1 = hole.bounds
    bx0, _, bx1, _ = bounds(bar)
    bar = widen(bar, (bx0 + bx1) / 2, max(0.0, 0.6 * (hx1 - hx0) - (bx1 - bx0)))
    q = union(ring, put(bar, cy=(hy0 + hy1) / 2, dx=(hx0 + hx1) / 2))
    return Shape(fit(k, q, outline(k)))


def white_triangle(k):
    """△: this font's ▲ hollowed out, its side at the weight of the ○."""
    t = k.part("triagup")
    return Shape(fit(k, difference(t, thin(t, outline(k))), outline(k)))


def white_heart(k):
    """♡: this font's ♥ hollowed out, its side at the weight of the ○."""
    h = k.part("heart")
    return Shape(fit(k, difference(h, thin(h, outline(k))), outline(k)))


def size(k):
    """Height of the drawn dingbats: a little over this font's ●, which is x-height high."""
    b = bounds(k.part("uni25CF"))
    return 1.12 * (b[3] - b[1])


def hollow(k, d, w):
    """The closed outline d drawn with the pen at width w: grown by w/2 (round points), its inside
    shrunk by w/2 (the hole)."""
    f = k.fill(d)
    return difference(embolden(f, w / 2), thin(f, w / 2))


def white_star(k):
    """☆: a five-pointed star drawn round with the pen, standing on the baseline."""
    w = outline(k)
    H = size(k)
    c36, s72 = math.cos(math.radians(36)), math.sin(math.radians(72))
    if k.mono:
        H = min(H, (k.cell - 2 * MARGIN - w) / (2 * s72) * (1 + c36) + w)
    R = (H - w) / (1 + c36)
    r = 0.46 * R
    cy = R * c36 + w / 2
    pts = [at(0, cy, R if i % 2 == 0 else r, R if i % 2 == 0 else r, 90 + i * 36) for i in range(10)]
    return Shape(hollow(k, M(*pts[0]) + " " + " ".join(L(*q) for q in pts[1:]) + " Z", w))


def four_star(k):
    """✧: a four-pointed star, its sides curving in, drawn with the pen."""
    w = outline(k)
    H = 1.12 * size(k)
    if k.mono:
        H = min(H, k.cell - 2 * MARGIN)
    a = (H - w) / 2
    cy = a + w / 2
    c = 0.42
    pts = [(0, a), (a, 0), (0, -a), (-a, 0)]
    d = M(0, cy + a)
    for (px, py), (qx, qy) in zip(pts, pts[1:] + pts[:1]):
        d += f" C {px * c:.1f} {cy + py * c:.1f} {qx * c:.1f} {cy + qy * c:.1f} {qx:.1f} {cy + qy:.1f}"
    return Shape(hollow(k, d + " Z", w))


def circle3(a, b, c):
    """Centre and radius of the circle through three points."""
    (ax, ay), (bx, by), (cx, cy) = a, b, c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)


def drop(cx, cy, a, ri, de, re):
    """A teardrop along the direction a (degrees) from (cx, cy): its point ri out, its round
    end a circle of radius re, de out."""
    t = math.radians(a)
    ex, ey = cx + de * math.cos(t), cy + de * math.sin(t)
    tx, ty = cx + ri * math.cos(t), cy + ri * math.sin(t)
    gamma = math.acos(min(1.0, re / (de - ri)))   # at the round end's centre, between the point and a tangent point
    pts = [(tx, ty)] + [(ex + re * math.cos(t + math.pi + sg * gamma), ey + re * math.sin(t + math.pi + sg * gamma)) for sg in (1, -1)]
    tri = Path()
    pen = tri.getPen()
    pen.moveTo(pts[0])
    pen.lineTo(pts[1])
    pen.lineTo(pts[2])
    pen.closePath()
    return union(disk(ex, ey, re), tri)


def florette(k):
    """❁ (as Zapf Dingbats and Arial Unicode draw it): eight petals round a ring, drawn with a
    fine pen, the petals sharing their sides, a black drop in each one."""
    n, half = 8, 22.5
    D = size(k) * 1.15
    if k.mono:
        D = min(D, k.cell - 2 * MARGIN)
    w = min(0.62 * k.t, 0.07 * D)          # the accents' pen, lighter where eight petals have no room for it
    g = 0.5 * w                             # white round each drop
    R = D / 2 - w / 2                       # the rim at the petal tips (pen centre)
    cy = D / 2
    rv = 0.8 * R                            # where neighbouring petals part
    rc = max(0.2 * R, 1.2 * w)              # the ring in the middle (pen centre)
    paths = [k.ellipse(0, cy, rc, rc)]
    for i in range(n):
        a = 90 + i * 360 / n
        v0, v1, tip = at(0, cy, rv, rv, a - half), at(0, cy, rv, rv, a + half), at(0, cy, R, R, a)
        ux, uy, rr = circle3(v0, tip, v1)
        a0 = math.degrees(math.atan2(v0[1] - uy, v0[0] - ux))
        a1 = math.degrees(math.atan2(v1[1] - uy, v1[0] - ux))
        while a1 < a0:
            a1 += 360
        paths.append(f"{M(*v0)} {arc(ux, uy, rr, rr, a0, a1)}")
        paths.append(f"{M(*at(0, cy, rc, rc, a + half))} {L(*v1)}")   # the side shared with the next petal
    p = k.stroke(*paths, w=w)
    # the drops: the largest round end the petal holds, the point where the petal still has room
    s = math.sin(math.radians(half))
    du = math.hypot(ux, uy - cy)            # the scallop's centre, out along its petal (all alike)
    best = max((min(de * s - w / 2 - g, rr - w / 2 - g - abs(de - du)), de) for de in [rc + w + j for j in range(0, int(R), 2)])
    re, de = best
    ri = max(rc + w / 2 + g + 0.3 * w, (w / 2 + g) / s + 0.3 * w)
    for i in range(n):
        dr = drop(0, cy, 90 + i * 360 / n, ri, de, re)
        for _ in range(12):                 # keep its white at least g wide
            if not touch(p, dr, 0.9 * g):
                break
            re *= 0.94
            dr = drop(0, cy, 90 + i * 360 / n, ri, de, re)
        p = union(p, dr)
    return Shape(p)


def shadowed_circle(k):
    """❍: this font's ○ with a crescent shadow on the right (as Zapf Dingbats draws it): the
    right half of its outside drawn out sideways, so the shadow is nothing at the top and the
    bottom and thickest at the middle."""
    c = k.part("circle")
    outer = one(biggest(c, hole=False))
    hole = one(biggest(c, hole=True))
    x0, y0, x1, y1 = bounds(outer)
    cx = (x0 + x1) / 2
    d = 0.16 * (x1 - x0)
    right = intersect(scale(outer, 1 + 2 * d / (x1 - x0), 1, cx), rect(cx, y0 - 10, x1 + 2 * d, y1 + 10))
    return Shape(fit(k, difference(union(outer, right), hole), outline(k)))


def heavy_quotes(k):
    """❝: this font's “ three quarters bigger and made heavy (each comma grown by a quarter of the
    stem, the pair moved apart by as much, so the white between them stays), its top a little
    over the quotes' top."""
    q = k.part("quotedblleft")
    x0, y0, x1, y1 = bounds(q)
    s, d = 1.75, 0.25 * k.stem
    left, right = sorted(scale(q, s, s, (x0 + x1) / 2, y1).contours, key=lambda c: c.bounds[0])
    a = embolden(one(left), d)
    p = union(a, away(a, translate(embolden(one(right), d), 2 * d), 0.3 * k.stem, 4, 0))
    return Shape(fit(k, put(p, top=y1 + d), 0.0))


def spot(k):
    """⦁: this font's bullet, a third bigger, on the same middle."""
    b = k.part("bullet")
    cx, cy = mid(b)
    return Shape(scale(b, 1.3, 1.3, cx, cy))


def hyphen(k):
    """‐ ‑: this font's hyphen, the same drawing and advance."""
    return Shape(k.part("hyphen"), base="hyphen")


def service_mark(k):
    """℠: this font's ™ with an S for its T. The ™'s M as it is (cut off along its left leg where the
    T's arm runs into it, as in Bold Italic); the S this font's S, as tall and as wide next to that M
    as the capital S is next to the capital M, its sides as heavy as the T's stem and its bars as the
    T's arm (scaled, grown, then grown sideways). Where the ™ is so heavy for its size that the S
    would close up (Bold, Slab) the bars are lighter: each opening of the S keeps 0.9 of a bar (Slab
    Bold's own S: 0.8 to 1.0). As far from the M as the capitals S and M stand apart, scaled; the
    pair centred where the ™'s letters are, on the ™'s advance."""
    tm = k.part("trademark")
    x0, y0, x1, y1 = bounds(tm)
    h = y1 - y0
    ya, yb = y0 + 0.27 * h, y0 + 0.45 * h             # under the T's arm: the T's stem, then the M's legs
    low = runs(tm, y=ya)
    xt = (low[0][0] + low[0][1]) / 2
    m = pick(tm, lambda c: c.bounds[0] > xt)
    if is_empty(m):                                     # one contour: cut along the M's left leg
        xa, xb = low[1][0], runs(tm, y=yb)[1][0]
        edge = lambda y: xa + (y - ya) * (xb - xa) / (yb - ya) - 1.5  # noqa: E731
        m = one(biggest(intersect(tm, k.fill(f"{M(edge(y0 - 9), y0 - 9)} {L(5000, y0 - 9)} {L(5000, y1 + 9)} "
                                                  f"{L(edge(y1 + 9), y1 + 9)} Z"))))
    mx0, my0, mx1, my1 = bounds(m)
    S, Mc = k.part("S"), k.part("M")
    sx0, sy0, sx1, sy1 = bounds(S)
    cx0, cy0, cx1, cy1 = bounds(Mc)
    sh = (my1 - my0) / (cy1 - cy0)                      # the ™'s letters against the capitals
    hs = sh * (sy1 - sy0)                               # the small S's height
    stem = low[0][1] - low[0][0]                        # the T's stem
    arm = runs(tm, x=x0 + 0.3 * (low[0][0] - x0) + 2)[0]   # the T's arm, left of its stem
    bar = min(arm[1] - arm[0], hs / (3 + 2 * 0.9))
    v = runs(S, x=(sx0 + sx1) / 2)
    ts = ((v[0][1] - v[0][0]) + (v[-1][1] - v[-1][0])) / 2   # the S's bars: its top and bottom
    s = (hs - bar) / ((sy1 - sy0) - ts)
    grow, side = (bar - s * ts) / 2, (stem - bar) / 2
    sx = (sh * (sx1 - sx0) - 2 * grow - 2 * side) / (sx1 - sx0)   # as wide next to the M as the capitals are
    small = hbolden(grown(scale(S, sx, s), grow), side)
    bx0, by0, bx1, by1 = bounds(small)
    gap = sh * ((k.gs["S"].adv - sx1) + cx0)
    small = translate(small, mx0 - gap - bx1, my0 + sh * (sy0 - cy0) - by0)
    p = joined(small, m)
    return Shape(translate(p, mid(tm)[0] - mid(p)[0]), base="trademark")


# skia's boolean operations fail now and then on one exact geometry (℠: the S of Serif Dyslexic Mono
# Medium, 2026-11-29, whose outline carried 85 segments under half a unit before the polish). These
# try the same operation on a simplified copy, then with the amount changed by 1 %: the same shape to
# the eye. Where every try fails, the last error is raised.
def grown(p, d):
    """offset(p, d), as above when skia fails."""
    tries = (lambda: offset(p, d), lambda: offset(clean(p), d), lambda: offset(clean(p), 1.01 * d), lambda: offset(clean(p), 0.99 * d))
    for f in tries[:-1]:
        try:
            return f()
        except PathOpsError:
            continue
    return tries[-1]()


def joined(a, b):
    """union(a, b), as above when skia fails (a moved by a hundredth of a unit for the last try)."""
    tries = (lambda: union(a, b), lambda: union(clean(a), clean(b)), lambda: union(clean(translate(a, 0.011, -0.009)), clean(b)))
    for f in tries[:-1]:
        try:
            return f()
        except PathOpsError:
            continue
    return tries[-1]()


RECIPES = tidy({
    0x204E: low_asterisk,
    0x2117: phonogram,
    0x2280: lambda k: negated(k, False),
    0x2281: lambda k: negated(k, True),
    0x2296: circled_minus,
    0x25B3: white_triangle,
    0x2606: white_star,
    0x2661: white_heart,
    0x2727: four_star,
    0x2741: florette,
    0x274D: shadowed_circle,
    0x275D: heavy_quotes,
    0x2981: spot,
    0x2010: hyphen,
    0x2011: hyphen,
    0x2120: service_mark,
})
