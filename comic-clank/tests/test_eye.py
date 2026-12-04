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


def test_shortcuts_become_eye_glyphs():
    """Compile the liga rules into a minimal font and shape both shortcuts."""
    import uharfbuzz as hb
    from io import BytesIO
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.fontBuilder import FontBuilder
    from fontTools.ttLib.tables._g_l_y_f import Glyph
    from pipeline import glyphs

    gs = eye.add_eye(glyphs.neue("Regular", False), "Sans", "Regular")
    order = [".notdef"] + [n for n in gs if n != ".notdef"]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(gs.by_unicode())
    fb.setupGlyf({n: Glyph() for n in order})
    fb.setupHorizontalMetrics({n: (600, 0) for n in order})
    fb.setupHorizontalHeader()
    fb.setupNameTable({"familyName": "T", "styleName": "R"})
    fb.setupOS2()
    fb.setupPost()
    addOpenTypeFeaturesFromString(fb.font, eye.fea(gs))
    buf = BytesIO()
    fb.font.save(buf)
    font = hb.Font(hb.Face(buf.getvalue()))

    def shape(text):
        b = hb.Buffer()
        b.add_str(text)
        b.guess_segment_properties()
        hb.shape(font, b)
        return [fb.font.getGlyphName(i.codepoint) for i in b.glyph_infos]

    assert shape(":clanker_eyeluminatti:") == ["clank.eye"]
    assert shape(":clanker_eyeluminatti_dark:") == ["clank.eye.solid"]
    assert shape("a:clanker_eyeluminatti:b") == ["a", "clank.eye", "b"]
    assert "clank.eye" not in shape(":clanker:")
