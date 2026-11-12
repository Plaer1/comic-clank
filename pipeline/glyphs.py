"""Glyph containers and upstream loaders. The contract every stage reads and returns."""
from dataclasses import dataclass, field, replace
from functools import lru_cache

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

from . import config as C
from .geom import Path, bounds, scale


@dataclass
class G:
    """One glyph. `path` is a skia-pathops Path in font units (UPM 1000)."""
    name: str
    path: Path
    adv: float
    unicodes: list = field(default_factory=list)
    origin: str = ""          # "neue" | "fira" | "od" | "built": provenance, drives stage rules
    mark: bool = False        # zero-width combining mark: keep adv 0 everywhere
    components: list = field(default_factory=list)  # upstream composite recipe: [(base, dx, dy)]

    def with_(self, **kw):
        return replace(self, **kw)

    @property
    def bounds(self):
        return bounds(self.path)


class GlyphSet(dict):
    """name -> G, plus font-level data stages may fill in.

    Stages must not mutate an input GlyphSet (bases are cached and shared across
    families): build a new one, e.g. gs.mapped(fn) or GlyphSet(gs).copy_meta(gs).
    """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.order: list = list(self.keys())
        self.kerning: dict = {}        # (left, right) -> value; groups as "@name"
        self.groups: dict = {}         # "@name" -> [glyph names]
        self.fea: str = ""             # OpenType feature code

    def copy_meta(self, other):
        self.order, self.kerning, self.groups, self.fea = list(other.order), dict(other.kerning), dict(other.groups), other.fea
        self.neue_names = dict(getattr(other, "neue_names", {}))  # Neue name -> merged name
        return self

    def by_unicode(self):
        return {u: g.name for g in self.values() for u in g.unicodes}

    def mapped(self, fn):
        """New GlyphSet with fn(G) -> G applied to every glyph. Keeps order/meta."""
        out = GlyphSet({n: fn(g) for n, g in self.items()})
        return out.copy_meta(self)


def _load(font: TTFont, origin: str, k: float = 1.0) -> GlyphSet:
    gs, hmtx = font.getGlyphSet(), font["hmtx"]
    rev = {}
    for u, n in font.getBestCmap().items():
        rev.setdefault(n, []).append(u)
    gdef = font["GDEF"].table if "GDEF" in font else None
    marks = set()
    if gdef and gdef.GlyphClassDef:
        marks = {n for n, c in gdef.GlyphClassDef.classDefs.items() if c == 3}
    glyf = font["glyf"] if "glyf" in font else None
    out = GlyphSet()
    for name in font.getGlyphOrder():
        p = Path()
        gs[name].draw(p.getPen(glyphSet=gs))
        if k != 1:
            p = scale(p, k)
        comps = []
        if glyf is not None and glyf[name].isComposite():
            comps = [(c.glyphName, c.x * k, c.y * k) for c in glyf[name].components]
        out[name] = G(name, p, hmtx[name][0] * k, sorted(rev.get(name, [])), origin, name in marks, comps)
    out.order = font.getGlyphOrder()
    return out


@lru_cache(maxsize=None)
def neue(weight: str, italic: bool) -> GlyphSet:
    if weight in ("Medium", "SemiBold"):  # instanced from Neue's sources: scripts/make_neue_weights.py
        gs = _load(TTFont(C.NEUE_DERIVED / f"ComicNeue-{weight}{'Italic' if italic else ''}.ttf"), "neue")
        ref = neue("Regular", italic)
        # the italic source calls the release's uni021B (t-comma) uni0163
        for old, new in (("uni0163", "uni021B"),):
            if old in gs and old not in ref and new not in gs:
                gs[new] = gs.pop(old).with_(name=new)
        assert set(gs) == set(ref), sorted(set(gs) ^ set(ref))
        gs.order = list(ref.order)  # release glyph order, so every weight builds the same way
        return gs
    style = {"Light": "Light", "Regular": "", "Bold": "Bold"}[weight] + ("Italic" if italic else "")
    return _load(TTFont(C.NEUE_DIR / f"ComicNeue-{style or 'Regular'}.otf"), "neue")


@lru_cache(maxsize=None)
def opendyslexic(weight: str, italic: bool) -> GlyphSet:
    """OD ships Regular/Bold (+Italic). Light borrows Regular; the dyslexic stage reweights."""
    w = "Bold" if weight == "Bold" else "Regular"
    style = {("Regular", False): "Regular", ("Bold", False): "Bold",
             ("Regular", True): "Italic", ("Bold", True): "BoldItalic"}[(w, italic)]
    return _load(TTFont(C.OD_DIR / f"OpenDyslexic-{style}.otf"), "od")


@lru_cache(maxsize=None)
def fira(wght: float) -> GlyphSet:
    """Fira Code instanced at a wght (300-700), scaled to UPM 1000. Upright only."""
    vf = TTFont(C.FIRA_VF)
    inst = instantiateVariableFont(vf, {"wght": max(300.0, min(700.0, wght))})
    return _load(inst, "fira", C.FIRA_SCALE)


@lru_cache(maxsize=None)
def fira_font(wght: float = 400.0) -> TTFont:
    """The instanced Fira TTFont itself, for stages that need its GSUB/GPOS/GDEF."""
    return instantiateVariableFont(TTFont(C.FIRA_VF), {"wght": wght})
