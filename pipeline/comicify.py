"""S3 comicify: Fira Code glyphs restyled to Comic Clank. OWNER: S3 worker.

Contract:
  fira_glyphs(weight, s, target_stem) -> GlyphSet
    All Fira glyphs (UPM 1000, Fira names, origin="fira"), stem-matched to
    config.stem(weight[, dyslexic]), corners/terminals rounded, dynamics at
    strength `s`. Box drawing / blocks / braille / powerline stay sharp and
    keep their tiling geometry. Widths stay Fira's (600 per cell); S4/S7 respace.

Per glyph: pick the Fira wght whose `l` stem matches the target (thin below wght 300),
map Fira's vertical proportions onto CC's (cap, x-height, math axis), add the
mockup's bottom weighting, then round corners (morphological open + close) with a
guard that backs off the radius when rounding would erase or fill a feature.
Cell-tiling edges (ligature .seq joins, full-height bars) are extruded before and
clipped after, so they stay flush. Exempt cell-filling glyphs only get the line-box map.

  uv run python -m pipeline.comicify     # S3 self-check tables + proofs (.clanker/artifacts/proofs/s3/)
"""
import math
import unicodedata
from functools import lru_cache

import pathops
from fontTools.pens.basePen import BasePen

from . import config as C, glyphs
from .geom import (bounds, clean, embolden, intersect, is_empty, offset, rect, remap,
                   stem_widths, thin, translate, union)
from .glyphs import GlyphSet

# Fira `l` stem (UPM 1000) per wght, measured at y=250 (S1 audit: UPM 2000 values halved).
FIRA_STEM = {300: 62.0, 400: 84.0, 500: 112.0, 700: 158.0}

# Fira vertical landmarks at UPM 1000 (measured: H top, x top, l top, -/= centre).
FIRA_CAP, FIRA_XH, FIRA_ASC, FIRA_AXIS = 687.0, 525.0, 737.0, 312.0
# Neue landmarks the Latin core keeps: l ascender, math axis (centre of - = < > ~).
NEUE_ASC, NEUE_AXIS = 681.0, 244.0
# Fira cell box (full block U+2588 spans -300..900) -> CC line box.
FIRA_BOX = (-300.0, 900.0)

ROUND_K = 0.35        # corner radius = ROUND_K * target stem
BASE_DYN = 4.0        # mockup dynamics(): base embolden emb + 4*s per side
LOW_W, MID_W = 28.0, 14.0   # mockup bottom_weight() offsets at s=1, Regular
NEUE_LHO = 1.016      # Neue mean(l, H, o) / l stem, all weights (measured)

OPS = {"hyphen", "equal", "less", "greater", "plus", "asciitilde"}  # ligature parts on the math axis

EXEMPT_RANGES = [
    (0x2500, 0x259F),    # box drawing, blocks, shades
    (0x2800, 0x28FF),    # braille
    (0xE0A0, 0xE0D4),    # powerline
    (0x1FB00, 0x1FBFF),  # legacy computing (cell fractions)
    (0xEE00, 0xEE0B),    # Fira progress bar / spinner cells
    (0x239B, 0x23AD),    # bracket extension pieces
    (0x2320, 0x2321),    # integral top/bottom pieces
]


def _exempt_u(u):
    return any(a <= u <= b for a, b in EXEMPT_RANGES)


def xh_target(s):
    return C.XH + (C.DYS_XH - C.XH) * s


def pick_wght(stem):
    """Fira wght whose `l` stem is `stem` (piecewise linear in FIRA_STEM), clamped to 300..700."""
    ks = sorted(FIRA_STEM)
    if stem <= FIRA_STEM[ks[0]]:
        return ks[0]
    for a, b in zip(ks, ks[1:]):
        if stem <= FIRA_STEM[b]:
            return a + (b - a) * (stem - FIRA_STEM[a]) / (FIRA_STEM[b] - FIRA_STEM[a])
    return ks[-1]


def l_stem(gs, ch="l"):
    g = gs[gs.by_unicode()[ord(ch)]]
    return max(stem_widths(g.path, 250), default=0)


def lho_stem(gs):
    return sum(l_stem(gs, ch) for ch in "lHo") / 3


