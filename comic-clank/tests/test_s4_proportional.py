"""S4: proportional widths, calt contract and ligature placement (pipeline level, no fontmake).
An extra check runs on the real TTF when $CC_BUILD_DIR (default build/) holds Sans Regular."""
import math
import os
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import config as C, dyslexic, family, features, proportional as P, topology  # noqa: E402

WIDE = "ШЩЖЮЫЉЊшщжюыљњ"


@lru_cache(maxsize=None)
def sans(it=False):
    return family.build("Sans", "Regular", it)


def g_of(gs, ch):
    return gs[gs.by_unicode()[ord(ch)]]


@pytest.mark.parametrize("it", [False, True])
def test_squeezed_letters_widened(it):
    gs = sans(it)
    for ch in WIDE:
        assert g_of(gs, ch).adv > 680, ch
    if not it:  # report: every WIDE letter reaches its target body width
        redrawn = {gs.by_unicode()[u] for u in topology.REDRAWN}  # set again from whole letters later (pipeline/rare.py)
        bad = [(n, r) for n, _, _, _, r in P.squeeze_report(family._base("Regular", False, False), gs)
               if r and r < 0.95 and n not in redrawn]
        assert not bad


def test_input_not_mutated():
    base = family._base("Regular", False, False)
    P.proportionalize(base, "Sans")
    assert base[base.by_unicode()[ord("Ш")]].adv == C.MONO_ADV


def test_cells_keep_600():
    gs, base = sans(), family._base("Regular", False, False)
    cm = base.by_unicode()
    for u in (0x2500, 0x2588, 0x2591, 0xE0B0):
        n = cm[u]
        assert gs[n].adv == C.MONO_ADV and gs[n].bounds == base[n].bounds, hex(u)


def test_fira_letters_proportional():
    """Every non-composite Fira letter is spaced by the model (a 600 advance can be a coincidence:
    Fira's straight caps already carry the model's 83/83 sidebearings, e.g. И П after S3's band fix)."""
    gs = sans()
    sp, cm = P.Spacing(gs), gs.by_unicode()
    off = []
    for n, g in gs.items():
        if g.origin != "fira" or g.components or not g.unicodes or not chr(g.unicodes[0]).isalpha() \
                or unicodedata.normalize("NFD", chr(g.unicodes[0]))[0] in P.HOMOGLYPHS:  # К ΐ: Latin base + spacing
            continue
        if P._is_cell(g, None) or P._letters(g, cm) or (s := sp.sbs(g.path, P._case(gs, g))) is None:  # ĳ: i + j
            continue
        lsb, rsb, lx, rx = s
        if abs(lx - lsb) > 2 or abs(g.adv - rx - rsb) > 2:
            off.append(n)
    assert not off, off


def test_homoglyphs_match_latin():
    gs = sans()
    for h, lat in P.HOMOGLYPHS.items():
        a, b = g_of(gs, h), g_of(gs, lat)
        assert a.adv == b.adv and a.bounds == b.bounds, h


def test_calt_contract():
    gs = sans()
    for n, src in features.calt_sources().items():
        if n not in gs or gs[n].unicodes:  # encoded targets (Alpha <- Alphatonos) keep their own width
            continue
        assert gs[n].adv == gs[src].adv, n
        if n.endswith(".spacer"):
            assert not any(True for _ in gs[n].path.contours), n
        if ".liga" in n and any(True for _ in gs[n].path.contours):
            parts = n.split(".liga")[0].split("_")
            left = -sum(gs[p].adv for p in parts[:-1])
            x0, _, x1, _ = gs[n].bounds
            assert x0 > left - 60 and x1 < gs[n].adv + 60, (n, x0, x1, left)


@lru_cache(maxsize=None)
def fira_ratio(t):
    """Fira Code's own ligature/plain ink-width ratio: some ligatures are drawn tighter on purpose
    (www inset ~106 per side, |> a compact triangle)."""
    import uharfbuzz as hb
    from fontTools.ttLib import TTFont
    from pipeline import glyphs
    hbf = hb.Font(hb.Face(hb.Blob(C.FIRA_VF.read_bytes())))
    order, fg = TTFont(C.FIRA_VF).getGlyphOrder(), glyphs.fira(400)
    w = [(lambda a, b: b - a)(*P.run_bbox(lambda n: fg[n].bounds, [(n, x * C.FIRA_SCALE) for n, x in
         P.shaped(hbf, order, t, ligs)])) for ligs in (True, False)]
    return w[0] / w[1]


