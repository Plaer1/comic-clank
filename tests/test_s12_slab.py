"""S12: Comic Clank Slab / Slab Serif (pipeline level, no fontmake)."""
import math
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import comicify, config as C, family, features, italic as I, proportional as P, sans, serif, slab, topology  # noqa: E402
from pipeline.geom import bounds, embolden, intersect, rect, remap  # noqa: E402
from test_s4_proportional import lands  # noqa: E402


def base(it=False):
    return family._base("Bold", it, False, flat=True)


@lru_cache(maxsize=None)
def built(fam="Slab", w="Regular", it=False):
    return family.build(fam, w, it)


@lru_cache(maxsize=None)
def bare(fam, w, it=False):
    return slab.slabify(base(it), fam, w, it)


def g_of(gs, ch):
    return gs[gs.by_unicode()[ord(ch)]]


def up(p, it):
    t = math.tan(math.radians(-C.ITALIC_ANGLE)) if it else 0.0
    return remap(p, lambda x, y: (x - (y - I.OY) * t, y))


def stem(g, y=300):
    return min(b - a for a, b in P.runs(g.path, [y])[0])


@pytest.mark.parametrize("w", ["Light", "Regular", "Bold"])
def test_stem_and_heights(w):
    """Stems hit the target; heights don't grow with the embolden."""
    gs, b = bare("Slab", w), base()
    assert abs(stem(g_of(gs, "l")) / C.SLAB["stem"][w] - 1) <= 0.05
    for ch in "xnu":
        assert abs(g_of(gs, ch).bounds[3] - C.SLAB["xh"]) <= 5, ch
    assert g_of(gs, "H").bounds[3] <= C.CAP + 10 and g_of(gs, "o").bounds[1] >= -15
    for ch in "HEOAlbpgo0158":  # caps, digits, ascenders, descenders, baseline: where the base has them
        (_, y0, _, y1), (_, b0, _, b1) = g_of(gs, ch).bounds, g_of(b, ch).bounds
        lift = C.SLAB["xh"] - g_of(b, "x").bounds[3] if ch.islower() and b1 > g_of(b, "x").bounds[3] + 50 else 0
        assert abs(y0 - b0) <= 2 and (ch in "pgo" or abs(y1 - b1 - lift) <= 2), (ch, y0, y1, b0, b1)


@pytest.mark.parametrize("w", ["Regular", "Bold"])
def test_dots_and_accents_stay_apart(w):
    gs, b = bare("Slab", w), base()
    for ch in "ijäéÉ!?÷\"":
        assert len(P.pieces(g_of(gs, ch).path)) == len(P.pieces(g_of(b, ch).path)), ch
    dot = sorted(c.bounds[1::2] for c in g_of(gs, "i").path.contours)
    assert dot[1][0] - dot[0][1] >= 25  # i dot gap


def test_bold_counters_open():
    gs, ref = bare("Slab", "Bold"), family._base("Bold", False, False)
    for ch in "eag":
        a, r = (abs(sans.counters(g_of(x, ch).path).area) for x in (gs, ref))
        assert a >= 0.40 * r, ch


def test_input_untouched_and_coverage():
    b = base()
    before = {n: (g.adv, g.bounds) for n, g in b.items()}
    gs = bare("Slab", "Regular")
    assert {n: (g.adv, g.bounds) for n, g in b.items()} == before
    assert set(gs) == set(b) and gs.by_unicode() == b.by_unicode()


def test_no_ink_lost():
    gs, sp = bare("SlabSerif", "Bold"), P.proportionalize(base(), "Sans")
    lost = [n for n, g in sp.items() if not g.mark and sans.ink(gs[n].path) < 0.98 * sans.ink(g.path)]
    assert not lost, lost[:20]


def test_cells_keep_600():
    gs, b = bare("Slab", "Bold"), base()
    cm = b.by_unicode()
    for u in (0x2500, 0x2588, 0x2591, 0xE0B0):
        n = cm[u]
        assert gs[n].adv == C.MONO_ADV and gs[n].bounds == b[n].bounds, hex(u)


def overhang(gs, n, it):
    """How far .liga art sticks out of its cells (left, right)."""
    x0, _, x1, _ = up(gs[n].path, it).bounds
    return -sum(gs[p].adv for p in n.split(".liga")[0].split("_")[:-1]) - x0, x1 - gs[n].adv


