"""S3 comicify: fast checks on Sans Regular (one ~12 s build of the Fira set)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import comicify as K, config as C, geom, glyphs, topology


@pytest.fixture(scope="module")
def cc():
    return K.fira_glyphs("Regular", C.SANS_DYNAMICS)


def _stem(gs, ch):
    y = {"H": 450, "o": 320}.get(ch, 350)  # above the cone, below the flare, clear of H's bar; o at its upright side
    return max(geom.stem_widths(gs[gs.by_unicode()[ord(ch)]].path, y))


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
    tgt = K.latin_stem("Regular", C.SANS_DYNAMICS)
    assert tgt == pytest.approx(77)
    for ch in "lH":
        assert _stem(cc, ch) == pytest.approx(tgt, rel=0.05), ch
    assert _stem(cc, "o") == pytest.approx(tgt, rel=0.10)  # Fira's o runs heavy; the bar thickening adds to its curve
    assert K.latin_stem("Regular", 1.0) == pytest.approx(C.stem("Regular", True))  # Dyslexic: its mid-height wedge stem
    assert K.latin_stem("Bold", 0.0) == pytest.approx(C.stem("Bold", flat=True)) and K.xh_target(0.0) == C.XH


def test_base_look(cc):
    cm = cc.by_unicode()
    assert cc[cm[ord("x")]].bounds[3] == pytest.approx(C.BASE["xh"], abs=3)
    l = cc[cm[ord("l")]].path
    w = lambda y: max(geom.stem_widths(l, y))
    assert w(20) > w(350) + 20            # cone: wider at the foot (Latin l: 108 vs 78)
    assert w(20) >= w(120) >= w(250) >= w(350) - 0.5
    H = cc[cm[ord("H")]].path
    assert max(geom.stem_widths(H, 20)) == pytest.approx(77 + 2 * C.BASE["cone"], rel=0.08)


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
    for ch in "HEnz+":  # not k: Fira draws it with a slit between stem and arms, which is kept
        assert K.sharp_corners(cc[cc.by_unicode()[ord(ch)]].path) == 0, ch


def test_bottom_weight_grows_sideways_only():
    p = K.bottom_weight(geom.rect(0, 0, 100, 600), 1.0, 545)
    assert geom.bounds(p) == pytest.approx((-K.LOW_W, 0, 100 + K.LOW_W, 600), abs=0.5)
    assert max(geom.stem_widths(p, K.BAND[1] * 545 + 5)) == pytest.approx(100, abs=0.5)  # nothing above the ramp
    w = [max(geom.stem_widths(p, y)) for y in range(40, 300, 10)]
    assert all(a >= b - 0.01 for a, b in zip(w, w[1:])) and max(a - b for a, b in zip(w, w[1:])) < 5  # eased, no step


@pytest.mark.parametrize("s,dys", [(C.SANS_DYNAMICS, False), (C.DYS_DYNAMICS, True)])
def test_no_area_dropouts_twice(s, dys):
    """skia ops occasionally drop contours; bottom weight + rounding must never lose >5% of a glyph."""
    for _ in range(2):
        K.fira_glyphs.cache_clear()
        cc = K.fira_glyphs("Regular", s)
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


# ---------- round 2: top flare, operator sizing, ligature axis ----------

@pytest.fixture(scope="module")
def latin():
    """Neue operators at the base weight (emb per side); independent of sans.py's stage of work."""
    emb = C.BASE["emb"]
    return glyphs.neue("Regular", False).mapped(lambda g: g.with_(path=geom.embolden(g.path, emb)))


def _size(g):
    x0, y0, x1, y1 = g.bounds
    return x1 - x0, y1 - y0


def _runs_x(p, x):
    """(y0, y1) ink runs on the vertical line at x."""
    sec = geom.intersect(p, geom.rect(x - 1, -5000, x + 1, 5000))
    return [v for c in sorted(sec.contours, key=lambda c: c.bounds[1]) for v in (c.bounds[1], c.bounds[3])]


