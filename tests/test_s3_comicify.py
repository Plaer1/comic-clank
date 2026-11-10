"""S3 comicify: fast checks on Sans Regular (one ~12 s build of the Fira set)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import comicify as K, config as C, geom, glyphs


@pytest.fixture(scope="module")
def cc():
    return K.fira_glyphs("Regular", C.SANS_DYNAMICS, C.stem("Regular"))


def _stem(gs, ch):
    return max(geom.stem_widths(gs[gs.by_unicode()[ord(ch)]].path, 250))


def test_pick_wght_table():
    assert K.pick_wght(62) == 300 and K.pick_wght(84) == 400 and K.pick_wght(40) == 300
    assert K.pick_wght(73) == pytest.approx(350)


def test_every_fira_glyph_present(cc):
    raw = glyphs.fira(400)
    assert set(cc) == set(raw)
    assert cc.order == raw.order
    for n, g in cc.items():
        assert g.origin == "fira" and g.unicodes == raw[n].unicodes
        assert g.adv == (0 if raw[n].mark else raw[n].adv)


def test_stems(cc):
    tgt = C.stem("Regular")
    for ch in "lH":
        assert _stem(cc, ch) == pytest.approx(tgt, rel=0.05), ch
    # Latin core adds the mockup's +4s base per side; Fira's o runs a little heavy
    _, eff, _ = K.plan("Regular", C.SANS_DYNAMICS, tgt)
    assert _stem(cc, "o") == pytest.approx(eff, rel=0.07)


def test_exempt_tiling(cc):
    cm = cc.by_unicode()
    _, y0, _, y1 = cc[cm[0x2502]].bounds
    assert y0 <= C.DESCENT and y1 >= C.ASCENT
    x0, _, x1, _ = cc[cm[0x2500]].bounds
    assert x0 <= 0 and x1 >= C.MONO_ADV
    assert cc[cm[0x2588]].bounds == pytest.approx((0, C.DESCENT, C.MONO_ADV, C.ASCENT), abs=0.01)


def test_seq_joins_stay_flush(cc):
    x0, _, x1, _ = cc["hyphen_middle.seq"].bounds
    assert x0 == pytest.approx(-10, abs=0.5) and x1 == pytest.approx(610, abs=0.5)


def test_math_axis_matches_neue(cc):
    _, y0, _, y1 = cc["hyphen"].bounds
    assert (y0 + y1) / 2 == pytest.approx(K.NEUE_AXIS, abs=6)


def test_corners_rounded(cc):
    assert K.sharp_corners(geom.rect(0, 0, 100, 100)) == 4
    assert K.sharp_corners(geom.rect(0, 0, 100, 100, 20)) == 0
    for ch in "HEkz+":
        assert K.sharp_corners(cc[cc.by_unicode()[ord(ch)]].path) == 0, ch


def test_bottom_weight_grows_sideways_only():
    p = K.bottom_weight(geom.rect(0, 0, 100, 600), 1.0, 545)
    assert geom.bounds(p) == pytest.approx((-K.LOW_W, 0, 100 + K.LOW_W, 600), abs=0.5)
    assert max(geom.stem_widths(p, 0.42 * 545 + 5)) == pytest.approx(100, abs=0.5)  # nothing above band top
    w = [max(geom.stem_widths(p, y)) for y in range(80, 230, 10)]
    assert all(a >= b for a, b in zip(w, w[1:])) and max(a - b for a, b in zip(w, w[1:])) < 6  # tapered, no step


@pytest.mark.parametrize("s,dys", [(C.SANS_DYNAMICS, False), (C.DYS_DYNAMICS, True)])
def test_no_area_dropouts_twice(s, dys):
    """skia ops occasionally drop contours; bottom weight + rounding must never lose >5% of a glyph."""
    for _ in range(2):
        K.fira_glyphs.cache_clear()
        cc = K.fira_glyphs("Regular", s, C.stem("Regular", dys))
        bad = [n for n, a in cc.pre_area.items() if a and K._area(cc[n].path) < 0.95 * a]
        # processed glyphs' counters must not render filled (exempt glyphs are raw Fira, never in pre_area)
        bad += [n for n in cc.pre_area if not geom.is_empty(cc[n].path)
                and abs(abs(cc[n].path.area) - K._area(cc[n].path)) > 0.01 * K._area(cc[n].path)]
        assert not bad, bad[:10]
    K.fira_glyphs.cache_clear()


def test_sound_flags_filled_counter():
    o, i = geom.rect(0, 0, 100, 100), geom.rect(25, 25, 75, 75)
    filled = geom.Path()
    o.draw(filled.getPen())
    i.draw(filled.getPen())  # same winding as the outer: renders as a blob
    assert K._sound(geom.difference(o, i), 7500) and not K._sound(filled, 7500)
