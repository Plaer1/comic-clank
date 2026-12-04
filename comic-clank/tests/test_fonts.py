"""Checks on built fonts (build/fonts): coverage, widths, and the release gates.
Skips when nothing is built. The two slow gates (ttx round trip, fontbakery) run on the Regular
and variable fonts of each family; CC_RELEASE=1 runs them on every file (`make release-check`)."""
import json
import os
import shutil
import subprocess
import unicodedata
from pathlib import Path

import pytest
import ufoLib2
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.areaPen import AreaPen
from fontTools.ttLib import TTFont

from pipeline import assemble, config as C

ROOT = Path(__file__).resolve().parent.parent
BUILD = Path(os.environ.get("CC_BUILD_DIR", ROOT / "build"))
ALL = sorted(p for x in ("ttf", "otf") for p in (BUILD / "fonts").glob(f"*/*.{x}"))
VARS = [p for p in ALL if "[wght]" in p.name]
STATICS = [p for p in ALL if p not in VARS]
FONTS = [p for p in ALL if p.suffix == ".ttf"]  # one of each: the variable fonts and the static TTFs
SLOW = ALL if os.environ.get("CC_RELEASE") else [p for p in ALL if p in VARS or p.stem.endswith("-Regular")]
UP = ROOT / "sources" / "upstream"
VARIATION_TABLES = ("fvar", "gvar", "avar", "cvar", "STAT", "HVAR", "VVAR", "MVAR", "CFF2")
UPSTREAM_NAMES = ("OpenDyslexic", "Comic Sans", "Comic Neue", "Fira")
ids = lambda p: p.name  # noqa: E731


@pytest.fixture(scope="session")
def required_cmap():
    fira = set(TTFont(UP / "fira-code" / "FiraCode-VF.ttf").getBestCmap())
    neue = set(TTFont(UP / "comic-neue" / "ComicNeue-Regular.otf").getBestCmap())
    return fira | neue


pytestmark = pytest.mark.skipif(not ALL, reason="no built fonts; run make build")


def _style(path):
    """(family key, weight or None for a variable font, italic) from a file in build/fonts/<family key>/."""
    fam, italic = path.parent.name, "Italic" in path.stem
    if path in VARS:
        return fam, None, italic
    word = path.stem.split("-")[-1].removesuffix("Italic") or "Regular"
    return fam, word, italic


@pytest.mark.parametrize("path", FONTS, ids=ids)
def test_coverage(path, required_cmap):
    missing = required_cmap - set(TTFont(path).getBestCmap())
    assert not missing, f"{len(missing)} missing, e.g. {sorted(hex(u) for u in missing)[:10]}"


# Every character of the owner's test text (2026-11-28): zalgo stacks, symbols, kana, Hangul, Yi, Tibetan,
# Indic and Arabic marks. The ones no upstream has are drawn by pipeline/drawn.
OWNER_TEXT = (
    " \u0022()*+,-./0123456789:ACIJKLOPRST\u005C_cdefghilmnoprstuvwy|\u00A8\u00A9\u00B0\u00B4\u00B7\u00B8"
    "\u019F\u01AA\u022F\u0277\u0283\u0285\u02CA\u02D3\u02DA\u0300\u0301\u0302\u0304\u0305\u0306\u0308"
    "\u0309\u030A\u030B\u030C\u030D\u030E\u030F\u0310\u0311\u0312\u0313\u0314\u0315\u0316\u0317\u0318"
    "\u0319\u031A\u031B\u031C\u031D\u031E\u031F\u0320\u0321\u0322\u0323\u0324\u0325\u0326\u0327\u0328"
    "\u0329\u032A\u032B\u032C\u032D\u032E\u032F\u0330\u0331\u0332\u0333\u0334\u0335\u0336\u0337\u0338"
    "\u0339\u033A\u033B\u033C\u033D\u033E\u033F\u0342\u0345\u0346\u0347\u0348\u0349\u034A\u034B\u034C"
    "\u034D\u034E\u0350\u0351\u0352\u0353\u0354\u0355\u0356\u0357\u0358\u0359\u035A\u035B\u035C\u035D"
    "\u035E\u0361\u0362\u03A6\u0449\u0488\u0489\u053E\u0616\u061E\u0650\u0651\u0652\u0653\u0654\u0655"
    "\u0942\u0943\u09E2\u09E3\u0A42\u0B87\u0C20\u0C40\u0CC3\u0EB6\u0EBB\u0F0E\u0F2D\u0F3C\u0F3D\u0F64"
    "\u0F65\u0F6C\u0F72\u0F7D\u0F80\u0FC0\u0FC3\u10D0\u10DA\u1368\u1557\u1D17\u1DC0\u1F34\u2022\u204E"
    "\u207E\u208A\u20DB\u20DD\u2117\u2193\u2237\u2280\u2281\u2296\u25B3\u25C9\u25CF\u25D6\u25D7\u25DE"
    "\u25DF\u2606\u263C\u2661\u2727\u2741\u274D\u275D\u2981\u3002\u309C\u30CE\u30FB\u3147\u314D\uA1AD"
    "\uA242\uA27A\uA411\uA4A1"
)

