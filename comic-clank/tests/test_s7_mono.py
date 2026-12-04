"""S7: Comic Clank Mono / Dyslexic Mono fitting, on the pre-mono glyph sets (no fontmake)."""
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config as C, dyslexic, dynamics, family, mono, topology  # noqa: E402
from pipeline.geom import bounds, clean, intersect, is_empty, rect, scale, stem_widths, translate, union  # noqa: E402
from pipeline.glyphs import G, GlyphSet  # noqa: E402

CELL_FIXED = (".liga", ".spacer", ".seq")
# (weight, italic, dyslexic, serif): serif=False is Mono / Dyslexic Mono, serif=True the serif families' mono forms
STYLES = [("Regular", False, False, False), ("Regular", True, False, False), ("Bold", False, False, False),
          ("Regular", False, True, False), ("Regular", False, False, True)]


@lru_cache(maxsize=None)
def sets(weight="Regular", it=False, dys=False, serif=False):
    """(input to the mono stage, its output). serif=True runs the serif families' mono forms on the
    same sans input (Serif Mono's own input has its slabs already)."""
    if dys:
        base = dyslexic.dyslexify(lambda w: family._base(w, it, False, True), weight, it)
    else:
        base = family._base(weight, it, False)
    return base, mono.monospace(base, weight, dys, serif=serif)


def g(gs, ch):
    return gs[gs.by_unicode()[ord(ch)]]


def ink_of(base, dys):
    return mono._Fitter(base, 0, mono._italic_tan(base), dys).ink  # italics judged deslanted


@pytest.mark.parametrize("style", STYLES)
def test_advances(style):
    _, gs = sets(*style)
    bad = [n for n, x in gs.items() if x.adv != (0 if x.mark else C.MONO_ADV * (2 if mono.wide(x) else 1))]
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
def test_serif_mono_forms(dys):
    base, gs = sets("Regular", False, dys, serif=True)
    for ch, grow in (("i", 60), ("l", 60), ("ł", 60), ("r", 20), ("j", -2)):  # j's flag sits over its hook
        x0, _, x1, _ = bounds(g(gs, ch).path)
        bx0, _, bx1, _ = bounds(g(base, ch).path)
        assert x1 - x0 > bx1 - bx0 + grow, ch  # flag/foot spread across the cell
    # accented i keeps the base's stem position
    i, ia = g(gs, "i"), g(gs, "í")
    assert bounds(i.path)[1] == pytest.approx(bounds(ia.path)[1], abs=1)
    assert stem_widths(i.path, 250) == pytest.approx(stem_widths(ia.path, 250), abs=1)


def _stem_mid(p):
    a, b = mono._stem(p, "i")
    return (a + b) / 2


