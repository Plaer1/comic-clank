"""S8: slab detection, i/j dots, spacing, calt advances. Serif stage vs its Sans input (glyph level)."""
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import config as C, eye, family, features, proportional, serif, topology
from pipeline.geom import bounds, intersect, is_empty, translate
from pipeline.proof import names_for_text

AZ = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


@lru_cache(maxsize=None)
def pair(w, it):
    """(Sans, Serif) at glyph level: the stage on its real input, no features/kerning."""
    base = family._base(w, it, False)
    try:
        base = proportional.proportionalize(base, "Serif")
    except Exception:  # proportional is being refit in parallel: test on the unspaced base
        pass
    return base, serif.serifize(base, w, it)


def slabs(gs, w, it, text):
    rep = {}
    serif.serifize(gs, w, it, report=rep)
    return {c: rep[n] for c, n in zip(text, names_for_text(gs, text))}


@pytest.mark.parametrize("it", [False, True])
def test_bar_letters_get_slabs(it):
    sans, _ = pair("Regular", it)
    got = slabs(sans, "Regular", it, "BDEFPRHnmrupdl")
    assert all(got.values()), got


def test_no_slabs_on_vertices_hooks_bowls():
    """New base: flared apexes, hooks and bowl tops are wide like stem ends but are not ends."""
    sans, _ = pair("Regular", False)
    got = slabs(sans, "Regular", False, "AVWvwMJatoesCGSz")
    assert got == dict(A=2, V=2, W=2, v=2, w=2, M=2, J=0, a=1, t=1, o=0, e=0, s=0, C=0, G=0, S=0, z=0), got


def test_flat_base_keeps_slab_look():
    flat = serif.Slabber(family._base("Bold", False, False, flat=True), "Bold")
    new = serif.Slabber(family._base("Bold", False, False), "Bold")
    assert flat.flat and flat.S == C.stem("Bold", flat=True) and flat.dext == flat.ext
    assert not new.flat and new.S == C.stem("Bold") and new.E > 1.2 * new.S


def test_eye_glyphs_stay_sans():
    sans, _ = pair("Regular", False)
    assert not set(C.EYE) & set(serif.letters(eye.add_eye(sans, "Serif", "Regular")))


@pytest.mark.parametrize("w,it", [("Regular", False), ("Regular", True), ("Bold", False)])
def test_dots_never_slabbed(w, it):
    """Bold: the slit under the dot is thinner than the tolerance for a stem end."""
    sans, srf = pair(w, it)
    assert all(slabs(sans, w, it, "ij").values())  # the stems still get theirs
    for n in names_for_text(sans, "ij"):
        dot = lambda g: max(g.path.contours, key=lambda c: c.bounds[1]).bounds
        a, b = dot(sans[n]), dot(srf[n])
        assert b[2] - b[0] == pytest.approx(a[2] - a[0], abs=0.5)


def test_input_untouched_and_non_letters_sans():
    sans, srf = pair("Regular", False)
    before = {n: (g.adv, bounds(g.path)) for n, g in sans.items()}
    serif.serifize(sans, "Regular", False)
    assert {n: (g.adv, bounds(g.path)) for n, g in sans.items()} == before
    for n in names_for_text(sans, "0123456789.,;:!?(){}[]<>=+-*/#%&@"):
        assert srf[n].adv == sans[n].adv and bounds(srf[n].path) == bounds(sans[n].path)


@pytest.mark.parametrize("w,it", [("Regular", False), ("Bold", True)])
def test_no_new_collisions(w, it):
    def hits(gs):
        names = names_for_text(gs, AZ)
        return {(a, b) for a in names for b in names
                if bounds(gs[a].path)[2] > gs[a].adv + bounds(gs[b].path)[0]
                and not is_empty(intersect(gs[a].path, translate(gs[b].path, gs[a].adv)))}
    sans, srf = pair(w, it)
    assert hits(srf) <= hits(sans)


def test_calt_advances_follow_sources():
    sans, srf = pair("Regular", False)
    for n, s in features.calt_sources().items():
        if n in sans and s in sans:
            assert srf[n].adv - srf[s].adv == pytest.approx(sans[n].adv - sans[s].adv, abs=0.01), n


@pytest.mark.parametrize("w,it", [("Regular", False), ("Bold", False), ("Bold", True)])
def test_slabs_stay_inside_advance(w, it):
    """Incl. the calt pairs (j/l.salt_low, Eta, Alpha): source and variant share the larger growth."""
    def over(g):
        b = bounds(g.path)
        return max(-b[0], b[2] - g.adv, 0)
    sans, srf = pair(w, it)
    bad = {n: round(over(srf[n]) - over(sans[n])) for n in serif.letters(sans) if over(srf[n]) > over(sans[n]) + 5}
    assert not bad, bad


def test_greek_lowercase_stays_sans():
    sans, srf = pair("Regular", False)
    names = names_for_text(sans, "αβγδεζηθικλμνξοπρστυφχψωάέήίόύώ")
    assert names and all(srf[n].adv == sans[n].adv and bounds(srf[n].path) == bounds(sans[n].path) for n in names)
    assert all(slabs(sans, "Regular", False, "ΓΠΗΜΝ").values())  # Greek capitals keep slabs
    assert all(slabs(sans, "Regular", False, "пнишр").values())  # Cyrillic lowercase keeps slabs


