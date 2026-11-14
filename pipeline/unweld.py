"""Last outline pass: pull apart pieces that the weight stages welded.

A dieresis whose dots fuse reads as a macron; a breathing mark fused to its capital, a ring
to its A or a numerator to its fraction bar is a blot. The upstream drawing says how many
pieces a character has; a character with fewer gets a gap cut where two pieces meet.

How: shrink the outline until it falls into the wanted number of cores, grow the cores back,
cut a hairline where two of them meet, and step the smaller piece away from the cut. A result
that changes the holes or misses the piece count is dropped.
"""
import math
import unicodedata

from . import topology
from .geom import Path, bounds, clean, difference, embolden, intersect, is_empty, remap, thin, translate, union
from .sans import components
from pathops import PathOpsError

GAP = 18                 # white left between two pieces that were welded
NEAR = 7                 # pieces closer than 2 * NEAR count as welded (dieresis dots 10 apart read as a bar)
DOT_GAP = 0.33           # white between two dots of a mark, x the dot's width, at least
OVERHANG = 25            # units a mark may hang past its letter's own reach into the next cell
DEPTHS = (2, 4, 6, 8, 11, 14, 18, 23, 30, 38, 48, 60)  # deep ones: Slab weight welds a dot half into its stem
HAIRS = []               # glyphs dehair cleaned (last run)
LEFT = {}                # glyph name -> (pieces, wanted): welds this pass could not open (last run)


def _minus(p, parts):
    for q in parts:
        p = difference(p, q)
    return p


def _mid(p):
    x0, y0, x1, y1 = bounds(p)
    return (x0 + x1) / 2, (y0 + y1) / 2


def _step(parts, welds, gap):
    """parts joined again, each stepped `gap` away from the weld it shares with a placed piece.
    The largest piece stays put. welds: (i, j) -> (x, y) where parts i and j meet."""
    move = {max(range(len(parts)), key=lambda k: abs(parts[k].area)): (0.0, 0.0)}
    while len(move) < len(parts):
        step = None
        for (i, j), (zx, zy) in welds.items():
            for a, b in ((i, j), (j, i)):
                if a in move and b not in move:
                    mx, my = _mid(parts[b])
                    n = math.hypot(mx - zx, my - zy) or 1.0
                    step = (b, (move[a][0] + gap * (mx - zx) / n, move[a][1] + gap * (my - zy) / n))
        if step is None:
            # a group of small pieces welded only to each other (the two strokes of a double
            # acute): its largest piece stays put too
            rest = [k for pair in welds for k in pair if k not in move]
            if not rest:
                break
            step = (max(rest, key=lambda k: abs(parts[k].area)), (0.0, 0.0))
        move[step[0]] = step[1]
    out = Path()
    for k, c in enumerate(parts):
        out.addPath(translate(c, *move.get(k, (0.0, 0.0))))
    return clean(out)


