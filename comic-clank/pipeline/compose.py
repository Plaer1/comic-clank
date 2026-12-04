"""S2b compose: rebuild accented/composite glyphs from final CC bases. OWNER: S2 worker.

After merge, Fira composites (e.g. Ā = A + macron) still carry Fira-shaped bases.
Contract:
  recompose(gs) -> GlyphSet
    For every glyph with `components`, redraw it from the merged base + mark glyphs,
    positioning marks by anchors (Neue/Fira .glyphs sources in sources/upstream) or
    bbox fallback. Keeps adv of the base (exceptions below).

Rules:
  - Neue-origin glyphs are Neue's own drawings: never redrawn.
  - A composite is redrawn when any component is Neue-origin or was itself redrawn
    (nested composites go depth first). Pure-Fira composites are already consistent, but for the
    Greek letters with breathings, accents or iota (polytonic): all of them are redrawn.
  - Anchors come from the .glyphs sources (Neue middle master, Fira Light master).
    They're mapped onto the current, transformed outline relative to the source bbox:
    x proportionally, y as an offset from the nearer of ymin/ymax (proportional in
    the middle half). Anchor names are compared without underscores (top_right == topright).
    A mark attaches to the latest placed component that has the matching anchor (stacking).
  - An anchor pair is used only if Fira's own composite agrees with it (offset within
    ANCHOR_TOL on Fira's outlines); Fira sometimes places marks by hand (Ldot, ldot).
  - `a_b_c.liga` composites follow the S6 contract (adv = adv(c), art from -(adv(a)+adv(b))):
    each component's ink centre keeps its spot in its Fira char cell, remapped to the new widths.
  - Flipped components are mirrored against their new advance / ink height (`existential`).
    In an italic our parts are already slanted, and a flip turns a slant backwards: there the
    flip is made on the upright shape and slanted again, so ∀ ∃ ␦ lean like the rest (_part).
    Tiles italic.py keeps upright (gs.upright) are flipped as they are.
  - Ink may overhang the box by OVERHANG beyond the base's own overhang; past that the
    advance grows (and the glyph shifts right for a left overhang).
  - Redrawn glyphs get origin="built" and keep `components`, so a later stage can rerun this.
  - Fallback (no anchor pair, or a scaled/flipped component): keep the mark's position
    relative to its base as it was in Fira (x as a fraction of the base width when over/under
    it, else as the distance from the nearer edge; y as the
    gap above ymax / below ymin), measured on Fira at wght 400.
"""
import math
from functools import lru_cache

import glyphsLib
from glyphsLib import glyphdata

from . import config as C
from . import glyphs, topology
from pathops import PathOpsError

from .geom import bounds, clean, embolden, intersect, is_empty, remap, thin, translate, union
from .glyphs import GlyphSet
from .italic import OY  # the slant origin of italicize
from .sans import components

SOURCES = {  # origin -> [(file, master index, units scale)]
    "neue": [("comic-neue/ComicNeue_Roman.glyphs", 1), ("comic-neue/ComicNeue_Italics.glyphs", 1)],
    "fira": [("fira-code/FiraCode.glyphs", 0)],
}
OVERHANG = 50  # units a recomposed glyph's ink may stick out of its box, beyond the base's own
SB = 60  # shortcut: flat sidebearings for spacing glyphs built on a mark; S4 respaces anyway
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


def _part(p, t, tan=0.0, dy=0.0):
    """One of our parts under Fira's transform t (None: as it is). tan: the part's slant (0 when
    upright). A flip (negative determinant: ∀ from A, ∃ from E) of a slanted part would lean it
    backwards, so it is unslanted, flipped and slanted again about OY, as italicize slants
    Fira's own composites; Fira's raise dy of the part is slanted with it (dy * tan to the right)."""
    if not t:
        return p
    (xx, xy), (yx, yy) = t
    if not tan or xx * yy - xy * yx >= 0:
        return _transform(p, t)
    q = _transform(remap(p, lambda x, y: (x - (y - OY) * tan, y)), t)
    return remap(q, lambda x, y: (x + (y + dy - OY) * tan, y))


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


