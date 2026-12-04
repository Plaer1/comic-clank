"""pipeline/drawn recipes: Devanagari, Bengali, Gurmukhi, Tamil, Telugu, Kannada, Sinhala, Thai, Lao.
OWNERS: worker KD (.clanker/futures/coverage.md), worker WD (.clanker/futures/kaomoji.md).

  U+0942  ू  DEVANAGARI VOWEL SIGN UU
  U+0943  ृ  DEVANAGARI VOWEL SIGN VOCALIC R
  U+09E2  ৢ  BENGALI VOWEL SIGN VOCALIC L
  U+09E3  ৣ  BENGALI VOWEL SIGN VOCALIC LL
  U+0A42  ੂ  GURMUKHI VOWEL SIGN UU
  U+0B87 இ  TAMIL LETTER I
  U+0C20 ఠ  TELUGU LETTER TTHA
  U+0C40  ీ  TELUGU VOWEL SIGN II
  U+0CC3  ೃ  KANNADA VOWEL SIGN VOCALIC R
  U+0EB6  ຶ  LAO VOWEL SIGN Y
  U+0EBB  ົ  LAO VOWEL SIGN MAI KON
  U+0CA0  ಠ  KANNADA LETTER TTHA          (worker WD)
  U+0CA5  ಥ  KANNADA LETTER THA           (worker WD)
  U+0D9E  ඞ  SINHALA LETTER KANTAJA NAASIKYAYA (worker WD)
  U+0E07  ง  THAI CHARACTER NGO NGU       (worker WD)

Each shape is a centre line traced by eye from the macOS reference (Sangam MN, Kohinoor Telugu)
and drawn with this font's round pen: marks with the accents' pen (k.t), letters with the stem.
A shape with whites that a heavy pen would fill has two masters, one for the lightest pen of the
families and one for the heaviest, mixed by the pen's width, so every family keeps the same
pieces from Light to Bold. The base letters are not in the font: marks are sized for a Latin
base. Marks below stay inside the 330 units under k.BELOW (ink above -400).
"""
import math

from ..geom import Path
from .eastasia import dense
from .kit import Shape, bounds, intersect, rect, scale, union

MARK = (45.0, 144.0)     # the accents' pen: lightest (Dyslexic Light) and heaviest (Slab) of the families
LETTER = (54.0, 180.0)   # the stems, the same
BELOW = 326              # ink height of a mark below: k.BELOW (-70) down to -396


def _f(w, span):
    lo, hi = span
    return min(1.0, max(0.0, (w - lo) / (hi - lo)))


def _mix(a, b, f, sx=1.0, sy=1.0, dx=0.0, dy=0.0):
    return [((xa + (xb - xa) * f) * sx + dx, (ya + (yb - ya) * f) * sy + dy) for (xa, ya), (xb, yb) in zip(a, b)]


def _fit(p, budget):
    """p drawn smaller, pen and all, if its ink is taller than budget."""
    _, y0, _, y1 = bounds(p)
    return scale(p, budget / (y1 - y0)) if y1 - y0 > budget else p


def _dust(p):
    """p without the speck contours (|area| < 30, as pipeline/dust.py drops at compile) a pen
    stroke can leave at a tight turn."""
    out = Path()
    for c in p.contours:
        q = Path()
        c.draw(q.getPen())
        if abs(q.area) >= 30:
            c.draw(out.getPen())
    return out


def _cell(k, build, margin=12):
    """build(sx) -> path, sx a horizontal factor. Proportional: build(1). Mono: the widest sx <= 1
    whose glyph, spaced as the kit spaces it, keeps `margin` units clear each side of the cell
    (italics are judged before the slant, as mono.py judges the font's own)."""
    sx = 1.0
    p = build(sx)
    while k.mono and sx > 0.5:
        _, q = k.space(p, False)
        x0, _, x1, _ = bounds(q)
        if x0 >= margin and x1 <= k.cell - margin:
            break
        sx *= 0.97
        p = build(sx)
    return p


def _short(a, b, by):
    """a moved toward b by `by` units: a stroke that ends inside another one ends short of its
    centre line, so its round cap crosses the other's near edge instead of touching both."""
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    return (a[0] + (b[0] - a[0]) * by / d, a[1] + (b[1] - a[1]) * by / d)


