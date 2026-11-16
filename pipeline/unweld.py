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
from functools import lru_cache

from . import config as C, glyphs, topology
from .geom import (CubicPen, Path, bounds, clean, copy, difference, embolden, intersect, is_empty, rect, remap,
                   round_corners, thin, translate, union)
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
        left, right = max(0.0, left), max(0.0, right)
        if left or right:
            # the outline moves by whole units (it stays on the grid); the advance is what it always was
            new[name] = g.with_(path=translate(g.path, math.floor(left + 0.5)), adv=g.adv + left + right)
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


WELD_CUT = 2.0  # units cut to either side of a hairline weld (the gap it leaves survives the grid)


def _uncork(p, want):
    """p with its thinnest wall between a new counter and the white outside cut through, when that
    makes its pieces and holes `want` for next to no ink; else None. The cut is a straight slot,
    2 * WELD_CUT wide, from the counter's nearest corner to where its growth first breaks out."""
    cs = [c for c in p.contours if abs(c.area) >= topology.DUST]
    outer = max(cs, key=lambda c: abs(c.area)).clockwise
    solid = Path()
    for c in cs:
        if c.clockwise == outer:
            c.draw(solid.getPen())
    solid = clean(solid)
    for h in sorted((c for c in cs if c.clockwise != outer), key=lambda c: -abs(c.area)):
        hole = Path()
        h.draw(hole.getPen())
        hole = clean(hole)
        for d in (4, 8, 12, 16, 20, 26, 32, 40):
            try:
                leak = difference(embolden(hole, d), solid)
                if is_empty(leak) or abs(leak.area) < 1:
                    continue
                (lx, ly), tip = _mid(leak), intersect(embolden(leak, d + 3), hole)
                if is_empty(tip):
                    break
                hx, hy = _mid(tip)
                n = math.hypot(lx - hx, ly - hy) or 1.0
                ux, uy = (lx - hx) / n, (ly - hy) / n
                a, b = (hx - 4 * ux, hy - 4 * uy), (lx + 4 * ux, ly + 4 * uy)
                slot = Path()
                pen = slot.getPen()
                pen.moveTo((a[0] - uy * WELD_CUT, a[1] + ux * WELD_CUT))
                pen.lineTo((b[0] - uy * WELD_CUT, b[1] + ux * WELD_CUT))
                pen.lineTo((b[0] + uy * WELD_CUT, b[1] - ux * WELD_CUT))
                pen.lineTo((a[0] + uy * WELD_CUT, a[1] - ux * WELD_CUT))
                pen.closePath()
                q = clean(difference(p, slot))
            except PathOpsError:
                break
            if topology.of_path(q) == want and abs(q.area) > 0.995 * abs(p.area):
                return q
            break
    return None


def unbubble(gs, most=6000.0):
    """A counter the upstream drawing does not have, walled by a thin loop (the bubble on the arm of
    the SemiBold Italic combining r): the hole is filled. Only small holes, only where no upstream
    master draws that many. A large one is a counter of the letter closed by a weld: see _uncork."""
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
                # a real counter shut by a hairline weld (Serif Mono Bold ᾨ: the slab feet of Ω, 2 to 4
                # units apart in the cell, meet): the weld is what an opening removes; cutting that one
                # neck, WELD_CUT wide, must bring back the upstream pieces and holes for next to no ink
                q = _uncork(p, (t[0], ref[u][1]))
                if q is not None:
                    new[name] = snap(q, g.path)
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
LIGHTER = (2, 4, 6)      # stroke weight a mark drawn here may give up per side (settle), at most 0.11 of the stem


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
    """(piece, units thinned), for the marks this pipeline draws itself (settle). A piece whose closed
    gaps open when its strokes get lighter is drawn that much lighter, by the least that opens them.
    White that stays whatever the weight is the tip of a join, not a closed gap: such a piece is left
    alone. Not run on letters: the owner's weights stay as they are (the audit lists their slits)."""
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


AT_GAP = 0.3  # x stem: white between the bowl's terminal and the stem of the a in @ (Comic Neue Regular: 0.3)


