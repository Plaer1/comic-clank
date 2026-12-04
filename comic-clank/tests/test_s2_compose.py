"""S2 compose: recomposed glyphs stay in their box; ligatures follow the S6 contract; flipped parts keep the
italic lean."""
import math
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import compose, config as C, family, glyphs, italic, sans, topology
from pipeline.geom import bounds, intersect, is_empty, rect, remap, translate, union
from pipeline.glyphs import GlyphSet

WGHT = {"Light": 300, "Regular": 400, "Bold": 700}


@lru_cache(maxsize=None)
def merged(w, it):
    fira = glyphs.fira(WGHT[w])
    if it:
        fira = italic.italicize(fira)
    return family.merge(fira, sans.latin_core(w, it, C.SANS_DYNAMICS, C.SANS_EMBOLDEN[w]))


@pytest.fixture(scope="module", params=[("Regular", False), ("Bold", True)], ids=lambda p: f"{p[0]}{'It' if p[1] else ''}")
def built(request):
    return compose.recompose(merged(*request.param))


def test_non_ligatures_inside_box(built):
    """Ink within -50..adv+50, beyond whatever the base glyph itself overhangs (italic E, Neue j)."""
    bad = []
    for n, g in built.items():
        if g.origin != "built" or compose._liga_parts(n) or g.adv == 0 or is_empty(g.path):
            continue
        b = built[g.components[0][0]]
        bx0, _, bx1, _ = bounds(translate(b.path, g.components[0][1]))  # where the composite has its base (Ὡ: a unit aside)
        x0, _, x1, _ = g.bounds
        if x0 < -50 - max(0, -bx0) - 0.5 or x1 > g.adv + 50 + max(0, bx1 - b.adv) + 0.5:
            bad.append((n, round(x0), round(x1), round(g.adv)))
    assert not bad, bad[:10]
    for n in ("existential", "uni2426", "uni218A", "uni218B"):
        x0, _, x1, _ = built[n].bounds
        assert -50 <= x0 and x1 <= built[n].adv + 50, n


def test_marks_keep_zero_advance(built):
    for n, g in built.items():
        if g.origin == "built" and glyphs.fira(400.0).get(n) is not None and glyphs.fira(400.0)[n].adv == 0:
            assert g.adv == 0, n


def test_ligatures_follow_s6_contract(built):
    ligs = [n for n, g in built.items() if g.origin == "built" and compose._liga_parts(n)]
    assert "bar_bar_bar.liga" in ligs
    for n in ligs:
        parts = compose._liga_parts(n)
        g = built[n]
        assert g.adv == built[parts[-1]].adv, n
        x0, _, x1, _ = g.bounds
        # each component is centred in its char cell, so it may stick out by half its excess
        # width over the cell (Fira's wide asteriskmath in a Neue asterisk cell)
        cell = min(built[p].adv for p in parts if p in built)
        widest = max(c.bounds[2] - c.bounds[0] for c in (built[k] for k, _, _ in g.components) if not is_empty(c.path))
        tol = 50 + max(0, widest - cell) / 2
        assert x0 >= -sum(built[p].adv for p in parts[:-1]) - tol and x1 <= g.adv + tol, (n, x0, x1)


def _iou(a, b):
    """Shared area over joint area, b moved onto a's ink box centre: same shape, whatever the place."""
    (a0, a1, a2, a3), (b0, b1, b2, b3) = bounds(a), bounds(b)
    b = translate(b, (a0 + a2 - b0 - b2) / 2, (a1 + a3 - b1 - b3) / 2)
    return abs(intersect(a, b).area) / abs(union(a, b).area)