# 1.0.1 (2026-12-04): every character of the owner's "(\u256F\u00B0\u25A1\u00B0\uFF09\u256F\uFE35 \u253B\u2501\u253B \u0361\u00B0 \u035C\u0296 \u0361\u00B0)\u0295\u00B7\u1D25\u00B7 \u0294\u0D9E", the suits, code page 437's
# \u203C \u21A8 \u221F \u25D8, and the characters of classic text faces: \u00AF\_(\u30C4)_/\u00AF \u0CA0_\u0CA0 (\u30CE\u0CA0\u76CA\u0CA0)\u30CE\u5F61\u253B\u2501\u253B \u0CA5_\u0CA5 \u0298\u203F\u0298 \u1555( \u141B )\u1557 \u0F3C \u3064 \u25D5_\u25D5 \u0F3D\u3064
# (\u3065\uFF61\u25D5\u203F\u203F\u25D5\uFF61)\u3065 (\u3063\u25D4\u25E1\u25D4)\u3063 \u0669(\u25D5\u203F\u25D5)\u06F6 (\u261E\uFF9F\u30EE\uFF9F)\u261E \u261C(\uFF9F\u30EE\uFF9F\u261C) (\u0E07'\u0300-'\u0301)\u0E07 \u30FD(\u00B0\u3007\u00B0)\uFF89 \u2299\uFE4F\u2299 (\u1D54\u1D25\u1D54)
OWNER_FACES = (
    " '()-/\u005C_\u00AF\u00B0\u00B7\u0294\u0295\u0296\u0298\u0300\u0301\u035C\u0361\u0669\u06F6"
    "\u0CA0\u0CA5\u0D9E\u0E07\u0F3C\u0F3D\u141B\u1555\u1557\u1D25\u1D54\u203C\u203F\u21A8\u221F\u2299"
    "\u2501\u253B\u256F\u25A1\u25D4\u25D5\u25D8\u25E1\u261C\u261E\u2660\u2661\u2662\u2663\u2664\u2665"
    "\u2666\u2667\u3007\u3063\u3064\u3065\u30C4\u30CE\u30EE\u30FD\u5F61\u76CA\uFE35\uFE4F\uFF09\uFF61"
    "\uFF89\uFF9F"
)


@pytest.mark.parametrize("path", FONTS, ids=ids)
def test_owner_text(path):
    from pipeline import drawn
    want = {u for u in map(ord, OWNER_TEXT + OWNER_FACES)} | set(drawn.recipes())
    missing = want - set(TTFont(path).getBestCmap())
    assert not missing, f"{len(missing)} missing: {' '.join(f'U+{u:04X}' for u in sorted(missing)[:20])}"


