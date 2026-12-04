"""Point-compatible masters: the five weights of one family and slant redrawn with one structure,
so a variable font can interpolate them.

  from pipeline.compat import compatible
  sets = compatible({"Light": .., "Regular": .., "Medium": .., "SemiBold": .., "Bold": ..})  # new GlyphSets

Every glyph of the result has the same contours, points and segment types in every master. Regular
is the reference and keeps its own points wherever the other masters allow. Per glyph:
0. every outline gets what the compile does anyway (pipeline/dust.py): points rounded, zero-length
   segments and dust contours dropped.
1. match the contours of each master to Regular's (same direction, place and size in the glyph box).
2. per contour, align each master's nodes with Regular's (dynamic programming on place in the
   contour box and travel direction, cyclic).
3. between two knots every master must give one segment. A master whose stretch is one of its own
   segments keeps it. Regular's nodes become knots in every master (at the matched node, else at
   the same share of the stretch, snapped to a node nearby); a knot inside a segment cuts it
   (exact, points rounded). A master with extra nodes gets one segment fitted through them
   (polish's fitter at FIT x its tolerances); where that misses, or at a corner, its node becomes
   a knot in every master. A knot with no room in a master shares its neighbour's point: a
   zero-length curve there. NOTHING AFTER THIS STAGE MAY DROP THOSE from one master alone.
4. a stretch that is a line in one master and a curve in another becomes a curve in all.
5. checks: per master, boundary deviation from the old outline <= MAX_DEV, topology kept, no new
   self-crossing; per pair of neighbours, the outline halfway between (wght 350, 450, 550, 650)
   keeps the topology and does not cross itself.
6. a master that fails, or whose contours do not pair up with Regular's (welded or split pieces),
   cannot share the structure. It is REMADE (rebuild=True, the default) from the nearest master
   that kept its drawing: points pushed along their normals and the result scaled onto the
   generated master's box, the push chosen so the ink area equals the generated master's
   (_rebuild). The drawing of that weight is then no longer the generated one: such glyphs are
   how = fallback in REPORT, never silent. With rebuild=False the glyph is left untouched in every
   master and is not compatible (how = incompatible; ALTERNATES then says how it could still vary
   through per-range alternates: runs of neighbouring masters that do share a structure).
7. the default master's repeated pieces are cut (_untangle): the variable compile runs no filter, so
   zero-length curves in Regular came out as repeated quadratic pieces. Only geometry changes, or the
   same segment in every master; a glyph whose clean-up is refused keeps its drawing and is listed.

REPORT (filled by compatible()): name -> {how: empty | same | aligned | fallback | incompatible,
dev: {master: units from its old outline; 9.9 = further}, why: {master: reason it could not be
aligned}, rebuilt: {master: {from: source master, kept: share of the push kept (less when the full
push crossed itself), area: ink area / the generated master's, topology: same as the generated
master's}}, points: (Regular segments before, after), collapsed: {master: zero-length curves},
dust: {master: dust contours dropped}, untangled: {lines, handles, spread, dropped: segments redrawn
by each step, left: repeats not cut, moved: units, refused}}. STATS: counts, names, worst deviations,
repeats cut and left, seconds.

Self-check on the built UFOs: `uv run python -m pipeline.compat [Family ...] [--italic] [--no-rebuild] [--sheet out.svg]`.
"""
import bisect
import math
import multiprocessing
import os
import sys
import time
from itertools import permutations

import pathops
from fontTools.cu2qu import curves_to_quadratic
from fontTools.misc.roundTools import otRound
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


# ---------- the default master as the variable compile stores it ----------
# The variable font is compiled without filters (pipeline/dust.py would break the compatibility), so
# what dust.py cuts from the statics stays in the default master (Regular) unless it is cut here, in
# every master alike. The compile converts each cubic together with the other masters' (fontTools.cu2qu)
# into as many quadratic pieces as the worst master needs; a zero-length or straight cubic always takes
# two or more (its end tangents meet nowhere), so a zero-length curve in Regular became repeated
# zero-length pieces, and a 1-3 unit curve whose handles run back over its chord became pieces that
# retrace each other: fontbakery's overlapping_path_segments (30 glyphs in Sans upright).

