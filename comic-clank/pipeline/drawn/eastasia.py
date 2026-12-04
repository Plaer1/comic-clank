"""pipeline/drawn recipes: kana, CJK punctuation, Hangul letters, Yi, and the East Asian characters of
classic text faces. OWNERS: worker KB (.clanker/futures/coverage.md), worker WC (.clanker/futures/kaomoji.md).
East Asian wide (W, F) take two cells in mono, halfwidth (H) one; drawn.add reads it from unicodedata.

  U+3002 。  IDEOGRAPHIC FULL STOP
  U+309C ゜  KATAKANA-HIRAGANA SEMI-VOICED SOUND MARK
  U+30CE ノ  KATAKANA LETTER NO
  U+30FB ・  KATAKANA MIDDLE DOT
  U+3147 ㅇ  HANGUL LETTER IEUNG
  U+314D ㅍ  HANGUL LETTER PHIEUPH
  U+A1AD ꆭ  YI SYLLABLE HLU
  U+A242 ꉂ  YI SYLLABLE MGU
  U+A27A ꉺ  YI SYLLABLE HOX
  U+A411 ꐑ  YI SYLLABLE QUR
  U+A4A1 ꒡  YI RADICAL GA
  text faces (WC): U+3007 〇  U+3063 っ  U+3064 つ  U+3065 づ  U+30C4 ツ  U+30EE ヮ  U+30FD ヽ  U+5F61 彡
  U+76CA 益  U+FE35 ︵  U+FE4F ﹏  U+FF09 ）  U+FF61 ｡  U+FF89 ﾉ  U+FF9F ﾟ

Every character sits in the square body of a full-width character, em(k): the ideographic em of
a CJK font (-0.12 em to 0.88 em), sized so its kana reach about the height of this font's capitals
and ascenders. Places and sizes are written in that em, read off the macOS references by eye
(Hiragino for kana and CJK punctuation, Apple SD Gothic Neo and Arial Unicode for Hangul, Noto
Sans Yi for Yi); the outlines are this font's round pen. Glyphs with several strokes side by side
take dense(k), lighter than the stem at heavy weights as the font's own @ is, and grow wider where
the pen still needs room: white between their pieces is set in units, so no piece welds or splits
between Light and Bold.
"""
import math

from ..geom import is_empty
from ..mono import ITALIC_MID
from .kit import Shape, bounds, intersect, put, translate, union


def em(k):
    """Side of the square body. Sans: 902, the box of the font's own corner brackets (-110..790)."""
    return 0.645 * (k.cap + k.asc)


def yi(k):
    """Noto Sans Yi's em in font units: its Yi reach its cap height (0.714 em), ours (cap + asc) / 2."""
    return 1.09 * em(k)


def dense(k):
    """Pen of a glyph with several strokes side by side: the stem, lighter at heavy weights as the
    font's own @ is (Sans Bold 104 against the stem's 121)."""
    return min(k.stem, 0.082 * em(k) + 0.25 * k.stem)


def arc(cx, cy, rx, ry, a0, a1, move=True):
    """SVG path data of an elliptical arc from angle a0 to a1 (degrees; counter-clockwise when a1 > a0)."""
    n = max(1, math.ceil(abs(a1 - a0) / 90 - 1e-9))
    d = math.radians(a1 - a0) / n
    h = 4 / 3 * math.tan(d / 4)
    a = math.radians(a0)
    x, y = cx + rx * math.cos(a), cy + ry * math.sin(a)
    out = [f"M {x:.1f} {y:.1f}"] if move else []
    for _ in range(n):
        b = a + d
        x1, y1 = cx + rx * math.cos(b), cy + ry * math.sin(b)
        out.append(f"C {x - h * rx * math.sin(a):.1f} {y + h * ry * math.cos(a):.1f} "
                   f"{x1 + h * rx * math.sin(b):.1f} {y1 - h * ry * math.cos(b):.1f} {x1:.1f} {y1:.1f}")
        a, x, y = b, x1, y1
    return " ".join(out)


