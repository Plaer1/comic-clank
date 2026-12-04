"""R2-polish: fast checks on stable inputs (Neue glyphs roughened the way the pipeline does it)."""
import pytest

from pipeline import config as C, glyphs, polish as P
from pipeline.geom import Path, bounds, clean, difference, embolden, rect, translate, union
from pipeline.glyphs import G, GlyphSet

CHARS = "oeasgnR&8@"


@pytest.fixture(scope="module")
def rough():
    """name -> (rough path, advance): embolden, then a sideways band union, like the Sans stages."""
    neue = glyphs.neue("Regular", False)
    cm = neue.by_unicode()
    out = {}
    for ch in CHARS:
        g = neue[cm[ord(ch)]]
        p = embolden(g.path, 3.5)
        band = P._build(P.segments(clean(p)))  # copy
        p = union(p, translate(difference(band, rect(-5000, 120, 5000, 5000)), 2.3, 0))
        out[ch] = (p, g.adv)
    return out


@pytest.fixture(scope="module")
def polished(rough):
    reps = {ch: {} for ch in rough}
    return {ch: P.polish_path(p, adv=adv, report=reps[ch]) for ch, (p, adv) in rough.items()}, reps


def test_refit_stays_within_tolerance(rough, polished):
    out, reps = polished
    for ch, (p, _) in rough.items():
        assert reps[ch]["how"] in ("refit", "retried"), (ch, reps[ch])
        ok, info = P.check(clean(p), out[ch])
        assert ok and info["dev"] <= P.MAX_DEV and info["counters"] and info["bounds"] <= P.MAX_BOUNDS, (ch, info)


def test_integer_points_and_fewer_of_them(rough, polished):
    out, _ = polished
    before = sum(P.stats(p)["points"] for p, _ in rough.values())
    after = sum(P.stats(p)["points"] for p in out.values())
    assert after <= 0.6 * before, (before, after)
    for p in out.values():
        assert all(z.real.is_integer() and z.imag.is_integer() for c in P.segments(p) for s in c for z in s)
    assert sum(P.stats(p)["short"] for p in out.values()) <= 0.2 * sum(P.stats(p)["short"] for p, _ in rough.values())


def test_counters_and_winding_preserved(rough, polished):
    out, _ = polished
    for ch, (p, _) in rough.items():
        assert P._signs(clean(out[ch])) == P._signs(clean(p)), ch
        assert abs(out[ch].area) == pytest.approx(abs(clean(p).area), rel=0.01)  # net area: holes still holes


def test_idempotent(polished):
    out, _ = polished
    for ch, p in out.items():
        rep = {}
        again = P.polish_path(p, report=rep)
        assert rep["how"] == "asis" and P.segments(again) == P.segments(p), (ch, rep)


def test_exact_only_rounds():
    box = union(rect(0, -260.4, 300.6, 950), rect(200.2, 100.3, 612.4, 400.7))  # overlapping cell pieces
    out = P.polish_path(box, exact=True, adv=612.4)
    pts = {(z.real, z.imag) for c in P.segments(out) for s in c for z in s}
    src = {(z.real, z.imag) for c in P.segments(clean(box)) for s in c for z in s}
    snap = P._snapper(612.4)
    assert pts == {(snap(complex(*z)).real, snap(complex(*z)).imag) for z in src}
    assert bounds(out) == (0, -260, 612, 950)
    assert all(len(s) == 2 for c in P.segments(out) for s in c)


def test_tile_edges_stay_flush():
    adv = 587.37  # proportional .seq piece: a round-cornered bar cut flat at both cell edges
    bar = clean(P._build(P.segments(rect(-80, 200, adv + 80, 290, 30))))
    piece = difference(difference(bar, rect(-500, -500, 0, 1500)), rect(adv, -500, 1500, 1500))
    out = P.polish_path(piece, adv=adv)
    assert bounds(out)[0] == 0 and bounds(out)[2] == round(adv)
    edges = [s for c in P.segments(out) for s in c if len(s) == 2 and s[0].real == s[1].real]
    assert {s[0].real for s in edges} == {0, round(adv)}
    assert all(abs(s[1].imag - s[0].imag) == 90 for s in edges)  # full height, corners kept
    top = union(rect(100, 500, 200, C.ASCENT), rect(120, 700, 180, C.ASCENT))
    assert bounds(P.polish_path(top, adv=600))[3] == C.ASCENT


def test_slivers_dropped_and_overlaps_removed():
    p = union(rect(0, 0, 100, 100), rect(50, 50, 150, 150))
    q = Path()
    for part in (p, rect(300, 300, 301.5, 302)):  # 3 units^2 sliver
        part.draw(q.getPen())
    out = P.polish_path(q)
    assert len(P.segments(out)) == 1 and abs(out.area) == pytest.approx(17500, abs=1)


def test_polish_set_is_new_and_counts(rough):
    gs = GlyphSet({ch: G(ch, p, adv, [ord(ch)]) for ch, (p, adv) in list(rough.items())[:3]})
    gs["blk"] = G("blk", rect(0, C.DESCENT, 600, C.ASCENT), 600, [0x2588])
    gs["blk.alt"] = G("blk.alt", rect(0.4, 0, 300.4, 400), 600)
    gs["space"] = G("space", Path(), 250, [32])
    gs.order = list(gs)
    before = {n: P.stats(g.path) for n, g in gs.items()}
    out = P.polish(gs, jobs=2)
    assert out is not gs and out.order == gs.order
    assert {n: P.stats(g.path) for n, g in gs.items()} == before  # input untouched
    assert P.STATS["exact"] + P.STATS["asis"] == 2 and P.STATS["refit"] + P.STATS["retried"] == 3 and P.STATS["fallback"] == 0
    assert bounds(out["blk"].path) == (0, C.DESCENT, 600, C.ASCENT)
    assert P.exact_names(gs) == {"blk", "blk.alt"}