@pytest.mark.parametrize("path", [p for p in ALL if "Mono" in p.stem], ids=ids)
def test_mono_widths(path):
    f = TTFont(path)
    # East Asian wide characters take two cells, as terminals lay them out
    wide = {n for u, n in f.getBestCmap().items() if unicodedata.east_asian_width(chr(u)) in "WF"}
    widths = {w for n, (w, _) in f["hmtx"].metrics.items() if w and n not in wide}
    assert widths == {600}, f"non-600 advances: {sorted(widths - {600})[:10]}"
    bad = {n: f["hmtx"][n][0] for n in wide if f["hmtx"][n][0] != 1200}
    assert not bad, f"wide glyphs not two cells: {sorted(bad.items())[:10]}"
    if "HVAR" in f:  # variable: no advance may move along the axis
        store = f["HVAR"].table.VarStore
        assert not any(d for data in store.VarData for row in data.Item for d in row), "advance deltas in a mono font"


# Mistakes the 2026-11-29 audit found by comparing styles and character sets (each was in every font).

@pytest.mark.parametrize("path", FONTS, ids=ids)
def test_case_pairs(path):
    """Every cased letter has its other case (fontbakery case_mapping): CSS text-transform and caseless
    search need it. Ḿ was in the italics only; ʃ ȯ Ɵ Ծ ა ლ had no partner."""
    cmap = set(TTFont(path).getBestCmap())
    missing = {(u, ord(t)) for u in cmap for t in (chr(u).upper(), chr(u).lower()) if len(t) == 1 and ord(t) != u and ord(t) not in cmap}
    assert not missing, sorted(f"U+{u:04X} lacks U+{t:04X}" for u, t in missing)[:20]


@pytest.mark.parametrize("path", FONTS, ids=ids)
def test_superscripts_line_up(path):
    """One superscript system: Comic Neue's ¹²³⁴ stood 120-180 units above Fira's ⁰⁵⁶⁷⁸⁹ (and ⁺⁻ⁿ),
    and on the baseline in the Dyslexic families."""
    f = TTFont(path)
    glyphs, cmap = f.getGlyphSet(), f.getBestCmap()
    boxes = {c: _shape(glyphs[cmap[ord(c)]], glyphs)[0] for c in "⁰¹²³⁴⁵⁶⁷⁸⁹"}
    for i, edge in ((1, "bottom"), (3, "top")):
        mid = sorted(b[i] for b in boxes.values())[5]
        off = {c: round(b[i] - mid) for c, b in boxes.items() if abs(b[i] - mid) > 25}
        assert not off, f"{edge} off the others by: {off}"


@pytest.mark.parametrize("path", [p for p in FONTS if "Mono" not in p.stem], ids=ids)
def test_tabular_figures(path):
    """tnum gives 0-9 and the figure space one width (the .tf figures were there; tnum reached only the
    figure space, and that took the word space's width)."""
    import uharfbuzz as hb
    font = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
    buf = hb.Buffer()
    buf.add_str("0123456789\u2007")
    buf.guess_segment_properties()
    hb.shape(font, buf, {"tnum": True})
    assert len({p.x_advance for p in buf.glyph_positions}) == 1


@pytest.mark.parametrize("path", [p for p in FONTS if "Mono" not in p.stem], ids=ids)
def test_numero_keeps_its_form(path):
    """№ is N, a raised o and a bar (three pieces), not the letters "No" (its NFKC form)."""
    import pathops
    f = TTFont(path)
    ink = pathops.Path()
    f.getGlyphSet()[f.getBestCmap()[0x2116]].draw(ink.getPen())
    ink.simplify()
    assert sum(1 for c in ink.contours if not c.clockwise) >= 3


# (glyph, the glyph Fira mirrors to make it, axis). The first three are rebuilt from Comic Neue's slanted
# letters; the rest are Fira's own drawings, slanted as a whole, and show what right looks like.
FLIPPED = [("∀", "A", "v"), ("∃", "E", "h"), ("␦", "?", "h"), ("∋", "∈", "h"), ("⊃", "⊂", "h"), ("∨", "∧", "v"), ("⟩", "⟨", "h")]


