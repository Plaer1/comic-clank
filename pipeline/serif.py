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
from .geom import Path, bounds, difference, embolden, intersect, is_empty, rect, shear, translate, union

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


def _filled(c):
    q = Path()
    q.addPath(c)
    return q


def _runs(p, y0, y1, x0=-1000, x1=3000):
    return sorted((c.bounds[0], c.bounds[2]) for c in intersect(p, rect(x0, y0, x1, y1)).contours)


def _ink(p, x0, y0, x1, y1):
    return not is_empty(intersect(p, rect(x0, y0, x1, y1)))


def _column(p, cx, y0, y1):
    """Ink unbroken in a thin column from y0 to y1."""
    lo, hi = min(y0, y1), max(y0, y1)
    return any(c.bounds[1] <= lo + 3 and c.bounds[3] >= hi - 3
               for c in intersect(p, rect(cx - 4, lo, cx + 4, hi)).contours)


def _widths(gs):
    """(mid, widest end) stem width of `l`, measured: the new base cones the foot and flares
    the top, the flat Slab base does neither."""
    if "l" not in gs:
        return 1.0, 1.0
    p = gs["l"].path
    _, y0, _, y1 = bounds(p)
    w = lambda t: max((b - a for a, b in _runs(p, y0 + t * (y1 - y0) - 2, y0 + t * (y1 - y0) + 2)), default=1.0)
    return w(0.5), max(w(0.06), w(0.94), w(0.5))


def _end(p, x0, x1, yp, past, sgn):
    """Where the stroke through (x0..x1, yp) ends, or None if it runs on past `past`.
    Follows connected ink only: an i/j dot or accent hovering within the tolerance is not it."""
    lo, hi = sorted((yp, past - sgn * 6))
    for c in intersect(p, rect(x0 + 4, lo, x1 - 4, hi)).contours:
        _, c0, _, c1 = c.bounds
        if c0 <= yp + 3 and c1 >= yp - 3:
            end = c1 if sgn < 0 else c0
            return None if (end - past) * -sgn >= 0 else end
    return None