@pytest.mark.parametrize("dys", [False, True])
def test_sans_mono_letters_plain(dys):
    """Mono / Dyslexic Mono (owner, 2026-11-28: the serifs are Serif Mono's): i j l r and every form
    of them as Sans draws them, moved into the cell; Fira's slabbed i j l art drawn with them."""
    base, gs = sets("Regular", False, dys)
    for ch in "ijlrıȷłíľŀіјӏ":
        x0, _, x1, _ = bounds(g(gs, ch).path)
        bx0, _, bx1, _ = bounds(g(base, ch).path)
        assert x1 - x0 == pytest.approx(bx1 - bx0, abs=0.5), ch  # no flag, foot or tail added
    # accented i keeps its base's fit: í is built on ı and moves exactly as ı does
    i, ia = g(gs, "i"), g(gs, "í")
    assert bounds(i.path)[1] == pytest.approx(bounds(ia.path)[1], abs=1)
    assert stem_widths(i.path, 250) == pytest.approx(stem_widths(ia.path, 250), abs=1)
    shift = [bounds(g(gs, ch).path)[0] - bounds(g(base, ch).path)[0] for ch in "íı"]
    assert shift[0] == pytest.approx(shift[1], abs=0.5)
    # ι is ı (Fira's is a mono form with flags); its accented forms keep their marks where they sat over the stem
    assert bounds(g(gs, "ι").path) == pytest.approx(bounds(g(gs, "ı").path))
    for ch in "ίϊΐἰἱἶῒ":
        new, old = g(gs, ch).path, g(base, ch).path
        assert topology.of_path(new) == topology.of_path(old), ch
        assert _stem_mid(new) == pytest.approx(_stem_mid(g(gs, "ı").path), abs=1), ch
        top = [bounds(c)[0] - _stem_mid(p) for p in (new, old) for c in [max(dynamics.components(p), key=lambda c: bounds(c)[3])]]
        assert top[0] == pytest.approx(top[1], abs=1), ch  # the highest mark, measured from the stem
    # the calt forms after f F I T and the ss10 letter ligatures: the letters, each in its cell
    for n, parts in (("i.salt_low", "i"), ("j.salt_low", "j"), ("l.salt_low", "l"), ("f_i.liga.ss10", "fi"), ("F_l.liga.ss10", "Fl")):
        want = [translate(g(gs, c).path, C.MONO_ADV * (k + 1 - len(parts))) for k, c in enumerate(parts)]
        wb = [bounds(p) for p in want]
        assert bounds(gs[n].path) == pytest.approx((min(b[0] for b in wb), min(b[1] for b in wb),
                                                    max(b[2] for b in wb), max(b[3] for b in wb)), abs=0.5), n
    assert gs["f_t.liga.ss10"].path is base["f_t.liga.ss10"].path  # no slabbed letter in it: Fira's art stays
    # ĳ Ĳ (Fira's art has slabbed letters): the plain pair as typed, fitted into the one cell at the letters' weight
    for ch, pair in (("ĳ", "ij"), ("Ĳ", "IJ")):
        p, parts = g(gs, ch).path, [g(base, c).path for c in pair]
        assert topology.of_path(p) == tuple(map(sum, zip(*map(topology.of_path, parts)))), ch  # pieces apart, none lost
        x0, _, x1, _ = bounds(p)
        assert 0 <= x0 and x1 <= C.MONO_ADV, ch
        y = sum(bounds(parts[0])[1::2]) / 2  # the first letter's mid height, where the condense puts the weight back
        now, was = sorted(stem_widths(p, y)), sorted(w for q in parts for w in stem_widths(q, y))
        assert len(now) == len(was) and all(abs(n - w) / w < 0.05 for n, w in zip(now, was)), (ch, was, now)


@pytest.mark.parametrize("style", STYLES)
def test_fira_cells_and_marks_untouched(style):
    base, gs = sets(*style)
    weight, _, dys, serif = style
    fitter = mono._Fitter(base, mono.target_stem(weight, dys), mono._italic_tan(base), dys, serif)
    refit = 0
    for n, x in gs.items():
        if x.mark or fitter.fixed(base[n]):
            # the sans families draw Fira's slabbed i j l art (ι, i.salt_low, f_i.liga.ss10) with their plain letters;
            # East Asian wide characters keep Fira's drawing, moved to the middle of their two cells
            assert (x.path is base[n].path or not serif and fitter.plain_art(base[n]) is not None
                    or mono.wide(x) and bounds(x.path) == bounds(translate(base[n].path, C.MONO_ADV / 2))), n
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
    base, gs = sets("SemiBold", serif=True)
    assert topology.of_path(g(base, "ł").path) == topology.of_path(g(gs, "ł").path) == (1, 0)
    stem = mono._stem(g(base, "ł").path, "l")
    assert stem[1] - stem[0] > 0.8 * C.stem("SemiBold"), stem  # the stem, not the slash tip (half as wide)


@pytest.mark.parametrize("serif", [False, True])
def test_stage_adds_no_topology_defects(serif):
    base, gs = sets("SemiBold", serif=serif)
    was, now = topology.defects(base), topology.defects(gs)
    added = {k: sorted(set(now[k]) - set(was[k])) for k in topology.KINDS if k != "merged"}
    assert not any(added.values()), added  # ĳ Ĳ (two letters in the sans monos) are in topology.REDRAWN


def _carried(base, letter):
    """Share of the base letter's ink inside the accented letter, lined up on the base's mid-height runs."""
    _, y0, _, y1 = bounds(base)
    ra, rl = mono._runs(base, (y0 + y1) / 2), mono._runs(letter, (y0 + y1) / 2)
    return max(abs(intersect(translate(base, dx), letter).area) / abs(clean(base).area)
               for dx in {0.0, rl[0][0] - ra[0][0], rl[-1][1] - ra[-1][1]})


