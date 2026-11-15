"""Checks on built fonts (build/fonts): coverage, widths, and the release gates.
Skips when nothing is built. The two slow gates (ttx round trip, fontbakery) run on the Regular
and variable fonts of each family; CC_RELEASE=1 runs them on every file (`make release-check`)."""
import json
import os
import shutil
import subprocess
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


@pytest.mark.parametrize("path", [p for p in ALL if "Mono" in p.stem], ids=ids)
def test_mono_widths(path):
    f = TTFont(path)
    widths = {w for n, (w, _) in f["hmtx"].metrics.items() if w}
    assert widths == {600}, f"non-600 advances: {sorted(widths - {600})[:10]}"
    if "HVAR" in f:  # variable: no advance may move along the axis
        store = f["HVAR"].table.VarStore
        assert not any(d for data in store.VarData for row in data.Item for d in row), "advance deltas in a mono font"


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
    subprocess.run(["fontbakery", "check-universal", "-q", "--json", str(report), str(path), *roman],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800)
    fails = {c["key"][1] for s in json.loads(report.read_text())["sections"] for c in s["checks"] if c["result"] in ("FAIL", "ERROR")}
    fails -= {"<FontBakeryCheck:fontdata_namecheck>"}  # asks a web service; crashes (KeyError 'data') when it does not answer: NOT RUN
    if "[" not in path.name:  # the statics carry no STAT table (names 16/17 group them); the check is for STAT families
        fails -= {"<FontBakeryCheck:opentype/STAT/ital_axis>"}
    if path.suffix == ".otf":  # fontbakery 1.1.0 crashes here on CFF (reads glyf); test_mono_widths covers it
        fails -= {"<FontBakeryCheck:opentype/monospace>"}
    assert not fails - KNOWN_FAILS, sorted(fails - KNOWN_FAILS)
