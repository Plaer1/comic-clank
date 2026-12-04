"""Comic Clank Serif Dyslexic and Serif Dyslexic Mono (owner, 2026-11-28): Serif's slabs on the Dyslexic letters.

Stage tests slab the real input (dyslexify, then proportionalize and unweld, as pipeline/family.py does) for
Regular and Bold Italic; one test builds Serif Dyslexic Mono Regular end to end. Slow: several minutes.
"""
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import assemble, config as C, dyslexic, family, proportional, serif, topology, unweld  # noqa: E402
from pipeline.geom import bounds, intersect, is_empty, rect, translate  # noqa: E402
from pipeline.glyphs import G, GlyphSet  # noqa: E402
from pipeline.proof import names_for_text  # noqa: E402

AZ = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
STYLES = [("Regular", False), ("Bold", True)]
NEW = {"SerifDyslexic": ("Comic Clank Serif Dyslexic", False), "SerifDyslexicMono": ("Comic Clank Serif Dyslexic Mono", True)}


@lru_cache(maxsize=None)
def pair(w, it):
    """(Dyslexic, Serif Dyslexic) at glyph level: the serif stage on its real input, no features."""
    dys = dyslexic.dyslexify(lambda x: family._base(x, it, False, True), w, it)
    dys = unweld.unweld(proportional.proportionalize(dys, "SerifDyslexic"))
    return dys, serif.serifize(dys, w, it)


def slabber(gs, w, it):
    return serif.Slabber(serif._upright(gs, it) if it else gs, w)


def slabs(gs, w, it, text):
    rep = {}
    serif.serifize(gs, w, it, report=rep)
    return {c: rep[n] for c, n in zip(text, names_for_text(gs, text))}


def runs(gs, ch, y):
    return sorted((c.bounds[0], c.bounds[2]) for c in intersect(gs[gs.by_unicode()[ord(ch)]].path, rect(-3000, y - 1, 6000, y + 1)).contours)


def test_families_and_names():
    for key, (name, mono) in NEW.items():
        assert C.FAMILIES[key] == dict(name=name, mono=mono, serif=True, dyslexic=True)
        legacy = [assemble.legacy_family(name, w) for w in C.WEIGHTS]
        assert len(set(legacy)) == 4 and max(map(len, legacy)) <= 31  # Regular and Bold share nameID 1
        for w, it in C.STYLES:
            assert C.file_stem(key, w, it) == f"{name.replace(' ', '')}-{C.style_name(w, it).replace(' ', '')}"
        assert C.var_stem(key, True) == f"{name.replace(' ', '')}-Italic[wght]"
    assert not [k for k, f in C.FAMILIES.items() if f.get("slab") and f["dyslexic"]]  # owner: no Slab variants for now
    assert [assemble.legacy_family("Comic Clank Serif Dyslexic", w) for w in ("Light", "Medium", "SemiBold")] == [
        "Comic Clank Serif Dyslexic Lt", "Comic Clank Serif Dyslexic Med", "Comic Clank Serif Dyslexic Semi"]
    assert [assemble.legacy_family("Comic Clank Serif Dyslexic Mono", w) for w in ("Light", "Medium", "SemiBold")] == [
        "Comic Clank Serif Dys Mono Lt", "Comic Clank Serif Dys Mono Med", "Comic Clank Serif Dys Mono Semi"]
    # the other families keep their names
    assert [assemble.legacy_family(n, w) for n, w in (("Comic Clank Dyslexic Mono", "Light"), ("Comic Clank Dyslexic Mono", "Medium"),
                                                     ("Comic Clank Serif Mono", "SemiBold"), ("Comic Clank Slab Serif", "SemiBold"))] == [
        "Comic Clank Dyslexic Mono Light", "Comic Clank Dyslexic Mono Med", "Comic Clank Serif Mono SemiBold", "Comic Clank Slab Serif SemiBold"]


