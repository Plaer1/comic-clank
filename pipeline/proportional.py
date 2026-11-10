"""S4 proportional: natural widths for non-mono families. OWNER: S4 worker.

Contract:
  proportionalize(gs, family) -> GlyphSet   (new set; input untouched)
    Fira-derived glyphs get proportional spacing; mono-squeezed glyphs widened;
    ligatures sized to their proportional components. Cell glyphs (box drawing,
    blocks, braille, powerline) keep 600.
  add_homoglyph_kerning(gs) -> GlyphSet     (run AFTER features_for: Neue kern groups
    and pairs extended to the Greek/Cyrillic homoglyphs, which share Latin outlines)

Rules (notes: .clanker/robonotes/comic-clank/s4-proportional.md):
  - Spacing: per side, sb = B + K * mean(min(depth(y), c)) over N scanlines of a band
    (lowercase 0..x-height, caps/figures 0..cap, symbols their own ink range); depth =
    distance of the side profile from its extreme. B, K, c are least-squares fitted per
    case on this GlyphSet's own Latin (A-Z a-z 0-9), so Sans/Serif share the fit and
    Dyslexic inherits its Latin's 30*s tracking automatically.
  - Widening: WIDE letters (Ш Ж Ю Љ ... and their WITH-variants) are scaled to a
    target body width (multiple of H or n) with stem-preserving horizontal scaling.
  - Homoglyphs copy the Latin glyph (outline + advance).
  - Composites whose base is a respaced Fira glyph inherit the base's transform.
  - Recomposed ("built") letters whose marks stick out of the base's body (Greek
    breathings, ldot) get the base's sidebearing on that side; built symbols that
    overflow their box are autospaced.
  - calt glyphs (S6 contract): adv = adv(source); X.spacer empty; a_b_c.liga artwork
    mapped piecewise-linearly from Fira's 600 cells onto the proportional cells
    (-(adv a + adv b) .. adv c); .seq pieces from [0, 600] to [0, adv]. Small pieces
    (dots, bars, whole components that fit their new cell) move without scaling;
    others are scaled with stem compensation. Tile edges stay flush.
"""
import math
import unicodedata as ud
from functools import lru_cache

from fontTools.pens.basePen import BasePen

from . import comicify, compose, config as C, features
from .geom import MapPen, Path, bounds, clean, embolden, intersect, is_empty, rect, remap, translate, union
from .glyphs import GlyphSet

CELL = C.MONO_ADV
N = 24  # scanlines per side profile
FIT_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
SYM_CHARS = "+=<>*#&?!$()[]{}/\\|~"

# Body-band ink width as a multiple of H (caps) / n (lowercase) ink width. A "WITH ..." variant
# (Җ, Ӂ ...) takes its base letter's value.
WIDE = {
    "Ш": 1.30, "Щ": 1.30, "Ж": 1.45, "Ю": 1.25, "Ы": 1.15, "Љ": 1.45, "Њ": 1.40, "Ѭ": 1.70, "Ѫ": 1.35,
    "Ѩ": 1.45, "Ԫ": 1.45, "Ѿ": 1.45,
    "ш": 1.65, "щ": 1.65, "ж": 1.80, "ю": 1.50, "ы": 1.40, "љ": 1.55, "њ": 1.50, "ѭ": 1.95, "ѫ": 1.55,
    "ѩ": 1.70, "ԫ": 1.70, "ѿ": 1.70, "м": 1.20,
}
HOMOGLYPHS = dict(zip(
    "АВЕКМНОРСТХаеорсухЅІЈѕіјҮΑΒΕΖΗΙΚΜΝΟΡΤΥΧο",
    "ABEKMHOPCTXaeopcyxSIJsijYABEZHIKMNOPTYXo"))
