"""S8 serif: rounded slabs on true stem ends. OWNER: S8 worker.

Contract:
  serifize(gs, weight, italic) -> GlyphSet   (new set; input untouched)

Letters only (Lu/Ll/Lt in Latin, Greek caps, Cyrillic, plus their unencoded alternates).
Digits, punctuation, symbols and ligature art stay sans. Italics are unslanted, slabbed,
and reslanted. Each letter's sidebearings grow by max(0.35 stem, what the slabs need);
calt glyphs that stand for a widened letter (spacers, .liga, .salt) follow its advance.
Serif Dyslexic (found by measuring: a wedge stroke): heavier foot slabs, each letter's own heights,
and the Dyslexic cues kept: entry spurs (n m p) and toes (d l t u) serve as serifs, tucked joins stay open.
"""
import json
import unicodedata
from functools import lru_cache

from pathops import PathOpsError

from . import config as C, dyslexic, features, topology
from .geom import Path, bounds, difference, embolden, intersect, is_empty, rect, shear, translate, union

SCRIPTS = ("LATIN", "GREEK", "CYRILLIC")
SKIP_SFX = {"spacer", "sups", "subs", "sinf", "numr", "dnom", "ordn", "multiply"}  # x.multiply is a math sign


# Cyrillic lowercase is small-cap-like (symmetric slabs), except the Latin look-alikes, which
# take Latin's left-only top flags (р like p, і ї ј like i j).
CYR_LATINATE = set("ріїј")

# Serif Dyslexic: the Dyslexic stroke is a wedge (thin top, heavy foot), its letters carry their own
# cues (entry spurs on n m p, toes on d l t u, tucked joins) and end at heights of their own.
DYS_WEDGE = 1.17       # l's stem at 0.45 x-height over 0.85: Sans 1.07, Dyslexic 1.27-1.32
DYS_FOOT = (0.5, 0.29)  # foot slab height and overhang past the foot, x the foot's width
DYS_SHARE = 0.2        # a slab takes at most this share of the white beside it: counters stay open
DYS_DROP, DYS_RISE = 55, 50  # units a letter's top may end under its level (dense ж ш: 53), a foot over it


# Which ends take a slab is found on each weight's outline, and measured so it came out differently from weight to
# weight for one letter in five (Serif SemiBold A without its left foot, Light И with two slabs of four, slabs on
# Light's Greek breathings). scripts/make_serif_ends.py finds them in every weight and slant and writes the ends most
# of them find, for the letters they differ on; every weight then takes those.
ENDS = C.ROOT / "sources" / "derived" / "serif-ends.json"
NEAR_END = (0.14, 0.12)  # ends this close (shares of the letter's width, height) are the same end at two weights


@lru_cache(maxsize=None)
def agreed():
    """{"serif" | "dyslexic": {glyph: [(direction, u, v, left, right, diagonal)]}}, see ENDS and describe."""
    data = json.loads(ENDS.read_text()) if ENDS.exists() else {}
    return {k: {n: [tuple(e) for e in v] for n, v in d.items()} for k, d in data.items()}


def describe(p, r):
    """(direction, u, v, left, right, diagonal) of the slab end r (Slabber.found) of letter p: where it lies in the
    letter's box, which sides overhang. Comparable between weights."""
    x0, y0, x1, y1 = bounds(p)
    end = r[3] if r[7] < 0 else r[1]
    return (r[7], ((r[5] + r[6]) / 2 - x0) / max(x1 - x0, 1), (end - y0) / max(y1 - y0, 1),
            r[0] < r[5] - 1, r[2] > r[6] + 1, bool(r[4]))


def same_end(a, b):
    return a[0] == b[0] and abs(a[1] - b[1]) < NEAR_END[0] and abs(a[2] - b[2]) < NEAR_END[1]


HANGING = {"\u0321", "\u0322", "\u0327", "\u0328"}  # cedilla, ogonek, hooks: they join the foot over them
BARRED = dict(zip("đħłĐÐĦŁ", "dhlDDHL"))  # a plain letter with a bar through it
HUNG = dict(zip("ÇçŞşҘҙ", "CcSsЗз"))  # letters drawn with a cedilla, and the letter it hangs from
COMMA = dict(zip("ĶķĻļŅņŖŗĢģŢţ", "KkLlNnRrGgTt"))  # with a cedilla in Unicode, drawn with a comma: it stands clear