def test_flipped_parts_keep_the_italic_lean(built):
    """∀ ∃ ␦ ̏ ̔ are Fira's flips of our A E ? ̋ ̦ (zero.cv12 keeps Fira's drawing: test_unencoded_parts_follow_fira). An italic part flipped as it is leans
    backwards: in an italic the flip is made on the upright part, which is then slanted again.
    Uprights flip as before. A set italicize made is italic whatever its `l` (the heavy Dyslexic l,
    Medium-Bold Italic, read as upright): an upright stand-in l must not change the flips."""
    slanted = compose._is_italic(built)
    if slanted:
        m = merged("Bold", True)
        plain = GlyphSet(m).copy_meta(m)
        plain["l"] = m["l"].with_(path=rect(100, 0, 180, 700))
        assert compose._is_italic(plain)
        again = compose.recompose(plain)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE))
    for n in ("universal", "existential", "uni2426", "uni030F", "uni0314"):
        g = built[n]
        if slanted:
            assert _iou(g.path, again[n].path) > 0.999, n
        (xx, _), (_, yy) = compose._fira_transforms()[n][0]
        src = built[g.components[0][0]].path
        flip = lambda p: remap(p, lambda x, y: (xx * x, yy * y))  # noqa: E731
        if not slanted:
            assert _iou(g.path, flip(src)) > 0.99, n
            continue
        slanted_flip = remap(flip(remap(src, lambda x, y: (x - y * tan, y))), lambda x, y: (x + y * tan, y))
        right, wrong = _iou(g.path, slanted_flip), _iou(g.path, flip(src))
        assert right > 0.98 and wrong < 0.8, (n, round(right, 3), round(wrong, 3))


def test_unencoded_parts_follow_fira(built):
    """zero.cv12 keeps Fira's slash (Comic Neue's plain 0 in its place lost it). The ogonek of iogonek's
    alternates touches the stem, as Fira's do. `$>` and `<$>` are in one piece at every weight, as Fira's."""
    fira = glyphs.fira(400.0)
    assert topology.of_path(built["zero.cv12"].path) == topology.of_path(fira["zero.cv12"].path)
    for n in ("iogonek.cv03", "iogonek.cv04", "iogonek.cv05", "iogonek.cv06"):
        assert topology.of_path(built[n].path)[0] == 2, (n, topology.of_path(built[n].path))  # dot, stem + ogonek
    for n in ("dollar_greater.liga", "less_dollar_greater.liga"):
        assert topology.of_path(built[n].path)[0] == topology.of_path(fira[n].path)[0], n


def test_anchor_decision_is_one_for_all_weights():
    """Asked per weight, Į's ogonek hung from the foot's right end up to Regular and under its middle from Medium."""
    from pipeline import comicify, family
    for w in ("Regular", "Bold"):
        m = family.merge(comicify.fira_glyphs(w, C.SANS_DYNAMICS, C.stem(w, False)),
                         sans.latin_core(w, False, C.SANS_DYNAMICS, C.SANS_EMBOLDEN[w]))
        out = compose.recompose(m)
        assert bounds(out["Iogonek"].path)[2] > bounds(out["I"].path)[2] + 40, w


def test_polytonic_greek_is_set_from_its_parts(built):
    """ᾳ ᾁ (all their parts Fira's) were drawn whole, ᾲ ᾼ from their parts: the Dyslexic families had a heavy iota under
    the first. ἀ's breathing, set from Neue's comma, had 1.4 times the ink of ἁ's, its mirror image."""
    by = built.by_unicode()
    part = lambda ch, top: max(sans.components(built[by[ord(ch)]].path), key=lambda c: bounds(c)[3 if top else 1] * (1 if top else -1))  # noqa: E731
    iota = [abs(part(ch, False).area) for ch in "ᾳᾁᾲᾴῳ"]  # (under ῃ: η's own descender)
    assert max(iota) < 1.02 * min(iota), [round(v) for v in iota]
    soft, rough = (abs(part(ch, True).area) for ch in "ἀἁ")
    assert 0.95 < soft / rough < 1.05, (soft, rough)


def test_t_comma_hangs_clear_and_t_cedilla_is_t_comma(built):
    """Comic Neue's own comma under T and t stood 3-15 units off the stem (upright Ț, italic Ţ, ţ), which the Dyslexic
    weight turned into a brush; its place is now Fira's, as under Ņ ņ. Ţ ţ are drawn as Ț ț (as Neue's italics)."""
    by = built.by_unicode()
    for ch, base in ("ȚT", "țt", "ŅN", "ņn"):
        g = built[by[ord(ch)]]
        assert g.origin == "built", ch
        comma = min(g.path.contours, key=lambda c: c.bounds[1]).bounds
        assert bounds(built[by[ord(base)]].path)[1] - comma[3] >= 15, ch
    for a, b in ("ŢȚ", "ţț"):
        a, b = built[by[ord(a)]], built[by[ord(b)]]
        assert a.adv == b.adv and bounds(a.path) == bounds(b.path)