@pytest.mark.parametrize("fam,w,it", [("Slab", "Bold", False), ("SlabSerif", "Regular", False), ("Slab", "Regular", True)])
def test_calt_contract(fam, w, it):
    gs, sp = bare(fam, w, it), P.proportionalize(base(it), "Sans")
    if fam == "SlabSerif":
        sp = serif.serifize(sp, "Bold", it)
    d = slab.params(w)[1]
    for n, src in features.calt_sources().items():
        if n not in gs or gs[n].unicodes:
            continue
        assert abs(gs[n].adv - gs[src].adv) < 0.01, n
        if n.endswith(".spacer"):
            assert sans.is_empty(gs[n].path), n
        elif ".liga" in n and not sans.is_empty(gs[n].path):
            # art spans its cells as in the spaced base: overhang grows by at most the embolden
            # (+ slack); italic art is measured unslanted
            (l1, r1), (l0, r0) = overhang(gs, n, it), overhang(sp, n, it)
            assert l1 - max(l0, 0) <= d + 15 and r1 - max(r0, 0) <= d + 15, (n, l1, r1, l0, r0)
        elif ".seq" in n and not sans.is_empty(sp[n].path) and not it:  # flush pieces stay flush
            (a0, _, a1, _), (b0, _, b1, _) = sp[n].bounds, gs[n].bounds
            if abs(a0) < 0.5:
                assert abs(b0) < 0.5, n
            if abs(a1 - sp[n].adv) < 0.5:
                assert abs(b1 - gs[n].adv) < 0.5, n


def test_ligatures_land_on_plain_text():
    gs = built()
    hbf, order = P.hb_font(gs)
    for t in P.CODE:
        assert P.shaped(hbf, order, t) != P.shaped(hbf, order, t, False), t
        assert lands(t, *(P.run_bbox(lambda n: gs[n].bounds, P.shaped(hbf, order, t, ligs)) for ligs in (True, False))), t


def test_italic_slant_kept():
    gs = bare("Slab", "Regular", True)
    for ch in "lH":
        assert abs(I.slant_deg(g_of(gs, ch).path) + C.ITALIC_ANGLE) < 1.0, ch


@pytest.mark.parametrize("fam,w,it", [("SlabSerif", "Bold", False), ("Slab", "Bold", True), ("Slab", "Regular", False)])
def test_no_topology_defects_added(fam, w, it):
    """Slabs and the heavy transform add no pocket, fill no counter and break no letter.
    (BROKE APART uni1FBE comes from proportionalize, which slabify runs first.)"""
    was, now = topology.defects(base(it)), topology.defects(bare(fam, w, it))
    added = {k: sorted(set(now[k]) - set(was[k]) - {"uni1FBE"}) for k in topology.KINDS[:3]}
    assert not any(added.values()), added


def test_narrow_gaps_stay_open():
    """s, section, germandbls, superior three and at keep their white in one piece with the
    outside at the heaviest weight: no pocket, nothing fused shut."""
    for w, it in (("Bold", False), ("Bold", True)):
        gs = bare("Slab", w, it)
        for ch in "s§ß³@":
            assert topology.of_path(g_of(gs, ch).path)[1] <= topology.of_path(g_of(base(it), ch).path)[1], (w, it, ch)


@lru_cache(maxsize=None)
def spaced(it=False):
    return P.proportionalize(base(it), "Sans")


def test_ink_never_falls_with_weight():
    """A grow-apart step skia damaged was sat out (a quarter of that piece's growth each), and
    growth cut loose from its piece failed the piece count, so the pieces were spread or welded:
    Slab |] SemiBold, © ‰ Bold and ␖ SemiBold came out lighter than the weight below, U+E002 was
    spread at Regular and welded (9 pieces -> 2) in Medium and SemiBold Italic."""
    for it, names in ((False, ("bar_bracketright.liga", "copyright", "perthousand", "uni2416", "uniE002")),
                      (True, ("uniE002",))):
        sp = spaced(it)
        tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if it else 0.0
        xtop, cap = sp["x"].bounds[3], sp["H"].bounds[3]
        for n in names:
            gs = [slab._glyph(sp, sp[n], *slab.params(w), tan, xtop, cap, slab.rule(sp, sp[n], tan, xtop, cap)).path for w in C.WEIGHTS]
            a = [sans.ink(p) for p in gs]
            assert all(y >= 0.98 * x for x, y in zip(a, a[1:])), (n, it, [round(v) for v in a])
            assert {len(P.pieces(p)) for p in gs} == {len(P.pieces(sp[n].path))}, (n, it)


def test_plug_fills_pinholes_only():
    """White under topology.DUST that the embolden shuts in is filled (Slab Medium four.numr: 27 units^2,
    which the curve refit grew into a counted hole); a counter stays."""
    from pipeline.geom import difference, rect
    p = difference(difference(rect(0, 0, 300, 300), rect(50, 50, 55, 55)), rect(100, 100, 200, 200))
    q = slab._plug(p)
    assert topology.of_path(p) == (1, 1) and sans.ink(q) == pytest.approx(300 * 300 - 100 * 100, abs=1)
    assert topology.of_path(q) == (1, 1) and slab._plug(rect(0, 0, 10, 10)).bounds == rect(0, 0, 10, 10).bounds