QERR = 1.0         # units: the compile's conversion error (ufo2ft's default, 0.001 em)
FLAT = 1.0         # a curve this close to its chord in every master may become a line in every master
KINK = (4.0, 2.5)  # ... or a short kink: chord at most this, curve within this of the chord
SPREAD = 3.0       # units: a knot taken off a degenerate spot lands this far along the next segment
MOVE = 2.0         # the most the clean-up may move any master's outline: tests/test_fonts.py holds the variable
                   # font to 2 units of the statics, which are compiled from the outlines as drawn


def _qround(z):
    return complex(otRound(z.real), otRound(z.imag))


def _pieces(res, ref):
    """{(contour, segment): [(a, b)]}: the reference master's quadratic pieces as the variable compile
    stores them: each cubic converted together with the other masters', points rounded, implied on-curve
    points halfway between rounded handles."""
    names, out = list(res), {}
    for ci, c in enumerate(res[ref]):
        for si, s in enumerate(c):
            spl = [_qround(z) for z in s]
            if len(s) == 4:
                try:
                    q = curves_to_quadratic([[(z.real, z.imag) for z in res[w][ci][si]] for w in names],
                                            [QERR] * len(names), True)[names.index(ref)]
                    spl = [_qround(complex(*p)) for p in q]
                except Exception:  # (no approximation: the start and end only)
                    spl = [spl[0], spl[-1]]
            offs = spl[1:-1]
            ons = [spl[0]] + [(a + b) / 2 for a, b in zip(offs, offs[1:])] + [spl[-1]]
            out[ci, si] = list(zip(ons, ons[1:]))
    return out


def _repeats(pieces):
    """Segments with a piece that repeats, either way round, a piece met before in the glyph."""
    first, bad = {}, set()
    for key, ps in pieces.items():
        for a, b in ps:
            for k in ((a, b), (b, a)):
                if k in first:
                    bad.update((key, first[k]))
            first.setdefault((a, b), key)
    return bad


def _off_chord(s):
    """Largest distance of a cubic from its chord (sampled)."""
    a, v = s[0], s[3] - s[0]
    L2, out = abs(v) ** 2, 0.0
    for k in range(1, 16):
        z = _bez(s, k / 16) - a
        t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, (z.real * v.real + z.imag * v.imag) / L2))
        out = max(out, abs(z - v * t))
    return out


def _lineable(s):
    d = _off_chord(s)
    return d <= FLAT or (abs(s[3] - s[0]) <= KINK[0] and d <= KINK[1])


def _cut(s, t):
    """(left, right) of cubic s at t (de Casteljau)."""
    p01, p12, p23 = s[0] + (s[1] - s[0]) * t, s[1] + (s[2] - s[1]) * t, s[2] + (s[3] - s[2]) * t
    a, b = p01 + (p12 - p01) * t, p12 + (p23 - p12) * t
    m = a + (b - a) * t
    return (s[0], p01, a, m), (m, b, p23, s[3])


def _arc_t(s, d, from_end=False):
    """Parameter of the point d units along segment s from its start (from its end), by sampling."""
    if len(s) == 2:
        L = abs(s[1] - s[0])
        t = min(1.0, d / L) if L else 0.0
        return 1.0 - t if from_end else t
    ts = [k / 64 for k in range(65)]
    if from_end:
        ts = ts[::-1]
    run, prev = 0.0, _bez(s, ts[0])
    for t in ts[1:]:
        z = _bez(s, t)
        run += abs(z - prev)
        prev = z
        if run >= d:
            return t
    return ts[-1]


def _length(s):
    return abs(s[-1] - s[0]) if len(s) == 2 else sum(abs(_bez(s, (k + 1) / 16) - _bez(s, k / 16)) for k in range(16))