def nudge(p, near=NEAR, gap=GAP):
    """Pieces closer than 2 * near weld in the curve refit or at small sizes (Bold l and its
    middle dot): step them apart. None when nothing is that close."""
    every = components(p)
    parts = [c for c in every if abs(c.area) >= topology.DUST]  # specks are no pieces: they go
    if len(parts) < 2:
        return None
    box = [bounds(c) for c in parts]
    # two dots side by side (dieresis, the three of an ellipsis): the weight stages grow the dots
    # and eat the white between them, and under a third of a dot it reads as a bar (ü as ū) at
    # text sizes. Each such pair is moved apart, half the missing white to either side.
    moved = False

    def dot(i):  # a round blob: about as wide as tall, and filling its box like a disc does
        x0, y0, x1, y1 = box[i]
        w, h = x1 - x0, y1 - y0
        return 0.3 < w / max(h, 1) < 1.45 and abs(parts[i].area) > (0.68 if w > 0.7 * h else 0.55) * w * h  # or a quote stroke
    order = sorted((i for i in range(len(parts)) if dot(i)), key=lambda i: box[i][0])
    for a, b in zip(order, order[1:]):
        (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = box[a], box[b]
        wa, ha, wb, hb = ax1 - ax0, ay1 - ay0, bx1 - bx0, by1 - by0
        alike = 0.6 < wa * ha / max(wb * hb, 1) < 1.6
        level = min(ay1, by1) - max(ay0, by0) > 0.6 * min(ha, hb)
        need = 0.0
        if alike and level and bx0 - ax1 < min(wa, wb):  # (further apart: not one mark)
            # measured on the outlines, not the boxes: slanted strokes overlap in their boxes
            white = DOT_GAP * min(wa, wb)
            try:
                while need < 90 and not is_empty(intersect(embolden(parts[a], white / 2), embolden(translate(parts[b], need), white / 2))):
                    need += 4
            except PathOpsError:
                need = 0.0
        if need > 1:
            def mate(i, ref):  # another dot of the same mark: same size, same height
                x0, y0, x1, y1 = box[i]
                return 0.6 < (x1 - x0) * (y1 - y0) / max(wa * ha, 1) < 1.6 and min(y1, ref[3]) - max(y0, ref[1]) > 0.6 * min(y1 - y0, ha)
            for i in order[:order.index(b)]:
                if mate(i, box[a]):
                    parts[i] = translate(parts[i], -need / 2)   # this dot and the dots left of it
            for i in order[order.index(b):]:
                if mate(i, box[a]):
                    parts[i] = translate(parts[i], need / 2)
            box = [bounds(c) for c in parts]
            moved = True
    welds = {}
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            a, b = box[i], box[j]
            if a[0] - b[2] > 2 * near or b[0] - a[2] > 2 * near or a[1] - b[3] > 2 * near or b[1] - a[3] > 2 * near:
                continue
            try:
                z = intersect(embolden(parts[i], near), embolden(parts[j], near))
            except PathOpsError:
                continue  # skia cannot say: leave this pair as it is
            if not is_empty(z):
                welds[i, j] = _mid(z)
    if not welds:
        if not moved and len(parts) == len(every):
            return None
        out = Path()
        for c in parts:
            out.addPath(c)
        return clean(out)
    # a piece that sits inside another (the C in ©, the figure in its ring) cannot step away:
    # any way it goes it nears the ring. It is drawn a little smaller about its own middle.
    small = {}
    for (i, j) in list(welds):
        a, b = (i, j) if abs(parts[i].area) < abs(parts[j].area) else (j, i)
        ax0, ay0, ax1, ay1 = box[a]
        cs = list(parts[b].contours)
        outer = max(cs, key=lambda c: abs(c.area)).clockwise
        inside = any(c.clockwise != outer and c.bounds[0] <= ax0 and c.bounds[1] <= ay0 and c.bounds[2] >= ax1
                     and c.bounds[3] >= ay1 for c in cs)   # in one of its counters, not just within its box
        if inside:
            small[a] = max(0.85, 1 - 2 * (gap - near) / max(min(ax1 - ax0, ay1 - ay0), 1.0))
            del welds[i, j]
    for a, k in small.items():
        cx, cy = _mid(parts[a])
        parts[a] = remap(parts[a], lambda x, y, k=k, cx=cx, cy=cy: (cx + (x - cx) * k, cy + (y - cy) * k))
    try:
        out = _step(parts, welds, gap - near)
    except PathOpsError:
        return None
    return out if topology.of_path(out) == topology.of_path(p) else None


def spread(parts, s):
    """Pieces of one glyph moved apart before a weight stage that would weld them: each smaller
    piece s away from the largest (straight out from its box), and s / 2 away from the middle
    of the smaller pieces."""
    k = max(range(len(parts)), key=lambda i: abs(parts[i].area))
    x0, y0, x1, y1 = bounds(parts[k])
    mids = [_mid(c) for i, c in enumerate(parts) if i != k]
    gx, gy = (sum(m[0] for m in mids) / len(mids), sum(m[1] for m in mids) / len(mids)) if mids else (0, 0)
    out = []
    for i, c in enumerate(parts):
        if i == k:
            out.append(c)
            continue
        mx, my = _mid(c)
        vx, vy = mx - min(max(mx, x0), x1), my - min(max(my, y0), y1)
        if not vx and not vy:
            vx, vy = mx - (x0 + x1) / 2, my - (y0 + y1) / 2
        n = math.hypot(vx, vy) or 1.0
        dx, dy = s * vx / n, s * vy / n
        m = math.hypot(mx - gx, my - gy)
        if len(mids) > 1 and m > 1:
            dx, dy = dx + s / 2 * (mx - gx) / m, dy + s / 2 * (my - gy) / m
        out.append(translate(c, dx, dy))
    return out


def split(p, want, gap=GAP):
    """p as `want` pieces with `gap` between those that were welded, or None.
    The weld is cut by a hairline, then the smaller piece is moved straight away from it:
    a cut wide enough to read as a gap leaves bite marks in both pieces."""
    t = topology.of_path(p)
    if not t or t[0] >= want:
        return None
    for d in DEPTHS:
        try:
            core = thin(p, d)
            tc = topology.of_path(core)
            if not tc or tc[0] < want:
                continue
            if tc[0] > want:
                return None  # the letter itself falls apart before the neck opens
            cs = components(core)
            back = [embolden(c, d + 1.5) for c in cs]
            cut = p
            # a bridge: ink the cores don't grow back over and that reaches two of them
            # (ink that reaches one core is a corner tip of that piece: it stays)
            for lost in components(_minus(p, back)):
                near = embolden(lost, 2)
                if sum(not is_empty(intersect(near, b)) for b in back) > 1:
                    cut = difference(cut, near)
            welds = {}  # (i, j) -> where cores i and j meet
            for i, a in enumerate(back):
                for j in range(i + 1, len(back)):
                    z = intersect(intersect(a, back[j]), p)
                    if not is_empty(z):
                        welds[i, j] = _mid(z)
                        cut = difference(cut, intersect(a, back[j]))
            parts = components(cut)
            if len(parts) != want:
                continue
            own = [next((k for k, c in enumerate(parts) if not is_empty(intersect(c, core_))), None) for core_ in cs]
            if None in own or len(set(own)) != want:
                continue
            pairs = {(own[i], own[j]): z for (i, j), z in welds.items()}
            # the hairline is a lens bitten out of both pieces: each piece gets its own side back
            # (the ink its core grows back over), when the step clears it
            whole = list(parts)
            for i, k in enumerate(own):
                whole[k] = union(whole[k], intersect(p, back[i]))
            for ps in (whole, parts):
                out = _step(ps, pairs, gap)
                if topology.of_path(out) == (want, t[1]):
                    return out
        except PathOpsError:
            continue
    return None


def tuck_in(gs):
    """Proportional families: an accented letter whose marks hang out of its cell much further
    than its plain letter does gets the room (Fira draws the breathings of Greek capitals 200
    units left of the cell: they landed on the letter before). Up to OVERHANG stays overhang."""
    by, new = gs.by_unicode(), {}
    for name, g in gs.items():
        if g.mark or not g.unicodes or not g.adv or is_empty(g.path):
            continue
        base = by.get(ord(unicodedata.normalize("NFKD", chr(g.unicodes[0]))[0]))
        ch = chr(g.unicodes[0])
        # lowercase accents overhang by convention (í: widening it opens a hole in "día");
        # capitals and the letters with an apostrophe caron beside them need the room
        if not base or base == name or not (unicodedata.category(ch) in ("Lu", "Lt") or ch in "ďľťŉ"):
            continue
        b = gs[base]
        if is_empty(b.path):
            continue
        (x0, _, x1, _), (bx0, _, bx1, _) = g.bounds, b.bounds
        left = min(bx0, 0) - OVERHANG - x0                       # how far the ink is past what it may use
        right = (x1 - g.adv) - (max(bx1 - b.adv, 0) + OVERHANG)
        left, right = max(0.0, left), max(0.0, right)
        if left or right:
            new[name] = g.with_(path=translate(g.path, left), adv=g.adv + left + right)
    return gs.mapped(lambda g: new.get(g.name, g))


def dehair(gs, r=4.0, least=0.006):
    """Hairlines: ink thinner than 2 r (a stray loop on an arm, a sliver left by a boolean).
    No stroke in these fonts is that thin. A glyph that loses more than `least` of its ink to
    an opening by r has one: it gets the opened outline (corners round by r, nothing else moves)."""
    new = {}
    for name, g in gs.items():
        if is_empty(g.path):
            continue
        try:
            p = clean(g.path)
            q = clean(embolden(thin(p, r), r))
            a = abs(p.area)
            tp, tq = topology.of_path(p), topology.of_path(q)
            lost = 1 - abs(q.area) / a if a > 0 else 0
            # an opening only takes ink away. skia's offsets now and then return something else (they
            # filled a wedge into ϝ and cut its tail): the result must lie inside the glyph, in its box
            inside = abs(difference(q, embolden(p, 0.75)).area) < 0.002 * a and all(
                abs(u - v) <= r + 1 for u, v in zip(bounds(q), bounds(p)))
            # same pieces and holes; or one hole fewer for very little ink: a counter walled by a hairline loop
            if tp and tq and inside and least < lost < 0.15 and (tq == tp or (tq[0] == tp[0] and tq[1] == tp[1] - 1 and lost < 0.04)):
                new[name] = q
        except PathOpsError:
            continue
    HAIRS[:] = sorted(new)
    return gs.mapped(lambda g: g.with_(path=new[g.name]) if g.name in new else g)


def unbubble(gs, most=6000.0):
    """A counter the upstream drawing does not have, walled by a thin loop (the bubble on the arm of
    the SemiBold Italic combining r): the hole is filled. Only small holes, only where no upstream
    master draws that many."""
    ok, new, by = topology.also_ok(), {}, gs.by_unicode()
    ref = dict(topology.reference())
    for u, ch in zip(range(0x363, 0x370), "aeioucdhmrtvx"):  # combining small letters: drawn here from our own letters
        t = topology.of_path(gs[by[ord(ch)]].path) if ord(ch) in by else None
        if t:
            ref[u] = t
    for name, g in gs.items():
        u = g.unicodes[0] if g.unicodes else None
        if u not in ref or u in topology.REDRAWN or any(a <= u <= b for a, b in topology.EXEMPT) or is_empty(g.path):
            continue
        try:
            p = clean(g.path)
            t = topology.of_path(p)
            if not t or t[1] <= ref[u][1] or t in ok.get(u, ()) or t[0] != ref[u][0]:
                continue
            cs = list(p.contours)
            outer = max(cs, key=lambda c: abs(c.area)).clockwise
            holes = sorted((c for c in cs if c.clockwise != outer), key=lambda c: abs(c.area))
            drop = [c for c in holes[:t[1] - ref[u][1]] if abs(c.area) < most]
            if len(drop) != t[1] - ref[u][1]:
                continue
            q = Path()
            for c in cs:
                if not any(c is d for d in drop):
                    c.draw(q.getPen())
            if topology.of_path(q) == (t[0], ref[u][1]):
                new[name] = q
        except PathOpsError:
            continue
    return gs.mapped(lambda g: g.with_(path=new[g.name]) if g.name in new else g)


def wanted(gs, by, u, pieces):
    """Pieces character u should have here, or None when the upstream drawing can't say."""
    ref = topology.reference()
    if u not in ref or any(a <= u <= b for a, b in topology.EXEMPT):
        return None
    ch = chr(u)
    base = ord(unicodedata.normalize("NFKD", ch)[0])
    if base != u and base in ref and base in by:
        # our own base letter may be joined by design (K, Κ): count from it, add the marks
        b = pieces(by[base])
        # the composite may be drawn on another master's base form (K: one piece or two)
        rb = max([ref[base][0]] + [t[0] for t in topology.also_ok().get(base, ())])
        return b + ref[u][0] - rb if b else None
    if unicodedata.category(ch)[0] == "L":
        return None  # a plain letter: fewer pieces is a design call of an earlier stage
    return ref[u][0]


def unweld(gs):
    by, cache = gs.by_unicode(), {}

    def pieces(name):
        if name not in cache:
            t = topology.of_path(gs[name].path)
            cache[name] = t[0] if t else None
        return cache[name]

    LEFT.clear()
    new = {}
    for name, g in gs.items():
        for u in g.unicodes:
            want, have = wanted(gs, by, u, pieces), pieces(name)
            if not want or not have:
                continue
            if have >= want:
                q, path = None, g.path
                for _ in range(3):  # stepping away from one neighbour can near the next (a fraction bar)
                    try:
                        r = nudge(path)
                    except PathOpsError:
                        r = None
                    if r is None:
                        break
                    q = path = r
                if q is not None:
                    new[name] = q
                break
            if topology.of_path(g.path) in topology.also_ok().get(u, ()):
                continue  # an upstream master draws it joined
            q = split(g.path, want)
            if q is None:
                LEFT[name] = (have, want)
            else:
                new[name] = q
            break
    return gs.mapped(lambda g: g.with_(path=new[g.name]) if g.name in new else g)


if __name__ == "__main__":  # self-check: two blocks joined by a neck come apart, a hole survives
    from .geom import rect
    a = difference(rect(0, 0, 200, 200), rect(60, 60, 140, 140))
    p = union(union(a, rect(80, 190, 120, 260)), rect(0, 250, 200, 400))
    assert topology.of_path(p) == (1, 1)
    q = split(p, 2)
    assert q is not None and topology.of_path(q) == (2, 1), topology.of_path(q) if q else None
    assert split(a, 2) is None
    print("ok")