SPACES = {  # Fira's 600 spaces -> proportional (em fractions; figure/punctuation spaces by glyph)
    0x2000: 500, 0x2001: 1000, 0x2002: 500, 0x2003: 1000, 0x2004: 333, 0x2005: 250, 0x2006: 167,
    0x2009: 200, 0x200A: 100, 0x202F: 200, 0x205F: 222, 0x3000: 1000, 0x2007: "zero", 0x2008: "period",
}


# ---------- scanline profiles ----------

class _Flat(BasePen):
    """Polyline edges of a path (curves sampled)."""

    def __init__(self):
        super().__init__(None)
        self.e, self.p, self.s = [], None, None

    def _moveTo(self, p): self.p = self.s = p
    def _lineTo(self, p): self.e.append((*self.p, *p)); self.p = p

    def _curveToOne(self, a, b, c):
        p0 = self.p
        for i in range(1, 9):
            t = i / 8
            self._lineTo(tuple((1 - t) ** 3 * p0[k] + 3 * (1 - t) ** 2 * t * a[k] + 3 * (1 - t) * t * t * b[k] + t ** 3 * c[k]
                               for k in (0, 1)))

    def _qCurveToOne(self, a, b):
        p0 = self.p
        for i in range(1, 7):
            t = i / 6
            self._lineTo(tuple((1 - t) ** 2 * p0[k] + 2 * (1 - t) * t * a[k] + t * t * b[k] for k in (0, 1)))

    def _closePath(self):
        if self.p != self.s:
            self._lineTo(self.s)
    _endPath = _closePath


def runs(path, ys):
    """Per y: sorted ink runs [(x0, x1)] (even-odd), [] when no ink."""
    f = _Flat()
    path.draw(f)
    out = []
    for y in ys:
        xs = sorted(x0 + (y - y0) * (x1 - x0) / (y1 - y0) for x0, y0, x1, y1 in f.e if y0 <= y < y1 or y1 <= y < y0)
        out.append([(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)])
    return out


def profile(path, y0, y1):
    """Left/right ink extremes per scanline (None = no ink) over [y0, y1]."""
    r = runs(path, [y0 + (y1 - y0) * (i + 0.5) / N for i in range(N)])
    return [rr[0][0] if rr else None for rr in r], [rr[-1][1] if rr else None for rr in r]


def _feat(xs, extreme, sign, c):
    return sum(c if x is None else min(sign * (x - extreme), c) for x in xs) / len(xs)


# ---------- spacing model ----------

def _case(gs, g):
    us = g.unicodes or (gs[g.name.split(".")[0]].unicodes if g.name.split(".")[0] in gs else [])
    cat = ud.category(chr(us[0])) if us else "So"
    return "Ll" if cat == "Ll" else "Lu" if cat in ("Lu", "Lt", "Lo", "Nd") else "S"