def lands(t, lig, plain):
    """Ligature ink within 10% of the plain run's (or of Fira's own ratio), left edge within 10%.
    A compact Fira design (|> is one triangle) may be narrower if it sits inside the plain run."""
    (a0, a1), (b0, b1) = lig, plain
    r = (a1 - a0) / (b1 - b0)
    inside = r >= 0.6 and a0 >= b0 - 5 and a1 <= b1 + 5
    return (min(abs(r - 1), abs(r - fira_ratio(t))) <= 0.10 or inside) and abs(a0 - b0) <= 0.10 * (b1 - b0)


def test_ligatures_land_on_plain_text():
    gs = sans()
    hbf, order = P.hb_font(gs)
    for t in P.CODE:
        assert P.shaped(hbf, order, t) != P.shaped(hbf, order, t, False), t  # a ligature fired
        assert lands(t, *(P.run_bbox(lambda n: gs[n].bounds, P.shaped(hbf, order, t, ligs)) for ligs in (True, False))), t


def mid_lsb(g, y=300):
    return P.runs(g.path, [y])[0][0][0]


@lru_cache(maxsize=None)
def dys():
    """The Dyslexic Regular set right after this stage."""
    return P.proportionalize(dyslexic.dyslexify(lambda w: family._base(w, False, False, True), "Regular", False), "Dyslexic")


def test_dyslexic_tracks_looser():
    """Fira stems sit like the family's Latin n stems; Dyslexic's Latin carries 30*s tracking."""
    sans_gs = P.proportionalize(family._base("Regular", False, False), "Sans")
    dys_gs = dys()
    assert abs(mid_lsb(g_of(sans_gs, "п")) - mid_lsb(g_of(sans_gs, "n"))) < 12
    # Dyslexic n leans and carries a spur, so its mid-height bearing says little: compare the
    # straight capitals and the round twins instead
    for a, b in ("ПH", "НH", "оo", "Оp"[:1] + "O"):
        assert abs(g_of(dys_gs, a).bounds[0] - g_of(dys_gs, b).bounds[0]) < 12, (a, b)
    assert mid_lsb(g_of(dys_gs, "п")) - mid_lsb(g_of(sans_gs, "п")) > 10


def test_homoglyph_kerning():
    gs = P.add_homoglyph_kerning(sans())
    a = gs.by_unicode()[ord("А")]
    assert any(a in m for k, m in gs.groups.items() if "kern1" in k)


TTF = Path(os.environ.get("CC_BUILD_DIR", C.ROOT / "build")) / "fonts" / "Sans" / "ComicClank-Regular.ttf"


@pytest.mark.skipif(not TTF.exists(), reason="no built Sans Regular TTF")
def test_built_ttf_ligatures():
    import uharfbuzz as hb
    from fontTools.ttLib import TTFont
    font = TTFont(TTF)
    hbf = hb.Font(hb.Face(hb.Blob(TTF.read_bytes())))
    from fontTools.pens.boundsPen import BoundsPen
    order, gset = font.getGlyphOrder(), font.getGlyphSet()

    def bb(n):
        pen = BoundsPen(gset)
        gset[n].draw(pen)
        return pen.bounds
    for t in P.CODE:
        assert lands(t, *(P.run_bbox(bb, P.shaped(hbf, order, t, ligs)) for ligs in (True, False))), t


# ---------- round 3 (new base) ----------

def min_gap(gs, a, b):
    """Smallest horizontal white gap between glyph a and the following glyph b, over all heights."""
    ga, gb = g_of(gs, a), g_of(gs, b)
    ys = [-150 + 12 * i for i in range(90)]
    gaps = [ga.adv + rb[0][0] - ra[-1][1] for ra, rb in zip(P.runs(ga.path, ys), P.runs(gb.path, ys)) if ra and rb]
    return min(gaps)


@pytest.mark.parametrize("it", [False, True])
def test_flared_tops_do_not_collide(it):
    gs = sans(it)
    stem = C.stem("Regular")
    # Latin-Latin, Latin-Fira (р о у are Latin copies), Fira-Fira: feet and flares keep 0.35 stem
    for a, b in ["ll", "il", "Hl", "rn", "lH", "nn", "ир", "ри", "пп", "пб", "шл", "Нб", "dб", "Шб", "тк",
                 "ηλ", "λι", "ος", "lδ", "ΓΔ"]:
        assert min_gap(gs, a, b) >= 0.35 * stem, (a, b, min_gap(gs, a, b))