# ---------- vertical maps ----------

def _pwl(knots):
    """Piecewise-linear y map through (src, dst) knots, end slopes extended."""
    knots = sorted(knots)

    def f(y):
        for (a, fa), (b, fb) in zip(knots, knots[1:]):
            if y <= b or b == knots[-1][0]:
                return fa + (y - a) * (fb - fa) / (b - a)
    return f


def _line_map():
    (a, b), (c, d) = FIRA_BOX, (C.DESCENT, C.ASCENT)
    return lambda y: c + (y - a) * (d - c) / (b - a)


def _maps(s):
    k = C.CAP / FIRA_CAP
    xh = xh_target(s)
    return {
        "other": lambda y: y * k,
        "axis": lambda y: NEUE_AXIS + (y - FIRA_AXIS) * k,
        "lower": _pwl([(0, 0), (FIRA_XH, xh), (FIRA_ASC, NEUE_ASC + xh - C.XH)]),
        "vtile": _line_map(),
        "exempt": _line_map(),
    }


# ---------- classification ----------

def _classify(fira):
    """name -> exempt | vtile | lower | axis | other (vtile filled per glyph later)."""
    cls = {}

    def own(g):
        if g.unicodes:
            u = g.unicodes[0]
            if _exempt_u(u):
                return "exempt"
            cat = unicodedata.category(chr(u))
            if cat == "Ll":
                return "lower"
            if cat[0] in "LN":
                return "other"
        x0, y0, x1, y1 = g.bounds
        if not is_empty(g.path) and abs((y0 + y1) / 2 - FIRA_AXIS) < 20 and y0 > 5 and y1 < FIRA_CAP - 20:
            return "axis"
        return "other"

    for n, g in fira.items():
        base = n.split(".")[0]
        if "." in n and (n.endswith((".liga", ".seq")) or ".liga." in n or ".seq." in n):
            cls[n] = "axis" if OPS & set(base.split("_")) else "other"
        elif not g.unicodes and base in fira and base != n and fira[base].unicodes:
            cls[n] = own(fira[base])
        else:
            cls[n] = own(g)
    return cls


def _near_cell(v, unit=600.0, offs=(0.0, 10.0, -10.0)):
    return any(abs((v - o) / unit - round((v - o) / unit)) * unit < 0.5 for o in offs)


def tile_edges(p, min_run):
    """Edges where ink is cut flat to join a neighbour cell: ('l'|'r'|'b'|'t', coord)."""
    if is_empty(p):
        return []
    x0, y0, x1, y1 = bounds(p)
    out = []
    for side, v in (("l", x0), ("r", x1)):
        if _near_cell(v):
            a = v if side == "l" else v - 1
            sec = intersect(p, rect(a, -5000, a + 1, 5000))
            if not is_empty(sec) and bounds(sec)[3] - bounds(sec)[1] >= min_run:
                out.append((side, v))
    for side, v in (("b", y0), ("t", y1)):
        if abs(v - FIRA_BOX[side == "t"]) < 0.5:
            a = v if side == "b" else v - 1
            sec = intersect(p, rect(-5000, a, 5000, a + 1))
            if not is_empty(sec) and bounds(sec)[2] - bounds(sec)[0] >= min_run:
                out.append((side, v))
    return out


def _extrude(p, edges, length=150.0):
    """Stretch the 1-unit cross-section at each tile edge outward, so later ops see a continuing stroke."""
    for side, v in edges:
        if side in "lr":
            a = v if side == "l" else v - 1
            sec = intersect(p, rect(a, -5000, a + 1, 5000))
            sign, ref = (-1, a + 1) if side == "l" else (1, a)
            p = _grow(union, p, remap(sec, lambda x, y, ref=ref, sign=sign: (ref + sign * abs(x - ref) * length, y)))
        else:
            a = v if side == "b" else v - 1
            sec = intersect(p, rect(-5000, a, 5000, a + 1))
            sign, ref = (-1, a + 1) if side == "b" else (1, a)
            p = _grow(union, p, remap(sec, lambda x, y, ref=ref, sign=sign: (x, ref + sign * abs(y - ref) * length)))
    return p


# ---------- styling ----------