def line(x0, y0, x1, y1, inset=0):
    """SVG path data of a straight stroke, both ends pulled in by inset (a round cap's w / 2, so the ink ends where given)."""
    L = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / L * inset, (y1 - y0) / L * inset
    return f"M {x0 + ux:.1f} {y0 + uy:.1f} L {x1 - ux:.1f} {y1 - uy:.1f}"


def ring(k, cx, cy, ox, oy, w):
    """A ring whose ink box is 2 ox by 2 oy, drawn with pen w."""
    return k.stroke(k.ellipse(cx, cy, ox - w / 2, oy - w / 2), w=w)


# -- CJK punctuation and kana (Hiragino)

def full_stop(k):
    """。 a ring 0.31 em across in the lower left quarter, dipping 0.07 em under the baseline."""
    E, w = em(k), 0.75 * k.stem
    d = max(0.31 * E, 2 * w + 0.12 * E)  # the counter stays open at Bold
    return Shape(ring(k, 0, -0.07 * E + d / 2, d / 2, d / 2, w))


def handakuten(k):
    """゜ a ring 0.227 em across at the top of the em (0.878 em)."""
    E, w = em(k), 0.7 * k.stem
    d = max(0.227 * E, 2 * w + 0.09 * E)
    return Shape(ring(k, 0, 0.878 * E - d / 2, d / 2, d / 2, w))


def middle_dot(k):
    """・ a dot in the middle of the em (0.38 em), larger than the period."""
    return Shape(k.dot(0, 0.38 * em(k), 1.3 * k.dot_d))


def no(k):
    """ノ one stroke falling to the left, bending evenly: nearly upright at the top right, flatter at the bottom left."""
    E, w = em(k), k.stem
    x0, y0 = 0.778 * E, 0.763 * E - w / 2                     # ink about 0.15..0.82 em by 0..0.763 em
    x3, y3 = 0.19 * E, w / 2 - 0.003 * E
    a, b = 0.40 * E, 0.28 * E                                  # handles: leaving at -105.6 degrees, arriving at -150
    c1 = (x0 - a * 0.269, y0 - a * 0.963)
    c2 = (x3 + b * 0.866, y3 + b * 0.5)
    # mono: centred in its two cells by its ink box (the kit's mid-height centring left it 70-102 units left)
    return centred(k, k.stroke(f"M {x0:.1f} {y0:.1f} C {c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {x3:.1f} {y3:.1f}"))


# -- Hangul letters (Apple SD Gothic Neo, Arial Unicode)

def ieung(k):
    """ㅇ a ring a little wider than tall in the middle of the em (the pen of ㅍ, so the two match)."""
    E, w = em(k), dense(k)
    ox, oy = max(0.548 * E, 2 * w + 0.26 * E) / 2, max(0.481 * E, 2 * w + 0.2 * E) / 2
    return Shape(ring(k, 0, 0.366 * E, ox, oy, w))


def phieuph(k):
    """ㅍ a bar; under it, clear of it, two short uprights leaning in a little, standing on a longer bar."""
    E, w = em(k), dense(k)
    yt, yb = 0.62 * E - w / 2, 0.10 * E + w / 2               # bar centre-lines: ink 0.10..0.62 em
    up = yt - w - 0.045 * E                                    # uprights' tops: 0.045 em of white under the bar
    hb = max(0.12 * E, (w + 0.12 * E) / 2)                    # uprights' feet at +-hb
    ht = hb + 0.025 * E
    top = line(-0.29 * E, yt, 0.28 * E, yt, w / 2)
    bot = line(-0.30 * E, yb, 0.30 * E, yb, w / 2)
    ups = f"M {-ht:.1f} {up:.1f} L {-hb:.1f} {yb + 0.1 * w:.1f} M {ht:.1f} {up:.1f} L {hb:.1f} {yb + 0.1 * w:.1f}"
    return Shape(k.stroke(top, bot, ups, w=w))


# -- Yi (Noto Sans Yi; Yi reach 0.714 of its em)