def bare(gs, by, g):
    """Name of the plain letter under an accented or barred one (Á, й, đ, Ἢ: Η), or None: not where the mark joins
    the letter (Ą ç)."""
    if len(g.unicodes) != 1:
        return None
    ch = chr(g.unicodes[0])
    if ch in BARRED or ch in COMMA:
        return by.get(ord({**BARRED, **COMMA}[ch]))
    d = unicodedata.normalize("NFD", ch)
    b = by.get(ord(d[0])) if len(d) > 1 and not set(d[1:]) & HANGING else None
    return b if b and b != g.name else None


def plain_of(gs, by, g):
    """bare, for Slab Serif: also the letter a cedilla hangs from, and ı for i (the dot over a stem hid its end from
    `found`, so i і ì í had no flag and ı î ï had)."""
    ch = chr(g.unicodes[0]) if len(g.unicodes) == 1 else ""
    d = unicodedata.normalize("NFD", ch)
    if ch in HUNG:
        return by.get(ord(HUNG[ch]))
    if d[:1] in ("i", "і") and not set(d[1:]) & HANGING:
        return by.get(0x131)
    return bare(gs, by, g)


def offset(p, base, whole=0.95):
    """(x, y) the plain letter `base` is moved by inside the accented letter p, or None where p does not have it whole
    (whole: the share of it p must cover). y: Comic Neue's ď ľ ť stand 5 units lower than d l t."""
    _, y0, _, y1 = bounds(base)
    shifts, best = {0.0}, None
    for t in (0.2, 0.35, 0.5, 0.65):
        y = y0 + t * (y1 - y0)
        a, b = _runs(base, y - 2, y + 2), _runs(p, y - 2, y + 2)
        if a and b:
            shifts |= {round(b[-1][1] - a[-1][1], 1), round(b[0][0] - a[0][0], 1)}
    dy = bounds(p)[1] - y0
    for s, v in [(s, 0.0) for s in shifts] + [(s, dy) for s in shifts if 1.5 < abs(dy) < 12]:
        try:
            got = abs(intersect(p, translate(base, s, v)).area)
        except PathOpsError:
            continue
        if best is None or got > best[0] + (0.002 * abs(base.area) if v else 0.0):
            best = (got, s, v)
    return best[1:] if best and best[0] >= whole * abs(base.area) else None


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


def _wedge(gs):
    """l's stem at 0.45 over at 0.85 of the x-height: above the cone and the Dyslexic toe, under the flare."""
    if "l" not in gs or "x" not in gs:
        return 1.0
    p, xt = gs["l"].path, bounds(gs["x"].path)[3]
    w = lambda y: max((b - a for a, b in _runs(p, y - 2, y + 2)), default=1.0)
    return w(0.45 * xt) / w(0.85 * xt)


