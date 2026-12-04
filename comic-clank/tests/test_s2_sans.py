"""A1: Latin core targets (new base + Dyslexic), straight from latin_core (no font build)."""
import math
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import compose, config as C, family, glyphs, sans, topology
from pipeline.geom import intersect, rect, remap, stem_widths

STYLES = [(w, it, dys) for w in C.WEIGHTS for it in (False, True) for dys in (False, True)]
IDS = [f"{w}{'It' if it else ''}{'-Dys' if dys else ''}" for w, it, dys in STYLES]
every_style = pytest.mark.parametrize("w,it,dys", STYLES, ids=IDS)


@lru_cache(maxsize=None)
def core(w, it=False, dys=False):
    s = C.DYS_DYNAMICS if dys else C.SANS_DYNAMICS
    return sans.latin_core(w, it, s, (C.DYS_EMBOLDEN if dys else C.SANS_EMBOLDEN)[w])


def stem(gs, y, name="l"):
    return max(stem_widths(gs[name].path, y))


def span(p, y):
    bs = [c.bounds for c in intersect(p, rect(-5000, y - 1, 5000, y + 1)).contours]
    return max(b[2] for b in bs) - min(b[0] for b in bs)


def holes(p):
    cs = list(p.contours)
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    return sum(abs(c.area) for c in cs if c.clockwise != cw)


def test_regular_matches_owner_sheet():
    """homework.py make(DE, cone 16, 0.7): l = 108 at the foot, 78 mid, 110 at the top."""
    gs = core("Regular")
    assert stem(gs, 300) == pytest.approx(78, abs=1.5)
    assert stem(gs, 20) == pytest.approx(108, abs=4)   # a little inside the round end now the bottom sits at -7
    assert stem(gs, gs["l"].bounds[3] - 45) == pytest.approx(110, abs=2)
    assert gs["x"].bounds[3] == pytest.approx(C.BASE["xh"] + 7, abs=2)


@every_style
def test_weights_stay_ordered(w, it, dys):
    if w == "Regular":
        return
    gs, ne = core(w, it, dys), glyphs.neue(w, it)
    assert stem(gs, 300) > stem(ne, 300)
    assert stem(gs, 20) > stem(gs, 300) + 10 and stem(gs, gs["l"].bounds[3] - 45) > stem(gs, 300) + 10


@every_style
def test_heights_dont_grow_with_weight(w, it, dys):
    """Vertical compensation: baseline overshoot >= -15; tops back at Neue's own (lifted) heights."""
    gs, ne = core(w, it, dys), glyphs.neue(w, it)
    lift = sans.xh_for(C.DYS_DYNAMICS if dys else C.SANS_DYNAMICS) - C.XH
    for ch in "soealHnxEOU":
        assert gs[ch].bounds[1] >= -15, ch
        top = ne[ch].bounds[3] + (lift if ch.islower() else 0)
        assert gs[ch].bounds[3] == pytest.approx(top, abs=2), ch
    assert gs["H"].bounds[3] <= C.CAP + 6
    assert gs["p"].bounds[1] == pytest.approx(ne["p"].bounds[1] * sans.xh_for(1.0 if dys else 0.25) / C.XH, abs=2)  # descenders too


@every_style
def test_h_is_narrow(w, it, dys):
    gs, ne = core(w, it, dys), glyphs.neue(w, it)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if it else 0.0
    for name in ("H", "Hcircumflex"):
        up = remap(gs[name].path, lambda x, y: (x - y * tan, y))
        assert 0.70 <= span(up, 335) / C.CAP <= 0.76, name
        assert gs[name].adv < ne[name].adv + 2 * 45 - 40, name          # advance shrank with it
    # stems and bar keep the weight of the other strokes
    up = remap(gs["H"].path, lambda x, y: (x - y * tan, y))
    lup = remap(gs["l"].path, lambda x, y: (x - y * tan, y))
    assert max(stem_widths(up, 200)) == pytest.approx(max(stem_widths(lup, 200)), rel=0.06)
    x0, _, x1, _ = up.bounds
    bar = max(c.bounds[3] - c.bounds[1] for c in intersect(up, rect((x0 + x1) / 2 - 3, 150, (x0 + x1) / 2 + 3, 520)).contours)
    assert bar >= 0.8 * max(stem_widths(lup, 300))


def test_counters_open():
    for dys, floor in ((False, 0.65), (True, 0.6)):
        for it in (False, True):
            gs, ne = core("Bold", it, dys), glyphs.neue("Bold", it)
            for ch in "oeag":
                assert holes(gs[ch].path) >= floor * holes(ne[ch].path), (ch, dys, it)