def hlu(k):
    """ꆭ an epsilon (two bowls open to the right, a stub at the waist), a flat arc outside each bowl."""
    N, w = yi(k), dense(k)
    top, bot = 0.714 * N - w / 2, w / 2
    mid = bot + 0.535 * (top - bot)                            # the waist, a little above the middle
    rx = 0.115 * N + max(0.0, w - 0.06 * N) / 2               # bowls' half width (centre-line)
    end = 0.75 * rx                                             # where the ends and the stub stop
    yu, ru, yl, rl = (top + mid) / 2, (top - mid) / 2, (mid + bot) / 2, (mid - bot) / 2
    upper = f"M {end:.1f} {top:.1f} L 0 {top:.1f} " + arc(0, yu, rx, ru, 90, 270, False) + f" L {end:.1f} {mid:.1f}"  # and the stub
    lower = (f"M {0.5 * end:.1f} {mid:.1f} L 0 {mid:.1f} " + arc(0, yl, rx, rl, 90, 270, False)
             + f" L {end:.1f} {bot:.1f}")                       # starts inside the stub: a cusp or a cap at the waist left slivers
    # the small arcs: "(" 0.3 em tall in ink beside each bowl, spread apart until 0.05 em of white is
    # left between them, then moved out until 0.05 em of white is left beside the bowl
    sx, s55 = 0.15 * N, math.sin(math.radians(55))
    sy = max(0.05 * N, (0.30 * N - w) / (2 * s55))
    lift = max(0.0, (0.05 * N + w + 2 * sy * s55 - (yu - yl)) / 2)
    arcs = []
    for yc, ry, dy in ((yu, ru, lift), (yl, rl, -lift)):
        bowl = _pts(0, yc, rx, ry, 90, 270)
        xs = -rx - w
        while _gap(_pts(xs, yc + dy, sx, sy, 125, 235), bowl) < w + 0.05 * N:
            xs -= 4
        arcs.append(arc(xs, yc + dy, sx, sy, 125, 235))
    return Shape(k.stroke(upper, lower, *arcs, w=w))


def _pts(cx, cy, rx, ry, a0, a1, n=16):
    """Points along an elliptical arc."""
    return [(cx + rx * math.cos(t), cy + ry * math.sin(t)) for t in (math.radians(a0 + (a1 - a0) * i / (n - 1)) for i in range(n))]


def _gap(a, b):
    """Least distance between two runs of points (centre-lines: subtract the pen for the white)."""
    return min(math.hypot(x0 - x1, y0 - y1) for x0, y0 in a for x1, y1 in b)


def mgu(k):
    """ꉂ a tall arc bowed to the left, crossed by a bar and by two strokes fanning out to the left."""
    N, w = yi(k), dense(k)
    wc = 0.85 * w                                              # the crossers: lines over the arc
    bow = k.spline((0.37 * N, 0.714 * N - w / 2), (0.255 * N, 0.57 * N), (0.206 * N, 0.357 * N),
                   (0.255 * N, 0.15 * N), (0.36 * N, w / 2))
    y = 0.369 * N
    dt, db = max(0.162 * N, wc + 0.09 * N), max(0.149 * N, wc + 0.09 * N)  # the crossers' right ends stay clear of the bar
    bars = [line(0.08 * N, max(0.632 * N, y + dt + 0.09 * N), 0.413 * N, y + dt, wc / 2),
            line(0.036 * N, y, 0.388 * N, y, wc / 2),
            line(0.08 * N, min(0.10 * N, y - db - 0.07 * N) + wc / 2, 0.413 * N, y - db, wc / 2)]
    return Shape(union(k.stroke(bow, w=w), k.stroke(*bars, w=wc)))