@pytest.mark.parametrize("path", [p for p in FONTS if "Italic" in p.stem], ids=ids)
def test_italic_flips_lean_forward(path):
    """A mirrored part is mirrored upright and slanted again, so it leans like the rest; mirrored after
    the slant it leaned backwards (∀ ∃ ␦ in every italic). The glyph must match the first construction
    from its italic source better than the second."""
    import math
    import pathops
    t = math.tan(math.radians(-C.ITALIC_ANGLE))
    f = TTFont(path)
    glyphs, cmap = f.getGlyphSet(), f.getBestCmap()

    def ink(ch, *fns):
        p = pathops.Path()
        glyphs[cmap[ord(ch)]].draw(p.getPen())
        p.simplify()
        for fn in fns:
            q = pathops.Path()
            p.draw(_Shift(q.getPen(), fn))
            p = q
        x0, y0, x1, y1 = p.bounds
        q = pathops.Path()
        p.draw(_Shift(q.getPen(), lambda x, y: (x - (x0 + x1) / 2, y - (y0 + y1) / 2)))
        return q

    def iou(a, b):
        both = pathops.op(a, b, pathops.PathOp.INTERSECTION).area
        return abs(both) / abs(pathops.op(a, b, pathops.PathOp.UNION).area)

    back = []
    for ch, src, axis in FLIPPED:
        flip = (lambda x, y: (-x, y)) if axis == "h" else (lambda x, y: (x, -y))
        upright_first = ink(src, lambda x, y: (x - y * t, y), flip, lambda x, y: (x + y * t, y))
        if iou(ink(ch), ink(src, flip)) > iou(ink(ch), upright_first):
            back.append(ch)
    assert not back, f"lean backwards: {' '.join(back)}"


class _Shift:
    """Pen filter: every point through fn(x, y)."""
    def __init__(self, pen, fn):
        self.pen, self.fn = pen, fn

    def moveTo(self, p): self.pen.moveTo(self.fn(*p))
    def lineTo(self, p): self.pen.lineTo(self.fn(*p))
    def curveTo(self, *ps): self.pen.curveTo(*(self.fn(*p) for p in ps))
    def qCurveTo(self, *ps): self.pen.qCurveTo(*(self.fn(*p) if p is not None else None for p in ps))
    def closePath(self): self.pen.closePath()
    def endPath(self): self.pen.endPath()


@pytest.mark.parametrize("path", ALL, ids=ids)
def test_names(path):
    """Licence and naming gate: upstream copyright lines stay in ID 0, OFL notice and URL in 13/14,
    no trademark record, no upstream family name in any other record, version from pyproject."""
    f = TTFont(path)
    name = f["name"]
    fam, weight, italic = _style(path)
    for line in ("The Comic Neue Project Authors", "The Fira Code Project Authors", "Abbie Gonzalez"):
        assert line in name.getDebugName(0)
    assert "SIL Open Font License" in name.getDebugName(13)
    assert name.getDebugName(14) == "https://openfontlicense.org"
    assert not [r for r in name.names if r.nameID == 7], "trademark record"
    for r in name.names:
        if r.nameID != 0:
            assert not [bad for bad in UPSTREAM_NAMES if bad in str(r)], (r.nameID, str(r))
    family = C.FAMILIES[fam]["name"]
    linked = weight in (None, "Regular", "Bold")  # None: a variable font
    assert name.getDebugName(1) == (family if linked else assemble.legacy_family(family, weight))
    assert len(name.getDebugName(1)) <= 31
    assert (name.getDebugName(16) or name.getDebugName(1)) == family  # one family in the font menu, for every weight
    assert name.getDebugName(5) == "Version %d.%03d" % C.VERSION
    assert name.getDebugName(6) == C.file_stem(fam, weight or "Regular", italic)
    if weight:
        assert name.getDebugName(2) == (C.style_name(weight, italic) if linked else "Italic" if italic else "Regular")
        assert (name.getDebugName(17) or name.getDebugName(2)) == C.style_name(weight, italic)
        assert f["OS/2"].usWeightClass == C.WEIGHTS[weight]
    assert f["OS/2"].achVendID == "CLNK" and f["OS/2"].fsType == 0


@pytest.mark.parametrize("path", ALL, ids=ids)
def test_win_metrics_cover_glyphs(path):
    f = TTFont(path)
    assert f["OS/2"].usWinAscent >= f["head"].yMax and f["OS/2"].usWinDescent >= -f["head"].yMin
    assert (f["hhea"].ascent, f["hhea"].descent, f["OS/2"].sTypoAscender, f["OS/2"].sTypoDescender) == (
        C.ASCENT, C.DESCENT, C.ASCENT, C.DESCENT)


