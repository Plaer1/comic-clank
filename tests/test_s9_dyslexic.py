"""S9: Dyslexic shapes, o/e weighting and coverage, from family.build (no font build)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import dyslexic as D, family, glyphs


@pytest.fixture(scope="module", params=[("Regular", False), ("Bold", True)], ids=["Regular", "BoldItalic"])
def style(request):
    w, it = request.param
    base = family._base(w, it, True)
    before = {n: base[n].bounds for n in "dqlnt"}
    dys = family.build("Dyslexic", w, it)
    return w, it, base, before, dys


def test_all_glyphs_kept(style):
    _, _, base, before, dys = style
    assert set(dys) == set(base)
    assert {n: base[n].bounds for n in before} == before  # input GlyphSet untouched


def test_mirror_pairs_distinct(style):
    w, it, _, _, dys = style
    sans = family._base(w, it, False)
    for a, b, f in (("b", "d", "h"), ("p", "q", "h"), ("n", "u", "r")):
        got = D.pair_diff(dys, a, b, f, it)
        assert got > 0.3 and got > D.pair_diff(sans, a, b, f, it) + 0.1, (a, b, got)


def test_thin_extremes_heavier_than_od(style):
    w, it, _, _, dys = style
    od = glyphs.opendyslexic(w, it)
    for ch in "oe":
        cc = D.thin_thick(D._up(dys[dys.by_unicode()[ord(ch)]].path, it))
        ref = D.thin_thick(D._up(od[od.by_unicode()[ord(ch)]].path, it))
        assert cc > ref, (ch, cc, ref)


def test_bottom_heavy(style):
    w, it, _, _, dys = style
    assert D.low_share(dys) > D.low_share(glyphs.opendyslexic(w, it))


def test_features_fit_mono_and_follow_accents(style):
    _, _, base, _, dys = style
    for n in ("d", "q", "l", "t", "n"):
        x0, _, x1, _ = dys[n].bounds
        bx0, _, bx1, _ = base[n].bounds
        assert x1 - x0 <= max(560, bx1 - bx0) + 80, n  # feature adds little width for S7 to condense
        assert dys[n].adv >= base[n].adv, n  # foot/flag got room where it sticks out
    assert len(list(dys["zero"].path.contours)) == 3  # outline, counter, dot
    for acc, b in (("dcaron", "d"), ("nacute", "n"), ("lacute", "l")):  # accents get the feature too
        gain = D.area(dys[acc].path) - D.area(base[acc].path)
        assert gain == pytest.approx(D.area(dys[b].path) - D.area(base[b].path), rel=0.25), acc