def _fallback(comp, base_name, dx, dy, t, placed_base, cur_mark, tan=0.0):
    """Offset that keeps the mark where Fira had it relative to the base. Fira's reference is
    upright, so an italic base and mark are measured unslanted and the offset is reslanted."""
    if tan:
        unslant = lambda p: remap(p, lambda x, y: (x - y * tan, y))
        ox, oy = _fallback(comp, base_name, dx, dy, t, unslant(placed_base), unslant(cur_mark))
        return ox + oy * tan, oy
    fira = glyphs.fira(400.0)
    if base_name not in fira or comp not in fira:
        return dx, dy
    fb = bounds(fira[base_name].path)
    fm_path = fira[comp].path if t is None else _transform(fira[comp].path, t)
    fm = bounds(translate(fm_path, dx, dy))
    nb, nm = bounds(placed_base), bounds(cur_mark)
    cx = (fm[0] + fm[2]) / 2
    if fb[0] <= cx <= fb[2]:           # over/under the base: same fraction of its width
        tx = nb[0] + (cx - fb[0]) / max(fb[2] - fb[0], 1) * (nb[2] - nb[0])
    elif cx > fb[2]:                   # beside it (ldot, tonos): same distance from that edge
        tx = nb[2] + (cx - fb[2])
    else:
        tx = nb[0] - (fb[0] - cx)
    ox = tx - (nm[0] + nm[2]) / 2
    if fm[1] >= fb[3] - 20:            # above the base: keep the gap over ymax
        oy = nb[3] + (fm[1] - fb[3]) - nm[1]
    elif fm[3] <= fb[1] + 20:          # below: keep the gap under ymin
        oy = nb[1] - (fb[1] - fm[3]) - nm[3]
    else:                              # beside/through: keep its centre's relative height
        rely = ((fm[1] + fm[3]) / 2 - fb[1]) / max(fb[3] - fb[1], 1)
        oy = nb[1] + rely * (nb[3] - nb[1]) - (nm[1] + nm[3]) / 2
    return ox, oy


def _refit(t, dx, dy, new, old):
    """Re-fit a flipped component's Fira offset to the new outline: mirror it against its own
    advance (x) or its own ink height (y), as Fira did against its 600 cell / its ink."""
    if t is None or old is None:
        return dx, dy
    (xx, _), (_, yy) = t
    if xx < 0:
        dx += new.adv - old.adv
    if yy < 0:
        (_, n0, _, n1), (_, o0, _, o1) = bounds(new.path), bounds(old.path)
        dy += (n0 + n1) - (o0 + o1)
    return dx, dy


def _fit_box(path, base, bdx, old):
    """Advance = base advance, but ink may overhang the box by at most OVERHANG beyond what the
    base itself overhangs; past that the box grows (Greek tonos caps, ldot's dot).
    Zero-width marks keep adv 0 and Fira's ink centre (Neue marks sit left of the origin,
    Fira's in the cell). A spacing glyph built on a mark (psili U+1FBF) gets SB each side."""
    if is_empty(path):
        return path, base.adv
    x0, _, x1, _ = bounds(path)
    if old is not None and old.adv == 0:
        ox0, _, ox1, _ = bounds(old.path)
        return translate(path, (ox0 + ox1 - x0 - x1) / 2), 0
    if base.adv == 0:
        return translate(path, SB - x0), x1 - x0 + 2 * SB
    adv = base.adv
    bx0, _, bx1, _ = bounds(base.path)
    lo, hi = min(0, bx0 + bdx) - OVERHANG, max(adv, bx1 + bdx) + OVERHANG
    if x0 < lo:
        path, adv, x1 = translate(path, lo - x0), adv + (lo - x0), x1 + (lo - x0)
    if x1 > hi:
        adv += x1 - hi
    return path, adv


def _liga_parts(name):
    """Component chars of an `a_b_c.liga*` name, else None."""
    stem = name.split(".")[0]
    return stem.split("_") if ".liga" in name and "_" in stem else None


