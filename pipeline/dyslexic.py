"""S9 dyslexic: OpenDyslexic letter shapes in Comic Clank style. OWNER: S9 worker.

Contract:
  dyslexify(gs, weight, italic) -> GlyphSet
    gs arrives already built at dyslexic strength (s=1, DYS_EMBOLDEN). This stage
    swaps in OD-guided letter shapes for confusable letters, raises o/e thin parts,
    and anything else the brief asks for. Returns a new GlyphSet; names, order and
    glyph count are kept (S6 calt contract).

Per glyph (Latin/Greek/Cyrillic letters only; everything else passes through):
  1. smooth_bands: the base's two bottom bands (28/14 at 0.20/0.42 xh) end in a step.
     Each step becomes a straight taper built from scanline runs (see smooth_bands),
     so the extra bottom weight fades out instead of stopping.
  2. OD shape cues, drawn as CC strokes (stem-matched, round caps) on the CC outline,
     in unslanted space for italics:
       d, q, l, t   L-foot with upturned end at stem bottom (OD: q foot, l/t foot, d != mirrored b)
       n            entry flag at the top-left of the stem  (OD: n spur; n != rotated u)
       0            pill dot in the counter                 (OD: dotted zero; 0 != O)
     b, p, u, I, 1 stay as CC draws them: once their partners change, the pairs differ.
  3. o, c, a (+ lookalikes): shrink the counter by THICKEN and drop it by 0.9x that,
     so the thin top and sides gain weight and the heavy bottom barely does. e shrinks
     its eye in place, so the crossbar (its thinnest part) gains weight too.
     s already beats OD's thin/thick after the base dynamics and stays as drawn.
  Accented letters follow their NFD base letter; composites built by compose are
  redrawn from the new bases (compose.recompose).

Self-check + proofs: uv run python -m pipeline.dyslexic
"""
import math
import unicodedata

from pathops import LineCap, LineJoin

from . import compose, config as C
from .geom import Path, bounds, clean, difference, embolden, thin, intersect, is_empty, rect, remap, translate, union
from .glyphs import GlyphSet
from .sans import counters

FAR = 5000
XH = C.DYS_XH
ROW = 4                          # scanline spacing of the band ramps
RAMPS = ((14, 0.20, 0.22),       # (step size, band top / xh, ramp length / xh) at Regular; the low ramp meets the mid band top
         (14, 0.42, 0.15))
THICKEN = 16                     # o/e/c/a counter shrink at Regular (Light scales down, Bold doesn't scale up)
MOUTH, KEEP = 0.15, 0.45          # c: mouth wall at 15% of width from the right; min counter area kept
C_BOOST, C_KEEP = 2.2, 0.30      # c only: its walled-off "counter" is open, so it may shrink more
FOOT_W, FOOT_E, FOOT_L, FOOT_LIFT = 0.85, 0.05, 0.50, 0.45   # x stem width at mid height
BASE_FLOOR = -70                 # lowest stem bottom for d/l/t feet (bands reach ~-50 below baseline)
FLAG_W, FLAG_X, FLAG_Y = 0.80, 0.80, 0.50
DOT_W, DOT_H = 0.80, 1.7         # zero dot: width x stem, height x dot width

LGC = ((0x41, 0x2AF), (0x370, 0x52F), (0x1C80, 0x1C8F), (0x1D00, 0x1DBF), (0x1E00, 0x1FFF),
       (0x2C60, 0x2C7F), (0xA640, 0xA69F), (0xA720, 0xA7FF), (0xAB30, 0xAB6F), (0xFB00, 0xFB06))
LOOKALIKE = {"ԁ": "d", "ԛ": "q", "о": "o", "ο": "o", "е": "e", "с": "c", "а": "a", "ѕ": "s"}
FOOT, FLAG, THICK = set("dqlt"), set("n"), set("oeca")


def base_letter(u):
    b = unicodedata.normalize("NFD", chr(u))[0]
    return LOOKALIKE.get(b, b)


def is_lgc_letter(gs, g):
    us = g.unicodes
    if not us:
        if any(t in g.name for t in (".liga", ".seq", ".spacer")):
            return False
        b = gs.get(g.name.split(".")[0])
        us = b.unicodes if b is not None else []
    return any(unicodedata.category(chr(u)).startswith("L") and any(a <= u <= z for a, z in LGC) for u in us)


def area(p):
    return abs(p.area) if not is_empty(p) else 0.0


# ---------- 1. band smoothing ----------

def _quad(pen, a, b, c, d):
    """Closed quad, always the same winding so overlapping quads union cleanly."""
    pts = [a, b, c, d]
    if sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) < 0:
        pts.reverse()
    pen.moveTo(pts[0])
    for q in pts[1:]:
        pen.lineTo(q)
    pen.closePath()


