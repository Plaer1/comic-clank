"""pipeline/drawn recipes: kana, CJK punctuation, Hangul letters, Yi (all East Asian wide: two cells in mono). OWNER: worker KB (.clanker/futures/coverage.md).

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

from .kit import Shape, union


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
    return Shape(k.stroke(f"M {x0:.1f} {y0:.1f} C {c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {x3:.1f} {y3:.1f}"))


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


RECIPES = {
    0x3002: full_stop,
    0x309C: handakuten,
    0x30CE: no,
    0x30FB: middle_dot,
    0x3147: ieung,
    0x314D: phieuph,
    0xA1AD: hlu,
    0xA242: mgu,
    0xA27A: hox,
    0xA411: qur,
    0xA4A1: ga,
}
