"""S9 dyslexic: OpenDyslexic letter cues on the Comic Clank Dyslexic core. OWNER: S9 worker.

Contract:
  dyslexify(gs, weight, italic) -> GlyphSet
    gs arrives as the s=1 core (sans.py / comicify.py): x-height C.xh(True), mid stem
    C.stem(w, True), bulb bottoms with eased ramps, flared tops, wide tracking. This
    stage adds the letter extras. Returns a new GlyphSet; names, order and glyph count
    are kept (S6 calt contract).

Per glyph (Latin/Greek/Cyrillic letters only; everything else passes through), in
unslanted space for italics; sizes are multiples of C.stem(w, True):
  1. Shape cues, drawn as round-capped CC strokes on the core outline:
       d, q, l, t   toe out of the bulb bottom, turned up at its end (q's is longer)
                    (OD: q foot, l/t foot; d != mirrored b, q != mirrored p)
       n            entry serif off the flared top-left corner (OD: n spur; n != rotated u)
       0            pill dot in the counter (OD: dotted zero; 0 != O)
     b, p, u, I, 1 stay as the core draws them: once their partners change, the pairs differ.
     Stroked letters (d-stroke, l-slash, l-bar) get the foot of their plain letter.
  2. Counters. The core's side growth pinches counters into lens shapes: every counter
     is opened (rounded) by ROUND. The core's top flare already lifts the thin tops of
     o, c, a above OD's thin/thick; only e still needs help, so its eye shrinks in place
     by THICKEN (the crossbar is its thinnest part). Guards keep counters open.
  A toe or serif may widen a letter to MAX_W units (Mono's budget), or by SPARE[letter] stems
  when the core letter is nearly that wide already (Bold).
  Accented letters follow their NFD base letter; composites built by compose are
  redrawn from the new bases (compose.recompose).

Self-check + proofs: uv run python -m pipeline.dyslexic [Light] [Regular] [Bold]
"""
import math
import unicodedata

import pathops
from pathops import LineCap, LineJoin

from . import compose, config as C
from .geom import Path, bounds, difference, embolden, intersect, is_empty, rect, remap, thin, translate, union
from .glyphs import GlyphSet
from .sans import counters

FAR = 5000
XH = C.xh(True)
PROBES = (0.30, 0.45, 0.60, 0.75)  # x xh: stem search heights; the narrowest run is the bare stem
# all x C.stem(w, True):
FOOT_W, FOOT_E, FOOT_L, FOOT_LIFT = 0.80, 0.10, 0.50, 0.38
FOOT_MIN = 0.50                  # slimmest toe when the width budget is tight (Bold)
Q_L, Q_LIFT = 0.85, 0.55         # q's toe is longer: nothing sits right of it, and p stays bare
FLAG_W, FLAG_L, FLAG_DROP = 0.60, 0.62, 0.30
DOT_W, DOT_H = 0.80, 1.7         # zero dot: width x stem, height x dot width
ROUND, ROUND_KEEP = 0.55, 0.80   # counter opening radius (big: rounds the obtuse bottom point too); least area kept
SKIN = 0.75                      # units the redrawn counter stays inside the old one
THICKEN, KEEP = 0.18, 0.70       # e's eye shrink; least eye area kept
MAX_W = 560                      # Mono's width budget: a toe/serif may widen a letter up to this
SPARE = {"d": 0.62, "l": 0.62, "t": 0.62, "q": 0.70, "n": 0.30}
# ...or by this many stems when the core letter is nearly that wide already (Bold d, q, n).
# d 0.62 and q 0.70 are the least that keep Bold b/d and p/q above OD's distinctness.
TUCK = 0.5                       # share of a feature's overhang added to the advance
BASE_FLOOR = -30                 # lowest stem bottom for d/l/t toes (an attached cedilla hangs lower)

LGC = ((0x41, 0x2AF), (0x370, 0x52F), (0x1C80, 0x1C8F), (0x1D00, 0x1DBF), (0x1E00, 0x1FFF),
       (0x2C60, 0x2C7F), (0xA640, 0xA69F), (0xA720, 0xA7FF), (0xAB30, 0xAB6F), (0xFB00, 0xFB06))
LOOKALIKE = {"ԁ": "d", "ԛ": "q", "о": "o", "ο": "o", "е": "e", "с": "c", "а": "a", "ѕ": "s",
             "đ": "d", "ł": "l", "ƚ": "l"}  # the last three: stroked letters without an NFD form
