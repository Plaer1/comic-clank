"""pipeline/drawn recipes: Latin and IPA letters, modifiers and combining marks. OWNER: worker KA (.clanker/futures/coverage.md).

  U+019F Ɵ  LATIN CAPITAL LETTER O WITH MIDDLE TILDE
  U+01AA ƪ  LATIN LETTER REVERSED ESH LOOP
  U+022F ȯ  LATIN SMALL LETTER O WITH DOT ABOVE
  U+0277 ɷ  LATIN SMALL LETTER CLOSED OMEGA
  U+0283 ʃ  LATIN SMALL LETTER ESH
  U+0285 ʅ  LATIN SMALL LETTER SQUAT REVERSED ESH
  U+02CA ˊ  MODIFIER LETTER ACUTE ACCENT
  U+02D3 ˓  MODIFIER LETTER CENTRED LEFT HALF RING
  U+1D17 ᴗ  LATIN SMALL LETTER BOTTOM HALF O
  U+1DC0  ᷀  COMBINING DOTTED GRAVE ACCENT
  U+20DB  ⃛  COMBINING THREE DOTS ABOVE
  U+20DD  ⃝  COMBINING ENCLOSING CIRCLE
  U+0488  ҈  COMBINING CYRILLIC HUNDRED THOUSANDS SIGN
  U+0489  ҉  COMBINING CYRILLIC MILLIONS SIGN
  U+1E3E Ḿ  LATIN CAPITAL LETTER M WITH ACUTE   (uprights: Comic Neue has them in its italics only)
  U+1E3F ḿ  LATIN SMALL LETTER M WITH ACUTE
  U+0275 ɵ  LATIN SMALL LETTER BARRED O                    (audit 2026-11-29: case partners and
  U+022E Ȯ  LATIN CAPITAL LETTER O WITH DOT ABOVE           siblings missing next to present ones)
  U+01A9 Ʃ  LATIN CAPITAL LETTER ESH
  U+0191 Ƒ  LATIN CAPITAL LETTER F WITH HOOK
  U+1EBC Ẽ  LATIN CAPITAL LETTER E WITH TILDE
  U+1EBD ẽ  LATIN SMALL LETTER E WITH TILDE
  U+01F8 Ǹ  LATIN CAPITAL LETTER N WITH GRAVE
  U+01F9 ǹ  LATIN SMALL LETTER N WITH GRAVE
  U+0294 ʔ  LATIN LETTER GLOTTAL STOP                (1.0.1, worker WA, .clanker/futures/kaomoji.md:
  U+0295 ʕ  LATIN LETTER PHARYNGEAL VOICED FRICATIVE  the text faces ʕ•ᴥ•ʔ ( ͡° ͜ʖ ͡°) ʘ‿ʘ (ᵔᴥᵔ))
  U+0296 ʖ  LATIN LETTER INVERTED GLOTTAL STOP
  U+0298 ʘ  LATIN LETTER BILABIAL CLICK
  U+1D25 ᴥ  LATIN LETTER AIN
  U+1D54 ᵔ  MODIFIER LETTER SMALL TOP HALF O

Letters built on this font's own letters (Ɵ ɵ ȯ ɷ ᴗ from O and o, Ḿ ḿ from M m and the acute of Ń ń,
Ȯ from O and the dot of Ċ, ẽ Ẽ from e E and the tilde of ñ Ñ, ǹ Ǹ from n N and the grave of ò Ò,
Ʃ its Σ (Unicode draws the capital esh as a sigma), Ƒ its F with the foot of its ƒ, the accents from
its acute, ring, grave and dots, ʔ ʕ ʖ from its ?, ʘ from its O and the period's dot, ᵔ from its º);
the rest drawn with its round pen at the stem (letters) or the accents' stroke (marks). The helpers
at the top are shared with symbols.py and arabic.py.
"""
import math

from .. import mono
from ..geom import Path, embolden, intersect, is_empty, remap
from .kit import Shape, bounds, put, rect, rot, scale, translate, union

BIG = 5000


# -- helpers (symbols.py uses them too)
def pick(p, keep):
    """The contours of p for which keep(contour) is true."""
    q = Path()
    pen = q.getPen()
    for c in p.contours:
        if keep(c):
            c.draw(pen)
    return q