# -- Devanagari (Devanagari Sangam MN) ---------------------------------------------------------
# ू: from the stem's foot an arch; its left side curls under into a hook, its right side runs
# down to the right as a long tail.
UU_L = [(48, -169), (0, -202), (-66, -187), (-118, -125), (-107, -43), (-57, -7), (0, 0), (77, -28),
        (134, -84), (180, -156), (210, -222)]
UU_H = [(10, -150), (-10, -172), (-95, -162), (-160, -112), (-150, -40), (-82, -6), (0, 0), (100, -26),
        (176, -74), (236, -128), (276, -178)]


def dev_uu(k):
    w = k.t
    return _fit(k.stroke(k.spline(*_mix(UU_L, UU_H, _f(w, MARK))), w=w), BELOW)


# ृ: a c hung from a short flat top arm.
VR_L = [(0, 0), (-80, 0), (-142, -30), (-166, -110), (-135, -202), (-55, -240), (26, -214)]
VR_H = [(-15, 0), (-80, 0), (-155, -24), (-188, -98), (-152, -168), (-66, -180), (60, -176)]   # lower end flat: the opening stays open


def dev_vocalic_r(k):
    w = k.t
    return _fit(k.stroke(k.spline(*_mix(VR_L, VR_H, _f(w, MARK))), w=w), BELOW)


# -- Bengali (Bangla Sangam MN; heavy pens as Kohinoor Bangla) ---------------------------------
# ৢ: a small ঌ. Main stroke: a hook at the top curling down, a diagonal to the right, the right
# side bowed out, then back left at the bottom as a tail. Arch: from a blob at the left up and
# over, down into the tail. Bangla Sangam MN sets the diagonal over the arch; in the 330 units
# under a Latin letter three strokes of a pen past about 70 units do not stack, so the heavy
# master stands the arch beside the main stroke, as Kohinoor Bangla does.
def _vl_side(w):
    """The arch beside the main stroke (Kohinoor Bangla): (main, arch), tail at y = 0."""
    g = 22 + 0.25 * w                     # white between two strokes
    H = BELOW - w - 8                     # centre-line height
    xr = 40 + 0.15 * w + w                # arch: left leg to right leg
    xm = xr + w + g                       # the main stroke's upright
    yt = min(max(0.62 * H, w + 38), 0.95 * H)   # arch top: its white over the tail stays open
    yb = 0.32 * yt                        # blob
    arch = [(0, yb), (-0.07 * xr, yb + 0.5 * (yt - yb)), (0.14 * xr, 0.9 * yt), (0.5 * xr, yt), (0.87 * xr, 0.86 * yt),
            (xr, 0.45 * yt), (1.03 * xr, 0.1 * yt)]
    main = [(xm + 0.36 * xr, 0.97 * H), (xm + 0.12 * xr, H), (xm - 0.04 * xr, 0.86 * H), (xm + 0.05 * xr, 0.68 * H),
            (xm + 0.34 * xr, 0.47 * H), (xm + 0.46 * xr, 0.22 * H), (xm + 0.3 * xr, 0.03 * H), (xm - 0.2 * xr, -0.02 * H),
            (0.78 * xr, 0)]
    return main, arch


# The light pen keeps Bangla Sangam MN's own arrangement, the main stroke's diagonal over the arch
# (tail at y = 0); the heavy pen's master is the side-by-side one.
VL_MAIN_L = [(52, 278), (30, 248), (40, 218), (100, 188), (165, 153), (200, 103), (190, 53), (145, 18), (85, 0)]
VL_ARCH_L = [(0, 88), (-8, 114), (20, 143), (60, 140), (88, 108), (100, 63), (112, 22)]


def _vl(k, w, dx=0.0, arch_h=None):
    """-> (path, main stroke points): ৢ moved dx to the right; arch_h: the heavy master's arch."""
    main_h, side_arch = _vl_side(MARK[1])
    f = _f(w, MARK)
    main = _mix(VL_MAIN_L, main_h, f, dx=dx)
    arch = _mix(VL_ARCH_L, arch_h or side_arch, f, dx=dx)
    arch[-1] = _short(arch[-1], arch[-2], 0.22 * w)   # ends inside the tail
    p = union(k.stroke(k.spline(*main), w=w), k.stroke(k.spline(*arch), w=w))
    return _dust(union(p, k.dot(arch[0][0], arch[0][1], w + 16))), main


def ben_vocalic_l(k):
    p, _ = _vl(k, k.t)
    return _fit(p, BELOW)


