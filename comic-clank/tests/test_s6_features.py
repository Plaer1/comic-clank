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
import math
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import config as C, family, features  # noqa: E402
from pipeline.geom import bounds, is_empty, remap, translate  # noqa: E402

LIGS = ["->", "=>", "!=", "===", "<=>", "www", "0x10", "::", "|>"]
PROSE = "The officer's www.site.com -- is it ok?"


def _hb(tt):
    bio = BytesIO()
    tt.save(bio)
    return hb.Font(hb.Face(hb.Blob(bio.getvalue())))


@lru_cache(maxsize=None)
def built(fam, italic=False, composed=True):
    """composed=False drops every precomposed letter from the cmap, so HarfBuzz must
    shape base + combining mark through GPOS instead of picking the accented glyph."""
    gs = family.build(fam, "Regular", italic)
    fb = FontBuilder(C.UPM, isTTF=True)
    fb.setupGlyphOrder(gs.order)
    fb.setupCharacterMap({u: n for n in gs.order for u in gs[n].unicodes
                          if composed or not unicodedata.decomposition(chr(u))})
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
        assert tags >= fira_tags, fira_tags - tags  # family.build may append more (liga eye shortcuts)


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


# --- R2 marks: GPOS mark/mkmk and the no-GPOS fallback position ---

MARK_FONTS = [("Sans", False), ("Mono", False), ("Dyslexic", False), ("Sans", True), ("Mono", True)]
# base, marks, side. U+0323 (dot below) has no glyph in Fira or Neue, so comma below stands in.
MARK_CASES = [("e", "\u0301", "top"), ("A", "\u0308\u0304", "top"), ("\u043e", "\u0301", "top"),
              ("\u03b1", "\u0301", "top"), ("x", "\u0326", "bottom")]
TAN = math.tan(math.radians(-C.ITALIC_ANGLE))


def upright_box(path, tan, dx=0, dy=0):
    """Ink box of a path moved by (dx, dy), measured with the italic slant taken out."""
    return bounds(remap(translate(path, dx, dy), lambda x, y: (x - y * tan, y)))


def placed(fam, italic, text):
    """[(glyph name, upright ink box where HarfBuzz puts it)] for base + combining marks."""
    tan = TAN if italic else 0.0
    gs, _, f = built(fam, italic, composed=False)
    b = hb.Buffer()
    b.add_str(text)
    b.guess_segment_properties()
    hb.shape(f, b, {})
    assert {i.cluster for i in b.glyph_infos} == {0}, text  # marks stay in the base's cluster
    out, pen = [], 0
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        n = gs.order[i.codepoint]
        out.append((n, upright_box(gs[n].path, tan, pen + p.x_offset, p.y_offset)))
        pen += p.x_advance
    return out


def off_axis(base, mark):
    return (mark[0] + mark[2]) / 2 - (base[0] + base[2]) / 2


@pytest.mark.parametrize("fam,italic", MARK_FONTS)
def test_marks_attach_to_their_base(fam, italic):
    for base, marks, side in MARK_CASES:
        out = placed(fam, italic, base + marks)
        assert len(out) == 1 + len(marks), out
        (_, bb), below = out[0], out[0][1]
        for name, mb in out[1:]:
            # Centred on the base: +-15 upright, +-20 italic (Neue's own italic anchors). Neue's acute
            # stands on its foot and its comma hangs from its head, so their ink centres sit
            # right / left of the centre line (as in Neue's drawn e-acute and s-comma).
            t = 20 if italic else 15
            lo, hi = {"acutecomb": (-t, 50), "uni0326": (-35, t)}.get(name, (-t, t))
            d = off_axis(bb, mb)
            assert lo <= d <= hi, (fam, italic, base, name, round(d))
            if side == "top":
                assert mb[1] >= below[3], (fam, italic, base, name, "collides")  # above base / previous mark
            else:
                assert mb[3] <= bb[1], (fam, italic, base, name, "collides")
            below = mb


@pytest.mark.parametrize("fam,italic", MARK_FONTS)
def test_gpos_marks_match_precomposed_glyphs(fam, italic):
    """base + combining mark through GPOS lands where the drawn accented letter has its accent.
    Lowercase only: Neue's capitals are drawn with the flatter .case accents."""
    gs, tt, _ = built(fam, italic)
    cmap = tt.getBestCmap()
    for base, mark, composed in [("e", "\u0301", "\u00e9"), ("o", "\u0303", "\u00f5"), ("u", "\u030a", "\u016f"),
                                 ("c", "\u0327", "\u00e7"), ("s", "\u0326", "\u0219")]:
        (_, b), (_, m) = placed(fam, italic, base + mark)
        ours = (min(b[0], m[0]), min(b[1], m[1]), max(b[2], m[2]), max(b[3], m[3]))
        want = upright_box(gs[cmap[ord(composed)]].path, TAN if italic else 0.0)
        # x within 20; height within 35 (Dyslexic squeezes the drawn accent closer to its letter)
        assert all(abs(p - q) <= t for p, q, t in zip(ours, want, (20, 35, 20, 35))), (fam, italic, composed, ours, want)


