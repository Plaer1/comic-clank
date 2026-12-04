"""S12 slab: Comic Clank Slab and Slab Serif. OWNER: S12 worker.

Contract:
  slabify(gs, family, weight, italic) -> GlyphSet   (new set; input untouched)
    gs = the flat (dynamics s=0) Bold merged base, before spacing. Returns the finished
    glyph set for the family (proportional spacing, slabs for SlabSerif, heavy transform
    per config.SLAB), ready for features_for. Look = canon "Slab families" (demo_sleek S4).

Stage order (as the approved demo): proportionalize (Bold metrics) -> serifize at Bold stems
(SlabSerif) -> heavy transform. Slabs are detected on Bold stems, then thicken with them.

Heavy transform, every glyph (Latin, Fira-derived, ligatures), italics in unslanted space:
  - x scaled by SLAB width, embolden d = (stem - Bold stem * width) / 2 per side, shifted right
    d - tighten, adv * width + 2 (d - tighten);
  - vertical growth dy = min(d, Regular's d): Bold keeps Regular's bars, so counters stay open;
  - heights don't grow with the weight (unlike the demo, whose x top was 530 + overshoot + d):
    before the embolden a y map raises bottoms by dy and drops tops by dy, linear in between.
    Baseline, descender, cap and ascender levels stay where the Bold base has them. True
    lowercase (Ll, and unencoded alternates/ligatures of Ll; S2 rules, never caps or digits)
    maps its x top to SLAB xh; combining above-marks ride along;
  - detached pieces above the body (i dot, accents) move up 2 dy, so their gap is kept; a comma
    or iota under a letter moves down, and the caron of ď ľ ť right, where it would come closer than GAP; any
    other pieces the embolden would merge (dieresis dots, ! ? quotes) grow apart, keeping GAP;
  - growth into closed counters capped at sans.HOLE_CAP;
  - a notch the growth would fill from end to end (the white between the bars of €) stops it: less vertical
    growth, a wider letter, or less growth (_glyph);
  - .liga art: x -> width * x + g(x), g flat at each cell's plain-glyph offset over the middle 60%
    of the cell, ramping between, so bodies match plain text and bars stay joined (S6 contract);
  - ink cut flat at the box edges (.seq joins, tiling glyphs, vertical line tiles) is clipped back
    to the new box, so tiles stay flush;
  - S3 exempt cells (box drawing, braille, powerline ...) untouched: 600, Bold Fira weight;
  - every embolden is area + winding guarded (sans.grow_guarded).
"""
import math
import unicodedata

import pathops
from fontTools.pens.basePen import BasePen

from . import comicify, config as C, italic as I, proportional, sans, serif, topology, unweld
from .geom import Path, bounds, clean, difference, embolden, intersect, is_empty, rect, remap, thin, translate, union

BOLD_STEM = C.stem("Bold", flat=True)  # 106.7: the flat Bold core's stem
PLATEAU = 0.3  # half-width of a ligature cell's plain-glyph plateau, as a share of the cell
GAP = 28       # white kept between separate pieces of a glyph (or their own gap, if smaller)
STEPS = 4      # grow-apart resolution
SLOT = 1.25 * GAP  # width of a reopened gap (_reopen)
SHUT, SHUT_WIDE = 4, 6  # strips (of comicify.GAP_STRIPS) of one notch the growth may not fill: between level bars, between uprights
TRACE = False  # print what _reopen did with each pocket
CAPS = (sans.HOLE_CAP, 8, 4, 0)  # growth allowed into a counter: the first that keeps their number
KEEP = 3 * topology.DUST  # units^2 a kept counter keeps at least (when the base's counters are twice that)
MERGED = []    # glyphs whose grow-apart failed (plain embolden used; pieces may touch)
UNGROWN = []   # glyphs the guard kept un-emboldened
_LINE = comicify._line_map()
LINE_BOX = (_LINE(comicify.FIRA_BOX[0]), _LINE(comicify.FIRA_BOX[1]))  # vertical tiles' y extent


def params(weight):
    """(width factor, embolden per side, tighten per side, vertical growth per side)."""
    k, t = C.SLAB["width"], C.SLAB["tighten"]
    d = {w: (st - BOLD_STEM * k) / 2 for w, st in C.SLAB["stem"].items()}
    return k, d[weight], t, min(d[weight], d["Regular"])


def _grow(p, r, a):
    """Embolden r sideways, r * a up and down (a <= 1)."""
    if a >= 1:
        return embolden(p, r)
    return remap(embolden(remap(p, lambda x, y: (x, y / a)), r), lambda x, y: (x, y * a))


def _join(ps):
    out = Path()
    pen = out.getPen()
    for q in ps:
        q.draw(pen)
    return out


def _try(fn, a0):
    """fn() if it is sound (no lost ink, no mis-wound contour, no PathOpsError), else None."""
    try:
        q = fn()
    except pathops.PathOpsError:
        return None
    a = sans.ink(q)
    return q if a >= 0.99 * a0 and abs(q.area) <= 1.01 * a else None


def _steady(fn, q, good):
    """fn(q) if good(result), else fn run a hair off (skia misfires on some exact coordinates:
    thin(D, 1) kept 7k of the 32k D of SemiBold ␑; a 72k piece of SemiBold Italic κ grew to 53k).
    None if no try is good."""
    for dx, dy in ((0.0, 0.0), (0.013, 0.007), (-0.011, 0.009)):
        try:
            r = translate(fn(translate(q, dx, dy)), -dx, -dy) if dx else fn(q)
        except pathops.PathOpsError:
            continue
        if good(r):
            return r
    return None