def test_coverage_and_marks():
    ne, gs = glyphs.neue("Regular", False), core("Regular")
    assert set(gs.by_unicode()) == set(ne.by_unicode())
    for n, g in gs.items():
        if g.mark:
            assert g.adv == 0, n


def test_only_lowercase_lifts():
    gs, ne = core("Regular", dys=True), glyphs.neue("Regular", False)
    assert gs["x"].bounds[3] > C.DYS_XH
    for n in ("H", "C", "D", "X", "Z", "six", "four", "numbersign", "Ccedilla"):
        assert gs[n].bounds[3] < ne[n].bounds[3] + 2, n
    assert gs["hyphen"].bounds[3] < C.XH


@every_style
def test_no_glyph_loses_ink(w, it, dys):
    """Guards against skia dropping or mis-winding contours: every glyph renders at least
    90% of its source area (the vertical compensation squeezes a little), and its winding
    agrees with its fill."""
    gs, ne = core(w, it, dys), glyphs.neue(w, it)
    lost = [n for n, g in ne.items()
            if sans.ink(gs[n].path) < 0.9 * sans.ink(g.path) or abs(gs[n].path.area) > 1.01 * sans.ink(gs[n].path)]
    assert not lost, lost[:10]


def test_guard_keeps_every_glyph_grown():
    for w, it, dys in STYLES:
        core(w, it, dys)
    own = {k: v for k, v in sans.GUARD_FAILS.items() if k != "slab"}  # the slab stage counts in the same table
    assert not own, own


def test_smooth_fallbacks_match_the_dynamics_profiles():
    """sideways() draws the same shapes as dynamics.side_growth / top_flare (within 2% area)."""
    from pipeline import dynamics
    from pipeline.geom import embolden
    for name in ("l", "o", "n", "H", "e"):
        p = embolden(glyphs.neue("Regular", False)[name].path, 7)
        knots = sans.bottom_profile(0.25, 530)
        a, b = sans.ink(dynamics.side_growth(p, knots)), sans.ink(sans.smooth_bottom(p, knots))
        assert b == pytest.approx(a, rel=0.02), name
        a, b = sans.ink(dynamics.top_flare(p, 0.7, 530, 1.0, 77)), sans.ink(sans.smooth_top(p, 0.7, 530, 1.0, 77))
        assert b == pytest.approx(a, rel=0.02), name


def test_flat_base_is_untouched_but_h():
    """s = 0 (Slab's input): plain embolden, no lift, no growth, no tracking."""
    gs, ne = sans.latin_core("Bold", False, 0.0, C.SANS_EMBOLDEN["Bold"]), glyphs.neue("Bold", False)
    e = C.SANS_EMBOLDEN["Bold"]
    assert gs["n"].adv == pytest.approx(ne["n"].adv + 2 * e)
    assert gs["n"].bounds[3] == pytest.approx(ne["n"].bounds[3] + e, abs=1)
    assert stem(gs, 80) == pytest.approx(stem(gs, 300), abs=1)


def test_recompose_uses_neue_bases():
    gs = compose.recompose(family.merge(glyphs.fira(400.0), core("Regular")))
    for n in ("Amacron", "emacron", "uni0123", "Wcircumflex"):
        g, base = gs[n], gs[gs[n].components[0][0]]
        assert g.origin == "built" and g.adv == base.adv, n
    assert gs["Amacron"].bounds[3] > gs["A"].bounds[3] + 60  # macron sits above the cap
    for n in ("Eta", "uni041D", "Etatonos"):                 # Greek Η, Cyrillic Н follow the narrow H
        assert gs[n].origin == "built" and span(gs[n].path, 200) < 0.80 * C.CAP, n


def _edges(p, y, h=4):
    bs = [c.bounds for c in intersect(p, rect(-5000, y - h, 5000, y + h)).contours]
    return (min(b[0] for b in bs), max(b[2] for b in bs)) if bs else None