def _spread(c, a, b):
    """Contour c (one master's segments) with the run a..b redrawn along the next segment (or the one
    before), SPREAD units a knot: the run's first piece from its old start, the rest pieces of that segment,
    which keeps the remainder. The run's segment kinds (line, cubic) stay. None if there is no room."""
    n, m = len(c), b - a + 1
    nxt, prv = (b + 1 if b + 1 < n else None), (a - 1 if a >= 1 else None)
    opts = [(k, _length(c[k])) for k in (nxt, prv) if k is not None]
    opts = [(k, L) for k, L in sorted(opts, key=lambda o: -o[1]) if L >= 3 * m * SPREAD]
    if not opts:
        return None
    k, _ = opts[0]
    d, out = c[k], list(c)
    if k == nxt:  # run knots along the start of the next segment
        ts = [_arc_t(d, j * SPREAD) for j in range(1, m + 1)]
        knots = [c[a][0]] + [_round(_at(d, t)) for t in ts]
        for j in range(m):
            s0, s1 = knots[j], knots[j + 1]
            if len(c[a + j]) == 2:
                out[a + j] = (s0, s1)
            elif j and len(d) == 4:  # a piece of the next segment, exact up to rounding
                left = _cut(d, ts[j])[0]
                piece = _cut(left, ts[j - 1] / ts[j])[1] if ts[j] else left
                out[a + j] = (s0, _round(piece[1]), _round(piece[2]), s1)
            else:
                out[a + j] = (s0, _round(s0 + (s1 - s0) / 3), _round(s0 + (s1 - s0) * 2 / 3), s1)
        if len(d) == 2:
            out[k] = (knots[-1], d[1])
        else:
            r = _cut(d, ts[-1])[1]
            out[k] = (knots[-1], _round(r[1]), _round(r[2]), d[3])
    else:  # run knots along the end of the segment before, mirrored
        ts = [_arc_t(d, j * SPREAD, True) for j in range(1, m + 1)]   # ts[0] nearest the run
        knots = [_round(_at(d, t)) for t in ts[::-1]] + [c[b][-1]]   # run start ... run end
        for j in range(m):
            s0, s1 = knots[j], knots[j + 1]
            if len(c[a + j]) == 2:
                out[a + j] = (s0, s1)
            elif j < m - 1 and len(d) == 4:
                t0, t1 = ts[::-1][j], ts[::-1][j + 1]
                right = _cut(d, t0)[1]
                piece = _cut(right, (t1 - t0) / (1 - t0))[0] if t0 < 1 else right
                out[a + j] = (s0, _round(piece[1]), _round(piece[2]), s1)
            else:
                out[a + j] = (s0, _round(s0 + (s1 - s0) / 3), _round(s0 + (s1 - s0) * 2 / 3), s1)
        if len(d) == 2:
            out[k] = (d[0], knots[0])
        else:
            left = _cut(d, ts[-1])[0]
            out[k] = (d[0], _round(left[1]), _round(left[2]), knots[0])
    return out


def _even(c, a, b):
    """Contour c with the run a..b widened over its neighbours until it is SPREAD units a segment long, then
    its knots set at equal steps along its own path (end points fixed, kinds kept, curves drawn straight
    between them: the stretch is short). For a cluster of 0-1 unit segments with no long neighbour (two
    zero-length lines at one point in ὔ). None if no stretch away from the contour's start is long enough."""
    n = len(c)
    while sum(_length(c[k]) for k in range(a, b + 1)) < (b - a + 2) * SPREAD:
        if b + 1 <= n - 2 and (a <= 1 or _length(c[b + 1]) >= _length(c[a - 1])):
            b += 1
        elif a - 1 >= 1:
            a -= 1
        else:
            return None
        if b - a > 8:
            return None
    path = []
    for k in range(a, b + 1):
        s = c[k]
        path += [_at(s, j / 16) for j in range(0 if k == a else 1, 17)]
    arc = [0.0]
    for p, q in zip(path, path[1:]):
        arc.append(arc[-1] + abs(q - p))
    m, knots = b - a + 1, [c[a][0]]
    for j in range(1, b - a + 1):
        goal = arc[-1] * j / m
        i = bisect.bisect_left(arc, goal)
        t = (goal - arc[i - 1]) / (arc[i] - arc[i - 1]) if arc[i] > arc[i - 1] else 0.0
        knots.append(_round(path[i - 1] + (path[i] - path[i - 1]) * t))
    knots.append(c[b][-1])
    if len(set(knots)) < len(knots):
        return None
    out = list(c)
    for j, k in enumerate(range(a, b + 1)):
        s0, s1 = knots[j], knots[j + 1]
        out[k] = (s0, s1) if len(c[k]) == 2 else (s0, _round(s0 + (s1 - s0) / 3), _round(s0 + (s1 - s0) * 2 / 3), s1)
    return out


def _runs(keys):
    """Consecutive (contour, segment) keys grouped: [(contour, first, last)]."""
    out = []
    for ci, si in sorted(keys):
        if out and out[-1][0] == ci and out[-1][2] == si - 1:
            out[-1] = (ci, out[-1][1], si)
        else:
            out.append((ci, si, si))
    return out


