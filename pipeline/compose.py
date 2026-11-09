"""S2b compose: rebuild accented/composite glyphs from final CC bases. OWNER: S2 worker.

After merge, Fira composites (e.g. Ā = A + macron) still carry Fira-shaped bases.
Contract:
  recompose(gs) -> GlyphSet
    For every glyph with `components`, redraw it from the merged base + mark glyphs,
    positioning marks by anchors (Neue/Fira .glyphs sources in sources/upstream) or
    bbox fallback. Keeps adv of the base.

Rules:
  - Neue-origin glyphs are Neue's own drawings: never redrawn.
  - A composite is redrawn when any component is Neue-origin or was itself redrawn
    (nested composites go depth first). Pure-Fira composites are already consistent.
  - Anchors come from the .glyphs sources (Neue middle master, Fira Light master).
    They're mapped onto the current, transformed outline relative to the source bbox:
    x proportionally, y as an offset from the nearer of ymin/ymax (proportional in
    the middle half). Anchor names are compared without underscores (top_right == topright).
    A mark attaches to the latest placed component that has the matching anchor (stacking).
  - An anchor pair is used only if Fira's own composite agrees with it (offset within
    ANCHOR_TOL on Fira's outlines); Fira sometimes places marks by hand (Ldot, ldot).
  - Redrawn glyphs get origin="built" and keep `components`, so a later stage can rerun this.
  - Fallback (no anchor pair, or a scaled/flipped component): keep the mark's position
    relative to its base as it was in Fira (x as a fraction of the base width, y as the
    gap above ymax / below ymin), measured on Fira at wght 400.
"""
from functools import lru_cache

import glyphsLib
from glyphsLib import glyphdata

from . import config as C
from . import glyphs
from .geom import bounds, is_empty, remap, translate, union
from .glyphs import GlyphSet

SOURCES = {  # origin -> [(file, master index, units scale)]
    "neue": [("comic-neue/ComicNeue_Roman.glyphs", 1), ("comic-neue/ComicNeue_Italics.glyphs", 1)],
    "fira": [("fira-code/FiraCode.glyphs", 0)],
}
ANCHOR_TOL = 12  # units (UPM 1000)
SCALE = {"neue": 1.0, "fira": C.FIRA_SCALE}


def _key(name):
    return name.lstrip("_").replace("_", "")


@lru_cache(maxsize=None)
def _anchor_table(origin, italic):
    """production name -> ({anchor key: (x, y)}, bbox) in source units, for one source file."""
    fn, mi = SOURCES[origin][min(italic, len(SOURCES[origin]) - 1)]
    font = glyphsLib.GSFont(str(C.UPSTREAM / fn))
    mid = font.masters[mi].id
    out, refs = {}, {}
    for g in font.glyphs:
        layer = g.layers[mid]
        if layer is None:
            continue
        prod = g.production or glyphdata.get_glyph(g.name).production_name
        b = layer.bounds
        if b is None:
            continue
        bbox = (b.origin.x, b.origin.y, b.origin.x + b.size.width, b.origin.y + b.size.height)
        out[prod] = ({a.name: tuple(a.position) for a in layer.anchors}, bbox)
        if len(layer.components) == 1 and not layer.paths and layer.anchors:
            c = layer.components[0]
            refs.setdefault(c.name, (layer.anchors, tuple(c.position)))
    # spacing accents (macron, acute) have no anchors; borrow them from the comb mark that wraps them
    for g in font.glyphs:
        prod = g.production or glyphdata.get_glyph(g.name).production_name
        if prod in out and not out[prod][0] and g.name in refs:
            anchors, (ox, oy) = refs[g.name]
            out[prod] = ({a.name: (a.position[0] - ox, a.position[1] - oy) for a in anchors}, out[prod][1])
    return out


def _anchors(g, src_name, italic):
    """Anchors of glyph g mapped onto its current outline: {key: (x, y)} keyed with/without '_'."""
    if g.origin not in SOURCES or is_empty(g.path):
        return {}
    entry = _anchor_table(g.origin, italic).get(src_name)
    if not entry or not entry[0]:
        return {}
    anchors, (sx0, sy0, sx1, sy1) = entry
    k = SCALE[g.origin]
    x0, y0, x1, y1 = bounds(g.path)
    sw, sh = max(sx1 - sx0, 1), max(sy1 - sy0, 1)
    out = {}
    for name, (ax, ay) in anchors.items():
        x = x0 + (ax - sx0) / sw * (x1 - x0)
        if ay >= sy1 - 0.25 * sh:
            y = y1 + (ay - sy1) * k
        elif ay <= sy0 + 0.25 * sh:
            y = y0 + (ay - sy0) * k
        else:
            y = y0 + (ay - sy0) / sh * (y1 - y0)
        out[("_" if name.startswith("_") else "") + _key(name)] = (x, y)
    return out


def _transform(p, t):
    (xx, xy), (yx, yy) = t
    return remap(p, lambda x, y: (xx * x + yx * y, xy * x + yy * y))