FOOT, FLAG, THICK = set("dqlt"), set("n"), set("e")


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


# ---------- 1. shape cues ----------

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


def _stem(p, right):
    """(x0, x1, y) of the bare stem: the outermost run at each probe height, narrowest wins
    (a probe that crosses a bowl join, l-slash's bar or a bulb gives a wider run)."""
    best = None
    for f in PROBES:
        runs = _runs(p, f * XH)
        if runs:
            x0, x1 = runs[-1] if right else runs[0]
            if best is None or x1 - x0 < best[1] - best[0]:
                best = (x0, x1, f * XH)
    return best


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


def foot(p, st, q=False, xmax=FAR):
    """Toe out of the bulb at the bottom of the rightmost stem: level with the bulb's
    underside, FOOT_E past its right edge, then turned up. Its top stays below the
    bulb's shoulder, so the two read as one shape."""
    stem = _stem(p, True)
    if stem is None:
        return p
    x0, x1, y = stem
    cx = (x0 + x1) / 2
    ybot = _column_end(p, x0, x1, y, True)
    if ybot is None:
        return p
    if not q:
        ybot = max(ybot, BASE_FLOOR)  # t-cedilla, d-line-below: the mark must not carry the toe down
        if not is_empty(intersect(p, rect(x0, -FAR, x1 + 2 * st, ybot - 0.25 * st))):
            return p  # a cedilla/comma/line sits under the stem: it needs the toe's room
    wf = FOOT_W * st
    L, lift = (Q_L if q else FOOT_L) * st, (Q_LIFT if q else FOOT_LIFT) * st
    yb = ybot + wf / 2
    low = _runs(intersect(p, rect(x0 - 2 * st, -FAR, x1 + 2 * st, FAR)), yb)
    edge = max((b for a, b in low if a <= cx <= b), default=x1)   # the bulb's right edge
    ex = edge + FOOT_E * st
    if ex + L + wf / 2 > xmax:  # width budget: slim the toe first, then shorten it
        wf = max(FOOT_MIN * st, min(wf, 2 * (xmax - ex - L)))
        yb = ybot + wf / 2
        L = max(0.12 * st, min(L, xmax - wf / 2 - ex))
    toe = _stroke((cx, yb), [((cx + 0.3 * (ex - cx), yb), (cx + 0.7 * (ex - cx), yb), (ex, yb)),
                             ((ex + 0.55 * L, yb), (ex + 0.9 * L, yb + 0.35 * lift), (ex + L, yb + lift))], wf)
    return union(p, toe)


def flag(p, st, xmin=-FAR):
    """Entry serif off the top-left of the leftmost stem. The core's top already flares
    left, so this is a slim stroke that starts inside the flare and runs out of its
    corner, down-left: the flare becomes the serif's root, not a second blob."""
    stem = _stem(p, False)
    if stem is None:
        return p
    x0, x1, y = stem
    cx = (x0 + x1) / 2
    ytop = _column_end(p, x0, x1, y, False)
    if ytop is None:
        return p
    wf = FLAG_W * st
    y0 = ytop - wf / 2
    top = _runs(intersect(p, rect(x0 - 2 * st, -FAR, x1, FAR)), y0)
    xl = min((a for a, b in top if b >= x0), default=x0)   # the flare's left edge
    ex, ey = max(xl - FLAG_L * st, xmin) + wf / 2, y0 - FLAG_DROP * st  # xmin: width budget
    tick = _stroke((cx, y0), [((xl + 0.3 * (cx - xl), y0), (ex + 0.35 * st, y0), (ex, ey))], wf)
    return union(p, tick)


def zero_dot(p, st):
    """Pill-shaped dot centred in the counter of 0."""
    h = counters(p)
    if is_empty(h):
        return p
    hx0, hy0, hx1, hy1 = bounds(h)
    cx, cy = (hx0 + hx1) / 2, (hy0 + hy1) / 2
    dw = min(DOT_W * st, 0.42 * (hx1 - hx0))
    dh = min(DOT_H * dw, 0.42 * (hy1 - hy0))
    return union(p, rect(cx - dw / 2, cy - dh / 2, cx + dw / 2, cy + dh / 2, dw / 2))


# ---------- 2. counters ----------