def _apart(ps, d, a):
    """Grow pieces in steps, each stopping GAP short of the others (or at its own outline).
    A step skia damages (a union that lost part of the piece; slivers where the keep-out runs
    along the piece's own edge, the ring of Bold ©) is drawn again without the union, then with
    the keep-out held a unit off the piece; the grown piece and the check's core are drawn a
    hair off when skia's own result is impossible (_steady). A piece sits a step out only when
    every way comes back damaged: each sat-out step cost a quarter of its growth (SemiBold |]
    and Bold © ‰ came out lighter than the weight below)."""
    for _ in range(STEPS):
        nxt = []
        for i, q in enumerate(ps):
            keep_out = _grow(_join(ps[:i] + ps[i + 1:]), d / STEPS + GAP, a)
            a0 = sans.ink(q)
            grown = _steady(lambda x: _grow(x, d / STEPS, a), q, lambda r: sans.ink(r) >= a0)
            # no sound grown at any try (the = bars of Medium Italic !==): no bound, the union alone, as before
            most = sans.ink(grown) * 1.01 + 1 if grown is not None else None  # (its ink reads up to 0.2% low: ῼ)
            grown = grown if grown is not None else _grow(q, d / STEPS, a)
            core = _steady(lambda x: thin(x, 1.0), q, lambda r: sans.ink(r) >= 0.8 * a0) or q  # checks clear of the edge
            ac = sans.ink(core)
            g = None
            for fn in (lambda: union(q, difference(grown, keep_out)),
                       lambda: difference(grown, difference(keep_out, q)),
                       lambda: difference(grown, difference(keep_out, embolden(q, 1.0)))):
                g = _try(fn, a0)
                if g is not None and most is not None and sans.ink(g) > most:  # skia filled a counter (the ring of
                    g = _try(lambda g=g: intersect(g, grown), a0)  # Bold ©): keep what the step can add
                if g is not None and (most is None or sans.ink(g) <= most) and sans.ink(intersect(g, core)) >= 0.995 * ac:
                    break
                g = None
            if g is not None:  # growth the keep-out cut loose from its piece goes (specks: the grow-apart
                g = _join([c for c in proportional.pieces(g) if not is_empty(intersect(c, q))])  # of E002 failed)
            nxt.append(q if g is None else g)
        ps = nxt
    return clean(_join(ps))


def _cut_apart(ps, d, a):
    """Each piece grown on its own; the largest keeps all of it, every other is cut GAP clear of the rest."""
    ps = sorted(ps, key=lambda q: -sans.ink(q))
    done = [_grow(ps[0], d, a)]
    for i, q in enumerate(ps[1:], 1):
        rest = embolden(clean(_join(done + ps[i + 1:])), GAP)
        g = difference(_grow(q, d, a), rest)
        done.append(g if not is_empty(g) and len(proportional.pieces(g)) == 1 else difference(q, rest))
    return clean(_join(done))


def _bold(p, d, a, name):
    """Embolden d (vertically d * a); dots, accents and other separate pieces never merge.
    Each step falls back when skia fails; None if nothing sound came out."""
    a0, bold, ps = sans.ink(p), None, proportional.pieces(p)
    if len(ps) > 1:
        wide = _try(lambda: _grow(p, d + GAP / 2, a), a0)
        if wide is None or len(proportional.pieces(wide)) < len(ps):
            def whole(w):
                return w is not None and len(proportional.pieces(w)) == len(ps)
            # skia fuses the pieces on some exact amounts (☺ at SemiBold): a hair more or less, then
            # the largest piece grown freely with the others cut clear of it, then from spread pieces
            tries = [lambda dd=dd: _apart(ps, dd, a) for dd in (d, d * 0.97, d * 1.03)] + [lambda: _cut_apart(ps, d, a)] \
                + [lambda s=s: _apart(unweld.spread(ps, s), d, a) for s in (25, 50, 75)]
            for fn in tries:
                w = _try(fn, a0)
                if whole(w):
                    bold = w
                    break
            if bold is None:
                MERGED.append(name)  # plain embolden instead: pieces may touch
    return bold if bold is not None else _try(lambda: _grow(p, d, a), a0)


def _holes(p):
    """Closed counters of p, one filled path each (specks the topology check ignores are skipped)."""
    return [h for h in proportional.pieces(sans.counters(p)) if abs(h.area) >= topology.DUST]


def _embolden(p, d, a, name):
    """_bold, with growth into closed counters capped: at sans.HOLE_CAP, or at the first smaller
    cap that keeps their number (a narrow counter fills at 13, a waisted one splits in two). A
    counter left as a speck (under KEEP units^2, the base's counters being larger) is not kept:
    polish's refit takes it under topology.DUST (Slab Light U+E001: 1365 units^2 -> 32 -> 26)."""
    bold = _bold(p, d, a, name)
    if bold is None:
        return Path()  # unsound: grow_guarded retries, then keeps the input and counts it
    old, a0 = sans.counters(p), sans.ink(p)
    if is_empty(old):
        return bold
    base = _holes(p)
    n, best = len(base), None
    least = min([KEEP] + [0.5 * abs(h.area) for h in base])
    for c in CAPS:
        q = bold if d <= c else _try(lambda: difference(bold, thin(old, c) if c else old), a0)
        if q is None:
            continue
        best = best or q
        if sum(1 for h in _holes(q) if not is_empty(intersect(h, old)) and abs(h.area) >= least) == n:
            return q
    return best or bold


# ---------- reopening white the embolden closed (pure Python on flattened outlines) ----------