def open_at(p, stem):
    """@ with the bowl of its a open, or None when it is open already (or is not a shape this
    knows). Comic Neue draws the bowl's terminal 32 units above the round top of the a's stem: a
    level gap from the counter out to the right. Its Bold lets the two meet, and every weight
    stage here closes the gap from SemiBold on. The owner wants one structure at all weights: the
    gap is cut where the lighter weights have it, level, from the right corner of the counter
    (where terminal and stem meet) out to the white, AT_GAP x stem high, its new corners rounded.
    No stroke changes weight."""
    q = clean(p)
    t = topology.of_path(q)
    g = max(AT_GAP * stem, 16.0)
    shut = q
    if t and t[1] == 0:  # open, but by less than half the gap (a hairline at Medium): found on the outline with that closed
        try:
            shut = clean(thin(embolden(q, g / 4), g / 4))
        except PathOpsError:
            return None
    ts = topology.of_path(shut)
    if not t or not ts or ts != (t[0], 1):
        return None
    cs = [c for c in shut.contours if abs(c.area) >= topology.DUST]
    outer = max(cs, key=lambda c: abs(c.area)).clockwise
    hole = Path()
    next(c for c in cs if c.clockwise != outer).draw(hole.getPen())
    _, _, x1, _ = bounds(hole)
    tip = bounds(intersect(hole, rect(x1 - 3, -5000, x1 + 1, 5000)))   # the counter's right corner
    yc = (tip[1] + tip[3]) / 2
    for reach in (0.5, 0.8, 1.1, 1.5, 2.0):
        box = (x1 - 3, yc - g / 2, x1 + reach * stem, yc + g / 2)
        try:
            r = clean(difference(q, rect(*box)))
            if topology.of_path(r) != (t[0], 0) or abs(r.area) < 0.9 * abs(q.area):
                continue
            near = rect(box[0] - g, box[1] - g, box[2] + g, box[3] + g)
            soft = clean(union(difference(r, near), intersect(round_corners(r, g / 4), near)))
            return soft if topology.of_path(soft) == (t[0], 0) else r
        except PathOpsError:
            continue
    return None


def _slab_weight(gs):
    """The Slab stage hands every weight on as "Bold": its weight, from the stem of its l."""
    from .proportional import runs
    r = runs(gs["l"].path, [300])[0] if "l" in gs and not is_empty(gs["l"].path) else []
    st = r[0][1] - r[0][0] if r else C.SLAB["stem"]["Bold"]
    return min(C.SLAB["stem"], key=lambda w: abs(C.SLAB["stem"][w] - st))


def at_open(gs, family=None, weight=None, italic=False):
    """gs with an @ that reads (run once, on the finished outlines of a family: features.features_for).
    First the bowl of its a is opened (open_at): a weight stage closes it from SemiBold on. Then, where
    the owner calls the a a blot (from SemiBold up; every weight of the Slab families) or it is not
    readable, the @ is drawn again from Comic Neue's (at_redraw)."""
    at = gs.by_unicode().get(0x40)
    if not at or "l" not in gs or is_empty(gs[at].path) or is_empty(gs["l"].path):
        return gs
    from .proportional import runs
    r = runs(gs["l"].path, [300])[0]
    try:
        q = open_at(gs[at].path, min(max(r[0][1] - r[0][0], 40.0), 200.0)) if r else None
    except PathOpsError:
        q = None
    p = gs[at].path if q is None else snap(q, gs[at].path)
    if family is not None and weight is not None:
        if C.FAMILIES[family].get("slab"):
            weight = _slab_weight(gs)
        try:
            m = at_measure(p)
            if not at_keep(m, family, weight):
                N = glyphs.neue("Regular", italic)
                r = at_redraw(p, N[N.by_unicode()[0x40]].path, m["stroke"], at_ladder(weight, family))
                if r is not None:
                    p = snap(r, gs[at].path)
        except PathOpsError:
            pass
    return gs.mapped(lambda g: g.with_(path=p) if g.name == at else g)