def _open(h, r, keep):
    """Round a counter's pinched tips (morphological open); r halves while the counter
    would keep less than `keep` of its area or change its contour count."""
    n, a0 = len(list(h.contours)), area(h)
    while r >= 4:
        try:
            q = embolden(thin(h, r), r)
            if len(list(q.contours)) == n and area(q) >= keep * a0:
                return q
        except pathops.PathOpsError:
            pass
        r /= 2
    return h


def recounter(p, st, d=0.0):
    """Redraw the counters, rounded (the core pinches them into lens shapes). With d
    (e only), the counters inside the x-height body also shrink in place by d, so the
    crossbar and the top arc, e's thin parts, gain weight; d halves while the eye would
    keep less than KEEP of its area. Ink is only added."""
    h = counters(p)
    if is_empty(h):
        return p
    new = h
    if d:
        box = rect(-FAR, -30, FAR, XH + 60)
        inner, rest = intersect(h, box), difference(h, box)
        if not is_empty(inner):
            for k in (1, 0.5, 0.25):
                new = thin(inner, d * k)
                if area(new) >= KEEP * area(inner):
                    break
            else:
                new = inner
            if not is_empty(rest):
                new = union(new, rest)
    new = _open(new, ROUND * st, ROUND_KEEP)
    try:
        # the new counter sits strictly inside the old one (SKIN): edges that coincide
        # leave zero-width slivers in skia ops. Subtract it from the filled shape.
        out = difference(union(p, h), intersect(thin(new, SKIN), h))
    except pathops.PathOpsError:
        return p
    # sanity: ink only added, never more than the old counters, no stray contours
    ok = area(p) - 1 <= area(out) <= area(p) + area(h) + 1 and len(list(out.contours)) == len(list(p.contours))
    return out if ok else p


def reshape(p, letter, st, tan):
    up = remap(p, lambda x, y: (x - y * tan, y)) if tan else p  # work upright, reslant after
    x0, _, x1, _ = bounds(up)
    if letter in FOOT:   # width budget; Mono condenses what is over its cell
        up = foot(up, st, letter == "q", x0 + max(MAX_W, x1 - x0 + SPARE[letter] * st))
    elif letter in FLAG:
        up = flag(up, st, x1 - max(MAX_W, x1 - x0 + SPARE[letter] * st))
    # Bold shrinks by Regular's amount: its eye is the tightest counter there is
    up = recounter(up, st, THICKEN * min(st, C.stem("Regular", True)) if letter in THICK else 0.0)
    if letter == "0":
        up = zero_dot(up, st)
    return remap(up, lambda x, y: (x + y * tan, y)) if tan else up


def dyslexify(gs, weight, italic):
    st = C.stem(weight, True)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    out = GlyphSet(gs).copy_meta(gs)
    toes = {}
    for n, g in gs.items():
        if g.origin == "built" or g.mark or is_empty(g.path):
            continue  # built composites are redrawn by recompose below
        letter = base_letter(g.unicodes[0]) if g.unicodes else None
        zero = letter == "0" and n == "zero"
        if not zero and not is_lgc_letter(gs, g):
            continue
        p = reshape(g.path, letter, st, tan)
        # a toe or serif that sticks out gets TUCK of its overhang as extra advance: it
        # sits low (or high) enough to tuck toward its neighbour, and a full sidebearing
        # past its tip leaves holes in words ("q uick", "d og")
        ox0, _, ox1, _ = bounds(g.path)
        nx0, _, nx1, _ = bounds(p)
        dl, dr = TUCK * max(0.0, ox0 - nx0), TUCK * max(0.0, nx1 - ox1)
        if dl:
            p = translate(p, dl)
        out[n] = g.with_(path=p, adv=g.adv + dl + dr if g.adv else 0)
        if letter in FOOT and letter != "q":
            try:
                toes[n] = difference(p, embolden(translate(g.path, dl), 1))  # roughly the toe alone
            except pathops.PathOpsError:  # skia gives up on a few outlines: their composites keep the toe
                pass
    res = compose.recompose(out)
    # composites inherit the toe from their base. Where a mark hangs under the stem
    # (t-comma, l-cedilla, d-line-below) the toe comes off again: the mark needs the room
    for n, g in res.items():
        toe = toes.get(g.components[0][0]) if g.origin == "built" and g.components else None
        if toe is None or is_empty(toe):
            continue
        toe = translate(toe, g.components[0][1], g.components[0][2])
        tx0, ty0, tx1, _ = bounds(toe)
        if is_empty(intersect(g.path, rect(tx0 - st, -FAR, tx1, ty0 - 0.25 * st))):
            continue
        try:
            cut = difference(g.path, intersect(embolden(toe, 1.5), rect(tx0, -FAR, FAR, FAR)))
        except pathops.PathOpsError:
            continue
        if len(list(cut.contours)) == len(list(g.path.contours)):
            res[n] = g.with_(path=cut)
    return res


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