def ben_vocalic_ll(k):
    """ৣ: two of ৢ, the second one's blob on the first one's bow (Bangla Sangam MN). For a heavy
    pen the second arch lies along the first main stroke, so only its main stroke shows."""
    w = k.t
    p, _ = _vl(k, w)
    main_h, _ = _vl_side(MARK[1])
    g = 22 + 0.25 * MARK[1]
    dx_h = main_h[5][0] - main_h[3][0] + MARK[1] + g
    dx = 195 + (dx_h - 195) * _f(w, MARK)
    # the heavy master's second arch: along the first main stroke's bow, ending in the second tail
    arch_h = [(main_h[i][0] - dx_h, main_h[i][1]) for i in (4, 4, 5, 5, 6, 6, 7)]
    q, _ = _vl(k, w, dx, arch_h=arch_h)
    return _fit(_dust(union(p, q)), BELOW)


# -- Gurmukhi (Gurmukhi Sangam MN) --------------------------------------------------------------
def gur_uu(k):
    """ੂ: two shallow smiles, one under the other."""
    w = k.t
    f = _f(w, MARK)
    half = 150 + 40 * f
    sag = 34 - 16 * f
    gap = min(0.85 * w, BELOW - 2 * w - sag - 4)      # white between the two
    arc = lambda y: k.spline((-half, y + sag), (-0.5 * half, y + 0.25 * sag), (0, y), (0.5 * half, y + 0.25 * sag), (half, y + sag))
    return union(k.stroke(arc(0), w=w), k.stroke(arc(-(w + gap)), w=w))


# -- Telugu (Kohinoor Telugu) -------------------------------------------------------------------
# ీ: from the left a stroke sweeps under, up the right side, curls over and round a closed loop,
# then rises out of the loop as a hook bent over to the right. Centre line about the loop's middle.
II_REF = [(-210, -168), (-120, -205), (-30, -218), (70, -190), (140, -110), (150, -30), (110, 55), (40, 100),
          (-50, 95), (-118, 40), (-115, -45), (-50, -95), (30, -85), (82, -20), (92, 55), (55, 120), (25, 185),
          (60, 245), (130, 260), (200, 218)]
II_L = [(0.55 * x, 0.55 * y) for x, y in II_REF]
II_H = [(0.88 * x, 0.88 * y - (60 if i < 5 else 0)) for i, (x, y) in enumerate(II_REF)]


def tel_ii(k):
    w = k.t
    return k.stroke(k.spline(*_mix(II_L, II_H, _f(w, MARK))), w=w)


def tel_ttha(k):
    """ఠ: a round body with a dot in it, a check mark standing on its top."""
    w = k.stem
    hy = 0.5 * (k.xh + 20) - 0.5 * w                 # body: centre-line radii
    cy = 0.5 * (k.xh + 20) - 8
    top = cy + hy

    def build(sx):
        hx = (0.93 * hy + 0.4 * max(0.0, w - 75)) * sx
        body = k.stroke(k.ellipse(0, cy, hx, hy), w=w)
        d = min(k.dot_d, 2 * (hx - w / 2) - 60, 2 * (hy - w / 2) - 60)
        arms = f"M {-0.72 * hx:.1f} {top + 0.5 * hy:.1f} L 0 {top + 0.06 * w:.1f} L {1.05 * hx:.1f} {top + 0.98 * hy:.1f}"
        return union(union(body, k.stroke(arms, w=w)), k.dot(0, cy, d))
    return _cell(k, build)


# -- Kannada (Kannada Sangam MN) ----------------------------------------------------------------
# ೃ: a stroke falls from the upper left, bows out to the right and below the baseline, and turns
# back into a loop that closes on itself.
KR_L = [(-22, 277), (60, 197), (120, 107), (150, 17), (157, -83), (135, -183), (80, -253), (0, -273), (-80, -243),
        (-140, -183), (-145, -113), (-120, -53), (-60, -28), (-10, -53), (10, -103), (-20, -158), (-80, -183), (-112, -185)]
KR_H = [(-30, 300), (70, 225), (170, 130), (235, 20), (250, -90), (230, -200), (165, -268), (40, -298), (-80, -280),
        (-170, -220), (-185, -140), (-150, -70), (-70, -45), (10, -75), (40, -140), (10, -200), (-70, -230), (-140, -228)]


def kan_vocalic_r(k):
    w = k.stem
    pts = _mix(KR_L, KR_H, _f(w, LETTER))
    return _cell(k, lambda sx: k.stroke(k.spline(*[(x * sx, y) for x, y in pts]), w=w))