def test_fira_stems_sit_like_latin_stems():
    """Mid-height sidebearings: и/п match n, Н-like П matches H (Cyrillic mixes both all the time)."""
    gs = sans()

    def mid(ch, y):
        g = g_of(gs, ch)
        r = P.runs(g.path, [y])[0]
        return r[0][0], g.adv - r[-1][1]
    for f, lat, y in [("п", "n", 350), ("и", "n", 350), ("П", "H", 420), ("И", "H", 420)]:
        (fl, fr), (ll, lr) = mid(f, y), mid(lat, y)
        assert abs(fl - ll) < 12 and abs(fr - lr) < 12, (f, fl, fr, ll, lr)


def test_h_relatives_match_latin_h():
    gs = sans()

    def width(n):
        r = P.runs(gs[n].path, [P.H_Y])[0]
        return r[1][1] - r[0][0]
    for n in P.H_RELATIVES:
        assert abs(width(n) - width("H")) < 3, n


def test_accents_on_copied_bases():
    gs = sans()
    for ch, base in [("Ќ", "K"), ("ί", "ı"), ("ϊ", "ı"), ("ΐ", "ı")]:
        g, b = g_of(gs, ch), g_of(gs, base)
        assert g.adv == b.adv and g.bounds[3] > b.bounds[3] + 40, ch   # base spacing, mark on top
        assert abs(g.bounds[0] - b.bounds[0]) < 100, ch                # dieresis dots overhang the ı


def test_letter_ligatures_are_plain_letters():
    gs = sans()
    w, lig = gs["w"], gs["w_w_w.liga"]
    assert lig.adv == w.adv
    assert lig.bounds[0] == pytest.approx(w.bounds[0] - 2 * w.adv, abs=1) and lig.bounds[2] == pytest.approx(w.bounds[2], abs=1)
    # whole font (2026-11-28): calt's i j l after f F I T ("fix", "Flat") were Fira's slabbed art, and so were ĳ Ĳ
    for a, b in (("i.salt_low", "i"), ("j.salt_low", "j"), ("l.salt_low", "l")):
        assert gs[a].adv == gs[b].adv and gs[a].bounds == pytest.approx(gs[b].bounds, abs=1), a
    is_pair(gs)
    kv, cm = P.kern(gs), gs.by_unicode()
    assert kv(cm[ord("D")], cm[ord("Ĳ")]) == kv(cm[ord("D")], cm[ord("I")]) != 0   # its sides kern as I and J
    assert kv(cm[ord("Ĳ")], cm[ord("U")]) == kv(cm[ord("J")], cm[ord("U")])


def is_pair(gs):
    """ĳ Ĳ are the family's i j / I J side by side, kerned as the pair."""
    kv = P.kern(gs)
    for ch, (a, b) in (("ĳ", "ij"), ("Ĳ", "IJ")):
        g, a, b = g_of(gs, ch), g_of(gs, a), g_of(gs, b)
        x = a.adv + kv(a.name, b.name)
        assert g.adv == pytest.approx(x + b.adv, abs=0.5), ch
        assert g.bounds[0] == pytest.approx(min(a.bounds[0], x + b.bounds[0]), abs=1), ch
        assert g.bounds[2] == pytest.approx(max(a.bounds[2], x + b.bounds[2]), abs=1), ch


def test_letter_pairs_take_serifs_as_the_letters():
    """serifize slabs ĳ as one letter (no room between i and j, slabs cut short by the other
    letter): the pair is set again from the slabbed letters at the end."""
    is_pair(family.build("Serif", "Regular", False))


def test_bold_does_not_raise():
    """Round-3 bug: Sans Bold raised PathOpsError in map_cells -> _hshift_union."""
    P.GUARD_FAILS.clear()
    out = P.proportionalize(family._base("Bold", False, False), "Sans")
    # the two-letter yuses Ѭ ѩ ѭ (replaced by pipeline/rare.py right after) refuse the erosion, twice each: their thin
    # diagonals would wither. Nothing else may fail.
    assert len(out) > 2000 and set(P.GUARD_FAILS) <= {"erode"} and P.GUARD_FAILS["erode"] <= 6, dict(P.GUARD_FAILS)
    dots = sorted(q.bounds for q in P.pieces(out["period_period_equal.liga"].path) if q.bounds[3] < 200 and q.bounds[1] < 20)
    assert len(dots) == 2 and dots[1][0] - dots[0][2] >= 0.24 * C.stem("Bold"), dots   # `..=` dots stay apart