class Slabber:
    def __init__(self, gs, weight, gap=None):
        """gap: white kept between a slab and the next stem's slab or other ink of the glyph
        (default 0.3 stem; none on the flat base); the overhang is shortened, down to none.
        The Slab families pass what their later embolden needs to leave them apart."""
        mid, end = _widths(gs)
        self.flat = end < 1.1 * mid            # Slab families: monoline base, slabs as approved
        S = self.S = C.stem(weight, flat=self.flat)
        self.E = S * max(1.0, end / mid)       # stem width at a coned/flared end
        self.h, self.ext, self.r = 0.72 * S, 0.6 * S, 0.45 * 0.72 * S
        # A slab always clears the widened end by `lip`; diagonals lose the cone from their overhang.
        self.lip = 0.3 * S
        self.gap = gap if gap is not None else None if self.flat else 0.3 * S
        self.dext = max(self.lip, self.ext - (self.E - S) / 2)
        top = lambda n, d: bounds(gs[n].path)[3] if n in gs else d
        bot = lambda n, d: bounds(gs[n].path)[1] if n in gs else d
        # (level, is_top). Measured on the set itself so every weight/italic gets its own.
        tops = sorted([top("x", C.xh()), top("H", C.CAP), top("l", 700)])
        self.levels = [(bot("H", 0), False), (bot("p", -200), False)] + [(t, True) for t in tops]

    def ends(self, p, flagged):
        """Slabs (x0, y0, x1, y1, diagonal?) for every true stem end in p (upright space)."""
        S, E, out = self.S, self.E, []
        _, ymin, _, ymax = bounds(p)
        for L, is_top in self.levels:
            sgn = -1 if is_top else 1          # direction from the end into the stem
            yp = L + sgn * (0.5 * S + 5)       # inside the round stem cap
            if not ymin < yp < ymax:
                continue
            past = L - sgn * 0.3 * S           # tolerance for stems a little taller/lower than L
            if not self.flat and L == self.levels[0][0]:
                past = L - 0.15 * S            # baseline: Q's tail dips below it and is no foot
            elif not self.flat and is_top:
                # units: t's top sits ~18 off the cap and ascender lines; k's arm ends ~20 over the x line
                past = L + (24 if L == self.levels[2][0] else 14)
            for x0, x1 in _runs(p, yp - 2, yp + 2):
                w = x1 - x0
                if w < 0.6 * S:
                    continue
                if w <= 1.7 * E:
                    s, mid = self._stem(p, x0, x1, yp, past, sgn, L)
                    left_only = is_top and flagged and s == "vertical"
                    if s == "vertical" and not self.flat and w > 1.25 * E:
                        # Wide because a bowl joins (a d u): fine if the stem still ends as its
                        # own foot. A hook's turn (J) has no separate end.
                        ye = L + sgn * 0.15 * S
                        if not any(0.5 * S < b - a <= 1.25 * E for a, b in _runs(p, ye - 2, ye + 2, x0 - 5, x1 + 5)):
                            continue
                    if s:
                        out.append(self._slab(p, x0, x1, yp, past, sgn, right=not left_only,
                                              mid=mid if s == "vertical" and not self.flat else None)
                                   + (s == "diagonal", x0, x1))
                    continue
                # Bar (B D E F L P R T Π Г...): a vertical stem flush with the bar's outer edge.
                ye = yp - sgn * 0.35 * S
                tip = [] if self.flat else _runs(p, ye - 2, ye + 2, x0, x1)
                # Look for the stem behind the bar. Bold's middle bar (E B) can sit at the usual depth.
                for yd in [yp + sgn * k * S for k in ((1.9,) if self.flat else (1.9, 1.4, 2.5))]:
                    deep = [(a, b) for a, b in _runs(p, yd - 2, yd + 2, x0 - 0.5 * S, x1 + 0.5 * S)
                            if 0.6 * S <= b - a <= 1.7 * E]
                    if deep:
                        break
                for a, b in deep:
                    if not (0.6 * S <= b - a <= 1.7 * E) or not _column(p, (a + b) / 2, yp, yd + sgn * 0.5 * S) \
                            or (_ink(p, a + 4, min(past, past - sgn * 6), b - 4, max(past, past - sgn * 6))
                                if self.flat else _end(p, a, b, yp, past, sgn) is None):
                        continue
                    # The end must still be there under the stem: a bowl top (a q g) curves away.
                    # (S J u bottoms too: a round turn has receded from the stem's outer edge there.)
                    lo_ok = self.flat or any(c <= a + 0.2 * S and d > a + 0.5 * S for c, d in tip)
                    hi_ok = self.flat or (any(d >= b - 0.2 * S and c < b - 0.5 * S for c, d in tip)
                                          and not (is_top and flagged))  # lowercase tops: left flags only
                    tol = 0.3 * S if self.flat else 0.1 * S
                    # how far a cone or flare may carry the bar's edge past the stem's
                    tl = 0.3 * S if self.flat else 0.2 * S + (E - S) * (1 if is_top else 0.5)
                    tr = 0.3 * S if self.flat else 0.2 * S + (E - S) * 0.5
                    if lo_ok and -tol < a - x0 < tl and not _ink(p, x0 - S, yp - 2, x0 - 2, yp + 2):
                        out.append(self._slab(p, x0, x0 + (b - a), yp, past, sgn, right=False, mid=None if self.flat else (a, b)) + (False, x0, x0 + (b - a)))
                    if hi_ok and -tol < x1 - b < tr and not _ink(p, x1 + 2, yp - 2, x1 + S, yp + 2):
                        out.append(self._slab(p, x1 - (b - a), x1, yp, past, sgn, left=False, mid=None if self.flat else (a, b)) + (False, x1 - (b - a), x1))
        # Close levels (cap 680 vs ascender 700) find the same end twice: keep one.
        uniq = []
        for r in out:
            if self.flat:
                dup = any(abs(r[1] - u[1]) < 3 and r[0] < u[2] and u[0] < r[2] for u in uniq)
            else:  # same stem (its run), not merely a wide neighbour (Bold Ш m)
                dup = any(abs(r[1] - u[1]) < 3 and min(r[6], u[6]) - max(r[5], u[5]) > 0.5 * S for u in uniq)
            if not dup:
                uniq.append(list(r))
        if self.gap is not None:  # neighbouring stems of one glyph: shorten the inner overhangs to leave a gap
            uniq.sort(key=lambda r: r[5])
            for i, a in enumerate(uniq):
                for b in uniq[i + 1:]:
                    if abs(a[1] - b[1]) < self.h and a[2] > b[0] - self.gap and a[6] <= b[5]:
                        m = (a[6] + b[5]) / 2
                        a[2] = min(a[2], max(a[6], m - self.gap / 2))
                        b[0] = max(b[0], min(b[5], m + self.gap / 2))
            for r in uniq:  # and short of any other ink at the slab's height (w's apex, a diagonal, a bowl)
                cx = (r[5] + r[6]) / 2
                for a, b in _runs(p, r[1] + 2, r[3] - 2):
                    if a <= cx <= b:
                        continue  # the stem itself, and whatever joins it there
                    if a + b > 2 * cx:
                        r[2] = min(r[2], max(r[6], a - self.gap))
                    else:
                        r[0] = max(r[0], min(r[5], b + self.gap))
        return [tuple(r[:5]) for r in uniq]

    def _stem(self, p, x0, x1, yp, past, sgn, L):
        """('vertical' | 'diagonal' | None, the stem's narrowest run inward) for the run [x0, x1] at yp."""
        S = self.S
        lo, hi = sorted((past, past - sgn * 6))
        none = (None, None)
        if self.flat:
            if _ink(p, x0 + 4, lo, x1 - 4, hi):      # ink continues past the level: not an end
                return none
        else:
            end = _end(p, x0, x1, yp, past, sgn)
            # Past the level, or short of it: t's top sits between cap and ascender and gets no flag.
            # Bottoms get more room (q j eng end ~15 above p), but the ticks of Cyrillic De, Tse,
            # Shcha stop ~50 short of the descender line and are no feet.
            if end is None or (L - end) * -sgn > (12 if sgn < 0 else 40):  # units, not stems: Fira's heights sit ~7 off Neue's
                return none
            # A hook (f's top, in Bold) keeps going sideways at the tip. (At the x line this is asked
            # of verticals only, below: the tip of k's arm sits to the side of where it was half a stem back.)
            yt = L + sgn * 0.15 * S
            hook = any(a < x1 and b > x0 and (a < x0 - 0.25 * S or b > x1 + 0.1 * S) for a, b in _runs(p, yt - 2, yt + 2))
            if hook and L != self.levels[2][0]:
                return none
        if not self.flat:  # rows half a stem apart can step over the slit under a Bold i/j dot
            far = yp + sgn * 2.5 * S
            lo, hi = sorted((yp, far))
            if not any(c.bounds[0] < x1 and c.bounds[2] > x0 and c.bounds[1] <= lo + 3 and c.bounds[3] >= hi - 3
                       for c in intersect(p, rect(x0 - 3 * S, lo, x1 + 3 * S, hi)).contours):
                return none
        cur = thin = (x0, x1)
        whole = [cur, cur]
        for k in range(1, 6):  # follow the stroke 2.5 stems inward
            y = yp + sgn * k * 0.5 * S
            near = [r for r in _runs(p, y - 2, y + 2, cur[0] - 0.3 * S, cur[1] + 0.3 * S)
                    if r[0] < cur[1] + 0.25 * S and r[1] > cur[0] - 0.25 * S]
            if not near:                              # gap: i/j dots, accents, short spurs
                return none
            cx = (x0 + x1) / 2
            if len(near) > 1 and not any(a <= cx <= b for a, b in near):  # vertex (V, A apex): arms part
                return none
            if not self.flat and sum(min(b, x1) - max(a, x0) > 0.3 * S for a, b in near) > 1:
                return none                           # a lean-in apex: both arms sit under the end
            prev, cur = cur, min(near, key=lambda r: abs(r[0] + r[1] - 2 * cx))
            # the whole run there (the search window clips it), and how far each of its edges
            # is from where the stroke's own lean would put it
            whole.append(next((r for r in _runs(p, y - 2, y + 2) if r[0] <= cur[1] and r[1] >= cur[0]), cur))
            off = [abs(whole[-1][i] - (2 * whole[-2][i] - whole[-3][i])) for i in (0, 1)]
            if not self.flat and k >= 3 and L != self.levels[1][0] and whole[-1][1] - whole[-1][0] > 1.4 * self.E \
                    and min(off) < 0.35 * S < 0.5 * S < max(off) and min(abs(prev[0] - x0), abs(prev[1] - x1)) >= 0.1 * S \
                    and not self._lying(whole[-2], (x0, x1), k - 1):
                # A diagonal has run into another stroke from the side (Bold k's leg and arm meet
                # the stem a stem and a half in): it was whole up to the join, which is as far as
                # it goes. (Not sooner: the tip of O-slash's bar is out of the bowl by less. Not at
                # the descender line: a cedilla runs up into its letter. Not a lying stroke: the
                # flag of Cyrillic be. Those are followed on as before.)
                return "diagonal", thin
            if k == 3:
                mid = cur
            if k == 2:
                near2 = cur
            if k == 4:
                far4 = cur
            if k >= 2 and cur[1] - cur[0] < thin[1] - thin[0]:
                thin = cur                            # the stem proper, clear of cone, flare and joins
        if self.flat:
            vertical = abs((mid[0] + mid[1]) - (x0 + x1)) / 2 < 0.15 * S
        else:  # past the flare (steps 2 to 4) a vertical stem keeps an edge still; a diagonal moves both
            vertical = min(abs(far4[0] - near2[0]), abs(far4[1] - near2[1])) < 0.1 * S
            if hook and (vertical or self._lying(far4, near2, 2)):
                return none
            if vertical and sgn < 0 and end > L + 14:
                return none                           # only a diagonal may end that far over the x line
        return ("vertical" if vertical else "diagonal"), thin

    def _lying(self, a, b, steps):
        """Runs a and b, `steps` half-stems apart, belong to a stroke flatter than ~40 degrees
        (the flag of Cyrillic be): its tip going sideways is a hook, not a diagonal's lean."""
        return abs((a[0] + a[1]) - (b[0] + b[1])) / 2 > 0.65 * self.S * steps

    def _slab(self, p, x0, x1, yp, past, sgn, left=True, right=True, mid=None):
        """Slab on the run [x0, x1], overhanging on the chosen sides, flush with the stem end.
        mid: the stem's run away from the end. The overhang is measured from it, so the slab
        sits on the stem axis and the cone/flare reads as its bracket."""
        lo, hi = sorted((yp, past))
        e = bounds(intersect(p, rect(x0 - 2, lo, x1 + 2, hi)))
        end = e[3] if sgn < 0 else e[1]
        if not self.flat:
            end = _end(p, x0 - 6, x1 + 6, yp, past, sgn) or end
        y0, y1 = (end - self.h, end) if sgn < 0 else (end, end + self.h)
        if mid is None:
            return (x0 - self.dext * left, y0, x1 + self.dext * right, y1)
        a = min(x0 - self.lip, mid[0] - self.ext) if left else x0
        b = max(x1 + self.lip, mid[1] + self.ext) if right else x1
        return (a, y0, b, y1)

    def apply(self, p, flagged):
        """-> (slabbed path, [(slab path, diagonal?)])."""
        slabs = []
        ps = [(c, c.bounds) for c in p.contours] if len(list(p.contours)) > 1 else []
        for x0, y0, x1, y1, d in self.ends(p, flagged):
            r = rect(x0, y0, x1, y1, self.r)
            # Stay clear of the glyph's other pieces (the iota under a Bold Omega's feet): the slab
            # belongs to the piece it covers most of.
            g = self.lip
            close = [c for c, b in ps if b[0] < x1 + g and b[2] > x0 - g and b[1] < y1 + g and b[3] > y0 - g]
            if len(close) > 1:
                host = max(close, key=lambda c: abs(intersect(_filled(c), r).area))
                for c in close:
                    if c is not host and c.clockwise == host.clockwise:  # an outer contour, not a counter
                        r = difference(r, embolden(_filled(c), g))
            p = union(p, r)
            slabs.append((r, d))
        return p, slabs