# -- Tamil (Tamil Sangam MN) --------------------------------------------------------------------
# இ in one stroke: a small loop in the middle, out round its right side and down to the left,
# across, the left bowl, a bar to the right over both bowls, the right bowl, back up across, up
# the left side, over the top and down the right as a stem to the baseline. Centre line in Tamil
# Sangam MN's units (drawn at 0.85); TI_H is the same stroke for a heavy pen, its whites opened
# up (the loop higher, the triangle under the bar taller, the stem further out).
TI_L = [(470, 525), (500, 450), (470, 372), (410, 347), (345, 372), (321, 445), (350, 520), (410, 548), (480, 552),
        (560, 530), (612, 470), (622, 395), (605, 310), (565, 235), (510, 160), (440, 95), (370, 45), (290, -15),
        (180, -68), (90, -45), (57, 45), (105, 140), (200, 195), (300, 210), (400, 210), (500, 205), (590, 185),
        (660, 140), (692, 50), (660, -30), (560, -68), (460, -20), (370, 45), (280, 135), (215, 215), (170, 310),
        (147, 435), (170, 560), (240, 665), (360, 740), (500, 757), (630, 735), (735, 660), (795, 560), (816, 430),
        (816, 0)]
TI_H = [(470, 587), (500, 512), (470, 434), (410, 409), (345, 434), (321, 507), (350, 582), (410, 610), (485, 614),
        (585, 594), (645, 535), (662, 457), (648, 367), (608, 283), (530, 180), (445, 105), (370, 45), (290, -15),
        (180, -68), (88, -45), (52, 50), (95, 165), (190, 235), (300, 250), (400, 250), (500, 245), (595, 225),
        (670, 170), (702, 55), (665, -30), (560, -68), (460, -20), (370, 45), (275, 147), (200, 258), (160, 345),
        (140, 465), (165, 595), (240, 698), (360, 770), (500, 787), (645, 767), (770, 700), (838, 598), (856, 455),
        (856, 0)]


# In a 600 cell the same stroke takes these x (font units): the loop's outer turn laid on the
# loop (one thick right side, as Tamil MN Bold draws it), the bowls and the stem drawn in.
TI_MONO_X = [264, 285, 264, 222, 176, 160, 180, 222, 271, 310, 330, 335, 325, 300, 255, 212, 180, 140, 85, 45, 25,
             50, 100, 150, 205, 255, 290, 322, 337, 318, 265, 215, 180, 135, 98, 65, 35, 48, 100, 190, 290, 372, 428,
             458, 470, 470]


def tam_i(k):
    # a heavy pen keeps the whites only so far: the stroke grows slower than the stem past 88
    # (as this font's own @ does), more so in a 600 cell
    w = min(k.stem, 72 + 0.25 * (k.stem - 72) if k.mono else 88 + 0.3 * max(0.0, k.stem - 88))
    pts = _mix(TI_L, TI_H, _f(w, (54.0, 116.0)))
    sy = 0.85
    if k.mono:
        pts = [(1.07 * x / sy, y) for x, (_, y) in zip(TI_MONO_X, pts)]
    return _cell(k, lambda sx: k.stroke(k.spline(*[(x * sy * sx, (y + 68) * sy - 45 + w / 2) for x, y in pts]), w=w))


# -- Lao (Lao Sangam MN) ------------------------------------------------------------------------
def _mdot(k):
    x0, y0, x1, y1 = bounds(k.part("uni0307"))
    return min(x1 - x0, y1 - y0)


def lao_y(k):
    """ຶ: a wide oval open at the bottom, a dot between its ends."""
    w = k.t
    d = min(_mdot(k), 1.2 * w + 20)
    g = 22 + 0.15 * w                         # white around the dot
    xe = d / 2 + w / 2 + g                    # the ends' centre lines, either side of the dot
    rx = max(170 + 0.5 * w, xe / math.sin(math.radians(56)))
    ry = max(0.46 * rx, (w / 2 + d / 2 + g) / 1.45)
    yd = -0.45 * ry                           # the dot's middle
    de = math.asin(xe / rx)
    a0, a1 = -math.pi / 2 + de, 1.5 * math.pi - de
    arc = [(rx * math.cos(a), ry * math.sin(a)) for a in (a0 + (a1 - a0) * i / 12 for i in range(13))]
    drop = lambda x, y: (x + math.copysign(0.03 * rx, x), y - 0.12 * ry)  # the ends run on down a little
    ring = k.stroke(k.spline(drop(*arc[0]), *arc, drop(*arc[-1])), w=w)
    return union(ring, k.dot(0, yd, d))