def hox(k):
    """ꉺ a tall ring, a small ring inside it a little above the middle, a shallow arch over it."""
    N, w = yi(k), dense(k)
    wi, g = 0.85 * w, 0.05 * N                                 # inner pen; white between the rings
    cy, oy = 0.3505 * N, 0.3635 * N                             # outer ring: ink -0.013..0.714 em
    yi_ = 0.369 * N
    rxi = max(0.076 * N, 0.035 * N + wi / 2)                   # inner ring, centre-line
    ryi = min(1.58 * rxi, oy - w - g - wi / 2 - (yi_ - cy))
    ox = max(0.228 * N, rxi + wi / 2 + g + w)                  # outer ring, ink half width
    apex = 0.714 * N + 0.09 * N + w / 2                        # arch top, centre-line
    c, s = 0.153 / 0.228 * ox, 0.065 * N                       # arch half chord and rise
    R = (c * c + s * s) / (2 * s)
    a = math.degrees(math.asin(c / R))
    rings = union(ring(k, 0, cy, ox, oy, w), k.stroke(k.ellipse(0, yi_, rxi, ryi), w=wi))
    return Shape(union(rings, k.stroke(arc(0, apex - R, R, R, 90 - a, 90 + a), w=w)))


def qur(k):
    """ꐑ a tall ring with two short bars standing on its floor."""
    N, w = yi(k), dense(k)
    wb = 0.85 * w
    hb = max(0.0635 * N, wb / 2 + 0.025 * N)                   # bars' centre-lines at +-hb: 0.05 em of white between
    cy, oy = 0.357 * N, 0.37 * N                                # ring: ink -0.013..0.727 em
    ry = oy - w / 2
    f = math.sqrt(1 - ((0.2 * N - cy) / ry) ** 2)              # the ring's width at 0.2 em, half-way up the bars
    ox = max(0.228 * N, (hb + wb / 2 + 0.045 * N + w / 2) / f + w / 2)
    top = 0.362 * N + max(0.0, w - 0.06 * N) / 2 - wb / 2      # bars' tops: 0.362 em, higher as the pen grows
    floor = cy - ry
    bars = f"M {-hb:.1f} {top:.1f} L {-hb:.1f} {floor:.1f} M {hb:.1f} {top:.1f} L {hb:.1f} {floor:.1f}"
    return Shape(union(ring(k, 0, cy, ox, oy, w), k.stroke(bars, w=wb)))


def ga(k):
    """꒡ a round cup in the upper half: upright arms at the top (0.714 em), floor at 0.372 em (the pen of the other Yi)."""
    N, w = yi(k), dense(k)
    top = 0.714 * N - w / 2
    rx = (0.521 * N - w) / 2 + max(0.0, w - 0.09 * N) / 2
    ry = top - (0.372 * N + w / 2)
    return Shape(k.stroke(arc(0, top, rx, ry, 180, 360), w=w))


# -- the East Asian characters of classic text faces (worker WC): Hiragino Maru Gothic W4 for kana and 益 (Kaku
#    Gothic W3 / W6 where Maru's strokes touch), Hiragino Sans GB for ︵ ﹏. Places are written from the em's left
#    edge (x 0..1 em) and the baseline; ink extents stay where the reference has them, centre-lines move in by half
#    the pen. ｡ and ﾟ are 。 and ゜ in one mono cell (Hiragino's halfwidth forms keep the same ring).

def centred(k, p, wide=True):
    """Shape(p); mono: p in the middle of its cells by its ink box, as mono.py judges an italic cell (the kit centres
    on the ink's mid-height body: for つ that is only its right side, which put its left end up to 280 units out of
    the cell), kept there by drawing it on a glyph of that advance (」 two cells, the period one; only the advance is used)."""
    if not k.mono:
        return Shape(p)
    x0, _, x1, _ = bounds(p)
    cell = 2 * k.cell if wide else k.cell
    return Shape(translate(p, cell / 2 - ITALIC_MID * k.tan - (x0 + x1) / 2), base="uni300D" if wide else "period")


def sweep(x0, y0, a0, l0, x3, y3, a3, l3, move=True):
    """SVG path data of a cubic from (x0, y0), leaving at angle a0 with handle l0, to (x3, y3), arriving
    travelling at angle a3 with handle l3 (degrees, counter-clockwise from +x)."""
    a, b = math.radians(a0), math.radians(a3)
    return ((f"M {x0:.1f} {y0:.1f} " if move else "") + f"C {x0 + l0 * math.cos(a):.1f} {y0 + l0 * math.sin(a):.1f} "
            f"{x3 - l3 * math.cos(b):.1f} {y3 - l3 * math.sin(b):.1f} {x3:.1f} {y3:.1f}")