def undust(p, least=40):
    """p without the specks (contours under `least` units^2) booleans and offsets leave."""
    return pick(p, lambda c: abs(c.area) >= least)


def tidy(recipes):
    """The recipes, each one's outline cleared of specks."""
    def wrap(fn):
        def run(k):
            s = fn(k)
            s.path = undust(s.path)
            return s
        run.__doc__ = fn.__doc__
        return run
    return {u: wrap(fn) for u, fn in recipes.items()}


def area(b):
    return (b[2] - b[0]) * (b[3] - b[1])


def biggest(p, hole=None):
    """The contour of p with the largest box (hole True / False: only among holes / pieces)."""
    cs = [c for c in p.contours if hole is None or (c.clockwise != outer_dir(p)) == hole]
    return max(cs, key=lambda c: area(c.bounds))


def outer_dir(p):
    return max(p.contours, key=lambda c: area(c.bounds)).clockwise


def one(c):
    q = Path()
    c.draw(q.getPen())
    return q


def runs(p, x=None, y=None):
    """Ink runs of p across the vertical line x or the horizontal line y: [(lo, hi)], sorted."""
    band = rect(x - 0.5, -BIG, x + 0.5, BIG) if x is not None else rect(-BIG, y - 0.5, BIG, y + 0.5)
    i = 1 if x is not None else 0
    return sorted((c.bounds[i], c.bounds[i + 2]) for c in intersect(p, band).contours)


def mid(p):
    x0, y0, x1, y1 = bounds(p)
    return (x0 + x1) / 2, (y0 + y1) / 2


def disk(x, y, r):
    k = 0.5523 * r
    p = Path()
    pen = p.getPen()
    pen.moveTo((x + r, y))
    pen.curveTo((x + r, y + k), (x + k, y + r), (x, y + r))
    pen.curveTo((x - k, y + r), (x - r, y + k), (x - r, y))
    pen.curveTo((x - r, y - k), (x - k, y - r), (x, y - r))
    pen.curveTo((x + k, y - r), (x + r, y - k), (x + r, y))
    pen.closePath()
    return p


def at(cx, cy, rx, ry, a):
    t = math.radians(a)
    return cx + rx * math.cos(t), cy + ry * math.sin(t)


def arc(cx, cy, rx, ry, a0, a1):
    """SVG path data: cubics along the ellipse from angle a0 to a1 (degrees; either way), from
    the current point (which should be at a0)."""
    n = max(1, math.ceil(abs(a1 - a0) / 90 - 1e-9))
    out = []
    for i in range(n):
        t0 = math.radians(a0 + (a1 - a0) * i / n)
        t1 = math.radians(a0 + (a1 - a0) * (i + 1) / n)
        h = 4 / 3 * math.tan((t1 - t0) / 4)
        p0 = (cx + rx * math.cos(t0), cy + ry * math.sin(t0))
        p3 = (cx + rx * math.cos(t1), cy + ry * math.sin(t1))
        c1 = (p0[0] - h * rx * math.sin(t0), p0[1] + h * ry * math.cos(t0))
        c2 = (p3[0] + h * rx * math.sin(t1), p3[1] - h * ry * math.cos(t1))
        out.append(f"C {c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p3[0]:.1f} {p3[1]:.1f}")
    return " ".join(out)


def cubic(p0, a0, p1, a1, f=0.4):
    """SVG path data: a cubic from the current point p0, leaving it at angle a0 (degrees), to p1,
    arriving there travelling at angle a1; handles f of the chord long."""
    d = f * math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    c1 = (p0[0] + d * math.cos(math.radians(a0)), p0[1] + d * math.sin(math.radians(a0)))
    c2 = (p1[0] - d * math.cos(math.radians(a1)), p1[1] - d * math.sin(math.radians(a1)))
    return f"C {c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p1[0]:.1f} {p1[1]:.1f}"


def M(x, y):
    return f"M {x:.1f} {y:.1f}"


def L(x, y):
    return f"L {x:.1f} {y:.1f}"


