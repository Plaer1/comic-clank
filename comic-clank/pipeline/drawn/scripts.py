"""pipeline/drawn recipes: Georgian, Armenian, Ethiopic, Canadian syllabics. OWNER: worker KB (.clanker/futures/coverage.md).

  U+10D0 ა  GEORGIAN LETTER AN
  U+10DA ლ  GEORGIAN LETTER LAS
  U+1C90 Ა  GEORGIAN MTAVRULI CAPITAL LETTER AN    (ა on the capital height: CSS uppercase maps ა to it)
  U+1C9A Ლ  GEORGIAN MTAVRULI CAPITAL LETTER LAS   (ლ, tail and all, between the baseline and the capital height)
  U+053E Ծ  ARMENIAN CAPITAL LETTER CA
  U+056E ծ  ARMENIAN SMALL LETTER CA
  U+1368 ፨  ETHIOPIC PARAGRAPH SEPARATOR
  U+1557 ᕗ  CANADIAN SYLLABICS FO
  U+1555 ᕕ  CANADIAN SYLLABICS FI        (ᕗ turned a quarter turn left; worker WD, .clanker/futures/kaomoji.md)
  U+141B ᐛ  CANADIAN SYLLABICS NASKAPI WAA (this font's ᐊ and two dots; worker WD)

Proportions read off the macOS references by eye (Helvetica, SF Georgian and Arial Unicode for
Georgian, Helvetica Neue and SF Georgian for Mtavruli, SF Armenian, Noto Sans Armenian and
Mshtakan for Armenian, Kefa for Ethiopic, Euphemia UCAS and Noto Sans Canadian Aboriginal for the
syllabics) and set on this font's x-height, capitals and own letters; the outlines are this font's
round pen.
"""
import math

from ..geom import Path, intersect, is_empty, offset
from ..mono import ITALIC_MID, _runs
from .eastasia import arc, dense
from .kit import Shape, bounds, translate, union


MTAVRULI_WIDE = 1.09   # Ლ against ლ (Helvetica Neue, SF Georgian)


def _width(k, name):
    x0, _, x1, _ = bounds(k.part(name))
    return x1 - x0


def an(k, s=1.0, top=None):
    """ა a round bowl open at the top left; its right side rises into a stroke that ends at the top, left of the middle.
    Ა (Mtavruli): the bowl s times as big and the stroke rising to `top`, the capital height (Helvetica Neue's Ა is
    1.13 and SF Georgian's 1.17 times as wide as their ა, the bowls' middles at 0.32 and 0.35 of the capital height)."""
    xh, w = k.xh, k.stem
    W = 0.85 * xh * s                                          # ink width (Helvetica 0.84, SF Georgian 0.85 of the x-height)
    bot = -0.012 * xh + w / 2
    by = 0.38 * xh * s                                          # where the right side stands upright
    yt = (xh if top is None else top) - w / 2
    v = (yt - by) / (xh - w / 2 - 0.38 * xh)                   # 1 for ა: the rising stroke drawn out to a taller top
    cx, rx, ry = W / 2, W / 2 - w / 2, by - bot
    stroke = (f"M {0.41 * xh * s:.1f} {yt:.1f} C {0.43 * xh * s:.1f} {yt - 0.12 * xh * v:.1f} "
              f"{cx + rx:.1f} {by + 0.28 * xh * v:.1f} {cx + rx:.1f} {by:.1f} ")
    return Shape(k.stroke(stroke + arc(cx, by, rx, ry, 360, 164, False)))