class Spacing:
    def __init__(self, gs, tan=0.0):
        self.tan = tan
        self.xh = gs["x"].bounds[3]
        self.cap = gs["H"].bounds[3]
        self.oy = C.XH / 2  # slant origin = S5 italic.OY: unslanted Fira cells sit back on the 600 grid
        self.stem = max(b - a for a, b in runs(self.up(gs["l"].path), [0.6 * self.xh])[0])
        cm = gs.by_unicode()
        sides = {"Lu": [], "Ll": [], "S": []}
        for ch in FIT_CHARS + SYM_CHARS:
            n = cm.get(ord(ch))
            if not n:
                continue
            g = gs[n]
            k = "S" if ch in SYM_CHARS else _case(gs, g)
            p = self.up(g.path)
            L, R, lx, rx = self.measure(p, k)
            if lx is None:
                continue
            sides[k] += [(L, lx, 1, lx), (R, rx, -1, g.adv - rx)]
        self.params = {k: self._fit(v) for k, v in sides.items() if k != "S"}
        _, K, c = self.params["Lu"]  # symbols: Lu shape response, own base
        res = sorted(sb - K * _feat(xs, e, s, c) for xs, e, s, sb in sides["S"])
        self.params["S"] = (res[len(res) // 2] if res else self.params["Lu"][0], K, c)

    @staticmethod
    def _fit(rows):
        best = None
        for c in range(20, 310, 10):
            X = [_feat(xs, e, s, c) for xs, e, s, _ in rows]
            Y = [sb for *_, sb in rows]
            mx, my = sum(X) / len(X), sum(Y) / len(Y)
            K = sum((a - mx) * (b - my) for a, b in zip(X, Y)) / (sum((a - mx) ** 2 for a in X) or 1)
            B = my - K * mx
            err = sum(abs(B + K * a - b) for a, b in zip(X, Y)) / len(X)
            if best is None or err < best[0]:
                best = (err, B, K, c)
        return best[1:]

    def up(self, p):
        return remap(p, lambda x, y: (x - (y - self.oy) * self.tan, y)) if self.tan else p

    def down(self, p):
        return remap(p, lambda x, y: (x + (y - self.oy) * self.tan, y)) if self.tan else p

    def band(self, p, case):
        if case == "Ll":
            return 0.0, self.xh
        if case == "Lu":
            return 0.0, self.cap
        b = bounds(p)
        return b[1], b[3]

    def measure(self, p, case):
        """(L, R, lx, rx) profiles + extremes in the case band; symbols' band = ink range.
        Glyphs that barely touch their band (superiors, numerators) use their ink range."""
        if is_empty(p):
            return None, None, None, None
        y0, y1 = self.band(p, case)
        if y1 - y0 < 4:
            b = bounds(p)
            y0, y1 = b[1], b[3] + 0.01
        L, R = profile(p, y0, y1)
        if sum(x is not None for x in L) < 0.6 * N and case != "S":
            b = bounds(p)
            L, R = profile(p, b[1], b[3])
        xs = [x for x in L if x is not None]
        if not xs:
            return L, R, None, None
        return L, R, min(xs), max(x for x in R if x is not None)

    def sbs(self, p, case):
        """(lsb, rsb, lx, rx) for an upright (unslanted) path."""
        L, R, lx, rx = self.measure(p, case)
        if lx is None:
            return None
        k = "S" if case == "S" or sum(x is not None for x in L) < 0.6 * N else case
        B, K, c = self.params[k]
        return B + K * _feat(L, lx, 1, c), B + K * _feat(R, rx, -1, c), lx, rx


# ---------- stem-preserving horizontal scaling ----------

def _hshift_union(p, d):
    """Horizontal dilation by d per side: union of copies spread over [-d, d]."""
    n = max(2, math.ceil(2 * d / 4)) + 1
    acc = translate(p, -d)
    for i in range(1, n):
        acc = union(acc, translate(p, -d + 2 * d * i / (n - 1)))
    return acc


def hcompensate(p, a, stem):
    """After an x-scale by a, restore vertical-stem thickness (erode/dilate horizontally)."""
    d = abs(1 - a) * stem / 2
    if d < 1 or is_empty(p):
        return p
    if a > 1:  # exact for runs separated by gaps > d
        return intersect(intersect(translate(p, -d), p), translate(p, d))
    return _hshift_union(p, d)


def hscale(p, f, stem, ox=0.0):
    if abs(f - 1) < 1e-3:
        return p
    return hcompensate(remap(p, lambda x, y: (ox + (x - ox) * f, y)), f, stem)


# ---------- pieces (outer contour + its holes) ----------

def pieces(p):
    cs = [c for c in p.contours]
    if not cs:
        return []
    cw = max(cs, key=lambda c: abs(c.area)).clockwise
    outers = [c for c in cs if c.clockwise == cw]
    groups = {id(o): [o] for o in outers}

    def inside(h, o):
        a, b = h.bounds, o.bounds
        return a[0] >= b[0] - 1 and a[1] >= b[1] - 1 and a[2] <= b[2] + 1 and a[3] <= b[3] + 1

    for h in cs:
        if h.clockwise != cw:
            hosts = [o for o in outers if inside(h, o)]
            host = min(hosts, key=lambda o: abs(o.area)) if hosts else max(outers, key=lambda o: abs(o.area))
            groups[id(host)].append(h)
    out = []
    for grp in groups.values():
        q = Path()
        pen = q.getPen()
        for c in grp:
            c.draw(pen)
        out.append(q)
    return out


def clusters(ps, gap):
    """Merge pieces whose boxes come within `gap` (a glyph broken into fragments, e.g. Light ≠)."""
    groups = [[q, bounds(q)] for q in ps]
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b = groups[i][1], groups[j][1]
                if a[0] - gap < b[2] and b[0] - gap < a[2] and a[1] - gap < b[3] and b[1] - gap < a[3]:
                    q = Path()
                    pen = q.getPen()
                    groups[i][0].draw(pen)
                    groups[j][0].draw(pen)
                    groups[i] = [q, (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))]
                    del groups[j]
                    merged = True
                    break
            if merged:
                break
    return [q for q, _ in groups]


def _pwl(old, new):
    def f(x):
        i = 0 if x < old[0] else len(old) - 2 if x >= old[-1] else max(j for j in range(len(old) - 1) if old[j] <= x)
        return new[i] + (x - old[i]) * (new[i + 1] - new[i]) / (old[i + 1] - old[i])
    return f


PULL = 0.25  # share of Fira's mono pull-together kept for pieces that move as a whole


def map_cells(p, old, new, stem, plain=None):
    """Map artwork drawn on `old` cell boundaries onto `new` boundaries (x only).
    plain: per new cell, the plain character's ink span (x0, x1); Fira's cell centre maps to its
    centre. None = cell boxes. Pieces that fit one cell move as a whole: centred on the plain
    character, keeping PULL of Fira's offset; a piece Fira centred on a cell joint stays on the
    joint. Wider pieces are remapped and stem-compensated. Moved pieces are nudged off collisions."""
    if is_empty(p):
        return p
    plain = plain or list(zip(new, new[1:]))
    mids = [(a + b) / 2 for a, b in plain]
    oldk = sorted(old + [(a + b) / 2 for a, b in zip(old, old[1:])])
    newk = [v for pair in zip(new, mids) for v in pair] + [new[-1]]
    f = _pwl(oldk, newk)
    edges = [(s, v) for s, v in comicify.tile_edges(p, 0.5 * stem) if s in "lr"]
    if edges:
        p = comicify._extrude(p, edges)
    placed, moved = [], []
    for q in sorted(clusters(pieces(p), 0.3 * stem), key=lambda q: bounds(q)[0]):
        x0, _, x1, _ = bounds(q)
        cx = (x0 + x1) / 2
        j = min(range(len(old) - 1), key=lambda j: abs((old[j] + old[j + 1]) / 2 - cx))
        in_cell = x0 >= old[j] - 40 and x1 <= old[j + 1] + 40 and x1 - x0 <= new[j + 1] - new[j] + 20
        if x1 - x0 <= CELL / 2 and any(abs(cx - b) < 0.15 * CELL for b in old[1:-1]):
            moved.append(translate(q, f(cx) - cx))  # Fira centred it on a cell joint (`!` hugging `<`)
        elif x1 - x0 <= 1.6 * stem or in_cell:
            oc = (old[j] + old[j + 1]) / 2
            slope = (new[j + 1] - new[j]) / (old[j + 1] - old[j])
            moved.append(translate(q, mids[j] + (cx - oc) * slope * PULL - cx))
        else:
            a = (f(x1) - f(x0)) / (x1 - x0)
            placed.append(hcompensate(remap(q, lambda x, y: (f(x), y)), a, stem))
    for q in moved:  # whole pieces keep their width while cells shrink: nudge off any collision
        for _ in range(20):
            hit = [o for o in placed if not is_empty(intersect(embolden(q, 0.4 * stem), o))]
            if not hit:
                break
            qc, oc = (bounds(q)[0] + bounds(q)[2]) / 2, (bounds(hit[0])[0] + bounds(hit[0])[2]) / 2
            q = translate(q, 8 if qc >= oc else -8)
        placed.append(q)
    out = Path()
    pen = out.getPen()
    for q in placed:
        q.draw(pen)
    out = clean(out)
    if edges:
        box = [-1e5, -1e5, 1e5, 1e5]
        for s, v in edges:
            box["lbrt".index(s)] = f(v)
        out = intersect(out, rect(*box))
    return out


# ---------- the stage ----------

def _wide_k(g):
    if not g.unicodes:
        return None
    ch = chr(g.unicodes[0])
    if ch in WIDE:
        return WIDE[ch]
    name = ud.name(ch, "")
    for w, k in WIDE.items():
        if name.startswith(ud.name(w) + " WITH "):
            return k
    return None


def _is_cell(g, base):
    us = g.unicodes or (base.unicodes if base is not None else [])
    return any(comicify._exempt_u(u) for u in us)


def calt_parts(n, calt):
    """Component characters a calt glyph stands for (cells it spans), or None if not calt."""
    if ".liga" in n:
        return n.split(".liga")[0].split("_")
    if n in calt:
        return [calt[n]]
    if ".seq" in n or ".spacer" in n:
        return [n.split(".")[0]]
    return None


def proportionalize(gs, family):
    italic = compose._is_italic(gs)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    sp = Spacing(gs, tan)
    calt = features.calt_sources()
    out = GlyphSet(gs).copy_meta(gs)
    T = {}  # respaced Fira glyph -> (f, ox, dx, adv): new = translate(hscale(p, f, ox), dx)
    cm = gs.by_unicode()
    space_adv = gs["space"].adv if "space" in gs else 250

    def parts_of(n):  # encoded glyphs (Alpha <- Alphatonos in Greek caps calt) keep their own width
        return None if gs[n].unicodes else calt_parts(n, calt)

    def apply(g, t):
        f, ox, dx, adv = t
        q = sp.up(g.path)
        q = translate(hscale(q, f, sp.stem, ox), dx)
        return g.with_(path=sp.down(q), adv=adv)

    def autospace(n, g, k=None):
        q = sp.up(g.path)
        case = _case(gs, g)
        f, ox = 1.0, 0.0
        if k:
            L, R, lx, rx = sp.measure(q, case)
            ref = gs["n" if case == "Ll" else "H"]
            _, _, rlx, rrx = sp.measure(sp.up(ref.path), "Ll" if case == "Ll" else "Lu")
            target = k * (rrx - rlx)
            if rx - lx < 0.95 * target:
                f, ox = min(1.8, (target - sp.stem) / (rx - lx - sp.stem)), lx
                q = hscale(q, f, sp.stem, ox)
        s = sp.sbs(q, case)
        if s is None:
            return None
        lsb, rsb, lx, rx = s
        T[n] = (f, ox, lsb - lx, lsb + (rx - lx) + rsb)
        return T[n]

    def regular(n):
        if n in done:
            return out[n]
        g = gs[n]
        base_name = n.split(".")[0]
        base = gs.get(base_name) if base_name != n else None
        new = g
        if g.mark or not g.adv or _is_cell(g, base):
            pass
        elif g.origin == "fira" and is_empty(g.path):
            v = next((SPACES[u] for u in g.unicodes if u in SPACES), space_adv if g.adv == CELL else g.adv)
            new = g.with_(adv=gs[v].adv if isinstance(v, str) else v)
        elif g.origin in ("fira", "built") and g.components and gs.get(g.components[0][0]) is not None \
                and gs[g.components[0][0]].origin == "fira" and abs(g.adv - gs[g.components[0][0]].adv) < 1:
            b = g.components[0][0]
            regular(b)
            new = apply(g, T[b]) if b in T else g
            if b in T:
                T[n] = T[b]
        elif g.origin == "fira":
            sq = sp.up(g.path)
            if {s for s, _ in comicify.tile_edges(sq, 0.5 * sp.stem)} >= {"l", "r"}:
                pass  # tiles horizontally (scan lines etc.): keep the cell
            elif autospace(n, g, _wide_k(g)):
                new = apply(g, T[n])
        elif g.origin == "built" and not is_empty(g.path):
            new = built(n, g)
        out[n] = new
        done.add(n)
        return new

    def built(n, g):
        q = sp.up(g.path)
        x0, _, x1, _ = bounds(q)
        case = _case(gs, g)
        b = gs.get(g.components[0][0]) if g.components else None
        if not case.startswith("L") or b is None or b.mark:
            if x0 < -15 or x1 > g.adv + 15:  # Fira composite symbols placed in a 600 cell
                if autospace(n, g):
                    return apply(g, T[n])
            return g
        # letters: marks sticking out of the base body get the base's sidebearing
        bq = sp.up(b.path)
        band = (0.0, sp.xh + 20) if case == "Ll" else (0.0, sp.cap)
        L, R = profile(q, *band)
        bL, bR = profile(bq, *band)
        xs, bxs = [x for x in L if x is not None], [x for x in bL if x is not None]
        if not xs or not bxs:
            return g
        lx, rx = min(xs), max(x for x in R if x is not None)
        blx, brx = min(bxs), max(x for x in bR if x is not None)
        dl = blx - lx if lx < blx - 20 else 0.0
        dr = rx - brx if rx > brx + 20 else 0.0
        if not dl and not dr:
            return g
        return g.with_(path=sp.down(translate(q, dl)) if dl else g.path, adv=g.adv + dl + dr)

    done = set()
    for n in gs:
        if parts_of(n) is None:
            regular(n)

    for n, g in gs.items():  # homoglyphs: exactly the Latin glyph
        if len(g.unicodes) == 1 and chr(g.unicodes[0]) in HOMOGLYPHS:
            lat = cm.get(ord(HOMOGLYPHS[chr(g.unicodes[0])]))
            if lat:
                out[n] = g.with_(path=out[lat].path, adv=out[lat].adv)

    def adv_of(c):
        return out[c].adv if c in out and parts_of(c) is None else CELL

    def cells(parts):
        advs = [adv_of(c) for c in parts]
        k = len(parts)
        return advs, [CELL * (j - k + 1) for j in range(k + 1)], [sum(advs[:j]) - sum(advs[:-1]) for j in range(k + 1)]

    def calt_glyph(n):
        if n in done:
            return out[n]
        done.add(n)
        g = gs[n]
        advs, old, new = cells(parts_of(n))
        if ".spacer" in n:
            out[n] = g.with_(path=Path(), adv=advs[-1])
        elif g.origin == "built" and ".liga" in n and g.components and all(c in gs for c, _, _ in g.components):
            out[n] = g.with_(path=rebuild(g, old, new), adv=advs[-1])
        else:
            pl = None if ".seq" in n else plain_spans(parts_of(n), new)
            out[n] = g.with_(path=sp.down(map_cells(sp.up(g.path), old, new, sp.stem, pl)), adv=advs[-1])
        return out[n]

    def plain_spans(parts, new):
        """Ink span of each plain character in the new cells (cell box if it has no ink)."""
        spans = []
        for c, a in zip(parts, new):
            g = out.get(c)
            if g is None or is_empty(g.path) or parts_of(c) is not None:
                spans.append((a, a + adv_of(c)))
            else:
                x0, _, x1, _ = bounds(sp.up(g.path))
                spans.append((a + x0, a + x1))
        return spans

    def rebuild(g, old, new):
        """Recomposed ligature (Neue components at Fira cell offsets): each final component is
        centred on its plain character (liga components: aligned to their cell), keeping PULL of
        Fira's offset."""
        acc = Path()
        pen = acc.getPen()
        mids = [(a + b) / 2 for a, b in plain_spans(parts_of(g.name), new)]
        for c, dx, dy in g.components:
            cg = calt_glyph(c) if parts_of(c) else out[c]
            j = min(range(len(old) - 1), key=lambda j: (abs(old[j] - dx), j))
            pull = (dx - old[j]) * (new[j + 1] - new[j]) / CELL * PULL
            cq = sp.up(cg.path)
            if parts_of(c) or is_empty(cq):
                ox = new[j] + pull
            else:
                x0, _, x1, _ = bounds(cq)
                ox = mids[j] + pull - (x0 + x1) / 2
            sp.down(translate(cq, ox, dy)).draw(pen)
        return clean(acc)

    done = set()
    for n in gs:
        if parts_of(n) is not None:
            calt_glyph(n)
    return out


def add_homoglyph_kerning(gs):
    """Extend kern groups/pairs to homoglyphs (Cyrillic А kerns as A). Run after features_for."""
    cm = gs.by_unicode()
    twins = {}
    for h, lat in HOMOGLYPHS.items():
        if ord(h) in cm and ord(lat) in cm:
            twins.setdefault(cm[ord(lat)], []).append(cm[ord(h)])
    out = GlyphSet(gs).copy_meta(gs)
    grouped = set()
    for k, members in out.groups.items():
        add = [t for m in members for t in twins.get(m, [])]
        if add:
            out.groups[k] = list(members) + add
            grouped |= {(k.split(".")[1], t) for t in add}  # (kern1|kern2, glyph)
    for (l, r), v in list(gs.kerning.items()):
        ls = [l] + ([] if l.startswith("@") else [t for t in twins.get(l, []) if ("kern1", t) not in grouped])
        rs = [r] + ([] if r.startswith("@") else [t for t in twins.get(r, []) if ("kern2", t) not in grouped])
        for a in ls:
            for b in rs:
                out.kerning.setdefault((a, b), v)
    return out


# ---------- self-check + proofs: uv run python -m pipeline.proportional ----------

SAMPLE = "Hamburgefonstiv Ψυχή Ωμέγα λόγος Широкая электрификация южных губерний"
CODE = ["->", "=>", "!=", "===", "<=>", "www", "/*", "::", "||", ">>=", "<!--", "|>"]


def squeeze_report(before, after):
    """[(glyph, char, adv before, adv after, body width / target)] for WIDE letters, and the
    cell-filling Fira letters (body ink >= 85% of the 600 cell) with their new widths."""
    sp = Spacing(after)
    rows = []
    for n, g in before.items():
        if g.origin != "fira" or not g.unicodes or not ud.category(chr(g.unicodes[0])).startswith("L"):
            continue
        case = _case(before, g)
        _, _, lx, rx = sp.measure(sp.up(g.path), case)
        k = _wide_k(g)
        if lx is None or (k is None and rx - lx < 0.85 * CELL):
            continue
        _, _, nlx, nrx = sp.measure(sp.up(after[n].path), case)
        ratio = None
        if k:
            ref = after["n" if case == "Ll" else "H"]
            _, _, a, b = sp.measure(sp.up(ref.path), "Ll" if case == "Ll" else "Lu")
            ratio = (nrx - nlx) / (k * (b - a))
        rows.append((n, chr(g.unicodes[0]), round(g.adv), round(after[n].adv), ratio))
    return rows


def hb_font(gs):
    """Shaping-only TTF (empty outlines) with gs's advances and GSUB."""
    from io import BytesIO

    import uharfbuzz as hb
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    fb = FontBuilder(C.UPM, isTTF=True)
    fb.setupGlyphOrder(gs.order)
    fb.setupCharacterMap({u: n for n in gs.order for u in gs[n].unicodes})
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({n: empty for n in gs.order})
    fb.setupHorizontalMetrics({n: (round(gs[n].adv), 0) for n in gs.order})
    fb.setupHorizontalHeader()
    fb.setupMaxp()
    addOpenTypeFeaturesFromString(fb.font, gs.fea)
    bio = BytesIO()
    fb.font.save(bio)
    return hb.Font(hb.Face(hb.Blob(bio.getvalue()))), fb.font.getGlyphOrder()


def shaped(hbf, order, text, ligs=True, glyph_bounds=None):
    """[(glyph name, x)] after shaping; ligs=False turns calt/liga off."""
    import uharfbuzz as hb
    b = hb.Buffer()
    b.add_str(text)
    b.guess_segment_properties()
    hb.shape(hbf, b, {} if ligs else {"calt": False, "liga": False})
    out, x = [], 0
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        out.append((order[i.codepoint], x + p.x_offset))
        x += p.x_advance
    return out


def run_bbox(bounds_of, run):
    xs = [(x + b[0], x + b[2]) for n, x in run if (b := bounds_of(n)) and b[2] > b[0]]
    return min(a for a, _ in xs), max(b for _, b in xs)


def _main():
    import html

    from . import family, proof
    log = []
    for w in C.WEIGHTS:
        base = family._base(w, False, False)
        gs = family.build("Sans", w, False)
        rep = squeeze_report(base, gs)
        log.append(f"== {w}: squeezed/cell-filling Fira letters (glyph char adv before->after, width/target)")
        log += [f"  {n} {c} {a}->{b}" + (f" {r:.2f}" if r else "") for n, c, a, b, r in rep]
        names = [n for n, *_ in rep]
        proof.write_proof(f"s4/{w}.html", f"S4 Sans {w}: proportional vs mono base",
                          [("Comic Clank (proportional)", gs, names), ("base (600 cells)", base, names)], sample=SAMPLE)
        hbf, order = hb_font(gs)
        secs = []
        log.append(f"== {w}: ligature run bbox vs plain (x0 shift, width ratio)")
        for t in CODE + [" ".join(CODE)]:
            lig, plain = shaped(hbf, order, t), shaped(hbf, order, t, ligs=False)
            (a0, a1), (b0, b1) = run_bbox(lambda n: gs[n].bounds, lig), run_bbox(lambda n: gs[n].bounds, plain)
            log.append(f"  {t!r}: {[n for n, _ in lig]} dx0 {a0 - b0:+.0f} ratio {(a1 - a0) / (b1 - b0):.3f}")
            secs.append(f"<h2>{html.escape(t)}</h2>" + _run_svg(gs, lig) + _run_svg(gs, plain))
        out = proof.PROOFS / f"s4/ligatures-{w}.html"
        out.write_text(f"<!doctype html><meta charset=utf-8><title>S4 ligatures {w}</title>"
                       f"<style>body{{background:#fff;color:#111;font:13px system-ui}}svg{{height:60px;display:block}}</style>"
                       f"<h1>S4 ligatures {w}: shaped (top) vs plain (bottom)</h1>{''.join(secs)}")
    (proof.PROOFS / "s4/selfcheck.txt").write_text("\n".join(log) + "\n")
    print("\n".join(log))


def _run_svg(gs, run):
    from .proof import BOTTOM, TOP, _d
    parts = [f'<path transform="translate({x:.0f},0) scale(1,-1)" d="{_d(gs[n].path)}"/>'
             for n, x in run if not is_empty(gs[n].path)]
    x0 = min([x + gs[n].bounds[0] for n, x in run] + [0])
    x1 = max(x + max(gs[n].adv, gs[n].bounds[2]) for n, x in run)
    return f'<svg viewBox="{x0 - 20:.0f} {-TOP} {x1 - x0 + 40:.0f} {TOP + BOTTOM}">{"".join(parts)}</svg>'


if __name__ == "__main__":
    _main()