# ົ: a closed loop at the left, out of its top an arch over to the right and down.
MK_ARCH = [(5, 103), (105, 123), (205, 98), (275, 38), (310, -72)]   # Lao Sangam MN, about the loop's middle (loop 61)


def lao_mai_kon(k):
    w = k.t
    r = 0.5 * w + 28                          # loop (centre line): its white stays open
    sa = (r + 40) / 101 * 1.05                # the arch grows with the loop
    a = math.radians(135)
    start = (r * math.cos(a), r * math.sin(a))
    loop = k.stroke(k.ellipse(0, 0, r, r), w=w)
    arch = k.stroke(k.spline(start, *[(x * sa, y * sa + (r - 61 * sa)) for x, y in MK_ARCH]), w=w)
    return union(loop, arch)


# -- Kannada ಠ ಥ (Kannada Sangam MN, Kannada MN; worker WD) --------------------------------------
# Both hang from the talakattu: a flat bar that is the body's top, running on at the right into a hook that rises
# and turns back over the bar. HOOK: Kannada Sangam MN's centre line from the bar's end, in units of the hook's rise.
HOOK = [(0, 0), (0.219, 0.005), (0.423, 0.092), (0.587, 0.245), (0.663, 0.449), (0.658, 0.617), (0.612, 0.729),
        (0.5, 0.908), (0.439, 1.0)]


def _kan_frame(k, w):
    """(bar, body bottom, hook rise), centre lines: the bar's top where ఠ's body ends (x-height + 12), the body's ink
    down to -8 as ఠ's; the hook rises 0.83 of the body's half-height (Sangam MN), and at least 1.3 pens, so the white
    between its end and the bar stays open at heavy weights."""
    yb, y0 = k.xh + 12 - w / 2, -8 + w / 2
    return yb, y0, max(0.415 * (yb - y0), 1.3 * w)


def _talakattu(k, x0, x1, yb, h, w, sx=1.0):
    """The bar from x0 to x1 at height yb, then the hook (its width times sx)."""
    pts = [(x0, yb), ((x0 + x1) / 2, yb)] + [(x1 + h * dx * sx, yb + h * dy) for dx, dy in HOOK]
    return k.stroke(k.spline(*pts), w=w)


def kan_ttha(k):
    """ಠ ఠ's ring and dot, its top the talakattu's bar; 1.05 times as wide as high on the centre line (Sangam MN)."""
    w = k.stem
    yb, y0, h = _kan_frame(k, w)
    ry, cy = (yb - y0) / 2, (yb + y0) / 2

    def build(sx):
        rx = (1.05 * ry + 0.4 * max(0.0, w - 75)) * sx
        body = k.stroke(k.ellipse(0, cy, rx, ry), w=w)
        d = min(k.dot_d, 2 * (rx - w / 2) - 60, 2 * (ry - w / 2) - 60)
        return union(union(body, _talakattu(k, -rx, 0.705 * rx, yb, h, w, sx)), k.dot(0, cy, d))
    return _cell(k, build)


# ಥ's body: a ring pinched up at the bottom into a cusp between two lobes. Kannada Sangam MN's centre line, from the
# cusp round the left lobe and up to the top middle (u: of the half-width, v: of the height); the right is its mirror.
THA_L = [(0, 0.216), (-0.076, 0.162), (-0.171, 0.088), (-0.297, 0.024), (-0.488, 0), (-0.692, 0.035), (-0.866, 0.13),
         (-0.976, 0.278), (-1, 0.428), (-0.96, 0.584), (-0.85, 0.738), (-0.692, 0.865), (-0.486, 0.949), (-0.265, 0.99),
         (0, 1)]


def _drop(k, x, tip, d):
    """A drop hanging with its point up at `tip`: a dot d across, drawn out to 1.57 d long (Sangam MN), the point
    rounded off at 0.12 d."""
    R, rt = d / 2, 0.12 * d
    yb, yt = tip - 1.57 * d + R, tip - rt
    c = (R - rt) / (yt - yb)
    s = math.sqrt(1 - c * c)
    hull = (f"M {x - R * s:.1f} {yb + R * c:.1f} L {x - rt * s:.1f} {yt + rt * c:.1f} "
            f"L {x + rt * s:.1f} {yt + rt * c:.1f} L {x + R * s:.1f} {yb + R * c:.1f} Z")
    return union(union(k.dot(x, yb, d), k.dot(x, yt, 2 * rt)), k.fill(hull))


