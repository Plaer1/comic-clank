"""S4: proportional widths, calt contract and ligature placement (pipeline level, no fontmake).
An extra check runs on the real TTF when $CC_BUILD_DIR (default build/) holds Sans Regular."""
import os
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import config as C, family, features, proportional as P  # noqa: E402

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
        bad = [(n, r) for n, _, _, _, r in P.squeeze_report(family._base("Regular", False, False), gs) if r and r < 0.95]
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
                or chr(g.unicodes[0]) in P.HOMOGLYPHS:  # К = Latin K, Neue's spacing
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
    """Ligature ink within 10% of the plain run's (or of Fira's own ratio), left edge within 10%."""
    (a0, a1), (b0, b1) = lig, plain
    r = (a1 - a0) / (b1 - b0)
    return min(abs(r - 1), abs(r - fira_ratio(t))) <= 0.10 and abs(a0 - b0) <= 0.10 * (b1 - b0)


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
    dys_gs = P.proportionalize(family._base("Regular", False, True), "Dyslexic")
    for gs in (sans_gs, dys_gs):
        assert abs(mid_lsb(g_of(gs, "п")) - mid_lsb(g_of(gs, "n"))) < 8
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