def serifize(gs, weight, italic, report=None, gap=None):
    """report: optional dict, filled with {glyph: slab count} for letters. gap: see Slabber."""
    sl = Slabber(_upright(gs, italic) if italic else gs, weight, gap)
    sb = 0.35 * sl.S
    out = gs.mapped(lambda g: g)
    grow = {}  # name -> (left, right) advance growth
    for n, lc in letters(gs).items():
        g = gs[n]
        p = shear(g.path, -C.ITALIC_ANGLE) if italic else g.path
        q, slabs = sl.apply(p, lc)
        if report is not None:
            report[n] = len(slabs)
        if italic:
            q, slabs = shear(q, C.ITALIC_ANGLE), [(shear(r, C.ITALIC_ANGLE), d) for r, d in slabs]
        ox0, _, ox1, _ = bounds(g.path)
        nx0, _, nx1, _ = bounds(q)
        # Stem slabs may eat at most half the old sidebearing, overall and at their own height
        # (j's flag sits far inside its hook's bounds). Diagonal feet (A K R x v...) eat none at
        # their own height, since a neighbour's diagonal can sit right there. Never < sb.
        dl = max(sb, (ox0 - nx0) - max(ox0, 0) / 2)
        dr = max(sb, (nx1 - ox1) - max(g.adv - ox1, 0) / 2)
        for r, d in slabs:
            if sl.flat and not d:
                continue  # Slab families: spacing as approved
            _, y0, _, y1 = bounds(r)
            band = rect(-3000, y0, 6000, y1)
            o, nb = bounds(intersect(g.path, band)), bounds(intersect(q, band))
            keep = 0 if d else 0.5
            dl = max(dl, (o[0] - nb[0]) - keep * max(o[0], 0))
            dr = max(dr, (nb[2] - o[2]) - keep * max(g.adv - o[2], 0))
        grow[n] = (dl, dr)
        out[n] = g.with_(path=q)
    # S6 contract: calt glyphs keep their advance relative to the source char, so they grow
    # exactly as it does. Where both are slabbed letters (Alpha/Alphatonos, l/l.salt_low),
    # both take the larger growth so neither's slabs leave its advance.
    # Ligature art shifts to stay centred on the grown cluster.
    calt = features.calt_sources()
    own = dict(grow)
    for _ in range(2):  # a source can have several slabbed variants
        for n, src in calt.items():
            if n in own and src in own:
                grow[n] = grow[src] = tuple(max(a, b) for a, b in zip(grow[n], grow[src]))
    for n, src in calt.items():
        if src not in grow or n not in gs or n in own:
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


