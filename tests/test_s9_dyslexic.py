"""S9: the Comic Clank Dyslexic design (wedge stroke, unlike mirror letters, wedge dots), glyph level.

Stage tests run dyslexic.dyslexify on the flat bases (no later stage, no font build); one test builds
Dyslexic and Dyslexic Mono Regular end to end. Slow: about 10 minutes under nice.
"""
import math
import sys
import unicodedata
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import comicify, config as C, dyslexic as D, family, topology  # noqa: E402
from pipeline.geom import bounds, is_empty, remap, stem_widths  # noqa: E402

LATIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
REBUILT = set("0!?")  # dotted zero (one piece more); ! ? are stroke + wedge (checked on their own)


def base_of(italic):
    return lambda w: family._base(w, italic, False, True)


@pytest.fixture(scope="module", params=[("Regular", False), ("Bold", True)], ids=["Regular", "BoldItalic"])
def style(request):
    w, it = request.param
    own = base_of(it)(w)
    before = {n: own[n].bounds for n in "dqlnt"}
    return w, it, own, before, D.dyslexify(base_of(it), w, it)


def up(gs, ch, italic):
    """Upright outline of a character."""
    p = gs[gs.by_unicode()[ord(ch)]].path
    t = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    return remap(p, lambda x, y: (x - y * t, y)) if t else p


def test_all_glyphs_kept(style):
    _, _, own, before, dys = style
    assert set(dys) == set(own) and dys.order == own.order
    assert {n: own[n].bounds for n in before} == before  # input GlyphSet untouched
    assert all(g.adv == 0 for g in dys.values() if g.mark)


def test_stroke_is_a_wedge(style):
    w, it, _, _, dys = style
    top, foot = (v * C.DYS_SIZE for v in C.DYS_STEMS[w])
    xh = C.xh(True)
    run = lambda ch, f: (lambda r: r[1] - r[0])(D._hruns(up(dys, ch, it), f * xh)[0])  # leftmost stroke at f x the x-height
    thin, thick = run("l", 0.97), run("h", 0.12)
    assert thin == pytest.approx(top, rel=0.12) and thick == pytest.approx(foot, rel=0.12), (thin, thick)
    assert thick > 1.5 * thin
    # no bulb: the stem widens steadily (never narrows on the way down)
    ws = [run("h", f) for f in (0.5, 0.4, 0.3, 0.2, 0.12)]  # below the arch
    assert all(b >= a - 1 for a, b in zip(ws, ws[1:])), ws
    assert bounds(up(dys, "h", it))[1] == pytest.approx(0, abs=1)  # flat foot standing on the baseline


def test_mirror_letters_unlike(style):
    _, it, _, _, dys = style
    b, d, p, q = (bounds(up(dys, ch, it)) for ch in "bdpq")
    assert b[3] > d[3] + 60 and p[1] < q[1] - 40          # long and short extenders
    # d leans right, b leans back: the stem's centre at the top against the centre low down
    def lean(ch, right):
        g = up(dys, ch, it)
        runs =lambda y: sorted((c.bounds[0], c.bounds[2]) for c in D.intersect(g, D.rect(-5000, y - 1, 5000, y + 1)).contours)
        hi, lo = runs(bounds(g)[3] - 60), runs(0.5 * C.xh(True))
        a, c = (hi[-1], lo[-1]) if right else (hi[0], lo[0])
        return (a[0] + a[1]) / 2 - (c[0] + c[1]) / 2
    assert lean("d", True) > 8 and lean("b", False) < -2
    for ch in "ij":  # the dot is the wedge: wider at its foot than at its top
        g = up(dys, ch, it)
        dot = max(D.dynamics.components(g), key=lambda c: bounds(c)[1])
        x0, y0, x1, y1 = bounds(dot)
        assert stem_widths(dot, y0 + 0.15 * (y1 - y0))[0] > 1.25 * stem_widths(dot, y1 - 0.15 * (y1 - y0))[0], ch
    assert topology.of_path(up(dys, "0", it))[0] == 2      # dotted zero
    assert bounds(up(dys, "O", it))[2] - bounds(up(dys, "O", it))[0] > 1.15 * (bounds(up(dys, "0", it))[2] - bounds(up(dys, "0", it))[0])


def test_latin_inside_line_metrics(style):
    _, _, _, _, dys = style
    cm = dys.by_unicode()
    bad = {ch: dys[cm[ord(ch)]].bounds for ch in LATIN if not (C.DESCENT <= dys[cm[ord(ch)]].bounds[1] and dys[cm[ord(ch)]].bounds[3] <= C.ASCENT)}
    assert not bad, bad


def test_topology_of_latin_letters(style):
    """Pieces and holes of every Latin letter (and ASCII) are those of the flat base, or of
    Comic Neue where the flat base itself is off (its ldot is welded)."""
    _, _, own, _, dys = style
    ref, bad = topology.reference(), []
    for n, g in own.items():
        if not g.unicodes or g.mark or is_empty(g.path):
            continue
        ch = chr(g.unicodes[0])
        if not (0x21 <= ord(ch) <= 0x24F) or ch in REBUILT:
            continue
        a, b = topology.of_path(dys[n].path), topology.of_path(g.path)
        merged_below = b and a == (b[0] - 1, b[1]) and set(unicodedata.normalize("NFD", ch)) & D.BELOW
        if a != b and a != ref.get(ord(ch)) and not merged_below:
            bad.append((n, a, b))
    assert not bad, bad
    cm = dys.by_unicode()
    assert topology.of_path(dys[cm[ord("!")]].path) == (2, 0) and topology.of_path(dys[cm[ord("?")]].path) == (2, 0)


def test_cells_and_fira_advances_kept(style):
    _, _, own, _, dys = style
    for n, g in own.items():
        if g.origin == "fira":
            assert dys[n].adv == g.adv, n
        if g.unicodes and comicify._exempt_u(g.unicodes[0]) or any(t in n for t in D.CELL_PARTS) and g.origin == "fira":
            assert dys[n].path is g.path, n


def test_spacing_is_wide(style):
    _, _, own, _, dys = style
    assert dys["space"].adv == pytest.approx((own["space"].adv + 2 * C.DYS_TRACK + C.DYS_WORD) * C.DYS_SIZE)
    assert dys["n"].adv > 1.25 * own["n"].adv


def test_few_fallbacks(style):
    """Letters the wedge would weld are drawn with less growth; plain ones stay rare."""
    assert sum(v == "plain" for v in D.FELL.values()) < 60, D.FELL


def test_build_regular():
    """End to end: Dyslexic and Dyslexic Mono Regular add no topology defect to the flat base (the dotted zero is meant)."""
    flat = topology.defects(family._base("Regular", False, False, True))
    for fam in ("Dyslexic", "DyslexicMono"):
        gs = family.build(fam, "Regular", False)
        d = topology.defects(gs)
        new = {k: sorted(set(v) - set(flat[k]) - {"zero"}) for k, v in d.items() if k != "merged"}
        assert not any(new.values()), (fam, new)  # nothing the flat base does not have, but the dotted zero
        if fam == "DyslexicMono":
            bad = [n for n, g in gs.items() if g.adv != (0 if g.mark else C.MONO_ADV)]
            assert not bad, bad[:10]
