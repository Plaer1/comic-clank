"""Final stage: clean and refit every outline (R2-polish).

  from pipeline.polish import polish
  gs = polish(gs)            # new GlyphSet; the input is never mutated

Per glyph:
1. clean: skia simplify (overlaps, winding), drop sliver contours.
2. refit each contour: merge runs of line pieces, soften faint line-line kinks, find true
   corners, keep significant straight runs as lines, put knots at x/y extrema, and fit
   Schneider least-squares cubics between knots. All points land on integers; handles at
   smooth knots are picked on the grid so joins stay G1.
3. verify against the cleaned input (XOR area, boundary deviation, contour count, bounds).
   A glyph that fails gets clean-only output. Counts go to STATS.

Exact glyphs (S3 exempt classes: box drawing, blocks, braille, powerline, cell pieces) get
clean + integer rounding only. Points on a tile boundary (x = 0, x = advance, line top/bottom)
keep that coordinate, and edges lying on a boundary stay straight corner-to-corner lines.

Self-check and proofs: `uv run python -m pipeline.polish` (see _main).
"""
import bisect
import math
import gc
import multiprocessing
import os
import time
from cmath import phase

import pathops
from fontTools.pens.basePen import BasePen
from fontTools.pens.recordingPen import RecordingPen
from pathops import PathOp

from . import config as C
from .comicify import EXEMPT_RANGES  # public constant, read-only: the S3 exempt unicode ranges
from .geom import Path, bounds, clean, is_empty, translate

# ---- thresholds (font units, UPM 1000) ----
TOL_TRUE = 0.9      # fit: hard cap on distance from the source outline, grid shift included
MIN_AREA = 4.0      # contours smaller than this are slivers
TOL = 0.7          # fit: max distance from the source outline to the fitted curve
TOL_SNAP = 0.8     # same, after handles snap to the integer grid
CORNER = math.radians(35)  # more turning than this within WIN units of outline = corner
KINK = math.radians(3)   # concentrated turning between this and CORNER is a kink to round off
WIN = 0.6           # half window for the corner test
FILLET = 0.4        # max distance rounding off a kink moves the outline
EPS_LINE = 0.15     # merging runs of line pieces: max distance from the merged line
LMIN = 3.0          # shorter line pieces are curve data
LMAX = 40.0         # longer line pieces always stay lines
ABSORB = 0.25       # a line between smooth curves stays a line if the curves' curvature would bow it more than this
STEP = 8.0          # max spacing of fit samples
FLAT = 0.03         # chord error of fit samples on curves
HYST = 0.8          # an extremum must stand out this much
XGAP = 6.0          # no extremum knot this close to another knot
# verification
MAX_XOR = 0.004     # XOR area / glyph area ...
GRID = 0.5          # ... plus this mean shift along the outline: integer rounding alone moves it ~0.2 (0.6% of area)
MAX_DEV = 1.0       # boundary deviation
MAX_BOUNDS = 1.0

DEBUG = None        # set to a list to collect each contour's knots [(point, kind)]
STATS = {}          # filled by polish(): refit, retried (fit on the tighter second pass), exact, asis (already
                    # clean and on the grid), fallback (clean-only), kept (skia could not clean it), max_dev, *_names, seconds


def _dot(a, b):
    return a.real * b.real + a.imag * b.imag


def _cross(a, b):
    return a.real * b.imag - a.imag * b.real


def _unit(a):
    l = abs(a)
    return a / l if l > 1e-12 else 0j


def _ang(a, b):
    """Unsigned angle between two directions (radians)."""
    return abs(phase(a * b.conjugate())) if a and b else 0.0


class _Segs(BasePen):
    """Contours as segment lists: (p0, p1) line or (p0, c1, c2, p3) cubic; points are complex."""

    def __init__(self):
        super().__init__(None)
        self.contours = []

    def _moveTo(self, p):
        self.cur = []
        self.contours.append(self.cur)
        self.at = self.start = complex(*p)

    def _lineTo(self, p):
        q = complex(*p)
        if q != self.at:
            self.cur.append((self.at, q))
        self.at = q

    def _curveToOne(self, a, b, c):
        q = complex(*c)
        self.cur.append((self.at, complex(*a), complex(*b), q))
        self.at = q

    def _closePath(self):
        self._lineTo((self.start.real, self.start.imag))

    _endPath = _closePath


def segments(p):
    pen = _Segs()
    p.draw(pen)
    return [c for c in pen.contours if c]


def _build(contours):
    p = Path()
    pen = p.getPen()
    for segs in contours:
        if not segs:
            continue
        pen.moveTo((segs[0][0].real, segs[0][0].imag))
        for i, s in enumerate(segs):
            if len(s) == 2:
                if i < len(segs) - 1:  # closePath draws the last line
                    pen.lineTo((s[1].real, s[1].imag))
            else:
                pen.curveTo(*((z.real, z.imag) for z in s[1:]))
        pen.closePath()
    return p


def _snapper(adv):
    """Round to integers. A coordinate on the advance edge follows round(adv), as assemble does."""
    ra = None if adv is None else round(adv)

    def snap(z):
        x = ra if ra is not None and abs(z.real - adv) < 0.05 else math.floor(z.real + 0.5)
        return complex(x, math.floor(z.imag + 0.5))
    return snap


def _on_boundary(adv):
    xs = (0.0,) if adv is None else (0.0, adv)

    def onb(a, b):
        """Edge a-b lies on a tile boundary."""
        return (any(abs(a.real - x) < 0.05 and abs(b.real - x) < 0.05 for x in xs)
                or any(abs(a.imag - y) < 0.05 and abs(b.imag - y) < 0.05 for y in (C.DESCENT, C.ASCENT)))
    return onb


# ---------- clean-only output ----------

def _rounded(contours, snap):
    """Integer points; zero-length segments dropped; exactly collinear line runs merged."""
    out = []
    for segs in contours:
        r = []
        for s in segs:
            s = tuple(snap(z) for z in s)
            if s[0] == s[-1] and (len(s) == 2 or s[1] == s[2] == s[0]):
                continue
            if (r and len(s) == 2 and len(r[-1]) == 2 and _cross(s[1] - s[0], r[-1][1] - r[-1][0]) == 0
                    and _dot(s[1] - s[0], r[-1][1] - r[-1][0]) > 0):
                r[-1] = (r[-1][0], s[1])
            else:
                r.append(s)
        if len(r) > 1 or (r and len(r[0]) == 4):
            out.append(r)
    return out