@lru_cache(maxsize=None)
def _fira_transforms():
    """composite name -> [2x2 transform or None] per component, from Fira's glyf."""
    glyf = glyphs.fira_font(400.0)["glyf"]
    out = {}
    for n in glyf.keys():
        g = glyf[n]
        if g.isComposite():
            out[n] = [getattr(c, "transform", None) for c in g.components]
    return out


def _fallback(comp, base_name, dx, dy, t, placed_base, cur_mark):
    """Offset that keeps the mark where Fira had it relative to the base."""
    fira = glyphs.fira(400.0)
    if base_name not in fira or comp not in fira:
        return dx, dy
    fb = bounds(fira[base_name].path)
    fm_path = fira[comp].path if t is None else _transform(fira[comp].path, t)
    fm = bounds(translate(fm_path, dx, dy))
    nb, nm = bounds(placed_base), bounds(cur_mark)
    rel = ((fm[0] + fm[2]) / 2 - fb[0]) / max(fb[2] - fb[0], 1)
    ox = nb[0] + rel * (nb[2] - nb[0]) - (nm[0] + nm[2]) / 2
    if fm[1] >= fb[3] - 20:            # above the base: keep the gap over ymax
        oy = nb[3] + (fm[1] - fb[3]) - nm[1]
    elif fm[3] <= fb[1] + 20:          # below: keep the gap under ymin
        oy = nb[1] - (fb[1] - fm[3]) - nm[3]
    else:                              # beside/through: keep its centre's relative height
        rely = ((fm[1] + fm[3]) / 2 - fb[1]) / max(fb[3] - fb[1], 1)
        oy = nb[1] + rely * (nb[3] - nb[1]) - (nm[1] + nm[3]) / 2
    return ox, oy


def _is_italic(gs):
    """Slant check on `l`: stem centre drifts right going up."""
    l = gs.get("l")
    if l is None:
        return False
    from .geom import intersect, rect
    cx = []
    for y in (100, 450):
        cs = list(intersect(l.path, rect(-5000, y - 2, 5000, y + 2)).contours)
        if not cs:
            return False
        cx.append((cs[0].bounds[0] + cs[0].bounds[2]) / 2)
    return cx[1] - cx[0] > 30


def recompose(gs):
    italic = _is_italic(gs)
    src_name = {merged: neue for neue, merged in getattr(gs, "neue_names", {}).items()}
    transforms = _fira_transforms()
    out = GlyphSet(gs).copy_meta(gs)
    state = {}  # name -> True if changed (Neue-origin or redrawn)

    fira = glyphs.fira(400.0)

    def fira_anchors(name):
        return _anchors(fira[name], name, False) if name in fira else {}

    def anchors_of(name, g):
        return _anchors(g, src_name.get(name, name) if g.origin == "neue" else name, italic)

    def visit(name):
        if name in state:
            return state[name]
        state[name] = False  # cycle guard
        g = out.get(name)
        if g is None:
            return False
        if g.origin == "neue" or not g.components:  # Neue drew its own accented glyphs
            state[name] = g.origin == "neue"
            return state[name]
        kids = [visit(c) for c, _, _ in g.components if c in out]
        if not any(kids) or any(c not in out for c, _, _ in g.components):
            return False
        ts = transforms.get(name, [None] * len(g.components))
        base_name, bdx, bdy = g.components[0]
        base = out[base_name]
        path = translate(base.path, bdx, bdy)
        shift = lambda a, ox, oy: {k: (x + ox, y + oy) for k, (x, y) in a.items() if not k.startswith("_")}
        # (anchors on the new outline, anchors on Fira's original) per placed component
        placed = [(shift(anchors_of(base_name, base), bdx, bdy), shift(fira_anchors(base_name), bdx, bdy))]
        placed_base = path
        for (comp, dx, dy), t in zip(g.components[1:], ts[1:]):
            cg = out[comp]
            cp = cg.path if t is None else _transform(cg.path, t)
            ma = anchors_of(comp, cg) if t is None else {}
            fm = fira_anchors(comp) if t is None else {}
            off = None
            for key in (k for k in ma if k.startswith("_")):
                for pa, fa in reversed(placed):
                    if key[1:] not in pa:
                        continue
                    # trust the anchor only if Fira itself placed this mark by it (Ldot isn't)
                    if key in fm and key[1:] in fa:
                        fx, fy = fa[key[1:]][0] - fm[key][0], fa[key[1:]][1] - fm[key][1]
                        if abs(fx - dx) <= ANCHOR_TOL and abs(fy - dy) <= ANCHOR_TOL:
                            off = (pa[key[1:]][0] - ma[key][0], pa[key[1:]][1] - ma[key][1])
                    break
                if off:
                    break
            ox, oy = off or _fallback(comp, base_name, dx, dy, t, placed_base, cp)
            path = union(path, translate(cp, ox, oy))
            placed.append((shift(ma, ox, oy), shift(fm, dx, dy)))
        out[name] = g.with_(path=path, adv=base.adv, origin="built")
        state[name] = True
        return True

    for n in list(out.keys()):
        visit(n)
    return out