class _FlatPen(BasePen):
    """Collects closed polylines with points at most ~step apart."""

    def __init__(self, step):
        super().__init__(None)
        self.step, self.out, self.pts = step, [], None

    def _moveTo(self, p):
        self._closePath()
        self.pts = [p]

    def _lineTo(self, b):
        a = self.pts[-1]
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / self.step + 0.999))
        self.pts.extend((a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(1, n + 1))

    def _curveToOne(self, b, c, e):
        ctl = (self.pts[-1], b, c, e)
        span = sum(math.hypot(q[0] - r[0], q[1] - r[1]) for q, r in zip(ctl, ctl[1:]))
        n = max(2, int(span / self.step + 0.999))
        for i in range(1, n + 1):
            t = i / n
            u = 1 - t
            w = (u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t)
            self.pts.append((sum(k * q[0] for k, q in zip(w, ctl)), sum(k * q[1] for k, q in zip(w, ctl))))

    def _closePath(self):
        pts, self.pts = self.pts, None
        if not pts:
            return
        if pts[-1] != pts[0]:
            self.pts = [pts[-1]]
            self._lineTo(pts[0])
            pts, self.pts = pts + self.pts[1:], None
        keep = [q for i, q in enumerate(pts) if i == 0 or math.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) > 1e-6]
        if len(keep) > 2 and math.hypot(keep[0][0] - keep[-1][0], keep[0][1] - keep[-1][1]) < 1e-6:
            keep.pop()
        if len(keep) > 2:
            self.out.append(keep)

    _endPath = _closePath


def _flat_contours(p, step):
    """Each contour of p as a closed polyline with points at most ~step apart."""
    pen = _FlatPen(step)
    p.draw(pen)
    pen._closePath()
    return pen.out


def _inside(polys, x, y):
    """Even-odd: is (x, y) inside the polylines taken together?"""
    odd = False
    for pts in polys:
        x0, y0 = pts[-1]
        for x1, y1 in pts:
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                odd = not odd
            x0, y0 = x1, y1
    return odd