def tsu_line(x0, y0, x1, y1):
    """SVG path data of つ's centre-line in the box x0..x1 by y0..y1 (Hiragino Maru's つ, normalised): from the
    left end rising to the top, round the right side, back along the bottom to the left."""
    P = lambda u, v: f"{x0 + u * (x1 - x0):.1f} {y0 + v * (y1 - y0):.1f}"  # noqa: E731
    return (f"M {P(0, 0.87)} C {P(0.25, 0.95)} {P(0.415, 1)} {P(0.675, 1)} "
            f"C {P(0.87, 1)} {P(1, 0.815)} {P(1, 0.538)} C {P(1, 0.28)} {P(0.8, 0)} {P(0.56, 0)} L {P(0.294, 0)}")


def tsu(k):
    """つ one stroke: rising from the left to the top, round the right side, back along the bottom (ink 0.08..0.91 by 0.03..0.69 em)."""
    E, i = em(k), k.stem / 2
    return centred(k, k.stroke(tsu_line(0.076 * E + i, 0.028 * E + i, 0.907 * E - i, 0.688 * E - i)))


def small_tsu(k):
    """っ the small つ: four fifths of its size, on the baseline (ink 0.16..0.83 by -0.005..0.53 em)."""
    E, i = em(k), k.stem / 2
    return centred(k, k.stroke(tsu_line(0.159 * E + i, -0.005 * E + i, 0.826 * E - i, 0.533 * E - i)))


def dzu(k):
    """づ つ a little smaller, as Hiragino draws it, and the dakuten: two short parallel ticks falling to the right at the
    upper right (pen 0.75 stem), moved up and to the right until 0.06 em of white is left between them and the つ."""
    E, w = em(k), k.stem
    i, wd = w / 2, 0.75 * w
    body = k.stroke(tsu_line(0.060 * E + i, 0.012 * E + i, 0.891 * E - i, 0.672 * E - i))
    dx, dy = 0.605, -0.796                                     # along a tick; side by side along (-dy, dx)
    L = max(0.06 * E, 0.205 * E - wd)                          # centre-line: ink 0.205 em long
    pitch = max(0.126 * E, wd + 0.06 * E)                      # 0.06 em of white between the ticks
    x, y = 0.8075 * E, 0.731 * E                               # first tick's middle (Maru)

    def ticks(x, y):
        return [f"M {cx - dx * L / 2:.1f} {cy - dy * L / 2:.1f} L {cx + dx * L / 2:.1f} {cy + dy * L / 2:.1f}"
                for cx, cy in ((x, y), (x - dy * pitch + dx * 0.027 * E, y + dx * pitch + dy * 0.027 * E))]
    while not is_empty(intersect(body, k.stroke(*ticks(x, y), w=wd + 2 * 0.06 * E))):
        x, y = x + 3, y + 4
    return centred(k, union(body, k.stroke(*ticks(x, y), w=wd)))


def katakana_tsu(k):
    """ツ two short ticks falling to the right at the upper left, the second higher, and a long stroke from the upper
    right sweeping down to the lower left (a longer ノ); pen dense(k), as glyphs with strokes side by side."""
    E, w = em(k), dense(k)
    i = w / 2
    t1 = sweep(0.107 * E + i, 0.718 * E - i, -60, 0.1 * E, 0.299 * E - i, 0.375 * E + i, -75, 0.1 * E)
    t2 = sweep(0.371 * E + i, 0.768 * E - i, -60, 0.1 * E, 0.557 * E - i, 0.433 * E + i, -75, 0.1 * E)
    sw = sweep(0.893 * E - i, 0.743 * E - i, -100, 0.40 * E, 0.260 * E + i, -0.026 * E + i, -158, 0.30 * E)
    return Shape(k.stroke(t1, t2, sw, w=w))


