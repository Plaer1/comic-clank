"""S7: Comic Clank Mono fitting, straight from family.build (no fontmake)."""
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config as C, family, mono  # noqa: E402
from pipeline.geom import bounds, stem_widths  # noqa: E402

CELL_FIXED = (".liga", ".spacer", ".seq")


@lru_cache(maxsize=None)
def built(fam="Mono", it=False):
    return family.build(fam, "Regular", it)


def g(gs, ch):
    return gs[gs.by_unicode()[ord(ch)]]


@pytest.mark.parametrize("it", [False, True])
def test_advances(it):
    gs = built("Mono", it)
    bad = [n for n, x in gs.items() if x.adv != (0 if x.mark else C.MONO_ADV)]
    assert not bad, bad[:10]


@pytest.mark.parametrize("it", [False, True])
def test_no_ink_spill(it):
    gs = built("Mono", it)
    ink = mono._Fitter(gs, 0, mono._italic_tan(gs), False).ink  # italics judged deslanted
    spill = [n for n, x in gs.items() if not x.mark and x.origin != "fira"
             and not any(t in n for t in CELL_FIXED)
             and (ink(x.path)[0] < -20.5 or ink(x.path)[2] > 620.5)]
    assert not spill, spill[:10]


def test_condensed_stems_kept():
    gs, tgt = built(), mono.target_stem("Regular", False)
    for ch, y in (("m", 300), ("M", 380)):
        runs = stem_widths(g(gs, ch).path, y)
        assert len(runs) >= 3
        assert all(abs(r - tgt) / tgt < 0.10 for r in runs[1:]), (ch, runs)  # first run = bottom-weighted join
        assert abs(min(runs) - tgt) / tgt < 0.05, (ch, runs)


def test_mono_forms():
    gs = built()
    for ch in "ilrj":
        x0, _, x1, _ = bounds(g(gs, ch).path)
        assert x1 - x0 > 250, ch  # flag/foot spread across the cell
    # accented i keeps the base's stem position
    i, ia = g(gs, "i"), g(gs, "í")
    assert bounds(i.path)[1] == pytest.approx(bounds(ia.path)[1], abs=1)
    assert stem_widths(i.path, 250) == pytest.approx(stem_widths(ia.path, 250), abs=1)


def test_fira_cells_untouched():
    gs, base = built(), family._base("Regular", False, False)
    for n, x in gs.items():
        if x.origin == "fira" and base[n].adv == C.MONO_ADV:
            assert x.path is base[n].path, n


def test_input_not_mutated():
    base = family._base("Regular", False, False)
    before = {n: (x.adv, x.path) for n, x in base.items()}
    mono.monospace(base, "Regular", False)
    assert all(base[n].adv == a and base[n].path is p for n, (a, p) in before.items())