def test_italic_marks_follow_the_slant():
    """Raw (slanted) positions: the italic dieresis moves right with the top of the letter."""
    def lead(italic):  # mark ink centre minus base top anchor's upright position
        gs, _, f = built("Sans", italic, composed=False)
        b = hb.Buffer()
        b.add_str("H\u0308")
        b.guess_segment_properties()
        hb.shape(f, b, {})
        x0, _, x1, _ = bounds(gs["uni0308"].path)
        h0, _, h1, _ = bounds(gs["H"].path)
        return (x0 + x1) / 2 + b.glyph_positions[1].x_offset + b.glyph_positions[0].x_advance - (h0 + h1) / 2
    # the dieresis sits ~420 above the middle of H: tan(12 deg) * 420 = ~90 to the right in italic
    assert abs(lead(False)) <= 15 and 60 <= lead(True) <= 130, (lead(False), lead(True))


@pytest.mark.parametrize("fam,italic", MARK_FONTS)
def test_marks_sit_over_previous_glyph_without_gpos(fam, italic):
    gs = built(fam, italic)[0]
    marks = [g for g in gs.values() if g.mark and not is_empty(g.path)]
    assert len(marks) >= 30 and all(g.adv == 0 for g in marks)
    cell = C.MONO_ADV if C.FAMILIES[fam]["mono"] else gs["o"].adv
    for g in marks:
        x0, y0, x1, y1 = bounds(g.path)
        cx = (x0 + x1) / 2 - ((y0 + y1) / 2 - C.XH / 2) * (TAN if italic else 0)  # on the upright axis
        if g.name in OFF_CENTRE:
            continue
        if italic:  # the right edge on the upright axis too: the lean of a tall mark (Tibetan ཽ) is not overhang
            x1 = bounds(remap(g.path, lambda x, y: (x - (y - C.XH / 2) * TAN, y)))[2]
        # the mark's attachment point is at -cell/2; its ink centre is near it and left of the origin.
        # An enclosing mark (Me: ҈) surrounds its base, so it reaches past the base's right edge.
        enclosing = any(unicodedata.category(chr(u)) == "Me" for u in g.unicodes)
        assert abs(cx + cell / 2) <= 110 and (x1 <= 100 or enclosing), (g.name, round(cx), round(x1))


# drawn off their attachment point on purpose: marks over two letters (U+035C-0362), "above right"
# marks, the horn and the hooks (attached by a corner)
OFF_CENTRE = {f"uni{u:04X}" for u in [*range(0x35C, 0x363), 0x315, 0x31A, 0x358, 0x31B, 0x321, 0x322]}


def test_mark_features_present_and_classed():
    for fam in ("Sans", "Mono", "Dyslexic"):
        gs, tt, _ = built(fam)
        assert {"mark", "mkmk"} <= {r.FeatureTag for r in tt["GPOS"].table.FeatureList.FeatureRecord}
        classes = tt["GDEF"].table.GlyphClassDef.classDefs
        assert all(classes.get(n) == 3 for n, g in gs.items() if g.mark and not is_empty(g.path))
        cmap = tt.getBestCmap()
        bases = {n for n, c in classes.items() if c == 1}
        for ch in "AZazÅñΑΩαωАЯая":  # Latin, Greek, Cyrillic, caps and lowercase
            assert cmap[ord(ch)] in bases, ch


# --- zalgo: every code point of Combining Diacritical Marks, stacking through mkmk ---

ABOVE = "\u0301\u0308\u0303\u0363\u030a\u0346\u0352\u036b"
BELOW = "\u0323\u0331\u0330\u0325\u032d\u033c\u0347\u0359"
ZALGO = "Z\u0334\u0327\u031b\u0349\u034ea\u0337\u0327\u034dl\u0334\u0355\u035dg\u0336\u0322\u0360o\u0335\u0349\u035d"


@pytest.mark.parametrize("fam,weight,italic", [("Sans", "Regular", False), ("Mono", "Regular", False),
                                               ("Serif", "Regular", True), ("Slab", "Bold", False)])