def kan_tha(k):
    """ಥ the body pinched up into a cusp between two lobes, a dot over the cusp, a drop under it (Kannada Sangam MN,
    Kannada MN), the talakattu over it; the body 1.34 times as wide as high (centre line, Sangam MN). The dot sits as
    high as ಠ's unless the cusp needs the room. A heavy pen lowers the cusp (keeping it 0.3 pen over the lobes) and
    lets the dot fill more of the counter, as Kannada Sangam MN Bold and Noto Sans Kannada Black do; the drop is 0.87
    of the font's dot (Sangam MN), however small the dot has to be, and no more than 0.2 of the x-height across (a
    little more for a heavy pen), so Dyslexic's large dots do not make a long tear."""
    w = k.stem
    yb, y0, h = _kan_frame(k, w)
    H = yb - y0
    vc = max(0.216 * H - 0.35 * max(0.0, w - 80), 0.3 * w) / H        # the cusp's height, of the body's
    g = 30 - 0.05 * min(100.0, max(0.0, w - 80))                    # white round the dot: 30, 25 at the heaviest pen
    cusp_top, counter_top = y0 + vc * H + w / 2, yb - w / 2
    d = min(k.dot_d, counter_top - cusp_top - 2 * g)
    yd = max((yb + y0) / 2, cusp_top + g + d / 2)

    def build(sx):
        a = (0.668 * H + 0.4 * max(0.0, w - 75)) * sx
        half = [(u * a, y0 + (v * vc / 0.216 if i < 5 else v) * H) for i, (u, v) in enumerate(THA_L)]   # cusp to lobe
        # one closed stroke, the cusp a corner: an open one ending where it starts, or two halves joined, came out
        # with the counter filled at some weights (Slab Regular, Slab Italic)
        right = k.spline(*[(-x, y) for x, y in reversed(half)])
        body = k.stroke(k.spline(*half) + " " + right[right.index("C"):] + " Z", w=w)
        notch = bounds(intersect(body, rect(-1, -400, 1, y0 + vc * H)))[1]
        p = union(body, _talakattu(k, -a, 0.711 * a, yb, h, w, sx))
        dd = min(0.87 * k.dot_d, 0.2 * k.xh + 0.25 * max(0.0, w - 75))   # Sangam MN: 0.2 of the x-height across
        return union(union(p, k.dot(0, yd, d)), _drop(k, 0, notch - (0.5 * w + 10), dd))
    return _cell(k, build)


# -- Thai ง (Thonburi, Ayuthaya; worker WD) ------------------------------------------------------
def thai_ngo(k):
    """ง a closed loop at the top right whose right side runs down as the stem to the baseline; from the stem's foot
    an arm rises to the left, bowed a little up (Thonburi). As tall as the o, 0.72 of the x-height wide (Thonburi
    0.69, Ayuthaya 0.75), the arm's end 0.59 of the x-height up. Pen dense(k), the loop ᕗ's way: it grows with the
    pen so its white stays open (0.07 of the x-height round at the lightest pen, 0.045 at the heaviest, as Thonburi
    Bold's shrinks). The arm stays 0.25 pen + 10 clear of the loop: a heavy pen flattens it, its end coming down to
    0.45 of the x-height at most, then the letter widens; all of it grows smoothly with the pen."""
    w, xh = dense(k), k.xh
    top = bounds(k.part("o"))[3]
    f = _f(w, (54.0, 128.0))                                       # dense(k): Sans Light to Dyslexic Bold
    R = max(0.19 * xh, w + (0.07 - 0.025 * f) * xh)                # the loop, ink radius
    r = R - w / 2
    A, D = top - R - w / 2, R + w / 2 + 0.25 * w + 10              # the loop's middle over the foot; its clearance
    W, ye = 0.72 * xh, 0.59 * xh
    L = math.hypot(W - w, ye - w / 2)
    a = math.acos(min(1.0, (D + 0.03 * L) / math.hypot(A, r))) - math.atan2(r, A)   # the steepest arm that stays clear
    ye = min(ye, w / 2 + (W - w) * math.tan(a))
    if ye < 0.45 * xh:
        ye = 0.45 * xh
        W = w + (ye - w / 2) / math.tan(a)
    xs = W - w / 2                                                 # the stem's centre line
    ly = top - R
    x0, y0, x1, y1 = xs, w / 2, w / 2, ye                          # the arm, from the foot to its end
    bow = (0.5 * (x0 + x1) + 0.03 * (y1 - y0), 0.5 * (y0 + y1) + 0.03 * (x0 - x1))   # Thonburi: 0.03 of the chord up
    stem = f"M {xs:.1f} {ly:.1f} L {xs:.1f} {w / 2:.1f}"
    # stroked one by one and joined: in one k.stroke the union of the raw strokes cut the foot flat (Sans Regular
    # Italic: 91299 square units for 91829)
    loop, arm = k.stroke(k.ellipse(xs - r, ly, r, r), w=w), k.stroke(k.spline((x0, y0), bow, (x1, y1)), w=w)
    return union(union(loop, k.stroke(stem, w=w)), arm)