def smooth_bands(p, r):
    """Ramp the band steps with a scanline skirt. Above each band top b, ink runs are
    sampled every ROW units; each run is widened by d(y), falling linearly from the step
    size at b to 0 at b + length, and runs that overlap on neighbouring rows are joined
    by quads. Unioned with the outline this gives a straight-sided taper (no stairs) that
    follows curves and diagonals. Offsets are relative to the current outline: above
    0.20 xh it already carries the +14 mid band, so the low step is 28-14."""
    ymin = bounds(p)[1]
    skirt = Path()
    pen = skirt.getPen()
    for step, top, length in RAMPS:
        b, ln = top * XH, length * XH
        if ymin >= b:
            continue
        n = max(2, round(ln / ROW))
        rows = []
        for j in range(n + 1):
            y = b + 0.5 + (ln - 0.5) * j / n
            d = r * step * (1 - j / n)
            rows.append((y, [(x0 - d, x1 + d) for x0, x1 in _runs(p, y, 0.25)]))
        for (ya, ra), (yb, rb) in zip(rows, rows[1:]):
            for a0, a1 in ra:
                for b0, b1 in rb:
                    if a0 < b1 and b0 < a1:
                        _quad(pen, (a0, ya), (a1, ya), (b1, yb), (b0, yb))
        # flat cap from the step itself to the first row (the ledge sits at b)
        y0, r0 = rows[0]
        for a0, a1 in r0:
            _quad(pen, (a0, b - 0.5), (a1, b - 0.5), (a1, y0), (a0, y0))
    if is_empty(skirt):
        return p
    return union(p, clean(skirt))


# ---------- 2. OD shape cues ----------

def _stroke(start, curves, w):
    """Open centreline (cubic segments) stroked at width w with round caps."""
    p = Path()
    pen = p.getPen()
    pen.moveTo(start)
    for c in curves:
        pen.curveTo(*c)
    pen.endPath()
    p.stroke(w, LineCap.ROUND_CAP, LineJoin.ROUND_JOIN, 4)
    p.convertConicsToQuads()
    return p


def _runs(p, y, h=1.0):
    return sorted((c.bounds[0], c.bounds[2]) for c in intersect(p, rect(-FAR, y - h, FAR, y + h)).contours)


def _column_end(p, x0, x1, y, down):
    """Lowest (down) / highest ink of the stem piece that crosses y (skips detached marks)."""
    part = intersect(p, rect(x0, -FAR, x1, y) if down else rect(x0, y, x1, FAR))
    best = None
    for c in part.contours:
        b = c.bounds
        if (b[3] >= y - 1.5) if down else (b[1] <= y + 1.5):
            v = b[1] if down else b[3]
            best = v if best is None else (min(best, v) if down else max(best, v))
    return best


def foot(p, floor=-FAR):
    """L-foot with an upturned end at the bottom of the rightmost stem (found at 0.6 xh).
    It runs FOOT_E stem widths past the bottom-weighted stem edge, then curls up."""
    y = 0.6 * XH
    runs = _runs(p, y)
    if not runs:
        return p
    x0, x1 = runs[-1]
    w, cx = x1 - x0, (x0 + x1) / 2
    ybot = _column_end(p, x0, x1, y, True)
    if ybot is None:
        return p
    ybot = max(ybot, floor)  # ţ ḏ: an attached cedilla/line below must not carry the foot down
    wf, L, lift = FOOT_W * w, FOOT_L * w, FOOT_LIFT * w
    yb = ybot + wf / 2
    low = _runs(intersect(p, rect(x0 - w, -FAR, x1 + w, FAR)), yb)
    edge = max((b for a, b in low if a <= cx <= b), default=x1)   # bottom-weighted stem edge
    ex = edge + FOOT_E * w
    curl = _stroke((cx, yb), [((cx + 0.3 * (ex - cx), yb), (cx + 0.7 * (ex - cx), yb), (ex, yb)),
                              ((ex + 0.5 * L, yb), (ex + 0.85 * L, yb + 0.3 * lift), (ex + L, yb + lift))], wf)
    return union(p, curl)


def flag(p):
    """Entry flag down-left from the top of the leftmost stem (stem found at 0.6 xh)."""
    y = 0.6 * XH
    runs = _runs(p, y)
    if not runs:
        return p
    x0, x1 = runs[0]
    w, cx = x1 - x0, (x0 + x1) / 2
    ytop = _column_end(p, x0, x1, y, False)
    if ytop is None:
        return p
    wf = FLAG_W * w
    y0 = ytop - wf / 2
    ex, ey = cx - FLAG_X * w, y0 - FLAG_Y * w
    tick = _stroke((cx, y0), [((cx - 0.4 * FLAG_X * w, y0), (ex + 0.15 * w, ey + 0.2 * w), (ex, ey))], wf)
    return union(p, tick)