def test_every_combining_mark_is_encoded(fam, weight, italic):
    gs = family.build(fam, weight, italic)
    cmap = gs.by_unicode()
    assert not [hex(u) for u in range(0x300, 0x370) if u not in cmap]
    new = [g for g in gs.values() if g.origin == "mark"]
    assert len(new) >= 80 and all(g.mark and g.adv == 0 and g.name in gs.order for g in new)
    assert all(not is_empty(g.path) for g in new if g.unicodes != [0x34F])  # CGJ is invisible


@pytest.mark.parametrize("fam", ["Sans", "Mono"])
@pytest.mark.parametrize("base", "aHg\u0436\u03c9")
def test_zalgo_stacks(fam, base):
    gs, tt, f = built(fam, composed=False)
    b = hb.Buffer()
    b.add_str(base + ABOVE + BELOW)
    b.guess_segment_properties()
    hb.shape(f, b, {})
    names = [gs.order[i.codepoint] for i in b.glyph_infos]
    assert ".notdef" not in names and len(names) == 17, names
    pos = b.glyph_positions
    assert names[0] == tt.getBestCmap()[ord(base)] and pos[0].x_advance == round(gs[names[0]].adv)
    assert all(p.x_advance == 0 for p in pos[1:])
    cmap = gs.by_unicode()
    for marks, up in ((ABOVE, True), (BELOW, False)):
        want = [cmap[ord(c)] for c in marks]
        got = [(n, p.y_offset, bounds(gs[n].path)) for n, p in zip(names, pos) if n in want]
        assert [n for n, _, _ in got] == want  # HarfBuzz keeps the typed order within a side
        ys = [y for _, y, _ in got]
        assert all(q > p if up else q < p for p, q in zip(ys, ys[1:])), (base, ys)
        # ink boxes (y only): each mark clears the one before it, and the first clears the letter
        prev = bounds(gs[names[0]].path)
        for n, y, bb in got:
            lo, hi = bb[1] + y, bb[3] + y
            assert (lo >= prev[3] if up else hi <= prev[1]), (fam, base, n, lo, hi, prev)
            prev = (0, lo, 0, hi)


@pytest.mark.parametrize("fam", ["Sans", "Mono"])
def test_zalgo_text_has_every_glyph(fam):
    gs, _, f = built(fam)
    assert ".notdef" not in [n for n, _ in shape(f, gs.order, ZALGO)]


def test_tabular_figures_set_names_and_inkless_marks():
    """tnum reaches Comic Neue's .tf figures (Fira's tnum maps the figure space only); ss01-ss10 carry
    Fira Code's own names; U+034F (no ink, attaches to nothing) is still a GDEF mark."""
    gs, tt, f = built("Sans")
    out = [n for n, _ in shape(f, gs.order, "0123456789", {"tnum": True})]
    assert out == [f"{d}.tf" for d in features.TF_FIGURES] and len({gs[n].adv for n in out}) == 1, out
    params = {r.FeatureTag: r.Feature.FeatureParams for r in tt["GSUB"].table.FeatureList.FeatureRecord}
    names = {t: tt["name"].getDebugName(p.UINameID) for t, p in params.items() if t.startswith("ss") and p}
    assert sorted(names) == [f"ss{i:02d}" for i in range(1, 11)] and names["ss01"] == "Sans serif lowercase r", names
    assert tt["GDEF"].table.GlyphClassDef.classDefs[tt.getBestCmap()[0x34F]] == 3


def test_drawn_letters_kern_and_case_as_their_base():
    """The letters pipeline/drawn adds (ẽ ǹ ɵ Ȯ Ḿ ‐ ...) kern as their base letter, its own pairs included
    (T e is -80 where the T and o groups say -95); Ƒ only on its right side (its hook reaches left).
    case maps ‐ ‑ to the hyphen's case form."""
    from pipeline import proportional as P
    gs, _, f = built("Sans")
    kv, cm = P.kern(gs), gs.by_unicode()
    others = [cm[ord(c)] for c in "TVAYLWPF\"'(-.o"]
    for table, sides in ((P.KERN_AS, (0, 1)), (P.KERN1_AS, (0,))):
        for ch, base in table.items():
            g, b = cm[ord(ch)], cm[ord(base)]
            for o in others:
                if 0 in sides:
                    assert kv(g, o) == kv(b, o), (ch, o)
                if 1 in sides:
                    assert kv(o, g) == kv(o, b), (o, ch)
    assert kv(cm[ord("T")], cm[ord("ẽ")]) == kv(cm[ord("T")], cm[ord("e")]) != 0
    out = [n for n, _ in shape(f, gs.order, "-‐‑", {"case": True})]
    assert out == ["hyphen.case"] * 3, out
