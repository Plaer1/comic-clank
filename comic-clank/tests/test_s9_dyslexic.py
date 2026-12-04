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

from pipeline import comicify, config as C, dyslexic as D, family, sans, topology  # noqa: E402
from pipeline.geom import bounds, embolden, intersect, is_empty, rect, remap, stem_widths, union  # noqa: E402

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


def test_dotted_i_forms_take_the_wedge(style):
    """į, the Turkish i and the i alternates are composed from a dotless i and the dot accent: their dot is
    i's wedge as well (it was the round accent), at i's height; the ogonek stays."""
    _, _, own, _, dys = style
    top = lambda n: max(D.dynamics.components(dys[n].path), key=lambda c: bounds(c)[1])  # noqa: E731
    wedge = top("i")
    forms = [n for n in own if n.split(".")[0] in ("iogonek", "i") and n not in ("i", "i.salt_low")]
    assert {"iogonek", "i.loclTRK", "i.cv03", "iogonek.cv03"} <= set(forms)
    for n in forms:
        dot = top(n)
        assert abs(dot.area) == pytest.approx(abs(wedge.area), rel=0.01), n
        assert bounds(dot)[1] == pytest.approx(bounds(wedge)[1], abs=1), n
        a, b = topology.of_path(dys[n].path), topology.of_path(own[n].path)
        assert a == b or n.startswith("iogonek") and a == (b[0] - 1, b[1]), (n, a, b)  # the ogonek may join its foot


def test_raised_glyphs_stay_raised(style):
    """Superiors, ordinals, the spacing circumflex and caron, the x between figures: the flat foot cuts their
    round bottom but no longer stands them on the baseline."""
    _, _, own, _, dys = style
    for n in ("ordfeminine", "ordmasculine", "uni00B9", "uni00B2", "uni00B3", "uni2074", "circumflex", "caron",
              "x.multiply", "x.multiply.tosf"):
        assert dys[n].bounds[1] > 0.8 * own[n].bounds[1] > D.RAISED, (n, dys[n].bounds, own[n].bounds)


def test_fraction_counters_follow_the_weight(style):
    """¼ ¾: the 4's counter keeps at least NO_COUNTER of the same-weight flat glyph's and is smaller than the
    lighter source's (Bold kept SemiBold's ungrown 4, more open than SemiBold's own: audit 'starved')."""
    w, it, own, _, dys = style
    lite, k = base_of(it)(C.DYS_SRC[w]), C.DYS_SIZE ** 2
    for n in ("onequarter", "threequarters"):
        (h,), (a,), (b,) = D._hole_areas(dys[n].path), D._hole_areas(own[n].path), D._hole_areas(lite[n].path)
        assert D.NO_COUNTER * a * k <= h < 0.98 * b * k, (n, h, a, b)


def test_cedilla_and_ogonek_full_weight(style):
    """The spacing cedilla's hook closed a pocket under the weight at Regular and Medium, so it fell back to a
    lighter growth there and lost ink with weight (Regular to Medium 0.87). It grows as the tops do now (hooked)."""
    _, _, _, _, dys = style
    assert "cedilla" not in D.FELL and "ogonek" not in D.FELL, D.FELL
    assert topology.of_path(dys["cedilla"].path) == (1, 0)


