"""S7: Comic Clank Mono / Dyslexic Mono fitting, on the pre-mono glyph sets (no fontmake)."""
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config as C, dyslexic, family, mono, topology  # noqa: E402
from pipeline.geom import bounds, is_empty, stem_widths  # noqa: E402

CELL_FIXED = (".liga", ".spacer", ".seq")
STYLES = [("Regular", False, False), ("Regular", True, False), ("Bold", False, False), ("Regular", False, True)]


@lru_cache(maxsize=None)
def sets(weight="Regular", it=False, dys=False):
    """(input to the mono stage, its output)."""
    if dys:
        base = dyslexic.dyslexify(lambda w: family._base(w, it, False, True), weight, it)
    else:
        base = family._base(weight, it, False)
    return base, mono.monospace(base, weight, dys)


def g(gs, ch):
    return gs[gs.by_unicode()[ord(ch)]]


def ink_of(base, dys):
    return mono._Fitter(base, 0, mono._italic_tan(base), dys).ink  # italics judged deslanted


@pytest.mark.parametrize("style", STYLES)
def test_advances(style):
    _, gs = sets(*style)
    bad = [n for n, x in gs.items() if x.adv != (0 if x.mark else C.MONO_ADV)]
    assert not bad, bad[:10]


@pytest.mark.parametrize("style", STYLES)
def test_no_ink_spill(style):
    base, gs = sets(*style)
    ink = ink_of(base, style[2])
    spill = [n for n, x in gs.items() if not x.mark and x.origin != "fira" and not is_empty(x.path)
             and not any(t in n for t in CELL_FIXED)
             and (ink(x.path)[0] < -20.5 or ink(x.path)[2] > 620.5)]
    assert not spill, spill[:10]


@pytest.mark.parametrize("style", STYLES)
def test_neighbours_do_not_touch(style):
    base, gs = sets(*style)
    ink = ink_of(base, style[2])
    for a, b in ("ll", "il", "HH", "mm", "MM", "WW", "Il"):
        gap = C.MONO_ADV - ink(g(gs, a).path)[2] + ink(g(gs, b).path)[0]
        assert gap >= 10, (a + b, gap)  # Bold M W w use the cell to 585


def test_regular_condensed_stems_match_sans():
    base, gs = sets()
    for ch, y in (("m", 0.5 * C.xh()), ("M", 0.5 * C.CAP)):
        was, now = stem_widths(g(base, ch).path, y), stem_widths(g(gs, ch).path, y)
        assert len(now) == len(was) >= 3, (ch, now)
        assert all(abs(n - w) / w < 0.06 for n, w in zip(now, was)), (ch, was, now)


def test_bold_outer_stems_full_inner_lighter():
    base, gs = sets("Bold")
    was = sorted(stem_widths(g(base, "M").path, 0.5 * C.CAP))  # stem_widths isn't in x order:
    now = sorted(stem_widths(g(gs, "M").path, 0.5 * C.CAP))    # the two widest runs are the legs
    assert len(now) == 4, now  # legs and both arms still stand apart
    assert all(abs(n - w) / w < 0.08 for n, w in zip(now[2:], was[2:])), (was, now)
    assert all(0.55 * w < n < 0.8 * w for n, w in zip(now[:2], was[:2])), (was, now)
    m_was, m_now = stem_widths(g(base, "m").path, 0.5 * C.xh()), stem_widths(g(gs, "m").path, 0.5 * C.xh())
    assert all(abs(n - w) / w < 0.06 for n, w in zip(m_now, m_was)), (m_was, m_now)  # Bold m fits at full weight


@pytest.mark.parametrize("dys", [False, True])
def test_mono_forms(dys):
    base, gs = sets("Regular", False, dys)
    for ch, grow in (("i", 60), ("l", 60), ("ł", 60), ("r", 20), ("j", -2)):  # j's flag sits over its hook
        x0, _, x1, _ = bounds(g(gs, ch).path)
        bx0, _, bx1, _ = bounds(g(base, ch).path)
        assert x1 - x0 > bx1 - bx0 + grow, ch  # flag/foot spread across the cell
    # accented i keeps the base's stem position
    i, ia = g(gs, "i"), g(gs, "í")
    assert bounds(i.path)[1] == pytest.approx(bounds(ia.path)[1], abs=1)
    assert stem_widths(i.path, 250) == pytest.approx(stem_widths(ia.path, 250), abs=1)


@pytest.mark.parametrize("style", STYLES)
def test_fira_cells_and_marks_untouched(style):
    base, gs = sets(*style)
    weight, _, dys = style
    fitter = mono._Fitter(base, mono.target_stem(weight, dys), mono._italic_tan(base), dys)
    refit = 0
    for n, x in gs.items():
        if x.mark or fitter.fixed(base[n]):
            assert x.path is base[n].path, n
        elif base[n].origin == "fira" and base[n].adv == C.MONO_ADV and not is_empty(x.path):
            refit += 1  # a letter or fraction whose ink left the cell: fitted, and inside it now
            x0, _, x1, _ = fitter.ink(x.path)
            assert mono.SPILL[0] - 1 <= x0 and x1 <= mono.SPILL[1] + 1, n
            assert x.adv == C.MONO_ADV, n
    assert refit < 400  # the exception, not the rule


def test_input_not_mutated():
    base = family._base("Regular", False, False)
    before = {n: (x.adv, x.path) for n, x in base.items()}
    mono.monospace(base, "Regular", False)
    assert all(base[n].adv == a and base[n].path is p for n, (a, p) in before.items())


def test_lslash_is_one_piece_at_semibold():
    # the tip of the slash is a run of its own at the stem probe height: the flag and tail hung from it
    base, gs = sets("SemiBold")
    assert topology.of_path(g(base, "ł").path) == topology.of_path(g(gs, "ł").path) == (1, 0)
    stem = mono._stem(g(base, "ł").path, "l")
    assert stem[1] - stem[0] > 0.8 * C.stem("SemiBold"), stem  # the stem, not the slash tip (half as wide)


def test_stage_adds_no_topology_defects():
    base, gs = sets("SemiBold")
    was, now = topology.defects(base), topology.defects(gs)
    added = {k: sorted(set(now[k]) - set(was[k])) for k in topology.KINDS if k != "merged"}
    assert not any(added.values()), added