def test_ufo_names():
    gs = GlyphSet({"H": G("H", rect(50, 0, 150, 700), 600, [0x48])})
    for key, (name, mono) in NEW.items():
        for w, it in (("Light", True), ("Bold", False)):
            i = assemble.to_ufo(gs, key, w, it).info
            assert (i.familyName, i.styleName, i.postscriptFontName) == (name, C.style_name(w, it), C.file_stem(key, w, it))
            assert i.styleMapFamilyName == assemble.legacy_family(name, w)
            assert i.xHeight == round(C.xh(True)) and i.postscriptIsFixedPitch == mono


@pytest.mark.parametrize("w,it", STYLES)
def test_dyslexic_mode(w, it):
    """The Dyslexic rules switch on for the wedge stroke only: Serif and Serif Mono stay as they were."""
    dys, _ = pair(w, it)
    sl = slabber(dys, w, it)
    assert sl.dys and sl.Eb > sl.E and sl.hb > sl.h
    if (w, it) == ("Regular", False):
        assert not serif.Slabber(family._base(w, it, False), w).dys


@pytest.mark.parametrize("w,it", STYLES)
def test_slabs_on_true_stem_ends(w, it):
    """Serif's slabs, less what the Dyslexic cues already do: the entry spurs of n m p are their head serifs,
    the toes of d l t u and q's tail their foot serifs (l and t take a slab on the left of the toe), the
    tucked joins of b d u stay open. The flat-cut tail of Q and the vertices of V W M are no feet; d's
    short ascender takes its flag."""
    dys, _ = pair(w, it)
    got = slabs(dys, w, it, "HnmhbdlpquiAVWMQkKxytDE")
    assert got == dict(H=4, n=2, m=3, h=3, b=2, d=1, l=2, p=1, q=0, u=2, i=2, A=2, V=2, W=2, M=2, Q=0,
                       k=4, K=4, x=4, y=3, t=1, D=2, E=2), got
    # Cyrillic as Serif has it (2026-11-28 review): Й й judged under their breve, и й's right stem where the
    # diagonal joins it, Ю's stem under its bowl, я's stem, ж ш's heavy middle stems; no foot on в's bowl.
    # Bold Italic finds the same since the Medium-Bold Italic Dyslexic sets are composed as italics (compose._is_italic,
    # 2026-11-29); before, the right foot of ж and the middle top of ш were missed there (ш's is the slab whose band cut once
    # came back as the band itself: see serifize's `measured`).
    got = slabs(dys, w, it, "ИиЙйЮяжшвЖнп")
    want = dict(zip("ИиЙйЮяжшвЖнп", (3, 4, 3, 4, 2, 3, 6, 5, 2, 6, 4, 4)))
    assert got == want, got


@pytest.mark.parametrize("w,it", STYLES)
def test_cues_kept(w, it):
    """Slabs keep off the Dyslexic cues: the white of b d u's tucked joins and the spur of n are as drawn."""
    dys, srf = pair(w, it)
    for ch in "bdu":  # the tucked join: white between stem and bowl, low down
        a, b = runs(dys, ch, 20), runs(srf, ch, 20)
        white = lambda r: [round(r[i + 1][0] - r[i][1]) for i in range(len(r) - 1)]  # noqa: E731
        assert len(a) == len(b) == 2 and white(a) == pytest.approx(white(b), abs=1), (ch, a, b)
    y = bounds(dys["n"].path)[3] - 30  # the spur's height: no flag on top of it
    a, b = runs(dys, "n", y), runs(srf, "n", y)
    assert [round(r[1] - r[0]) for r in a] == pytest.approx([round(r[1] - r[0]) for r in b], abs=1), (a, b)


