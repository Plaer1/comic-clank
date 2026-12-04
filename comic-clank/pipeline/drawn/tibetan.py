"""pipeline/drawn recipes: Tibetan. OWNER: worker KC (.clanker/futures/coverage.md).

  U+0F0E ༎  TIBETAN MARK NYIS SHAD
  U+0F2D ༭  TIBETAN DIGIT HALF FOUR
  U+0F3C ༼  TIBETAN MARK ANG KHANG GYON
  U+0F3D ༽  TIBETAN MARK ANG KHANG GYAS
  U+0F64 ཤ  TIBETAN LETTER SHA
  U+0F65 ཥ  TIBETAN LETTER SSA
  U+0F6C ཬ  TIBETAN LETTER RRA
  U+0F72  ི  TIBETAN VOWEL SIGN I
  U+0F7D  ཽ  TIBETAN VOWEL SIGN OO
  U+0F80  ྀ  TIBETAN VOWEL SIGN REVERSED I
  U+0FC0 ࿀  TIBETAN CANTILLATION SIGN HEAVY BEAT
  U+0FC3 ࿃  TIBETAN CANTILLATION SIGN SBUB -CHAL

Drawn after the structure of the Uchen letters (Kailasa was the visual reference; nothing of it
is used): letters hang from a head stroke whose top is the cap height h, their bodies reach down
towards the baseline and the long stems (sha, ssa, the shad strokes, the bracket feet) go on to
the foot line, about h/2 under it, as in the reference. Vowel signs are top marks over the head.
Gaps that must stay open are set in pen widths or checked on the drawing (two parts apart, a
hole kept), so every weight keeps the same pieces and holes. In mono a glyph is drawn as wide as
the cell allows once the kit has placed it (_fit).
"""
from .eastasia import centred
from .kit import Shape, bounds, fliph, intersect, rect, union

K = 0.5523           # cubic handle for a quarter circle
MORE = 20            # checks on a drawing also hold with this much more pen: white kept in tight places


def _p(*pts):
    """'x y' pairs for SVG path data."""
    return " ".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def _margin(w):
    return max(30, 0.2 * w)


def _room(k, w):
    """Widest ink a spacing glyph may take: in mono the cell less a margin each side."""
    return k.cell - 2 * _margin(w) if k.mono else 1e9


def _fit(k, w, draw):
    """draw(room) with the widest room up to _room(k, w) whose ink keeps the margin each side
    once k.space has placed it in the mono cell (it centres the mid-height body, not the box)."""
    return _fit_room(k, w, draw)[0]


def _fit_room(k, w, draw):
    """(drawing, room) for _fit."""
    room = _room(k, w)
    p = draw(room)
    if not k.mono:
        return p, room
    for _ in range(8):
        adv, q = k.space(p, False)
        x0, _, x1, _ = bounds(q)
        over = max(_margin(w) - x0, x1 - adv + _margin(w))
        if over <= 1:
            break
        room -= 1.5 * over
        p = draw(room)
    return p, room


def _foot(k, w):
    """Centreline end of a long stem: the foot line, about h/2 under the baseline (ink not under -350)."""
    return max(-0.46 * k.cap, -350) + w / 2


def _gap(t):
    """Centreline distance of two parts that must stay apart: a pen width and some white."""
    return t + max(20, 0.35 * t)


def _parts(p):
    return len(list(p.contours))


def _white(p, x, y):
    """No ink within 3 units of (x, y)."""
    return not list(intersect(p, rect(x - 3, y - 3, x + 3, y + 3)).contours)


# -- letters -----------------------------------------------------------------------------------

def _sha(k, room):
    h, w = k.cap, k.stem
    yh = h - w / 2
    room = room - w                                  # centrelines, flag tip to stem
    dx = min(max(0.2 * h, 0.9 * w), 0.3 * room)      # flag: leg to tip
    bowl = min(0.54 * h, room - dx)                  # leg to stem
    xl, xs = dx, dx + bowl
    r = min(0.24 * h, 0.45 * bowl)                   # round corner, head into the bowl's left side
    ybb = 0.37 * h + w / 2                           # lowest point of the bowl
    yj = ybb + 0.12 * h                              # bowl meets the stem
    ys = ybb + 0.45 * bowl                           # bowl leaves the leg
    yb = 0.2 * h + w / 2                             # bottom of the leg
    xm = (xl + xs) / 2
    leg = (f"M {_p((xs, yh))} L {_p((xl + r, yh))} "
           f"C {_p((xl + r * (1 - K), yh), (xl, yh - r * (1 - K)), (xl, yh - r))} "
           f"L {_p((xl, yb))} C {_p((0.65 * dx, yb), (0.25 * dx, yb + 0.05 * h), (0, yb + 0.17 * h))}")
    bottom = (f"M {_p((xs, yj))} C {_p((xs - 0.05 * bowl, ybb + 0.02 * h), (xm + 0.25 * bowl, ybb), (xm, ybb))} "
              f"C {_p((xm - 0.3 * bowl, ybb), (xl, ys - 0.25 * bowl), (xl, ys))}")
    stem = f"M {_p((xs, yh), (xs, _foot(k, w)))}"
    return k.stroke(leg, bottom, stem)


