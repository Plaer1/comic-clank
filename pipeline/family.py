"""Stage order for one font. Parent-owned; workers own the stage modules."""
from functools import lru_cache

from . import comicify, compose, config as C, dyslexic, features, italic, mono, proportional, sans, serif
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
def _base(weight: str, is_italic: bool, dys: bool) -> GlyphSet:
    """Shared by families with the same dynamics strength (Sans/Serif/Mono; Dyslexic/DyslexicMono)."""
    s = C.DYS_DYNAMICS if dys else C.SANS_DYNAMICS
    emb = (C.DYS_EMBOLDEN if dys else C.SANS_EMBOLDEN)[weight]
    latin = sans.latin_core(weight, is_italic, s, emb)
    fira = comicify.fira_glyphs(weight, s, C.stem(weight, dys))
    if is_italic:
        fira = italic.italicize(fira, weight)
    return compose.recompose(merge(fira, latin))


def build(family: str, weight: str, is_italic: bool) -> GlyphSet:
    f = C.FAMILIES[family]
    gs = _base(weight, is_italic, f["dyslexic"])
    if f["dyslexic"]:
        gs = dyslexic.dyslexify(gs, weight, is_italic)
    gs = mono.monospace(gs, weight, f["dyslexic"]) if f["mono"] else proportional.proportionalize(gs, family)
    if f["serif"]:
        gs = serif.serifize(gs, weight, is_italic)
    gs = features.features_for(gs, family, weight, is_italic)
    if not f["mono"]:
        gs = proportional.add_homoglyph_kerning(gs)  # after features_for: it replaces group lists
    return gs