@pytest.mark.parametrize("w,it", STYLES)
def test_counters_stay_open(w, it):
    """Feet slabs are heavier than the top ones, and take at most a fifth each of the white between the
    feet over their height (between the feet's extremes there): 60% of it stays between two slabs."""
    dys, srf = pair(w, it)
    hb = slabber(dys, w, it).hb
    for ch in "nmhHMNП":
        p = dys[dys.by_unicode()[ord(ch)]].path
        band = sorted((c.bounds[0], c.bounds[2]) for c in intersect(p, rect(-3000, 2, 6000, hb - 2)).contours)
        b = runs(srf, ch, 0.5 * hb)
        assert len(band) == len(b), (ch, band, b)
        for i in range(len(b) - 1):
            assert b[i + 1][0] - b[i][1] >= 0.6 * (band[i + 1][0] - band[i][1]) - 1, (ch, i, band, b)


@pytest.mark.parametrize("w,it", STYLES)
def test_no_topology_defects_added(w, it):
    """Slabs add no pocket, fill no counter and break no letter."""
    dys, srf = pair(w, it)
    was, now = topology.defects(dys), topology.defects(srf)
    added = {k: sorted(set(now[k]) - set(was[k])) for k in topology.KINDS[:3]}
    assert not any(added.values()), added


@pytest.mark.parametrize("w,it", STYLES)
def test_no_new_collisions_and_inside_advance(w, it):
    dys, srf = pair(w, it)

    def hits(gs):
        names = names_for_text(gs, AZ)
        return {(a, b) for a in names for b in names
                if bounds(gs[a].path)[2] > gs[a].adv + bounds(gs[b].path)[0]
                and not is_empty(intersect(gs[a].path, translate(gs[b].path, gs[a].adv)))}

    def over(g):
        b = bounds(g.path)
        return max(-b[0], b[2] - g.adv, 0)

    assert hits(srf) <= hits(dys)
    bad = {n: round(over(srf[n]) - over(dys[n])) for n in serif.letters(dys) if over(srf[n]) > over(dys[n]) + 5}
    assert not bad, bad


@pytest.mark.parametrize("w,it", STYLES)
def test_slabs_widen_a_letter_a_little(w, it):
    """Slab spacing is read off band cuts at each slab's height; a cut skia returned as a piece of the band itself made
    Serif Dyslexic Bold Italic ш 3011 units wider (advance 1367 -> 4342). No letter grows by 300 units or more."""
    dys, srf = pair(w, it)
    bad = {n: round(srf[n].adv - dys[n].adv) for n in serif.letters(dys) if srf[n].adv - dys[n].adv >= 300}
    assert not bad, bad


def test_build_mono_regular():
    """End to end: Serif Dyslexic Mono Regular keeps every advance in the cell (East Asian wide: two cells)."""
    gs = family.build("SerifDyslexicMono", "Regular", False)
    wide = {n for u, n in gs.by_unicode().items() if unicodedata.east_asian_width(chr(u)) in "WF"}
    bad = [n for n, g in gs.items() if round(g.adv) not in ((0,) if g.mark else (C.MONO_ADV, 2 * C.MONO_ADV) if n in wide else (C.MONO_ADV,))]
    assert not bad, bad[:10]


def test_slab_covers_a_leaning_tip():
    """The arms of ж lean out past the run their slab is placed on: the tip stood up to 32 units out of it, a beak."""
    _, gs = pair("Regular", False)
    top = bounds(gs[gs.by_unicode()[ord("ж")]].path)[3]
    for left in (True, False):
        edge = lambda d: runs(gs, "ж", top - d)[0 if left else -1][0 if left else 1]  # noqa: E731, B023
        assert (edge(4) - edge(22)) * (1 if left else -1) >= 0, (left, edge(4), edge(22))  # the round end: widest below the top edge


def test_hooks_have_their_slab_at_every_weight():
    """The hook of ŋ ƒ ends 52 units over p's foot up to Regular, 48 from Medium: it had a slab from Medium on only."""
    got = [slabs(pair(*st)[0], *st, "ŋƒ") for st in STYLES]
    assert got[0] == got[1], got
