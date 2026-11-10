"""Clank eye glyphs: baked outlines load for every family and weight."""
import pytest

from pipeline import config as C, eye
from pipeline.geom import clean
from pipeline.glyphs import GlyphSet


@pytest.mark.parametrize("family", list(C.FAMILIES))
@pytest.mark.parametrize("weight", list(C.WEIGHTS))
def test_eye_glyphs(family, weight):
    gs = eye.add_eye(GlyphSet(), family, weight)
    for name, code in C.EYE.items():
        g = gs[name]
        assert g.unicodes == [code] and name in gs.order
        x0, y0, x1, y1 = g.path.bounds
        assert -5 <= x0 and x1 <= g.adv + 5 and y0 >= C.DESCENT and y1 <= C.ASCENT
        if C.FAMILIES[family]["mono"]:
            assert g.adv == C.MONO_ADV
        assert abs(g.path.area) <= 1.01 * abs(clean(g.path).area)  # winding agrees with fill
