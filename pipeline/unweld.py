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
from .geom import CubicPen, Path, bounds, clean, copy, difference, embolden, intersect, is_empty, remap, thin, translate, union
from .sans import components
from fontTools.pens.recordingPen import RecordingPen
from pathops import LineCap, LineJoin, PathOpsError

GAP = 18                 # white left between two pieces that were welded
NEAR = 7                 # pieces closer than 2 * NEAR count as welded (dieresis dots 10 apart read as a bar)
DOT_GAP = 0.33           # white between two dots of a mark, x the dot's width, at least
OVERHANG = 25            # units a mark may hang past its letter's own reach into the next cell
DEPTHS = (2, 4, 6, 8, 11, 14, 18, 23, 30, 38, 48, 60)  # deep ones: Slab weight welds a dot half into its stem
HAIRS = []               # glyphs dehair cleaned (last run)
LEFT = {}                # glyph name -> (pieces, wanted): welds this pass could not open (last run)


def _cubic(p):
    """Drawing operations of p as the UFO gets them: quadratic segments as cubics."""
    rec = RecordingPen()
    p.draw(CubicPen(rec))
    return rec.value


def on_grid(p):
    return all(abs(v - round(v)) < 1e-6 for _, pts in _cubic(p) for pt in pts for v in pt)


def snap(q, like):
    """q on the integer grid, when the outline it was made from (`like`) is on it: the passes that
    run after the curve refit hand over skia's own outlines, and the masters must stay on the grid
    (they left ~20 glyphs per style off it, and a speck in uniE000). Segments that round to nothing
    and contours under DUST go. q itself when rounding would change its pieces or holes."""
    if not on_grid(like) or on_grid(q) and all(abs(c.area) >= topology.DUST for c in q.contours):
        return q
    out, cur = Path(), None
    pen = out.getPen()
    for op, pts in _cubic(q):  # (a quadratic curve on the grid is a cubic off it: converted first, then rounded)
        pts = tuple((round(x), round(y)) for x, y in pts)
        if op in ("lineTo", "curveTo") and pts[-1] == cur and all(
                abs(x - cur[0]) <= 3 and abs(y - cur[1]) <= 3 for x, y in pts):
            continue  # ends where it starts and never leaves (as pipeline/dust.py drops at compile)
        getattr(pen, op)(*pts)
        cur = pts[-1] if pts else cur
    kept = Path()
    for c in out.contours:
        if abs(c.area) >= topology.DUST:
            c.draw(kept.getPen())
    return kept if topology.of_path(kept) == topology.of_path(q) else q


def _minus(p, parts):
    for q in parts:
        p = difference(p, q)
    return p


def _mid(p):
    x0, y0, x1, y1 = bounds(p)
    return (x0 + x1) / 2, (y0 + y1) / 2


def _clear(parts, move, k, t, others, r):
    """Is piece k, moved by t, at least 2 r away from the placed pieces `others`?"""
    try:
        pk = embolden(translate(parts[k], *t), r)
        x0, y0, x1, y1 = bounds(pk)
        for o in others:
            po = translate(parts[o], *move[o])
            a = bounds(po)
            if a[0] - x1 > r or x0 - a[2] > r or a[1] - y1 > r or y0 - a[3] > r:
                continue
            if not is_empty(intersect(pk, embolden(po, r))):
                return False
    except PathOpsError:
        return False
    return True