def _ligature(g, ts, parts, out, fira, slope):
    """S6 contract: stands at the last char, adv = adv(last), art spans [-(adv(a)+adv(b)), adv(c)].
    Each component keeps its ink centre at the same spot of the same char cell as in Fira."""
    n = len(parts)
    advs = [out[p].adv if p in out and out[p].adv else C.MONO_ADV for p in parts]
    starts = [-sum(advs[:-1]) + sum(advs[:i]) for i in range(n)]

    def xmap(x):
        f = x + C.MONO_ADV * (n - 1)  # Fira's art starts at -600*(n-1)
        j = min(max(int(f // C.MONO_ADV), 0), n - 1)
        return starts[j] + (f - C.MONO_ADV * j) / C.MONO_ADV * advs[j]

    path = None
    for (comp, dx, dy), t in zip(g.components, ts):
        cg, fg = out[comp], fira.get(comp)
        cp = _part(cg.path, t, slope(comp))
        if is_empty(cp):
            continue
        dx, dy = _refit(t, dx, dy, cg, fg)
        if fg is not None:
            fx0, _, fx1, _ = bounds(translate(_transform(fg.path, t) if t else fg.path, dx, dy))
            x0, _, x1, _ = bounds(cp)
            dx = xmap((fx0 + fx1) / 2) - (x0 + x1) / 2
        q = translate(cp, dx, dy)
        path = q if path is None else union(path, q)
    return (path if path is not None else g.path), advs[-1]


PICTURE_GAP = 14  # white the small letters of a control picture keep between them


def _picture(g, ts, out, fira, slope):
    """A control picture (U+2400-243F: NUL, DLE ...): Fira sets three small letters side by side,
    200 units apart. Each of ours goes where Fira's stands: same ink centre, same foot. They were
    placed as marks on the first letter, which piled all three onto it. Our letters are wider than
    Fira's: where two would touch, all are drawn that much smaller, each about its own foot."""
    parts = []
    for (comp, dx, dy), t in zip(g.components, ts):
        cg, fg = out[comp], fira.get(comp)
        cp = _part(cg.path, t, slope(comp))
        if is_empty(cp):
            continue
        tc = topology.of_path(cp)
        if tc and tc[0] > 1:
            # a letter in two pieces (K: arm and stem, 20 units apart at full size) is 7 apart at this
            # size and meets at some weights only: joined at every weight (a closing by 5)
            try:
                shut = clean(thin(embolden(cp, 5.0), 5.0))
                if (topology.of_path(shut) or tc)[1] == tc[1]:
                    cp = shut
            except PathOpsError:
                pass
        x0, y0, x1, _ = bounds(cp)
        cx, foot = dx + (x0 + x1) / 2, dy + y0
        if fg is not None and not is_empty(fg.path):
            fx0, fy0, fx1, _ = bounds(translate(_transform(fg.path, t), dx, dy))
            cx, foot = (fx0 + fx1) / 2, fy0
        parts.append((cp, cx, foot))
    if not parts:
        return g.path
    row = sorted((p for p in parts), key=lambda p: p[1])
    k = 1.0
    for (a, ca, fa), (b, cb, fb) in zip(row, row[1:]):
        (a0, _, a1, _), (b0, _, b1, _) = bounds(a), bounds(b)
        if abs(fa - fb) < 40 and cb - ca > 1:  # two letters on one line
            k = min(k, (cb - ca - PICTURE_GAP) / max((a1 - a0 + b1 - b0) / 2, 1.0))
    path = None
    for cp, cx, foot in parts:
        x0, y0, x1, _ = bounds(cp)
        mx = (x0 + x1) / 2
        q = remap(cp, lambda x, y, mx=mx, y0=y0: (cx + (x - mx) * k, foot + (y - y0) * k))
        path = q if path is None else union(path, q)
    return path


def _is_italic(gs):
    """A set italicize made (gs.upright, carried by copy_meta) is italic. Otherwise the slant check on `l`:
    stem centre drifts right going up. The `l` alone read the heavy Dyslexic l (Medium-Bold Italic: its
    foot joins the stem at y=100) as upright, so those italics were spaced and composed as uprights."""
    if getattr(gs, "upright", None):
        return True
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


JOIN_REACH, JOIN_OVER = 120, 4  # units a detached piece is moved to reach the piece it belongs to, and overlaps it


def _rejoin(path, ref):
    """Fira draws `$>` and `<$>` in one piece; comicify leaves the < and > 15-20 units off the $ at Light and
    Regular (a thin joint) and joined from Medium up. Each detached piece moves the shortest way until it
    touches (overlapping by JOIN_OVER), so the pieces are the same at every weight."""
    want, parts = topology.of_path(ref), components(path)
    if not want or len(parts) <= want[0]:
        return path
    base = max(parts, key=lambda q: abs(q.area))
    out = base
    for q in sorted((q for q in parts if q is not base), key=lambda q: abs(sum(bounds(q)[::2]) / 2 - sum(bounds(base)[::2]) / 2)):
        best = None
        for k in range(16):
            ux, uy = math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)
            for d in range(0, min(JOIN_REACH, best[0] if best else JOIN_REACH) + 2, 2):
                if not is_empty(intersect(out, translate(q, ux * d, uy * d))):
                    best = (d, ux, uy)
                    break
        if best is None:
            return path
        d, ux, uy = best
        out = union(out, translate(q, ux * (d + JOIN_OVER), uy * (d + JOIN_OVER)))
    return out


def _attach(path, cp, ox, oy):
    """A part the source fuses to its letter landed clear of it (the italic ogonek of uni04BE):
    slide it the shortest way, up or sideways, until it touches."""
    for d in range(4, 84, 4):
        for ex, ey in ((0, d), (-d, 0), (d, 0), (-d, d), (d, d)):
            if not is_empty(intersect(path, translate(cp, ox + ex, oy + ey))):
                return ox + ex, oy + ey + 4  # 4 more, so the join is a join and not a hairline
    return ox, oy


# The smooth breathing is the mirror image of the rough one (U+1FFE) in Fira, set from the comma below. Ours is Neue's, with
# a comma's foot: rebuilt from it, ἀ had 1.4 times the breathing ἁ has (0.75 in the flat base). Both stay Fira's.
FIRA_OWN = {"uni1FBF", "uni1FBD"}
COMMA = {"uni0162": "uni021A", "uni0163": "uni021B"}  # Ţ ţ have the comma of Ț ț, as Comic Neue's (Fira hangs a cedilla under them, which Bold has no room for)


def polytonic(g):
    """A Greek letter with breathings, accents or iota (U+1F00-1FFF) that Fira composes. Redrawn from its parts also where
    they are all Fira's: one in three (ὰ ᾲ ᾼ Ἀ) has a part of Neue's and is, and the others, styled whole, had another iota
    (in the Dyslexic families heavy under ᾳ ᾁ ῼ, light under ᾲ ᾼ ῌ) and an α a little unlike α (Sans Regular ᾳ ἂ, Bold ᾁ)."""
    return len(g.components) > 1 and any(0x1F00 <= u <= 0x1FFF for u in g.unicodes)


def recompose(gs):
    italic = _is_italic(gs)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    src_name = {merged: neue for neue, merged in getattr(gs, "neue_names", {}).items()}
    transforms = _fira_transforms()
    upright = getattr(gs, "upright", set())  # tiles italicize kept upright: no slant to keep
    slope = lambda comp: 0.0 if comp in upright and out[comp].origin == "fira" else tan  # noqa: E731
    out = GlyphSet(gs).copy_meta(gs)
    state = {}  # name -> True if changed (Neue-origin or redrawn)

    fira = glyphs.fira(400.0)

    def fira_anchors(name):
        return _anchors(fira[name], name, False) if name in fira else {}

    def anchors_of(name, g):
        return _anchors(g, src_name.get(name, name) if g.origin == "neue" else name, italic)

    def joined(name, base_name):
        """Fira draws this composite's parts fused (an ogonek or hook hanging off its letter)."""
        a, b = (topology.of_path(fira[n].path) if n in fira else None for n in (name, base_name))
        return bool(a and b and a[0] <= b[0])

    def fused(prev, comp, dx, dy, t):
        """Fira's own part touches Fira's earlier parts as Fira places them (the ogonek of iogonek.cv03 on
        the stem, whatever else the glyph has: its dot keeps `joined` from seeing it). prev: [(name, dx, dy, t)]."""
        if comp not in fira:
            return False
        c = translate(_transform(fira[comp].path, t) if t else fira[comp].path, dx, dy)
        for n, x, y, tt in prev:
            if n in fira and not is_empty(intersect(translate(_transform(fira[n].path, tt) if tt else fira[n].path, x, y), c)):
                return True
        return False

    def visit(name):
        if name in state:
            return state[name]
        state[name] = False  # cycle guard
        g = out.get(name)
        if g is None:
            return False
        if g.origin == "neue" or not g.components or name in FIRA_OWN:  # Neue drew its own accented glyphs
            state[name] = g.origin == "neue"
            return state[name]
        if name in COMMA and visit(COMMA[name]):
            twin = out[COMMA[name]]
            out[name] = g.with_(path=twin.path, adv=twin.adv, components=twin.components, origin="built")
            state[name] = True
            return True
        kids = [visit(c) for c, _, _ in g.components if c in out]
        if not (any(kids) or polytonic(g)) or any(c not in out for c, _, _ in g.components):
            return False
        ts = transforms.get(name, [None] * len(g.components))
        parts = _liga_parts(name)
        if parts:
            path, adv = _ligature(g, ts, parts, out, fira, slope)
            out[name] = g.with_(path=path, adv=adv, origin="built")
            state[name] = True
            return True
        if len(g.components) > 1 and all(t is not None for t in ts) and g.unicodes and all(0x2400 <= u <= 0x243F for u in g.unicodes):
            out[name] = g.with_(path=_picture(g, ts, out, fira, slope), origin="built")
            state[name] = True
            return True
        base_name, bdx, bdy = g.components[0]
        base = out[base_name]
        bdx, bdy = _refit(ts[0], bdx, bdy, base, fira.get(base_name))
        path = translate(_part(base.path, ts[0], slope(base_name), bdy), bdx, bdy)
        shift = lambda a, ox, oy: {k: (x + ox, y + oy) for k, (x, y) in a.items() if not k.startswith("_")}
        # Fira's offsets at wght 400, where its anchors are read: `trust` below is asked once, not per weight. Asked of
        # this weight's own offsets, 100-odd composites took the anchor at some weights and the fallback at others
        # (Į's ogonek: at the foot's right end up to Regular, under its middle from Medium; ų Ľ Й Ὠ)
        own = fira[name].components if name in fira else ()
        at400 = own if [c for c, _, _ in own] == [c for c, _, _ in g.components] else g.components
        # (anchors on the new outline, anchors on Fira's original) per placed component
        placed = [(shift(anchors_of(base_name, base), bdx, bdy), shift(fira_anchors(base_name), *at400[0][1:]))]
        placed_base = path
        earlier = [(*g.components[0], ts[0])]  # Fira's own parts before this one (for `fused`)
        for (comp, dx, dy), (_, rdx, rdy), t in zip(g.components[1:], at400[1:], ts[1:]):
            cg = out[comp]
            cp = _part(cg.path, t, slope(comp))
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
                        if abs(fx - rdx) <= ANCHOR_TOL and abs(fy - rdy) <= ANCHOR_TOL:
                            off = (pa[key[1:]][0] - ma[key][0], pa[key[1:]][1] - ma[key][1])
                    break
                if off:
                    break
            ox, oy = off or _fallback(comp, base_name, dx, dy, t, placed_base, cp, tan)
            if (joined(name, base_name) or (not g.unicodes and fused(earlier, comp, dx, dy, t))) \
                    and is_empty(intersect(path, translate(cp, ox, oy))):
                ox, oy = _attach(path, cp, ox, oy)
            earlier.append((comp, dx, dy, t))
            path = union(path, translate(cp, ox, oy))
            placed.append((shift(ma, ox, oy), shift(fm, rdx, rdy)))
        flip = ts[0] and ts[0][0][0] * ts[0][1][1] - ts[0][0][1] * ts[0][1][0] < 0
        if flip and not g.unicodes and len(g.components) == 1 and name in fira \
                and topology.of_path(path) != topology.of_path(fira[name].path):
            # our part lacks what Fira's flipped part has (Comic Neue's plain 0 for Fira's slashed one in
            # zero.cv12, the reversed slash): Fira's own drawing stays, as zero.cv11 and cv13 do
            state[name] = False
            return False
        # a mirrored base stands in its own advance: Fira's offset there is the mirror's, not a shift
        # (it had put the limit past the box, so an italic ␦ leaning right never got room)
        path, adv = _fit_box(path, base, 0.0 if ts[0] and ts[0][0][0] < 0 else bdx, fira.get(name))
        out[name] = g.with_(path=path, adv=adv, origin="built")
        state[name] = True
        return True

    for n in list(out.keys()):
        visit(n)
    for n in ("dollar_greater.liga", "less_dollar_greater.liga"):
        if n in out and n in fira:
            out[n] = out[n].with_(path=_rejoin(out[n].path, fira[n].path))
    return out
