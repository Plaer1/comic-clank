"""S12: Comic Clank Slab / Slab Serif (pipeline level, no fontmake)."""
import math
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import config as C, family, features, italic as I, proportional as P, sans, serif, slab, topology  # noqa: E402
from pipeline.geom import remap  # noqa: E402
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