# ---------- @: a readable a inside the ring at every weight ----------

AT_COUNTER = 0.55   # the a's counter holds a circle this x the @'s thinnest stroke ...
AT_COUNTER_MIN = 40.0  # ... and at least this wide
AT_RING = 0.35      # white between the ring and the a, x that stroke, everywhere they are not joined
AT_MARGIN = 1.1     # a redrawn @ keeps this much over both, so the curve refit cannot take it under
# The owner's minimums pass the slit blot of Sans SemiBold (counter 85 for 61, ring 43 for 39). An @ is
# kept as generated only while it reads like the approved Light to Medium ones (counter 1.05 x the
# stroke and more, ring 0.6 x and more); otherwise it is drawn again, to these.
AT_KEEP_COUNTER = 1.0
AT_KEEP_RING = 0.5
AT_TARGET = 1.15  # a redrawn @ may come out this much heavier than the generated one's ring, no more
# At text size what reads is white in units, not white against the stroke: the Mediums, the heaviest @
# the owner calls readable, keep a counter of 0.13 to 0.15 and a ring gap of 0.08 to 0.09 of their width
# (Sans 105 and 58 of 718, its italic 96 and 70 of 745). A redrawn @ keeps at least the lower.
AT_TEXT_COUNTER = 0.13
AT_TEXT_RING = 0.08
AT_GROW = 8.0  # units a redrawn @ may stand out of the generated one's box on each side (the owner allows 10)


def _ink(p):
    return abs(clean(p).area)


AT_PX = 2.0  # units per raster cell of the @ measures


def _at_counter(p):
    """(diameter of the largest circle in the a's counter, its centre), on a raster of the @: the
    distance to the nearest ink of every white cell (chamfer 3-4), kept only where all four axis rays
    meet ink twice, the a and then the ring. That is the counter, whether its bowl is open, closed
    or joined to the ring's white by a slit; white of the ring meets ink once going out."""
    from .proportional import runs
    x0, y0, x1, y1 = bounds(p)
    nx, ny = int((x1 - x0) / AT_PX) + 3, int((y1 - y0) / AT_PX) + 3
    ys = [y0 + (j - 1 + 0.5) * AT_PX for j in range(ny)]
    ink = [[False] * nx for _ in range(ny)]
    for j, rr in enumerate(runs(p, ys)):
        row = ink[j]
        for a, b in rr:
            for i in range(max(0, int((a - x0) / AT_PX + 0.5) + 1), min(nx, int((b - x0) / AT_PX + 0.5) + 1)):
                row[i] = True
    big = 10 ** 9
    D = [[0 if ink[j][i] else big for i in range(nx)] for j in range(ny)]
    for j in range(ny):
        for i in range(nx):
            if D[j][i]:
                v = D[j][i]
                if i:
                    v = min(v, D[j][i - 1] + 3)
                if j:
                    v = min(v, D[j - 1][i] + 3)
                    if i:
                        v = min(v, D[j - 1][i - 1] + 4)
                    if i + 1 < nx:
                        v = min(v, D[j - 1][i + 1] + 4)
                D[j][i] = v
    for j in range(ny - 1, -1, -1):
        for i in range(nx - 1, -1, -1):
            if D[j][i]:
                v = D[j][i]
                if i + 1 < nx:
                    v = min(v, D[j][i + 1] + 3)
                if j + 1 < ny:
                    v = min(v, D[j + 1][i] + 3)
                    if i + 1 < nx:
                        v = min(v, D[j + 1][i + 1] + 4)
                    if i:
                        v = min(v, D[j + 1][i - 1] + 4)
                D[j][i] = v

    def onward(line):  # ink runs from each cell to the end of the line
        out, n, prev = [0] * len(line), 0, False
        for k in range(len(line) - 1, -1, -1):
            if line[k] and not prev:
                n += 1
            prev = line[k]
            out[k] = n
        return out
    right = [onward(row) for row in ink]
    left = [onward(row[::-1])[::-1] for row in ink]
    cols = [[ink[j][i] for j in range(ny)] for i in range(nx)]
    up = [onward(c) for c in cols]
    down = [onward(c[::-1])[::-1] for c in cols]
    best, at = 0, None
    for j in range(ny):
        for i in range(nx):
            d = D[j][i]
            if best < d < big and right[j][i] >= 2 and left[j][i] >= 2 and up[i][j] >= 2 and down[i][j] >= 2:
                best, at = d, (x0 + (i - 1 + 0.5) * AT_PX, ys[j])
    return 2 * best / 3 * AT_PX, at