def round_cut(p, cut, x=None, y=None):
    """p cut along the line x or y (keeping the side given by cut: "below", "above", "left",
    "right"), the cut ends rounded off as the round pen would end them."""
    lo, hi = -BIG, BIG
    keep = {"below": lambda: rect(lo, lo, hi, y), "above": lambda: rect(lo, y, hi, hi),
            "left": lambda: rect(lo, lo, x, hi), "right": lambda: rect(x, lo, hi, hi)}[cut]()
    out = intersect(p, keep)
    for a, b in runs(p, x=x, y=y):
        c = (a + b) / 2
        out = union(out, disk(x, c, (b - a) / 2) if x is not None else disk(c, y, (b - a) / 2))
    return out


def crossbar(k):
    """Thickness of the H's crossbar: this font's horizontal stroke at this weight."""
    H = k.part("H")
    x0, _, x1, _ = bounds(H)
    return max(b - a for a, b in runs(H, x=(x0 + x1) / 2))


def touch(a, b, gap):
    return not is_empty(intersect(embolden(a, gap / 2), embolden(b, gap / 2)))


def away(a, b, gap, dx, dy):
    """b stepped along (dx, dy) until it keeps `gap` units of white from a."""
    for _ in range(60):
        if not touch(a, b, gap):
            break
        b = translate(b, dx, dy)
    return b


def ring(n, piece, cy, clear, turn=lambda a: 0):
    """n copies of piece round the point (0, cy), the first at the top, each turned turn(angle)
    degrees about its own middle; the circle as small as lets every copy keep `clear` units of
    white from a box clear[1] wide and clear[2] high round (0, cy) and from its neighbours."""
    turned = [rot(piece, turn(90 - i * 360 / n)) if turn(90 - i * 360 / n) else piece for i in range(n)]
    pw = max(bounds(q)[2] - bounds(q)[0] for q in turned)
    ph = max(bounds(q)[3] - bounds(q)[1] for q in turned)
    gap, bw, bh = clear
    rho = max(bw / 2 + gap + pw / 2, bh / 2 + gap + ph / 2, (math.hypot(pw, ph) + gap) / (2 * math.sin(math.pi / n)))
    out = Path()
    for i, q in enumerate(turned):
        x, y = at(0, cy, rho, rho, 90 - i * 360 / n)
        out = union(out, put(q, cy=y, dx=x))
    return out


# -- letters
def o_bar(k, letter="O"):
    """Ɵ: this font's O, a crossbar of the H's weight across the middle of its counter.
    ɵ: the same on its o (letter), the bar as heavy as Ɵ's."""
    O = k.part(letter)
    x0, y0, x1, y1 = biggest(O, hole=True).bounds
    cy = (y0 + y1) / 2
    return Shape(union(O, k.stroke(f"{M(x0 + 1, cy)} {L(x1 - 1, cy)}", w=crossbar(k))), base=letter)


def o_dot(k):
    """ȯ: this font's o, the dot of its ė over it (same height, same offset from the letter's middle)."""
    o = k.part("o")
    if "edotaccent" in k.gs:
        e = k.part("edotaccent")
        dot = pick(e, lambda c: c.bounds[1] > k.xh)
        dx = mid(o)[0] - mid(pick(e, lambda c: c.bounds[1] <= k.xh))[0]
        return Shape(union(o, translate(dot, dx)), base="o")
    return Shape(union(o, put(k.part("uni0307"), bottom=k.TOP, dx=mid(o)[0])), base="o")


def mark_over(k, base, plain, model, centre=False):
    """Ḿ ḿ: this font's M / m with the acute of its Ń / ń (model), at the same height and the same
    offset from the letter's middle. The acute: the model's contours that reach above the plain N / n
    (it may start below the letter's top: Serif Dyslexic Mono N's flags rise past the acute's foot).
    The same for ẽ Ẽ (e / E, the tilde of ñ / Ñ) and ǹ Ǹ (n / N, the grave of ò / Ò). centre: the mark
    on the middle of the base instead, for a model whose letter is lopsided (Ȯ: O, the dot of Ċ)."""
    b, e = k.part(base), k.part(model)
    top = bounds(k.part(plain))[3] + 1
    mark = pick(e, lambda c: c.bounds[3] > top)
    assert not is_empty(mark), model
    dx = mid(b)[0] - mid(mark if centre else pick(e, lambda c: c.bounds[3] <= top))[0]
    return Shape(union(b, translate(mark, dx)), base=base)