def test_top_flare_on_letters_only(cc):
    cm = cc.by_unicode()
    for u in (0x397, 0x41D, 0x43F):  # Greek Eta, Cyrillic En, pe: stroke tops lean left
        p = cc[cm[u]].path
        top = cc[cm[u]].bounds[3]
        left = lambda y: min(c.bounds[0] for c in geom.intersect(p, geom.rect(-5000, y - 1, 5000, y + 1)).contours)
        mid = 345  # above the cone, below the flare
        assert left(mid) - left(top - 45) > 8, hex(u)   # top-left sticks out past the stem
    x0, y0, x1, y1 = cc[cm[0x2192]].bounds                # arrows and operators stay symmetric
    runs = geom.stem_widths(cc[cm[0x2192]].path, (y0 + y1) / 2 + 60), geom.stem_widths(cc[cm[0x2192]].path, (y0 + y1) / 2 - 60)
    assert max(runs[0]) == pytest.approx(max(runs[1]), abs=6)


def test_operators_match_neue_size(cc, latin):
    lm, cm = latin.by_unicode(), cc.by_unicode()
    for ch in "=<>":  # Fira's own = < > (same recipe as every Fira-only relation and ligature)
        (w0, h0), (w1, h1) = _size(latin[lm[ord(ch)]]), _size(cc[cm[ord(ch)]])
        assert w1 == pytest.approx(w0, rel=0.08) and h1 == pytest.approx(h0, rel=0.08), ch
    eq, plus = _size(latin[lm[ord("=")]]), _size(latin[lm[ord("+")]])
    assert _size(cc["equal_equal.liga"])[1] == pytest.approx(eq[1], rel=0.08)
    assert _size(cc["equal_middle.seq"])[1] == pytest.approx(eq[1], rel=0.08)
    assert _size(cc["plus_plus.liga"])[1] == pytest.approx(plus[1], rel=0.08)
    assert _size(cc["plus_plus.liga"])[0] == pytest.approx(2 * plus[0], rel=0.08)
    for n in ("equal_equal.liga", "plus_plus.liga", "notequal", "arrowright"):
        _, y0, _, y1 = cc[n].bounds
        assert (y0 + y1) / 2 == pytest.approx(K.NEUE_AXIS, abs=14), n
    # bars are as thick as the Latin = bars
    def bar(g):
        r = _runs_x(g.path, (g.bounds[0] + g.bounds[2]) / 2)
        return [b - a for a, b in zip(r[::2], r[1::2])]
    assert bar(cc["equal_equal.liga"]) == pytest.approx(bar(latin[lm[ord("=")]]), abs=4)


def test_ligature_parts_keep_their_place(cc):
    # cv30 full-height bars span the line; their = sits where equal_middle.seq's does
    ref = _runs_x(cc["equal_middle.seq"].path, 300)
    for n in ("bar_equal_middle.seq.cv30", "bar_bar_equal_middle.seq.cv30"):
        g = cc[n]
        assert g.bounds[1] == pytest.approx(C.DESCENT, abs=0.5) and g.bounds[3] == pytest.approx(C.ASCENT, abs=0.5)
        assert _runs_x(g.path, 550) == pytest.approx(ref, abs=1.5), n
    # <!-- : the ! stays a full-height ! on the baseline, < and -- stay on the math axis
    g = cc["less_exclam_hyphen_hyphen.liga"]
    assert g.bounds[3] == pytest.approx(C.CAP, abs=8) and -30 <= g.bounds[1] <= 0  # bottom is the < tip
    y0, y1 = _runs_x(g.path, 0)   # the -- bar
    assert (y0 + y1) / 2 == pytest.approx(K.NEUE_AXIS, abs=6)


def test_seq_bars_flush_and_even(cc):
    for n in ("equal_middle.seq", "hyphen_middle.seq", "bar_hyphen_middle.seq", "less_hyphen_start.seq"):
        g = cc[n]
        mid = _runs_x(g.path, 500)
        for x in ([g.bounds[0] + 1] if g.bounds[0] < 0 else []) + ([g.bounds[2] - 1] if g.bounds[2] > 600 else []):
            assert _runs_x(g.path, x) == pytest.approx(mid, abs=1.0), (n, x)


# ---------- polish round: crossbars, gaps ----------

