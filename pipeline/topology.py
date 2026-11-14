"""Topology check: does every character still have the pieces and holes its source had?

  from pipeline import topology
  topology.defects(gs)   # {"FILLED COUNTER": [names], "NEW HOLE": [...], "BROKE APART": [...], "merged": [...]}

A lost hole is a filled counter. A new hole is a pocket or slit. More pieces is a letter
that broke apart. "merged" (fewer pieces: an accent touching its letter) is listed but is
not counted as a defect. The reference is the upstream glyph after overlap removal:
Comic Neue Regular where Neue has the character, Fira Code wght 400 otherwise.

On built fonts: uv run python scripts/audit_fonts.py --topology
"""
from functools import lru_cache

import pathops
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

from . import config as C

DUST = 30  # units^2: specks below this are not pieces or holes
# Not letters: control pictures, tiles, braille, private use (powerline, eyes).
EXEMPT = ((0x2400, 0x243F), (0x2500, 0x259F), (0x2800, 0x28FF), (0xE000, 0xF8FF))
KINDS = ("FILLED COUNTER", "NEW HOLE", "BROKE APART", "merged")
# Set again from two of our own letters (pipeline/rare.py): Fira's squeezed drawings are no reference.
REDRAWN = {0x52A, 0x52B, 0x468, 0x469, 0x46C, 0x46D}


def of_path(p):
    """(ink pieces, holes) of a pathops Path, or None if skia cannot simplify it."""
    q = pathops.Path()
    q.addPath(p)
    try:
        q.simplify(fix_winding=True, keep_starting_points=False)
    except pathops.PathOpsError:
        return None
    cs = [c for c in q.contours if abs(c.area) >= DUST]
    if not cs:
        return None
    outer = max(cs, key=lambda c: abs(c.area)).clockwise
    pieces = sum(c.clockwise == outer for c in cs)
    return pieces, len(cs) - pieces


def of_font(font):
    """codepoint -> (glyph name, (pieces, holes)) for a TTFont."""
    gs, out = font.getGlyphSet(), {}
    for u, name in font.getBestCmap().items():
        p = pathops.Path()
        gs[name].draw(p.getPen(glyphSet=gs))
        t = of_path(p)
        if t:
            out[u] = (name, t)
    return out


@lru_cache(maxsize=None)
def reference():
    ref = {u: t for u, (_, t) in of_font(instantiateVariableFont(TTFont(C.FIRA_VF), {"wght": 400})).items()}
    ref.update({u: t for u, (_, t) in of_font(TTFont(C.NEUE_DIR / "ComicNeue-Regular.otf")).items()})
    return ref


@lru_cache(maxsize=None)
def also_ok():
    """codepoint -> topologies the other upstream masters draw. Bold closes the bowl of @; the italics
    detach the comma of uni021A. A glyph that matches any upstream master is not a defect."""
    ok = {}
    for style in ("Light", "Bold", "Italic", "LightItalic", "BoldItalic"):
        for u, (_, t) in of_font(TTFont(C.NEUE_DIR / f"ComicNeue-{style}.otf")).items():
            ok.setdefault(u, set()).add(t)
    # Fira's own shapes at the ends of its weight range (Bold closes a pocket in uni22AE)
    for wght in (300, 700):
        for u, (_, t) in of_font(instantiateVariableFont(TTFont(C.FIRA_VF), {"wght": wght})).items():
            ok.setdefault(u, set()).add(t)
    return ok


def compare(found):
    """found: codepoint -> (glyph name, (pieces, holes)). Returns {kind: [glyph names]}."""
    ref, out = reference(), {k: [] for k in KINDS}  # also_ok() below
    for u, (name, (pieces, holes)) in sorted(found.items()):
        if u not in ref or u in REDRAWN or any(a <= u <= b for a, b in EXEMPT):
            continue
        if (pieces, holes) in also_ok().get(u, ()):
            continue
        rp, rh = ref[u]
        for kind, bad in zip(KINDS, (holes < rh, holes > rh, pieces > rp, pieces < rp)):
            if bad:
                out[kind].append(name)
    return out


def defects(gs):
    """Topology defects of a pipeline GlyphSet (no font build needed)."""
    found = {}
    for name, g in gs.items():
        t = of_path(g.path) if g.unicodes else None
        if t:
            for u in g.unicodes:
                found[u] = (name, t)
    return compare(found)


def count(d):
    return sum(len(v) for k, v in d.items() if k != "merged")