@pytest.mark.parametrize("style,letters", [(("Regular", False, True, False), "ųďĥĄӸѶ"), (("Bold", False, False, False), "Ӝď")])
def test_accented_letters_keep_their_base(style, letters):
    """An accented letter wider than the cell under its base's fit keeps that fit: its marks move in or narrow.
    Squeezed as a whole, Dyslexic Mono ų kept 0.76 of u, ĥ 0.90 of h, Ӹ 0.90 of Ы (2026-11-29 audit)."""
    base, gs = sets(*style)
    ink = ink_of(base, style[2])
    for ch in letters:
        b = unicodedata.normalize("NFD", ch)[0]
        assert _carried(g(gs, b).path, g(gs, ch).path) > 0.97, ch
        (x0, _, x1, _), (bx0, _, bx1, _) = ink(g(gs, ch).path), ink(g(gs, b).path)
        # in the cell, or no wider than its base where Fira draws that past the cell edges (Ы, Ѵ)
        assert min(-0.5, bx0 - 0.5) <= x0 and x1 <= max(C.MONO_ADV + 0.5, bx1 + 0.5), (ch, x0, x1)


@pytest.mark.parametrize("style,chars", [(("Regular", False, True, False), "½"), (("Bold", False, False, False), "Љ")])
def test_condensed_glyphs_use_their_room(style, chars):
    """The condense planned room for outer strokes it then could not find or stretch (a bowl read as a stroke):
    Dyslexic Mono Regular ½ came out 343 wide, Bold Љ and Ж lost a quarter of their ink."""
    base, gs = sets(*style)
    ink = ink_of(base, style[2])
    for ch in chars:
        x0, _, x1, _ = ink(g(base, ch).path)
        room = min(mono.ROOM_MAX, mono.ROOM + mono.ROOM_GROW * (x1 - x0 - mono.ROOM))
        x0, _, x1, _ = ink(g(gs, ch).path)
        assert x1 - x0 > room - 15, (ch, x1 - x0, room)


def test_greek_capitals_with_marks_beside():
    """Ἢ ᾋ Ὦ Ώ (breathings and accents at the capital's left): the letter condensed with its weight put back, the
    marks at their own weight; pieces kept, ink in the cell. Squeezed as a whole, the Bold marks were slivers (the
    glyph audit's spikes) and the ink fell between weights."""
    base, gs = sets("Bold")
    ink = ink_of(base, False)
    r = mono.SLIVER_R * C.stem("Bold")
    for ch in "ἪᾋὮΏ":
        p, q = g(gs, ch).path, g(base, ch).path
        assert topology.of_path(p) == topology.of_path(q), ch
        x0, _, x1, _ = ink(p)
        assert -0.5 <= x0 and x1 <= C.MONO_ADV + 0.5, (ch, x0, x1)
        assert mono.slivers(p, r) < mono.slivers(q, r) + 0.02, ch


def test_serif_mono_iogonek_keeps_its_foot():
    """į in the serif monos: the foot stays on the baseline above the joined ogonek. It was drawn at the ogonek's
    bottom, hidden in it (i inside į: 0.54 in Serif Dyslexic Mono Medium, 0.80 in Serif Mono Regular)."""
    base, gs = sets("Regular", False, False, True)
    y = 0.3 * C.stem("Regular")  # inside the foot stroke, which stands on the baseline
    width = lambda ch: max(b - a for a, b in mono._runs(g(gs, ch).path, y))  # noqa: E731
    assert width("į") > 0.95 * width("i"), (width("į"), width("i"))


def test_marks_beside_a_capital_are_grown_apart():
    """Ἷ's perispomeni over its psili, scaled to 0.6 beside the Ι at Dyslexic Bold (opening by 0.2 stem, 31, ate them whole):
    each mark grown until nothing is a sliver, then moved apart until 8.5 units of white show (the audit's near is 8)."""
    f = mono._Fitter.__new__(mono._Fitter)
    f.stem = 155.0
    for pair in ([rect(0, 100, 200, 180), rect(40, 0, 130, 70)], [rect(0, 0, 80, 120), rect(100, 0, 190, 120)]):  # stacked, side by side
        small = [scale(p, 0.6, 0.6, 200, 0) for p in pair]
        assert all(mono.slivers(p, mono.SLIVER_R * f.stem) > 0.5 for p in small)  # thin as scaled
        out = dynamics.components(f.regrown(small, pair, 0.6))
        assert len(out) == 2
        r, own = mono.SLIVER_R * f.stem, max(mono.slivers(p, mono.SLIVER_R * f.stem) for p in pair)  # square corners: not 0
        assert all(mono.slivers(p, r) <= own + 0.02 for p in out)
        assert mono.white(out[0], out[1], 8.4)


