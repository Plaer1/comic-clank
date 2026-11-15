"""Point-compatible masters: the Light, Regular and Bold outlines of one family and slant redrawn
with one structure, so a variable font can interpolate them.

  from pipeline.compat import compatible
  sets = compatible({"Light": gs_l, "Regular": gs_r, "Bold": gs_b})   # new GlyphSets; inputs untouched

Regular is the reference and keeps its own points wherever the other masters allow. Per glyph:
1. match the contours of each master to Regular's (same direction, place and size in the glyph box).
2. per contour, align each master's nodes with Regular's (dynamic programming on place in the
   contour box and travel direction, cyclic). Nodes matched in every master are the first knots.
3. between two knots every master must give one segment. A master whose stretch is one of its own
   segments keeps it. Regular's other nodes become knots in every master (at the matched node, else
   at the same share of the stretch, snapped to a node nearby). A master with extra nodes gets one
   segment fitted through them (polish's fitter, same tolerances); where that misses, or at a
   corner, its node becomes a knot in every master.
4. a stretch that is a line in one master and a curve in another becomes a curve in all.
5. checks per master: boundary deviation from the old outline <= MAX_DEV, same topology; per pair
   of neighbours: the outline interpolated at wght 350, 500, 600 keeps the topology and does not
   cross itself. A master that fails (or whose contours do not match Regular's) is dropped from
   the alignment and REBUILT from Regular's outline: every point pushed along its normal until
   the ink area matches the master's own, centred on the master's box. That is a fallback: the
   master's own drawing is replaced. It is listed in REPORT, never silent.

Before all that every outline gets what the compile does anyway (pipeline/dust.py): points rounded,
zero-length segments and dust contours dropped. Afterwards a master may hold zero-length curves:
where the others have a stretch and it has none (two knots on one grid point). They keep the
structure equal. NOTHING AFTER THIS STAGE MAY DROP THEM from one master alone (DustFilter does).

REPORT (filled by compatible()): name -> {how: empty | same | aligned | incompatible | fallback,
dev: {master: units}, why: {master: reason}, rebuilt: {master: share of the area-matching offset
kept}, points: (Regular segments before, after), collapsed: {master: zero-length curves}, dust: {master:
dust contours dropped}}.

ALTERNATES (filled by compatible()): for every incompatible glyph, how it can still vary without a
master being bent. name -> [{masters, range, paths}], lightest first: the masters are split into runs
of neighbours that do share a structure; `paths` gives ALL masters an outline with that run's
structure (a master outside the run holds the outline of the run's nearest master, so the drawing
stands still outside its run); `range` is the wght range (lo, hi) where this drawing is the one to
show: from halfway to the run before to halfway to the run after. The build gives the glyph the
drawing of the run with Regular and makes one alternate glyph per other run, swapped in over its
range by designspace rules (rvrn/FeatureVariations). At every master the glyph is then exactly that
master's drawing, it interpolates inside a run and switches halfway between two runs.

Self-check on the built UFOs: `uv run python -m pipeline.compat [Family ...] [--italic] [--rebuild] [--sheet out.svg]`.
"""
import bisect
import math
import multiprocessing
import os
import sys
import time
from itertools import permutations

import pathops
from fontTools.pens.recordingPen import RecordingPen

from . import config as C
from . import polish as P
from . import topology
from .geom import Path, bounds
from .glyphs import G, GlyphSet

REF = "Regular"
STEPS = (350, 450, 550, 650)    # wght values the interpolation check looks at (between neighbouring masters)
MAX_DEV = 1.5                   # boundary deviation of a master from its old outline
MAX_SELF = 0.005                # removing overlaps may change the ink area by this share: more is a self-crossing
CORNER = math.radians(20)       # a node turning more than this is a corner: always a knot
ANG = 40.0                      # node matching: units of distance one radian of direction mismatch costs
T_REL, T_MIN, T_MAX = 0.12, 15.0, 60.0  # node matching: worst cost of a match, as a share of the contour diagonal
SNAP_REF, SNAP = 0.1, 0.25      # a knot lands on a node this close (share of the stretch): for Regular's nodes, others
SNAP_MIN = 2.0
EPS = 0.05
FIT = float(os.environ.get('COMPAT_FIT', 0.5))  # polish's fit tolerances times this, where a master's extra nodes are fitted over
PART = 0.5                      # a cut segment's tidy handles may move it this far; else its points are just rounded
REPORT = {}
ALTERNATES = {}
STATS = {}


class _Fail(Exception):
    def __init__(self, why, master=None):
        super().__init__(why)
        self.why, self.master = why, master


def _bez(s, t):
    u = 1 - t
    return u * u * u * s[0] + 3 * u * u * t * s[1] + 3 * u * t * t * s[2] + t * t * t * s[3]


def _at(s, t):
    return s[0] + (s[1] - s[0]) * t if len(s) == 2 else _bez(s, t)