def _dys_widths(gs):
    """(flared top, foot) of the Dyslexic stem, measured on the dotless i (l has a toe)."""
    p = gs["dotlessi"].path
    _, y0, _, y1 = bounds(p)
    w = lambda t: max((b - a for a, b in _runs(p, y0 + t * (y1 - y0) - 2, y0 + t * (y1 - y0) + 2)), default=1.0)
    return max(w(t) for t in (0.85, 0.9, 0.95)), max(w(t) for t in (0.04, 0.08, 0.12))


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
        # Serif Dyslexic: the top slabs as above; the foot slabs heavier, for the heavy foot.
        self.Eb, self.short = self.E, None
        self.dys = not self.flat and "dotlessi" in gs and _wedge(gs) > DYS_WEDGE
        if self.dys:
            self.E, self.Eb = _dys_widths(gs)
            self.dext = max(self.lip, self.ext - (self.E - S) / 2)
            self.hb, self.ob = (k * self.Eb for k in DYS_FOOT)
            # d and t keep their length: d's top is a level of its own (t's, 20-25 under it, gets no flag)
            self.short = top("d", 750)
            self.levels.append((self.short, True))

    def ends(self, p, flagged, ch=None, name=None, given=None):
        """Slabs (x0, y0, x1, y1, diagonal?) for every true stem end in p (upright space).
        ch: the character a Dyslexic letter stands for, or None. name: the glyph, for the ends the weights agree on
        (ENDS). given: the ends, found already (an accented letter takes its plain letter's)."""
        if given is None:
            given = self.agree(p, self.found(p, flagged, ch), name)
        if self.dys:
            given = [self._over_tip(p, r) if r[4] and r[7] < 0 else r for r in given]
        return self.trimmed(p, given)

    def agree(self, p, found, name):
        """The ends of letter `name` the weights agree on: found here or not (ENDS); `found` for other letters."""
        want = agreed().get("flat" if self.flat else "dyslexic" if self.dys else "serif", {}).get(name)
        if want is None:
            return found
        have = [describe(p, r) for r in found]
        pairs = sorted((abs(h[1] - w[1]) + abs(h[2] - w[2]), i, j)
                       for i, h in enumerate(have) for j, w in enumerate(want) if same_end(h, w))
        got = {}
        for _, i, j in pairs:
            if i not in got and j not in got.values():
                got[i] = j
        out = [found[i] for i in sorted(got)]
        for j, w in enumerate(want):
            r = None if j in got.values() else self.made(p, w)
            if r is not None and topology.of_path(union(p, rect(*r[:4], self.r))) == topology.of_path(p):
                out.append(r)  # (not a slab that would wall in a pocket)
        return out

    def made(self, p, want):
        """The end `want` (describe) on letter p, where this weight's outline does not show it; None without a stroke there."""
        sgn, u, v, left, right, diagonal = want
        S, E = self.S, self.Eb if want[0] > 0 else self.E
        X0, Y0, X1, Y1 = bounds(p)
        x, y, w = X0 + u * (X1 - X0), Y0 + v * (Y1 - Y0), X1 - X0
        L = min((lv for lv, top in self.levels if top == (sgn < 0)), key=lambda lv: abs(lv - y))
        if abs(L - y) > 60 or self.dys and sgn > 0 and y - L > DYS_RISE - 2:  # (the hook of Dyslexic ŋ: 52 over p's foot, SemiBold's 48)
            L = y
        elif self.dys:
            L = self._own(L, sgn < 0, [c.bounds for c in p.contours])
        yp, past = L + sgn * (0.5 * S + 5), L - sgn * 0.3 * S
        near = lambda r: abs((r[0] + r[1]) / 2 - x)  # noqa: E731
        # nearer the tip where a bar crosses the stem just under it (ħ ћ đ), so its run there is no wider than a stem's
        for most, depth in [(k, d) for k in (1.35, 1.9) for d in (0.5 * S + 5, 0.3 * S, 0.2 * S)]:
            yq = L + sgn * depth
            runs = [r for r in _runs(p, yq - 2, yq + 2) if r[1] - r[0] >= 0.5 * S]
            own = [r for r in runs if r[1] - r[0] <= most * E and near(r) <= NEAR_END[0] * w]
            if own:
                yp = yq
                break
        else:
            runs = [r for r in _runs(p, yp - 2, yp + 2) if r[1] - r[0] >= 0.5 * S]
        inner = [r for k in (1.9, 1.4, 2.5) for r in _runs(p, yp + sgn * k * S - 2, yp + sgn * k * S + 2)
                 if 0.5 * S <= r[1] - r[0] <= 1.7 * E and near(r) <= 2 * NEAR_END[0] * w]
        if own:
            x0, x1 = min(own, key=near)
            # the stem: the narrowest run, not a bar through it. Of two about as wide the one behind the end (SemiBold и's diagonal is the narrower by a hair)
            behind = [r for r in inner if r[0] < x1 and r[1] > x0]
            thin = min((b - a for a, b in behind), default=0)
            mid = min(behind, key=lambda r: (r[1] - r[0] > 1.15 * thin, abs(r[0] + r[1] - x0 - x1) > S, r[1] - r[0]), default=None)
        else:  # a bar: the stem behind it, flush with the bar's edge
            bar = next((r for r in runs if r[0] - 1 <= x <= r[1] + 1), None)
            mid = min((r for r in inner if bar and bar[0] - 0.4 * S <= r[0] and r[1] <= bar[1] + 0.4 * S), key=near, default=None)
            if mid is None or left == right:
                return None
            x0, x1 = (bar[0], bar[0] + mid[1] - mid[0]) if left else (bar[1] - mid[1] + mid[0], bar[1])
        if own and _end(p, x0, x1, yp, past - sgn * 0.2 * S, sgn) is None:
            return None  # the stroke runs on: no end at this weight
        return list(self._slab(p, x0, x1, yp, past, sgn, left=left, right=right, mid=None if diagonal or self.flat else mid)) + [diagonal, x0, x1, sgn]

    def found(self, p, flagged, ch=None):
        """Every true stem end of p, its slab not yet shortened for its neighbours:
        [x0, y0, x1, y1, diagonal?, the stem's run x0, x1, direction into the stem]."""
        S, out = self.S, []
        _, ymin, _, ymax = bounds(p)
        cue = dyslexic.base_letter(ord(ch)) if ch else None
        below = bool(ch and set(unicodedata.normalize("NFD", ch)) & dyslexic.BELOW)  # cedilla, ogonek, comma
        if self.dys and cue in ("ø", "Ø"):
            return []  # the slash of ø is no stem (Serif's has no slab either)
        cs = list(p.contours) if self.dys else []
        outer = max(cs, key=lambda c: abs(c.area)).clockwise if cs else None
        # Dyslexic: small pieces beside the letter (the caron of ľ ď ť, dots, accents) take no slab
        marks = [c.bounds for c in cs if c.clockwise == outer and c.bounds[3] - c.bounds[1] < 0.6 * self.levels[2][0]]
        for lv, (L, is_top) in enumerate(self.levels):  # lv 0: baseline, 1: descender, 2: x-height
            sgn = -1 if is_top else 1          # direction from the end into the stem
            E = self.E if is_top else self.Eb
            if self.dys:
                if lv == 1 and below or is_top and cue == "t":
                    continue  # a cedilla, ogonek or comma ends near the descender line: no foot; t has no head serif
                L = self._own(L, is_top, [c.bounds for c in p.contours])
            yp = L + sgn * (0.5 * S + 5)       # inside the round stem cap
            if not ymin < yp < ymax:
                continue
            past = L - sgn * 0.3 * S           # tolerance for stems a little taller/lower than L
            if not self.flat and lv == 0:
                past = L - 0.15 * S            # baseline: Q's tail dips below it and is no foot
            elif not self.flat and is_top:
                # units: t's top sits ~18 off the cap and ascender lines; k's arm ends ~20 over the x line
                past = L + ((40 if self.dys else 24) if lv == 2 else 14)  # Dyslexic k's arm: ~35
            runs = _runs(p, yp - 2, yp + 2)
            if self.dys and lv == 0:
                if cue == "Q":
                    continue  # its tail is cut flat on the baseline (the Serif's dips under it): no foot
                if dyslexic.TUCKS.get(cue) in ("bl", "br"):
                    runs = self._untucked(p, runs, L, dyslexic.TUCKS[cue])
            for x0, x1 in runs:
                w = x1 - x0
                if w < 0.6 * S or any(b[0] - 2 <= x0 and x1 <= b[2] + 2 and b[1] <= yp <= b[3] for b in marks):
                    continue
                stem = w <= 1.7 * E
                if stem:
                    s, mid = self._stem(p, x0, x1, yp, past, sgn, L, lv, E)
                    # a Dyslexic foot with a toe (l t) is no stem end: the bar case below finds the stem in it
                    stem = s or not (self.dys and not is_top and w > 1.25 * E)
                if stem:
                    left_only = is_top and flagged and s == "vertical"
                    if s == "vertical" and not self.flat and w > (1.6 if self.dys else 1.25) * E:  # Dyslexic: Ж ж ш stems are heavier
                        # Wide because a bowl joins (a d u): fine if the stem still ends as its
                        # own foot. A hook's turn (J) has no separate end.
                        ye = L + sgn * 0.15 * S
                        if not any(0.5 * S < b - a <= 1.25 * E for a, b in _runs(p, ye - 2, ye + 2, x0 - 5, x1 + 5)):
                            continue
                    if s:
                        out.append(self._slab(p, x0, x1, yp, past, sgn, right=not left_only,
                                              mid=mid if s == "vertical" and not self.flat else None)
                                   + (s == "diagonal", x0, x1, sgn))
                    continue
                # Bar (B D E F L P R T Π Г...): a vertical stem flush with the bar's outer edge.
                ye = yp - sgn * (0.2 if self.dys and sgn > 0 else 0.35) * S  # Dyslexic feet: rounder corners
                tip = [] if self.flat else _runs(p, ye - 2, ye + 2, x0, x1)
                # Look for the stem behind the bar. Bold's middle bar (E B) can sit at the usual depth.
                for yd in [yp + sgn * k * S for k in ((1.9,) if self.flat else (1.9, 1.4, 2.5) + ((1.0,) if self.dys else ()))]:  # Dyslexic Bold я: joins lower down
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
                    if self.dys and sgn > 0:  # a foot found only thanks to the rounder Dyslexic corner (D) must stand
                        # on a straight stem: the side of a bowl curves (в's lower bowl)
                        tip0 = _runs(p, yp - 0.35 * S - 2, yp - 0.35 * S + 2, x0, x1)  # Serif's tip
                        if lo_ok and not any(c <= a + 0.2 * S and d > a + 0.5 * S for c, d in tip0):
                            lo_ok = self._straight(p, (a + b) / 2, yp, yd)
                        if hi_ok and not any(d >= b - 0.2 * S and c < b - 0.5 * S for c, d in tip0):
                            hi_ok = self._straight(p, (a + b) / 2, yp, yd)
                    tol = 0.3 * S if self.flat else 0.1 * S
                    # how far a cone or flare may carry the bar's edge past the stem's
                    tl = 0.3 * S if self.flat else 0.2 * S + (E - S) * (1 if is_top else 0.5)
                    tr = 0.3 * S if self.flat else 0.2 * S + (E - S) * 0.5
                    if lo_ok and -tol < a - x0 < tl and not _ink(p, x0 - S, yp - 2, x0 - 2, yp + 2):
                        out.append(self._slab(p, x0, x0 + (b - a), yp, past, sgn, right=False, mid=None if self.flat else (a, b)) + (False, x0, x0 + (b - a), sgn))
                    if hi_ok and -tol < x1 - b < tr and not _ink(p, x1 + 2, yp - 2, x1 + S, yp + 2):
                        out.append(self._slab(p, x1 - (b - a), x1, yp, past, sgn, left=False, mid=None if self.flat else (a, b)) + (False, x1 - (b - a), x1, sgn))
        # Close levels (cap 680 vs ascender 700) find the same end twice: keep one.
        uniq = []
        for r in out:
            if self.flat:
                dup = any(abs(r[1] - u[1]) < 3 and r[0] < u[2] and u[0] < r[2] for u in uniq)
            else:  # same stem (its run), not merely a wide neighbour (Bold Ш m)
                dup = any(abs(r[1] - u[1]) < 3 and min(r[6], u[6]) - max(r[5], u[5]) > 0.5 * S for u in uniq)
            if not dup:
                uniq.append(list(r))
        return uniq

    def trimmed(self, p, ends):
        """The slabs of the ends, shortened to keep the gap to each other and to the letter's other ink."""
        uniq = [list(r) for r in ends]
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
                band = _runs(p, r[1] + 2, r[3] - 2)
                if self.dys:
                    self._room(p, r, cx, band)
                    continue
                for a, b in band:
                    if a <= cx <= b:
                        continue  # the stem itself, and whatever joins it there
                    if a + b > 2 * cx:
                        r[2] = min(r[2], max(r[6], a - self.gap))
                    else:
                        r[0] = max(r[0], min(r[5], b + self.gap))
        return [tuple(r[:5]) for r in uniq]

    def _own(self, L, is_top, boxes):
        """Dyslexic: the letter's own top (bottom) when it ends near the level L, so its stems are
        probed from their own ends: capitals end 790-845, Cyrillic x-heights up to 20 under x's (the
        dense ж ш ы up to 53), ф's descender is not lengthened, ħ ћ stand 22 under d's top. Only pieces
        that come from the far side of the band count: the breve of Й й, a dot, an accent do not."""
        if is_top:
            top = max((b[3] for b in boxes if b[1] < L - DYS_DROP), default=L)
            return top if L - DYS_DROP <= top <= L + 14 else L
        bot = min((b[1] for b in boxes if b[3] > L + DYS_RISE), default=L)
        return bot if L - 14 <= bot <= L + DYS_RISE else L

    def _room(self, p, r, cx, band):
        """Dyslexic: slab r gives way to the nearest ink on each side at its height (band: the runs there).
        It takes DYS_SHARE of the white between the stem and that ink at most (less the gap). A foot whose
        white closes just above it on one side only (the tucked joins of b d u, ß's slit) ends at the stem's
        middle on that side: the foot's round corner keeps the nick as drawn. (Closed on both sides, as the
        legs of ж close on its middle foot, both sides take the share.)"""
        stem = next(((c, d) for c, d in band if c <= cx <= d), None)  # the stem at the slab's height
        if stem is None or stem[1] - stem[0] > 1.7 * self.Eb:  # it meets its neighbour somewhere there (ß's slit): look mid-height
            ym = (r[1] + r[3]) / 2
            band = _runs(p, ym - 2, ym + 2)
            stem = next(((c, d) for c, d in band if c <= cx <= d), None)
        x0, x1 = stem if stem and stem[1] - stem[0] <= 1.7 * self.Eb else (r[5], r[6])
        rest = [(a, b) for a, b in band if not a <= cx <= b]
        near = (max((b for a, b in rest if a + b < 2 * cx), default=None), min((a for a, b in rest if a + b > 2 * cx), default=None))
        white = [None if v is None else max(0.0, (x0 - v, v - x1)[i]) for i, v in enumerate(near)]
        shut = [w is not None and r[7] > 0 and self._closes(p, (x0 - w / 2, x1 + w / 2)[i], r[1]) for i, w in enumerate(white)]
        for i, w in enumerate(white):
            if w is None:
                continue
            reach = max(0.0, min(w - self.gap, DYS_SHARE * w))
            edge = cx if shut[i] and not shut[1 - i] else (x0 - reach, x1 + reach)[i]
            if i:
                r[2] = min(r[2], edge)
            else:
                r[0] = max(r[0], edge)

    def _straight(self, p, x, y0, y1):
        """The stroke through x is straight from y0 up to y1: its middle keeps within 0.2 stem where it
        stands alone (a wedge widens to both sides; the side of a bowl bends: в's lower bowl)."""
        mids = []
        for k in range(1, 5):
            y = y0 + (y1 - y0) * k / 4
            mids += [(a + b) / 2 for a, b in _runs(p, y - 2, y + 2) if a <= x <= b and b - a <= 1.7 * self.Eb]
        return len(mids) >= 2 and max(mids) - min(mids) < 0.2 * self.S

    def _closes(self, p, x, y):
        """Dyslexic: the white at x over a foot ending at y closes within 1.2 foot widths above it."""
        return _ink(p, x - 2, y, x + 2, y + 1.2 * self.Eb)

    def _untucked(self, p, runs, L, tuck):
        """Dyslexic b d u: runs at a foot's probe height, less the bowl's side of the tucked join
        (white beside the stem that closes just above the baseline). 'bl': the stem is left of it."""
        for i in range(len(runs) - 1):
            if self._closes(p, (runs[i][1] + runs[i + 1][0]) / 2, L):
                return runs[:i + 1] if tuck == "bl" else runs[i + 1:]
        return runs

    def _stem(self, p, x0, x1, yp, past, sgn, L, lv, E):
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
            # Dyslexic: a stem may end up to 25 under the letter's own top (Ю's stem: 14 under its bowl), if it is
            # a long stroke: a breathing mark or a caron beside the letter is not
            low = 25 if self.dys and end is not None and _column(p, (x0 + x1) / 2, yp, yp + sgn * 0.45 * L) else 12
            if end is None or (L - end) * -sgn > (low if sgn < 0 else 40):  # units, not stems: Fira's heights sit ~7 off Neue's
                return none
            # A hook (f's top, in Bold) keeps going sideways at the tip. (At the x line this is asked
            # of verticals only, below: the tip of k's arm sits to the side of where it was half a stem back.)
            yt = L + sgn * 0.15 * S
            hl, hr = (0.4, 0.25) if self.dys else (0.25, 0.1)  # Dyslexic tops lean in further (Bold ш)
            hook = any(a < x1 and b > x0 and (a < x0 - hl * S or b > x1 + hr * S) for a, b in _runs(p, yt - 2, yt + 2))
            if hook and lv != 2:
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
            if not self.flat and sum(min(b, x1) - max(a, x0) > 0.3 * S for a, b in near) > 1 \
                    and not (self.dys and sgn < 0 and self._joined(p, near, x0, x1)):
                return none                           # a lean-in apex: both arms sit under the end
            prev, cur = cur, min(near, key=lambda r: abs(r[0] + r[1] - 2 * cx))
            # the whole run there (the search window clips it), and how far each of its edges
            # is from where the stroke's own lean would put it
            whole.append(next((r for r in _runs(p, y - 2, y + 2) if r[0] <= cur[1] and r[1] >= cur[0]), cur))
            off = [abs(whole[-1][i] - (2 * whole[-2][i] - whole[-3][i])) for i in (0, 1)]
            if not self.flat and k >= 3 and lv != 1 and whole[-1][1] - whole[-1][0] > 1.4 * E \
                    and min(off) < 0.35 * S < 0.5 * S < max(off) and min(abs(prev[0] - x0), abs(prev[1] - x1)) >= 0.1 * S \
                    and not self._lying(whole[-2], (x0, x1), k - 1) \
                    and (not self.dys or abs(prev[0] + prev[1] - x0 - x1) / 2 > 0.15 * S):  # Dyslexic: a stem meeting a bowl (Bold d's short ascender) is no diagonal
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
            if self.dys:  # a wedge widens to both sides: a vertical (and a Dyslexic lean) keeps its centre
                vertical = vertical or abs(far4[0] + far4[1] - near2[0] - near2[1]) / 2 < 0.15 * S
                if vertical and whole[5][1] - whole[5][0] <= 1.7 * self.E:  # judged on the whole runs, not the
                    n2, f4 = whole[3], whole[5]                             # search window's (Bold ж's arms)
                    vertical = min(abs(f4[0] - n2[0]), abs(f4[1] - n2[1])) < 0.1 * S or abs(f4[0] + f4[1] - n2[0] - n2[1]) / 2 < 0.15 * S
                if sgn > 0 and whole[3][0] < x0 - 0.15 * S and whole[3][1] > x1 + 0.15 * S:
                    return none                       # wider a stem up on both sides: a vertex (V W M), not a foot
            if hook and (vertical or self._lying(far4, near2, 2)):
                return none
            if vertical and sgn < 0 and end > L + 14:
                return none                           # only a diagonal may end that far over the x line
            if vertical and lv == 1 and abs(thin[0] + thin[1] - x0 - x1) / 2 > 0.5 * S:
                vertical = False                      # a hook's tip (ŋ ƒ ђ: up to Medium a diagonal): the stem stands beside it
            if self.dys and vertical and sgn < 0:     # Dyslexic capitals are long: an apex (M) parts deeper down
                for k in (6, 7, 8):
                    y = yp - k * 0.5 * S
                    if sum(min(b, x1) - max(a, x0) > 0.3 * S for a, b in _runs(p, y - 2, y + 2)) > 1:
                        return none
        return ("vertical" if vertical else "diagonal"), thin

    def _joined(self, p, near, x0, x1):
        """Dyslexic top end (x0, x1) over the split runs `near`: a stem near the side of the letter keeps the
        end's outer edge while the other stroke leaves toward the middle (the diagonal joining и's right stem
        at its top), unlike an apex (A Λ, in the middle) or an entry spur (n m p: it leaves outward)."""
        g0, _, g1, _ = bounds(p)
        mid, c = (g0 + g1) / 2, (x0 + x1) / 2
        if abs(c - mid) < 0.2 * (g1 - g0):
            return False
        if c > mid:   # right side: the stem keeps x1, the other run lies to its left
            return abs(near[-1][1] - x1) < 0.1 * self.S and near[0][1] < near[-1][0]
        return abs(near[0][0] - x0) < 0.1 * self.S and near[-1][0] > near[0][1]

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
        if self.dys and sgn > 0:  # Dyslexic foot: a heavier slab, out past the heavy foot itself
            return (x0 - self.ob * left, end, x1 + self.ob * right, end + self.hb)
        y0, y1 = (end - self.h, end) if sgn < 0 else (end, end + self.h)
        if mid is None:
            return (x0 - self.dext * left, y0, x1 + self.dext * right, y1)
        a = min(x0 - self.lip, mid[0] - self.ext) if left else x0
        b = max(x1 + self.lip, mid[1] + self.ext) if right else x1
        return (a, y0, b, y1)

    def _over_tip(self, p, r):
        """Slab r (as found) of a diagonal's top drawn out over the stroke's own tip (Dyslexic), so far that the tip's corner
        is inside the slab's round end. The slab is placed on the run half a stem inward, and a stroke that leans outward
        (the arms of ж) ended up to 32 units outside it: a beak at every weight from Regular up."""
        x0, y0, x1, y1 = r[:4]
        reach, h, mid = 0.35 * self.S, y1 - y0, (r[5] + r[6]) / 2
        for c in intersect(p, rect(x0 - reach, y1 - 0.4 * h, x1 + reach, y1)).contours:  # the tip (not ҍ's bar, under it)
            a, b = c.bounds[0], c.bounds[2]
            if a <= mid <= b:  # (a run that does not end within reach is another stroke's)
                x0 = min(x0, a - 0.35 * h) if a > x0 - reach + 1 else x0
                x1 = max(x1, b + 0.35 * h) if b < x1 + reach - 1 else x1
                break
        return [x0, y0, x1, y1, *r[4:]]

    def apply(self, p, flagged, ch=None, name=None, given=None):
        """-> (slabbed path, [(slab path, diagonal?)])."""
        slabs = []
        ps = [(c, c.bounds) for c in p.contours] if len(list(p.contours)) > 1 else []
        for x0, y0, x1, y1, d in self.ends(p, flagged, ch, name, given):
            r = rect(x0, y0, x1, y1, 0.45 * (y1 - y0) if self.dys else self.r)
            # Stay clear of the glyph's other pieces (the iota under a Bold Omega's feet): the slab
            # belongs to the piece it covers most of.
            g = self.lip
            close = [c for c, b in ps if b[0] < x1 + g and b[2] > x0 - g and b[1] < y1 + g and b[3] > y0 - g]
            if len(close) > 1:
                host = max(close, key=lambda c: abs(intersect(_filled(c), r).area))
                for c in close:
                    if c is not host and c.clockwise == host.clockwise:  # an outer contour, not a counter
                        r = difference(r, embolden(_filled(c), g))
            q = union(p, r)
            if self.dys and topology.of_path(q) != topology.of_path(p):
                continue  # Dyslexic: a slab that walls in a pocket (Bold Ҧ Ԡ: the hook beside the foot) or leaves a sliver is left off
            p = q
            slabs.append((r, d))
        return p, slabs