def sha(k):
    """ཤ: head stroke over a bowl closed by the long right stem; the bowl's left side runs on
    down as a short leg ending in a small flag to the left."""
    return Shape(_fit(k, k.stem, lambda room: _sha(k, room)))


def ssa(k):
    """ཥ: sha turned over, the stem on the left."""
    return Shape(fliph(sha(k).path))


def _rra(k, room):
    h, w = k.cap, k.stem
    yh = h - w / 2
    wd = min(0.9 * h, room - w)                      # arch, tip to tip
    s = wd / (0.9 * h)
    X = lambda x: x * h * s
    xn = X(0.54)                                     # the neck
    ya = 0.56 * h                                    # top of the arch, centreline
    head = f"M {_p((X(0.22), yh), (X(0.86), yh))}"
    neck = f"M {_p((xn, yh), (xn, ya))}"
    arch = (f"M {_p((0, 0.03 * h + w / 2))} C {_p((X(0.06), 0.3 * h), (X(0.26), ya), (xn, ya))} "
            f"C {_p((X(0.7), ya), (X(0.84), 0.5 * h), (X(0.9), 0.38 * h))}")
    return k.stroke(head, neck, arch)


def rra(k):
    """ཬ: ra turned over: head stroke, a short neck, and an arch whose left leg sweeps down
    to the baseline while the right one stops short."""
    return Shape(_fit(k, k.stem, lambda room: _rra(k, room)))


# -- punctuation and signs -----------------------------------------------------------------------

def _shad(k, x, w, a, d):
    """One shad stroke: a wedge head (half width a, depth d) and a stem down to the foot line."""
    yt = k.cap - w / 2
    tri = f"M {_p((x - a, yt), (x + a, yt), (x, yt - d))} Z"
    return union(union(k.stroke(tri, w=w), k.fill(tri)), k.stroke(f"M {_p((x, yt - d), (x, _foot(k, w)))}", w=w))


def _nyis_shad(k, room):
    h, w = k.cap, k.stem
    gap = max(0.05 * h, 0.4 * w)                     # white between the heads
    head = min(max(0.33 * h, 1.7 * w), (room - gap) / 2)   # ink width of a head
    a = max(0.0, (head - w) / 2)
    return union(_shad(k, 0, w, a, 0.22 * h), _shad(k, head + gap, w, a, 0.22 * h))


def nyis_shad(k):
    """༎: two shad strokes side by side, heads almost touching."""
    return Shape(_fit(k, k.stem, lambda room: _nyis_shad(k, room)))


def _ang_khang(k, room):
    h, w = k.cap, k.stem
    top = min(1.65 * h, 1150) - w / 2                # tip, centreline
    bot = _foot(k, w)
    u = (top - bot) / 2.6                            # the bracket is 2.6 u tall
    led = bot + 1.75 * u                             # ledge: about the head line
    fx, rs, lx, dw = 0.2 * u, 0.3 * u, 0.06 * u, 0.76 * u   # foot, shoulder, ledge, dome
    sx = min(1.0, (room - w) / (fx + rs + lx + dw))
    # a narrow cell takes its width from the dome last: foot, shoulder and ledge shrink less
    fx, rs, lx = fx * max(0.7, sx), rs * max(0.55, sx), lx * max(0.55, sx)
    dw = min(dw, room - w - fx - rs - lx)
    ry = 0.42 * u                                    # the shoulder is taller than wide
    xb = fx                                          # stem
    xd = xb + rs + lx                                # dome starts
    H = min(top - led, dw / 0.5)                     # a narrow dome is also a lower one
    top = led + H
    xm, ym = xd + 0.42 * dw, led + 0.55 * H          # where the bulge turns into the last rise
    return k.stroke(f"M {_p((0, bot - 0.05 * u))} C {_p((0.5 * fx, bot - 0.04 * u), (xb, bot + 0.06 * u), (xb, bot + 0.28 * u))} "
                    f"L {_p((xb, led - ry))} C {_p((xb, led - ry * (1 - K)), (xb + rs * (1 - K), led), (xb + rs, led))} "
                    f"L {_p((xd, led))} "
                    f"C {_p((xd, led + 0.36 * H), (xm - 0.26 * dw, ym - 0.1 * H), (xm, ym))} "
                    f"C {_p((xm + 0.3 * dw, ym + 0.11 * H), (xd + 0.9 * dw, top - 0.3 * H), (xd + dw, top))}")


