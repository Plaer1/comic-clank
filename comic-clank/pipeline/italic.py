"""S5 italics: slant Fira-derived glyphs to config.ITALIC_ANGLE. OWNER: S5 worker.

Contract:
  italicize(gs, weight=None) -> GlyphSet   (only origin="fira" glyphs change; Neue italics come from S2)

- Shear about y = OY for every glyph, so `.seq` pieces and arrows still join at their box edges.
- Stem compensation: Neue Italic is not a bare shear of Neue Regular; its stems/bars change by a
  per-weight amount (Light thinner, Bold about equal). The same per-side offset is applied to the
  Fira glyphs before the shear (tile edges extruded first, then clipped, as in comicify).
- Upright: S3 exempt cells (box drawing, blocks, braille, powerline, ...) and full-line vertical
  tiles (cv30 bars, U+2016), which would no longer stack if slanted.
- Neue Italic is an oblique (double-storey a, same g): no cursive forms to derive Fira alternates from.
"""
import math
from functools import lru_cache

from . import comicify as K, config as C, glyphs
from .geom import intersect, is_empty, rect, remap, shear, stem_widths

OY = C.XH / 2  # Neue Italic's own slant origin (measured ~240); also the math axis (244), so = - -> stay put
MIN_D = 0.25   # skip offsets below this (no visible change, saves a stroke op per glyph)


def _unslant(p):
    t = math.tan(math.radians(-C.ITALIC_ANGLE))
    return remap(p, lambda x, y: (x - y * t, y))


def _bar(p):
    """Vertical thickness of an H crossbar, measured at the bbox centre."""
    x0, _, x1, _ = p.bounds
    cx = (x0 + x1) / 2
    return max(c.bounds[3] - c.bounds[1] for c in intersect(p, rect(cx - 1, -500, cx + 1, 1500)).contours)


@lru_cache(maxsize=None)
def stem_delta(weight):
    """Per-side offset: half the mean Neue Italic - Regular change of `l` stem (horizontal run) and
    H bar (vertical run). A shear keeps both runs, so this is what the Fira glyphs are missing."""
    up, it = glyphs.neue(weight, False), glyphs.neue(weight, True)
    ys = (150, 300, 450)
    dl = sum(max(stem_widths(it["l"].path, y)) - max(stem_widths(up["l"].path, y)) for y in ys) / len(ys)
    db = _bar(_unslant(it["H"].path)) - _bar(up["H"].path)
    return (dl + db) / 4


def _weight(gs):
    """Infer the weight from Fira's `l` stem (family.py passes no weight yet)."""
    l = max(stem_widths(gs["l"].path, 250))
    cands = [(K.plan(w, s, C.stem(w, d))[1], w)
             for w in C.WEIGHTS for d, s in ((False, C.SANS_DYNAMICS), (True, C.DYS_DYNAMICS))]
    return min(cands, key=lambda c: abs(c[0] - l))[1]


def upright_names(gs):
    """Fira glyphs that stay upright: exempt cells and full-line vertical tiles."""
    cls = K._classify(gs)
    out = set()
    for n, g in gs.items():
        if g.origin != "fira":
            continue
        if cls.get(n) == "exempt":
            out.add(n)
        elif not is_empty(g.path):
            _, y0, _, y1 = g.bounds
            if abs(y0 - C.DESCENT) < 0.6 or abs(y1 - C.ASCENT) < 0.6:
                out.add(n)
    return out


def _slant(g, d, min_run):
    p = g.path
    if is_empty(p):
        return g
    if d:
        edges = [e for e in K.tile_edges(p, min_run) if e[0] in "lr"]
        if edges:
            p = K._extrude(p, edges)
        # guarded: a hairline join (Abkhasian che's hook) or two near-touching pieces keep their
        # topology; the offset is halved or dropped there. skia failures keep the glyph unadjusted
        p = K._offset(p, d)[0]
        if edges:
            box = [-5000, -5000, 5000, 5000]
            for side, v in edges:
                box["lbrt".index(side)] = v
            p = intersect(p, rect(*box))
    return g.with_(path=shear(p, C.ITALIC_ANGLE, OY))