def test_foot_gap():
    """The smallest white between neighbouring strokes near the baseline: what letter_beside's hairline rule reads (Ω's
    slab feet: Serif Mono Bold Italic Ὡ ᾩ had 0.25 units of it, closed by the later passes into a hole)."""
    feet = rect(0, 0, 100, 60)
    feet.addPath(rect(100.5, 0, 200, 60))
    feet.addPath(rect(0, 60, 200, 700))  # the arch above
    assert mono._foot_gap(feet) == pytest.approx(0.5, abs=0.05)
    assert mono._foot_gap(rect(0, 0, 100, 700)) is None  # one stroke: no gap


@pytest.mark.parametrize("style", STYLES)
def test_control_pictures_keep_their_drawing(style):
    """A control picture is a row of small letters that compose has set on the cell, not a form of its first letter: ␇ took B's
    condense and shift (Dyslexic Mono Bold Italic 0.84 of SemiBold's ink), ␉ stood at the cell's left edge."""
    base, gs = sets(*style)
    ink = ink_of(base, style[2])
    for ch in "␀␆␇␉␟␤":
        a, b = g(base, ch).path, g(gs, ch).path
        assert abs(clean(b).area) == pytest.approx(abs(clean(a).area), rel=0.03), ch  # ␆ is squeezed by 2.5% at Bold
        (a0, _, a1, _), (b0, _, b1, _) = ink(a), ink(b)
        room = mono.MARGIN / 2 - 0.5  # two in a row stay apart
        assert room <= b0 and b1 <= C.MONO_ADV - room and abs(a0 + a1 - b0 - b1) < 2 * mono.MARGIN + 1, (ch, b0, b1)


def test_fraction_half_a_unit_past_the_cell_is_kept():
    """Dyslexic Mono Bold Italic ⅞ ends at 620.3 and was squeezed, SemiBold's at 618.4 was kept: ink fell with weight."""
    f = mono._Fitter.__new__(mono._Fitter)
    f.tan = 0.0
    fira = lambda u, x1: G("x", rect(9, 0, x1, 600), C.MONO_ADV, [u], "fira")  # noqa: E731
    assert f.fixed(fira(0x215E, 620.3)) and not f.fixed(fira(0x215E, 620.7))
    assert not f.fixed(fira(0x416, 620.3))  # a letter is fitted, as it was


@pytest.mark.parametrize("ch", "¼¾")
def test_fraction_counters_stay_open(ch):
    """The weight put back after the condense may take half of the counter it leaves: Mono SemiBold ¼ kept 639 of 1670
    units^2, Dyslexic Mono SemiBold 421 of 1821 against Bold's 1110 (starved)."""
    base, gs = sets("SemiBold", serif=True)
    assert mono._counters(g(gs, ch).path)[0] > 0.45 * mono._counters(g(base, ch).path)[0]


def test_eta_feet_stay_apart():
    """Η's slab feet under its marks: Serif Dyslexic Mono SemiBold Ἢ ᾚ had 0.9 units between them at full weight (release 79),
    so the letter takes back 0.8 of it there."""
    eta = rect(110, 0, 250, 700)
    for r in ((550, 0, 690, 700), (250, 310, 550, 400), (40, 0, 320, 75), (480, 0, 760, 75), (40, 625, 320, 700), (480, 625, 760, 700)):
        eta = union(eta, rect(*r))
    f = mono._Fitter(GlyphSet({"Eta": G("Eta", eta, 800, [0x397], "fira")}), 140.0, 0.0, True, True)
    assert 0 < mono._foot_gap(f.condense(eta, 416, 1.0, grow=False, lighter=False)(eta)) < mono.FEET
    assert mono._foot_gap(f.letter_beside("Eta", eta, 416)) >= mono.HAIR_PLAIN


