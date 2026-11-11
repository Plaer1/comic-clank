"""S9: Dyslexic letter extras on the s=1 core, glyph level (family._base; no later stage, no font build)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import config as C, dyslexic as D, family, glyphs
from pipeline.geom import bounds


@pytest.fixture(scope="module", params=[("Regular", False), ("Bold", False), ("Light", True)],
                ids=["Regular", "Bold", "LightItalic"])
def style(request):
    w, it = request.param
    core = family._base(w, it, True)
    before = {n: core[n].bounds for n in "dqlnt"}
    return w, it, core, before, D.dyslexify(core, w, it)


def test_all_glyphs_kept(style):
    _, _, core, before, dys = style
    assert set(dys) == set(core) and dys.order == core.order
    assert {n: core[n].bounds for n in before} == before  # input GlyphSet untouched


def test_mirror_pairs_beat_od(style):
    w, it, core, _, dys = style
    od = glyphs.opendyslexic(w, it)
    for a, b, f in (("b", "d", "h"), ("p", "q", "h"), ("n", "u", "r")):
        got = D.pair_diff(dys, a, b, f, it)
        assert got >= D.pair_diff(od, a, b, f, it), (a, b, got)
        assert got > D.pair_diff(core, a, b, f, it) + 0.1, (a, b, got)


def test_thin_extremes_heavier_than_od(style):
    w, it, _, _, dys = style
    od = glyphs.opendyslexic(w, it)
    for ch in "oea":
        cc = D.thin_thick(D._up(dys[dys.by_unicode()[ord(ch)]].path, it))
        ref = D.thin_thick(D._up(od[od.by_unicode()[ord(ch)]].path, it))
        assert cc > ref, (ch, cc, ref)


def test_counters_and_apertures_stay_open(style):
    _, it, core, _, dys = style
    for n in "abdegopq":  # rounding/shrinking keeps every counter and most of its area
        h0, h1 = D.counters(core[n].path), D.counters(dys[n].path)
        assert len(list(h1.contours)) == len(list(h0.contours)), n
        assert D.area(h1) >= (0.5 if n == "e" else 0.75) * D.area(h0), n
    for n in "ces":  # an aperture that closed would add a counter
        assert len(list(D.counters(dys[n].path).contours)) == len(list(D.counters(core[n].path).contours)), n


def test_features_present_and_within_width(style):
    w, it, core, _, dys = style
    st = C.stem(w, True)
    for n in ("d", "q", "l", "t", "n", "dcroat", "lslash", "dcaron", "nacute"):
        assert D.area(dys[n].path) > D.area(core[n].path) + 0.15 * st * st, n  # toe / serif drawn
        assert dys[n].adv >= core[n].adv, n
    for n in ("d", "q", "l", "t", "n"):
        x0, _, x1, _ = bounds(D._up(dys[n].path, it))
        c0, _, c1, _ = bounds(D._up(core[n].path, it))
        assert x1 - x0 <= max(D.MAX_W, c1 - c0 + max(D.SPARE.values()) * st) + 1, n
    # a comma below the stem keeps its room: no toe on t-comma (a toe would add >= 0.15 st^2)
    assert D.area(dys["uni021B"].path) < D.area(core["uni021B"].path) + 0.1 * st * st
    assert len(list(dys["zero"].path.contours)) == 3  # outline, counter, dot
    for n in ("b", "p", "u"):  # the plain partners keep the core's width
        assert dys[n].adv == core[n].adv, n