def _step(parts, welds, gap, near=NEAR):
    """parts joined again, each stepped `gap` away from the weld it shares with a placed piece.
    The largest piece stays put. welds: (i, j) -> (x, y) where parts i and j meet.
    The step goes straight away from the weld; where that does not clear the placed pieces (an
    accent beside the slanted leg of A slid down along it; a breathing between its letter and a
    circumflex bounced between the two), it goes sideways or up/down instead, or the other piece
    of the pair steps away."""
    move = {max(range(len(parts)), key=lambda k: abs(parts[k].area)): (0.0, 0.0)}
    free = set()  # placed without an anchor, and nothing placed from them yet
    while len(move) < len(parts):
        step = None
        for (i, j), (zx, zy) in welds.items():
            for a, b in ((i, j), (j, i)):
                if a in move and b not in move:
                    step = (a, b, zx, zy)
        if step is None:
            # a group of small pieces welded only to each other (the two strokes of a double
            # acute): its largest piece stays put too
            rest = [k for pair in welds for k in pair if k not in move]
            if not rest:
                break
            k = max(rest, key=lambda k: abs(parts[k].area))
            move[k] = (0.0, 0.0)
            free.add(k)
            continue
        a, b, zx, zy = step
        mx, my = _mid(parts[b])
        n = math.hypot(mx - zx, my - zy) or 1.0
        ux, uy = (mx - zx) / n, (my - zy) / n
        ways = [(ux, uy)] + [w for w in ((math.copysign(1.0, ux), 0.0), (0.0, math.copysign(1.0, uy))) if w != (ux, uy)]
        placed, got = list(move), None
        for r in (near, near - 1.5):
            for wx, wy in ways:
                t = (move[a][0] + gap * wx, move[a][1] + gap * wy)
                if got is None and _clear(parts, move, b, t, placed, r):
                    got = t
        if got is None and a in free:
            for wx, wy in ways:
                t = (-gap * wx, -gap * wy)
                if _clear(parts, {**move, b: (0.0, 0.0)}, a, t, [k for k in placed if k != a] + [b], near - 1.5):
                    move[a], got = t, (0.0, 0.0)
                    break
        free.discard(a)
        move[b] = got or (move[a][0] + gap * ux, move[a][1] + gap * uy)
    move = {k: (float(math.floor(x + 0.5)), float(math.floor(y + 0.5))) for k, (x, y) in move.items()}  # whole units: a piece on the grid stays on it
    out = Path()
    for k, c in enumerate(parts):
        out.addPath(translate(c, *move.get(k, (0.0, 0.0))))
    return clean(out)


def _welds(parts, box, near):
    """(i, j) -> where pieces i and j are closer than 2 * near."""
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
    return welds


def nudge(p, near=NEAR, gap=GAP, dots=True):
    """Pieces closer than 2 * near weld in the curve refit or at small sizes (Bold l and its
    middle dot): step them apart. None when nothing is that close.
    dots=False: without the dot spacing. Spacing a breathing and its accent can push one into the
    capital beside it (Mono Ἲ: the pass then gave up and left them 4 units apart)."""
    every = components(p)
    parts = [c for c in every if abs(c.area) >= topology.DUST]  # specks are no pieces: they go
    if len(parts) < 2:
        return None
    box = [bounds(c) for c in parts]
    # two dots side by side (dieresis, the three of an ellipsis): the weight stages grow the dots
    # and eat the white between them, and under a third of a dot it reads as a bar (ü as ū) at
    # text sizes. Each such pair is moved apart, half the missing white to either side.
    moved, first = False, list(parts)

    def dot(i):  # a round blob: about as wide as tall, and filling its box like a disc does
        x0, y0, x1, y1 = box[i]
        w, h = x1 - x0, y1 - y0
        return 0.3 < w / max(h, 1) < 1.45 and abs(parts[i].area) > (0.68 if w > 0.7 * h else 0.55) * w * h  # or a quote stroke
    order = sorted((i for i in range(len(parts)) if dot(i)), key=lambda i: box[i][0]) if dots else []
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
    welds = _welds(parts, box, near)
    if moved and set(welds) - set(_welds(first, [bounds(c) for c in first], near)):
        return nudge(p, near, gap, False)  # the spacing pushed a dot against another piece: without it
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
        out = None
    if out is not None and topology.of_path(out) == topology.of_path(p):
        return out
    return nudge(p, near, gap, False) if moved else None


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
        left, right = math.ceil(max(0.0, left)), math.ceil(max(0.0, right))  # whole units: the outline stays on the grid
        if left or right:
            new[name] = g.with_(path=translate(g.path, left), adv=g.adv + left + right)
    return gs.mapped(lambda g: new.get(g.name, g))