def _part(s, ta, tb, k0, k3, g0, g1):
    """Segment s between parameters ta and tb, on the grid from knot k0 to knot k3. A cut cubic is still
    a cubic, so nothing is fitted: its points are rounded, handles kept in line (g0, g1) when that stays close."""
    if len(s) == 2:
        return (k0, k3)
    lerp = lambda a, b, t: a + (b - a) * t  # noqa: E731

    def cut(p, t):  # (left, right) of cubic p at t
        a, b, c = lerp(p[0], p[1], t), lerp(p[1], p[2], t), lerp(p[2], p[3], t)
        d, e = lerp(a, b, t), lerp(b, c, t)
        m = lerp(d, e, t)
        return (p[0], a, d, m), (m, e, c, p[3])
    e = cut(s, tb)[0] if tb < 1 else s
    e = cut(e, ta / tb)[1] if ta > 0 else e
    d0, d1 = e[1] - e[0], e[2] - e[3]
    cands = []
    for lat in (1, 0):
        cands.append((k0, P._handle(k0, P._unit(d0), abs(d0), 2.0, lat and g0) if d0 else k0,
                      P._handle(k3, P._unit(d1), abs(d1), 2.0, lat and g1 and -g1) if d1 else k3, k3))
    cands.append((k0, _round(e[1] + k0 - e[0]), _round(e[2] + k3 - e[3]), k3))
    err = lambda c: max(abs(_bez(c, j / 8) - _bez(e, j / 8)) for j in range(1, 8))  # noqa: E731
    return next((c for c in cands if err(c) <= PART), None) or min(cands, key=err)


def _dir_out(s):
    return next((P._unit(z - s[0]) for z in s[1:] if z != s[0]), 0j)


def _dir_in(s):
    return next((P._unit(s[-1] - z) for z in reversed(s[:-1]) if z != s[-1]), 0j)


def _round(z):
    return complex(math.floor(z.real + 0.5), math.floor(z.imag + 0.5))