# ---------- stage A: line runs ----------

def _is_line(s):
    if len(s) == 2:
        return True
    a, c1, c2, b = s
    ab = b - a
    l2 = _dot(ab, ab)
    if l2 < 1e-9:
        return False
    return all(abs(_cross(c - a, ab)) < 0.05 * math.sqrt(l2) and -0.01 <= _dot(c - a, ab) / l2 <= 1.01 for c in (c1, c2))


def _rdp(V, a, b):
    """Indices between a and b that a polyline within EPS_LINE of V must keep."""
    keep, stack = set(), [(a, b)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        A, ab = V[a], V[b] - V[a]
        l2 = _dot(ab, ab)
        best, bi = 0.0, -1
        for i in range(a + 1, b):
            w = V[i] - A
            t = min(1.0, max(0.0, _dot(w, ab) / l2)) if l2 > 1e-12 else 0.0
            d = abs(w - t * ab)
            if d > best:
                best, bi = d, i
        if best > EPS_LINE:
            keep.add(bi)
            stack += [(a, bi), (bi, b)]
    return keep


def _lines(V, onb):
    """A chain of line pieces -> merged lines."""
    m = len(V) - 1
    keep = {0, m}
    for i in range(m):
        if onb(V[i], V[i + 1]):
            keep |= {i, i + 1}
    fixed = sorted(keep)
    for a, b in zip(fixed, fixed[1:]):
        keep |= _rdp(V, a, b)
    K = [V[i] for i in sorted(keep)]
    return [(a, b) for a, b in zip(K, K[1:]) if a != b]


def _prep(segs, onb):
    """Merge runs of line segments."""
    n = len(segs)
    isl = [_is_line(s) for s in segs]
    if not any(isl):
        return segs
    if all(isl):  # polygon: start the chain at its sharpest vertex
        k0 = max(range(n), key=lambda k: _ang(segs[k][-1] - segs[k][0], segs[k - 1][-1] - segs[k - 1][0]))
    else:
        k0 = next(k for k in range(n) if isl[k] and not isl[k - 1])
    segs, isl = segs[k0:] + segs[:k0], isl[k0:] + isl[:k0]
    out, k = [], 0
    while k < n:
        if not isl[k]:
            out.append(segs[k])
            k += 1
            continue
        j = k
        while j < n and isl[j]:
            j += 1
        out += _lines([segs[k][0]] + [s[-1] for s in segs[k:j]], onb)
        k = j
    return out


# ---------- stage B: samples, corners, knots ----------

def _cubic_ts(s):
    """Sample parameters for a cubic: dense enough for FLAT/STEP, plus its x/y extrema."""
    p0, p1, p2, p3 = s
    m = max(abs(p0 - 2 * p1 + p2), abs(p1 - 2 * p2 + p3))
    n = max(1, math.ceil(math.sqrt(0.75 * m / FLAT)), math.ceil((abs(p1 - p0) + abs(p2 - p1) + abs(p3 - p2)) / STEP))
    ts = [k / n for k in range(n)]
    a, b, c = p3 - 3 * p2 + 3 * p1 - p0, 2 * (p2 - 2 * p1 + p0), p1 - p0
    for qa, qb, qc in ((a.real, b.real, c.real), (a.imag, b.imag, c.imag)):
        if abs(qa) < 1e-9:
            roots = [-qc / qb] if abs(qb) > 1e-9 else []
        else:
            disc = qb * qb - 4 * qa * qc
            roots = [(-qb + sg * math.sqrt(disc)) / (2 * qa) for sg in (1, -1)] if disc > 0 else []
        ts += [t for t in roots if 0.02 < t < 0.98]
    ts.sort()
    out = [0.0]
    for t in ts[1:]:
        if t - out[-1] >= 0.2 / n:
            out.append(t)
    return out


def _flat(segs):
    """Closed sample polyline D, and the D index range [i0, i1) of every line segment."""
    D, lines = [], []
    for s in segs:
        if len(s) == 2:
            a, b = s
            l = abs(b - a)
            if l < 0.02:
                continue
            k = max(1, math.ceil(l / STEP))
            lines.append([len(D), 0, a, b])
            D += [a + (b - a) * (j / k) for j in range(k)]
            lines[-1][1] = len(D)
        else:
            p0, p1, p2, p3 = s
            if max(abs(p1 - p0), abs(p2 - p0), abs(p3 - p0)) < 0.02:
                continue
            for t in _cubic_ts(s):
                u = 1 - t
                D.append(u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3)
    return D, lines


def _soften(D, lines):
    """Round off faint kinks in the sample polyline: turning of KINK..CORNER concentrated at one
    spot (not a tight curve). Each becomes a short quadratic blend that moves the outline by at
    most FILLET, so the fit sees smooth data. Returns the new D, the remapped line ranges and {index: distance moved}."""
    n = len(D)
    turn, L = _turns(D)
    S = [0.0]
    for l in L:
        S.append(S[-1] + l)
    tot = S[n]

    def spot(lo):
        cand = []
        for i in range(n):
            w = abs(_window(turn, L, i, 0.75)) if abs(turn[i]) > 0.005 else 0.0
            cand.append(lo <= w and (lo > KINK or (w <= CORNER and w >= 0.6 * abs(_window(turn, L, i, 6.0)))))
        return _pick(cand, turn, L)

    kinks = spot(KINK)
    if not kinks:
        return D, lines, {}
    def at(s):
        j = min(bisect.bisect_right(S, s) - 1, n - 1)
        return D[j] + (D[(j + 1) % n] - D[j]) * ((s - S[j]) / L[j] if L[j] else 0.0)

    def blend(lo, hi, v):
        """Quadratic a-v-b samples and how far they sit from the original outline (both ways)."""
        a, b = at(lo), at(hi)
        q = [a] + [(1 - u) * (1 - u) * a + 2 * u * (1 - u) * v + u * u * b for u in (0.25, 0.5, 0.75)] + [b]
        old = [a] + D[bisect.bisect_right(S, lo):bisect.bisect_left(S, hi)] + [b]
        return q, max(max(_pdist(z, q) for z in old), max(_pdist(z, old) for z in q))

    block = sorted(S[i] for i in set(kinks) | set(spot(CORNER)))
    zones = []
    for i in kinks:
        th = abs(_window(turn, L, i, 0.75))
        gap = min((abs(S[i] - b) if abs(S[i] - b) <= tot / 2 else tot - abs(S[i] - b)) for b in block if b != S[i]) if len(block) > 1 else tot
        t = min(1.8 * FILLET / math.sin(th / 2), 14.0, 0.45 * gap)
        for _ in range(3):  # curved neighbours: shrink the blend until it stays within FILLET
            if t < 1.0 or S[i] - t <= 0 or S[i] + t >= tot:
                break
            q, d = blend(S[i] - t, S[i] + t, D[i])
            if d <= FILLET:
                zones.append((S[i] - t, S[i], S[i] + t, q, d))
                break
            t /= 2
    if not zones:
        return D, lines, {}
    zones.sort()
    E, mp, zi, cur, moved = [], [], 0, None, {}
    for j in range(n + 1):
        while zi < len(zones) and (j == n or zones[zi][0] < S[j]):
            lo, mid, hi, q, d = zones[zi]
            zi += 1
            cur = (lo, mid, hi, len(E), len(E) + 4)
            moved.update({len(E) + 1: d, len(E) + 2: d, len(E) + 3: d})
            E += q
        if j == n:
            break
        if cur and cur[0] < S[j] < cur[2]:
            mp.append((cur[3], cur[4]))  # swallowed by a blend: (its start, its end)
        else:
            mp.append((len(E), len(E)))
            E.append(D[j])
    out = []
    for i0, i1, a, b in lines:
        if mp[i0] == mp[i1 % n] and mp[i0][0] != mp[i0][1]:
            continue  # the whole line went into one blend
        j0, j1 = mp[i0][1], mp[i1 % n][0]  # a line starts after a blend and ends before one
        if j0 != j1 and abs(E[j1 % len(E)] - E[j0]) > 0.02:
            out.append([j0, j1, E[j0], E[j1 % len(E)]])
    return E, out, moved


def _pdist(z, poly):
    """Distance from point z to an open polyline."""
    best = 1e18
    for a, b in zip(poly, poly[1:]):
        ab, w = b - a, z - a
        l2 = _dot(ab, ab)
        t = min(1.0, max(0.0, _dot(w, ab) / l2)) if l2 else 0.0
        best = min(best, abs(w - t * ab))
    return best


def _turns(D):
    n = len(D)
    E = [D[(i + 1) % n] - D[i] for i in range(n)]
    return [phase(E[i] * E[i - 1].conjugate()) if E[i] and E[i - 1] else 0.0 for i in range(n)], [abs(e) for e in E]


def _window(turn, L, i, dist, fwd=True, back=True):
    """Total signed turning within `dist` of vertex i along the outline."""
    n, w = len(turn), turn[i]
    if fwd:
        d, j = 0.0, i
        while True:
            d += L[j]
            j = (j + 1) % n
            if d > dist or j == i:
                break
            w += turn[j]
    if back:
        d, j = 0.0, i
        while True:
            j = (j - 1) % n
            d += L[j]
            if d > dist or j == i:
                break
            w += turn[j]
    return w


def _corners(turn, L):
    # the turn must also survive at a coarser scale: a notch or step smaller than ~2 units is noise
    return _pick([abs(_window(turn, L, i, WIN)) > CORNER and abs(_window(turn, L, i, 2.0)) > 0.6 * CORNER
                  for i in range(len(turn))], turn, L)


def _pick(cand, turn, L):
    """One vertex (the sharpest) from each run of candidate vertices; a gap of more than a unit ends a run."""
    n = len(turn)
    if not any(cand):
        return []
    start = next((i for i in range(n) if cand[i] and not cand[i - 1]), 0)
    out, run = [], []
    for k in range(start, start + n + 1):
        if run and (k == start + n or not cand[k % n] or L[(k - 1) % n] > 1.0):
            out.append(max(run, key=lambda i: abs(turn[i])))
            run = []
        if k < start + n and cand[k % n]:
            run.append(k % n)
    return out


def _extrema(v):
    """Interior indices of local maxima/minima of v that stand out by HYST (plateau -> its middle)."""
    out, hi, hi2, lo, lo2, trend = [], 0, 0, 0, 0, 0
    for k in range(1, len(v)):
        x = v[k]
        if x > v[hi] + 0.02:
            hi = hi2 = k
        elif x >= v[hi] - 0.02:
            hi2 = k
        if x < v[lo] - 0.02:
            lo = lo2 = k
        elif x <= v[lo] + 0.02:
            lo2 = k
        if trend >= 0 and v[hi] - x > HYST:
            out.append((hi + hi2) // 2)
            trend, lo, lo2 = -1, k, k
        elif trend <= 0 and x - v[lo] > HYST:
            out.append((lo + lo2) // 2)
            trend, hi, hi2 = 1, k, k
    return [k for k in out if 0 < k < len(v) - 1]


# ---------- Schneider fit ----------

_SHORT = [complex(x, y) for x in range(-6, 7) for y in range(-6, 7)
          if x and y and math.gcd(x, y) == 1 and x * x + y * y <= 37]


def _lattice(t):
    """A short integer vector within 2 degrees of direction t: handles that are multiples of it
    are exactly collinear, so a smooth knot stays smooth on the grid. None if there is none."""
    g = min(_SHORT, key=lambda v: _ang(v, t))
    return g if _ang(g, t) <= 0.035 else None


def _prim(v):
    """Integer vector v reduced to its shortest parallel integer vector, if that is short."""
    d = math.gcd(int(abs(v.real)), int(abs(v.imag)))
    g = v / d if d else v
    return g if abs(g) <= 8 and g.real and g.imag else None


def _handle(k, d, a, reach=2.0, g=None):
    """Integer handle near k + a*d, as collinear with direction d as the grid allows.
    reach: how much longer than a the handle may get to find a collinear grid point.
    g: integer vector along d; the handle becomes a multiple of it (exactly collinear)."""
    if g:
        return k + g * max(1, math.floor(a / abs(g) + 0.5))
    z = k + a * d
    if d.real == 0 or d.imag == 0:
        return complex(math.floor(z.real + 0.5), math.floor(z.imag + 0.5))
    best, bs = k, 1e9
    i = -4
    while i * 0.5 <= reach:
        s = a + i * 0.5
        i += 1
        if s < max(0.6, 0.6 * a):
            continue
        z = k + s * d
        c = complex(math.floor(z.real + 0.5), math.floor(z.imag + 0.5))
        v = c - k
        if not v or _dot(v, d) <= 0:
            continue
        sc = max(math.degrees(abs(_cross(v, d)) / abs(v)) - 0.4, 0.0) + 0.25 * abs(s - a)
        if sc < bs:
            best, bs = c, sc
    return best


def _lsq(pts, u, t0, t1):
    """Handle lengths (a0 along t0 from the start, a1 back along t1 from the end)."""
    p0, p3 = pts[0], pts[-1]
    c00 = c01 = c11 = x0 = x1 = 0.0
    dd = -_dot(t0, t1)
    for i in range(1, len(pts) - 1):
        t = u[i]
        s = 1 - t
        b1, b2 = 3 * s * s * t, 3 * s * t * t
        tmp = pts[i] - p0 * (s * s * (s + 3 * t)) - p3 * (t * t * (t + 3 * s))
        c00 += b1 * b1
        c01 += b1 * b2
        c11 += b2 * b2
        x0 += b1 * _dot(t0, tmp)
        x1 -= b2 * _dot(t1, tmp)
    c01 *= dd
    det = c00 * c11 - c01 * c01
    chord = abs(p3 - p0)
    if abs(det) > 1e-9:
        a0, a1 = (x0 * c11 - x1 * c01) / det, (c00 * x1 - c01 * x0) / det
        if a0 > 1e-3 * chord and a1 > 1e-3 * chord:
            return a0, a1
    return chord / 3, chord / 3


def _maxerr(pts, u, p0, c1, c2, p3, mv=None):
    """Largest squared distance sample -> curve point at its parameter, and its index.
    mv: per-sample distance already spent (added before squaring)."""
    a, b, c = p3 - 3 * c2 + 3 * c1 - p0, 3 * (c2 - 2 * c1 + p0), 3 * (c1 - p0)
    best, bi = 0.0, 1
    for i in range(1, len(pts) - 1):
        t = u[i]
        e = ((a * t + b) * t + c) * t + p0 - pts[i]
        e = e.real * e.real + e.imag * e.imag
        if mv and mv[i]:
            e = (math.sqrt(e) + mv[i]) ** 2
        if e > best:
            best, bi = e, i
    return best, bi


def _reparam(pts, u, p0, c1, c2, p3):
    a, b, c = p3 - 3 * c2 + 3 * c1 - p0, 3 * (c2 - 2 * c1 + p0), 3 * (c1 - p0)
    out = list(u)
    for i in range(1, len(pts) - 1):
        t = u[i]
        e = ((a * t + b) * t + c) * t + p0 - pts[i]
        d1 = (3 * a * t + 2 * b) * t + c
        d2 = 6 * a * t + 2 * b
        den = _dot(d1, d1) + _dot(e, d2)
        if abs(den) > 1e-12:
            out[i] = min(1.0, max(0.0, t - _dot(e, d1) / den))
    return out


def _one(raw, k0, k3, t0, t1, c0, c1, g0=None, g1=None):
    """One line or cubic from integer knot k0 to k3 following the samples raw (raw[0], raw[-1] are
    the knots before rounding), or the index of the worst sample if none fits.
    t0, t1: unit travel directions at the ends. c0, c1: that end is a corner (free direction).
    g0, g1: integer vectors along t0, t1 where the handle should be a multiple of one (_lattice).
    The samples are shifted by the knots' rounding offsets, blended along the piece, so TOL
    measures shape and not the grid; TOL_TRUE then caps the real distance."""
    n = len(raw)
    pts, mv = raw, None
    if type(raw[0]) is tuple:  # (sample, distance softening already moved it)
        pts, mv = [p for p, _ in raw], [m for _, m in raw]
    chord = k3 - k0
    u, s = [0.0], 0.0
    for i in range(1, n):
        s += abs(pts[i] - pts[i - 1])
        u.append(s)
    u = [x / s for x in u] if s else u
    d0, d3 = k0 - pts[0], k3 - pts[-1]
    P = [p + d0 + (d3 - d0) * x for p, x in zip(pts, u)]
    if chord:
        l = abs(chord)
        if (all(abs(_cross(p - k0, chord)) <= EPS_LINE * l for p in P[1:-1])
                and (c0 or _ang(t0, chord) < 0.035) and (c1 or _ang(t1, chord) < 0.035)):
            return (k0, k3)
    if n == 2:
        l = abs(chord)
        return (k0, k3) if l < 2 else (k0, _handle(k0, t0, l / 3, 2.0, g0), _handle(k3, -t1, l / 3, 2.0, g1 and -g1), k3)
    tol2, m = TOL * TOL, n // 2
    # a knot the grid moved by up to 0.71 drags the curve near it along: leave room for that
    cap = max(TOL_TRUE, min(max(abs(d0), abs(d3)) + 0.25, 0.97))
    for it in range(4):
        a0, a1 = _lsq(P, u, t0, t1)
        if a0 > 0.6 * s or a1 > 0.6 * s:
            break  # runaway handles: a loop, not a fit
        h1, h2 = k0 + a0 * t0, k3 - a1 * t1
        e, m = _maxerr(P, u, k0, h1, h2, k3)
        if e <= tol2:
            # a stubby handle cannot hold its direction on the grid: try a longer one first,
            # and let handles grow a little to reach a collinear grid point
            lo = min(4.0, s / 5)
            for b0, b1, reach, lat in ((max(a0, lo), max(a1, lo), 8.0, 1), (a0, a1, 8.0, 0), (a0, a1, 2.0, 0)):
                h1, h2 = _handle(k0, t0, b0, reach, lat and g0), _handle(k3, -t1, b1, reach, lat and g1 and -g1)
                e, m = _maxerr(P, u, k0, h1, h2, k3)
                if e <= TOL_SNAP * TOL_SNAP:
                    # against the unshifted outline, plus what softening moved
                    e, m = _maxerr(pts, u, k0, h1, h2, k3, mv)
                    if e <= cap * cap or n <= 3:
                        return (k0, h1, h2, k3)
            break
        if e > 25 * tol2:
            break
        u = _reparam(P, u, k0, h1, h2, k3)
    return min(max(m, 1), n - 2)


def _fit(raw, k0, k3, t0, t1, c0, c1, snap, out, g0=None, g1=None):
    """Schneider: fit one piece, else split at the worst sample (new smooth knot) and recurse.
    Appends [segment, raw, k0, k3, t0, t1, c0, c1, g0, g1] entries to out."""
    if k0 == k3 and len(raw) <= 3:
        return
    seg = _one(raw, k0, k3, t0, t1, c0, c1, g0, g1)
    if type(seg) is tuple:
        out.append([seg, raw, k0, k3, t0, t1, c0, c1, g0, g1])
        return
    tup = type(raw[0]) is tuple
    pts = [p[0] for p in raw] if tup else raw
    n = len(pts)
    # The worst sample sits right at an end: the outline has a faint bend where it meets that
    # knot. Splitting there leaves a stub of a segment, so let that end take the outline's own
    # direction instead (the bend stays, as small as it was).
    if abs(pts[-1] - pts[0]) > 12:
        for end in (0, -1):
            if abs(pts[seg] - pts[end]) < 6 and not (c1 if end else c0):
                j = 1 if end == 0 else n - 2
                while 0 < j < n - 1 and abs(pts[j] - pts[end]) < 3:
                    j += 1 if end == 0 else -1
                t = _unit(pts[j] - pts[end]) * (-1 if end else 1)
                a = (t0, t, c0, True, g0, None) if end else (t, t1, True, c1, None, g1)
                alt = _one(raw, k0, k3, *a)
                if type(alt) is tuple:
                    out.append([alt, raw, k0, k3, *a])
                    return
    # split near the worst sample, at the spot where the outline passes closest to a grid point
    best = None
    for j in range(max(1, seg - 2), min(n - 2, seg + 2) + 1):
        for f in ((0.0, 0.25, 0.5, 0.75) if j < n - 2 else (0.0,)):
            z = pts[j] + (pts[j + 1] - pts[j]) * f
            sc = abs(snap(z) - z) + 0.05 * abs(j + f - seg)
            if best is None or sc < best[0]:
                best = (sc, j, f, z)
    _, m, f, z = best
    lo, hi = m, m + 1
    while lo > 0 and abs(pts[lo] - z) < 1.5:
        lo -= 1
    while hi < n - 1 and abs(pts[hi] - z) < 1.5:
        hi += 1
    k, t = snap(z), _unit(pts[hi] - pts[lo])
    left, right = raw[:m + 1], raw[m:]
    if f:
        zz = (z, max(raw[m][1], raw[m + 1][1])) if tup else z
        left, right = raw[:m + 1] + [zz], [zz] + raw[m + 1:]
    g = _lattice(t)
    if g:
        t = _unit(g)
    mark = len(out)
    _fit(left, k0, k, t0, t, c0, False, snap, out, g0, g)
    last = out[-1][0] if len(out) > mark else ()
    if len(last) == 4 and last[2] != k and abs(_cross(k - last[2], t)) > 1e-9:
        t, g = _unit(k - last[2]), _prim(k - last[2])  # follow the handle the grid actually gave
    _fit(right, k, k3, t, t1, False, c1, snap, out, g, g1)


def _merge(ents):
    """Bottom-up pass over one piece's entries: drop split knots a single segment can span."""
    i = 0
    while i < len(ents) - 1:
        a, b = ents[i], ents[i + 1]
        raw = a[1] + b[1][1:]
        seg = _one(raw, a[2], b[3], a[4], b[5], a[6], b[7], a[8], b[9]) if a[2] != b[3] else 0
        if type(seg) is tuple:
            ents[i:i + 2] = [[seg, raw, a[2], b[3], a[4], b[5], a[6], b[7], a[8], b[9]]]
            i = max(i - 1, 0)
        else:
            i += 1
    return ents


# ---------- one contour ----------

def _refit(segs, snap, onb):
    """Cleaned contour -> refit segments with integer points (None: nothing left)."""
    segs = _prep(segs, onb)
    D, lines = _flat(segs)
    if len(D) < 3:
        return None
    D, lines, moved = _soften(D, lines)
    n = len(D)
    turn, L = _turns(D)
    kind = dict.fromkeys(_corners(turn, L), "c")  # D index -> c(orner) | t(angent to a line) | x | y

    def curv(i, fwd):
        return abs(_window(turn, L, i, 8.0, fwd, not fwd) - turn[i]) / 8.0

    prim = {}  # start index -> end index of each line kept as a line
    tdir = {}  # knot -> fixed travel direction (the outer ends of a faintly bent run of lines)
    into = {}  # smooth line-end knot -> (unit direction into its line, line length)
    lstart, lend = {l[0] for l in lines}, {l[1] % n for l in lines}
    for i0, i1, a, b in lines:
        i1 %= n
        l = abs(b - a)
        if onb(a, b):
            kind[i0] = kind[i1] = "c"
            prim[i0] = i1
            continue
        if l < LMIN:
            continue
        soft0, soft1 = i0 in lend and kind.get(i0) != "c", i1 in lstart and kind.get(i1) != "c"
        gentle = l <= LMAX and kind.get(i0) != "c" and kind.get(i1) != "c" and l * l * max(curv(i0, False), curv(i1, True)) / 8 < ABSORB
        if not soft0 and not soft1:
            if not gentle:  # else: a flat spot inside a gentle curve, the fit absorbs it
                prim[i0] = i1
                for i, d in ((i0, b - a), (i1, a - b)):
                    if i not in kind:
                        into[i] = (_unit(d), l)
            continue
        # part of a faintly bent run of lines (a tapered stem side): curve data, but where the
        # run meets a real curve the knot and its direction are kept
        for i, soft in ((i0, soft0), (i1, soft1)):
            if not soft and not gentle and i not in kind:
                kind[i], tdir[i] = "s", _unit(b - a)
                into[i] = (_unit(b - a) if i == i0 else _unit(a - b), l)
    for i0, i1 in prim.items():
        kind.setdefault(i0, "t")
        kind.setdefault(i1, "t")
    if not kind:
        kind[min(range(n), key=lambda i: D[i].imag)] = "y"

    S = [0.0]
    for l in L:
        S.append(S[-1] + l)
    ks = sorted(kind)
    for a, b in zip(ks, ks[1:] + [ks[0] + n]):
        if prim.get(a) == b % n:
            continue
        idx = list(range(a, b + 1))
        arc = [S[k] if k <= n else S[k - n] + S[n] for k in idx]
        found = sorted((k, axis) for axis in "xy"
                       for k in _extrema([D[j % n].real if axis == "x" else D[j % n].imag for j in idx]))
        last = arc[0]
        for k, axis in found:  # none within XGAP of another knot
            if arc[k] - last >= XGAP and arc[-1] - arc[k] >= XGAP:
                kind.setdefault(idx[k] % n, axis)
                last = arc[k]
    ks = sorted(kind)
    if DEBUG is not None:
        DEBUG.append([(D[i], kind[i]) for i in ks])

    # a smooth knot at a line end may slide up to 3 units into the line, to where the line passes
    # closest to a grid point: the curve next to it then does not inherit a rounding offset
    ext = {}
    for i, (d, l) in into.items():
        if kind[i] in "ts":
            z = min((D[i] + d * (0.25 * j) for j in range(1, int(min(3.0, 0.3 * l) * 4) + 1)),
                    key=lambda z: abs(snap(z) - z), default=D[i])
            if abs(snap(z) - z) < abs(snap(D[i]) - D[i]) - 0.05:
                ext[i] = (z, _dot(d, D[(i + 1) % n] - D[i]) > 0)  # True: the line lies after i
    K = {i: snap(ext[i][0] if i in ext else D[i]) for i in ks}
    for i0, i1 in prim.items():  # near-vertical / near-horizontal lines become exact
        d = D[i1] - D[i0]
        if abs(d.real) <= 0.5 and K[i0].real != K[i1].real:
            x = K[i0].real if abs(D[i0].real - K[i0].real) < abs(D[i1].real - K[i1].real) else K[i1].real
            K[i0], K[i1] = complex(x, K[i0].imag), complex(x, K[i1].imag)
        if abs(d.imag) <= 0.5 and K[i0].imag != K[i1].imag:
            y = K[i0].imag if abs(D[i0].imag - K[i0].imag) < abs(D[i1].imag - K[i1].imag) else K[i1].imag
            K[i0], K[i1] = complex(K[i0].real, y), complex(K[i1].real, y)
    ends = {i1: i0 for i0, i1 in prim.items()}

    def chord(i, step):
        j, d = i, 0.0
        while d < 1.5:
            j = (j + step) % n
            d += L[j if step < 0 else (j - 1) % n]
            if j == i:
                break
        return (D[j] - D[i]) * step

    def tangent(i, leaving):
        k, c = kind[i], chord(i, 1 if leaving else -1)
        if k == "s":
            return tdir[i], None
        if k == "x":
            return (1j if c.imag > 0 else -1j), None
        if k == "y":
            return (1 + 0j if c.real > 0 else -1 + 0j), None
        if k == "t":
            d = K[i] - K[ends[i]] if leaving and i in ends else K[prim[i]] - K[i] if not leaving and i in prim else 0
            if d:
                return _unit(d), _prim(d)
        return _unit(c), None

    out = []
    for a, b in zip(ks, ks[1:] + [ks[0]]):
        if prim.get(a) == b:
            if K[a] != K[b]:
                out.append((K[a], K[b]))
            continue
        rng = range(a, (b if b > a else b + n) + 1)
        pts = [D[k % n] for k in rng]
        if a in ext:
            pts[:1] = [ext[a][0]] if ext[a][1] else [ext[a][0], pts[0]]
        if b in ext:
            pts[-1:] = [pts[-1], ext[b][0]] if ext[b][1] else [ext[b][0]]
        if moved:
            mv = [moved.get(k % n, 0.0) for k in rng]
            mv = [0.0] * (len(pts) - len(mv)) + mv if len(pts) > len(mv) and a in ext and not ext[a][1] else mv + [0.0] * (len(pts) - len(mv))
            pts = list(zip(pts, mv))
        ents = []
        (t0, g0), (t1, g1) = tangent(a, True), tangent(b, False)
        _fit(pts, K[a], K[b], t0, t1, kind[a] == "c", kind[b] == "c", snap, ents, g0, g1)
        out += [e[0] for e in _merge(ents)]
    return out if len(out) > 1 or (out and len(out[0]) == 4) else None


# ---------- verification ----------

def _poly(segs):
    return _flat(segs)[0]


def _grid(polys, cell=8.0, pad=2.0):
    g = {}
    for P in polys:
        a = P[-1] if P else 0
        for b in P:
            x0, x1 = (a.real, b.real) if a.real < b.real else (b.real, a.real)
            y0, y1 = (a.imag, b.imag) if a.imag < b.imag else (b.imag, a.imag)
            e = (a, b - a, _dot(b - a, b - a))
            for cx in range(int((x0 - pad) // cell), int((x1 + pad) // cell) + 1):
                for cy in range(int((y0 - pad) // cell), int((y1 + pad) // cell) + 1):
                    g.setdefault((cx, cy), []).append(e)
            a = b
    return g


def _far(polys, g, cell=8.0):
    """Max distance from the vertices of polys to the edges in grid g (9.9 = beyond the grid pad)."""
    worst = 0.0
    for P in polys:
        for z in P:
            best = 98.0
            for a, ab, l2 in g.get((int(z.real // cell), int(z.imag // cell)), ()):
                w = z - a
                t = _dot(w, ab) / l2 if l2 else 0.0
                w -= ab * (0.0 if t < 0 else 1.0 if t > 1 else t)
                d = w.real * w.real + w.imag * w.imag
                if d < best:
                    best = d
            if best > worst:
                worst = best
    return math.sqrt(worst)


def deviation(a, b):
    """Symmetric boundary distance between two outlines (lists of contours of segments, or Paths)."""
    pa, pb = ([_poly(c) for c in (segments(x) if isinstance(x, Path) else x)] for x in (a, b))
    return max(_far(pa, _grid(pb)), _far(pb, _grid(pa)))


def _xor(a, b):
    """XOR area of two cleaned paths (the net area of a skia XOR result is unreliable).
    Skia sometimes botches one op on near-identical outlines, so the smaller of two routes wins."""
    x = abs(a.area) + abs(b.area) - 2 * abs(pathops.op(a, b, PathOp.INTERSECTION).area)
    if x > MAX_XOR * abs(a.area):
        x = min(x, abs(pathops.op(a, b, PathOp.DIFFERENCE).area) + abs(pathops.op(b, a, PathOp.DIFFERENCE).area))
    for dx, dy in ((0.011, 0.007), (-0.009, 0.013)):  # a hair off, no edge lies on another (Slab Bold н: 0.6 of its area)
        if x <= MAX_XOR * abs(a.area):
            break
        c = translate(b, dx, dy)
        for o in (lambda: abs(a.area) + abs(c.area) - 2 * abs(pathops.op(a, c, PathOp.INTERSECTION).area),
                  lambda: abs(pathops.op(a, c, PathOp.DIFFERENCE).area) + abs(pathops.op(c, a, PathOp.DIFFERENCE).area)):
            try:
                x = min(x, abs(o()))
            except pathops.PathOpsError:
                pass
    return abs(x)


def _signs(p):
    cs = [c.clockwise for c in p.contours if abs(c.area) >= MIN_AREA]
    return len(cs), sum(cs)


def check(src, out, src_polys=None):
    """Compare a polished Path with its (cleaned) source. -> (ok, info)"""
    info = {}
    try:
        co = clean(out)
        info["xor"] = _xor(src, co) / max(abs(src.area), 1.0)
        info["counters"] = _signs(co) == _signs(src)
    except pathops.PathOpsError:
        return False, info
    b0, b1 = bounds(src), bounds(out)
    info["bounds"] = max(abs(x - y) for x, y in zip(b0, b1))
    pa = src_polys or [_poly(c) for c in segments(src)]
    pb = [_poly(c) for c in segments(out)]
    info["dev"] = max(_far(pa, _grid(pb)), _far(pb, _grid(pa)))
    per = sum(abs(b - a) for P in pa for a, b in zip(P, P[1:] + P[:1]))
    ok = info["xor"] <= MAX_XOR + GRID * per / max(abs(src.area), 1.0) and info["counters"] and info["bounds"] <= MAX_BOUNDS and info["dev"] <= MAX_DEV
    return ok, info


# ---------- public ----------

def polish_path(p, exact=False, adv=None, report=None):
    """Polished copy of p. exact=True: clean and round only. adv: the glyph advance (pins x = adv).
    report (dict): gets how = refit | retried | exact | asis | fallback | kept, and dev for refits."""
    rep = {} if report is None else report
    if is_empty(p):
        return p
    try:
        q = clean(p)
        if any(abs(c.area) < MIN_AREA for c in q.contours):
            r = Path()
            for c in q.contours:
                if abs(c.area) >= MIN_AREA:
                    c.draw(r.getPen())
            q = r
        sound = abs(pathops.op(p, q, PathOp.DIFFERENCE).area) + abs(pathops.op(q, p, PathOp.DIFFERENCE).area) <= MAX_XOR * max(abs(q.area), 1.0)
    except pathops.PathOpsError:
        sound = False
    if not sound:  # skia could not clean it: leave the glyph alone
        rep["how"] = "kept"
        return p
    snap, src = _snapper(adv), segments(q)
    raw = segments(p)
    if (all(z == snap(z) for c in raw for s in c for z in s) and abs(abs(p.area) - abs(q.area)) < 0.01
            and _signs(p) == _signs(q)):
        rep["how"] = "asis"  # on the grid, no overlaps, winding right (drawn or already polished): a fixed point
        return p
    if exact:
        rep["how"] = "exact"
        return _build(_rounded(src, snap))
    onb = _on_boundary(adv)
    global TOL, TOL_SNAP, TOL_TRUE
    keep = TOL, TOL_SNAP, TOL_TRUE
    try:
        for k in (1.0, 0.6):  # a glyph that fails verification gets one tighter fit before giving up
            TOL, TOL_SNAP, TOL_TRUE = keep[0] * k, keep[1] * k, keep[2] * (0.6 + 0.4 * k)
            fitted = [_refit(s, snap, onb) for s in src]
            ok, info = check(q, _build(fitted)) if all(fitted) else (False, {})
            if ok:
                rep.update(how="refit" if k == 1 else "retried", dev=info["dev"])
                return _build(fitted)
    finally:
        TOL, TOL_SNAP, TOL_TRUE = keep
    rep.update(how="fallback", info=info)
    return _build(_rounded(src, snap))


def exact_names(gs):
    """Glyphs that must keep their outline: S3 exempt unicodes and their unencoded variants."""
    def ex(g):
        return any(a <= u <= b for u in g.unicodes for a, b in EXEMPT_RANGES)
    out = set()
    for n, g in gs.items():
        base = n.split(".")[0]
        if ex(g) or (not g.unicodes and base != n and base in gs and ex(gs[base])):
            out.add(n)
    return out


def _replay(rec):
    p = Path()
    pen = p.getPen()
    for verb, args in rec:
        getattr(pen, verb)(*args)
    return p


def _job(batch):
    """Worker: [(name, pen recording, exact, adv)] -> [(name, polished recording, report)]."""
    out = []
    for name, rec, exact, adv in batch:
        rep = {}
        pen = RecordingPen()
        polish_path(_replay(rec), exact, adv, rep).draw(pen)
        rep.pop("info", None)
        out.append((name, pen.value, rep))
    return out


def polish(gs, jobs=None):
    """New GlyphSet with every outline polished; the input is not touched.
    Counts, fallback names and timing land in STATS. jobs: worker processes (default: up to 8)."""
    t = time.time()
    exact = exact_names(gs)
    work = []
    for n, g in gs.items():
        if not is_empty(g.path):
            pen = RecordingPen()
            g.path.draw(pen)
            work.append((n, pen.value, n in exact, g.adv))
    jobs = min(8, os.cpu_count() or 1) if jobs is None else jobs
    batches = [work[i::jobs * 8] for i in range(jobs * 8)]  # interleaved: heavy glyphs cluster by name
    if jobs > 1:
        # The build's segmentation faults were the cyclic garbage collector running in these forked
        # workers (8 of 9 recorded: "Garbage-collecting" under _grid). Frozen, what the parent holds
        # (every glyph set of the style, as skia paths) is out of the workers' collections: they
        # only ever collect what they made themselves.
        gc.freeze()
        try:
            with multiprocessing.get_context("fork").Pool(jobs) as pool:
                done = pool.map(_job, batches)
        finally:
            gc.unfreeze()
    else:
        done = map(_job, batches)
    res = {name: (rec, rep) for batch in done for name, rec, rep in batch}
    STATS.clear()
    STATS.update(refit=0, retried=0, exact=0, asis=0, fallback=0, kept=0, max_dev=0.0, fallback_names=[], kept_names=[])
    for n, (rec, rep) in res.items():
        STATS[rep["how"]] += 1
        STATS["max_dev"] = max(STATS["max_dev"], rep.get("dev", 0.0))
        if rep["how"] in ("fallback", "kept"):
            STATS[rep["how"] + "_names"].append(n)
    out = gs.mapped(lambda g: g.with_(path=_replay(res[g.name][0])) if g.name in res and res[g.name][1]["how"] != "kept" else g)
    STATS["seconds"] = round(time.time() - t, 1)
    return out


# ---------- measurement ----------

def stats(p):
    """Outline roughness: points (CFF style: 1 per line, 3 per curve), nodes, segments < 2 units,
    kinks (joins turning 3-35 degrees)."""
    pts = nodes = short = kinks = 0
    for segs in segments(p):
        n = len(segs)
        for i, s in enumerate(segs):
            nodes += 1
            pts += len(s) - 1
            short += abs(s[-1] - s[0]) < 2 and (len(s) == 2 or abs(s[1] - s[0]) + abs(s[2] - s[1]) + abs(s[3] - s[2]) < 2)
            nx = segs[(i + 1) % n]
            tin = next((s[-1] - z for z in reversed(s[:-1]) if abs(s[-1] - z) > 1e-6), 0)
            tout = next((z - nx[0] for z in nx[1:] if abs(z - nx[0]) > 1e-6), 0)
            kinks += 3 <= math.degrees(_ang(tin, tout)) <= 35
    return {"points": pts, "nodes": nodes, "short": short, "kinks": kinks}


# ---------- self-check and proofs: uv run python -m pipeline.polish ----------

PROOF_CHARS = "oeasgnR&8@"
PROOF_EXTRA = ["beta", "uni0436", "f_i.liga.ss10", "equal_equal_equal.liga"]  # Greek, Cyrillic, ligatures


def proof_svg(pairs, scale=0.3, per_row=5):
    """Before/after outlines with on-curve points (red) and handles (orange). pairs: [(label, before, after, adv)]."""
    cw, ch = int(1100 * scale), int(1350 * scale)
    rows = -(-len(pairs) // per_row)
    parts = []
    for i, (label, a, b, adv) in enumerate(pairs):
        for half, p in enumerate((a, b)):
            st, d, dots, offs = stats(p), [], [], []
            for c in segments(p):
                d.append(f"M{c[0][0].real:.1f},{-c[0][0].imag:.1f}")
                for s in c:
                    d.append(("L" if len(s) == 2 else "C") + " ".join(f"{z.real:.1f},{-z.imag:.1f}" for z in s[1:]))
                    dots.append(s[-1])
                    offs += [(s[0], s[1]), (s[3], s[2])] if len(s) == 4 else []
                d.append("Z")
            x = (i % per_row) * cw + 20 + max(0, -bounds(p)[0]) * scale
            y = (i // per_row) * 2 * ch + half * ch
            g = f'<g transform="translate({x:.0f},{y + int(1000 * scale)}) scale({scale})">'
            g += f'<path d="{"".join(d)}" fill="#dde6f5" stroke="#123" stroke-width="{1 / scale:.1f}"/>'
            g += "".join(f'<line x1="{k.real}" y1="{-k.imag}" x2="{h.real}" y2="{-h.imag}" stroke="#e08a00" stroke-width="{0.7 / scale:.1f}"/>'
                         f'<circle cx="{h.real}" cy="{-h.imag}" r="{1.3 / scale:.1f}" fill="#e08a00"/>' for k, h in offs)
            g += "".join(f'<circle cx="{z.real:.1f}" cy="{-z.imag:.1f}" r="{2.2 / scale:.1f}" fill="#d01030"/>' for z in dots) + "</g>"
            g += (f'<text x="{(i % per_row) * cw + 6}" y="{y + 16}" font-size="12" font-family="monospace">{label} '
                  f'{"after" if half else "before"}: {st["nodes"]} nodes, {st["points"]} pts, short {st["short"]}, kinks {st["kinks"]}</text>')
            parts.append(g)
    w, h = per_row * cw, rows * 2 * ch
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<rect width="100%" height="100%" fill="white"/>{"".join(parts)}</svg>')


def table(before, after):
    """Totals over two GlyphSets: {metric: (before, after)}."""
    tot = {k: [0, 0] for k in ("points", "nodes", "short", "kinks")}
    for n in before:
        for i, g in enumerate((before[n], after[n])):
            for k, v in stats(g.path).items():
                tot[k][i] += v
    return tot


def _main():
    import shutil
    import subprocess

    from . import family
    from .proof import PROOFS
    out = PROOFS / "polish"
    out.mkdir(parents=True, exist_ok=True)
    lines = []
    for fam, weight, italic in (("Sans", "Regular", False), ("Dyslexic", "Bold", False), ("Mono", "Regular", False), ("Serif", "Regular", True)):
        gs = family.build(fam, weight, italic)
        ps = polish(gs)
        st = dict(STATS)
        ng = sum(not is_empty(g.path) for g in gs.values())
        lines.append(f"{fam} {weight}{' Italic' if italic else ''}: {len(gs)} glyphs ({ng} with outlines), {st['seconds']} s; "
                     f"refit {st['refit'] + st['retried']} (tighter retry {st['retried']}), exact {st['exact']}, as is {st['asis']}, "
                     f"clean-only fallback {st['fallback']}, kept {st['kept']}, max deviation {st['max_dev']:.2f}")
        for k, (a, b) in table(gs, ps).items():
            lines.append(f"  {k:7s} {a:7d} -> {b:7d}  ({100 * (1 - b / max(a, 1)):.0f}% less)  per glyph {a / ng:.1f} -> {b / ng:.1f}")
        lines.append(f"  fallback: {' '.join(st['fallback_names'])}")
        if (fam, weight) in (("Sans", "Regular"), ("Dyslexic", "Bold")):
            cm = gs.by_unicode()
            names = [cm[ord(c)] for c in PROOF_CHARS if ord(c) in cm] + [n for n in PROOF_EXTRA if n in gs]
            svg = out / f"{fam.lower()}-{weight.lower()}.svg"
            svg.write_text(proof_svg([(n, gs[n].path, ps[n].path, gs[n].adv) for n in names]))
            if shutil.which("rsvg-convert"):
                subprocess.run(["rsvg-convert", str(svg), "-o", str(svg.with_suffix(".png"))], check=False)
    (out / "selfcheck.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    _main()