def serifize(gs, weight, italic, report=None, gap=None):
    """report: optional dict, filled with {glyph: slab count} for letters. gap: see Slabber."""
    sl = Slabber(_upright(gs, italic) if italic else gs, weight, gap)
    sb = 0.35 * sl.S
    out = gs.mapped(lambda g: g)
    grow = {}  # name -> (left, right) advance growth
    by, flags, plain = gs.by_unicode(), letters(gs), {}

    def path(n):
        return shear(gs[n].path, -C.ITALIC_ANGLE) if italic else gs[n].path

    def ends_of(n):
        """The ends of a plain letter, before they are shortened (kept: every accented form asks)."""
        if n not in plain:
            plain[n] = sl.agree(path(n), sl.found(path(n), flags[n], (dyslexic._char(gs, gs[n]) or None) if sl.dys else None), n)
        return plain[n]

    for n, lc in flags.items():
        g = gs[n]
        p, b, given = path(n), plain_of(gs, by, g) if sl.flat else bare(gs, by, g), None
        if b in flags:
            barred = chr(g.unicodes[0]) in BARRED
            at = offset(p, path(b), 0.85 if barred else 0.95)
            if at is not None:  # an accented letter takes its plain letter's slabs (none on a mark)
                dx, dy = at
                given = [[r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy, r[4], r[5] + dx, r[6] + dx, r[7]] for r in ends_of(b)]
                if barred:  # đ is drawn a little apart from d: the same ends, on its own strokes
                    given = [r for r in (sl.made(p, describe(p, r)) for r in given) if r is not None]
        q, slabs = sl.apply(p, lc, (dyslexic._char(gs, g) or None) if sl.dys else None, n, given)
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

        def measured(band, g=g, q=q, box=(ox0, ox1, nx0, nx1)):
            """(ink box of the glyph, of the slabbed glyph) in the band, or None. skia can fail on band edges that lie
            on the slab's own (Џ, Serif Dyslexic Light Italic), or return a piece of the band itself: Serif Dyslexic Bold
            Italic ш came back reaching x -3000, so dl 3057 and ш 3011 units right. An ink box past the glyph's is that."""
            try:
                o, nb = bounds(intersect(g.path, band)), bounds(intersect(q, band))
            except PathOpsError:
                return None
            a0, a1, b0, b1 = box
            return (o, nb) if a0 - 1 <= o[0] and o[2] <= a1 + 1 and b0 - 1 <= nb[0] and nb[2] <= b1 + 1 else None
        for r, d in slabs:
            if sl.flat and not d:
                continue  # Slab families: spacing as approved
            _, y0, _, y1 = bounds(r)
            got = measured(rect(-3000, y0, 6000, y1)) or measured(rect(-3000, y0 - 0.5, 6000, y1 + 0.5))
            if got is None:
                continue  # (this slab's overhang is in dl / dr above already, from the whole glyph)
            o, nb = got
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
    return GlyphSet({n: gs[n].with_(path=shear(gs[n].path, -C.ITALIC_ANGLE)) for n in ("H", "p", "x", "l", "d", "dotlessi") if n in gs})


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
