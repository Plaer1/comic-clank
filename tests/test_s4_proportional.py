"""S4: proportional widths, calt contract and ligature placement (pipeline level, no fontmake).
An extra check runs on the real TTF when $CC_BUILD_DIR (default build/) holds Sans Regular."""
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
    sp = P.Spacing(gs)
    off = []
    for n, g in gs.items():
        if g.origin != "fira" or g.components or not g.unicodes or not chr(g.unicodes[0]).isalpha() \
                or unicodedata.normalize("NFD", chr(g.unicodes[0]))[0] in P.HOMOGLYPHS:  # К ΐ: Latin base + spacing
            continue
        if P._is_cell(g, None) or (s := sp.sbs(g.path, P._case(gs, g))) is None:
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


def test_dyslexic_tracks_looser():
    """Fira stems sit like the family's Latin n stems; Dyslexic's Latin carries 30*s tracking."""
    sans_gs = P.proportionalize(family._base("Regular", False, False), "Sans")
    dys_gs = P.proportionalize(dyslexic.dyslexify(lambda w: family._base(w, False, False, True), "Regular", False), "Dyslexic")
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


def test_bold_does_not_raise():
    """Round-3 bug: Sans Bold raised PathOpsError in map_cells -> _hshift_union."""
    P.GUARD_FAILS.clear()
    out = P.proportionalize(family._base("Bold", False, False), "Sans")
    # the two-letter yuses (replaced by pipeline/rare.py right after) refuse the erosion: their thin
    # diagonals would wither. Nothing else may fail.
    assert len(out) > 2000 and set(P.GUARD_FAILS) <= {"erode"} and P.GUARD_FAILS["erode"] <= 4, dict(P.GUARD_FAILS)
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
