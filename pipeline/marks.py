"""Combining Diacritical Marks U+0300-036F: draw the ones Fira and Neue do not have.

  add_missing(gs, mono, italic) -> (GlyphSet, {name: (class, anchor x, anchor y or None)})

Every missing mark is built from outlines already in `gs` (the final outlines of this family,
weight and slant): existing marks moved, flipped, turned or cut; bars cut from the macron, so
they have the accents' stroke; lowercase letters scaled down and emboldened back to that
stroke. Nothing comes from another font. New glyphs: adv 0, mark=True, origin "mark", name
uniXXXX, appended to the order. Runs last, from features.features_for, so no stage reshapes them.

Shapes are drawn upright with the ink centred on x = 0 and slanted at the end. The anchor is
given upright too: features.mark_features slants it and moves the glyph over the previous one.
Classes: top / bottom (stack through mkmk), overlay, horn (top right corner of the base),
hook (bottom right). y None = the height the existing marks of that class use.
"""
import math

from . import config as C, topology, unweld
from .geom import Path, bounds, clean, embolden, intersect, is_empty, rect, remap, scale, stem_widths, thin, translate, union
from .glyphs import G, GlyphSet

BLOCK = range(0x300, 0x370)
ALIAS = {0x340: "gravecomb", 0x341: "acutecomb", 0x343: "uni0313"}  # same shape and place: one glyph, two code points
BELOW = 70   # clear space under the baseline / descender for a mark below
LETTER = 0.55  # U+0363-036F: lowercase letters at this size
WEDGE, FLAT = 1.17, 1.03  # l's stem at mid height over at the x-height: Dyslexic 1.3-1.4, Sans 1.06-1.08, Slab 1.00
THIN = 1.0   # Dyslexic: the thin top of a small letter grows to this share of the accents' stroke (0.9 left ͩ Light Italic at 0.036)

BIG = 5000


def _centre(p):
    x0, _, x1, _ = bounds(p)
    return translate(p, -(x0 + x1) / 2)


def _mid(p):
    x0, y0, x1, y1 = bounds(p)
    return (x0 + x1) / 2, (y0 + y1) / 2


def flipv(p):
    return scale(p, 1, -1, oy=_mid(p)[1])


def fliph(p):
    return scale(p, -1, 1, ox=_mid(p)[0])


def rot(p, deg):
    """Turn counter-clockwise about the middle of the ink box."""
    (cx, cy), c, s = _mid(p), math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return remap(p, lambda x, y: (cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c))


def put(p, bottom=None, top=None, cy=None, dx=0):
    _, y0, _, y1 = bounds(p)
    dy = bottom - y0 if bottom is not None else top - y1 if top is not None else cy - (y0 + y1) / 2 if cy is not None else 0
    return translate(_centre(p), dx, dy)


CLEAR = 16  # units of white two parts of one mark keep, whatever the weight


def _filled(c):
    q = Path()
    c.draw(q.getPen())
    return q


def _dot_apart(p, d):
    """The small i (two contours, the dot over the stem), about to grow by d: the dot raised as far as
    both pieces need to grow in full and stay CLEAR apart (0.25 of the growth kept the dot clear at
    Bold: ͥ ink fell SemiBold -> Bold 0.928). Any other p is returned as it is."""
    cs = sorted(clean(p).contours, key=lambda c: c.bounds[1])
    if len(cs) != 2 or cs[1].bounds[1] <= cs[0].bounds[3]:
        return p
    lift = max(0.0, 2 * d + CLEAR - (cs[1].bounds[1] - cs[0].bounds[3]))
    return union(_filled(cs[0]), translate(_filled(cs[1]), 0, lift))


def _touch(a, b, gap=CLEAR):
    return not is_empty(intersect(embolden(a, gap / 2), embolden(b, gap / 2)))