def _letters(gs, src):
    import unicodedata
    for n, g in gs.items():
        base = n.split(".")[0]
        us = g.unicodes or (src[base].unicodes if base in src else [])
        if us and unicodedata.category(chr(us[0])).startswith("L") and not geom.is_empty(g.path) and not g.mark:
            yield n, g


def test_crossbars_match_latin(cc, latin):
    lm, cm = latin.by_unicode(), cc.by_unicode()
    want = K._bar(latin[lm[ord("H")]].path)            # Neue H bar + base embolden
    for u in (ord("H"), 0x397, 0x41D, ord("E")):       # H, Greek Eta, Cyrillic En, E
        assert K._bar(cc[cm[u]].path) == pytest.approx(want, rel=0.08), hex(u)
    assert cc[cm[ord("H")]].bounds[3] == pytest.approx(C.CAP, abs=1) and cc[cm[ord("H")]].bounds[1] == pytest.approx(0, abs=1)
    assert cc[cm[ord("x")]].bounds[3] == pytest.approx(C.BASE["xh"], abs=3)


def test_pockets_scanline():
    ring = geom.difference(geom.rect(0, 0, 300, 300), geom.rect(100, 100, 200, 200))
    assert K.gaps(geom.rect(0, 0, 100, 100)) == 0 and K.gaps(ring) == 1 and K.gaps(ring, horiz=False) == 1
    assert K.lost_pockets(ring, geom.rect(0, 0, 300, 300)) == 1 and K.lost_pockets(ring, ring) == 0


@pytest.mark.parametrize("weight,s", [("Regular", C.SANS_DYNAMICS), ("Bold", C.SANS_DYNAMICS)])
def test_letters_keep_their_gaps(weight, s):
    """No letter loses a counter or a stem/bowl gap versus its Fira source (Bold ю, Ю used to fill in).
    Light and s=1 are covered by the self-check run (notes); here two weights keep the suite short."""
    gs = K.fira_glyphs(weight, s)
    src = glyphs.fira(gs.fira_wght)
    lost = [n for n, g in _letters(gs, src) if K.lost_pockets(src[n].path, g.path)]
    assert not lost, lost[:20]
    for n in ("uni044E", "uni042E"):
        assert K.gaps(gs[n].path) >= 3, n


@pytest.mark.parametrize("s", [C.SANS_DYNAMICS, C.DYS_DYNAMICS])
def test_equal_family_keeps_its_gap(s):
    """Bold: the white between the bars of = and everything built on it stays >= 0.45 x the bar,
    and every piece of a run carries the bars at the same height as plain `equal`."""
    gs = K.fira_glyphs("Bold", s)

    def bars(n, x):
        return [v for iv in K._scan(gs[n].path, [x], horiz=False)[0] for v in iv]

    ref = bars("equal", 300)
    assert len(ref) == 4
    spots = {"equal": [300], "equal_middle.seq": [-5, 300, 605], "equal_equal.liga": [0],
             "greater_equal_start.seq": [605], "greater_equal_middle.seq": [-5, 605],
             "greater_equal_end.seq": [-5], "less_equal_start.seq": [605]}
    for n, xs in spots.items():
        for x in xs:
            b = bars(n, x)
            assert len(b) == 4, (n, x, b)
            assert b[2] - b[1] >= 0.45 * max(b[1] - b[0], b[3] - b[2]), (n, x, b)
            if n.endswith(".seq"):
                assert b == pytest.approx(ref, abs=1.5), (n, x)
    for n in ("equal_equal_equal.liga", gs.by_unicode()[0x2261]):   # three bars: ===, ≡
        b = bars(n, sum(gs[n].bounds[0::2]) / 2)
        assert len(b) == 6 and min(b[2] - b[1], b[4] - b[3]) >= 0.45 * (b[1] - b[0]), (n, b)


# ---------- QA round: outline topology ----------

def test_holes_counts_enclosed_white():
    ring = geom.difference(geom.rect(0, 0, 300, 300), geom.rect(100, 100, 200, 200))
    two = geom.union(ring, geom.rect(400, 0, 500, 100))
    assert K._holes(geom.rect(0, 0, 100, 100)) == 0 and K._holes(ring) == 1 and K._holes(two) == 1


