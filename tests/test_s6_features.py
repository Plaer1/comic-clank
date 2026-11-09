"""S6 checks: generated fea compiles against the merged glyph set and shapes like Fira.

Pipeline-level (no fontmake): build the GlyphSet, compile gs.fea with feaLib into a
minimal empty-outline font, shape with HarfBuzz.
"""
from functools import lru_cache

import pytest
import uharfbuzz as hb
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from io import BytesIO
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import config as C, family, features  # noqa: E402

LIGS = ["->", "=>", "!=", "===", "<=>", "www", "0x10", "::", "|>"]
PROSE = "The officer's www.site.com -- is it ok?"


def _hb(tt):
    bio = BytesIO()
    tt.save(bio)
    return hb.Font(hb.Face(hb.Blob(bio.getvalue())))


@lru_cache(maxsize=None)
def built(fam):
    gs = family.build(fam, "Regular", False)
    fb = FontBuilder(C.UPM, isTTF=True)
    fb.setupGlyphOrder(gs.order)
    fb.setupCharacterMap({u: n for n in gs.order for u in gs[n].unicodes})
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({n: empty for n in gs.order})
    fb.setupHorizontalMetrics({n: (round(gs[n].adv), 0) for n in gs.order})
    fb.setupHorizontalHeader()
    fb.setupMaxp()
    addOpenTypeFeaturesFromString(fb.font, gs.fea)
    return gs, fb.font, _hb(fb.font)


def shape(hbfont, order, s, feats=None):
    b = hb.Buffer()
    b.add_str(s)
    b.guess_segment_properties()
    hb.shape(hbfont, b, feats or {})
    return [(order[i.codepoint], i.cluster) for i in b.glyph_infos]


@lru_cache(maxsize=None)
def fira():
    f = TTFont(C.FIRA_VF)
    return f.getGlyphOrder(), _hb(f)


@pytest.mark.parametrize("fam", ["Sans", "Mono"])
def test_ligatures_and_clusters(fam):
    gs, tt, f = built(fam)
    cmap = tt.getBestCmap()
    for s in LIGS:
        out = shape(f, gs.order, s)
        assert [c for _, c in out] == list(range(len(s))), (s, out)  # one glyph per char, clusters intact
        assert any(n != cmap[ord(ch)] for (n, _), ch in zip(out, s)), (s, out)
        assert out == shape(fira()[1], fira()[0], s), s  # same result as Fira Code


@pytest.mark.parametrize("fam", ["Sans", "Mono"])
def test_prose_matches_fira(fam):
    gs, tt, f = built(fam)
    out = shape(f, gs.order, PROSE)
    assert out == shape(fira()[1], fira()[0], PROSE)
    cmap = tt.getBestCmap()
    fired = {n for (n, _), ch in zip(out, PROSE) if n != cmap[ord(ch)]}
    # Fira's own behaviour: www, --, and ffi -> i.salt_low. Nothing else.
    assert fired == {"w.spacer", "w_w_w.liga", "hyphen.spacer", "hyphen_hyphen.liga", "i.salt_low"}, fired


def test_feature_tags_match_fira():
    fira_tags = {r.FeatureTag for r in TTFont(C.FIRA_VF)["GSUB"].table.FeatureList.FeatureRecord}
    for fam in ("Sans", "Mono"):
        tags = {r.FeatureTag for r in built(fam)[1]["GSUB"].table.FeatureList.FeatureRecord}
        assert tags == fira_tags, fira_tags ^ tags


def test_round_trip_on_fira():
    """Fira with its GSUB swapped for our fea shapes like Fira, incl. ss/cv and locl."""
    tt = TTFont(C.FIRA_VF)
    del tt["GSUB"]
    addOpenTypeFeaturesFromString(tt, features.fira_gsub_fea())
    order, orig = fira()
    ours = _hb(tt)
    cases = [(s, {}) for s in LIGS + [PROSE, "<!-- --> ||> ### ___ .. ... 1/2 A:B 0xFF"]]
    cases += [("&@0r$%gaiklg", {t: True}) for t in ("ss01", "ss02", "ss03", "cv01", "cv11", "cv14", "zero", "onum", "sups", "frac", "case")]
    for s, feats in cases:
        assert shape(ours, order, s, feats) == shape(orig, order, s, feats), (s, feats)
    b = hb.Buffer()
    b.add_str("i")
    b.language = "tr"
    b.guess_segment_properties()
    hb.shape(ours, b, {})
    assert order[b.glyph_infos[0].codepoint] == "i.loclTRK"


def test_kerning():
    sans, mono = built("Sans")[0], built("Mono")[0]
    assert not mono.kerning and not mono.groups
    assert len(sans.kerning) > 100
    names = set(sans) | set(sans.groups)
    assert all(a in names and b in names for a, b in sans.kerning)
    assert all(m in sans for v in sans.groups.values() for m in v)


def test_calt_sources_cover_ligature_glyphs():
    src = features.calt_sources()
    assert src["w_w_w.liga"] == "w" and src["w.spacer"] == "w" and src["hyphen_start.seq"] == "hyphen"
    assert src["greater_hyphen_end.seq"] == "greater"