def _apart(a, b, dx, dy):
    """b stepped on along (dx, dy) until CLEAR of a: the gaps are set in stroke widths, and a
    nested or negative one (two waves, two breves) closes when the weight goes up."""
    for _ in range(40):
        if not _touch(a, b):
            break
        b = translate(b, dx, dy)
    return b


def beside(a, b, gap):
    """b right of a, vertical middles level, the pair centred."""
    (_, ay), (_, by) = _mid(a), _mid(b)
    return _centre(union(a, _apart(a, translate(b, bounds(a)[2] + gap - bounds(b)[0], ay - by), 5, 0)))


def stack(a, b, gap):
    """b over a, both centred."""
    a, b = _centre(a), _centre(b)
    return union(a, _apart(a, translate(b, 0, bounds(a)[3] + gap - bounds(b)[1]), 0, 5))


def nest(a, b, away=None):
    """b (a dot) set in the hollow of a (a breve) as placed: drawn smaller until CLEAR of it.
    away: (dx, dy) it then steps along if it still touches (the Slab breve at Bold has no
    hollow left for a dot: the fermata was one blob)."""
    for _ in range(10):
        if not _touch(a, b):
            break
        (cx, cy), (_, y0, _, _) = _mid(b), bounds(b)
        b = scale(b, 0.92, 0.92, cx, y0 if bounds(a)[1] <= y0 + 1 else cy)
    return union(a, _apart(a, b, *away) if away else b)


def _open(p, d):
    """p grown by up to d: less where the full growth would close a counter or pinch an opening
    (a small m at Bold: three legs in one blob)."""
    def legs(q):
        _, y0, _, y1 = bounds(q)
        return [len(stem_widths(q, y0 + f * (y1 - y0))) for f in (0.2, 0.3, 0.4)]
    base = clean(p)
    t0, n0 = topology.of_path(base), legs(base)
    for k in (1.0, 0.7, 0.45, 0.25, 0.1):
        q = clean(embolden(base, d * k)) if d * k > 0 else base
        closed = clean(thin(embolden(q, 7), 7))                 # white under 14 units wide counts as closed
        # grown shut altogether there is no opening left to pinch (m, Dyslexic Mono Bold): the legs must still be apart somewhere
        if topology.of_path(q) == t0 and abs(closed.area) < 1.03 * abs(q.area) and any(a >= b for a, b in zip(legs(q), n0)):
            return q
    return base


def over(a, b):
    """b laid on a, middles together."""
    (ax, ay), (bx, by) = _mid(a), _mid(b)
    return union(a, translate(b, ax - bx, ay - by))