# -- Sinhala ඞ (Sinhala Sangam MN, Sinhala MN; worker WD) ----------------------------------------
# Two strokes that end together in the short stem between the lobes. The arc: from its free end at the upper left,
# over the top, down the right side, round the right lobe and up into the stem. The bowl: from the curl's top (the
# curl: a closed loop at the left) the upper bowl's top runs right, down the bowl's right side over the stem, back
# left as the waist bar, down the lower bowl's left side, round the left lobe and up into the stem. Sinhala Sangam
# MN's centre lines, x of the width of the centre lines, y of their height (both 0..1): NGA_ARC_TOP the arc's left
# half (y under the top, of the free end's), NGA_ARC the rest; NGA_UP the upper bowl (y from the waist bar, 0, to the
# bowl's top, 1); NGA_WAIST how far the waist falls under the bar to the left; NGA_LOW the lower bowl and left lobe.
NGA_ARC_TOP = [(0.0, 1.0), (0.079, 0.616), (0.196, 0.279), (0.313, 0.074), (0.438, 0.0)]
NGA_ARC = [(0.584, 0.988), (0.719, 0.939), (0.836, 0.857), (0.926, 0.736), (0.981, 0.608), (1.0, 0.483), (0.994, 0.375),
           (0.967, 0.254), (0.913, 0.141), (0.836, 0.062), (0.751, 0.015), (0.656, 0.0), (0.584, 0.009), (0.521, 0.043),
           (0.48, 0.096), (0.458, 0.141)]
NGA_UP = [(0.215, 1.01), (0.322, 0.96), (0.412, 0.825), (0.466, 0.598), (0.48, 0.359), (0.466, 0.147), (0.431, 0.028),
          (0.367, 0.0), (0.304, 0.0), (0.255, 0.0)]
NGA_WAIST = [(0.255, 0.0), (0.151, 0.021), (0.067, 0.067), (0.0, 0.14), (0.0, 0.193)]
NGA_LOW = [(0.0, 0.183), (0.04, 0.093), (0.108, 0.032), (0.198, 0.0), (0.25, 0.0), (0.331, 0.013), (0.399, 0.058),
           (0.44, 0.111), (0.457, 0.149)]
# (lightest pen, heaviest): the waist bar, the upper bowl's top, the stem's top (of the height); the upper bowl's
# right side (of the width). Sinhala Sangam MN Bold keeps its Regular's levels and thins its bars; a round pen cannot,
# so a heavy pen takes the waist bar down and the upper bowl's top with it.
NGA_LIGHT, NGA_HEAVY = (0.435, 0.686, 0.171, 0.48), (0.33, 0.62, 0.05, 0.55)


def _lerp(pts, x):
    """y of the polyline pts at x."""
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        if min(xa, xb) <= x <= max(xa, xb) and xa != xb:
            return ya + (yb - ya) * (x - xa) / (xb - xa)
    return pts[0][1] if x >= pts[0][0] else pts[-1][1]