def _at_rays(p, centre, n=72):
    """(narrowest white between the ring and the a, median width of the ring) along rays from the a's
    counter: on each ray the outermost stroke is the ring and the white just inside it the gap. Rays
    where ring and a are one stroke (the tail's join), and their neighbours within 25 degrees, are left
    out: that white runs out to the crotch by design."""
    from .proportional import runs
    cx, cy = centre
    found = []
    for i in range(n):
        t = 2 * math.pi * i / n
        c, sn = math.cos(t), math.sin(t)
        q = remap(p, lambda x, y: (cx + (x - cx) * c + (y - cy) * sn, cy - (x - cx) * sn + (y - cy) * c))  # the ray along +x
        rr = [(a, b) for a, b in runs(q, [cy])[0] if b > cx and b - a >= 6]
        found.append((rr[-1][0] - rr[-2][1], rr[-1][1] - rr[-1][0]) if len(rr) >= 2 else None)
    joined = [i for i, w in enumerate(found) if w is None]
    keep = [w for i, w in enumerate(found) if w is not None
            and all(min(abs(i - j), n - abs(i - j)) * 360 / n > 25 for j in joined)]
    if not keep:
        return 0.0, 0.0
    widths = sorted(w for _, w in keep)
    return min(g for g, _ in keep), widths[len(widths) // 2]


def at_measure(p):
    """{pieces, holes, stroke, counter, ring, ink} of an @. stroke: the median width of its ring
    (a stroke here thinner than that only makes the requirements easier)."""
    q = clean(p)
    t = topology.of_path(q) or (0, 0)
    counter, centre = _at_counter(q)
    x0, y0, x1, y1 = bounds(q)
    ring, s = _at_rays(q, centre or ((x0 + x1) / 2, (y0 + y1) / 2))
    return dict(pieces=t[0], holes=t[1], stroke=round(s, 1), ink=round(_ink(q)),
                counter=round(counter, 1), ring=round(ring, 1) if centre else 0.0)


def at_readable(m, margin=1.0, counter=AT_COUNTER, ring=AT_RING):
    return m["pieces"] == 1 and m["holes"] == 0 and m["counter"] >= margin * max(AT_COUNTER_MIN, counter * m["stroke"]) \
        and m["ring"] >= margin * ring * m["stroke"]


AT_KEPT = ("Light", "Regular", "Medium")  # owner: these read; from SemiBold up the a is a blot


def at_keep(m, family, weight):
    """Does the generated @ stay? The owner's call: Light to Medium do where they are readable;
    from SemiBold up, and in the Slab families at every weight, the a is a blot: drawn again."""
    return weight in AT_KEPT and not C.FAMILIES[family].get("slab") and at_readable(m)


def at_ladder(weight, family):
    """Share of the heaviest readable ink (over the bare drawing) a redrawn @ takes. Bold takes it all,
    SemiBold nearly all: readable caps them at about Medium's ink already (the owner: no lighter than it
    must be). Lighter weights are redrawn only where the whole ladder is (Slab) or theirs failed
    (Dyslexic Mono): they step down with the family's stems, as their boxes alone would not."""
    if weight in ("SemiBold", "Bold"):
        return {"SemiBold": 0.95, "Bold": 1.0}[weight]
    f = C.FAMILIES[family]
    if f.get("slab"):
        return C.SLAB["stem"][weight] / C.SLAB["stem"]["Bold"]
    return C.stem(weight, f["dyslexic"]) / C.stem("Bold", f["dyslexic"])


def at_redraw(p, src, target, ladder=1.0, report=None):
    """@ drawn again from `src` (Comic Neue Regular's @: the bowl of its a open, the ring well clear)
    inside p's box (AT_GROW larger each side), grown evenly by e: the heaviest e that keeps it readable
    (at_readable with AT_MARGIN, and the text-size floors) and its ring no heavier than AT_TARGET x
    `target` (the generated @'s stroke); then `ladder` of that ink over the bare drawing, so that one
    weight is never as heavy as the next. None if nothing reads. (Growing the ring outward as well, to
    carry more ink, was tried: what it gains, the smaller a it needs gives back.)"""
    x0, y0, x1, y1 = bounds(p)
    x0, y0, x1, y1 = x0 - AT_GROW, y0 - AT_GROW, x1 + AT_GROW, y1 + AT_GROW
    sx0, sy0, sx1, sy1 = bounds(src)
    w = x1 - x0

    def draw(e):
        kx, ky = (x1 - x0 - 2 * e) / (sx1 - sx0), (y1 - y0 - 2 * e) / (sy1 - sy0)
        q = remap(src, lambda x, y: (x0 + e + (x - sx0) * kx, y0 + e + (y - sy0) * ky))
        q = clean(embolden(q, e)) if e > 0 else clean(q)
        # Comic Neue leaves 32 units between the bowl's terminal and the stem: growth past 16 a side
        # shuts it, and it is cut again where it was (open_at), now in an a with its counter
        t = topology.of_path(q)
        if t and t[1]:
            o = open_at(q, target)
            q = o if o is not None else q
        return q

    def ok(e):
        try:
            q = draw(e)
            m = at_measure(q)
        except PathOpsError:
            return None
        b = bounds(q)
        good = at_readable(m, AT_MARGIN) and m["counter"] >= AT_TEXT_COUNTER * w and m["ring"] >= AT_TEXT_RING * w \
            and m["stroke"] <= AT_TARGET * target and max(abs(u - v) for u, v in zip(b, (x0, y0, x1, y1))) <= 2
        return (q, m) if good else None

    bare = ok(0.0)
    if bare is None:
        return None
    lo, hi = 0.0, 60.0
    for _ in range(8):  # the heaviest readable e (more weight only closes white)
        e = (lo + hi) / 2
        if ok(e) is None:
            hi = e
        else:
            lo = e
    q, m = ok(lo) or bare
    if ladder < 1:  # lighter weights: the same drawing grown less
        want = bare[1]["ink"] + ladder * (m["ink"] - bare[1]["ink"])
        a, b = 0.0, lo
        for _ in range(7):
            e = (a + b) / 2
            r = ok(e)
            if r is not None and r[1]["ink"] <= want:
                a, q, m = e, r[0], r[1]
            else:
                b = e
    if report is not None:
        report.update(e=round(lo, 1), ink=m["ink"])
    return q


@lru_cache(maxsize=None)
def name_reference():
    """glyph name -> (pieces, holes) of Fira's own glyph of that name (wght 400): the reference for
    glyphs without a code point (ligatures, alternates) and for the control pictures, which the
    code point reference leaves out."""
    return {n: t for n, t in ((n, topology.of_path(g.path)) for n, g in glyphs.fira(400.0).items() if not is_empty(g.path)) if t}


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
    named = name_reference()
    for name, g in gs.items():
        if name in named and not is_empty(g.path) and not g.unicodes:
            # no code point reference: Fira's glyph of the same name says how many pieces it has. Only a
            # weld is undone, and never in a piece of a sequence (.seq, .spacer): those join their
            # neighbours at the cell edge, and their parts stay where they are.
            have, want = pieces(name), named[name][0]
            if have and have < want and ".seq" not in name and ".spacer" not in name and g.origin != "mark":
                q = split(g.path, want)
                if q is None:
                    LEFT[name] = (have, want)
                else:
                    new[name] = snap(q, g.path)
            continue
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