def test_guard_falls_back(monkeypatch):
    from pathops import PathOpsError

    def boom(*a):
        raise PathOpsError("forced")
    monkeypatch.setattr(P, "union", boom)
    p = sans()["H"].path
    assert P.hcompensate(p, 0.6, 77) is p          # dilation fails twice: input kept
    monkeypatch.setattr(P, "_map_cells", boom)
    q = P.map_cells(p, [0, 600], [0, 300], 77)     # bare remap instead of raising
    assert q.bounds[2] == pytest.approx(p.bounds[2] / 2, abs=1)


# ---------- owner calls 2026-11-13: clearance kerning, iota subscript, topology ----------

@pytest.mark.parametrize("it", [False, True])
def test_arm_diagonal_kerning(it):
    """г т + у: the arm met the flare of у. Positive kerning restores KERN_CLEAR; ordinary pairs get none."""
    gs = sans(it)
    kv, cm, stem = P.kern(gs), gs.by_unicode(), C.stem("Regular")
    for a, b in ["гу", "ту"]:
        k = kv(cm[ord(a)], cm[ord(b)])
        assert k > 0 and min_gap(gs, a, b) + k >= 0.35 * stem, (a, b, k)
    for a, b in ["но", "ни", "пп", "ол", "nn", "ηο"]:
        assert kv(cm[ord(a)], cm[ord(b)]) == 0, (a, b)
    pre = features.features_for(P.proportionalize(family._base("Regular", it, False), "Sans"), "Sans", "Regular", it)
    added, new_groups = P.clearance_kerning(pre)
    old, members = P.kern(pre), {**pre.groups, **new_groups}
    for (l, r), v in added.items():                          # never tightens
        assert v > old(*(members[k][0] if k.startswith("@") else k for k in (l, r))), (l, r)
    for k in {k for pair in added for k in pair}:            # Latin + Latin keeps Comic Neue's kerning (Bold ET, YY moved)
        assert all(P._script(gs[m]) for m in (members[k] if k.startswith("@") else [k])), k
    assert len(added) > 20, len(added)
    assert not P.clearance_kerning(gs)[0]                    # nothing left below the clearance


def test_mono_has_no_kerning():
    assert not family.build("Mono", "Regular", False).kerning


def test_iota_subscript_is_one_piece():
    """U+1FBE decomposes to ι alone: it was taken for an accented ι and got a Latin ı drawn over it."""
    assert topology.of_path(sans()["uni1FBE"].path) == (1, 0)


@pytest.mark.parametrize("w", ["Regular", "Bold"])
def test_stage_adds_no_topology_defects(w):
    base = family._base(w, False, False)
    before, after = topology.defects(base), topology.defects(P.proportionalize(base, "Sans"))
    new = {k: sorted(set(after[k]) - set(before[k])) for k in topology.KINDS if k != "merged"}
    assert not any(new.values()), new


# ---------- whole-font W1 (2026-11-28): natural widths for every glyph that does not tile ----------

def spaced_like_a_symbol(gs, g, sp):
    lsb, rsb, lx, rx = sp.sbs(g.path, "S")
    return abs(lx - lsb) < 2 and abs(g.adv - rx - rsb) < 2


@pytest.mark.parametrize("it", [False, True])
def test_bracket_groups_stack(it):
    """Tall-bracket and integral pieces left the 600 cell. The pieces of one bracket keep one
    advance and one shift (so they still stack), each has at least its own sidebearings, and the
    group is no wider than its members need."""
    gs, base = sans(it), family._base("Regular", it, False)
    sp, cm = P.Spacing(gs, math.tan(math.radians(-C.ITALIC_ANGLE)) if it else 0.0), gs.by_unicode()  # the stage's fit
    for grp in P.BRACKETS:
        ns = [cm[ord(c)] for c in grp if ord(c) in cm]
        if not ns:
            continue
        adv = gs[ns[0]].adv
        assert all(gs[n].adv == adv for n in ns) and adv != C.MONO_ADV, grp
        assert len({round(gs[n].bounds[0] - base[n].bounds[0], 2) for n in ns}) == 1, grp  # upright pieces, one shift
        fit = [sp.sbs(gs[n].path, "S") for n in ns]
        assert all(lx >= lsb - 0.5 and adv - rx >= rsb - 0.5 for lsb, rsb, lx, rx in fit), grp
        assert min(lx - lsb for lsb, _, lx, _ in fit) < 0.5 and min(adv - rx - rsb for _, rsb, _, rx in fit) < 0.5, grp


