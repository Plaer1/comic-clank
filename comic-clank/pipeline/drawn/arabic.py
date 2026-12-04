"""pipeline/drawn recipes: Arabic marks and punctuation. OWNER: worker KD (.clanker/futures/coverage.md).

  U+0616  ؖ  ARABIC SMALL HIGH LIGATURE ALEF WITH LAM WITH YEH
  U+061E ؞  ARABIC TRIPLE DOT PUNCTUATION MARK
  U+0650  ِ  ARABIC KASRA
  U+0651  ّ  ARABIC SHADDA
  U+0652  ْ  ARABIC SUKUN
  U+0653  ٓ  ARABIC MADDAH ABOVE
  U+0654  ٔ  ARABIC HAMZA ABOVE
  U+0655  ٕ  ARABIC HAMZA BELOW

Drawn with the accents' pen (k.t) at the size of this font's own accents, after Geeza Pro (the
proof's reference); ؞ is this font's own ∴. Sizes grow a little with the stroke, so
the small whites stay open at Bold. Hamza below keeps above -400 by being drawn smaller, pen and
all, where it would reach further (the Bold weights, every Slab weight).
"""
import math

from .brahmic import _dust
from .kit import Shape, bounds, scale, union


def _mw(k):
    """Width of the macron's ink: the house length of an accent."""
    x0, _, x1, _ = bounds(k.part("uni0304"))
    return x1 - x0


def _grow(w):
    """Size factor: 1 at the Regular accent stroke (72), more for a heavier pen."""
    return (w + 260) / 332


def kasra(k):
    w = k.t
    half = 0.46 * (_mw(k) - w)
    a = math.radians(24)
    dx, dy = half * math.cos(a), half * math.sin(a)
    return k.stroke(f"M {-dx:.1f} {-dy:.1f} L {dx:.1f} {dy:.1f}", w=w)


def shadda(k):
    """A small w with round bowls, as written: the middle tooth a short peak, the right one tallest.
    One path: two strokes ending on the same point would lay two caps on each other, which the
    outline union cannot take."""
    w = k.t
    s = _grow(w)
    d = w + 60 * s                   # tooth pitch (centre lines)
    b = 0.38 * d                     # bowl depth
    path = k.spline((-d, b + 0.62 * d), (-d, b + 0.1 * d), (-0.78 * d, 0.12 * b), (-0.5 * d, 0.0),
                    (-0.2 * d, 0.15 * b), (0.0, b + 0.32 * d))
    path += " " + k.spline((0.0, b + 0.32 * d), (0.2 * d, 0.15 * b), (0.5 * d, 0.0), (0.8 * d, 0.12 * b),
                           (1.02 * d, b + 0.2 * d), (1.08 * d, b + 0.8 * d)).replace("M", "L", 1)
    return k.stroke(path, w=w)


def sukun(k):
    w = k.t
    r = w / 2 + 42 * _grow(w) - 0.12 * w
    return k.stroke(k.ellipse(0, 0, r, r), w=w)


def maddah(k):
    """A long, flat tilde as Geeza Pro draws it: a hook down at the left end, a crest, a long
    gentle run and the right end lifted."""
    w = k.t
    s = _grow(w)
    L = 0.62 * (_mw(k) - w) + 40 * s            # half length (centre line)
    a = 30 * s                                   # half height of the wave
    return k.stroke(k.spline((-L, -1.0 * a), (-0.8 * L, 0.45 * a), (-0.48 * L, 0.75 * a), (0.0, 0.05 * a),
                             (0.5 * L, -0.05 * a), (L, 0.8 * a)), w=w)


def hamza(k, budget=None):
    """ء as written: a small c open to the right, its foot run out to the right, then a tail
    back down to the left under it. budget: the most ink height (marks below); a taller hamza
    is drawn smaller, pen and all."""
    w = k.t
    s = _grow(w)
    ry = 0.5 * w + 6 + 16 * s             # head (centre line); the c's white is 2 ry - w
    rx = 1.1 * ry
    th = math.radians(35)                 # the head's tip
    tip = (rx * math.cos(th), ry * math.sin(th))
    foot = (1.55 * rx, -0.82 * ry)        # the foot's end, where the tail turns back
    end = (-0.85 * rx, -1.85 * ry - 0.2 * w)
    path = (k.spline(tip, (0.1 * rx, ry), (-0.8 * rx, 0.55 * ry), (-0.8 * rx, -0.5 * ry), (0.0, -ry), foot)
            + f" L {end[0]:.1f} {end[1]:.1f}")
    p = k.stroke(path, w=w)
    if budget:
        _, y0, _, y1 = bounds(p)
        if y1 - y0 > budget:
            p = scale(p, budget / (y1 - y0))
    return p


def alef_lam_yeh(k):
    """ؖ: lam (left) and alef standing over a long yeh: the lam's foot curls left into the yeh,
    which runs out right well past the alef (Geeza Pro's small high ligature)."""
    w = k.t
    s = _grow(w)
    g = 20 + 0.3 * w                  # white between the alef's foot and the yeh
    d = w + 30 + 16 * s               # lam to alef (centre lines)
    h = w + g + 1.1 * d               # height of the uprights above the yeh (centre lines)
    run = 330 * s + 0.6 * w           # the yeh, from the turn to its end
    x0 = -0.55 * d
    lam = k.spline((0, h), (0, 0.45 * h), (-0.1 * d, 0.2 * h), (-0.3 * d, 0.1 * h + 0.2 * w),
                   (-0.5 * d, 0.32 * w), (x0 - 0.1 * d, 0.06 * w), (x0 + 0.1 * d, -0.06 * w), (x0 + 0.5 * run, 0.0),
                   (x0 + 0.85 * run, 0.02 * run), (x0 + run, 0.09 * run))
    alef = f"M {d:.1f} {h:.1f} L {d:.1f} {w + g:.1f}"
    return union(k.stroke(lam, w=w), k.stroke(alef, w=w))


def triple_dot(k):
    """؞: three dots in a triangle, one over two: this font's own ∴ (SF Arabic draws ؞ as ∴; Geeza
    Pro sets the same three dots higher, as the dots of tha). Drawn from period-size dots where a
    family has no ∴."""
    if "therefore" in k.gs:
        return k.part("therefore")
    d = k.dot_d
    s = min(2.5 * d, k.cell - 2 * 70 - d) if k.mono else 2.5 * d
    y = d / 2
    return union(union(k.dot(-s / 2, y), k.dot(s / 2, y)), k.dot(0, y + s * math.sqrt(3) / 2))


RECIPES = {
    0x0616: lambda k: k.top(_dust(alef_lam_yeh(k))),
    0x061E: lambda k: Shape(_dust(triple_dot(k))),
    0x0650: lambda k: k.bottom(_dust(kasra(k))),
    0x0651: lambda k: k.top(_dust(shadda(k))),
    0x0652: lambda k: k.top(_dust(sukun(k))),
    0x0653: lambda k: k.top(_dust(maddah(k))),
    0x0654: lambda k: k.top(_dust(hamza(k))),
    0x0655: lambda k: k.bottom(_dust(hamza(k, budget=400 + k.BELOW - 4))),
}