def test_thinning_keeps_crossings_and_hairlines():
    cross = geom.Path()                      # a stem and a bar drawn as overlapping contours (Fira's Ħ, Ц)
    for r in (geom.rect(100, 0, 160, 600), geom.rect(0, 300, 260, 350)):
        r.draw(cross.getPen())
    q, d = K._offset(cross, -6)
    assert d == -6 and K._topo(q, K.HOLE_MIN) == 1
    assert K._area(q) == pytest.approx(48 * 588 + 248 * 38 - 48 * 38, rel=0.01)   # no notches at the join
    hair = geom.union(geom.union(geom.rect(0, 0, 60, 300), geom.rect(50, 100, 310, 108)),
                      geom.rect(300, 0, 360, 300))                                # 8-unit join: -6 would cut it
    q, d = K._offset(hair, -6)
    assert d == -3 and K._topo(q, K.HOLE_MIN) == 1


def test_offset_growth_keeps_pieces_apart():
    two = geom.Path()
    for r in (geom.rect(0, 0, 100, 100), geom.rect(101.5, 0, 200, 100)):
        r.draw(two.getPen())
    q, d = K._offset(two, 1.0)               # +1 per side would join them: halved
    assert d == 0.5 and K._shape(q) == (2, 0)


def test_apart_grows_piece_by_piece():
    """⊠: growing the whole glyph joins the cross to its box; piece by piece it stops short."""
    box = geom.difference(geom.rect(0, 0, 400, 400), geom.rect(50, 50, 350, 350))
    both = geom.union(box, geom.rect(70, 70, 330, 330))
    fat = lambda p, d: geom.embolden(p, d)
    assert K._shape(both) == (2, 1) and K._shape(fat(both, 15)) != (2, 1)
    q = K._apart(fat, both, 8, 15)
    assert K._shape(q) == (2, 1) and K._area(q) > K._area(both) + 5000
    assert K._apart(fat, box, 8, 15) is None     # one piece: nothing to keep apart


def test_close_survives_slivers():
    """A sliver contour must not cost a disc of ink in the erode (the Light join bites)."""
    p = geom.Path()
    for r in (geom.rect(0, 0, 300, 300), geom.rect(150, 150, 150.5, 150.5)):
        r.draw(p.getPen())
    assert K._area(K._tidy(p)) == pytest.approx(90000, rel=1e-3) and len(list(K._tidy(p).contours)) == 1


@pytest.mark.parametrize("weight", ["Light", "Bold"])
def test_topology_of_fira_only_glyphs(weight):
    """Characters only Fira has keep their pieces and counters (topology.defects). Light used to
    break ~160 letters apart at stroke crossings; every weight grew pockets between accents."""
    gs = K.fira_glyphs(weight, C.SANS_DYNAMICS)
    neue = set(glyphs.neue(weight, False).by_unicode())   # those are replaced by the Latin core later
    d = {k: [n for n in v if not set(gs[n].unicodes) & neue] for k, v in topology.defects(gs).items()}
    assert not d["FILLED COUNTER"] and not d["BROKE APART"] and not d["NEW HOLE"], d
    assert not [n for n, g in gs.items() if any(abs(c.area) < K.HOLE_MIN for c in g.path.contours)
                and n in gs.round_r][:5]     # no specks for later stages to grow


def test_light_corners_rounded_like_regular(cc):
    """Light joins are rounded with the same share of the radius as Regular's (owner call 10)."""
    light = K.fira_glyphs("Light", C.SANS_DYNAMICS)
    cm = light.by_unicode()
    for ch in "HEPJnКжклд":      # P J к ж л д had a round bite beside the join
        assert K.sharp_corners(light[cm[ord(ch)]].path) == 0, ch
    share = lambda gs: sum(c > 0.99 for _, c in gs.round_r.values()) / len(gs.round_r)
    assert share(light) >= share(cc) - 0.02
    sharp = lambda gs: sum(K.sharp_corners(gs[n].path) for n in gs.round_r)
    assert sharp(light) <= 1.1 * sharp(cc)