def test_control_pictures_spaced():
    """Fira's control pictures sit in its 600 cell: three small letters across it (␀), or ␥'s
    hatching from edge to edge. They are spaced like any symbol."""
    gs = sans()
    sp, cm = P.Spacing(gs), gs.by_unicode()
    off = [chr(u) for u in range(0x2400, 0x2426) if u in cm and not spaced_like_a_symbol(gs, gs[cm[u]], sp)]
    assert not off, off


@pytest.mark.parametrize("it", [False, True])
def test_built_letters_follow_their_base(it):
    """A recomposed letter is spaced as this stage spaced its base, with room for marks that stick
    out on the left. Greek capitals with breathings keep the capital's right sidebearing (compose's
    left shift had been counted again on the right: Ἒ rsb 322 against Ε's 26); Ὠ follows the
    respaced Ω (it kept Fira's cell sidebearings) and ᾨ follows Ὠ (it stayed in Fira's cell)."""
    gs = sans(it)

    def rsb(ch):
        return g_of(gs, ch).adv - g_of(gs, ch).bounds[2]
    for ch, base in [("Ἐ", "Ε"), ("Ἒ", "Ε"), ("Ἦ", "Η"), ("Ἶ", "Ι"), ("Ὂ", "Ο"), ("Ὗ", "Υ"), ("Ὠ", "Ω"), ("ᾨ", "Ω")]:
        assert abs(rsb(ch) - rsb(base)) < 2, (ch, rsb(ch), base, rsb(base))
    assert abs(g_of(gs, "ᾨ").adv - g_of(gs, "Ὠ").adv) < 1


def test_cell_edges_do_not_keep_the_cell():
    """An outline that reaches both cell edges is not a tile: the Dyslexic Ю (a WIDE letter whose
    wedge strokes reach 0 and 610) and ␥ are spaced by the model."""
    gs = dys()
    sp = P.Spacing(gs)
    yu, sha = g_of(gs, "Ю"), g_of(gs, "Ш")
    lsb, rsb, lx, rx = sp.sbs(yu.path, "Lu")
    assert abs(lx - lsb) < 2 and abs(yu.adv - rx - rsb) < 2 and yu.adv > 0.85 * sha.adv, (yu.adv, lx, lsb, rsb)
    assert spaced_like_a_symbol(gs, g_of(gs, "␥"), sp)


# ---------- audit fix 2026-11-29: Dyslexic widening slivers, italic sets ----------

def _h(bar, stem=100.0, f=1.8, w=600.0, h=700.0):
    """An H after the Dyslexic widening's plain x-scale by f: stems f x stem wide, a bar `bar` thick."""
    from pipeline.geom import rect, union
    s = stem * f
    return union(union(rect(0, 0, s, h), rect(w * f - s, 0, w * f, h)), rect(s - 1, 300, w * f - s + 1, 300 + bar))


def test_slivers_reads_thin_bars():
    """A bar thinner than 2 x 0.2 stem is a sliver to the opening; a thick one is not."""
    assert P._slivers(_h(200), 100.0) < 0.002
    assert P._slivers(_h(30), 100.0) > 0.01


def test_dys_thin_steps_down_for_slivers():
    """f 1.8: thinning by 0.3 (24 a side) leaves the 70 bar 22 thick, a sliver; 0.15 (12) leaves 46. A thick bar
    takes the full 0.3, as before the guard; a shape no even thinning keeps in one piece is thinned sideways only.
    (A sliver the plain scale has already, or one too small to matter, under SLIVER_GAIN of the ink, is let be.)"""
    from pipeline.geom import bounds, rect, union
    r = _h(70)
    want = topology.of_path(r)
    t = P.dys_thin(r, 1.8, 100.0, 100.0, want)
    assert P._slivers(t, 100.0) <= P.SLIVER_GAIN and topology.of_path(t) == want
    assert bounds(t)[0] == pytest.approx(0.3 * 0.8 * 100 * 0.5, abs=1)  # 0.15 x 0.8 x 100 = 12 off the left edge
    thick = _h(200)
    assert bounds(P.dys_thin(thick, 1.8, 100.0, 100.0, topology.of_path(thick)))[0] == pytest.approx(24, abs=1)
    bridge = union(rect(0, 0, 180, 700), union(rect(300, 0, 480, 700), rect(179, 300, 301, 320)))  # a 20 bar: 0.15 cuts it too
    t = P.dys_thin(bridge, 1.8, 100.0, 100.0, topology.of_path(bridge))  # then the uprights are thinned and the bar kept (ю)
    assert topology.of_path(t) == topology.of_path(bridge) and abs(t.area) < 0.95 * abs(bridge.area)
    assert P.dys_thin(bridge, 1.8, 100.0, 100.0, (3, 1)) is bridge  # nothing gives the pieces asked for: the plain scale