def bottom_weight(p, s, xh, k=1.0):
    """Mockup bottom_weight() intent: heavier low band, lighter mid band; k scales offsets per weight.
    Ink grows sideways only (also into counters), never below the glyph's ymin or above the band top.
    The growth tapers through the top of each band, so it leaves no shelf or step."""
    if s <= 0 or is_empty(p):
        return p
    _, ymin, _, _ = bounds(p)
    lo, mid, top = LOW_W * s * k, MID_W * s * k, 0.42 * xh
    if ymin >= top:
        return p
    d = _pwl([(min(ymin, 0.14 * xh) - 1, lo), (0.14 * xh, lo), (0.20 * xh, mid), (0.36 * xh, mid), (top, 0.0)])
    band = intersect(p, rect(-5000, ymin - 1, 5000, top))
    for t in (-1.0, -0.5, 0.5, 1.0):  # horizontal Minkowski sweep; exact while ink is wider than d/2
        band_t = remap(band, lambda x, y, t=t: (x + t * max(0.0, d(min(y, top))), y))
        p = _grow(union, p, band_t)
    return p


def _area(p):
    return 0.0 if is_empty(p) else abs(clean(p).area)


FAILS = {"retried": 0, "kept": 0}  # skia ops that lost ink: fixed by a nudged retry / input kept


def _sound(q, a0, tol=0.01):
    """Op output is trustworthy: rendered area kept (>= 99% of input), and net signed area
    agrees with rendered area (a counter wound like its outer renders filled, area goes UP)."""
    a = _area(q)
    return a >= (1 - tol) * a0 and abs(abs(q.area) - a) <= tol * max(a, 1.0)


def _grow(fn, p, *a):
    """Run an op that can only ADD ink to p. If the result is unsound (skia sometimes drops
    contours or mis-winds a counter), retry once on a simplified copy nudged by ~0.01; else keep p."""
    a0 = _area(p)
    for dx, dy in ((0.0, 0.0), (0.013, 0.007)):
        try:
            src = translate(clean(p), dx, dy) if dx else p
            q = fn(src, *a)
            q = translate(q, -dx, -dy) if dx else q
        except pathops.PathOpsError:
            continue
        if _sound(q, a0):
            FAILS["retried"] += bool(dx)
            return q
    FAILS["kept"] += 1
    return p


def _topo(p, tiny):
    """Contour count ignoring slivers smaller than `tiny` area."""
    return sum(1 for c in p.contours if abs(c.area) > tiny)


def _morph(p, r, grow_first):
    """Close (grow_first) or open by r. Ink-adding steps are area-guarded; a close
    that comes out smaller than its input is treated as a skia failure (None)."""
    for rr in (r, r * 0.93):  # skia ops occasionally fail on near-degenerate input; nudge r once
        try:
            if grow_first:
                e = _grow(embolden, p, rr)
                q = thin(e, rr) if e is not p else None
                if q is not None and _sound(q, _area(p)):
                    return q
            else:
                t = thin(p, rr)
                q = _grow(embolden, t, rr) if not is_empty(t) else None
                if q is not None and q is not t:
                    return q
        except pathops.PathOpsError:
            pass
    return None


def round_safe(p, r):
    """Open (rounds convex corners), then close (rounds concave ones), each by up to r.
    Each step halves its radius while it would change topology (erase a thin part,
    fill a narrow gap), lose >5% or add >12% of the area; below 4 units it is skipped."""
    if r <= 0 or is_empty(p):
        return p
    base = clean(p)
    tiny = 0.25 * r * r
    n0, a0 = _topo(base, tiny), _area(base)
    for grow_first in (False, True):
        rr = r
        while rr >= 4:
            q = _morph(base, rr, grow_first)
            a1 = _area(q) if q is not None else 0.0
            if (q is not None and _topo(q, tiny) == n0 and 0.95 * a0 <= a1 <= 1.12 * a0
                    and abs(abs(q.area) - a1) <= 0.01 * a1):
                base = q
                break
            rr /= 2
    return base