def add_missing(gs, mono, italic):
    have = gs.by_unicode()
    missing = [u for u in BLOCK if u not in have]
    out = GlyphSet(gs).copy_meta(gs)
    for u, n in ALIAS.items():
        if u in missing and n in out:
            out[n] = out[n].with_(unicodes=sorted(set(out[n].unicodes) | {u}))
    missing = [u for u in missing if u not in ALIAS or ALIAS[u] not in out]
    if not missing:
        return out, {}
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0

    def up(name):
        return _centre(remap(gs[name].path, lambda x, y: (x - y * tan, y)))

    GRAVE, ACUTE, CIRC, TILDE, MACRON, BREVE, DOT, DIER, RING, CARON = (up(n) for n in (
        "gravecomb", "acutecomb", "uni0302", "tildecomb", "uni0304", "uni0306", "uni0307", "uni0308", "uni030A", "uni030C"))
    LINE, COMMA, OGONEK = up("uni0305"), up("uni0313"), up("uni0328")
    mx0, my0, mx1, my1 = bounds(MACRON)
    W, t = mx1 - mx0, my1 - my0          # the macron: the accents' bar and their stroke
    TOP = bounds(CIRC)[1]                # where the ink of a mark above starts
    cell = C.MONO_ADV if mono else gs["o"].adv
    ell = remap(gs["l"].path, lambda x, y: (x - y * tan, y))
    stem = max(stem_widths(ell, C.XH / 2) or [t])
    ltop = max(stem_widths(ell, bounds(up("x"))[3]) or [stem])  # l at the x-height: a wedge's thin top
    ring = up("o")
    ox = (bounds(ring)[0] + bounds(ring)[2]) / 2
    horiz = min((c.bounds[3] - c.bounds[1] for c in intersect(ring, rect(ox - 1, -BIG, ox + 1, BIG)).contours), default=ltop)
    wedge, lstem = stem > WEDGE * ltop, stem
    if stem < FLAT * ltop:
        # Slab: the accents keep Regular's weight from Regular up (slab.params), the letters grow on. The small
        # letters are grown as at Regular, so they follow their letter (the growth fell with the stem: ink -2.5%
        # a weight). The italic l measures 150.9 at Regular, hence the 1%.
        lstem = min(stem, 1.01 * C.SLAB["stem"]["Regular"])
    oy = _mid(gs["uni0335"].path)[1] if "uni0335" in gs else C.XH / 2  # height of the stroke overlays

    def bar(w):
        """The macron at another length: its own two ends, a straight piece between."""
        e = min(w, W) / 2
        left = intersect(MACRON, rect(mx0 - 1, my0 - 1, mx0 + e + 1, my1 + 1))
        right = translate(intersect(MACRON, rect(mx1 - e - 1, my0 - 1, mx1 + 1, my1 + 1)), w - W)
        p = union(left, right)
        if w > W:
            p = union(p, rect(mx0 + e - 1, my0, mx1 - e + w - W + 1, my1))
        return _centre(p)

    def vbar(h):
        return rot(bar(h), 90)

    def small(p, k, stroke=None):
        """Scale by k, then grow the outline back to the accents' stroke."""
        (cx, cy), s = _mid(p), t if stroke is None else stroke
        return _open(scale(p, k, k, cx, cy), max(0, (min(s, t) - k * s) / 2))

    def letter(name, ky=1.0):
        p = scale(up(name), LETTER, LETTER * ky)
        d = max(0, (0.9 * t - LETTER * lstem) / 2)
        if wedge:  # Dyslexic: the thin top (and the o's thin top bar, ky smaller for z) grown up to the accents' stroke
            d = max(d, (THIN * t - LETTER * min(ltop, ky * horiz)) / 2)
        return _open(_dot_apart(p, d), d)

    def half(p, right):
        (cx, _), (x0, y0, x1, y1) = _mid(p), bounds(p)
        return intersect(p, rect(cx, y0 - 1, x1 + 1, y1 + 1) if right else rect(x0 - 1, y0 - 1, cx, y1 + 1))

    def hook():  # the question mark without its dot
        q = remap(gs["question"].path, lambda x, y: (x - y * tan, y))
        p = Path()
        max(q.contours, key=lambda c: c.bounds[3] - c.bounds[1]).draw(p.getPen())
        return small(p, 0.4, stem)

    a = 0.7 * W                           # side of the small bar figures (tacks, corners, plus, square)
    HB, VB = bar(a), vbar(a)
    TACK = union(HB, translate(VB, 0, a / 2 - t / 2))                                   # up tack
    CORNER = union(translate(HB, 0, a / 2 - t / 2), translate(VB, a / 2 - t / 2, 0))    # top right corner
    BRIDGE = union(translate(bar(0.75 * W), 0, a / 2 - t / 2),
                   union(translate(VB, -0.375 * W + t / 2, 0), translate(VB, 0.375 * W - t / 2, 0)))
    q = 0.9 * W
    SQUARE = union(union(translate(bar(q), 0, q / 2 - t / 2), translate(bar(q), 0, t / 2 - q / 2)),
                   union(translate(vbar(q), q / 2 - t / 2, 0), translate(vbar(q), t / 2 - q / 2, 0)))
    CROSS = union(rot(bar(0.85 * W), 45), rot(bar(0.85 * W), -45))
    HEAD = rot(small(CARON, 0.6), 90)    # arrowhead pointing right
    sdot, sbreve, stilde = small(DOT, 0.8), small(BREVE, 0.6), small(TILDE, 0.8)

    def arrow(w, both=False):
        b = bar(w)
        p = union(b, translate(HEAD, bounds(b)[2] + 0.3 * t - bounds(HEAD)[2], _mid(b)[1] - _mid(HEAD)[1]))
        return union(p, fliph(p)) if both else p

    def wide(p):
        """A mark over two letters: cut in the middle, pulled apart by a cell, bridged at the cut."""
        cx, cy = _mid(p)
        _, y0, _, y1 = bounds(intersect(p, rect(cx - 1, -BIG, cx + 1, BIG)))
        p = union(translate(half(p, False), -cell / 2), translate(half(p, True), cell / 2))
        h = min(y1 - y0, t) / 2  # a tilde is cut through its diagonal: bridge it at stroke weight
        return union(p, rect(cx - cell / 2 - 1, (y0 + y1) / 2 - h, cx + cell / 2 + 1, (y0 + y1) / 2 + h))

    right = 0.4 * cell  # marks "above right": ink this far right of the base centre
    top = lambda p, **k: (put(p, bottom=TOP), "top", k.get("ax", 0), None)
    bot = lambda p, **k: (put(p, top=-BELOW), "bottom", k.get("ax", 0), None)
    lay = lambda p: (put(p, cy=oy), "overlay", 0, None)

    def corner_mark(p, cls, fx, fy):  # attached by a point of its own ink box
        x0, y0, x1, y1 = bounds(p)
        return p, cls, x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)

    recipes = {
        0x309: lambda: top(hook()),
        0x30D: lambda: top(vbar(a)),
        0x30E: lambda: top(beside(vbar(a), vbar(a), 0.8 * t)),
        0x310: lambda: top(nest(BREVE, _apart(BREVE, put(sdot, bottom=bounds(BREVE)[1] + 1.3 * t), 0, 5))),
        0x311: lambda: top(flipv(BREVE)),
        0x312: lambda: top(rot(COMMA, 180)),
        0x315: lambda: top(COMMA, ax=-right),
        0x31A: lambda: top(CORNER, ax=-right),
        0x31B: lambda: corner_mark(_centre(COMMA), "horn", 0.25, 0.3),
        0x33D: lambda: top(CROSS),
        0x33E: lambda: top(rot(small(TILDE, 0.7), 90)),
        0x33F: lambda: top(stack(LINE, LINE, 0.8 * t)),
        0x344: lambda: top(up("dieresistonos")) if "dieresistonos" in gs else top(stack(DIER, small(ACUTE, 0.8), 0.3 * t)),
        0x346: lambda: top(BRIDGE),
        0x34A: lambda: top(over(TILDE, rot(bar(0.75 * W), 65))),
        0x34B: lambda: top(stack(stack(small(DOT, 0.6), stilde, 0.2 * t), small(DOT, 0.6), 0.2 * t)),
        0x34C: lambda: top(stack(stilde, stilde, -0.4 * t)),
        0x350: lambda: top(HEAD),
        0x351: lambda: top(half(RING, False)),
        0x352: lambda: top(nest(flipv(BREVE), put(sdot, bottom=bounds(BREVE)[1]), (0, -5))),
        0x357: lambda: top(half(RING, True)),
        0x358: lambda: top(DOT, ax=-right),
        0x35B: lambda: top(letter("z", 0.6)),
        0x35D: lambda: top(wide(BREVE), ax=-cell / 2),
        0x35E: lambda: top(bar(W + cell), ax=-cell / 2),
        0x360: lambda: top(wide(TILDE), ax=-cell / 2),
        0x361: lambda: top(wide(flipv(BREVE)), ax=-cell / 2),
        # below
        0x316: lambda: bot(GRAVE),
        0x317: lambda: bot(ACUTE),
        0x318: lambda: bot(rot(TACK, 90)),
        0x319: lambda: bot(rot(TACK, -90)),
        0x31C: lambda: bot(half(RING, False)),
        0x31D: lambda: bot(TACK),
        0x31E: lambda: bot(flipv(TACK)),
        0x31F: lambda: bot(union(HB, VB)),
        0x320: lambda: bot(bar(0.6 * W)),
        0x321: lambda: corner_mark(fliph(OGONEK), "hook", 0.4, 0.92),
        0x322: lambda: corner_mark(OGONEK, "hook", 0.6, 0.92),
        0x323: lambda: bot(DOT),
        0x324: lambda: bot(DIER),
        0x325: lambda: bot(RING),
        0x329: lambda: bot(vbar(a)),
        0x32A: lambda: bot(BRIDGE),
        0x32B: lambda: bot(beside(sbreve, sbreve, -t)),
        0x32C: lambda: bot(CARON),
        0x32D: lambda: bot(CIRC),
        0x32E: lambda: bot(BREVE),
        0x32F: lambda: bot(flipv(BREVE)),
        0x330: lambda: bot(TILDE),
        0x331: lambda: bot(MACRON),
        0x332: lambda: bot(LINE),
        0x333: lambda: bot(stack(LINE, LINE, 0.8 * t)),
        0x339: lambda: bot(half(RING, True)),
        0x33A: lambda: bot(flipv(BRIDGE)),
        0x33B: lambda: bot(SQUARE),
        0x33C: lambda: bot(beside(flipv(sbreve), flipv(sbreve), -t)),
        0x347: lambda: bot(stack(bar(0.6 * W), bar(0.6 * W), 0.7 * t)),
        0x348: lambda: bot(beside(vbar(a), vbar(a), 0.8 * t)),
        0x349: lambda: bot(rot(CORNER, 180)),
        0x34D: lambda: bot(arrow(1.2 * W, both=True)),
        0x34E: lambda: bot(rot(arrow(0.8 * W), 90)),
        0x353: lambda: bot(CROSS),
        0x354: lambda: bot(fliph(HEAD)),
        0x355: lambda: bot(HEAD),
        0x356: lambda: bot(beside(HEAD, rot(HEAD, 90), 0.3 * t)),
        0x359: lambda: bot(union(vbar(0.8 * W), union(rot(bar(0.8 * W), 30), rot(bar(0.8 * W), -30)))),
        0x35A: lambda: bot(beside(RING, RING, -t)),
        0x35C: lambda: bot(wide(BREVE), ax=-cell / 2),
        0x35F: lambda: bot(bar(W + cell), ax=-cell / 2),
        0x362: lambda: bot(arrow(W + cell), ax=-cell / 2),
        # through the letter
        0x334: lambda: lay(TILDE),
        0x337: lambda: lay(rot(bar(0.9 * W), 55)),
        0x338: lambda: lay(rot(bar(2.8 * W), 62)),
    }
    for u, ch in zip(range(0x363, 0x370), "aeioucdhmrtvx"):
        recipes[u] = lambda ch=ch: top(letter(ch))

    info = {}
    for u in missing:
        name = f"uni{u:04X}"
        if u == 0x34F:  # combining grapheme joiner: invisible
            out[name] = G(name, Path(), 0, [u], "mark", True)
        else:
            p, cls, ax, ay = recipes[u]()
            assert not is_empty(p), name
            if 0x363 <= u <= 0x36F:
                p = unweld.settle(p, stem, 20.0)  # same box: the anchor stays right
            out[name] = G(name, clean(remap(p, lambda x, y: (x + y * tan, y))), 0, [u], "mark", True)
            info[name] = (cls, ax, ay)
        out.order.append(name)
    return out, info