def test_italic_sets_are_italic_whatever_their_l():
    """compose._is_italic: a set italicize made (gs.upright) is italic even with an upright l (the heavy Dyslexic l,
    Medium-Bold Italic, read upright: those italics were spaced and composed as uprights); else the l decides."""
    from pipeline import compose
    from pipeline.geom import rect, shear
    from pipeline.glyphs import G, GlyphSet
    gs = GlyphSet({"l": G("l", rect(100, 0, 180, 700), 280)})
    assert not compose._is_italic(gs)
    gs.upright = {"uni2500"}
    assert compose._is_italic(gs)
    slanted = GlyphSet({"l": G("l", shear(rect(100, 0, 180, 700), C.ITALIC_ANGLE), 280)})
    assert compose._is_italic(slanted)


def test_ligature_dots_shrink_at_every_weight():
    """Fira's `..` dots are bigger than our period. Only Regular and up shrank them (the bound was 3 stems), so
    Light kept Fira's size and lost ink when Regular shrank: at both, a 190 dot over a 110 period is shrunk."""
    from pipeline.geom import rect, union
    for stem in (52.0, 77.0):
        p = union(rect(105, 0, 295, 175, 87), rect(705, 0, 895, 175, 87))  # two dots, one cell each (600 wide)
        out = P._map_cells(p, [0, 600, 1200], [0, 300, 600], stem, [(95, 205), (395, 505)])
        dots = sorted(q.bounds for q in P.pieces(out))
        assert len(dots) == 2 and all(abs(b[2] - b[0] - 110) < 3 for b in dots), (stem, dots)


def test_liga_stem_compensation_keeps_pieces_and_holes(monkeypatch):
    """Slab italic `]#`: a stem compensation that changes the remapped piece's pieces and holes (there the
    dilation bridged the bracket to the #) is halved, then left off."""
    from pipeline.geom import rect, union
    p = union(rect(-500, 0, 400, 80), union(rect(-400, 200, -300, 300), rect(100, 200, 200, 300)))
    want = topology.of_path(p)
    seen = []

    def broken(q, a, stem):  # a compensation that adds a piece
        seen.append(stem)
        return union(q, rect(5000, 0, 5100, 100))
    monkeypatch.setattr(P, "hcompensate", broken)
    out = P._map_cells(p, [-600, 0, 600], [-335, 0, 733], 107.0, [(-290, -60), (55, 678)])
    assert topology.of_path(out) == want and len(seen) >= 2  # full, then half, then left off


def test_ij_letters_clear_where_they_touch():
    """pair_letters' ĳ: letters that touch (italic j's tail under i's foot) are set PAIR_GAP apart; a pair that
    is clear stays where the advance puts it."""
    from pipeline.geom import intersect, is_empty, embolden, rect, translate, union
    from pipeline.glyphs import G, GlyphSet
    i = rect(0, 0, 60, 500)
    for hook, touching in ((-70, True), (40, False)):  # j's hook runs under i's foot (or not)
        j = union(rect(0, -200, 60, 500), rect(hook, 0, 5 if hook < 0 else 100, 60))
        gs = GlyphSet({"i": G("i", i, 100, [0x69]), "j": G("j", j, 130, [0x6A]), "ij": G("ij", rect(0, 0, 10, 10), 600, [0x133], "fira"), "l": G("l", rect(0, 0, 60, 700), 100, [0x6C])})
        assert is_empty(intersect(i, translate(j, 100))) == (not touching)
        out = P.pair_letters(gs)["ij"].path

        assert len(P.pieces(out)) == 2, len(P.pieces(out))
        if touching:  # at least PAIR_GAP of white between the two letters (the l stem is 60 wide)
            ps = sorted(P.pieces(out), key=lambda q: q.bounds[0])
            assert is_empty(intersect(embolden(ps[0], 0.25 * 60 - 1), ps[1]))


