"""Stage order for one font. Parent-owned; workers own the stage modules."""
from functools import lru_cache

from . import comicify, compose, config as C, dyslexic, eye, features, italic, mono, proportional, rare, sans, serif, slab, unweld
from .glyphs import GlyphSet


def merge(fira_gs: GlyphSet, latin_gs: GlyphSet) -> GlyphSet:
    """Fira names are canonical. Neue glyphs replace Fira glyphs that share a unicode;
    unencoded Neue-only glyphs join under their own name (".neue" suffix on clash)."""
    out = GlyphSet(fira_gs)
    out.copy_meta(fira_gs)
    fu = fira_gs.by_unicode()
    for n, g in latin_gs.items():
        target = next((fu[u] for u in g.unicodes if u in fu), None)
        if target:
            out[target] = g.with_(name=target, unicodes=fira_gs[target].unicodes, components=fira_gs[target].components)
            continue
        if n in (".notdef", "space"):
            continue
        name = n if n not in out else f"{n}.neue"
        out[name] = g.with_(name=name)
        out.order.append(name)
    out.neue_names = {n: (next((fu[u] for u in g.unicodes if u in fu), None) or n) for n, g in latin_gs.items()}
    return out


@lru_cache(maxsize=None)
def _base(weight: str, is_italic: bool, dys: bool, flat: bool = False) -> GlyphSet:
    """Shared by families with the same dynamics strength (Sans/Serif/Mono; Dyslexic/DyslexicMono).
    flat=True: dynamics off (s=0), the monoline base the Slab families start from.
    dys=True: the Dyslexic families draw their own strokes on the flat bases (dyslexic.dyslexify),
    so their base is the flat one."""
    if dys and not flat:
        return _base(weight, is_italic, False, True)
    s = 0.0 if flat else (C.DYS_DYNAMICS if dys else C.SANS_DYNAMICS)
    emb = (C.DYS_EMBOLDEN if dys else C.SANS_EMBOLDEN)[weight]
    latin = sans.latin_core(weight, is_italic, s, emb)
    fira = comicify.fira_glyphs(weight, s, C.stem(weight, dys))
    if is_italic:
        fira = italic.italicize(fira, weight)
    return compose.recompose(merge(fira, latin))


def build(family: str, weight: str, is_italic: bool) -> GlyphSet:
    f = C.FAMILIES[family]
    if f.get("slab"):
        # Slab owns its sub-order (heavy transform, spacing, slabs); see pipeline/slab.py
        gs = slab.slabify(unweld.unweld(_base("Bold", is_italic, False, flat=True)), family, weight, is_italic)
        gs = eye.add_eye(gs, family, weight)
        gs = unweld.tuck_in(unweld.unweld(rare.rebuild(gs, is_italic)))
        gs = features.features_for(gs, family, "Bold", is_italic)
        gs.fea += eye.fea(gs)
        return proportional.add_homoglyph_kerning(gs)
    if f["dyslexic"]:
        gs = dyslexic.dyslexify(lambda w: _base(w, is_italic, False, True), weight, is_italic)
    else:
        gs = _base(weight, is_italic, False)
    if f["mono"]:
        if f["serif"]:  # slabs first, so the cell fit condenses them with the letter: every advance stays 600
            gs = serif.serifize(unweld.unweld(gs), weight, is_italic)  # apart first: a slab fuses a touching mark for good
        gs = unweld.unweld(rare.rebuild(gs, is_italic))  # before the cell fit too: it keeps welds it is handed
        gs = mono.monospace(gs, weight, f["dyslexic"])
    else:
        gs = proportional.proportionalize(gs, family)
        if f["serif"]:
            gs = serif.serifize(unweld.unweld(gs), weight, is_italic)  # apart first: a slab fuses a touching mark for good
        gs = rare.rebuild(gs, is_italic)
    gs = unweld.unweld(gs)
    if not f["mono"]:
        gs = unweld.tuck_in(gs)
    gs = eye.add_eye(gs, family, weight)
    gs = features.features_for(gs, family, weight, is_italic)
    gs.fea += eye.fea(gs)
    if not f["mono"]:
        gs = proportional.add_homoglyph_kerning(gs)  # after features_for: it replaces group lists
    return gs