def _medial(polys, box, rmax, step):
    """Middle lines of the white of the outline `polys` where it is under 2 rmax wide, inside
    `box`: for each outline point the centre of the largest circle that touches it there and
    holds no other outline point. -> [[(x, y, r), ...]], one list per unbroken stretch, in
    outline order (so a line runs into each fork, bowl or crotch and back out)."""
    x0, y0, x1, y1 = box
    cell = rmax
    grid = {}
    for pts in polys:
        for x, y in pts:
            if x0 - 2 * rmax <= x <= x1 + 2 * rmax and y0 - 2 * rmax <= y <= y1 + 2 * rmax:
                grid.setdefault((int(x // cell), int(y // cell)), []).append((x, y))

    def blocked(cx, cy, r):
        lim = (r - 0.5) ** 2
        gx, gy = int(cx // cell), int(cy // cell)
        for i in (gx - 1, gx, gx + 1):
            for j in (gy - 1, gy, gy + 1):
                for x, y in grid.get((i, j), ()):
                    if (x - cx) ** 2 + (y - cy) ** 2 < lim:
                        return True
        return False

    chains = []
    for pts in polys:
        n = len(pts)
        # which side is white: step off the outline at a few points and look
        votes = 0
        for i in range(0, n, max(1, n // 7)):
            (ax, ay), (bx, by) = pts[i - 1], pts[(i + 1) % n]
            L = math.hypot(bx - ax, by - ay) or 1.0
            nx, ny = (ay - by) / L, (bx - ax) / L
            votes += -1 if _inside(polys, pts[i][0] + 1.5 * nx, pts[i][1] + 1.5 * ny) else 1
        sgn = 1 if votes >= 0 else -1
        row = []
        for i, (x, y) in enumerate(pts):
            c = None
            if x0 <= x <= x1 and y0 <= y <= y1:
                (ax, ay), (bx, by) = pts[i - 1], pts[(i + 1) % n]
                L = math.hypot(bx - ax, by - ay) or 1.0
                nx, ny = sgn * (ay - by) / L, sgn * (bx - ax) / L
                if blocked(x + rmax * nx, y + rmax * ny, rmax):
                    lo, hi = 0.0, rmax
                    for _ in range(11):
                        mid = (lo + hi) / 2
                        if blocked(x + mid * nx, y + mid * ny, mid):
                            hi = mid
                        else:
                            lo = mid
                    c = (x + lo * nx, y + lo * ny, lo)
            row.append(c)
        # unbroken stretches, taken round the contour's seam
        k = next((i for i, c in enumerate(row) if c is None), 0)
        row = row[k:] + row[:k]
        run = []
        for c in row + [None]:
            if c is not None and (not run or math.hypot(c[0] - run[-1][0], c[1] - run[-1][1]) <= 4 * step):
                run.append(c)
                continue
            if len(run) > 2:
                chains.append(run)
            run = [c] if c is not None else []
    return chains


def _simple(chain, a, b, trips=None):
    """chain[a..b] without its side trips: the middle line is walked the way the outline goes,
    into every fork and back out. trips: filled with (start, tip) of each trip dropped."""
    out, i = [], a
    while i <= b:
        out.append(chain[i])
        back = None
        for j in range(b, i + 3, -1):
            if math.hypot(chain[j][0] - chain[i][0], chain[j][1] - chain[i][1]) < 4:
                back = j
                break
        if back and trips is not None:
            tip = max(range(i, back), key=lambda k: math.hypot(chain[k][0] - chain[i][0], chain[k][1] - chain[i][1]))
            if math.hypot(chain[tip][0] - chain[i][0], chain[tip][1] - chain[i][1]) > 12:
                trips.append((i, tip))
        i = back if back else i + 1
    return out


def _ways(chain):
    """Every simple line through a walked middle line worth trying: end to end, and from each
    end to the tip of each fork."""
    trips = []
    out = [_simple(chain, 0, len(chain) - 1, trips)]
    for _, tip in trips:
        out += [_simple(chain, 0, tip), _simple(chain, tip, len(chain) - 1)]
    return [w for w in out if len(w) > 2]


def _slot(pts, width):
    """An even slot `width` wide along the polyline pts (smoothed), round ends."""
    n = len(pts)
    win = [pts[i - min(3, i, n - 1 - i):i + min(3, i, n - 1 - i) + 1] for i in range(n)]  # the ends stay put
    sm = [(sum(q[0] for q in w) / len(w), sum(q[1] for q in w) / len(w)) for w in win]
    # knots about a third of the width apart, joined by Catmull-Rom cubics
    knots, far = [sm[0]], width / 3
    for q in sm[1:-1]:
        if math.hypot(q[0] - knots[-1][0], q[1] - knots[-1][1]) >= far:
            knots.append(q)
    knots.append(sm[-1])
    out = Path()
    pen = out.getPen()
    pen.moveTo(knots[0])
    for i in range(len(knots) - 1):
        p0, p1, p2, p3 = knots[max(i - 1, 0)], knots[i], knots[i + 1], knots[min(i + 2, len(knots) - 1)]
        pen.curveTo((p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6),
                    (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6), p2)
    pen.endPath()
    out.stroke(width, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4)
    out.convertConicsToQuads()
    return clean(out)


RUNS_THROUGH = 0.15  # share of a pocket the slot must cover to stand in for it (the mouth of @'s ring: under 0.05; s: over 0.2)


def _reopen(bold, p, d, dy, name):
    """Undo white the embolden closed off: s's terminal reaching its spine, the spiral of @, the
    bar of a superior 3. Each new pocket is let out by one even slot (SLOT wide, smooth sides,
    round end), cut along the middle line of the base glyph's white: through the pocket and
    the bridged throat to the open white. A crotch the pocket ends in stays closed."""
    old = sans.counters(p)
    pockets = lambda q: [h for h in _holes(q) if is_empty(old) or is_empty(intersect(h, old))]
    new = pockets(bold)
    if not new:
        return bold
    step, rmax = 4.0, d + GAP
    bs = [bounds(h) for h in new]
    box = (min(b[0] for b in bs) - 2 * rmax, min(b[1] for b in bs) - 2 * rmax,
           max(b[2] for b in bs) + 2 * rmax, max(b[3] for b in bs) + 2 * rmax)
    ink = _flat_contours(bold, 6.0)
    pocket = [_flat_contours(h, 6.0) for h in new]
    area = lambda c: sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(c, c[1:] + c[:1]))
    sign = area(max(ink, key=lambda c: abs(area(c)))) > 0
    outers = [[c] for c in ink if (area(c) > 0) == sign]  # white inside one of these is shut in, whatever its size

    def label(x, y):
        for k, h in enumerate(pocket):
            if _inside(h, x, y):
                return k
        if _inside(ink, x, y):
            return "B"
        return "C" if any(_inside(h, x, y) for h in outers) else "O"

    found = []  # (reaches open white?, length inside pockets, pockets passed, points)
    opens = []  # middle-line points in the open white
    lines = [(w, [label(x, y) for x, y, _ in w]) for c in _medial(_flat_contours(p, step), box, rmax, step) for w in _ways(c)]
    # A middle line breaks where the outline turns a corner. One from a pocket and one from
    # the open white that stop inside a bridge within a slot's width of each other are one line.
    ends = [(c if e else c[::-1], l if e else l[::-1]) for c, l in lines for e in (0, 1) if l[-1 if e else 0] == "B"]
    for i, (ca, la) in enumerate(ends):      # each runs up to its end in the bridge
        for cb, lb in ends[i + 1:]:
            one_way = ("O" in la) != ("O" in lb) and any(isinstance(l, int) for l in (lb if "O" in la else la))
            if one_way and math.hypot(ca[-1][0] - cb[-1][0], ca[-1][1] - cb[-1][1]) < SLOT:
                lines.append((ca + cb[::-1], la + lb[::-1]))
    for chain, labels in lines:
        isp = [isinstance(l, int) for l in labels]
        opens += [c[:2] for c, l in zip(chain, labels) if l == "O"]
        if TRACE:
            print("  line", "".join(str(l) for l in labels), "r", [round(c[2]) for c in chain[::6]])
        # bridges: runs of B with a pocket or open white at both ends (a crotch tip has neither at one)
        keep = list(isp)
        i = 0
        while i < len(chain):
            j = i
            while j < len(chain) and labels[j] == "B":
                j += 1
            if j > i:
                if i and j < len(chain) and labels[i - 1] != "C" and labels[j] != "C" and (
                        labels[i - 1] != labels[j] or labels[j] == "O"):  # not out of a pocket and back into it
                    keep[i:j] = [True] * (j - i)
                i = j
            else:
                i += 1
        i = 0
        while i < len(chain):
            j = i
            while j < len(chain) and keep[j]:
                j += 1
            if j > i:
                if any(isp[i:j]) and "B" in labels[i:j]:
                    a, b = i, j  # on into the open white until that is as wide as the slot
                    while a > 0 and labels[a - 1] == "O" and chain[a][2] < d + SLOT / 2:
                        a -= 1
                    while b < len(chain) and labels[b] == "O" and chain[b - 1][2] < d + SLOT / 2:
                        b += 1
                    out = (i and labels[i - 1] == "O") or (j < len(chain) and labels[j] == "O")
                    found.append((bool(out), sum(isp[i:j]), {l for l in labels[i:j] if isinstance(l, int)}, [c[:2] for c in chain[a:b]]))
                i = j
            else:
                i += 1
    # one slot per pocket: the line that runs deepest into it (the white's middle line forks
    # into every corner of a pocket; the forks would stand as spurs)
    # Lines that reach the open white go first; one between two pockets is cut only while
    # one of them is still shut in.
    cut, done = Path(), set()
    for out, _, ks, pts in sorted(found, key=lambda f: (not f[0], -f[1])):
        if not ks <= done:
            cut = union(cut, _slot(pts, SLOT))
            if out or ks & done:
                done |= ks
    # a pocket no wider than two slots becomes the slot (one even channel); a wide one (the
    # bowl of germandbls) stays and is only let out
    # (only where the slot runs the pocket's length: the ring of Medium @ is such a pocket, shut at
    # its mouth, and with slots at the mouth alone it was filled from end to end: one blot)
    fill = [h for h in new if sans.ink(thin(h, SLOT)) < topology.DUST and sans.ink(intersect(h, cut)) >= RUNS_THROUGH * abs(h.area)] \
        if not is_empty(cut) else []
    tidy = lambda g: clean(_join([c for c in proportional.pieces(g) if abs(c.area) >= topology.DUST]))  # less skia's specks
    q = tidy(difference(union(bold, _join(fill)) if fill else bold, cut)) if not is_empty(cut) else bold
    # Pockets still shut (the middle line breaks at a corner, or the pocket is a speck no line
    # runs through): a speck is filled; anything larger gets a straight slot across the
    # bridge, from the nearest open white on a middle line.
    for _ in range(6):  # (a slot can land in white that is shut in too: go again)
        left = pockets(q)
        if not left:
            break
        for h in left:
            if abs(h.area) < SLOT * SLOT / 2:
                q = tidy(union(q, h))
                continue
            edge = [v for c in _flat_contours(h, 6.0) for v in c]
            # (an "open" point within half a GAP of the pocket is the pocket's own rim, mislabelled)
            near = min((t for t in ((math.hypot(ox - x, oy - y), (ox, oy), (x, y)) for ox, oy in opens for x, y in edge)
                        if t[0] > GAP / 2), default=None)
            if TRACE:
                print("  straight", name, "pocket", round(abs(h.area)), "nearest open", near and [round(near[0])] + [tuple(round(v) for v in t) for t in near[1:]], "limit", round(2 * d + SLOT))
            if near and near[0] <= 2 * d + SLOT:
                (ox, oy), (x, y) = near[1:]
                k = (near[0] + SLOT / 2) / near[0]  # on into the pocket by half a slot
                q = tidy(difference(q, _slot([(ox, oy), (ox + (x - ox) * k, oy + (y - oy) * k)], SLOT)))
    whole = lambda g: sum(1 for c in proportional.pieces(g) if abs(c.area) >= topology.DUST)
    ok = (q is not bold and len(pockets(q)) < len(new) and whole(q) == whole(bold)
          and sans.ink(q) >= 0.85 * sans.ink(bold) and abs(q.area) <= 1.01 * sans.ink(q))
    if TRACE:
        print("reopen", name, "ok" if ok else "REJECTED", "pockets", len(new), "->", len(pockets(q)), "lines", len(found),
              "pieces", whole(bold), "->", whole(q), "ink", round(sans.ink(bold)), "->", round(sans.ink(q)), "area", round(abs(q.area)))
    return q if ok else bold


def _guarded(p, d, a, name):
    if d <= 0:
        return p
    fails = sans.GUARD_FAILS["slab"]
    for dx, dy in ((0.0, 0.0), (-0.011, 0.009)):  # skia misfired twice on Regular </ (kept un-emboldened): a hair off
        sans.GUARD_FAILS["slab"] = fails
        q = translate(sans.grow_guarded(lambda r: _embolden(r, d, a, name), translate(p, dx, dy), "slab",
                                        reach=max(d, d * a)), -dx, -dy)
        if sans.GUARD_FAILS["slab"] == fails:
            break
    if sans.GUARD_FAILS["slab"] > fails:
        # a crowd of marks (Ω with breathing, accent and iota) defeats the grow-apart and the glyph
        # would stay at its input weight, light among heavy letters: retry from spread pieces
        ps = proportional.pieces(p)
        for s in (25, 50, 75, 100) if len(ps) > 1 else ():
            sp = _join(unweld.spread(ps, s))
            sans.GUARD_FAILS["slab"] = fails
            q2 = sans.grow_guarded(lambda r: _embolden(r, d, a, name), sp, "slab", reach=max(d, d * a))
            if sans.GUARD_FAILS["slab"] == fails:
                try:
                    return _reopen(q2, sp, d, d * a, name)
                except pathops.PathOpsError:
                    return q2
        sans.GUARD_FAILS["slab"] = fails + 1
        UNGROWN.append(name)
        return q
    try:  # after the guard: the slot may cut base ink where the base's own gap is under GAP
        return _reopen(q, p, d, d * a, name)
    except pathops.PathOpsError:
        return q


def _plug(q):
    """q with its pinholes filled: white under topology.DUST the embolden shut in. Too small to
    count, but polish's curve refit grows them (a 27 unit^2 hole in the crotch of Slab Medium
    four.numr and its superior became 30: a new hole)."""
    try:
        cs = list(clean(q).contours)
    except pathops.PathOpsError:
        return q
    if len(cs) < 2:
        return q
    outer = max(cs, key=lambda c: abs(c.area)).clockwise
    pins = Path()
    for c in cs:
        if c.clockwise != outer and abs(c.area) < topology.DUST:
            c.draw(pins.getPen())
    if is_empty(pins):
        return q
    return _try(lambda: union(q, pins), sans.ink(q)) or q


def _ymap(dy, t0, t1):
    """Pre-embolden y map: ink then grows dy up and down, so y <= 0 rises dy and the top level
    t0 lands on t1 - dy; linear between, constant shifts outside."""
    return lambda y: y + dy if y <= 0 else y + t1 - dy - t0 if y >= t0 else dy + y * (t1 - 2 * dy) / t0


def _flat(p, side, v, min_run):
    """Ink cut flat on the line x=v (sides l/r) or y=v (b/t), over at least min_run."""
    e = bounds(p)["lbrt".index(side)]
    if abs(e - v) > 0.5:
        return False  # ink runs past the line (j's tail): not a cut
    a = v - 1 if side in "rt" else v
    sec = intersect(p, rect(a, -5000, a + 1, 5000) if side in "lr" else rect(-5000, a, 5000, a + 1))
    if is_empty(sec):
        return False
    x0, y0, x1, y1 = sec.bounds
    return (y1 - y0 if side in "lr" else x1 - x0) >= min_run


def _cells(gs, g):
    """(old boundaries, part names) of a calt glyph's cells; one cell for anything else."""
    parts = g.name.split(".liga")[0].split("_") if ".liga" in g.name and not g.unicodes else [g.name]
    advs = [gs[c].adv if c in gs else C.MONO_ADV for c in parts[:-1]] + [g.adv]
    b = [-sum(advs[:-1])]
    for a in advs:
        b.append(b[-1] + a)
    return b, parts


def _is_lower(gs, name):
    g = gs.get(name)
    if g is None:
        return False
    if serif.SKIP_SFX & set(name.split(".")[1:]):
        return False  # superiors, numerators ...: not on the x-height
    us = g.unicodes or (gs[name.split(".")[0]].unicodes if name.split(".")[0] in gs else [])
    return bool(us) and unicodedata.category(chr(us[0])) == "Ll"


def _char(gs, g):
    us = g.unicodes or (gs[g.name.split(".")[0]].unicodes if g.name.split(".")[0] in gs else [])
    return chr(us[0]) if us else ""


def _is_letter(gs, g):
    return unicodedata.category(_char(gs, g) or " ")[0] == "L"


BESIDE = set("ďľťĽ")  # the caron stands beside the stem


def _beside(ps, d, dy):
    """The pieces of a BESIDE letter with the caron so far to the right that the growth leaves GAP, and how far (its
    advance grows by that). It was cut out of the stem's side and its own, with ragged edges, at every weight."""
    ps = sorted(ps, key=sans.ink)
    wide = [_grow(q, d + GAP / 2, dy / d if d > 0 else 1) for q in (_join(ps[1:]), ps[0])]
    for dx in range(0, 160, 4):
        if is_empty(intersect(wide[0], translate(wide[1], dx, 0))):
            return [translate(ps[0], dx, 0), *ps[1:]], dx
    return ps, 0


def _lift(gs, g, up, parts):
    """S2 lift_kind restricted to true lowercase: 'x' only for Ll (and alternates/ligatures of it),
    'shift' only for combining marks."""
    kind = sans.lift_kind(g, up)
    if kind == "shift" and not g.mark:
        return None  # spacing accents (` ^) are code punctuation here: the demo keeps them put
    if kind == "x" and not all(_is_lower(gs, c) for c in parts):
        return None
    if kind is None and not g.mark and not g.unicodes and all(_is_lower(gs, c) for c in parts):
        return "x"  # unencoded alternates (l.ss01) and ligatures (w_w_w.liga) of lowercase
    return kind


def _xmap(b_old, k, off):
    """x -> k*x + g(x): g = off[j] over the middle of cell j, linear in between, flat outside."""
    knots = []
    for j, o in enumerate(off):
        m, w = (b_old[j] + b_old[j + 1]) / 2, PLATEAU * (b_old[j + 1] - b_old[j])
        knots += [(m - w, o), (m + w, o)]

    def g(x):
        if x <= knots[0][0]:
            return knots[0][1]
        for (xa, ya), (xb, yb) in zip(knots, knots[1:]):
            if x <= xb:
                return ya if xb == xa else ya + (x - xa) * (yb - ya) / (xb - xa)
        return knots[-1][1]
    return lambda x: k * x + g(x)


def rule(gs, g, tan, xtop, cap):
    """(share of the vertical growth, widening, (embolden, vertical growth) at most): what keeps g's notches open (no
    SHUT strips of one filled) at Bold, which grows most. Level bars (€ ¥ ∊ ⊆ ⁶) give up some of the vertical growth; a
    letter with upright strokes as close (м Ҝ) is drawn wider; an operator, № ™ ⁴ or ₄ (⟰ ⊮) takes no more than the growth
    of the last weight that leaves it open. Other symbols (␖ �) stay as they grow. One decision, on the plain set, for
    every weight and both families: taken weight by weight, м was 12% wider at Bold alone and ⊈ thin at Regular."""
    k, d, t, dy = params("Bold")
    cut, cedilla = _hung(gs, g), {0xB8, 0x327} & set(g.unicodes)
    if g.name in ("four.numr", "four.dnom") or 0x2084 in g.unicodes:  # (drawn as ⁴)
        g = gs[gs.by_unicode()[0x2074]]
    if g.mark and not cedilla or not g.unicodes or is_empty(g.path):
        return 1.0, 1.0, None
    us = g.unicodes
    up = lambda p: remap(p, lambda x, y: (x - (y - I.OY) * tan, y)) if tan else p  # noqa: E731
    g = g.with_(path=up(g.path))
    if cut is not None or cedilla:  # the vertical growth the cedilla's hook has room for; the letter grows as its plain letter
        under = lambda p: intersect(p, rect(-5000, -5000, 5000, -20))  # noqa: E731
        for share in (1.0, 0.75, 0.5, 0.25, 0.1):
            q = under(_drawn(gs, g, k, d, t, dy * share if cedilla else dy, 0.0, xtop, cap, dy * share, cut).path)
            if _mouth(q) and comicify.shut(under(g.path), q, False) < SHUT:
                break
        return share, 1.0, None
    draw = lambda k, d, dy: _drawn(gs, g, k, d, t, dy, 0.0, xtop, cap)  # noqa: E731
    shut = lambda q, level: comicify.shut(g.path, q.path, not level)  # noqa: E731
    r = draw(k, d, dy)
    if r is g:
        return 1.0, 1.0, None
    cat, up, wide = unicodedata.category(chr(us[0])), 1.0, 1.0
    if cat != "So" and shut(r, True) >= SHUT:
        for up in (0.75, 0.5, 0.25, 0.1):
            r = draw(k, d, dy * up)
            if shut(r, True) < SHUT:
                break
        else:
            up, r = 1.0, draw(k, d, dy)
    if cat[0] == "L" and shut(r, False) >= SHUT_WIDE:
        for wide in (1.04, 1.08, 1.12, 1.16, 1.2):
            if shut(draw(k * wide, d, dy * up), False) < SHUT_WIDE:
                break
        else:
            wide = 1.0
    most = SHUT_WIDE if cat == "Sm" or us[0] in (0x2116, 0x2120, 0x2122) else SHUT if us[0] == 0x2074 else None
    if most and shut(r, False) >= most and not any(_flat(g.path, s, v, 0.5 * BOLD_STEM) for s, v in (("l", 0), ("r", g.adv))):
        for w in list(C.WEIGHTS)[-2::-1]:  # the four shafts of ⟰ (not a tile: ⟴)
            _, d2, _, dy2 = params(w)
            if shut(draw(k, d2, min(dy2, dy * up)), False) < most:
                return up, wide, (d2, dy2)
    return up, wide, None


def _glyph(gs, g, k, d, t, dy, tan, xtop, cap, rule=(1.0, 1.0, None)):
    """_drawn under g's rule: the widening grows with the weight, from none at Light."""
    up, wide, most = rule
    d0, d1 = params("Light")[1], params("Bold")[1]
    k *= 1 + (wide - 1) * (d - d0) / (d1 - d0)
    if most:
        d, dy = min(d, most[0]), min(dy, most[1])
    low, cut = min(dy, up * params("Bold")[3]), _hung(gs, g)
    return _drawn(gs, g, k, d, t, dy, tan, xtop, cap, low, cut) if cut is not None else _drawn(gs, g, k, d, t, low, tan, xtop, cap)


def _hung(gs, g):
    """The height under which g is a cedilla (just below its plain letter), or None."""
    plain = serif.HUNG.get(chr(g.unicodes[0])) if g.unicodes else None
    return bounds(gs[gs.by_unicode()[ord(plain)]].path)[1] - 2 if plain else None


def _mouth(q):
    """No white of the cedilla q is under 14 units wide: its hook keeps a mouth, not a hairline."""
    try:
        return abs(clean(thin(embolden(q, 7), 7)).area) - abs(q.area) < 150  # (its corners round off by some 60)
    except pathops.PathOpsError:
        return False


def _drawn(gs, g, k, d, t, dy, tan, xtop, cap, low=None, cut=None):
    """g under the heavy transform. Below `cut` (a cedilla) the vertical growth is `low`."""
    if any(comicify._exempt_u(u) for u in g.unicodes) or (
            not g.unicodes and g.name.split(".")[0] in gs and
            any(comicify._exempt_u(u) for u in gs[g.name.split(".")[0]].unicodes)):
        return g
    new_adv = g.adv * k + 2 * (d - t) if g.adv and not g.mark else g.adv
    if is_empty(g.path):
        return g.with_(adv=new_adv)
    p = g.path
    min_run = 0.5 * BOLD_STEM
    vt = [s for s, v in (("b", LINE_BOX[0]), ("t", LINE_BOX[1])) if _flat(p, s, v, min_run)]
    tan = 0.0 if vt else tan  # S5 keeps full-line vertical tiles upright
    oy = I.OY
    b_old, parts = _cells(gs, g)
    # flat cuts at the box edges (checked slanted: that's where neighbours join)
    edges = [s for s, v in (("l", b_old[0]), ("r", b_old[-1])) if g.adv and _flat(p, s, v, min_run)]
    q = remap(p, lambda x, y: (x - (y - oy) * tan, y)) if tan else p
    t0, t1 = (xtop, C.SLAB["xh"]) if _lift(gs, g, q, parts) else (cap, min(cap, C.CAP + 10))
    fy = _ymap(dy, t0, t1)
    if g.mark:
        f = (lambda x: k * x - (d - t))  # marks sit over the previous glyph, which shifted by d - t
    else:
        n = len(parts)
        off = [(d - t) * (1 - 2 * (n - 1 - j)) for j in range(n)]
        f = _xmap(b_old, k, off) if n > 1 else (lambda x: k * x + d - t)
    q = remap(q, lambda x, y: (f(x), fy(y)))
    ps = proportional.pieces(q)
    if len(ps) > 1:  # detached dots and accents above the body: up 2 dy, so their gap survives
        foot = bounds(max(ps, key=lambda s: abs(s.area)))[1]
        letter = abs(foot - dy) < 30 and _is_letter(gs, g)

        def shift(b):
            if b[1] >= t1 - dy + 5:
                return 2 * dy
            # a comma or iota under a letter (ș ț ļ Ģ ᾳ were cut apart, with ragged ends)
            return -max(0.0, GAP + 2 * dy - (foot - b[3])) if letter and b[3] < dy else 0.0
        ps = [translate(s, 0, shift(bounds(s))) for s in ps]
        if _char(gs, g) in BESIDE:
            ps, dx = _beside(ps, d, dy)
            new_adv += dx
        q = _join(ps)
    grow = lambda q, dy: _plug(_guarded(q, d, dy / d if d > 0 else 1, g.name))  # noqa: E731
    if cut is None:
        q = grow(q, dy)
    else:
        y = fy(cut)
        q = union(grow(intersect(q, rect(-5000, y, 5000, 5000)), dy),
                  grow(translate(intersect(q, rect(-5000, -5000, 5000, y)), 0, low - dy), low))
    if tan:
        q = remap(q, lambda x, y: (x + (y - oy) * tan, y))
    if edges or vt:
        left = -sum(a * k + 2 * (d - t) for a in (b - a for a, b in zip(b_old[:-1], b_old[1:-1])))
        box = [-5000, -5000, 5000, 5000]
        for s in edges:
            box["lbrt".index(s)] = left if s == "l" else new_adv
        for s in vt:
            box["lbrt".index(s)] = LINE_BOX[s == "t"]
        q = intersect(q, rect(*box))
    return g.with_(path=q, adv=new_adv)


def transform(gs, weight, italic, plain):
    """The heavy S4 transform on a spaced (and slabbed) Bold set; plain: the same set before the slabs."""
    k, d, t, dy = params(weight)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    xtop, cap = gs["x"].bounds[3], gs["H"].bounds[3]
    return gs.mapped(lambda g: _glyph(gs, g, k, d, t, dy, tan, xtop, cap, rule(plain, plain[g.name], tan, xtop, cap)))


def slabify(gs, family, weight, italic):
    gs = plain = proportional.proportionalize(gs, "Sans")
    if family == "SlabSerif":
        # slabs of neighbouring stems (h m K k w) stop short, so the embolden leaves GAP between them
        gs = serif.serifize(gs, "Bold", italic, gap=2 * params(weight)[1] + GAP)
    return transform(gs, weight, italic, plain)


# ---------- self-check + proofs: uv run python -m pipeline.slab ----------

GRID = ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
        "ΑΒΓΔΘΛΞΠΣΦΨΩαβγδεζηθλμξπσφψωЖЗИЛФЦЧШЩЮЯбвгджзилфцчшщъыьэюя")
SAMPLE = "Open Clank! The quick brown fox jumps over the lazy dog."
CODE = "if (a != b && c >= d) { x => y; i++ -> /* ok */ www :: <!-- |> }"
SPECIMEN = ["Open Clank!", "The quick brown fox", "jumps over the lazy dog.", "HAMBURGEFONSTIV 0123456789",
            "Žluťoučký kůň? Grüße! ¿Qué, niño?", "“fi” ij; a÷b = 50% & ⅝ @ #1", "Ψυχή Ωμέγα λόγος", "Широкая южная ёлка",
            "if (a != b) { x => y; i++ }"]
STYLES = C.STYLES


def measure(gs):
    """Self-check numbers of one built style (upright or italic)."""
    cm = gs.by_unicode()
    g = {c: gs[cm[ord(c)]] for c in "lxoHpi"}
    dot = sorted(c.bounds[1::2] for c in g["i"].path.contours)
    return dict(stem=min(b - a for a, b in proportional.runs(g["l"].path, [300])[0]), x_top=g["x"].bounds[3],
                o_bottom=g["o"].bounds[1], cap_top=g["H"].bounds[3], asc_top=g["l"].bounds[3], desc=g["p"].bounds[1],
                i_gap=dot[-1][0] - dot[0][1] if len(dot) > 1 else 0.0)


def _main():
    import html

    from . import family, proof, slab as S  # S: the instance family uses (this one is __main__)
    spec = __import__("importlib.util").util.spec_from_file_location(
        "demo", C.ROOT / ".clanker/artifacts/slab-demo/demo_sleek.py")
    demo = __import__("importlib.util").util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    try:  # the demo builds Sans Bold; skip its rows when that base can't be built
        dbase = demo.clean_bold()
        dserif = serif.serifize(dbase, "Bold", False)
    except pathops.PathOpsError:
        dbase = None
    log, big = [], {}
    for w, it in STYLES:
        style = C.style_name(w, it)
        S.MERGED.clear(), S.UNGROWN.clear()
        sets = {f: family.build(f, w, it) for f in ("Slab", "SlabSerif")}
        names = proof.names_for_text(sets["Slab"], GRID)
        rows = [(f"Comic Clank {C.FAMILIES[f]['name'][12:]} {style}", gs, names) for f, gs in sets.items()]
        if w == "Regular" and dbase is not None:  # demo S4 is Regular (stem 150), upright
            rows += [("demo S4 Slab (upright; heights grow with the embolden)", demo.slab(dbase, names, "S4"), names),
                     ("demo S4 Slab-Serif (upright)", demo.slab(dserif, names, "S4"), names)]
        out = proof.write_proof(f"s12/{style.replace(' ', '')}.html", f"S12 Slab {style}", rows, sample=SAMPLE)
        code = []
        for label, gs, _ in rows[:2]:
            hbf, order = proportional.hb_font(gs)
            code.append(f"<section><h2>{html.escape(label)}: code, ligatures on / off</h2>"
                        + proportional._run_svg(gs, proportional.shaped(hbf, order, CODE))
                        + proportional._run_svg(gs, proportional.shaped(hbf, order, CODE, False)) + "</section>")
            big[label] = "".join(proportional._run_svg(gs, proportional.shaped(hbf, order, t)) for t in SPECIMEN)
        out.write_text(out.read_text().replace("</main>", "".join(code) + "</main>"))
        m = measure(sets["Slab"])
        log.append(f"{style}: l stem {m['stem']:.1f} (target {C.SLAB['stem'][w]}), x top {m['x_top']:.1f}, "
                   f"o bottom {m['o_bottom']:.1f}, H top {m['cap_top']:.1f}, l top {m['asc_top']:.1f}, "
                   f"p bottom {m['desc']:.1f}, i dot gap {m['i_gap']:.1f}; pieces merged (both families) "
                   f"{sorted(set(S.MERGED))}; kept un-emboldened {sorted(set(S.UNGROWN))}")
    page = proof.PROOFS / "s12/specimen.html"
    page.write_text(
        "<!doctype html><meta charset=utf-8><title>S12 Slab specimen</title><style>body{background:#fbf8f2;color:#1d1b18;"
        "font:14px system-ui;margin:24px}svg{height:169px;display:block;fill:currentColor}h2{margin:36px 0 4px}"
        "@media (prefers-color-scheme:dark){body{background:#16151a;color:#f1ede6}}</style>"
        "<h1>Comic Clank Slab / Slab Serif: specimen at 130 px</h1>"
        + "".join(f"<h2>{html.escape(k)}</h2>{v}" for k, v in big.items()))
    if dbase is None:
        log.append("demo S4 rows skipped: demo_sleek.clean_bold() (Sans Bold build) raised PathOpsError")
    log.append(f"guard retries {dict(sans.GUARD_RETRIES)}, kept un-grown {dict(sans.GUARD_FAILS)}")
    (proof.PROOFS / "s12/selfcheck.txt").write_text("\n".join(log) + "\n")
    print("\n".join(log))


if __name__ == "__main__":
    _main()