def zero_dot(p):
    """Pill-shaped dot centred in the counter of 0."""
    h = counters(p)
    if is_empty(h):
        return p
    hx0, hy0, hx1, hy1 = bounds(h)
    cx, cy = (hx0 + hx1) / 2, (hy0 + hy1) / 2
    runs = _runs(p, cy)
    w = runs[0][1] - runs[0][0] if runs else 80
    dw = min(DOT_W * w, 0.42 * (hx1 - hx0))
    dh = min(DOT_H * dw, 0.42 * (hy1 - hy0))
    return union(p, rect(cx - dw / 2, cy - dh / 2, cx + dw / 2, cy + dh / 2, dw / 2))


def thicken(p, d, letter):
    """Shrink the counter by d, then drop it by d: sides gain d, the top gains 2d, the
    bottom (already band-heavy) keeps its weight, so thin/thick goes up. Ink is only
    added. c has no counter: its mouth is walled off at MOUTH of its width to make one,
    and nothing is added past the wall (the terminals stay as drawn). Counters of
    accents (the ring of å) sit outside the body and are ignored. d halves while the
    counter would keep less than KEEP of its area (Bold e)."""
    body = intersect(p, rect(-FAR, -30, FAR, XH + 60))
    if is_empty(body):
        return p
    x0, y0, x1, y1 = bounds(body)
    wall = x1 - MOUTH * (x1 - x0) if letter == "c" else FAR
    src = union(p, rect(wall, y0, FAR, y1)) if letter == "c" else p
    h = intersect(counters(src), rect(-FAR, -30, wall, XH + 60))
    if is_empty(h):
        return p
    a0 = area(h)
    # drop < 1: an exact fit of the old and new counter bottoms breaks skia ops. e's eye
    # sits on the crossbar (its thin part), so e shrinks in place and the bar gains d.
    drop = 0.0 if letter == "e" else 0.9
    for k in (1, 0.5, 0.25):
        new = translate(thin(h, d * k), 0, -drop * d * k)
        if area(new) >= (C_KEEP if letter == "c" else KEEP) * a0:
            break
    return union(p, intersect(difference(h, new), rect(-FAR, -FAR, wall - d * k, FAR)))


def reshape(p, letter, r, tan):
    if letter not in FOOT | FLAG | THICK and letter != "0":
        return p
    up = remap(p, lambda x, y: (x - y * tan, y)) if tan else p  # work upright, reslant after
    if letter in THICK:
        # Bold keeps Regular's amount: its counters are already the tightest ("slightly")
        up = thicken(up, THICKEN * min(r, 1) * (C_BOOST if letter == "c" else 1), letter)
    else:
        up = foot(up, -FAR if letter == "q" else BASE_FLOOR) if letter in FOOT else flag(up) if letter in FLAG else zero_dot(up)
    return remap(up, lambda x, y: (x + y * tan, y)) if tan else up


def dyslexify(gs, weight, italic):
    r = C.NEUE_STEM[weight] / C.NEUE_STEM["Regular"]
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    out = GlyphSet(gs).copy_meta(gs)
    for n, g in gs.items():
        if g.origin == "built" or g.mark or is_empty(g.path):
            continue  # built composites are redrawn by recompose below
        letter = base_letter(g.unicodes[0]) if g.unicodes else None
        zero = letter == "0" and n == "zero"
        if not zero and not is_lgc_letter(gs, g):
            continue
        sm = g.path if zero else smooth_bands(g.path, r)
        p = reshape(sm, letter, r, tan) if letter else sm
        # keep both sidebearings when a new feature (foot, flag) sticks out; the ramps
        # stay inside the band's own width, so smoothing alone never respaces
        ox0, _, ox1, _ = bounds(sm)
        nx0, _, nx1, _ = bounds(p)
        dl, dr = max(0.0, ox0 - nx0), max(0.0, nx1 - ox1)
        if dl:
            p = translate(p, dl)
        out[n] = g.with_(path=p, adv=g.adv + dl + dr if g.adv else 0)
    return compose.recompose(out)


# ---------- self-check + proofs ----------

def _up(p, italic):
    t = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    return remap(p, lambda x, y: (x - y * t, y)) if t else p


def _norm(p):
    x0, y0, _, _ = bounds(p)
    return translate(p, -x0, -y0)


def pair_diff(gs, a, b, flip, italic=False):
    """XOR area / union area of a vs b mirrored ('h': left-right, 'r': rotated 180),
    both upright and aligned on their bbox corner. 0 = b is a's mirror image."""
    cm = gs.by_unicode()
    pa, pb = _up(gs[cm[ord(a)]].path, italic), _up(gs[cm[ord(b)]].path, italic)
    pb = remap(pb, (lambda x, y: (-x, y)) if flip == "h" else (lambda x, y: (-x, -y)))
    pa, pb = _norm(pa), _norm(pb)
    u = area(union(pa, pb))
    return (u - area(intersect(pa, pb))) / u


