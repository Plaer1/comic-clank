"""S2: Latin core weight targets and coverage, straight from latin_core (no font build)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import compose, config as C, family, glyphs, sans
from pipeline.geom import stem_widths


def core(w, it=False, dys=False):
    s = C.DYS_DYNAMICS if dys else C.SANS_DYNAMICS
    return sans.latin_core(w, it, s, (C.DYS_EMBOLDEN if dys else C.SANS_EMBOLDEN)[w])


def stem(gs, y):
    return max(stem_widths(gs["l"].path, y))


def holes(p):
    cs = list(p.contours)
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    return sum(abs(c.area) for c in cs if c.clockwise != cw)


def test_regular_matches_mockup():
    gs = core("Regular")
    assert stem(gs, 300) == pytest.approx(72, abs=1.5)
    assert stem(gs, 40) == pytest.approx(86, abs=1.5)


@pytest.mark.parametrize("it", [False, True])
@pytest.mark.parametrize("dys", [False, True])
def test_weights_stay_ordered(it, dys):
    light, bold = core("Light", it, dys), core("Bold", it, dys)
    assert stem(light, 300) > stem(glyphs.neue("Light", it), 300)
    assert stem(bold, 300) > stem(glyphs.neue("Bold", it), 300)
    assert stem(light, 40) > stem(light, 300)  # bottom weighting


def test_bold_dyslexic_counters_open():
    gs, ne = core("Bold", dys=True), glyphs.neue("Bold", False)
    for ch in "oeag":
        assert holes(gs[ch].path) >= 0.6 * holes(ne[ch].path), ch


def test_coverage_and_marks():
    ne, gs = glyphs.neue("Regular", False), core("Regular")
    assert set(gs.by_unicode()) == set(ne.by_unicode())
    for n, g in gs.items():
        if g.mark:
            assert g.adv == 0, n


def test_x_height_lift():
    gs = core("Regular", dys=True)
    xh = sans.xh_for(C.DYS_DYNAMICS)
    assert gs["x"].bounds[3] > xh                   # x rides up to the new x-height
    assert gs["H"].bounds[3] < C.CAP + 30           # caps don't
    assert gs["hyphen"].bounds[3] < C.XH            # punctuation keeps its height


def test_recompose_uses_neue_bases():
    lat = core("Regular")
    gs = compose.recompose(family.merge(glyphs.fira(400.0), lat))
    for n in ("Amacron", "emacron", "uni0123", "Wcircumflex"):
        g, base = gs[n], gs[gs[n].components[0][0]]
        assert g.origin == "built" and g.adv == base.adv, n
        assert g.bounds[0] == pytest.approx(base.bounds[0], abs=1) or g.bounds[0] > base.bounds[0], n
    assert gs["Amacron"].bounds[3] > gs["A"].bounds[3] + 60  # macron sits above the cap


@pytest.mark.parametrize("w", list(C.WEIGHTS))
@pytest.mark.parametrize("it", [False, True])
@pytest.mark.parametrize("dys", [False, True])
def test_bands_grow_sideways_only(w, it, dys):
    """Bottom bands add no depth: only the base embolden may lower a glyph's bottom."""
    gs, ne = core(w, it, dys), glyphs.neue(w, it)
    base = (C.DYS_EMBOLDEN if dys else C.SANS_EMBOLDEN)[w] + 4 * (C.DYS_DYNAMICS if dys else C.SANS_DYNAMICS)
    k = sans.xh_for(C.DYS_DYNAMICS if dys else C.SANS_DYNAMICS) / C.XH  # the lift scales overshoot too
    for ch in "soealH":
        assert gs[ch].bounds[1] >= ne[ch].bounds[1] * k - base - 1, ch


def test_band_profile_has_no_step():
    knots = sans.band_profile(1.0, C.DYS_XH)
    assert all(b[0] > a[0] for a, b in zip(knots, knots[1:]))
    assert knots[-1][1] == 0
