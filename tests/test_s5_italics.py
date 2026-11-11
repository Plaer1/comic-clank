"""S5 italics: fast checks on Sans Regular Italic."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import comicify as K, config as C, dynamics, family, geom, italic as I, sans


@pytest.fixture(scope="module")
def fu():
    return K.fira_glyphs("Regular", C.SANS_DYNAMICS, C.stem("Regular"))


@pytest.fixture(scope="module")
def fi(fu):
    return I.italicize(fu)


@pytest.fixture(scope="module")
def up():
    return family.build("Sans", "Regular", False)


@pytest.fixture(scope="module")
def it():
    return family.build("Sans", "Regular", True)


def test_input_untouched_and_same_glyphs(fu, fi):
    before = {n: g.bounds for n, g in fu.items()}
    I.italicize(fu)
    assert {n: g.bounds for n, g in fu.items()} == before
    assert list(fi) == list(fu) and fi.order == fu.order
    for n in fu:
        assert (fi[n].adv, fi[n].unicodes, fi[n].components, fi[n].origin) == \
               (fu[n].adv, fu[n].unicodes, fu[n].components, fu[n].origin)


def test_weight_inferred(fu):
    assert I._weight(fu) == "Regular"


def test_stem_delta_direction():
    # Neue Italic: Light and Regular lighter than upright, Bold slightly heavier
    assert I.stem_delta("Light") < I.stem_delta("Regular") < 0 < I.stem_delta("Bold")


def test_upright_cells(fu, fi):
    cm = fu.by_unicode()
    for u in (0x250C, 0x2500, 0x2588, 0xE0B0):
        n = cm[u]
        assert n in fi.upright and fi[n].path is fu[n].path, hex(u)
    assert "bar.cv30" in fi.upright


def test_slant(it):
    cm = it.by_unicode()
    for ch in "нпΠΗ":
        assert I.slant_deg(it[cm[ord(ch)]].path) == pytest.approx(-C.ITALIC_ANGLE, abs=0.4), ch  # the cone tapers the stem edge the slant is read from


def test_stem_matches_latin_italic(fu, fi):
    lu = sans.latin_core("Regular", False, C.SANS_DYNAMICS, C.SANS_EMBOLDEN["Regular"])
    li = sans.latin_core("Regular", True, C.SANS_DYNAMICS, C.SANS_EMBOLDEN["Regular"])
    run = lambda gs: max(geom.stem_widths(gs["l"].path, 250))
    assert run(fi) - run(fu) == pytest.approx(run(li) - run(lu), abs=1.0)


def test_seq_runs_join(up, it):
    runs = I.seq_runs(it)
    assert len(runs) >= 10
    for stem, r in runs:
        # ink groups, not contours: the holes between joined bars are contours too
        n_it = len(dynamics.components(I.laid_out(it, r)))
        assert n_it <= len(dynamics.components(I.laid_out(up, r))), stem