def narrow(p, cx, d):
    """p with the band from x = cx to cx + d taken out and its right side moved d left (arms made
    d shorter; cx where only horizontal strokes cross)."""
    left = intersect(p, rect(-BIG, -BIG, cx + 0.5, BIG))
    right = translate(intersect(p, rect(cx + d - 0.5, -BIG, BIG, BIG)), -d)
    return union(left, right)


def esh_capital(k):
    """Ʃ: this font's Σ (Unicode draws the capital esh as a sigma). Mono: centred in the cell where
    the Σ itself runs out of it (Dyslexic Mono Bold Italic, by 5 units)."""
    p = k.part("Sigma")
    if k.mono:
        lo = -mono.ITALIC_MID * k.tan                   # the cell's left edge, as mono.py judges italics
        x0, _, x1, _ = bounds(p)
        if x0 < lo or x1 > lo + k.cell:
            p = translate(p, lo + (k.cell - (x1 - x0)) / 2 - x0)
    return Shape(p, base="Sigma")


def hooked_F(k):
    """Ƒ: this font's F, its stem carried on below the baseline into the hook of its ƒ: ƒ's foot under
    the height where both are plain stems, made as wide as the F's stem there. Mono: where the hook
    would leave the cell, the F's arms get shorter and the letter moves right."""
    F, f = k.part("F"), k.part("florin")
    for y in (0.28 * k.xh, 0.22 * k.xh, 0.34 * k.xh):   # under the F's middle arm, over a foot slab
        sF, sf = runs(F, y=y), runs(f, y=y)
        if len(sF) == len(sf) == 1:
            break
    assert len(sF) == len(sf) == 1, (sF, sf)
    (a, b), (c, d) = sF[0], sf[0]
    s = (b - a) / (d - c)
    foot = remap(intersect(f, rect(-BIG, -BIG, BIG, y + 1)), lambda x, yy: (a + (x - c) * s, yy))
    top = intersect(F, rect(-BIG, y - 1, BIG, BIG))
    p = union(top, foot)
    if k.mono:
        lo = mono.MARGIN - mono.ITALIC_MID * k.tan   # the cell's left edge, as mono.py judges italics
        need = lo - bounds(p)[0]
        if need > 0:
            arms = runs(top, x=b + 20)                # the middle and top arms, just right of the stem
            end = min(max(r[1] for r in runs(top, y=(y0 + y1) / 2)) for y0, y1 in arms)
            p = translate(narrow(p, b + 0.4 * (end - b), need), need)
    return Shape(p, base="F")


def widen(p, cx, d):
    """p cut at x = cx, the right half moved d further right, the cut bridged at the
    thickness the strokes have there (an o drawn wider: its sides kept, top and bottom longer)."""
    left = intersect(p, rect(-BIG, -BIG, cx, BIG))
    right = translate(intersect(p, rect(cx, -BIG, BIG, BIG)), d)
    out = union(left, right)
    for a, b in runs(p, x=cx):
        out = union(out, rect(cx - 1, a, cx + d + 1, b))
    return out


def closed_omega(k):
    """ɷ: the o drawn as wide as this font's ω, a stem rising from the middle of its bowl to
    half the x-height (the ω's two tops joined over it)."""
    o = k.part("o")
    x0, y0, x1, y1 = bounds(o)
    om = bounds(k.part("omega"))
    d = max(0.0, (om[2] - om[0]) - (x1 - x0))
    if k.mono:  # inside the cell, with room each side
        d = max(0.0, min(d, k.cell - 60 - (x1 - x0)))
    cx = (x0 + x1) / 2
    p = widen(o, cx, d)
    w = k.stem
    bot = runs(o, x=cx)[0]
    stub = k.stroke(f"{M(cx + d / 2, (bot[0] + bot[1]) / 2)} {L(cx + d / 2, 0.5 * k.xh - w / 2)}", w=w)
    return Shape(union(p, stub))


def bottom_half_o(k):
    """ᴗ: the lower half of this font's o, its cut ends rounded by the pen."""
    o = k.part("o")
    x0, y0, x1, y1 = bounds(o)
    return Shape(round_cut(o, "below", y=(y0 + y1) / 2))