def test_hbolden_keeps_every_part(monkeypatch):
    """skia came back from the offset without Ԩ's hook (Serif Dyslexic Mono Light) and raised no error: such a
    result is refused and another stretch tried."""
    real, calls = mono.embolden, []

    def lossy(p, d):
        calls.append(d)
        q = real(p, d)
        return intersect(q, rect(-5000, 0, 5000, 50000)) if len(calls) == 1 else q
    p = union(rect(0, 0, 80, 700), rect(-100, -200, 60, 10))
    monkeypatch.setattr(mono, "embolden", lossy)
    q = mono.hbolden(p, 5)
    assert len(calls) == 2 and bounds(q)[1] < -195 and abs(q.area) > abs(p.area)


def test_dyslexic_ellipsis_dots_stay_alike():
    """Condensed like a letter, the middle dot of Dyslexic Mono SemiBold … was an inner stroke: 0.58 of the others."""
    f = mono._Fitter.__new__(mono._Fitter)
    f.dys, f.tan = True, 0.0
    p = rect(76, -11, 267, 181)
    for x in (333, 591):
        p = union(p, rect(x, -11, x + 191, 181))
    q = f.three_dots(G("ellipsis", p, 859, [0x2026]))
    areas = sorted(abs(c.area) for c in q.contours)
    x0, _, x1, _ = bounds(q)
    assert len(areas) == 3 and areas[0] > 0.99 * areas[-1] and 0 <= x0 and x1 <= mono.ADV


@pytest.mark.parametrize("ch", "XY")
def test_crossing_strokes_keep_their_weight(ch):
    """X and Y were read where their strokes cross or meet: the tip of a crotch, or one stroke, by chance. Mono Regular X
    was drawn lighter than its own strokes, Medium X not; Serif Mono Regular X 14% lighter (and Medium Y 16%)."""
    from pipeline import sans, serif
    for w in ("Regular", "Medium"):
        for slabs in (False, True):
            gs = sans.latin_core(w, False, C.SANS_DYNAMICS, C.SANS_EMBOLDEN[w])
            gs = serif.serifize(gs, w, False) if slabs else gs
            f = mono._Fitter(gs, mono.target_stem(w, False), 0.0, False, slabs)
            n = gs.by_unicode()[ord(ch)]
            a, b = (sum(hi - lo for lo, hi in mono._runs(p, 520)) for p in (gs[n].path, f.fit(n).path))
            assert b > 0.96 * a, (ch, w, slabs, a, b)


def test_v_is_read_clear_of_its_tip():
    """v was read where its white narrows to the tip at Medium and clear of it at SemiBold: Medium took the whole cell (590
    wide), SemiBold less (565). V likewise, with its strokes thinned at Bold."""
    from pipeline import dyslexic, sans, serif, unweld
    wide = []
    for w in ("Medium", "SemiBold"):
        gs = dyslexic.dyslexify(lambda x: sans.latin_core(x, False, 0.0, C.SANS_EMBOLDEN[x]), w, False, True)
        gs = serif.serifize(unweld.unweld(gs), w, False)
        x0, _, x1, _ = bounds(mono._Fitter(gs, mono.target_stem(w, True), 0.0, True, True).fit("v").path)
        wide.append(x1 - x0)
    assert 0 <= wide[1] - wide[0] < 15, wide


def test_scanline_survives_skia(monkeypatch):
    """skia refused one scanline of a Dyslexic Mono Italic glyph and the fit stopped: read a hair higher."""
    real, calls = mono.intersect, []

    def flaky(a, b):
        calls.append(b)
        if len(calls) == 1:
            raise mono.PathOpsError("operation did not succeed")
        return real(a, b)
    monkeypatch.setattr(mono, "intersect", flaky)
    assert mono._runs(rect(10, 0, 50, 100), 50) == [(10, 50)] and len(calls) == 2


@pytest.mark.parametrize("style", [("Regular", False, False, False), ("Regular", False, True, False)])
def test_dieresis_on_a_condensed_letter_keeps_its_dots(style):
    """Ẅ's dots were condensed with the W (ovals) and, where they welded, drawn whole: Serif Dyslexic Mono Bold's were
    twice as wide as SemiBold's."""
    _, gs = sets(*style)

    def ratio(ch):
        dots = sorted(dynamics.components(g(gs, ch).path), key=lambda c: -bounds(c)[1])[:2]
        return sum((bounds(c)[2] - bounds(c)[0]) / (bounds(c)[3] - bounds(c)[1]) for c in dots) / 2
    assert ratio("Ẅ") > 0.85 * ratio("Ü"), (ratio("Ẅ"), ratio("Ü"))