class _SegPen(BasePen):
    """Collects per-contour (start tangent, end tangent) of each segment."""

    def __init__(self, min_seg):
        super().__init__(None)
        self.min_seg, self.contours, self.segs = min_seg, [], []

    def _seg(self, *pts):
        a, z = self._getCurrentPoint(), pts[-1]
        ok = [q for q in pts if math.dist(q, a) >= self.min_seg / 4]
        if math.dist(a, z) < self.min_seg or not ok:
            return
        last = next((q for q in reversed([a, *pts[:-1]]) if math.dist(q, z) >= self.min_seg / 4), a)
        self.segs.append(((ok[0][0] - a[0], ok[0][1] - a[1]), (z[0] - last[0], z[1] - last[1])))

    def _moveTo(self, p):
        self.start = p
    def _lineTo(self, p): self._seg(p)
    def _curveToOne(self, a, b, c): self._seg(a, b, c)
    def _qCurveToOne(self, a, b): self._seg(a, b)

    def _closePath(self):
        self._seg(self.start)
        self.contours.append(self.segs)
        self.segs = []
    _endPath = _closePath


def sharp_corners(p, max_angle=100.0, min_seg=2.0):
    """Count on-curve joints whose interior angle is < max_angle (convex and concave)."""
    pen = _SegPen(min_seg)
    p.draw(pen)
    n = 0
    for segs in pen.contours:
        for (_, u), (v, _) in zip(segs, segs[1:] + segs[:1]):
            cos = (u[0] * v[0] + u[1] * v[1]) / (math.hypot(*u) * math.hypot(*v))
            n += 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos)))) < max_angle
    return n


# ---------- main ----------

def plan(weight, s, target_stem):
    """(per-weight scale, effective stem incl. the Latin core's +4s base, Fira wght)."""
    k_w = C.NEUE_STEM[weight] / C.NEUE_STEM["Regular"]
    eff = target_stem + 2 * BASE_DYN * s * k_w
    return k_w, eff, pick_wght(eff)


@lru_cache(maxsize=None)
def fira_glyphs(weight, s, target_stem):
    k_w, eff, wght = plan(weight, s, target_stem)
    src = glyphs.fira(wght)
    want = eff * NEUE_LHO
    if wght > 300:  # Fira's o is relatively heavier than Neue's: match the l/H/o mean, not l alone
        wght = pick_wght(eff * NEUE_LHO * l_stem(src) / lho_stem(src))
        src = glyphs.fira(wght)
    delta = (want - lho_stem(src)) / 2               # thin below wght 300; mops up table error
    if abs(delta) < 0.75:
        delta = 0.0
    sharp_src = glyphs.fira(300.0) if wght == 300 else src  # exempt glyphs: never thinned
    xh = xh_target(s)
    maps = _maps(s)
    r = ROUND_K * target_stem
    cls = _classify(src)
    min_run = 0.5 * l_stem(src)

    out, pre_area = GlyphSet(), {}
    for n, g in src.items():
        c = cls[n]
        if c == "exempt":
            f = maps["exempt"]
            out[n] = sharp_src[n].with_(path=remap(sharp_src[n].path, lambda x, y: (x, f(y))))
            continue
        p = g.path
        if is_empty(p):
            out[n] = g
            continue
        edges = tile_edges(p, min_run)
        if any(e in "bt" for e, _ in edges):
            c = "vtile"
        if edges:
            p = _extrude(p, edges)
        if delta:
            p = offset(p, delta)
        f = maps[c]
        p = remap(p, lambda x, y: (x, f(y)))
        box = None
        if edges:
            box = [-5000, -5000, 5000, 5000]
            for side, v in edges:
                box["lbrt".index(side)] = f(v) if side in "bt" else v
            box = rect(*box)
        pre_area[n] = _area(intersect(p, box) if box else p)
        if c != "vtile":
            p = bottom_weight(p, s, xh, k_w)
        p = round_safe(p, r)
        if box:
            p = intersect(p, box)
        out[n] = g.with_(path=p)
    out.order = list(src.order)
    out.fira_wght, out.fira_delta = wght, delta  # provenance for proofs/tests
    out.pre_area = pre_area                       # |area| before bottom weight + rounding
    return out


# ---------- self-check + proofs ----------

