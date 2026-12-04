"""Stage order for one font. Parent-owned; workers own the stage modules."""
from functools import lru_cache

from . import comicify, compose, config as C, dyslexic, eye, features, italic, mono, proportional, rare, sans, serif, slab, unweld
from .glyphs import GlyphSet


FIRA_ONLY = {0xB9, 0xB2, 0xB3, 0x2074,  # ¹²³⁴: Fira draws every superscript (⁰-⁹ ⁺⁻⁼⁽⁾ⁿ) on one line; Neue's four sit higher and larger
             0x162, 0x163, 0x21A, 0x21B}  # Ţ ţ Ț ț: Neue's comma all but touches the stem (Dyslexic drew a brush), in the upright Ț, the italic Ţ and ţ; composed as Ņ ņ are


def merge(fira_gs: GlyphSet, latin_gs: GlyphSet) -> GlyphSet:
    """Fira names are canonical. Neue glyphs replace Fira glyphs that share a unicode (not FIRA_ONLY);
    unencoded Neue-only glyphs join under their own name (".neue" suffix on clash)."""
    out = GlyphSet(fira_gs)
    out.copy_meta(fira_gs)
    fu = fira_gs.by_unicode()
    latin_gs = {n: g for n, g in latin_gs.items() if not set(g.unicodes) & FIRA_ONLY}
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


@lru_cache(maxsize=None)
def _dys_base(weight: str, is_italic: bool) -> GlyphSet:
    """The flat base as the Dyslexic families take it: the flat one, except the Fira glyphs whose ink
    floor comicify refuses in flat Bold for the Slab families (comicify.dyslexic_floor). dyslexify
    shows Fira's symbols as the same-weight flat glyph and nothing grows them further, so here they
    keep the floored drawing: ⅗ ⅜ ⅝ ⅞ U+E000 U+E001 no longer lose ink from SemiBold (control
    pictures are drawn from letters, so they stay). Every other weight is the flat base itself (one
    cache, nothing drawn twice)."""
    base = _base(weight, is_italic, False, True)
    alt = {n: p for n, p in comicify.dyslexic_floor(weight, 0.0).items()
           if n in base and base[n].origin == "fira" and not base[n].components}
    if not alt:
        return base
    fira = comicify.fira_glyphs(weight, 0.0, C.stem(weight, False))
    sub = GlyphSet({n: fira[n].with_(path=p) for n, p in alt.items()})
    if is_italic:  # slanted as italicize slants the rest (its stem offset reads `l`, which stays out of the result)
        sub["l"] = fira["l"]
        sub = italic.italicize(sub, weight)
    return base.mapped(lambda g: g.with_(path=sub[g.name].path) if g.name in alt else g)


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
        gs = dyslexic.dyslexify(lambda w: _dys_base(w, is_italic), weight, is_italic, f["mono"])
    else:
        gs = _base(weight, is_italic, False)
    if f["mono"]:
        if f["serif"]:  # slabs first, so the cell fit condenses them with the letter: every advance stays 600
            gs = serif.serifize(unweld.unweld(gs), weight, is_italic)  # apart first: a slab fuses a touching mark for good
        gs = unweld.unweld(rare.rebuild(gs, is_italic))  # before the cell fit too: it keeps welds it is handed
        gs = mono.monospace(gs, weight, f["dyslexic"], serif=f["serif"])  # sans monos: plain i j l r, as their proportional twins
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