# ---------- self-check + proofs: nice -n 15 uv run python -m pipeline.serif ----------

WORDS = ["Hamburgefonstiv", "The quick brown fox", "jumps over a lazy dog", "ABCDEFGHIJKLM", "NOPQRSTUVWXYZ",
         "abcdefghijklm", "nopqrstuvwxyz", "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΠΡΣΤΥΦΧΨΩ", "αβγδεζηθικλμνξπρστυφχψω",
         "АБВГДЕЖЗИКЛМНПРТУФЦЧШЩЪЫЬЭЮЯ", "абвгдежзиклмнптуфцчшщъыьэюя", "ÀÉÎÕÜÇÑŁŠŽ àéîõüçñłšž ßðþ"]


def _main():
    """Detection report for all 6 styles + the big specimen (Serif over Sans, words at 130px)."""
    import html
    import time

    from . import family, proportional
    from .proof import PROOFS, line_svg, names_for_text

    az = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    secs = []
    for w, it in C.STYLES:
        base = family._base(w, it, False)
        try:
            base = proportional.proportionalize(base, "Serif")
        except Exception as e:  # S4 is being refit in parallel
            print(f"  proportionalize failed ({type(e).__name__}); using _base spacing")
        t, rep = time.time(), {}
        sr = serifize(base, w, it, report=rep)
        dt = time.time() - t
        none = "".join(chr(base[n].unicodes[0]) for n in sorted(rep) if not rep[n] and base[n].unicodes)

        def hits(gs):
            ns = names_for_text(gs, az)
            return {(a, b) for a in ns for b in ns if bounds(gs[a].path)[2] > gs[a].adv + bounds(gs[b].path)[0]
                    and not is_empty(intersect(gs[a].path, translate(gs[b].path, gs[a].adv)))}

        def over(g):
            b = bounds(g.path)
            return max(-b[0], b[2] - g.adv, 0)

        out = [(n, round(over(sr[n]) - over(base[n]))) for n in rep if over(sr[n]) > over(base[n]) + 5]
        print(f"{C.style_name(w, it)}: {dt:.1f}s letters={len(rep)} slabbed={sum(1 for k in rep.values() if k)} "
              f"none={len(none)} new-collisions={sorted(hits(sr) - hits(base))} ink-past-adv={out}\n  none: {none}")
        if (w, it) in (("Regular", False), ("Bold", False), ("Regular", True)):
            rows = "".join(f"<div class=p>{line_svg(sr, names_for_text(sr, t))}{line_svg(base, names_for_text(base, t))}</div>"
                           for t in WORDS)
            secs.append(f"<section><h2>{html.escape(C.style_name(w, it))}: Serif (top) over Sans</h2>{rows}</section>")
    path = PROOFS / "s8" / "specimen.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Comic Clank Serif specimen</title>
<style>
:root{{--bg:#fbf8f2;--ink:#1d1b18;--muted:#6d665c;--line:#e6dfd3}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16151a;--ink:#f1ede6;--muted:#a39d93;--line:#2f2d35}}}}
body{{margin:0;padding:16px;background:var(--bg);color:var(--ink);font:14px system-ui,sans-serif}}
h2{{color:var(--muted);font-size:15px}} .p{{border-bottom:1px solid var(--line);overflow-x:auto}}
svg{{fill:var(--ink);display:block;height:169px;width:auto}} .p svg+svg{{opacity:.55}}
</style></head><body><h1>Comic Clank Serif specimen</h1>{''.join(secs)}</body></html>""")  # 169px box = 130px em
    print(path)


if __name__ == "__main__":
    _main()