def esh(k, top, bottom):
    """ʃ drawn with the pen: a hook to the right at the top, the stem, a hook to the left at the
    bottom (like this font's f and j). Ink from `top` down to `bottom`."""
    w = k.stem
    r = 0.2 * k.xh
    rx = 1.3 * r                                  # the top hook runs out flat to the right, like the f's
    reach = rx * (1 + math.cos(math.radians(70))) + r * (1 + math.cos(math.radians(28)))
    if k.mono:  # both hooks inside the cell, with room each side
        f = min(1.0, (k.cell - 60 - w) / reach)
        r, rx = r * f, rx * f
    ct = top - w / 2 - r
    cb = bottom + w / 2 + r
    sx, sy = at(rx, ct, rx, r, 70)
    return k.stroke(f"{M(sx, sy)} {arc(rx, ct, rx, r, 70, 180)} {L(0, cb)} {arc(-r, cb, r, r, 0, -152)}")


def esh_loop(k):
    """ƪ: a closed loop at the top left, the stem down from its right side into the descender,
    a hook to the right at the foot."""
    w = k.stem
    r = 0.5 * w + 0.085 * k.xh         # loop radius: its eye stays open at every weight
    cy = k.asc - w / 2 - r
    rb = 0.2 * k.xh
    for _ in range(12):
        cb = 0.85 * k.desc + w / 2 + rb
        loop = f"{M(0, cy)} {arc(-r, cy, r, r, 0, 360)} Z"   # closed on its own: its eye is a clean hole
        p = k.stroke(loop, f"{M(0, cy)} {L(0, cb)} {arc(rb, cb, rb, rb, 180, 300)}")
        if not k.mono:
            break
        x0, _, x1, _ = bounds(k.space(p, False)[1])   # where the kit will put it in the cell
        if x0 >= 30 and x1 <= k.cell - 30:
            break
        rb *= 0.92                     # the foot hook is what runs out of the cell on the right
    return Shape(p)


def acute(k):
    """ˊ: this font's spacing acute."""
    return Shape(k.part("acute"))


def left_half_ring(k):
    """˓: the left half of this font's ring, the cut ends rounded, centred on half the x-height."""
    r = k.part("ring")
    x0, _, x1, _ = bounds(r)
    return Shape(put(round_cut(r, "left", x=(x0 + x1) / 2), cy=k.xh / 2))


def question_hook(k):
    """This font's ? without its dot (the contour that ends lowest)."""
    q = k.part("question")
    low = min(c.bounds[3] for c in q.contours)
    h = pick(q, lambda c: c.bounds[3] > low + 1)
    assert not is_empty(h) and len(list(h.contours)) < len(list(q.contours)), "question: no dot of its own"
    return h


CUT = 0.2    # ʔ: where the ?'s tail is cut, share of the hook's height up from its lowest point
BEND = 1.5   # ʔ: radius of the bend into the stem, in tail strokes


def glottal_stop(k):
    """ʔ drawn on this font's ?: the hook without the dot, its tail cut where it runs straight and
    carried on with the pen at the tail's own stroke, in a bend down into an upright stem to the
    baseline (the stem lands under the middle of the hook). The cut goes up where the bend would
    run under the baseline (Slab from Regular on, whose ? hangs low: 0.24 to 0.3 of the hook up)."""
    h = question_hook(k)
    _, ye, _, yt = bounds(h)

    def centre(y):
        a, b = runs(h, y=y)[-1]
        return (a + b) / 2, b - a

    for i in range(26):
        yc = ye + (CUT + 0.01 * i) * (yt - ye)
        (xa, _), (xc, run), (xb, _) = centre(yc - 8), centre(yc), centre(yc + 8)
        th = math.atan2(16, xb - xa)                  # the tail's slope (up to the right)
        t = run * math.sin(th)                        # its stroke, across it
        R = max(BEND * t, 0.16 * (yt - ye))           # Light: no tighter than the heavy weights' bend
        if yc - R * math.cos(th) >= 0.8 * t:          # room under the bend for some straight stem
            break
    cx, cy = xc + R * math.sin(th), yc - R * math.cos(th)   # the bend's centre
    back = 0.6 * t                                    # the pen starts inside the kept tail
    path = (f"{M(xc + back * math.cos(th), yc + back * math.sin(th))} {L(xc, yc)} "
            f"{arc(cx, cy, R, R, 90 + math.degrees(th), 180)} {L(cx - R, t / 2)}")
    return union(intersect(h, rect(-BIG, yc, BIG, BIG)), k.stroke(path, w=t))