def _drop(c, k):
    """Contour c without segment k: the segments either side meet halfway along it (rounded), their
    handles kept."""
    m = _round((c[k][0] + c[k][-1]) / 2)
    out = list(c)
    out[k - 1], out[k + 1] = (*c[k - 1][:-1], m), (m, *c[k + 1][1:])
    del out[k]
    return out


def _untangle(res, ref, old=None):
    """(res, report): the masters with the default master's repeated pieces cut, the structure kept (only
    geometry changes, and the same kinds change in every master) but for step 4. In turn, while pieces repeat:
    1. a repeating curve that is nearly straight (or a short kink) in every master becomes a line in every
       master (lines are not converted);
    2. in the reference only, a repeating short curve that runs back over its chord gets its handles on the
       chord;
    3. in the reference only, a repeating run (zero-length, or out and back) is redrawn along the next
       segment (or the one before), SPREAD units a knot, that segment keeping the rest (_spread); where no
       neighbour is long enough, the run is widened and its knots spaced evenly along it (_even).
    4. last, for what is left: a repeating segment at most KINK[0] long in every master goes from every
       master, the shortest first (_drop): a stretch of 0-3 unit segments too short to space out (Sans
       italic less_less.liga: 15 segments in 11 units, zero-length lines at one point in Regular).
    The contour's last segment and its start point stay. Kept only if every master stays within MOVE of its
    outline (and, with `old`, the drawn outlines: within MOVE of those in all, unless it was further before)
    and keeps its topology, and the in-between steps stay sound; else the masters come back as they were and
    the report says how many repeats are left."""
    bad = _repeats(_pieces(res, ref))
    if not bad:
        return res, {}
    new = {w: [list(c) for c in cons] for w, cons in res.items()}
    rep = {"lines": 0, "handles": 0, "spread": 0, "dropped": 0}
    for _ in range(4):
        n0 = len(bad)
        last = lambda ci, si: si == len(new[ref][ci]) - 1  # noqa: E731
        todo = [(ci, si) for ci, si in sorted(bad) if not last(ci, si)
                and all(len(new[w][ci][si]) == 4 and _lineable(new[w][ci][si]) for w in new)]
        for ci, si in todo:
            for w in new:
                s = new[w][ci][si]
                new[w][ci][si] = (s[0], s[3])
        rep["lines"] += len(todo)
        bad = _repeats(_pieces(new, ref))
        for ci, si in sorted(bad):
            s = new[ref][ci][si]
            if len(s) == 4 and not last(ci, si) and 0 < abs(s[3] - s[0]) <= KINK[0] and _off_chord(s) <= KINK[1]:
                new[ref][ci][si] = (s[0], _round(s[0] + (s[3] - s[0]) / 3), _round(s[0] + (s[3] - s[0]) * 2 / 3), s[3])
                rep["handles"] += 1
        bad = _repeats(_pieces(new, ref))
        for ci, a, b in _runs(bad):
            if a == 0 or b == len(new[ref][ci]) - 1:
                continue
            for c in (_spread(new[ref][ci], a, b), _even(new[ref][ci], a, b)):
                if c is None:
                    continue
                trial = dict(new, **{ref: [c if i == ci else x for i, x in enumerate(new[ref])]})
                if len(_repeats(_pieces(trial, ref))) < len(bad):
                    new[ref] = trial[ref]
                    rep["spread"] += 1
                    bad = _repeats(_pieces(new, ref))
                    break
        if not bad or len(bad) >= n0:
            break
    while bad:
        short = [(max(_length(new[w][ci][si]) for w in new), ci, si) for ci, si in bad
                 if 1 <= si <= len(new[ref][ci]) - 3]
        short = [x for x in short if x[0] <= KINK[0]]
        if not short:
            break
        _, ci, si = min(short)
        for w in new:
            new[w][ci] = _drop(new[w][ci], si)
        rep["dropped"] += 1
        bad = _repeats(_pieces(new, ref))
    rep["left"] = len(bad)
    before = {w: P._build(res[w]) for w in res}
    after = {w: P._build(new[w]) for w in new}
    moved = max(P.deviation(after[w], before[w]) for w in res)
    rep["moved"] = round(moved, 2)
    topo = topology.of_path(before[ref])
    ok = moved <= MOVE and (old is None or all(P.deviation(after[w], old[w]) <= max(MOVE, P.deviation(before[w], old[w]))
                                              for w in res)) and all(not _sound(before[w], topology.of_path(before[w]))
                               or _sound(after[w], topology.of_path(before[w])) for w in res) \
        and all(_sound(P._build(_mix(new[a], new[b], t)), topo) for a, b, t in _steps(list(new))
                if _sound(P._build(_mix(res[a], res[b], t)), topo))
    if not ok:
        return res, {"left": len(_repeats(_pieces(res, ref))), "refused": True, "moved": rep["moved"]}
    return new, rep