def test_only_firas_own_joins_are_drawn_on():
    """Medium at.ss05 ends within half a unit of a cell line, which is no join: drawn on to the new cell it left a spur."""
    from pipeline.geom import bounds, difference, rect
    ring = difference(rect(-10, 0, 590, 600), rect(100, 100, 500, 500))
    spur = P.map_cells(ring, [0, 600], [0, 900], 90.0, [(120, 780)], True)
    clear = P.map_cells(ring, [0, 600], [0, 900], 90.0, [(120, 780)], True, ())
    assert bounds(clear)[2] - bounds(clear)[0] == pytest.approx(600, abs=1)
    assert bounds(spur)[2] - bounds(spur)[0] > 650


def test_upright_tiles_stay_upright_in_italics():
    """italicize keeps the full-height cv30 bars and ‖ upright; unslanted, squeezed and slanted again they leaned, and
    Dyslexic SemiBold Italic `|||` was cut to a third. ‖ was spaced as if it leaned: 105 and 62 units beside it."""
    from pipeline.geom import bounds
    out = P.proportionalize(family._base("Regular", True, False), "Sans")
    for n in ("bar_bar.liga.cv30", "bar_bar_bar.liga.cv30", "bar_equal_end.seq.cv30", "uni2016", "bar.cv30"):
        pts = [p for _, q in out[n].path.segments for p in q]
        y0, y1 = min(y for _, y in pts), max(y for _, y in pts)
        lo, hi = [x for x, y in pts if y - y0 < 1], [x for x, y in pts if y1 - y < 1]
        assert y1 - y0 > 1200 and abs(sum(hi) / len(hi) - sum(lo) / len(lo)) < 12, n
    x0, _, x1, _ = bounds(out["uni2016"].path)
    assert abs(x0 - (out["uni2016"].adv - x1)) < 10


def test_refused_stem_compensation_is_made_smaller(monkeypatch):
    """hcompensate refuses a piece whose strokes would wither; then smaller ones are tried (Dyslexic Bold `~@` kept
    1.6 times SemiBold's ink)."""
    from pipeline.geom import difference, rect, remap
    real, calls = P.hcompensate, []

    def refuse_full(p, a, stem):
        calls.append(stem)
        return p if stem > 80 else real(p, a, stem)
    monkeypatch.setattr(P, "hcompensate", refuse_full)
    p = difference(rect(-560, 0, 560, 600), rect(-430, 130, 430, 470))
    r = P._map_cells(p, [-600, 0, 600], [-900, 0, 900], 100.0, None, False, ())
    plain = remap(p, lambda x, y: (x * 1.5, y))
    assert len(calls) > 1 and abs(r.area) < 0.97 * abs(plain.area)


def test_spacing_accents_are_spaced_alike():
    """A spacing Greek accent of an italic stands 10 to 35 units left of its box when unslanted: over 15 it was set like a
    letter, under it kept as it came (Dyslexic Italic ῀ 160 units narrower from SemiBold, ´ from Regular)."""
    from pipeline.geom import bounds
    gs = family._base("Bold", True, False)
    out = P.proportionalize(gs, "Sans")
    by = gs.by_unicode()
    for cp in (0x1FBD, 0x1FBF, 0x1FC0, 0x1FC1, 0x1FEF, 0x1FFD):
        n = by[cp]
        assert gs[gs[n].components[0][0]].mark and bounds(out[n].path)[0] != pytest.approx(60, abs=0.5), n  # not as compose set it


def test_marks_keep_their_shape_on_widened_letters():
    """ж is stretched to Latin width; ӝ's dots and ӂ's breve were stretched with it (ovals in the Dyslexic families), and the
    dots of Sans Bold ӝ broke the stem compensation: every stroke 1.6 times as thick as ж's."""
    base = family._base("Bold", False, False)
    gs = P.proportionalize(base, "Sans")
    zhe = P.ink(g_of(gs, "ж").path)
    for ch, n in (("ӝ", 2), ("ӂ", 1)):
        marks = [q for q in P.pieces(g_of(gs, ch).path) if q.bounds[1] > C.xh(False)]
        was = [q for q in P.pieces(P.clean(g_of(base, ch).path)) if q.bounds[1] > C.xh(False)]
        assert len(marks) == len(was) == n
        for a, b in zip(sorted(marks, key=lambda q: q.bounds[0]), sorted(was, key=lambda q: q.bounds[0])):
            assert a.bounds[2] - a.bounds[0] == pytest.approx(b.bounds[2] - b.bounds[0], abs=1), ch
        assert P.ink(g_of(gs, ch).path) - sum(map(P.ink, marks)) == pytest.approx(zhe, rel=0.01), ch