def glottal(k, how=""):
    """ʔ; ʕ (how "reversed"): ʔ mirrored, so the bear's cheeks in ʕ•ᴥ•ʔ pair as mirror images;
    ʖ (how "inverted"): ʔ upside down, its bowl on the o's bottom, as the system fonts draw it (the
    nose in ( ͡° ͜ʖ ͡°)). Mono: left in the ?'s cell (the kit's centring on the mid-height runs would
    push the lopsided hook against the cell's edge), ʕ mirrored about the cell's middle as mono.py
    judges italics."""
    p = glottal_stop(k)
    if how == "inverted":
        _, y0, _, y1 = bounds(p)
        p = scale(p, 1, -1, 0, (y0 + y1) / 2)
        p = translate(p, 0, bounds(k.part("o"))[1] - bounds(p)[1])
    elif how == "reversed":
        p = scale(p, -1, 1, k.cell / 2 - mono.ITALIC_MID * k.tan if k.mono else 0)
    return Shape(p, base="question" if k.mono else "")


def bilabial_click(k):
    """ʘ: this font's O, a round dot of the period's size in the middle of its counter (at most 0.55
    of the counter's width: Dyslexic Mono Bold's narrow counter keeps white round it). The capital's
    size, as 10 of 12 system fonts draw it (Menlo and Arial Unicode: the o's)."""
    O = k.part("O")
    x0, y0, x1, y1 = biggest(O, hole=True).bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    left, right = runs(O, y=cy)[:2]
    d = min(k.dot_d, 0.55 * (right[0] - left[1]))
    return Shape(union(O, k.dot(cx, cy, d)), base="O")


NOSE = 0.29   # ᴥ: the nose's radius, share of the ink width
TIP = 0.4     # ᴥ: height of the nose's point, share of the o's height
EAR = 0.24    # ᴥ: height of the mouth's ends (centre line), share of the o's height


def ain(k):
    """ᴥ (the bear's muzzle in ʕ•ᴥ•ʔ): a round nose ending in a point (filled) over a mouth drawn with
    the pen: from the point two strokes run down and out to the baseline and turn up at the ends (an
    ω), as Arial, Tahoma, Times and Charter draw it. The o's height and 1.1 times its width (mono:
    at most the cell less 30 each side). The mouth's pen is the stem, lighter where the cups would
    close up (at most 0.19 of the width: Bold, Slab)."""
    ob = bounds(k.part("o"))
    top, W = ob[3], 1.1 * (ob[2] - ob[0])
    if k.mono:
        W = min(W, k.cell - 60)
    w = min(k.stem, 0.19 * W)
    r = NOSE * W
    cy, yp = top - r, TIP * top
    g = math.degrees(math.acos(min(1.0, r / (cy - yp))))   # where the point's sides leave the round
    nose = k.fill(f"{M(0, yp)} {L(*at(0, cy, r, r, -90 + g))} {arc(0, cy, r, r, -90 + g, 270 - g)} Z")
    xo, yo = W / 2 - w / 2, EAR * top
    xb, yb, ym = 0.56 * xo, w / 2, yp + 0.3 * w
    mouth = (f"{M(-xo, yo)} {cubic((-xo, yo), -65, (-xb, yb), 0)} {cubic((-xb, yb), 0, (0, ym), 62)} "
             f"{cubic((0, ym), -62, (xb, yb), 0)} {cubic((xb, yb), 0, (xo, yo), 65)}")
    return Shape(union(nose, k.stroke(mouth, w=w)))


def top_half_o(k):
    """ᵔ: the top half of this font's superscript o (its º), where the º sits, the cut ends rounded
    with the pen (the closed happy eyes of (ᵔᴥᵔ))."""
    o = k.part("ordmasculine")
    _, y0, _, y1 = bounds(o)
    return Shape(round_cut(o, "above", y=(y0 + y1) / 2))