class _C:
    """One closed contour: its segments, a sample polyline with arc lengths, and its nodes.
    A knot is (arc position, node index or None); arcs run from the first knot to that knot + perimeter."""

    def __init__(self, segs):
        self.segs, self.n = segs, len(segs)
        D, at, par = [], [], []  # par: (segment, t) of every sample
        for i, s in enumerate(segs):
            at.append(len(D))
            ts = [j / k for k in [max(1, math.ceil(abs(s[1] - s[0]) / P.STEP))] for j in range(k)] if len(s) == 2 else P._cubic_ts(s)
            D += [_at(s, t) for t in ts]
            par += [(i, t) for t in ts]
        S = [0.0]
        for k in range(len(D)):
            S.append(S[-1] + abs(D[(k + 1) % len(D)] - D[k]))
        self.D, self.S, self.per, self.par = D, S, S[-1], par
        self.pos = [S[k] for k in at]
        if self.per < 1 or any(b <= a for a, b in zip(self.pos, self.pos[1:] + [self.per])):
            raise _Fail("degenerate segment")
        self.tin = [_dir_in(segs[i - 1]) for i in range(self.n)]
        self.tout = [_dir_out(s) for s in segs]
        self.corner = [P._ang(a, b) > CORNER for a, b in zip(self.tin, self.tout)]
        xs, ys = [z.real for z in D], [z.imag for z in D]
        self.box = (min(xs), min(ys), max(xs), max(ys))
        self.area = sum(P._cross(D[k - 1], D[k]) for k in range(len(D))) / 2

    def pt(self, a):
        a %= self.per
        k = min(bisect.bisect_right(self.S, a) - 1, len(self.D) - 1)
        l = self.S[k + 1] - self.S[k]
        return self.D[k] + (self.D[(k + 1) % len(self.D)] - self.D[k]) * ((a - self.S[k]) / l if l else 0.0)

    def param(self, a):
        """(segment, t) at arc a."""
        a %= self.per
        k = min(bisect.bisect_right(self.S, a) - 1, len(self.D) - 1)
        i, t0 = self.par[k]
        t1 = self.par[k + 1][1] if k + 1 < len(self.D) and self.par[k + 1][0] == i else 1.0
        l = self.S[k + 1] - self.S[k]
        return i, t0 + (t1 - t0) * ((a - self.S[k]) / l if l else 0.0)

    def kp(self, knot):
        """The knot's point on the integer grid."""
        if knot[1] is not None:
            return self.segs[knot[1]][0]
        i, t = self.param(knot[0])
        return _round(_at(self.segs[i], t))

    def samples(self, a, b):
        """Arcs and points of the outline from arc a to arc b (a < b <= a + perimeter)."""
        nd = len(self.D)
        a0 = a % self.per
        off = a - a0
        k = bisect.bisect_right(self.S, a0 + EPS, 0, nd)
        arcs, pts = [a], [self.pt(a)]
        while True:
            s = self.S[k % nd] + self.per * (k // nd) + off
            if s >= b - EPS:
                break
            arcs.append(s)
            pts.append(self.D[k % nd])
            k += 1
        return arcs + [b], pts + [self.pt(b)]

    def inside(self, a, b):
        """Nodes strictly between arcs a and b, as knots in outline order."""
        out = [(p + w, i) for w in (0.0, self.per) for i, p in enumerate(self.pos) if a + 1e-9 < p + w < b - 1e-9]
        return sorted(out)

    def free(self, t, a, b):
        """A knot that is no node, near arc t inside (a, b): where the outline passes closest to a grid point."""
        m = min(1.0, 0.25 * (b - a))
        t = min(max(t, a + m), b - m)
        cand = [t + 0.25 * k for k in range(-4, 5) if a + m <= t + 0.25 * k <= b - m] or [t]

        def off(x):
            z = self.pt(x)
            return abs(_round(z) - z) + 0.02 * abs(x - t)
        return (min(cand, key=off), None)

    def clear(self, k, ka, kb):
        """Knot k, moved if it would round onto the grid point of knot ka or kb and there is room."""
        ends = (self.kp(ka), self.kp(kb))
        if self.kp(k) not in ends:
            return k
        if k[1] is None:
            a, b = ka[0], kb[0]
            n = max(2, min(400, int((b - a) * 4)))
            for x in sorted((a + (b - a) * j / n for j in range(1, n)), key=lambda x: abs(x - k[0])):
                if self.kp((x, None)) not in ends:
                    return (x, None)
        return k  # no room: the knot shares its neighbour's point (a zero-length curve in this master)

    def _way(self, knot, leaving):
        """(travel direction, is a corner, integer vector along the direction or None) at a knot."""
        a, i = knot
        if i is None:
            t = P._unit(self.pt(a + 1.5) - self.pt(a - 1.5))
            g = P._lattice(t) if t else None
            return (P._unit(g) if g else t), False, g
        s = self.segs[i] if leaving else self.segs[i - 1]
        v = s[1] - s[0] if leaving else s[-1] - s[-2]
        return (self.tout[i] if leaving else self.tin[i]), self.corner[i], (P._prim(v) if v else None)

    def piece(self, ka, kb, inner):
        """One segment from knot ka to knot kb, or the arc of the worst sample when none fits."""
        if not inner:  # inside one of the contour's own segments: that segment, or the exact part of it
            if ka[1] is not None and kb[1] is not None:
                return self.segs[ka[1]]
            if self.kp(ka) == self.kp(kb) and kb[0] - ka[0] < 3:
                return (self.kp(ka),) * 4  # the stretch collapses to a point here
            i = self.param((ka[0] + kb[0]) / 2)[0]
            ta, tb = ((0.0 if k[1] is not None or self.param(k[0])[0] != i else self.param(k[0])[1]) for k in (ka, kb))
            return _part(self.segs[i], ta, tb or 1.0, self.kp(ka), self.kp(kb), self._way(ka, True)[2], self._way(kb, False)[2])
        arcs, raw = self.samples(ka[0], kb[0])
        t0, c0, g0 = self._way(ka, True)
        t1, c1, g1 = self._way(kb, False)
        keep = P.TOL, P.TOL_SNAP, P.TOL_TRUE
        P.TOL, P.TOL_SNAP, P.TOL_TRUE = (x * FIT for x in keep)
        try:
            seg = P._one(raw, self.kp(ka), self.kp(kb), t0, t1, c0, c1, g0, g1)
        finally:
            P.TOL, P.TOL_SNAP, P.TOL_TRUE = keep
        return seg if type(seg) is tuple else arcs[seg]


# ---------- correspondence ----------

def _order(ref, other):
    """other's contours in the order of ref's (same direction, nearest in place and size), or None."""
    if len(ref) != len(other):
        return None

    def feats(cs):
        x0, y0 = min(c.box[0] for c in cs), min(c.box[1] for c in cs)
        w = max(max(c.box[2] for c in cs) - x0, 1.0)
        h = max(max(c.box[3] for c in cs) - y0, 1.0)
        return [(c.area > 0, ((c.box[0] + c.box[2]) / 2 - x0) / w, ((c.box[1] + c.box[3]) / 2 - y0) / h,
                 (c.box[2] - c.box[0]) / w, (c.box[3] - c.box[1]) / h) for c in cs]
    fa, fb = feats(ref), feats(other)
    n = len(ref)
    cost = [[sum(abs(x - y) for x, y in zip(a[1:], b[1:])) if a[0] == b[0] else 1e9 for b in fb] for a in fa]
    if n <= 7:
        best = min(permutations(range(n)), key=lambda p: sum(cost[i][p[i]] for i in range(n)))
    else:  # shortcut: greedy for many contours (braille, control pictures); exact assignment if it ever mismatches
        best, taken = [None] * n, set()
        for _, i, j in sorted((cost[i][j], i, j) for i in range(n) for j in range(n)):
            if best[i] is None and j not in taken:
                best[i] = j
                taken.add(j)
    if any(cost[i][best[i]] >= 1e9 for i in range(n)):
        return None
    return [other[j] for j in best]


def _pairs(r, m):
    """Node i of contour r -> node j of contour m: the best cyclic, order-keeping match."""
    x0, y0, x1, y1 = r.box
    w, h = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    X0, Y0, X1, Y1 = m.box
    kx, ky = w / max(X1 - X0, 1.0), h / max(Y1 - Y0, 1.0)
    qr = [s[0] - complex(x0, y0) for s in r.segs]
    qm = [complex((s[0].real - X0) * kx, (s[0].imag - Y0) * ky) for s in m.segs]
    T = min(T_MAX, max(T_MIN, T_REL * abs(complex(w, h))))
    W = [[T - abs(qr[i] - qm[j]) - ANG * (P._ang(r.tin[i], m.tin[j]) + P._ang(r.tout[i], m.tout[j]))
          for j in range(m.n)] for i in range(r.n)]
    cuts = sorted(((W[i][j], i, j) for i in range(r.n) for j in range(m.n)), reverse=True)[:3 if r.n * m.n <= 4000 else 1]
    best = (-1e9, {})  # the best pair always counts, however poor: every contour needs a first knot
    for w0, i0, j0 in cuts:
        if w0 <= 0 and best[1]:
            break
        ri = [(i0 + k) % r.n for k in range(1, r.n)]
        mj = [(j0 + k) % m.n for k in range(1, m.n)]
        dp = [[0.0] * (len(mj) + 1) for _ in range(len(ri) + 1)]
        for a, i in enumerate(ri, 1):
            row, up, Wi = dp[a], dp[a - 1], W[i]
            for b, j in enumerate(mj, 1):
                v = up[b] if up[b] > row[b - 1] else row[b - 1]
                x = Wi[j]
                if x > 0 and up[b - 1] + x > v:
                    v = up[b - 1] + x
                row[b] = v
        total = w0 + dp[-1][-1]
        if total > best[0]:
            got, a, b = {i0: j0}, len(ri), len(mj)
            while a and b:
                x = W[ri[a - 1]][mj[b - 1]]
                if x > 0 and dp[a][b] == dp[a - 1][b - 1] + x:
                    got[ri[a - 1]] = mj[b - 1]
                    a, b = a - 1, b - 1
                elif dp[a][b] == dp[a - 1][b]:
                    a -= 1
                else:
                    b -= 1
            best = (total, got)
    return best[1], W


def _solve(cs, match, used, ka, kb, out, depth=0):
    """Segments of every contour in cs (reference first) from knots ka to knots kb, appended to out."""
    if depth > 600:
        raise _Fail("no end to splitting")
    inner = [c.inside(a[0], b[0]) for c, a, b in zip(cs, ka, kb)]
    cut = None  # (master, knot) to split at
    if inner[0]:  # the reference's own nodes: those matched in most masters first, then the most central
        mid = (ka[0][0] + kb[0][0]) / 2
        cut = (0, min(inner[0], key=lambda k: (-sum(k[1] in m for m in match[1:]), abs(k[0] - mid))))
    else:
        for m in range(1, len(cs)):
            cn = [k for k in inner[m] if cs[m].corner[k[1]]]
            if cn:
                cut = (m, cn[len(cn) // 2])
                break
    if cut is None:
        segs = []
        for m, c in enumerate(cs):
            s = c.piece(ka[m], kb[m], inner[m])
            if type(s) is not tuple:
                cut = (m, min(inner[m], key=lambda k: abs(k[0] - s)) if inner[m] else c.free(s, ka[m][0], kb[m][0]))
                break
            segs.append(s)
        else:
            out.append(segs)
            return
    m, k = cut
    f = (k[0] - ka[m][0]) / (kb[m][0] - ka[m][0])
    kk = []
    for w, c in enumerate(cs):
        if w == m:
            kk.append(k)
            continue
        a, b = ka[w][0], kb[w][0]
        j = match[w].get(k[1]) if m == 0 else None
        hit = next((x for x in inner[w] if x[1] == j), None) if j is not None else None
        if hit is None:
            t = a + f * (b - a)
            near = min((x for x in inner[w] if x[1] not in used[w]), key=lambda x: abs(x[0] - t), default=None)
            lim = max(SNAP_MIN, (SNAP_REF if m == 0 else SNAP) * (b - a))
            hit = near if near and abs(near[0] - t) <= lim else c.free(t, a, b)
        kk.append(hit)
    for w, c in enumerate(cs):  # a knot on the same grid point as its neighbour would leave a zero-length segment
        kk[w] = c.clear(kk[w], ka[w], kb[w])
    _solve(cs, match, used, ka, kk, out, depth + 1)
    _solve(cs, match, used, kk, kb, out, depth + 1)


def _unify(segs):
    """One stretch in every master: all lines, or all curves (a zero-length line would vanish: curves)."""
    if all(len(s) == 2 and s[0] != s[1] for s in segs):
        return segs
    return [s if len(s) == 4 else (s[0], _round(s[0] + (s[1] - s[0]) / 3), _round(s[0] + (s[1] - s[0]) * 2 / 3), s[1])
            for s in segs]


def _align(masters):
    """masters: per master its contours [_C], matched to the reference (first). -> per master, contours of segments."""
    out = [[] for _ in masters]
    for group in zip(*masters):
        r = group[0]
        got = [_pairs(r, c) for c in group[1:]]
        match = [None] + [m for m, _ in got]
        # first knot: the reference node matched in most masters; a master without a match gives its likeliest node
        i0 = max(range(r.n), key=lambda i: (sum(i in m for m in match[1:]), min(W[i][m[i]] if i in m else max(W[i]) for m, W in got))) if got else 0
        for m, W in got:
            if i0 not in m:
                j = max(range(len(W[i0])), key=W[i0].__getitem__)
                m[i0] = j
                for i in [i for i, x in m.items() if x == j and i != i0]:
                    del m[i]
        used = [set()] + [set(m.values()) for m in match[1:]]
        ka = [(r.pos[i0], i0)] + [(c.pos[m[i0]], m[i0]) for c, m in zip(group[1:], match[1:])]
        kb = [(a + c.per, i) for (a, i), c in zip(ka, group)]
        spans = []
        _solve(list(group), match, used, ka, kb, spans)
        spans = [_unify(s) for s in spans]
        for w in range(len(group)):
            out[w].append([s[w] for s in spans])
    return out


# ---------- checks ----------

def _sound(p, topo):
    """p has topology topo and does not cross itself."""
    q = Path()
    q.addPath(p)
    try:
        q.simplify(fix_winding=True, keep_starting_points=False)
    except pathops.PathOpsError:
        return False
    a = abs(p.area)
    return abs(abs(q.area) - a) <= MAX_SELF * max(a, 1.0) and topology.of_path(p) == topo


def _mix(a, b, t):
    return [[tuple(x + (y - x) * t for x, y in zip(s, u)) for s, u in zip(ca, cb)] for ca, cb in zip(a, b)]


def _sane(a, b, ts, topo):
    return all(_sound(P._build(_mix(a, b, t)), topo) for t in ts)


def _steps(names):
    """(lighter master, heavier master, share) for every wght in STEPS that falls between two neighbours of names."""
    ws = sorted(names, key=C.WEIGHTS.get)
    return [(a, b, (s - C.WEIGHTS[a]) / (C.WEIGHTS[b] - C.WEIGHTS[a]))
            for a, b in zip(ws, ws[1:]) for s in STEPS if C.WEIGHTS[a] < s < C.WEIGHTS[b]]


def signature(p):
    """Contour structure of a path: per contour its pen verbs."""
    pen = RecordingPen()
    p.draw(pen)
    out = []
    for verb, _ in pen.value:
        if verb == "moveTo":
            out.append([])
        out[-1].append(verb)
    return out


# ---------- fallback: a master rebuilt from the reference ----------

def _offset(cons, d):
    """Every point pushed d along its normal (handles go with their node). Same structure, integer points."""
    out = []
    for segs in cons:
        n, v = len(segs), []
        for i in range(n):
            a = (_dir_in(segs[i - 1]) or _dir_in(segs[i - 2])) * -1j
            b = (_dir_out(segs[i]) or _dir_out(segs[(i + 1) % n])) * -1j
            den = 1 + P._dot(a, b)
            v.append((a + b) / den if den > 0.5 else 2 * P._unit(a + b) if abs(a + b) > 1e-6 else a)
        out.append([tuple(_round(z + d * (v[i] if k < len(s) / 2 else v[(i + 1) % n])) for k, z in enumerate(s))
                    for i, s in enumerate(segs)])
    return out


def _rebuild(ref, target, topo):
    """The reference's contours offset until their ink area matches target's, centred on target's box.
    -> (contours, share of that offset kept: less when the full offset crosses itself or changes topology)."""
    if not ref:
        return [], 0.0
    area = lambda d: abs(P._build(_offset(ref, d)).area)  # noqa: E731
    sign = 1 if area(1) > area(0) else -1
    lo, hi = -40.0, 40.0
    for _ in range(12):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if area(sign * mid) < abs(target.area) else (lo, mid)
    tb = bounds(target)
    for f in (1.0, 0.75, 0.5, 0.25, 0.0):
        cons = _offset(ref, sign * (lo + hi) / 2 * f)
        b = bounds(P._build(cons))
        dx = round((tb[0] + tb[2] - b[0] - b[2]) / 2) if abs(target.area) > 0 else 0
        cons = [[tuple(z + dx for z in s) for s in c] for c in cons]
        if f == 0 or (topo is not None and _sane(ref, cons, (0.5, 1.0), topo)):
            return cons, f


# ---------- one glyph ----------

def _tidy(cons):
    """What the compile does to every outline anyway (pipeline/dust.py), done before aligning so it cannot
    break the structure afterwards: points on the grid, segments that end where they start and never
    leave dropped, dust contours dropped."""
    out = []
    for c in undusted(cons):
        c = [tuple(_round(z) for z in s) for s in c]
        c = [s for s in c if s[0] != s[-1] or any(abs((z - s[0]).real) > 3 or abs((z - s[0]).imag) > 3 for z in s)]
        if c:
            out.append(c)
    return out


def undusted(cons):
    """Contours of segments without the dust ones. Deviation is measured against this."""
    return [c for c in cons if abs(P._build([c]).area) >= topology.DUST]


def compatible_paths(paths, rebuild=False):
    """{master: Path} -> ({master: Path}, report). Regular must be among the masters.
    A glyph with a master that cannot be aligned comes back untouched (how = incompatible), or with
    rebuild=True that master is redrawn from Regular (how = fallback).
    An incompatible glyph's report also has groups (runs of neighbouring masters that do share a
    structure) and alternates: per group {masters, range, paths}; see ALTERNATES."""
    out, rep = _run(paths, rebuild, REF)
    if rep["how"] != "incompatible":
        return out, rep
    near = lambda w, run: min(run, key=lambda m: abs(C.WEIGHTS[m] - C.WEIGHTS[w]))  # noqa: E731
    ws = sorted(paths, key=C.WEIGHTS.get)
    groups = [([ws[0]], {ws[0]: paths[ws[0]]})]
    for w in ws[1:]:
        run = groups[-1][0] + [w]
        got, r = _run({m: paths[m] for m in run}, False, near(REF, run))
        if r["how"] != "incompatible":
            groups[-1] = (run, got)
        else:
            groups.append(([w], {w: paths[w]}))
    rep["groups"], rep["alternates"] = [run for run, _ in groups], []
    for k, (run, got) in enumerate(groups):
        # the axis range the group's drawing is shown in: halfway to the neighbouring groups
        lo = (C.WEIGHTS[groups[k - 1][0][-1]] + C.WEIGHTS[run[0]]) / 2 if k else C.WEIGHTS[run[0]]
        hi = (C.WEIGHTS[run[-1]] + C.WEIGHTS[groups[k + 1][0][0]]) / 2 if k + 1 < len(groups) else C.WEIGHTS[run[-1]]
        rep["alternates"].append(dict(masters=run, range=(lo, hi), paths={w: got[near(w, run)] for w in ws}))
    return out, rep


def _run(paths, rebuild, ref):
    names = [ref] + [w for w in paths if w != ref]
    rep = {"how": "empty", "dev": {}, "rebuilt": {}, "why": {}, "points": (0, 0)}
    raw = {w: P.segments(paths[w]) for w in names}
    segs = {w: _tidy(raw[w]) for w in names}
    old = {w: P._build(undusted(raw[w])) for w in names}
    rep["dust"] = {w: k for w in names for k in [len(raw[w]) - len(segs[w])] if k}
    if not any(segs.values()):
        return dict(paths), rep
    why, cons = rep["why"], {}
    try:
        cons[ref] = [_C(s) for s in segs[ref]]
    except _Fail as e:  # the reference keeps its outline; every other master is rebuilt from it
        why.update({w: ref + ": " + e.why for w in names[1:]})
    for w in names[1:]:
        if w in why:
            continue
        try:
            cons[w] = _order(cons[ref], [_C(s) for s in segs[w]])
        except _Fail as e:
            why[w] = e.why
            continue
        if cons[w] is None:
            why[w] = f"contours {len(segs[w])} against {len(segs[ref])}" if len(segs[w]) != len(segs[ref]) else "contours do not pair up"
            del cons[w]
    topo = topology.of_path(paths[ref])
    res = {ref: segs[ref]}
    while True:
        live = [w for w in names if w in cons]
        if len(live) < 2:
            break
        try:
            res = dict(zip(live, _align([cons[w] for w in live])))
        except (_Fail, RecursionError) as e:
            bad = live[e.master] if getattr(e, "master", None) else None
            for w in ([bad] if bad else live[1:]):
                why[w] = getattr(e, "why", "recursion")
                del cons[w]
            continue
        new = {w: P._build(res[w]) for w in live}
        dev = {w: (P.deviation(new[w], old[w]) if res[w] != raw[w] else 0.0) for w in live}
        # a master must keep the topology and may not come to cross itself (unless it did before)
        whole = {w: res[w] == raw[w] or (_sound(new[w], own) if _sound(old[w], own) else topology.of_path(new[w]) == own)
                 for w in live for own in [topology.of_path(old[w])]}
        bad = [w for w in live[1:] if dev[w] > MAX_DEV or not whole[w]]
        if not bad and (dev[ref] > MAX_DEV or not whole[ref]):
            bad = live[1:]
        if not bad:  # between neighbours; the master further from Regular takes the blame
            far = lambda w: abs(C.WEIGHTS[w] - C.WEIGHTS[ref])  # noqa: E731
            bad = sorted({max(a, b, key=far) for a, b, t in _steps(live) if not _sound(P._build(_mix(res[a], res[b], t)), topo)})
        if not bad:
            rep["dev"] = dev
            break
        for w in bad:
            why[w] = ("deviation %.2f" % dev[w] if dev[w] > MAX_DEV else ref + " deviation" if dev[ref] > MAX_DEV
                      else ref + " topology" if not whole[ref] else "interpolation or topology")
            del cons[w]
        res = {ref: segs[ref]}
    rep["points"] = (sum(len(c) for c in segs[ref]), sum(len(c) for c in res[ref]))
    rep["collapsed"] = {w: k for w in res for k in [sum(s[0] == s[-1] == s[1] for c in res[w] for s in c)] if k}
    if why and not rebuild:
        rep.update(how="incompatible", dev={}, points=rep["points"][:1] * 2)
        return dict(paths), rep
    for w in names[1:]:
        if w not in res:
            res[w], rep["rebuilt"][w] = _rebuild(res[ref], paths[w], topo)
    out = {w: P._build(res[w]) for w in names}
    for w in rep["rebuilt"]:
        rep["dev"][w] = P.deviation(out[w], old[w]) if res[w] and segs[w] else 99.0
    rep["dev"].setdefault(ref, 0.0)
    rep["how"] = "fallback" if rep["rebuilt"] else "same" if all(res[w] == raw[w] for w in names) else "aligned"
    sig = signature(out[ref])
    assert all(signature(out[w]) == sig for w in names), "not compatible"
    return out, rep


def _rec(p):
    pen = RecordingPen()
    p.draw(pen)
    return pen.value


def _job(args):
    batch, rebuild = args
    sys.setrecursionlimit(5000)
    out = []
    for name, recs in batch:
        res, rep = compatible_paths({w: P._replay(r) for w, r in recs.items()}, rebuild)
        done = {w: _rec(p) for w, p in res.items()}
        for alt in rep.get("alternates", ()):
            alt["paths"] = {w: _rec(p) for w, p in alt["paths"].items()}
        out.append((name, done, rep))
    return out


def compatible(sets, jobs=None, rebuild=False):
    """{"Light": GlyphSet, "Regular": ..., "Medium": ..., "SemiBold": ..., "Bold": ...} -> the same with
    point-compatible outlines. Advances and everything else are untouched. REPORT and STATS describe the run.
    A glyph that cannot be aligned within tolerance keeps every master's own outline and is NOT compatible:
    REPORT[name]["how"] == "incompatible" (names in STATS["incompatible_names"]). rebuild=True makes those
    compatible too, by redrawing the odd masters from Regular (visibly different: see _rebuild).
    jobs: worker processes."""
    t = time.time()
    assert REF in sets and all(set(gs) == set(sets[REF]) for gs in sets.values()), "masters need the same glyphs"
    work = []
    for n in sets[REF]:
        recs = {}
        for w, gs in sets.items():
            pen = RecordingPen()
            gs[n].path.draw(pen)
            recs[w] = pen.value
        work.append((n, recs))
    jobs = min(6, os.cpu_count() or 1) if jobs is None else jobs
    batches = [(work[i::jobs * 8], rebuild) for i in range(jobs * 8)]
    if jobs > 1:
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            done = pool.map(_job, batches)
    else:
        done = map(_job, batches)
    res = {name: (recs, rep) for batch in done for name, recs, rep in batch}
    REPORT.clear()
    ALTERNATES.clear()
    for n, (_, rep) in res.items():
        alts = rep.pop("alternates", None)
        if alts:
            ALTERNATES[n] = [dict(a, paths={w: P._replay(r) for w, r in a["paths"].items()}) for a in alts]
            sigs = [[signature(a["paths"][w]) for w in sets] for a in ALTERNATES[n]]
            assert all(x == sg[0] for sg in sigs for x in sg), n
        REPORT[n] = rep
    out = {w: gs.mapped(lambda g, w=w: g.with_(path=P._replay(res[g.name][0][w]))) for w, gs in sets.items()}
    for n in sets[REF]:
        sig = signature(out[REF][n].path)
        assert REPORT[n]["how"] == "incompatible" or all(signature(out[w][n].path) == sig for w in sets), n
        assert all(out[w][n].adv == sets[w][n].adv for w in sets), n
    STATS.clear()
    STATS.update(summary(REPORT), seconds=round(time.time() - t, 1))
    return out


def summary(report):
    hows = [r["how"] for r in report.values()]
    ink = [r for r in report.values() if r["how"] != "empty"]
    devs = sorted(max((d for w, d in r["dev"].items() if w not in r["rebuilt"]), default=0.0) for r in ink)
    worst = sorted(((max((d for w, d in r["dev"].items() if w not in r["rebuilt"]), default=0.0), n)
                    for n, r in report.items() if r["how"] != "empty"), reverse=True)[:20]
    return dict(glyphs=len(report), **{h: hows.count(h) for h in ("empty", "same", "aligned", "fallback", "incompatible")},
                fallback_names={n: (r["rebuilt"], r["why"]) for n, r in sorted(report.items()) if r["how"] == "fallback"},
                incompatible_names={n: r["why"] for n, r in sorted(report.items()) if r["how"] == "incompatible"},
                collapsed=sum(bool(r.get("collapsed")) for r in ink if r["how"] != "incompatible"),
                max_dev=devs[-1] if devs else 0.0, median_dev=devs[len(devs) // 2] if devs else 0.0,
                p99_dev=devs[int(len(devs) * 0.99)] if devs else 0.0, worst=[(round(d, 2), n) for d, n in worst],
                points=tuple(sum(r["points"][k] for r in ink) for k in (0, 1)))


# ---------- self-check ----------

def load_masters(family, italic, root=None):
    """The built masters of one family and slant, from build/ufo."""
    import ufoLib2
    out = {}
    for w in C.WEIGHTS:
        font = ufoLib2.Font.open((root or C.ROOT / "build" / "ufo") / f"{C.file_stem(family, w, italic)}.ufo")
        gs = GlyphSet()
        for g in font:
            p = Path()
            g.draw(p.getPen(glyphSet=font))
            gs[g.name] = G(g.name, p, g.width, list(g.unicodes), "")
        gs.order = list(gs)
        out[w] = gs
    return out


def sheet_svg(sets, names, steps=(300, 350, 400, 450, 500, 550, 600, 650, 700), scale=0.16):
    """Contact sheet: one row per glyph, one column per wght; nodes drawn as dots."""
    from fontTools.pens.svgPathPen import SVGPathPen
    cw, ch = 1100 * scale, 1300 * scale
    body = []
    for r, n in enumerate(names):
        cons = {w: P.segments(sets[w][n].path) for w in sets}
        body.append(f'<text x="4" y="{r * ch + 14}" font-size="11" font-family="monospace">{n}</text>')
        for c, wg in enumerate(steps):
            ws = sorted(sets, key=C.WEIGHTS.get)
            lo, hi = next((a, b) for a, b in zip(ws, ws[1:]) if C.WEIGHTS[a] <= wg <= C.WEIGHTS[b])
            t = (wg - C.WEIGHTS[lo]) / (C.WEIGHTS[hi] - C.WEIGHTS[lo])
            mix = _mix(cons[lo], cons[hi], t)
            pen = SVGPathPen(None)
            P._build(mix).draw(pen)
            dots = "".join(f'<circle cx="{s[0].real:.1f}" cy="{s[0].imag:.1f}" r="7" fill="#d22"/>' for k in mix for s in k)
            body.append(f'<g transform="translate({c * cw + 120},{r * ch + 950 * scale}) scale({scale},{-scale})">'
                        f'<path d="{pen.getCommands()}" fill="#bbb" stroke="#000" stroke-width="3"/>{dots}</g>')
    head = "".join(f'<text x="{c * cw + 130}" y="12" font-size="11" font-family="monospace">wght {wg}</text>' for c, wg in enumerate(steps))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{len(steps) * cw + 130:.0f}" height="{len(names) * ch + 10:.0f}">'
            f'<rect width="100%" height="100%" fill="#fff"/>{head}{"".join(body)}</svg>')


def _main(argv):
    italic, rebuild = "--italic" in argv, "--rebuild" in argv
    sheet = argv[argv.index("--sheet") + 1] if "--sheet" in argv else None
    fams = [a for a in argv if a in C.FAMILIES] or ["Sans"]
    for fam in fams:
        sets = load_masters(fam, italic)
        out = compatible(sets, rebuild=rebuild)
        s = dict(STATS)
        inked = s["glyphs"] - s["empty"]
        print(f"{fam}{' Italic' if italic else ''}: {s['glyphs']} glyphs, {s['seconds']} s")
        odd = s["fallback"] + s["incompatible"]
        print(f"  untouched {s['same']}, aligned {s['aligned']}, incompatible {s['incompatible']}, rebuilt {s['fallback']} "
              f"({100 * odd / max(inked, 1):.2f}% of {inked} with ink), empty {s['empty']}")
        print(f"  deviation of aligned masters: max {s['max_dev']:.2f}, 99% {s['p99_dev']:.2f}, median {s['median_dev']:.2f}")
        print(f"  Regular segments {s['points'][0]} -> {s['points'][1]}; glyphs with a zero-length curve in some master: {s['collapsed']}")
        print("  worst:", s["worst"])
        for n, why in s["incompatible_names"].items():
            print(f"  incompatible {n}: {why}; groups {REPORT[n]['groups']}")
        for n, (rebuilt, why) in s["fallback_names"].items():
            print(f"  rebuilt {n}: {rebuilt} because {why}")
        if sheet:
            cm = sets[REF].by_unicode()
            names = [cm[ord(ch)] for ch in "aegsR&8@kw" if ord(ch) in cm]
            grown = sorted((n for n, r in REPORT.items() if r["how"] == "aligned"), key=lambda n: REPORT[n]["points"][0] - REPORT[n]["points"][1])
            names += [n for n in grown if n not in names][:10]
            with open(sheet, "w") as f:
                f.write(sheet_svg(out, names))
            print("  sheet:", sheet)


if __name__ == "__main__":
    _main(sys.argv[1:])