def test_dyslexic_cyrillic_keeps_its_proportions():
    """The wide letters were measured by n, which the Dyslexic design draws wider than Fira's Cyrillic grows there: ж ш ы м
    came out a fifth wider beside н than in Sans."""
    body = lambda gs, ch: g_of(gs, ch).bounds[2] - g_of(gs, ch).bounds[0]  # noqa: E731
    a = P.proportionalize(family._base("Regular", False, False), "Sans")
    b = dys()
    for ch in "жшщыюм":
        r, s = (body(gs, ch) / body(gs, "н") for gs in (a, b))
        assert s < 1.12 * r, (ch, r, s)


def test_omega_with_marks_has_room():
    """Ὡ to Ὧ took Ω's box, and Ὠ too where compose gave it Ω's advance (Light, the italics): the marks hung out of it. They
    get the room Ἐ and Ὀ have: the mark stands where Ω's side stood."""
    for w, it in (("Regular", False), ("Regular", True)):
        gs = P.proportionalize(family._base(w, it, False), "Sans")
        t = math.tan(math.radians(-C.ITALIC_ANGLE)) if it else 0.0
        left = lambda ch: P.bounds(P.remap(g_of(gs, ch).path, lambda x, y: (x - y * t, y)))[0]  # noqa: E731
        for ch in "ὨὩὪὯᾩΏ":
            assert left(ch) == pytest.approx(left("Ω"), abs=8) and g_of(gs, ch).adv > g_of(gs, "Ω").adv + 40, (ch, it)


def test_dilation_fills_no_notch():
    """A union of the dilation's copies filled the notch between the feet of # (`#[` at SemiBold): a scanline takes d at
    either end of its strokes, no more."""
    from pipeline.geom import rect, union
    u = union(union(rect(0, 0, 100, 500), rect(300, 0, 400, 500)), rect(0, 400, 400, 500))
    ok, a0 = P._dilated(10), P.ink(u)
    assert ok(P._hshift_union(u, 10), u, a0) and not ok(union(u, rect(0, 0, 400, 60)), u, a0)


def test_ligature_parts_are_one_decision():
    """Which pieces of a ligature are one drawing is read off Fira at wght 400. Read off each weight's own gaps, `>>` was
    two pieces moved whole at Light and one, stretched to the new cells, from Regular on."""
    from pipeline.geom import rect
    a, b = rect(0, 0, 400, 300), rect(430, 0, 830, 300)
    assert len(P.by_part([a, b], [(0, 0, 830, 300)])) == 1 and len(P.by_part([a, b], [(0, 0, 400, 300), (430, 0, 830, 300)])) == 2
    parts = [(0, 140 + 170 * i, 400, 220 + 170 * i) for i in range(3)]  # ≡, and as drawn here: smaller, and lower
    assert len(P.by_part([rect(0, 94 + 150 * i, 400, 164 + 150 * i) for i in range(3)], parts)) == 3
    ref = P.reference_parts()
    assert len(ref["greater_greater.liga"]) == 1 and len(ref["numbersign_equal.liga"]) == 3 and "bar_bar.liga.cv30" not in ref


def test_stacked_pieces_are_nudged_together():
    """The bars of the last `=` of Bold Italic `==` ss08 were pushed 16 and 64 units off the bars before them."""
    from pipeline.geom import Path, bounds, rect
    p = Path()
    bars = [rect(-475, 300, 2, 380), rect(-461, 120, -12, 200), rect(37, 300, 514, 380), rect(51, 120, 500, 200)]
    for q in bars:
        p.addPath(q)
    out = P._map_cells(p, [0, 600], [0, 501], 117.0, [(47, 450)], False, (), [bounds(q) for q in bars])
    last = sorted((bounds(q) for q in P.pieces(out)), key=lambda b: -b[2])[:2]
    assert abs(last[0][0] + last[0][2] - last[1][0] - last[1][2]) < 1, last