def las(k, mtavruli=False):
    """ლ three humps at the x-height: two short stems between them, the right leg curling in at the
    foot, the left side sweeping down into a tail under the baseline that hooks down at the right;
    the tail starts in a spur left of where the left side meets it.
    Ლ (mtavruli): the same letter, tail and all, between the baseline and the capital height, and
    MTAVRULI_WIDE times as wide (proportional fonts; Helvetica Neue and SF Georgian: 1.09)."""
    xh, w, d = k.xh, k.stem, k.desc
    W = _width(k, "m") if k.mono else 1.8 * _width(k, "o") * (MTAVRULI_WIDE if mtavruli else 1)
    if k.mono:
        w = min(w, 0.296 * W - 75)                             # four strokes side by side in one cell
    yT = xh - w / 2                                             # hump tops
    yv = 0.64 * xh                                              # where the humps meet the stems
    yS = 0.27 * xh + w / 2                                      # stem feet
    x1, x2, xL, xR = 0.353 * W, 0.649 * W, w / 2, W - w / 2
    h1 = 0.205 * W
    ys = -0.12 * xh - max(0.0, w - 0.12 * xh) * 0.5            # the tail, under the baseline (lower for a heavy pen)
    sx = 0.10 * W + w / 2                                       # the spur's end
    m = 0.47 * W                                                # where the left side joins the tail
    hump1 = (f"M {x1:.1f} {yS:.1f} L {x1:.1f} {yv:.1f} C {x1:.1f} {yv + 0.25 * xh:.1f} {h1 + 0.09 * W:.1f} {yT:.1f} {h1:.1f} {yT:.1f} "
             f"C {h1 - 0.12 * W:.1f} {yT:.1f} {xL:.1f} {0.78 * xh:.1f} {xL:.1f} {0.48 * xh:.1f} "
             f"C {xL:.1f} {0.16 * xh:.1f} {0.2 * W:.1f} {ys + 0.06 * xh:.1f} {m:.1f} {ys:.1f}")
    hump2 = f"M {x2:.1f} {yS:.1f} L {x2:.1f} {yv:.1f} " + arc((x1 + x2) / 2, yv, (x2 - x1) / 2, yT - yv, 0, 180, False)
    hump3 = (f"M {x2:.1f} {yv:.1f} " + arc((x2 + xR) / 2, yv, (xR - x2) / 2, yT - yv, 180, 0, False)
             + f" C {xR:.1f} {0.3 * xh:.1f} {xR - 0.02 * W:.1f} {0.16 * xh + w / 2:.1f} {0.88 * W:.1f} {0.07 * xh + w / 2:.1f}")
    hx, ye = 0.685 * W, min(d + w / 2, ys - 0.5 * w)            # the hook's end: at the descender, and always below the tail
    tail = (f"M {sx:.1f} {ys:.1f} L {m:.1f} {ys:.1f} "
            f"C {m + 0.55 * (hx - m):.1f} {ys:.1f} {hx - 0.1 * (hx - m):.1f} {ys + 0.3 * (ye - ys):.1f} {hx:.1f} {ye:.1f}")
    move = None
    if mtavruli:  # centre lines from the hook's end (ye) to the hump tops (yT) onto the baseline and the capital height
        lo, hi = w / 2 - 0.01 * k.cap, k.cap - w / 2
        move = lambda x, y: (x, lo + (y - ye) * (hi - lo) / (yT - ye))  # noqa: E731
    return Shape(k.stroke(hump1, hump2, hump3, tail, w=w, move=move))


def ca(k):
    """Ծ a round bowl under a bar; the bar's left end turns up in a hook to the cap height."""
    C, w = k.cap, k.stem
    W = _width(k, "O")
    yb = 0.84 * C                                               # the bar
    bot, topb = -0.01 * C + w / 2, yb - w / 2                    # the bowl's centre-line overlaps the bar's lower half
    bowl = k.ellipse(W / 2, (bot + topb) / 2, W / 2 - w / 2, (topb - bot) / 2)
    xc = 0.02 * C + w / 2
    bar = (f"M {W - w / 2:.1f} {yb:.1f} L {0.25 * W:.1f} {yb:.1f} "
           f"C {0.13 * W:.1f} {yb:.1f} {xc:.1f} {yb + 0.04 * C:.1f} {xc:.1f} {1.03 * C - w / 2:.1f}")
    return Shape(k.stroke(bowl, bar))


