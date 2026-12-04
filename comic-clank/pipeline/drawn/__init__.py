"""Characters no upstream has, drawn from this font's own strokes (owner's test text, 2026-11-28).

  add(gs, family, weight, italic) -> (GlyphSet, {mark name: (class, upright anchor x, y or None)})

Runs right after marks.add_missing in features.features_for, on the final outlines of this
family, weight and slant, so no stage reshapes the new glyphs and every family gets its own pen.
Nothing comes from another font. Recipes live in one module per group (owners in
.clanker/futures/coverage.md): RECIPES = {code point: recipe}, a recipe being a function of a
Kit (kit.py) returning a Shape. New glyphs: name uniXXXX, appended to the order; marks are
zero-width with origin "mark" (like marks.py's), spacing glyphs have origin "drawn".
"""
import unicodedata

from ..geom import Path, clean, is_empty
from ..glyphs import G, GlyphSet
from . import arabic, brahmic, eastasia, latin, scripts, symbols, tibetan
from .kit import Kit, Shape  # noqa: F401  (recipe modules import from here)

GROUPS = (latin, symbols, eastasia, scripts, tibetan, brahmic, arabic)


DUST = 30  # square units: specks strokes leave at tight turns; they make contour counts differ between weights


def _dust(p):
    out = Path()
    for c in p.contours:
        if abs(c.area) >= DUST:
            c.draw(out.getPen())
    return out


def recipes():
    out = {}
    for m in GROUPS:
        for u, fn in m.RECIPES.items():
            assert u not in out, f"U+{u:04X} has two recipes"
            out[u] = fn
    return out


def add(gs, family, weight, italic, only=None):
    """only: code points to draw (proofs); default every recipe whose character is missing."""
    have = gs.by_unicode()
    todo = {u: fn for u, fn in recipes().items() if u not in have and (only is None or u in only)}
    out = GlyphSet(gs).copy_meta(gs)
    if not todo:
        return out, {}
    k = Kit(gs, family, weight, italic)
    info = {}
    for u in sorted(todo):
        name = f"uni{u:04X}" if u < 0x10000 else f"u{u:05X}"
        s = todo[u](k)
        p = _dust(clean(s.path))
        assert not is_empty(p), name
        if s.cls:
            out[name] = G(name, k.slant(p, oy=0), 0, [u], "mark", True)
            info[name] = (s.cls, s.ax, s.ay)
        elif s.base:  # k.part deslanted about y = 0: slanting back about 0 puts the base where it was
            out[name] = G(name, k.slant(p, oy=0), gs[s.base].adv, [u], "drawn")
        else:
            adv, p = k.space(p, unicodedata.east_asian_width(chr(u)) in "WF")
            out[name] = G(name, k.slant(p), adv, [u], "drawn")
        out.order.append(name)
    return out, info