def dehair(gs, r=4.0, least=0.006):
    """Dust: contours under topology.DUST go, in every glyph.
    Hairlines: ink thinner than 2 r (a stray loop on an arm, a sliver left by a boolean).
    No stroke in these fonts is that thin. A glyph that loses more than `least` of its ink to
    an opening by r has one: it gets the opened outline (corners round by r, nothing else moves)."""
    new = {}
    for name, g in gs.items():
        if is_empty(g.path):
            continue
        try:
            if any(abs(c.area) < topology.DUST for c in g.path.contours):
                # specks a boolean left (control pictures carry a few; one in uniE000): no glyph has ink that small
                kept = Path()
                for c in g.path.contours:
                    if abs(c.area) >= topology.DUST:
                        c.draw(kept.getPen())
                new[name] = kept
            p = clean(new.get(name, g.path))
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
                new[name] = snap(q, g.path)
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


TIGHT = 4.0              # white narrower than 2 * TIGHT inside one piece is a closed gap: it fills at text sizes
TIGHT_FLOOR = 150.0      # units^2 of such white a piece may keep: the tip of every acute join has some (Regular M: 110)
LIGHTER = (2, 4, 6)      # stroke weight a clogged piece may give up per side, at most 0.11 of the stem
OPENED = {}              # glyph name -> units thinned per side (last run)
_FINE = set()            # fingerprints of pieces already measured and left alone


def tight(p, r=TIGHT, floor=TIGHT_FLOOR):
    """Area of the white in p narrower than 2 r (what a closing by r fills), or None. skia's offsets
    return rubbish on some inputs: measured twice, the second time a hair off, the smaller counts."""
    best = None
    for k, (dx, dy) in ((1.0, (0.0, 0.0)), (1.05, (0.013, 0.007))):
        try:
            q = translate(p, dx, dy) if dx else p
            c = thin(embolden(q, r * k), r * k)
            # both ways: the difference came back as a 24,000 unit blot on Mono Bold C, whose
            # closing has the area of C itself
            a = min(abs(difference(c, embolden(q, 0.3)).area), max(0.0, abs(c.area) - abs(clean(q).area)))
        except PathOpsError:
            continue
        if a < floor:
            return a
        best = a if best is None else min(best, a)
    return best


def lighter(c, d, sharp=False):
    """c with every stroke d thinner per side, drawn to the same box: its gaps open by about 2 d.
    sharp: with mitred corners, for measuring only. The round thinning also rounds the tip of an
    acute join (the vertex of M) by d, which reads as a closed gap that opened; mitred, the tip
    stays as sharp as it was."""
    x0, y0, x1, y1 = bounds(c)
    if sharp:
        band = copy(c)
        band.stroke(2 * d, LineCap.BUTT_CAP, LineJoin.MITER_JOIN, 12)
        t = clean(difference(clean(c), band))
    else:
        t = clean(thin(c, d))
    a0, b0, a1, b1 = bounds(t)
    kx, ky = (x1 - x0) / max(a1 - a0, 1.0), (y1 - y0) / max(b1 - b0, 1.0)
    return remap(t, lambda x, y: (x0 + (x - a0) * kx, y0 + (y - b0) * ky))


def _open_piece(c, stem, floor=TIGHT_FLOOR):
    """(piece, units thinned). A piece whose closed gaps open when its strokes get lighter is drawn
    that much lighter, by the least that opens them (Dyslexic Mono Bold Ж: the arms closed on the
    stem). White that stays whatever the weight is the tip of a join, not a closed gap: such a
    piece is left alone, and so is every piece without closed gaps."""
    s0 = tight(c, floor=floor)
    if s0 is None or s0 < floor:
        return c, 0
    t0, got = topology.of_path(c), []
    for d in LIGHTER:
        if d > 0.11 * stem:
            break
        try:
            q, probe = lighter(c, d), lighter(c, d, True)
        except PathOpsError:
            continue
        a = abs(q.area) / abs(c.area)
        if topology.of_path(q) != t0 or not 0.6 < a < 1.0:  # (skia: a thinning never adds ink or takes most of it)
            continue
        s, sq = tight(probe, floor=floor), tight(q, floor=floor)
        if s is not None and sq is not None:
            got.append((sq, d, q, s))
    if min((g[3] for g in got), default=s0) > 0.6 * s0:  # (mitred: what stays is the tips of joins)
        return c, 0
    low = min(g[0] for g in got)
    s, d, q, _ = next(g for g in got if g[0] <= max(floor / 2, 1.25 * low))
    return q, d