# -- marks
def dotted_grave(k):
    """U+1DC0: this font's grave, a dot of its dot accent each side of it: below the upper
    end, above the lower end."""
    g = put(k.part("gravecomb"), cy=0)
    dot = put(k.part("uni0307"), cy=0)
    x0, y0, x1, y1 = bounds(g)
    t = k.t
    ux, uy = (x1 - x0 - t), -(y1 - y0 - t)
    n = math.hypot(ux, uy)
    ux, uy = ux / n, uy / n                       # along the grave, down to the right
    nx, ny = -uy, ux                              # across it, up to the right
    r = (bounds(dot)[3] - bounds(dot)[1]) / 2
    D = t / 2 + 0.45 * t + r
    s = 0.22 * n
    lo = translate(dot, -s * ux - D * nx, -s * uy - D * ny)
    hi = translate(dot, s * ux + D * nx, s * uy + D * ny)
    gap = 0.4 * t
    lo = away(g, lo, gap, -nx * 4, -ny * 4)
    hi = away(g, hi, gap, nx * 4, ny * 4)
    return k.top(union(g, union(lo, hi)))


def three_dots(k):
    """U+20DB: three dots of this font's dieresis, at its pitch."""
    d = k.part("uni0308")
    left, right = sorted(d.contours, key=lambda c: c.bounds[0])
    pitch = right.bounds[0] - left.bounds[0]
    return k.top(union(d, translate(one(right), pitch)))


def enclosing_circle(k):
    """U+20DD: a ring at the accents' stroke round a capital, centred on half the cap height."""
    cy = k.cap / 2
    R = 0.66 * k.cap
    return k.overlay(k.stroke(k.ellipse(0, cy, R, R), w=k.t), cy=cy)


def round_o(k):
    """(gap, width, height) of the room a sign round a letter leaves: this font's o."""
    x0, y0, x1, y1 = bounds(k.part("o"))
    return 0.08 * k.xh, x1 - x0, y1 - y0


def hundred_thousands(k):
    """U+0488: eight small upright arches (inverted breves drawn with the pen at the accents'
    stroke) round the letter."""
    w = k.t
    R = max(0.12 * k.xh, 0.6 * w)                     # a circular arc: its stroke never folds
    x, y = at(0, 0, R, R, 155)
    arch = k.stroke(f"{M(x, y)} {arc(0, 0, R, R, 155, 25)}", w=w)
    return k.overlay(ring(8, arch, k.xh / 2, round_o(k)), cy=k.xh / 2)


def millions(k):
    """U+0489: eight commas round the letter (this font's ’, the comma with a head), each turned
    so its tail points outwards: the one below the letter reads as a plain comma."""
    return k.overlay(ring(8, k.part("quoteright"), k.xh / 2, round_o(k), lambda a: (a + 90) % 360), cy=k.xh / 2)


RECIPES = tidy({
    0x019F: o_bar,
    0x01AA: esh_loop,
    0x022F: o_dot,
    0x0277: closed_omega,
    0x0283: lambda k: Shape(esh(k, k.asc, k.desc)),
    0x0285: lambda k: Shape(scale(esh(k, k.xh, k.desc), -1, 1)),
    0x02CA: acute,
    0x02D3: left_half_ring,
    0x1D17: bottom_half_o,
    0x1DC0: dotted_grave,
    0x20DB: three_dots,
    0x20DD: enclosing_circle,
    0x0488: hundred_thousands,
    0x0489: millions,
    0x1E3E: lambda k: mark_over(k, "M", "N", "Nacute"),
    0x1E3F: lambda k: mark_over(k, "m", "n", "nacute"),
    0x0275: lambda k: o_bar(k, "o"),
    0x022E: lambda k: mark_over(k, "O", "C", "Cdotaccent", centre=True),
    0x01A9: esh_capital,
    0x1EBC: lambda k: mark_over(k, "E", "N", "Ntilde"),
    0x1EBD: lambda k: mark_over(k, "e", "n", "ntilde"),
    0x01F8: lambda k: mark_over(k, "N", "O", "Ograve"),
    0x01F9: lambda k: mark_over(k, "n", "o", "ograve"),
    0x0191: hooked_F,
    0x0294: glottal,
    0x0295: lambda k: glottal(k, "reversed"),
    0x0296: lambda k: glottal(k, "inverted"),
    0x0298: bilabial_click,
    0x1D25: ain,
    0x1D54: top_half_o,
})