def sin_nga(k):
    """ඞ (the Among Us letter) on the font's capitals: from the o's bottom to the O's top, 0.85 as wide as high
    (Sinhala Sangam MN reaches 4 % over its cap height, its upper bowl on its x-height; Sinhala MN 3 % over). The curl
    sits on the waist bar, as in Sinhala Sangam MN Bold (its Regular leaves a hairline), so no pen welds it at some
    weights only: the upper bowl's white is a closed counter. The curl fills the upper bowl's height, its hole at least
    0.2 pen + 5 high; the arc's free end rises where it would come nearer the curl than 0.25 pen + 10; the upper bowl
    widens where the curl needs room beside it. Pen: tam_i's, which grows slower than the stem past 88 (72 in a mono
    cell)."""
    w = min(k.stem, 72 + 0.25 * (k.stem - 72) if k.mono else 88 + 0.3 * max(0.0, k.stem - 88))
    yb, yt = bounds(k.part("o"))[1], bounds(k.part("O"))[3]
    B, S = yb + w / 2, yt - yb - w
    f = min(1.0, max(0.0, (w / S - 0.086) / (0.2 - 0.086)))
    yw, yu, ys, xu = (a + (b - a) * f for a, b in zip(NGA_LIGHT, NGA_HEAVY))
    v = yw / 0.435                                              # the lower bowl and the waist come down with the bar
    Y = lambda y: B + y * S  # noqa: E731

    def build(sx):
        Wc = (0.85 * (yt - yb) - w) * sx
        rx = (w + max(18.0, 0.2 * w)) / 2
        for _ in range(3):                                      # the curl's width and where it meets the waist
            wy = Y(yw - v * _lerp(NGA_WAIST, rx / Wc))
            ry = max(0.5 * (Y(yu) - wy - 0.6 * w), w / 2 + 0.1 * w + 2.5)
            rx = max(0.86 * ry, (w + max(18.0, 0.2 * w)) / 2)
        cy = wy + 0.6 * w + ry
        top_u = cy + ry                                         # the upper bowl's top: the curl's top
        reach = max(rx, ry) + w + 0.25 * w + 10                 # the arc's free end keeps this from the curl's middle
        ye = max(Y(0.81), cy + math.sqrt(max(0.0, reach ** 2 - rx ** 2)))
        X = max(xu * Wc, 2 * rx + 1.5 * w + max(25.0, 0.25 * w))  # the upper bowl's right side
        xm = min(X - 0.023 * Wc, 0.5 * Wc)                      # the stem
        stem = min(Y(ys), Y(yw) - 1.3 * w - 10)                 # the stem's top, clear of the waist bar
        shift = lambda x, x0: x + (xm - 0.457 * Wc) * max(0.0, min(1.0, (x0 - x) / (x0 - 0.457 * Wc)))  # noqa: E731
        T = B + S
        h = (stem - B) / S / 0.171                              # the lobes rise into the stem as far as it is high
        arc = ([(x * Wc, T - d * (T - ye)) for x, d in NGA_ARC_TOP]
               + [(shift(x * Wc, 0.656 * Wc), Y(h * y)) if x < 0.656 and y < 0.2 else (x * Wc, Y(y))
                  for x, y in NGA_ARC])
        up = [((x - 0.48) * Wc + X, Y(yw) + t * (top_u - Y(yw))) for x, t in NGA_UP]
        waist = [(x * Wc, Y(yw - v * d)) for x, d in NGA_WAIST[1:]]
        low = [(shift(x * Wc, 0.25 * Wc), Y(h * y)) if x > 0.25 else (x * Wc, Y(v * y)) for x, y in NGA_LOW]
        bowl = k.spline((rx, top_u), *up, *waist, *low, (xm, stem))
        # stroked one by one and joined: in one k.stroke the union of the raw strokes loses the arc (Serif Dyslexic
        # Mono Regular: 116205 square units for 234024)
        curl = k.stroke(k.ellipse(rx, cy, rx, ry), w=w)
        return union(union(curl, k.stroke(bowl, w=w)), k.stroke(k.spline(*arc, (xm, stem)), w=w))
    return _cell(k, build)


def _above(fn):
    return lambda k: k.top(_dust(fn(k)))


def _below(fn):
    return lambda k: k.bottom(_dust(fn(k)))


def _spacing(fn):
    return lambda k: Shape(_dust(fn(k)))


RECIPES = {
    0x0942: _below(dev_uu),
    0x0943: _below(dev_vocalic_r),
    0x09E2: _below(ben_vocalic_l),
    0x09E3: _below(ben_vocalic_ll),
    0x0A42: _below(gur_uu),
    0x0B87: _spacing(tam_i),
    0x0C20: _spacing(tel_ttha),
    0x0C40: _above(tel_ii),
    0x0CC3: _spacing(kan_vocalic_r),
    0x0EB6: _above(lao_y),
    0x0EBB: _above(lao_mai_kon),
    0x0CA0: _spacing(kan_ttha),
    0x0CA5: _spacing(kan_tha),
    0x0E07: _spacing(thai_ngo),
    0x0D9E: _spacing(sin_nga),
}
