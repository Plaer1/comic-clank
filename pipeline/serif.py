"""S8 serif: rounded slabs on true stem ends. OWNER: S8 worker.

Contract:
  serifize(gs, weight, italic) -> GlyphSet   (new set; input untouched)

Letters only (Lu/Ll/Lt in Latin, Greek caps, Cyrillic, plus their unencoded alternates).
Digits, punctuation, symbols and ligature art stay sans. Italics are unslanted, slabbed,
and reslanted. Each letter's sidebearings grow by max(0.35 stem, what the slabs need);
calt glyphs that stand for a widened letter (spacers, .liga, .salt) follow its advance.
"""
import unicodedata

from . import config as C, features
from .geom import Path, bounds, intersect, is_empty, rect, shear, translate, union

SCRIPTS = ("LATIN", "GREEK", "CYRILLIC")
SKIP_SFX = {"spacer", "sups", "subs", "sinf", "numr", "dnom", "ordn", "multiply"}  # x.multiply is a math sign


# Cyrillic lowercase is small-cap-like (symmetric slabs), except the Latin look-alikes, which
# take Latin's left-only top flags (р like p, і ї ј like i j).
CYR_LATINATE = set("ріїј")


def _letter_char(u):
    """Slab-taking letter? Greek lowercase is cursive-derived: slab Greeks keep it serifless."""
    c = chr(u)
    name = unicodedata.name(c, "")
    return (unicodedata.category(c) in ("Lu", "Ll", "Lt") and name.startswith(SCRIPTS)
            and not name.startswith("GREEK SMALL"))


def _flagged(u):
    """Lowercase whose vertical tops get a left-only flag instead of a symmetric slab."""
    c = chr(u)
    name = unicodedata.name(c, "")
    return unicodedata.category(c) == "Ll" and "SMALL CAPITAL" not in name and (
        name.startswith("LATIN") or c in CYR_LATINATE)


def letters(gs):
    """{name: left-only top flags?} for glyphs that get slabs."""
    out = {}
    for n, g in gs.items():
        if g.mark or is_empty(g.path):
            continue
        if g.unicodes:
            u = g.unicodes[0]
        else:  # alternate: base name before the first dot must be an encoded letter
            parts = n.split(".")
            base = gs.get(parts[0])
            if len(parts) < 2 or SKIP_SFX & set(parts[1:]) or base is None or not base.unicodes:
                continue
            u = base.unicodes[0]
        if _letter_char(u):
            out[n] = _flagged(u)
    return out


def _runs(p, y0, y1, x0=-1000, x1=3000):
    return sorted((c.bounds[0], c.bounds[2]) for c in intersect(p, rect(x0, y0, x1, y1)).contours)


def _ink(p, x0, y0, x1, y1):
    return not is_empty(intersect(p, rect(x0, y0, x1, y1)))


def _column(p, cx, y0, y1):
    """Ink unbroken in a thin column from y0 to y1."""
    lo, hi = min(y0, y1), max(y0, y1)
    return any(c.bounds[1] <= lo + 3 and c.bounds[3] >= hi - 3
               for c in intersect(p, rect(cx - 4, lo, cx + 4, hi)).contours)