def test_counter_not_kept_as_a_speck():
    """A counter the growth leaves as a speck counts as filled, so the next cap is tried (Slab Light U+E001:
    1365 units^2 left at 32, which polish's refit took under topology.DUST)."""
    from pipeline.geom import difference, rect
    ring = difference(rect(0, 0, 300, 300), rect(100, 50, 116.4, 250))   # a 16.4-unit slot: 8.1 per side leaves 0.2
    q = slab._embolden(ring, 8.1, 1.0, "test")
    holes = [h for h in P.pieces(sans.counters(q)) if abs(h.area) >= topology.DUST]
    assert len(holes) == 1 and abs(holes[0].area) >= slab.KEEP, [abs(h.area) for h in holes]


@pytest.mark.parametrize("it", [False, True])
def test_dyslexic_base_takes_the_floor(it):
    """The Dyslexic families keep flat Bold's Fira symbols as they are; family._dys_base gives them the
    floored drawing (comicify.dyslexic_floor) that the Slab gap rule keeps from the Slab input: ⅗ no longer
    lighter than at SemiBold. The Slab input (family._base) is not changed; nothing else differs."""
    from pipeline import comicify as K
    plain, dys = family._base("Bold", it, False, True), family._dys_base("Bold", it)   # the base _dys_base reads (one cache key)
    alt = K.dyslexic_floor("Bold", 0.0)
    changed = {n for n in plain if dys[n].path is not plain[n].path}
    assert {"uni2157", "threeeighths"} <= changed <= set(alt)
    for n in ("uni2157", "threeeighths"):
        assert sans.ink(dys[n].path) >= K.FLOOR * K._area(K._styled("SemiBold", 0.0, n)[0]), n
        assert sans.ink(dys[n].path) > sans.ink(plain[n].path), n


def test_level_bars_stay_apart():
    """€ ¥: the vertical growth made one bar of the two from Regular up; they give up some of it."""
    gs = spaced()
    box = (0.0, gs["x"].bounds[3], gs["H"].bounds[3])
    for w in ("Regular", "Bold"):
        for ch in "€¥∊":
            g = gs[gs.by_unicode()[ord(ch)]]
            args = (gs, g, *slab.params(w), *box)
            r = slab.rule(gs, g, *box)
            assert comicify.shut(g.path, slab._drawn(*args).path, False) >= slab.SHUT > comicify.shut(g.path, slab._glyph(*args, r).path, False), (ch, w)


def test_notch_rule_is_one_decision():
    """The rule against filled notches was applied weight by weight: м came out 12% wider at Bold alone, ⊈ a quarter
    lighter at Regular than at Light. It is decided once: widths and ink grow in even steps."""
    gs = spaced()
    box = (0.0, gs["x"].bounds[3], gs["H"].bounds[3])
    for ch in "мҜ⊈№⁴":
        g = gs[gs.by_unicode()[ord(ch)]]
        r = slab.rule(gs, g, *box)
        assert r != (1.0, 1.0, None), ch
        drawn = [slab._glyph(gs, g, *slab.params(w), *box, r) for w in C.WEIGHTS]
        adv, ink = [q.adv for q in drawn], [sans.ink(q.path) for q in drawn]
        assert all(0 <= b - a < 0.09 * a for a, b in zip(adv, adv[1:])), (ch, adv)
        assert all(b >= 0.99 * a for a, b in zip(ink, ink[1:])), (ch, ink)
    four = [slab.rule(gs, gs[n], *box) for n in ("uni2074", "uni2084", "four.numr", "four.dnom")]
    assert four[0] == four[1] == four[2] == four[3], four  # (its notch was shut from Medium up)


@pytest.mark.parametrize("w,it", [("Regular", False), ("Bold", True)])
def test_commas_and_cedillas_hang_clear(w, it):
    """A comma under a letter moves down until GAP is left (ș ț ļ Ģ were cut apart, with ragged ends). A cedilla takes the
    vertical growth its hook has room for, its letter grows as the plain letter (Regular ş had its terminal 2 units off the
    spine, the italics ragged slits)."""
    gs = bare("Slab", w, it)
    for ch, base in ("șs", "țt", "ļl", "ņn", "ĢG"):
        parts = sorted(P.pieces(g_of(gs, ch).path), key=lambda q: q.bounds[1])
        assert len(parts) == 2 and bounds(g_of(gs, base).path)[1] - parts[0].bounds[3] >= slab.GAP - 2, ch
    for ch in "ďľť":  # (the caron was cut out of the stem)
        a, b = P.pieces(embolden(g_of(gs, ch).path, 0.5 * slab.GAP - 3)), P.pieces(g_of(gs, ch).path)
        assert len(a) == len(b) == 2, ch
    upper = lambda g: sans.ink(intersect(g.path, rect(-500, 60, 1500, 1200)))  # noqa: E731
    for ch, base in ("şs", "çc", "ŞS", "ÇC"):
        assert upper(g_of(gs, ch)) == pytest.approx(upper(g_of(gs, base)), rel=0.005), ch
        assert slab._mouth(intersect(up(g_of(gs, ch).path, it), rect(-500, -500, 1500, -20))), ch