def report(weight, italic, core=None):
    """Measurements for one style -> (dict, fonts). Columns: Dyslexic / OD / core (the
    s=1 base before this stage). Works on family._base, so it needs no later stage."""
    from . import family, glyphs
    core = core or family._base(weight, italic, True)
    fonts = {"dys": dyslexify(core, weight, italic), "od": glyphs.opendyslexic(weight, italic), "core": core}
    out = {"pairs": {f"{a}/{b}{f}": {k: pair_diff(g, a, b, f, italic) for k, g in fonts.items()} for a, b, f in PAIRS}}
    out["thin"] = {}
    for ch in "oecas":
        f = s_ratio if ch == "s" else (lambda p: thin_thick(p, (60, 300))) if ch == "c" else thin_thick
        out["thin"][ch] = {k: f(_up(g[g.by_unicode()[ord(ch)]].path, italic)) for k, g in fonts.items()}
    out["low"] = {k: low_share(g) for k, g in fonts.items()}
    return out, fonts


SPECIMEN = ("bdpq nu mw Il1 0O", "The quick brown fox jumps", "over a lazy dog: đłţ ñ 2026")


def specimen(sets, rel="s9/specimen.html", px=130):
    """Big-type page: [(label, GlyphSet)] rows, each SPECIMEN line set at `px`."""
    from . import proof
    from .proof import BOTTOM, TOP
    h = px * (TOP + BOTTOM) / C.UPM
    secs = []
    for label, gs in sets:
        lines = "".join(proof.line_svg(gs, proof.names_for_text(gs, t)).replace(
            'class="line"', f'class="line" style="height:{h:.0f}px;max-width:none"') for t in SPECIMEN)
        secs.append(f"<section><h2>{label}</h2><div style='overflow-x:auto'>{lines}</div></section>")
    out = proof.PROOFS / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Dyslexic specimen</title>
<style>
:root{{--bg:#fbf8f2;--ink:#1d1b18;--muted:#6d665c;--card:#fff;--line:#e6dfd3}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16151a;--ink:#f1ede6;--muted:#a39d93;--card:#1f1e24;--line:#2f2d35}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.4 system-ui,sans-serif}}
main{{padding:16px}} h1{{font-size:20px}} h2{{font-size:14px;margin:0 0 4px;color:var(--muted)}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin:0 0 14px}}
svg{{fill:var(--ink);display:block;width:auto}}
</style></head><body><main><h1>Comic Clank Dyslexic at {px}px, next to OpenDyslexic (reference)</h1>{''.join(secs)}</main></body></html>""")
    return out


def _main(weights=None):
    """weights: subset to run (each with its italic); the specimen needs Regular and Bold."""
    from . import proof
    spec = []
    for weight in weights or C.NEUE_STEM:
        for italic in (False, True):
            r, fonts = report(weight, italic)
            tag = weight + (" Italic" if italic else "")
            print(f"== {tag}   (cols: Dyslexic / OD / core)")
            for k, v in r["pairs"].items():
                print(f"  diff {k:7}" + "".join(f"{v[f]:7.3f}" for f in fonts))
            for k, v in r["thin"].items():
                print(f"  thin/thick {k}  " + "".join(f"{v[f]:7.3f}" for f in fonts))
            print("  ink below mid-x  " + "".join(f"{r['low'][f]:7.3f}" for f in fonts))
            rows = []
            for label, gs in (("CC Dyslexic", fonts["dys"]), ("OD (reference)", fonts["od"]), ("core before extras", fonts["core"])):
                rows.append((label, gs, [n for t in PROOF_TEXT for n in proof.names_for_text(gs, t)]))
            path = proof.write_proof(f"s9/{tag.replace(' ', '')}.html", f"S9 Dyslexic {tag}", rows, sample=SAMPLE)
            print("  proof", path, flush=True)
            if weight != "Light":
                spec += [(f"CC Dyslexic {tag}", fonts["dys"]), (f"OD {tag}", fonts["od"])]
    if len(spec) == 8:
        print("specimen", specimen(spec))


if __name__ == "__main__":
    import sys
    _main(sys.argv[1:])