@pytest.mark.parametrize("path", STATICS, ids=ids)
def test_static_has_no_variation_tables(path):
    assert not [t for t in VARIATION_TABLES if t in TTFont(path)]


@pytest.mark.parametrize("path", VARS, ids=ids)
def test_variable_tables(path):
    f = TTFont(path)
    name, italic = f["name"].getDebugName, "Italic" in path.stem
    assert all(t in f for t in ("fvar", "STAT", "gvar", "HVAR"))
    assert [(a.axisTag, a.minValue, a.defaultValue, a.maxValue) for a in f["fvar"].axes] == [("wght", 300, 400, 700)]
    assert [(name(i.subfamilyNameID), i.coordinates["wght"]) for i in f["fvar"].instances] == [
        (C.style_name(w, italic), v) for w, v in C.WEIGHTS.items()]
    stat = f["STAT"].table
    axes = [a.AxisTag for a in stat.DesignAxisRecord.Axis]
    values = {(axes[v.AxisIndex], v.Value): name(v.ValueNameID) for v in stat.AxisValueArray.AxisValue}
    assert values == {**{("wght", v): w for w, v in C.WEIGHTS.items()}, ("ital", int(italic)): "Italic" if italic else "Roman"}
    assert "fpgm" not in f  # unhinted: the autohinters do not do variable fonts


def _shape(glyph, glyphs=None):
    """(bounds, signed area) of a glyph."""
    box, area = BoundsPen(glyphs), AreaPen(glyphs)
    glyph.draw(box)
    glyph.draw(area)
    return box.bounds or (0, 0, 0, 0), area.value


def _differs(a, b, units):
    """Two outlines of one drawing: the same extent within `units`, the same ink within a strip that wide
    along the edges (rounding, cubic to quadratic curves, dust contours dropped by the compile)."""
    (box_a, area_a), (box_b, area_b) = a, b
    edge = 2 * (box_a[2] - box_a[0] + box_a[3] - box_a[1])
    return any(abs(x - y) > units for x, y in zip(box_a, box_b)) or abs(abs(area_a) - abs(area_b)) > pipeline_dust + units * edge


pipeline_dust = 30  # pipeline/dust.py AREA: contours the compile drops


@pytest.mark.parametrize("path", STATICS, ids=ids)
def test_static_equals_its_master(path):
    """No static font is an interpolation, and none is redrawn: each is compiled from its own master
    as the pipeline drew it (build/masters/static)."""
    fam, weight, italic = _style(path)
    ufo = BUILD / "masters" / "static" / f"{C.file_stem(fam, weight, italic)}.ufo"
    if not ufo.exists():
        pytest.skip("no master UFO beside the fonts")
    master, f = ufoLib2.Font.open(ufo), TTFont(path)
    glyphs = f.getGlyphSet()
    assert set(master.keys()) == set(glyphs.keys())
    off = [n for n in master.keys() if master[n].width != f["hmtx"][n][0] or _differs(_shape(master[n]), _shape(glyphs[n], glyphs), 1)]
    assert not off, f"{len(off)} glyphs differ from the master, e.g. {off[:10]}"


@pytest.mark.parametrize("path", VARS, ids=ids)
def test_variable_is_its_masters_at_their_weights(path):
    """At 300, 400, 500, 600 and 700 the variable font draws what that weight's master draws (a unit of
    rounding in the deltas). No glyph is switched along the axis."""
    fam, _, italic = _style(path)
    f = TTFont(path)
    assert not getattr(f["GSUB"].table, "FeatureVariations", None), "glyphs switch along the axis"
    for weight, value in C.WEIGHTS.items():
        ufo = BUILD / "masters" / f"{C.file_stem(fam, weight, italic)}.ufo"
        if not ufo.exists():
            pytest.skip("no master UFO beside the fonts")
        master, glyphs = ufoLib2.Font.open(ufo), f.getGlyphSet(location={"wght": value})
        off = []
        for n in master.keys():
            g = glyphs[n]
            if abs(master[n].width - g.width) > 1 or _differs(_shape(master[n]), _shape(g, glyphs), 2):
                off.append(n)
        assert not off, f"wght {value}: {len(off)} glyphs differ from the master, e.g. {off[:10]}"