def italicize(gs, weight=None):
    d = stem_delta(weight or _weight(gs))
    d = d if abs(d) >= MIN_D else 0.0
    keep = upright_names(gs)
    min_run = 0.5 * K.l_stem(gs)
    out = gs.mapped(lambda g: g if g.origin != "fira" or g.name in keep else _slant(g, d, min_run))
    for k in ("fira_wght", "fira_delta"):
        if hasattr(gs, k):
            setattr(out, k, getattr(gs, k))
    out.italic_delta, out.upright = d, keep
    return out


# ---------- self-check + proofs: uv run python -m pipeline.italic ----------

def _left_stem_x(p, y):
    sec = intersect(p, rect(-5000, y - 1, 5000, y + 1))
    c = min(sec.contours, key=lambda c: c.bounds[0])
    return (c.bounds[0] + c.bounds[2]) / 2


def slant_deg(p, y0=100, y1=400):
    return math.degrees(math.atan((_left_stem_x(p, y1) - _left_stem_x(p, y0)) / (y1 - y0)))


def seq_runs(gs):
    """[(stem, [start, middle, middle, end])] for every `.seq` family present in gs."""
    out = []
    for n in gs:
        if n.endswith("_start.seq"):
            stem = n[: -len("_start.seq")]
            run = [f"{stem}_start.seq", f"{stem}_middle.seq", f"{stem}_middle.seq", f"{stem}_end.seq"]
            if all(r in gs for r in run):
                out.append((stem, run))
    return out


def laid_out(gs, names):
    from .geom import Path, translate, union
    p, x = Path(), 0.0
    for n in names:
        p = union(p, translate(gs[n].path, x))
        x += gs[n].adv
    return p


def _main():
    from . import comicify, family, proof, sans

    for w in C.WEIGHTS:
        up, it = family.build("Sans", w, False), family.build("Sans", w, True)
        cm = it.by_unicode()
        fu = comicify.fira_glyphs(w, C.SANS_DYNAMICS, C.stem(w))
        fi = italicize(fu, w)
        lu, li = sans.latin_core(w, False, C.SANS_DYNAMICS, C.SANS_EMBOLDEN[w]), sans.latin_core(w, True, C.SANS_DYNAMICS, C.SANS_EMBOLDEN[w])
        run = lambda gs, n, y=250: max(stem_widths(gs[n].path, y))
        print(f"{w}: delta/side {fi.italic_delta:+.2f}, upright kept {len(fi.upright)}")
        print(f"  l stem y=250  Fira up {run(fu, 'l'):.1f} it {run(fi, 'l'):.1f} | Latin up {run(lu, 'l'):.1f} it {run(li, 'l'):.1f}")
        print(f"  n left stem   Cyr н up {stem_widths(up['uni043D'].path, 380)[0]:.1f} it {stem_widths(it['uni043D'].path, 380)[0]:.1f}"
              f" | Latin n up {stem_widths(up['n'].path, 380)[0]:.1f} it {stem_widths(it['n'].path, 380)[0]:.1f}  (y=380)")
        print("  slant deg", {ch: round(slant_deg(it[cm[ord(ch)]].path), 2) for ch in "нпшΠΗιlΙ"})
        bad = [s for s, r in seq_runs(it) if len(list(laid_out(it, r).contours)) > len(list(laid_out(up, r).contours))]
        print(f"  .seq runs {len(seq_runs(it))}, more pieces than upright: {bad}")
        rows = []
        for cat in ("greek", "cyrillic", "arrows", "math"):
            names = [cm[u] for u in comicify.CATS[cat] if u in cm]
            rows += [(f"{cat}: upright", up, names), (f"{cat}: italic", it, names)]
        lig = [n for n in it if ".liga" in n or ".seq" in n]
        rows += [("ligatures: upright", comicify._wide(up, lig), lig), ("ligatures: italic", comicify._wide(it, lig), lig)]
        mixed = "Hamburg Ηλεκτρονικός Съешь f(x) = λ → ∑ [a, b] {} <|> 0123 ┌─┐"
        rows = [("mixed: upright", up, []), ("mixed: italic", it, [])] + rows
        print("  proof", proof.write_proof(f"s5/{w.lower()}.html", f"S5 italics {w}", rows, sample=mixed))


if __name__ == "__main__":
    _main()