# ---------- fallback: a master rebuilt from the reference ----------

def _meet(a, da, b, db):
    """Where the line through a along da meets the line through b along db (None: parallel)."""
    den = P._cross(da, db)
    if abs(den) < 0.05 * abs(da) * abs(db):
        return None
    return a + da * (P._cross(b - a, db) / den)


def _offset(cons, d):
    """Every contour's outline pushed d to the right of travel, structure kept, points not rounded.
    Nodes move along their normal (mitred at corners); a curve's control polygon is offset leg by leg
    (Tiller-Hanson), so handles shorten on the inside of a bend and lengthen on the outside."""
    out = []
    for segs in cons:
        n, v = len(segs), []
        for i in range(n):
            a = (_dir_in(segs[i - 1]) or _dir_in(segs[i - 2])) * -1j
            b = (_dir_out(segs[i]) or _dir_out(segs[(i + 1) % n])) * -1j
            den = 1 + P._dot(a, b)
            v.append((a + b) / den if den > 0.5 else 2 * P._unit(a + b) if abs(a + b) > 1e-6 else a)
        new = []
        for i, s in enumerate(segs):
            A, B = s[0] + d * v[i], s[-1] + d * v[(i + 1) % n]
            if len(s) == 2:
                new.append((A, B))
                continue
            t0, t1, m = P._unit(s[1] - s[0]), P._unit(s[3] - s[2]), s[2] - s[1]
            simple = (A, s[1] + d * v[i], s[2] + d * v[(i + 1) % n], B)  # handles carried by their nodes
            if not t0 or not t1:
                new.append(simple)
                continue
            if abs(m) > 1e-6:
                mid = s[1] + d * P._unit(m) * -1j
                c1, c2 = _meet(A, t0, mid, m) or mid, _meet(B, t1, mid, m) or mid + m
            else:
                c1 = c2 = _meet(A, t0, B, t1) or s[1] + d * (v[i] + v[(i + 1) % n]) / 2
            if P._dot(c1 - A, t0) <= 0:   # the handle would turn round: no handle
                c1 = A
            if P._dot(B - c2, t1) <= 0:
                c2 = B
            wild = abs(c1 - A) > 3 * abs(s[1] - s[0]) + abs(d) or abs(B - c2) > 3 * abs(s[3] - s[2]) + abs(d)
            new.append(simple if wild else (A, c1, c2, B))
        out.append(new)
    return out