def thin_thick(p, arc=(0, 360)):
    """min/max stroke length along rays (every 10 deg within arc) from the counter centre
    (bbox centre if none; c uses its closed side only, rays into the mouth graze terminals)."""
    h = counters(p)
    x0, y0, x1, y1 = bounds(h if not is_empty(h) else p)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    runs = []
    for k in range(arc[0] // 10, arc[1] // 10):
        a = math.radians(k * 10)
        ca, sa = math.cos(a), math.sin(a)
        q = remap(p, lambda x, y: ((x - cx) * ca + (y - cy) * sa, -(x - cx) * sa + (y - cy) * ca))
        hits = sorted(c.bounds for c in intersect(q, rect(0, -0.5, FAR, 0.5)).contours if c.bounds[2] - c.bounds[0] > 3)
        if hits:
            runs.append(hits[0][2] - hits[0][0])
    return min(runs) / max(runs)


def s_ratio(p):
    """s: thinnest of its three horizontals (vertical runs at the centre) / widest side run
    at 0.25 and 0.75 of the x-height (runs over half the width cross the spine: skipped)."""
    x0, _, x1, y1 = bounds(p)
    cx = (x0 + x1) / 2
    v = [c.bounds[3] - c.bounds[1] for c in intersect(p, rect(cx - 0.5, -FAR, cx + 0.5, FAR)).contours]
    v = [x for x in v if x > 3]  # skip slivers
    hz = [b - a for f in (0.25, 0.75) for a, b in _runs(p, f * y1) if b - a < 0.5 * (x1 - x0)]
    return min(v) / max(hz)


def low_share(gs):
    """Share of a-z ink (between baseline and x-height) that sits below mid x-height."""
    cm = gs.by_unicode()
    xh = bounds(gs[cm[ord("x")]].path)[3]
    lo = tot = 0.0
    for ch in "abcdefghijklmnopqrstuvwxyz":
        p = gs[cm[ord(ch)]].path
        lo += area(intersect(p, rect(-FAR, 0, FAR, xh / 2)))
        tot += area(intersect(p, rect(-FAR, 0, FAR, xh)))
    return lo / tot


PAIRS = (("b", "d", "h"), ("p", "q", "h"), ("b", "q", "r"), ("d", "p", "r"), ("n", "u", "r"), ("m", "w", "r"))
PROOF_TEXT = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz", "0123456789",
              "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~", "áčďéěíľńöřšťúůýž ĞİşÆæØøß ΑΒΓαβγ АБВабв ёђ")
SAMPLE = "bdpq nu mw Il1 0O — The quick brown fox jumps over the lazy dog"


def report(weight, italic, dys=None):
    """Measurements for one style -> dict (also used by tests)."""
    from . import family, glyphs
    dys = dys or family.build("Dyslexic", weight, italic)
    sans = family._base(weight, italic, False)
    od = glyphs.opendyslexic(weight, italic)
    fonts = {"dys": dys, "od": od, "sans": sans}
    out = {"pairs": {f"{a}/{b}{f}": {k: pair_diff(g, a, b, f, italic) for k, g in fonts.items()} for a, b, f in PAIRS}}
    out["thin"] = {}
    for ch in "oecas":
        f = s_ratio if ch == "s" else (lambda p: thin_thick(p, (60, 300))) if ch == "c" else thin_thick
        out["thin"][ch] = {k: f(_up(g[g.by_unicode()[ord(ch)]].path, italic)) for k, g in fonts.items()}
    out["low"] = {k: low_share(g) for k, g in fonts.items()}
    return out, fonts


def _main():
    from . import proof
    for weight in C.NEUE_STEM:
        for italic in (False, True):
            r, fonts = report(weight, italic)
            tag = weight + (" Italic" if italic else "")
            print(f"== {tag}   (cols: Dyslexic / OD / Sans)")
            for k, v in r["pairs"].items():
                print(f"  diff {k:7}" + "".join(f"{v[f]:7.3f}" for f in fonts))
            for k, v in r["thin"].items():
                print(f"  thin/thick {k}  " + "".join(f"{v[f]:7.3f}" for f in fonts))
            print("  ink below mid-x  " + "".join(f"{r['low'][f]:7.3f}" for f in fonts))
            rows = []
            for label, gs in (("CC Dyslexic", fonts["dys"]), ("OD (reference)", fonts["od"]), ("CC Sans", fonts["sans"])):
                rows.append((label, gs, [n for t in PROOF_TEXT for n in proof.names_for_text(gs, t)]))
            path = proof.write_proof(f"s9/{tag.replace(' ', '')}.html", f"S9 Dyslexic {tag}", rows, sample=SAMPLE)
            print("  proof", path)


if __name__ == "__main__":
    _main()