def test_no_topology_defects_added():
    """Slabs add no pocket, fill no counter and break no letter (Serif Bold)."""
    sans, ser = pair("Bold", False)
    was, now = topology.defects(sans), topology.defects(ser)
    added = {k: sorted(set(now[k]) - set(was[k])) for k in topology.KINDS[:3]}
    assert not any(added.values()), added


@pytest.mark.parametrize("w,it", [("Regular", False), ("Bold", False), ("Bold", True)])
def test_k_like_K_and_plain_ticks(w, it):
    """k: stem top and foot, arm (ends over the x line) and leg, like K; Bold k's leg meets the
    stem early and keeps its foot. The descending ticks of Cyrillic De, Tse, Shcha are no feet."""
    sans, _ = pair(w, it)
    got = slabs(sans, w, it, "kKДдЦцЩщ")
    assert got == dict(zip("kKДдЦцЩщ", (4, 4, 2, 2, 3, 3, 4, 4))), got


@pytest.mark.parametrize("w", ["Light", "SemiBold"])
def test_weights_share_one_slab_decision(w):
    """Found per weight, Serif SemiBold A had no left foot, Light И two slabs of four and D one of two, and Light's
    Greek breathings had slabs of their own (sources/derived/serif-ends.json; an accented letter takes its plain one's)."""
    sans, _ = pair(w, False)
    got = slabs(sans, w, False, "AИDΩ")
    assert got == dict(zip("AИDΩ", (2, 4, 2, 2))), got
    got = slabs(sans, w, False, "ΕἙΥὙΩὯ")
    assert (got["Ἑ"], got["Ὑ"], got["Ὧ"]) == (got["Ε"], got["Υ"], got["Ω"]), got


def test_an_end_the_weights_agree_on_is_made():
    """Slabber.made: a stem end this weight's outline hides from `found` still gets its slab; none where there is no stroke."""
    sans, _ = pair("SemiBold", False)
    sl, p = serif.Slabber(sans, "SemiBold"), sans["A"].path
    want = serif.agreed()["serif"]["A"]
    made = [sl.made(p, e) for e in want]
    assert all(r is not None for r in made) and all(abs(serif.describe(p, r)[1] - e[1]) < 0.14 for r, e in zip(made, want))
    assert sl.made(p, (1, 0.5, 0.0, True, True, False)) is None  # between A's feet


def test_a_hooks_slab_is_its_tips():
    """ŋ ƒ ђ: at SemiBold and Bold the hook was read as a vertical stem's end, and its slab ran out under the stem."""
    for w in ("Regular", "Bold"):
        sans, _ = pair(w, False)
        sl, by = serif.Slabber(sans, w), sans.by_unicode()
        for ch in "ŋђ":
            p = sans[by[ord(ch)]].path
            hook = [r for r in sl.found(p, True) if r[7] > 0 and r[1] < -100]
            assert len(hook) == 1 and hook[0][4] and hook[0][2] < bounds(p)[2], (ch, w, hook)


def test_the_stem_behind_an_end_is_no_diagonal():
    """Behind the right top of SemiBold и the diagonal is narrower than the stem by a hair: the slab was measured from it,
    lay over the diagonal, walled in a pocket and was left off (й ѝ ӣ ӥ too); Medium and SemiBold И's sat 46 units left."""
    for w in ("Regular", "SemiBold"):
        sans, _ = pair(w, False)
        assert slabs(sans, w, False, "ий") == {"и": 4, "й": 4}, w
        sl, by = serif.Slabber(sans, w), sans.by_unicode()
        p = sans[by[ord("И")]].path
        right = max(sl.ends(p, False, None, by[ord("И")]), key=lambda r: r[2] if r[1] > 400 else -1)
        assert (right[2] - bounds(p)[2]) / sl.S == pytest.approx(0.4, abs=0.05), (w, right)


@pytest.mark.parametrize("it", [False, True])
def test_slab_serifs_accented_letters_have_their_letters_slabs(it):
    """Found on their own outline, â û ț had no slab a u t has, Ἂ Ὡ had one on the breathing, Ç ş on the cedilla, and
    the italic S one on top."""
    flat = proportional.proportionalize(family._base("Bold", it, False, flat=True), "Sans")
    rep, by = {}, flat.by_unicode()
    serif.serifize(flat, "Bold", it, report=rep)
    for a, b in ("âa", "ûu", "ĝg", "ŕr", "țt", "ļl", "ŗr", "ĹL", "ĤH", "ŁL", "ÇC", "çc", "şs", "ҙз", "ἊΑ", "ὩΩ"):
        assert rep[by[ord(a)]] == rep[by[ord(b)]], (a, rep[by[ord(a)]], rep[by[ord(b)]])
    # A had no left foot, K no leg's, i no flag (ı î ï had one), M and З a slab on one top
    got = {c: rep[by[ord(c)]] for c in "SAKMZkmwiіíıЗ"}
    assert got == dict(S=0, A=2, K=4, M=2, Z=got["Z"], k=4, m=4, w=2, i=2, і=2, í=2, ı=2, З=0), got