def _rebuild(src, target, topo, near):
    """A master that cannot share the structure, remade from a master that does (src, its contours):
    every point pushed along its normal, then the result scaled onto target's box, with the push chosen
    so the ink area equals target's. Same box and same ink as the generated weight: the strokes come out
    as thick as offsetting allows. near: contours of the neighbouring masters already settled; the
    outline halfway to each must be sound.
    -> (contours, share of the push kept: less when the full push crosses itself or changes topology)."""
    if not src or abs(target.area) < 1:
        return [[tuple(s) for s in c] for c in src], 0.0
    tb = bounds(target)
    grow = 1 if abs(P._build(_offset(src, 1)).area) > abs(P._build(src).area) else -1

    def make(d):
        cons = _offset(src, grow * d)
        b = bounds(P._build(cons))
        kx, ky = (tb[2] - tb[0]) / max(b[2] - b[0], 1.0), (tb[3] - tb[1]) / max(b[3] - b[1], 1.0)
        if not (0.8 <= kx <= 1.25 and 0.8 <= ky <= 1.25):  # not the same drawing any more: centre it, no scaling
            kx = ky = 1.0
        ox, oy = (tb[0] + tb[2]) / 2 - kx * (b[0] + b[2]) / 2, (tb[1] + tb[3]) / 2 - ky * (b[1] + b[3]) / 2
        return [[tuple(_round(complex(z.real * kx + ox, z.imag * ky + oy)) for z in s) for s in c] for c in cons]
    # walk from no push towards the wanted ink, a unit at a time (far pushes turn contours inside out and
    # the area stops following), then settle inside the unit where the area crosses
    area, want = lambda d: abs(P._build(make(d)).area), abs(target.area)  # noqa: E731
    step = 1.0 if area(0.0) < want else -1.0
    lo = 0.0
    while abs(lo) < 60 and (area(lo + step) < want) == (step > 0):
        lo += step
    hi = lo + step
    for _ in range(5):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if (area(mid) < want) == (step > 0) else (lo, mid)
    push = (lo + hi) / 2

    def good(f):
        cons = make(push * f)
        return _sound(P._build(cons), topo) and all(_sane(n, cons, (0.5,), topo) for n in near)
    if good(1.0):
        return make(push), 1.0
    if not good(0.0):  # even the bare fit onto the box is unsound (rounding closes a pocket): the source's own
        b = bounds(P._build(src))  # drawing, moved sideways onto the box if that interpolates, else where it is
        dx = round((tb[0] + tb[2] - b[0] - b[2]) / 2)
        moved = [[tuple(z + dx for z in s) for s in c] for c in src]
        return (moved if all(_sane(n, moved, (0.5,), topo) for n in near) else [[tuple(s) for s in c] for c in src]), 0.0
    lo, hi = 0.0, 1.0  # the largest share of the push that stays sound
    for _ in range(6):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if good(mid) else (lo, mid)
    return make(push * lo), round(lo, 3)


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


def compatible_paths(paths, rebuild=True):
    """{master: Path} -> ({master: Path}, report). Regular must be among the masters.
    A master that cannot be aligned is remade from the nearest one that can (how = fallback); with
    rebuild=False the glyph comes back untouched (how = incompatible).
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
    # remade from the nearest master that kept its drawing, the ones next to those first
    ws, far = sorted(names, key=C.WEIGHTS.get), lambda w, m: abs(C.WEIGHTS[w] - C.WEIGHTS[m])  # noqa: E731
    kept = list(res)
    for w in sorted((w for w in names if w not in res), key=lambda w: min(far(w, m) for m in kept)):
        src = min(kept, key=lambda m: far(w, m))
        k = ws.index(w)
        near = [res[m] for m in ws[max(k - 1, 0):k + 2] if m in res]
        res[w], share = _rebuild(res[src], old[w], topo, near)
        new = P._build(res[w])
        rep["rebuilt"][w] = {"from": src, "kept": share, "area": round(abs(new.area) / max(abs(old[w].area), 1.0), 4),
                             "topology": topology.of_path(new) == topology.of_path(old[w])}
    if ref == REF:  # the default master as the variable compile will store it: no repeated pieces
        res, rep["untangled"] = _untangle(res, ref, old)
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


def compatible(sets, jobs=None, rebuild=True):
    """{"Light": GlyphSet, "Regular": ..., "Medium": ..., "SemiBold": ..., "Bold": ...} -> the same with
    point-compatible outlines: every glyph, asserted. Advances and everything else are untouched. REPORT and
    STATS describe the run. A master whose drawing cannot share the structure is remade from its nearest
    neighbour that can (REPORT[name]["how"] == "fallback", names in STATS["fallback_names"]; see _rebuild).
    rebuild=False leaves such a glyph untouched in every master and NOT compatible (how = "incompatible",
    ALTERNATES filled). jobs: worker processes."""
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
    if STATS["untangled"] or STATS["repeats_left"]:
        print(f"compat: repeated pieces cut from the default master in {STATS['untangled']} glyphs; left in "
              f"{len(STATS['repeats_left'])}: {' '.join(STATS['repeats_left']) or '-'}", flush=True)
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
                untangled=sum(bool(r.get("untangled", {}).get("moved") is not None and not r["untangled"].get("refused"))
                              for r in report.values()),
                repeats_left={n: r["untangled"]["left"] for n, r in sorted(report.items()) if r.get("untangled", {}).get("left")},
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
    italic, rebuild = "--italic" in argv, "--no-rebuild" not in argv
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