def ang_khang(k):
    """༼: tall bracket: a foot curling left, the stem, a round shoulder and short ledge, then the
    onion dome's left half: up from the ledge, bulging right, then up again to a point. Mono: centred
    in the cell by its ink box (the kit's mid-height centring left it 55-72 units off the middle)."""
    return centred(k, _fit(k, k.stem, lambda room: _ang_khang(k, room)), wide=False)


def ang_khang_r(k):
    """༽: the left bracket turned over."""
    return centred(k, fliph(_fit(k, k.stem, lambda room: _ang_khang(k, room))), wide=False)


def _pen(draw, ok, w):
    """The heaviest pen up to w whose drawing is ok(path, pen) at that pen and at every pen up to
    MORE heavier (the drawing may change with the pen, so each one is tried): tight places then
    keep white. Held-back pens come from one ladder of even widths, so weights agree."""
    good = lambda v: ok(draw(v), v)
    if all(good(w + d) for d in range(0, MORE + 1, 2)):
        return w
    run, v = 0, 2 * (w // 2) + MORE
    while v > 0.4 * w:
        run = run + 1 if good(v) else 0
        if run > MORE // 2 and v + MORE <= 2 * (w // 2) + MORE:
            return v
        v -= 2
    return v


def _half_four(k, room, pen=None):
    """The drawing in `room`, with `pen` or else the heaviest pen up to k.stem that keeps it whole."""
    h = k.cap
    ux = min(0.8 * h, 0.95 * k.cell, (room - 0.12 * h) / 1.28)
    uy = min(0.84 * h, 1.45 * ux)                    # a narrow cell: not much taller than wide
    X = lambda x: (x + 0.36) * ux
    Y = lambda w, y: h - w / 2 - y * uy              # y: depth under the head line, in uy
    d0, e = (0.36, 0.04), (-0.1, 0.8)                # the half stroke's straight tail
    yb = 0.26                                        # the cup ends on it at this depth
    b = (d0[0] + (e[0] - d0[0]) * (yb - d0[1]) / (e[1] - d0[1]), yb)

    def draw(w):
        P = lambda *pts: _p(*((X(x), Y(w, y)) for x, y in pts))
        z = max(0.0, w / ux - 0.16)                  # a heavy pen: the loop curls in less, the tail ends lower
        four = (f"M {P(b)} C {P((0.1, 0.24), (0.04, 0.14), (0, 0))} "      # the cup up to the top point,
                f"C {P((-0.1, 0.1), (-0.25, 0.22), (-0.36, 0.36))} "          # then the lens: one path, one join
                f"C {P((-0.24, 0.5), (-0.08, 0.56), (0.12, 0.56))} C {P((0.44, 0.56), (0.8, 0.5), (0.92, 0.22 + z))}")
        loop = (f"M {P((0.56 + z, 0.2))} C {P((0.66 + 0.5 * z, 0.2), (0.74, 0.1), (0.73, -0.02))} "
                f"C {P((0.72, -0.14), (0.6, -0.21), (0.5, -0.19))} C {P((0.42, -0.17), (0.37, -0.06), d0)} L {P(e)}")
        return k.stroke(four, loop, w=w)

    def ok(p, w):                                    # one outline and one hole: the lens, still open
        return _parts(p) == 2 and _white(p, X(-0.08), Y(w, 0.33))
    return draw(pen or _pen(draw, ok, k.stem))


def half_four(k):
    """༭: the digit four (a lens: one stroke from a top point down round the left and along the
    bottom to an upturned tail, a cupped stroke from the same point) crossed by the half stroke,
    a loop at the top right whose tail runs straight down to the left through the lens. One
    hole, the lens between the four and the half stroke; the rest stays open (_pen lightens the
    pen where a narrow cell has no room for that). The room is fitted with a pen of 0.12 h, so
    the drawing is the same at every weight."""
    w0 = 0.12 * k.cap
    return Shape(_half_four(k, _fit_room(k, w0, lambda room: _half_four(k, room, w0))[1]))


def _heavy_beat(k, room):
    h, w = k.cap, k.stem
    wd = min(1.0 * h, room)
    ht = min(0.8 * h, wd / 1.2)
    return k.stroke(k.ellipse(0, 0.4 * h, (wd - w) / 2, (ht - w) / 2))


def heavy_beat(k):
    """࿀: a wide ring hanging from near the head line to the baseline."""
    return Shape(_fit(k, k.stem, lambda room: _heavy_beat(k, room)))


def _sbub_chal(k, room):
    h = k.cap
    size = min(h, room)
    w = min(0.8 * k.stem, size / 7.5)
    cy = h / 2
    r1 = size / 2 - w / 2
    r2 = 0.5 * r1
    oy = 0.08 * r2                                   # the dot sits this far over the middle
    dd = min(1.7 * w, 2 * (r2 - w / 2 - max(16, 0.35 * w) - oy))   # the dot, clear of the small ring
    reach = 0.35 * (r1 - r2 - w)                     # the stem's ink goes this far past the small ring
    outer = k.stroke(k.ellipse(0, cy, r1, r1), w=w)
    inner = k.stroke(k.ellipse(0, cy, r2, r2), f"M {_p((0, cy), (0, cy - r2 - reach))}", w=w)
    return union(union(outer, inner), k.dot(0, cy + oy, dd))


def sbub_chal(k):
    """࿃: a ring round a ring half its size, which holds a keyhole: a dot and a stem down
    through the small ring's foot. A lighter pen than the letters, as in the reference."""
    return Shape(_fit(k, k.stem, lambda room: _sbub_chal(k, room)))


# -- vowel signs ----------------------------------------------------------------------------------

def gigu(k):
    """ི: a curl at the left and a long tail sweeping down to the right. The curl turns down round
    the left and ends inside at its lower right, clear of the tail at every weight (it ends lower
    when a heavy pen or a short tail leaves too little white)."""
    h, t = k.cap, k.t
    ry = max(0.17 * h, _gap(t) / 1.5)                # curl, centreline radii
    rx = 0.75 * ry
    wd = max(min(0.78 * h, _room(k, t)), 2 * rx + 3 * t)   # ink width: in mono no wider than a cell
    ex, ey = wd - rx - t, -1.15 * ry                 # tail end, from the curl centre
    xt = 0.7 * rx                                    # the curl's end, inside

    def draw(yt, w):
        return k.stroke(f"M {_p((ex, ey))} C {_p((0.75 * ex, ey + 0.4 * (ry - ey)), (0.3 * ex, ry), (0, ry))} "
                        f"C {_p((-K * rx, ry), (-rx, K * ry), (-rx, 0))} "
                        f"C {_p((-rx, -K * ry), (-K * rx, -ry), (0, -ry))} "
                        f"C {_p((0.45 * rx, -ry), (xt, 0.6 * (yt - ry) - 0.1 * ry), (xt, yt))}", w=w)
    yt = min(0.0, ry - 0.1 * xt - _gap(t))
    while yt > -0.7 * ry and not all(_parts(draw(yt, v)) == 1 for v in (t, t + MORE)):
        yt -= 0.05 * ry
    return k.top(draw(yt, t))


def gigu_r(k):
    """ྀ: the i sign turned over: the curl at the right."""
    return k.top(fliph(gigu(k).path))


def naro2(k):
    """ཽ: two o signs, one over the other: each a left arm running in level and dipping into a
    notch, and a longer right arm rising out of it to a level stretch and an upturned tip. The
    upper one stands high enough over the lower to keep their white at every weight."""
    h, t = k.cap, k.t
    W = min(0.9 * h, _room(k, t)) - t                # centreline width: in mono no wider than a cell
    hn = max(0.21 * h, 1.2 * t)                      # one stroke: notch to tip

    def one(y):
        return (f"M {_p((0, y + 0.74 * hn))} C {_p((0.16 * W, y + 0.76 * hn), (0.3 * W, y + 0.6 * hn), (0.42 * W, y))} "
                f"C {_p((0.48 * W, y + 0.4 * hn), (0.55 * W, y + 0.62 * hn), (0.68 * W, y + 0.64 * hn))} "
                f"C {_p((0.82 * W, y + 0.66 * hn), (0.92 * W, y + 0.74 * hn), (W, y + hn))}")
    d = _gap(t) / 0.72                               # the upper stroke above the lower
    while d < 4 * t + hn and not all(_parts(k.stroke(one(0), one(d), w=v)) == 2 for v in (t, t + MORE)):
        d *= 1.06
    return k.top(k.stroke(one(0), one(d), w=t))


RECIPES = {
    0x0F0E: nyis_shad,
    0x0F2D: half_four,
    0x0F3C: ang_khang,
    0x0F3D: ang_khang_r,
    0x0F64: sha,
    0x0F65: ssa,
    0x0F6C: rra,
    0x0F72: gigu,
    0x0F7D: naro2,
    0x0F80: gigu_r,
    0x0FC0: heavy_beat,
    0x0FC3: sbub_chal,
}