@pytest.mark.parametrize("path", [p for p in STATICS if p.suffix == ".ttf"], ids=ids)
def test_static_against_variable(path):
    """A static font and the variable font at the same weight draw the same, within 2 units, except
    the glyphs compat remade from Regular (listed by the build in build/masters/<variable font>.remade.txt)."""
    fam, weight, italic = _style(path)
    var = path.parent / f"{C.var_stem(fam, italic)}.ttf"
    listed = BUILD / "masters" / f"{C.var_stem(fam, italic)}.remade.txt"
    if not (var.exists() and listed.exists()):
        pytest.skip("no variable font, or no list of remade glyphs, beside the static font")
    f, v = TTFont(path), TTFont(var)
    ours, theirs = f.getGlyphSet(), v.getGlyphSet(location={"wght": C.WEIGHTS[weight]})
    off = {n for n in f.getGlyphOrder() if abs(ours[n].width - theirs[n].width) > 1 or _differs(_shape(ours[n], ours), _shape(theirs[n], theirs), 2)}
    print(f"{path.name}: {len(off)} glyphs differ from the variable font at wght {C.WEIGHTS[weight]}: {' '.join(sorted(off))}")
    assert not off - set(listed.read_text().split()), sorted(off - set(listed.read_text().split()))[:20]


@pytest.mark.parametrize("path", SLOW, ids=ids)
def test_ttx_round_trip(path, tmp_path):
    """dump, compile, dump: the two dumps are equal."""
    def dump(font, out):
        font.saveXML(out)
        return [x for x in out.read_text().splitlines() if "checkSumAdjustment" not in x]
    first = dump(TTFont(path), tmp_path / "a.ttx")
    again = TTFont(recalcTimestamp=False)
    again.importXML(tmp_path / "a.ttx")
    again.save(tmp_path / f"b{path.suffix}")
    assert first == dump(TTFont(tmp_path / f"b{path.suffix}"), tmp_path / "b.ttx")


# fontbakery check-universal FAILs that are decisions, not defects (see .clanker/robonotes/variable/build.md)
KNOWN_FAILS = set()


@pytest.mark.parametrize("path", SLOW, ids=ids)
def test_fontbakery_universal(path, tmp_path):
    if not shutil.which("fontbakery"):
        pytest.skip("fontbakery is not installed: gate NOT RUN")
    report = tmp_path / "fb.json"
    # an italic variable font is checked with its upright one: alone it fails "no matching Roman font"
    roman = [str(path.with_name(path.name.replace("-Italic[", "[")))] if "-Italic[" in path.name else []
    # fontdata_namecheck sends the family name to a web service: never run
    subprocess.run(["fontbakery", "check-universal", "-q", "-x", "fontdata_namecheck", "--json", str(report), str(path), *roman],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800)
    fails = {c["key"][1] for s in json.loads(report.read_text())["sections"] for c in s["checks"] if c["result"] in ("FAIL", "ERROR")}
    if "[" not in path.name:  # the statics carry no STAT table (names 16/17 group them); the check is for STAT families
        fails -= {"<FontBakeryCheck:opentype/STAT/ital_axis>"}
    if path.suffix == ".otf":  # fontbakery 1.1.0 crashes here on CFF (reads glyf); test_mono_widths covers it
        fails -= {"<FontBakeryCheck:opentype/monospace>"}
    if "[" in path.name:  # owner, 2026-11-29: the names stay; family + STAT weight passes 31 characters in the long families
        fails -= {"<FontBakeryCheck:name/family_and_style_max_length>"}
    if "SerifDyslexic" in path.name:  # the same: nameID 1 is the full name abbreviated (assemble.legacy_family), no prefix of it
        fails -= {"<FontBakeryCheck:opentype/name/match_familyname_fullfont>"}
    assert not fails - KNOWN_FAILS, sorted(fails - KNOWN_FAILS)