class Slabber:
    def __init__(self, gs, weight):
        S = self.S = C.stem(weight)
        self.h, self.ext, self.r = 0.72 * S, 0.6 * S, 0.45 * 0.72 * S
        top = lambda n, d: bounds(gs[n].path)[3] if n in gs else d
        bot = lambda n, d: bounds(gs[n].path)[1] if n in gs else d
        # (level, is_top). Measured on the set itself so every weight/italic gets its own.
        tops = sorted([top("x", C.XH + (C.DYS_XH - C.XH) * C.SANS_DYNAMICS), top("H", C.CAP), top("l", 700)])
        self.levels = [(bot("H", 0), False), (bot("p", -200), False)] + [(t, True) for t in tops]

    def ends(self, p, flagged):
        """Slabs (x0, y0, x1, y1, diagonal?) for every true stem end in p (upright space)."""
        S, out = self.S, []
        _, ymin, _, ymax = bounds(p)
        for L, is_top in self.levels:
            sgn = -1 if is_top else 1          # direction from the end into the stem
            yp = L + sgn * (0.5 * S + 5)       # inside the round stem cap
            if not ymin < yp < ymax:
                continue
            past = L - sgn * 0.3 * S           # tolerance for stems a little taller/lower than L
            for x0, x1 in _runs(p, yp - 2, yp + 2):
                w = x1 - x0
                if w < 0.6 * S:
                    continue
                if w <= 1.7 * S:
                    s = self._stem(p, x0, x1, yp, past, sgn)
                    if s:
                        left_only = is_top and flagged and s == "vertical"
                        out.append(self._slab(p, x0, x1, yp, past, sgn, right=not left_only) + (s == "diagonal",))
                    continue
                # Bar (B D E F L P R T Π Г...): a vertical stem flush with the bar's outer edge.
                yd = yp + sgn * 1.9 * S
                for a, b in _runs(p, yd - 2, yd + 2, x0 - 0.5 * S, x1 + 0.5 * S):
                    if not (0.6 * S <= b - a <= 1.7 * S) or not _column(p, (a + b) / 2, yp, yd + sgn * 0.5 * S) \
                            or _ink(p, a + 4, min(past, past - sgn * 6), b - 4, max(past, past - sgn * 6)):
                        continue
                    if abs(a - x0) < 0.3 * S and not _ink(p, x0 - S, yp - 2, x0 - 2, yp + 2):
                        out.append(self._slab(p, x0, x0 + (b - a), yp, past, sgn, right=False) + (False,))
                    if abs(b - x1) < 0.3 * S and not _ink(p, x1 + 2, yp - 2, x1 + S, yp + 2):
                        out.append(self._slab(p, x1 - (b - a), x1, yp, past, sgn, left=False) + (False,))
        # Close levels (cap 680 vs ascender 700) find the same end twice: keep one.
        uniq = []
        for r in out:
            if not any(abs(r[1] - u[1]) < 3 and r[0] < u[2] and u[0] < r[2] for u in uniq):
                uniq.append(r)
        return uniq

    def _stem(self, p, x0, x1, yp, past, sgn):
        """'vertical' | 'diagonal' | None for the run [x0, x1] at yp."""
        S = self.S
        lo, hi = sorted((past, past - sgn * 6))
        if _ink(p, x0 + 4, lo, x1 - 4, hi):          # ink continues past the level: not an end
            return None
        cur = (x0, x1)
        for k in range(1, 6):  # follow the stroke 2.5 stems inward
            y = yp + sgn * k * 0.5 * S
            near = [r for r in _runs(p, y - 2, y + 2, cur[0] - 0.3 * S, cur[1] + 0.3 * S)
                    if r[0] < cur[1] + 0.25 * S and r[1] > cur[0] - 0.25 * S]
            if not near:                              # gap: i/j dots, accents, short spurs
                return None
            cx = (x0 + x1) / 2
            if len(near) > 1 and not any(a <= cx <= b for a, b in near):  # vertex (V, A apex): arms part
                return None
            cur = min(near, key=lambda r: abs(r[0] + r[1] - 2 * cx))
            if k == 3:
                mid = cur
        return "vertical" if abs((mid[0] + mid[1]) - (x0 + x1)) / 2 < 0.15 * S else "diagonal"

    def _slab(self, p, x0, x1, yp, past, sgn, left=True, right=True):
        """Slab on the run [x0, x1], overhanging on the chosen sides, flush with the stem end."""
        lo, hi = sorted((yp, past))
        e = bounds(intersect(p, rect(x0 - 2, lo, x1 + 2, hi)))
        end = e[3] if sgn < 0 else e[1]
        y0, y1 = (end - self.h, end) if sgn < 0 else (end, end + self.h)
        return (x0 - self.ext * left, y0, x1 + self.ext * right, y1)

    def apply(self, p, flagged):
        """-> (slabbed path, diagonal slabs only, slab count)."""
        slabs = self.ends(p, flagged)
        diag = Path()
        for x0, y0, x1, y1, d in slabs:
            r = rect(x0, y0, x1, y1, self.r)
            p = union(p, r)
            if d:
                diag = union(diag, r)
        return p, diag, len(slabs)


def serifize(gs, weight, italic, report=None):
    """report: optional dict, filled with {glyph: slab count} for letters."""
    sl = Slabber(_upright(gs, italic) if italic else gs, weight)
    sb = 0.35 * sl.S
    out = gs.mapped(lambda g: g)
    grow = {}  # name -> (left, right) advance growth
    for n, lc in letters(gs).items():
        g = gs[n]
        p = shear(g.path, -C.ITALIC_ANGLE) if italic else g.path
        q, diag, k = sl.apply(p, lc)
        if report is not None:
            report[n] = k
        if italic:
            q, diag = shear(q, C.ITALIC_ANGLE), shear(diag, C.ITALIC_ANGLE)
        ox0, _, ox1, _ = bounds(g.path)
        nx0, _, nx1, _ = bounds(q)
        # Stem slabs may eat at most half the old sidebearing. Diagonal feet (A K R x v...) eat
        # none at their own height, since a neighbour's diagonal can sit right there. Never < sb.
        dl = max(sb, (ox0 - nx0) - max(ox0, 0) / 2)
        dr = max(sb, (nx1 - ox1) - max(g.adv - ox1, 0) / 2)
        for c in diag.contours:
            _, y0, _, y1 = c.bounds
            band = rect(-3000, y0, 6000, y1)
            o, nb = bounds(intersect(g.path, band)), bounds(intersect(q, band))
            dl, dr = max(dl, o[0] - nb[0]), max(dr, nb[2] - o[2])
        grow[n] = (dl, dr)
        out[n] = g.with_(path=q)
    # S6 contract: calt glyphs keep their advance relative to the source char, so they grow
    # exactly as it does. Ligature art shifts to stay centred on the grown cluster.
    for n, src in features.calt_sources().items():
        if src not in grow or n not in gs:
            continue
        dl, dr = grow[src]
        parts = n.split(".")[0].split("_") if ".liga" in n else [src]
        prev = sum(sum(grow.get(c, (0, 0))) for c in parts[:-1])
        grow[n] = (((dl + dr) - prev) / 2, (dl + dr + prev) / 2)
    for n, (dl, dr) in grow.items():
        g = out[n]
        out[n] = g.with_(path=translate(g.path, dl), adv=gs[n].adv + dl + dr)
    return out


def _upright(gs, italic):
    """Only the reference glyphs, unslanted, for measuring levels."""
    from .glyphs import GlyphSet
    return GlyphSet({n: gs[n].with_(path=shear(gs[n].path, -C.ITALIC_ANGLE)) for n in ("H", "p", "x", "l") if n in gs})