def settle(p, stem, floor=TIGHT_FLOOR):
    """One outline drawn outside the stages (pipeline/marks.py builds marks from scaled-down
    letters: the dot of a small i sits 3 units over its stem, the feet of a small slabbed m 2 units
    apart, and the curve refit welds both): near pieces stepped apart, closed gaps opened."""
    for _ in range(6):
        try:
            r = nudge(p)
        except PathOpsError:
            r = None
        if r is None:
            break
        p = r
    try:
        out, t = Path(), topology.of_path(p)
        for c in components(p):
            out.addPath(_open_piece(c, stem, floor)[0] if abs(c.area) >= topology.DUST else c)
        return out if topology.of_path(out) == t else p
    except PathOpsError:
        return p


def open_up(gs):
    """Defects only: weight in little room closes white to a hairline (under 2 * TIGHT units), which
    fills in print and at text sizes. A piece of a letter, figure, mark or punctuation sign with such
    closed gaps gets lighter strokes until they are open. Nothing else is touched."""
    stem_run = None
    if "l" in gs and not is_empty(gs["l"].path):
        from .proportional import runs
        r = runs(gs["l"].path, [300])[0]
        stem_run = r[0][1] - r[0][0] if r else None
    stem = min(max(stem_run or 77.0, 40.0), 200.0)
    OPENED.clear()
    new = {}
    for name, g in gs.items():
        if not g.unicodes or is_empty(g.path) or any(a <= g.unicodes[0] <= b for a, b in topology.EXEMPT) \
                or unicodedata.category(chr(g.unicodes[0]))[0] not in "LNMP":
            continue
        try:
            p = clean(g.path)
            key = (round(p.area, 2), tuple(round(v, 2) for v in bounds(p)), sum(len(c.points) for c in p.contours))
            if key in _FINE:
                continue
            out, most = Path(), 0
            for c in components(p):
                q, d = _open_piece(c, stem) if abs(c.area) >= topology.DUST else (c, 0)
                out.addPath(q)
                most = max(most, d)
        except PathOpsError:
            continue
        if most and topology.of_path(out) == topology.of_path(p):
            new[name] = snap(out, g.path)
            OPENED[name] = most
        else:
            _FINE.add(key)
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
                for _ in range(6):  # stepping away from one neighbour can near the next (a fraction bar)
                    try:
                        r = nudge(path)
                    except PathOpsError:
                        r = None
                    if r is None:
                        break
                    q = path = r
                if q is not None:
                    new[name] = snap(q, g.path)
                break
            if topology.of_path(g.path) in topology.also_ok().get(u, ()):
                continue  # an upstream master draws it joined
            q = split(g.path, want)
            if q is None:
                LEFT[name] = (have, want)
            else:
                new[name] = snap(q, g.path)
            break
    return open_up(gs.mapped(lambda g: g.with_(path=new[g.name]) if g.name in new else g))


if __name__ == "__main__":  # self-check: two blocks joined by a neck come apart, a hole survives
    from .geom import rect
    a = difference(rect(0, 0, 200, 200), rect(60, 60, 140, 140))
    p = union(union(a, rect(80, 190, 120, 260)), rect(0, 250, 200, 400))
    assert topology.of_path(p) == (1, 1)
    q = split(p, 2)
    assert q is not None and topology.of_path(q) == (2, 1), topology.of_path(q) if q else None
    assert split(a, 2) is None
    print("ok")