def ca_small(k):
    """ծ the lowercase of Ծ: a round bowl as wide and as tall as the o, a bar running on from its top to its
    right side; from the bowl's top a hook rises to the ascender, leaning back over the bowl's left side
    (SF Armenian, Noto Sans Armenian, Mshtakan)."""
    xh, w = k.xh, k.stem
    W = _width(k, "o")
    yb = xh - w / 2                                             # the bar, and the bowl's top: the bar runs on from it
    bot = -0.012 * xh + w / 2
    bowl = k.ellipse(W / 2, (bot + yb) / 2, W / 2 - w / 2, (yb - bot) / 2)
    xc, yt = 0.03 * xh + w / 2, k.asc - w / 2
    xj, r = 0.42 * W, yt - yb                                   # where the hook leaves the bar; its rise
    bar = (f"M {W - w / 2:.1f} {yb:.1f} L {xj:.1f} {yb:.1f} "
           f"C {xj - 0.06 * W:.1f} {yb + 0.45 * r:.1f} {xc + 0.06 * W:.1f} {yt - 0.3 * r:.1f} {xc:.1f} {yt:.1f}")
    return Shape(k.stroke(bowl, bar))


def paragraph(k):
    """፨ seven dots: a column of three, two each side half a step lower and higher (a hexagon round the middle one)."""
    C = k.cap
    d = min(1.2 * k.dot_d, 0.2 * C)                              # the dots stay apart: Kefa's are 0.42 of their spacing
    if k.mono:
        d = min(d, 0.3 * _width(k, "O"))
    y0, y2 = -0.02 * C + d / 2, 1.04 * C - d / 2
    y1, step = (y0 + y2) / 2, (y2 - y0) / 2
    s = 1.03 * step
    if k.mono:
        s = min(s, (_width(k, "O") - d) / 2)
    dots = [(0, y0), (0, y1), (0, y2), (-s, y0 + step / 2), (-s, y1 + step / 2), (s, y0 + step / 2), (s, y1 + step / 2)]
    p = k.dot(*dots[0], d)
    for x, y in dots[1:]:
        p = union(p, k.dot(x, y, d))
    return Shape(p)


def fo(k):
    """ᕗ a chevron pointing right; its upper arm ends in a closed loop at the top left."""
    C, w = k.cap, dense(k)
    W = 0.98 * C
    if k.mono:
        W = min(W, _width(k, "O") - 16)                         # mono centres the body, not the box: room for the apex
    R = max(0.25 * C, w + 0.08 * C)                             # the loop, ink radius: its counter stays open
    ox, oy, r = R, 1.02 * C - R, R - w / 2
    ax = W - w / 2                                              # apex
    bx, by = 0.045 * C + w / 2, w / 2                           # foot of the lower arm

    def clear(ay):  # white between the loop and the lower arm
        ux, uy = ax - bx, ay - by
        L = math.hypot(ux, uy)
        return abs((ox - bx) * uy - (oy - by) * ux) / L - R - w / 2
    ay = 0.575 * C
    while ay > 0.45 * C and clear(ay) < 0.06 * C:
        ay -= 5
    D = math.hypot(ax - ox, ay - oy)
    t = math.atan2(ay - oy, ax - ox) + math.acos(r / D)         # where the upper arm leaves the loop, on its tangent
    tx, ty = ox + r * math.cos(t), oy + r * math.sin(t)
    arms = f"M {bx:.1f} {by:.1f} L {ax:.1f} {ay:.1f} L {tx:.1f} {ty:.1f}"
    return Shape(k.stroke(arms, k.ellipse(ox, oy, r, r), w=w))


def _in_cell(k, p):
    """Mono: p centred on its ink box in the cell and drawn on the space, so the kit leaves it there (the kit centres
    the ink at mid height, which pushes ᕕ's foot against the cell edge); italic: slanted about mono.ITALIC_MID, as
    the kit slants spacing glyphs. Proportional: the kit spaces it."""
    if not k.mono:
        return Shape(p)
    x0, _, x1, _ = bounds(p)
    space = k.gs.by_unicode()[0x20]
    return Shape(translate(p, (k.cell - x0 - x1) / 2 - ITALIC_MID * k.tan), base=space)