CATS = {
    "arrows": [*range(0x2190, 0x21FF + 1), *range(0x27F0, 0x27FF + 1), *range(0x2B00, 0x2B0F + 1)],
    "math": [*range(0x2200, 0x22FF + 1), 0xB1, 0xD7, 0xF7],
    "greek": [*range(0x391, 0x3A9 + 1), *range(0x3B1, 0x3C9 + 1)],
    "cyrillic": [*range(0x410, 0x44F + 1), *range(0x450, 0x45F + 1)],
    "currency": [*range(0x20A0, 0x20C0 + 1), 0x24, 0xA2, 0xA3, 0xA5],
    "box": [*range(0x2500, 0x259F + 1), *range(0xE0B0, 0xE0B3 + 1), *range(0x2800, 0x2810)],
}
SAMPLES = {
    "arrows": "←↑→↓↔↕⇐⇒⇔⟵⟶⟹",
    "math": "∀∂∃∅∇∈∉∑−∘√∞∧∨∩∪∫≈≠≡≤≥⊂⊃⊕⊗",
    "greek": "Ηλεκτρονικός υπολογιστής ΑΒΓΔ αβγδ",
    "cyrillic": "Съешь же ещё этих мягких булок",
    "currency": "€£¥₹₽₿$¢",
    "box": "┌─┬─┐│█▓▒░│└─┴─┘",
}


def _wide(gs, names):
    """Proof helper: ligature glyphs draw leftward over earlier cells; shift them into view."""
    out = GlyphSet()
    for n in names:
        x0 = min(0.0, bounds(gs[n].path)[0])
        cells = math.ceil(-x0 / C.MONO_ADV - 1e-6)
        out[n] = gs[n].with_(path=translate(gs[n].path, cells * C.MONO_ADV), adv=gs[n].adv + cells * C.MONO_ADV)
    return out


def _main():
    import time
    from . import proof

    print("weight  s     wght  target  l     H     o    (stem at y=250)")
    for weight in C.NEUE_STEM:
        for s in (C.SANS_DYNAMICS, C.DYS_DYNAMICS):
            dys = s == C.DYS_DYNAMICS
            tgt = C.stem(weight, dys)
            t = time.time()
            fira_glyphs.cache_clear()
            cc = fira_glyphs(weight, s, tgt)
            dt = time.time() - t
            cm = cc.by_unicode()
            m = [max(stem_widths(cc[cm[ord(ch)]].path, 250), default=0) for ch in "lHo"]
            print(f"{weight:7} {s:4} {cc.fira_wght:6.1f} {tgt:6.1f} "
                  + " ".join(f"{v:5.1f}" for v in m) + f"   {dt:5.1f}s")
            if dys:
                continue
            raw = glyphs.fira(cc.fira_wght)
            cls = _classify(raw)
            pre = sum(sharp_corners(raw[n].path) for n in raw if cls[n] != "exempt")
            post = sum(sharp_corners(cc[n].path) for n in cc if cls[n] != "exempt")
            print(f"        corners<100deg non-exempt: Fira {pre} -> CC {post}")
            neue = glyphs.neue(weight, False)
            rows = []
            for cat, us in CATS.items():
                names = [raw.by_unicode()[u] for u in us if u in raw.by_unicode()]
                rows += [(f"{cat}: Fira wght {cc.fira_wght:.0f}", raw, names), (f"{cat}: CC", cc, names)]
            lig = [n for n in cc if ".liga" in n or ".seq" in n]
            alt = [n for n in cc if any(f".{t}" in n for t in ("cv", "ss", "zero", "onum"))]
            rows += [("ligatures: Fira", _wide(raw, lig), lig), ("ligatures: CC", _wide(cc, lig), lig),
                     ("alternates: Fira", raw, alt), ("alternates: CC", cc, alt)]
            latin = "Hamburgefonstiv 0123 -=<>+~"
            nl = proof.names_for_text(neue, latin)
            fl = proof.names_for_text(cc, latin)
            rows = [("Latin: Neue (raw, S2 not applied here)", neue, nl), ("Latin: CC from Fira", cc, fl)] + rows
            path = proof.write_proof(f"s3/{weight.lower()}.html", f"S3 comicify {weight}", rows,
                                     sample="Hamburgefonstiv -> == <= ≠ → ∑ Ωλ Жж €")
            print("        proof", path)


if __name__ == "__main__":
    _main()