def small_wa(k):
    """ヮ the small ワ: a short upright at the left, a bar along the top, the right side falling and curving away to the
    lower left (ink 0.2..0.81 by -0.04..0.58 em)."""
    E, i = em(k), k.stem / 2
    xl, xr, yt = 0.199 * E + i, 0.807 * E - i, 0.584 * E - i
    right = sweep(xr, yt, -90, 0.30 * E, 0.40 * E, -0.042 * E + i, -155, 0.22 * E, move=False)
    return Shape(k.stroke(f"M {xl:.1f} {0.29 * E + i:.1f} L {xl:.1f} {yt:.1f} L {xr:.1f} {yt:.1f} " + right))


def iteration(k):
    """ヽ one short stroke falling to the right, steeper towards its end (ink about 0.29..0.70 by 0.135..0.638 em)."""
    E, i = em(k), k.stem / 2
    return Shape(k.stroke(sweep(0.33 * E, 0.638 * E - i, -42, 0.15 * E, 0.665 * E, 0.135 * E + i, -57, 0.15 * E)))


def zero(k):
    """〇 a round ring the size of Hiragino's: 0.878 em across, centred 0.38 em up (ink -0.059..0.819 em)."""
    E = em(k)
    return Shape(ring(k, 0.5 * E, 0.38 * E, 0.439 * E, 0.439 * E, k.stem))


def san(k):
    """彡 three strokes falling from the upper right to the lower left, each steeper at its top, the lowest the longest
    (ink 0.12..0.88 by -0.06..0.82 em); pen dense(k)."""
    E, w = em(k), dense(k)
    i = w / 2
    strokes = [sweep(xr * E - i, yr * E - i, a0, 0.25 * E, xl * E + i, yl * E + i, a3, 0.25 * E)
               for xl, yl, xr, yr, a0, a3 in ((0.150, 0.527, 0.753, 0.824, -153, -160), (0.159, 0.252, 0.800, 0.582, -153, -160),
                                              (0.120, -0.059, 0.882, 0.339, -147, -159))]
    return Shape(k.stroke(*strokes, w=w))


def eki(k):
    """益 丷 over a bar; 八 from under the bar through the top corners of 皿 (a box cut in three, on a longer base),
    flaring out past them, so bar, 八 and 皿 are one piece round a trapezoid of white. Pen dense(k). Heights from the
    base up: what the pen leaves of 0.905 em is shared out as Hiragino Maru shares it (cells and trapezoid 0.45 each,
    0.1 under the ticks), each share kept at a least size in em, so nothing welds at heavy weights (ink from -0.06 em)."""
    E, w = em(k), dense(k)
    i = w / 2
    v = 0.085 * E                                              # ticks' rise
    room = 0.905 * E - 4 * w - v
    c, t, g = max(0.14 * E, 0.45 * room), max(0.13 * E, 0.45 * room), max(0.045 * E, 0.1 * room)  # cells, trapezoid, under the ticks
    yb = -0.06 * E + i                                         # base
    yt = yb + w + c                                            # box top
    ybar = yt + w + t
    ytk = ybar + w + g                                         # ticks' lower ends
    xl, xr = 0.19 * E, 0.81 * E                                # box sides: 0.207 em between the uprights
    middle = [f"M {0.024 * E + i:.1f} {yb:.1f} L {0.976 * E - i:.1f} {yb:.1f}",
              f"M {0.05 * E + i:.1f} {ybar:.1f} L {0.95 * E - i:.1f} {ybar:.1f}",
              f"M {xl:.1f} {yb:.1f} L {xl:.1f} {yt:.1f} L {xr:.1f} {yt:.1f} L {xr:.1f} {yb:.1f}"]
    middle += [f"M {xl + f * (xr - xl):.1f} {yt:.1f} L {xl + f * (xr - xl):.1f} {yb:.1f}" for f in (1 / 3, 2 / 3)]
    side = [sweep(0.42 * E, ybar, -116, 0.12 * E, xl, yt, -142, 0.1 * E) + " "     # 八's left stroke, through the corner
            + sweep(xl, yt, -142, 0.05 * E, 0.05 * E + i, yt - 0.045 * E, -158, 0.04 * E, move=False),
            f"M {0.287 * E:.1f} {ytk + v:.1f} L {0.354 * E:.1f} {ytk:.1f}"]          # 丷's left tick
    return Shape(union(k.stroke(*middle, *side, w=w), k.stroke(*side, w=w, move=lambda x, y: (E - x, y))))