def fi(k):
    """ᕕ ᕗ turned a quarter turn to the left, as Euphemia UCAS and Noto Sans Canadian Aboriginal draw it (syllabics
    turn their letters, they do not mirror them): a chevron pointing up; its left arm runs into a closed loop at the
    bottom left, its right arm stands on the baseline at the right. ᕗ's pen, box, loop and white; in a mono cell
    the loop is smaller, as there it sits beside the foot and the arm (ᕗ's sits over its foot)."""
    C, w = k.cap, dense(k)
    W = 0.98 * C
    R = max(0.25 * C, w + 0.08 * C)                             # the loop, ink radius: its counter stays open
    if k.mono:
        W = min(W, _width(k, "O") - 16)
        R = min(R, max(0.265 * W, w + 0.05 * C))                # Euphemia UCAS: the loop 0.53 of the width across
    ox, oy, r = R, R - 0.02 * C, R - w / 2                      # dips under the baseline as ᕗ's loop rises over the cap height
    ay = 1.02 * C - w / 2                                       # apex, as high as ᕗ's loop
    bx, by = W - w / 2, w / 2                                   # foot of the right arm

    def clear(ax):  # white between the loop and the right arm
        ux, uy = bx - ax, by - ay
        L = math.hypot(ux, uy)
        return abs((ox - ax) * uy - (oy - ay) * ux) / L - R - w / 2
    ax = 0.43 * W                                               # Euphemia UCAS: the apex 0.43 of the width from the left
    while ax < 0.62 * W and clear(ax) < 0.06 * C:
        ax += 5
    D = math.hypot(ax - ox, ay - oy)
    t = math.atan2(ay - oy, ax - ox) + math.acos(r / D)         # where the left arm meets the loop, on its tangent
    tx, ty = ox + r * math.cos(t), oy + r * math.sin(t)
    arms = f"M {bx:.1f} {by:.1f} L {ax:.1f} {ay:.1f} L {tx:.1f} {ty:.1f}"
    return _in_cell(k, k.stroke(arms, k.ellipse(ox, oy, r, r), w=w))


def _cap_dot(k):
    """This font's dot over a capital (the top contour of its Ė), centred on x = 0, y = 0; its centre height and
    its height."""
    best = None
    for c in k.part(k.gs.by_unicode()[0x0116]).contours:
        if best is None or c.bounds[1] > best.bounds[1]:
            best = c
    q = Path()
    best.draw(q.getPen())
    x0, y0, x1, y1 = bounds(q)
    return translate(q, -(x0 + x1) / 2, -(y0 + y1) / 2), (y0 + y1) / 2, y1 - y0


def waa(k):
    """ᐛ this font's own ᐊ with two dots (Euphemia UCAS): the long-vowel dot over ᐊ's upright right side (inside its
    ink: the corner), as high over ᐊ as Ė's dot is over the capital height; Naskapi's w dot at the upper left, 0.285
    of the width in, its top on ᐊ's top; where that leaves less white to the slanted side than Noto's 0.55 of the dot
    (heavy weights), moved out square to that side until it does.
    Spaced as drawn glyphs are, not on ᐊ's own place: the font's ᐊ sits off centre in its advance (Mono Bold Italic:
    3 units over the cell's right edge)."""
    a = k.gs.by_unicode()[0x140A]
    tri = k.part(a)
    x0, y0, x1, y1 = bounds(tri)
    dot, dy, dh = _cap_dot(k)
    dx1 = bounds(dot)[2]
    side = _runs(tri, (y0 + y1) / 2)[-1]                       # ᐊ's right side at mid height
    p = union(tri, translate(dot, min((side[0] + side[1]) / 2, x1 - dx1), y1 + dy - k.cap))
    xw, yw = x0 + 0.285 * (x1 - x0), y1 - dh / 2
    nx, ny = -(y1 - y0) / 2, x1 - x0                            # square to the slanted side, outwards
    n = math.hypot(nx, ny)
    while not is_empty(intersect(offset(translate(dot, xw, yw), 0.55 * dh), tri)):
        xw, yw = xw + 5 * nx / n, yw + 5 * ny / n
    return _in_cell(k, union(p, translate(dot, xw, yw)))


RECIPES = {
    0x10D0: an,
    0x10DA: las,
    0x053E: ca,
    0x056E: ca_small,
    0x1C90: lambda k: an(k, 1.15, k.cap),
    0x1C9A: lambda k: las(k, mtavruli=True),
    0x1368: paragraph,
    0x1557: fo,
    0x1555: fi,
    0x141B: waa,
}