def test_tabular_figures_share_one_width(style):
    """zero.tf is narrowed and dotted like zero but keeps the advance of one.tf-nine.tf, so tnum gives one figure
    width (Regular: 673 against 728); its ink sits in the middle."""
    _, it, _, _, dys = style
    tf = [f"{d}.tf" for d in ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")]
    advs = [dys[n].adv for n in tf]
    assert len(set(advs)) == 1, dict(zip(tf, advs))  # exactly: 752.49 and 752.50 round apart on the masters
    if not it:
        x0, _, x1, _ = dys["zero.tf"].bounds
        assert abs((x0 + x1) / 2 - dys["zero.tf"].adv / 2) < 5


def test_small_letters_have_no_thin_top(style):
    """marks.letter: the Dyslexic thin top, 0.55 x the top stem (27 units at Light), is grown up to the accents' stroke,
    so the combining small letters keep no sliver the audit's opening removes (ͩ at Light: spike 0.161)."""
    from pathops import PathOpsError
    from pipeline import marks
    from pipeline.geom import clean, embolden, thin, translate
    _, it, _, _, dys = style
    out, _ = marks.add_missing(dys, False, it)
    mac = out["uni0304"].path
    r = 0.4 * (bounds(mac)[3] - bounds(mac)[1])  # (an opening by r keeps every stroke over 0.8 x the accents' stroke)

    def kept(p):  # the median of five: skia fails one of these openings now and then (ͭ Regular: 0.60, ͣ 1.20)
        got = []
        for k, dx, dy in ((1, 0, 0), (0.97, 0.013, 0.007), (1.02, 0.3, 0.2), (0.95, -0.21, 0.11), (0.99, 0.5, 0.4)):
            q = translate(p, dx, dy)
            try:
                got.append(abs(clean(embolden(thin(q, r * k), r * k)).area) / abs(q.area))
            except PathOpsError:
                pass
        return sorted(got)[len(got) // 2]
    for u in (0x367, 0x369, 0x36A, 0x36D):
        k = kept(clean(out[f"uni{u:04X}"].path))
        assert k > 0.99, (chr(u), round(k, 3))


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
            # East Asian wide characters take two cells, as terminals lay them out
            wide = lambda g: any(unicodedata.east_asian_width(chr(u)) in "WF" for u in g.unicodes)  # noqa: E731
            bad = [n for n, g in gs.items() if g.adv != (0 if g.mark else C.MONO_ADV * (2 if wide(g) else 1))]
            assert not bad, bad[:10]


def test_like_pieces_grow_alike():
    """„ “ « … : ballast_apart has one piece grow in full and the others give way; from Medium „ was one quote and a
    bitten one. The pieces start further apart instead."""
    grow = lambda c: embolden(c, 20)  # noqa: E731
    q = D.twins_apart(union(rect(0, 0, 120, 200), rect(130, 0, 250, 200)), grow, 20)
    a, b = sorted(c.bounds for c in q.contours)
    assert b[0] - a[2] >= 20 + 2 * 20 - 5  # room for both to grow, and the gap
    colon = union(rect(0, 0, 120, 120), rect(0, 130, 120, 250))
    assert D.twins_apart(colon, grow, 20) is colon  # one over the other: left as it is


def test_hooks_stay_open(style):
    """The cedilla and the ogonek hang from a heavy foot but do not take its growth: ç Ş were a blob under the letter from
    Regular up, ą Ę from SemiBold. g's tail shut on its bowl from Medium up, the two bars of € ¥ were one at Bold."""
    w, it, _, _, dys = style
    top, foot = (v * C.DYS_SIZE for v in C.DYS_STEMS[w])
    for ch in "çşÇŞąęĄĘ":
        hook = intersect(up(dys, ch, it), rect(-5000, -5000, 5000, -40))
        assert comicify.thickest(hook) < 1.15 * top, (ch, w, comicify.thickest(hook))
    assert comicify.thickest(up(dys, "g", it)) < 1.35 * foot
    lite = base_of(it)(C.DYS_SRC[w])
    for ch in "€¥":
        assert comicify.shut(up(lite, ch, it), up(dys, ch, it), False) < 4, ch


def test_pairs_stand_apart_before_spacing(style):
    """„ got its white from unweld, after the advance was set (Regular 558 for 418 of ink, Medium 601 for 412); the M of ™
    moved off the T before the growth and took the space beside it; ы's second stroke gave way to the bowl (a bite at Bold)."""
    from pipeline import unweld
    w, it, own, _, dys = style
    for ch in "„“":
        q = unweld.nudge(dys[dys.by_unicode()[ord(ch)]].path)
        assert q is None or max(abs(x - y) for x, y in zip(q.bounds, dys[dys.by_unicode()[ord(ch)]].path.bounds)) < 12, (ch, w)  # (slanted, it measures a little more)
    x0, _, x1, _ = bounds(up(dys, "™", False))
    if not it:
        assert 40 < x0 and 40 < dys["trademark"].adv - x1, (w, x0, x1, dys["trademark"].adv)
    a, b = sorted(sans.components(up(dys, "ы", it)), key=lambda c: bounds(c)[0])
    h = bounds(b)[3]
    edge = [D._hruns(b, f * h)[0][0] for f in (0.6, 0.45, 0.3, 0.15)]
    assert all(q <= p + 4 for p, q in zip(edge, edge[1:])), (w, edge)  # the left edge only widens towards the foot


def test_outlines_take_the_refit(style):
    """skia lost a slab of the shape the smooth wedge is checked against: Regular O U a d and Bold O G d were drawn in level
    bands instead, whose steps the curve refit refuses."""
    from pipeline import polish
    w, _, _, _, dys = style
    for ch in "OUGSadoc":
        rep = {}
        polish.polish_path(dys[dys.by_unicode()[ord(ch)]].path, report=rep)
        assert rep["how"] in ("refit", "retried"), (ch, w, rep)


def test_twin_marks_are_whole_and_alike(style):
    """The growth of one dot of Ä was cut back to keep clear of the other (a bite, from Medium up), and at Regular the left
    stroke of Ő was flared, the right one not (229 and 216 units high for a limit of 227)."""
    w, it, _, _, dys = style
    for ch in "ÄÖÜŸŐŰäöű":
        a, b = sorted(sans.components(up(dys, ch, it)), key=lambda c: -bounds(c)[1])[:2]
        assert abs(D.area(a) / D.area(b) - 1) < 0.06, (ch, w, D.area(a), D.area(b))