def vertical_paren(k):
    """︵ the font's ( turned a quarter clockwise: an arch opening downwards, as wide as the ( is tall and as tall as it
    is wide, low in the em (its middle at 0.07 em) where Hiragino puts the vertical form. Drawn with the pen along
    that box, not the ( itself turned: its heavier foot and flared top made a lopsided arch (one end heavy, one knobbed)."""
    w = k.stem
    x0, y0, x1, y1 = bounds(k.part("parenleft"))
    c, s = (y1 - y0 - w) / 2, x1 - x0 - w                     # half chord, rise (centre-line)
    R = (c * c + s * s) / (2 * s)
    a = math.degrees(math.asin(c / R))
    return Shape(put(k.stroke(arc(0, s - R, R, R, 90 - a, 90 + a), w=w), cy=0.07 * em(k)))


def fullwidth_paren(k):
    """） the font's own ). Proportional: the ) with its own advance and sidebearings, so (╯°□°）╯ sets as (╯°□°)╯ (an
    em-wide advance would leave a gap before ╯). Mono: two cells, the ) centred in them by its ink box, as every glyph
    of the mono families is centred in its cells (owner, 2026-12-04; Japanese fonts set it at the left of the em)."""
    if k.mono:
        return centred(k, k.part("parenright"))
    return Shape(k.part("parenright"), base="parenright")


def wavy_line(k):
    """﹏ three waves at the height of the font's low line, across the em (mono: across the two cells, as far in as
    the low line comes in its cell); pen 0.8 dense(k); the waves no taller than the pen can turn round without a cusp."""
    E, w = em(k), 0.8 * dense(k)
    lo = bounds(k.part("underscore"))
    cy = (lo[1] + lo[3]) / 2
    L = ((2 * k.cell - 2 * max(lo[0], 30)) if k.mono else E) - w   # centre-line length
    n = 3
    P = L / n
    A = min(0.06 * E, P * P / (4 * math.pi ** 2 * 0.6 * w))     # a crest's radius P^2 / (4 pi^2 A) >= 0.6 pen
    pts = [(x, cy - A * math.sin(2 * math.pi * x / P)) for x in (j * P / 8 for j in range(8 * n + 1))]
    return Shape(k.stroke(k.spline(*pts), w=w))


def half_no(k):
    """ﾉ the halfwidth ノ: as tall as ノ, about half as wide, so steeper (ink about 0.03..0.43 by 0..0.763 em)."""
    E, i = em(k), k.stem / 2
    return centred(k, k.stroke(sweep(0.388 * E, 0.763 * E - i, -98, 0.38 * E, 0.07 * E, i - 0.003 * E, -133, 0.2 * E)), wide=False)


RECIPES = {
    0x3002: full_stop,
    0x3007: zero,
    0x3063: small_tsu,
    0x3064: tsu,
    0x3065: dzu,
    0x309C: handakuten,
    0x30C4: katakana_tsu,
    0x30CE: no,
    0x30EE: small_wa,
    0x30FB: middle_dot,
    0x30FD: iteration,
    0x3147: ieung,
    0x314D: phieuph,
    0x5F61: san,
    0x76CA: eki,
    0xA1AD: hlu,
    0xA242: mgu,
    0xA27A: hox,
    0xA411: qur,
    0xA4A1: ga,
    0xFE35: vertical_paren,
    0xFE4F: wavy_line,
    0xFF09: fullwidth_paren,
    0xFF61: full_stop,
    0xFF89: half_no,
    0xFF9F: handakuten,
}
