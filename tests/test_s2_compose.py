"""S2 compose: recomposed glyphs stay in their box; ligatures follow the S6 contract."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import compose, config as C, family, glyphs, italic, sans
from pipeline.geom import bounds, is_empty

WGHT = {"Light": 300, "Regular": 400, "Bold": 700}


@pytest.fixture(scope="module", params=[("Regular", False), ("Bold", True)], ids=lambda p: f"{p[0]}{'It' if p[1] else ''}")
def built(request):
    w, it = request.param
    fira = glyphs.fira(WGHT[w])
    if it:
        fira = italic.italicize(fira)
    return compose.recompose(family.merge(fira, sans.latin_core(w, it, C.SANS_DYNAMICS, C.SANS_EMBOLDEN[w])))


def test_non_ligatures_inside_box(built):
    """Ink within -50..adv+50, beyond whatever the base glyph itself overhangs (italic E, Neue j)."""
    bad = []
    for n, g in built.items():
        if g.origin != "built" or compose._liga_parts(n) or g.adv == 0 or is_empty(g.path):
            continue
        b = built[g.components[0][0]]
        bx0, _, bx1, _ = bounds(b.path)
        x0, _, x1, _ = g.bounds
        if x0 < -50 - max(0, -bx0) - 0.5 or x1 > g.adv + 50 + max(0, bx1 - b.adv) + 0.5:
            bad.append((n, round(x0), round(x1), round(g.adv)))
    assert not bad, bad[:10]
    for n in ("existential", "uni2426", "uni218A", "uni218B"):
        x0, _, x1, _ = built[n].bounds
        assert -50 <= x0 and x1 <= built[n].adv + 50, n


def test_marks_keep_zero_advance(built):
    for n, g in built.items():
        if g.origin == "built" and glyphs.fira(400.0).get(n) is not None and glyphs.fira(400.0)[n].adv == 0:
            assert g.adv == 0, n


def test_ligatures_follow_s6_contract(built):
    ligs = [n for n, g in built.items() if g.origin == "built" and compose._liga_parts(n)]
    assert "bar_bar_bar.liga" in ligs
    for n in ligs:
        parts = compose._liga_parts(n)
        g = built[n]
        assert g.adv == built[parts[-1]].adv, n
        x0, _, x1, _ = g.bounds
        # each component is centred in its char cell, so it may stick out by half its excess
        # width over the cell (Fira's wide asteriskmath in a Neue asterisk cell)
        cell = min(built[p].adv for p in parts if p in built)
        widest = max(c.bounds[2] - c.bounds[0] for c in (built[k] for k, _, _ in g.components) if not is_empty(c.path))
        tol = 50 + max(0, widest - cell) / 2
        assert x0 >= -sum(built[p].adv for p in parts[:-1]) - tol and x1 <= g.adv + tol, (n, x0, x1)