@pytest.mark.parametrize("w", list(C.WEIGHTS))
@pytest.mark.parametrize("it", [False, True])
def test_body_keeps_neue_sidebearings(w, it):
    """Mid-height (above the cone, below the flare) LSB/RSB = Neue's + track; the dynamics
    overhang into the sidebearings and never shift the glyph."""
    gs, ne = core(w, it), glyphs.neue(w, it)
    k, t = C.BASE["xh"] / C.XH, C.BASE["track"]
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if it else 0.0
    for ch in "nhmdliHEo":
        y = 345  # cone ends at 318; x-height flares start near 378, cap flares near 516
        up = lambda q: remap(q, lambda x, yy: (x - yy * tan, yy))  # compare upright: the lift keeps the slant
        (a0, a1), (b0, b1) = _edges(up(gs[ch].path), y), _edges(up(ne[ch].path), y / k if ch.islower() else y)
        assert a0 == pytest.approx(b0 + t, abs=1.5), ch
        assert gs[ch].adv - a1 == pytest.approx(ne[ch].adv - b1 + t, abs=1.5 if ch != "H" else 2.5), ch
    stem = stem_widths(gs["l"].path, 300)[0]
    for n, g in gs.items():  # no new overhang past the advance, beyond what Neue itself has (j, f, italics)
        if not g.adv or not g.unicodes or sans.is_empty(g.path):
            continue
        lsb, rsb = g.bounds[0], g.adv - g.bounds[2]
        nl, nr = ne[n].bounds[0], ne[n].adv - ne[n].bounds[2]
        assert lsb >= min(-0.25 * stem, nl - 0.25 * stem) - 0.5 or lsb >= nl + t - 60, n
        assert rsb >= min(-0.25 * stem, nr - 0.25 * stem) - 0.5, n


@pytest.mark.parametrize("w", list(C.WEIGHTS))
@pytest.mark.parametrize("it", [False, True])
def test_neighbours_dont_collide(w, it):
    """Cone feet and flared tops of neighbours keep >= 0.35 stem apart at every height."""
    gs = core(w, it)
    stem = stem_widths(gs["l"].path, 300)[0]
    for a, b in ("ll", "il", "Hl", "rn", "nn", "mm", "HH", "EE"):
        gaps = [gs[a].adv - ea[1] + eb[0] for y in range(-200, 800, 8)
                if (ea := _edges(gs[a].path, y)) and (eb := _edges(gs[b].path, y))]
        assert min(gaps) >= 0.35 * stem, (a + b, min(gaps))


UPSTREAM = {"at"}  # Neue Bold's own @ closes the bowl of its a; Regular's (the reference) is open


@pytest.mark.parametrize("w", ["Regular", "Bold"])
def test_no_topology_defects(w):
    """No filled counter (Bold % ® ¼ ¾), no new hole (Bold ¶), no glyph broken apart."""
    d = topology.defects(core(w))
    assert {k: sorted(set(v) - UPSTREAM) for k, v in d.items() if k != "merged"} == {k: [] for k in topology.KINDS[:3]}


@pytest.mark.parametrize("w", ["Medium", "SemiBold"])
def test_instanced_italic_eth_is_whole(w):
    """The instanced italic eth comes in pieces with no counter; latin_core redraws it from the Regular master."""
    p = core(w, True)["eth"].path
    assert topology.of_path(p) == (1, 1)
    assert holes(p) >= 0.6 * holes(core("Bold", True)["eth"].path)


@pytest.mark.parametrize("it", [False, True])
def test_ink_never_falls_with_weight(it):
    """The flare leaves groups under 2.2 stems alone, and the stem grows faster than a quote: ’ ‘ “ ” ' and
    ˇ.alt lost their flare at SemiBold or Bold and with it more ink than the weight added (Medium to SemiBold
    0.97). A glyph that falls under sans.FLOOR of the weight below flares the groups Regular flares."""
    ws = list(C.WEIGHTS)
    sets = [core(w, it) for w in ws]
    falls = {n: [ws[i + 1] for i in range(4) if sans.ink(sets[i + 1][n].path) < sans.FLOOR * sans.ink(sets[i][n].path)]
             for n in sets[0] if not sans.is_empty(sets[0][n].path)}
    assert not {n: v for n, v in falls.items() if v}
    floored = set().union(*(s.floored for s in sets))
    assert floored == (set() if it else {"quoteright", "quotedblright", "quoteleft", "quotedblleft", "quotesingle", "uni030C.alt"}), floored
    for n in floored:  # drawn as at Regular: every group that flares there flares here
        assert core("Regular", it).flared[n] == tuple(True for _ in core("Regular", it).flared[n]), n
    if it:  # the instanced eth is redrawn from Regular with ink between the masters': under Bold's own (was 0.980)
        eth = [sans.ink(s["eth"].path) for s in sets]
        assert all(b > 1.03 * a for a, b in zip(eth, eth[1:])), eth


def test_accented_letters_keep_flare_and_cone():
    """The sideways growth is damped where it would weld two pieces. Bold Italic Á, its accent 0 units over the apex, had
    none of it and Medium ď half: the accent stands off instead."""
    for w, it, n, base in (("Bold", True, "Aacute", "A"), ("Bold", True, "Agrave", "A"), ("Medium", False, "dcaron", "d")):
        gs = core(w, it)
        body = max(sans.components(gs[n].path), key=lambda c: abs(c.area))
        assert sans.ink(body) == pytest.approx(sans.ink(gs[base].path), rel=0.005), (w, n)
