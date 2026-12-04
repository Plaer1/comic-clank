"""Point-compatible masters: fast checks on stable inputs (Comic Neue's three masters, polished)."""
import pytest

from pipeline import compat as K, glyphs, polish as P, topology
from pipeline.geom import rect, union
from pipeline.glyphs import G, GlyphSet

CHARS = "oeasgnR&8k"
WEIGHTS = ("Light", "Regular", "Bold")


@pytest.fixture(scope="module")
def masters():
    out = {}
    for w in WEIGHTS:
        neue = glyphs.neue(w, False)
        cm = neue.by_unicode()
        out[w] = GlyphSet({ch: G(ch, P.polish_path(neue[cm[ord(ch)]].path, adv=neue[cm[ord(ch)]].adv), neue[cm[ord(ch)]].adv)
                           for ch in CHARS})
    return out


@pytest.fixture(scope="module")
def done(masters):
    out = K.compatible(masters, jobs=1)
    return out, dict(K.REPORT)


def test_same_structure_everywhere(done):
    out, rep = done
    for ch in CHARS:
        assert rep[ch]["how"] in ("same", "aligned"), (ch, rep[ch])
        sig = K.signature(out["Regular"][ch].path)
        assert sig and all(K.signature(out[w][ch].path) == sig for w in WEIGHTS), ch


def test_shapes_and_advances_stay(masters, done):
    out, rep = done
    for ch in CHARS:
        for w in WEIGHTS:
            old, new = masters[w][ch], out[w][ch]
            assert new.adv == old.adv
            assert P.deviation(new.path, old.path) <= K.MAX_DEV, (ch, w)
            assert topology.of_path(new.path) == topology.of_path(old.path), (ch, w)
            assert all(z == K._round(z) for c in P.segments(new.path) for s in c for z in s), (ch, w)


def test_inputs_are_not_touched(masters, done):
    before = {w: {ch: K.signature(g.path) for ch, g in gs.items()} for w, gs in masters.items()}
    K.compatible(masters, jobs=1)
    assert before == {w: {ch: K.signature(g.path) for ch, g in gs.items()} for w, gs in masters.items()}


def test_interpolation_keeps_topology(done):
    out, _ = done
    for ch in CHARS:
        cons = {w: P.segments(out[w][ch].path) for w in WEIGHTS}
        topo = topology.of_path(out["Regular"][ch].path)
        for a, b in (("Light", "Regular"), ("Regular", "Bold")):
            for t in (0.25, 0.5, 0.75):
                assert K._sound(P._build(K._mix(cons[a], cons[b], t)), topo), (ch, a, b, t)


def test_second_run_changes_nothing(done):
    out, _ = done
    again = K.compatible(out, jobs=1)
    for ch in CHARS:
        assert K.REPORT[ch]["how"] == "same", (ch, K.REPORT[ch])
        assert all(P.segments(again[w][ch].path) == P.segments(out[w][ch].path) for w in WEIGHTS)


def test_odd_master_is_remade_or_listed(masters):
    # Bold gets an extra piece: no common structure exists
    odd = {w: masters[w]["o"].path for w in WEIGHTS}
    odd["Bold"] = union(odd["Bold"], rect(900, 0, 950, 50))
    out, rep = K.compatible_paths(odd, rebuild=False)
    assert rep["how"] == "incompatible" and "Bold" in rep["why"]
    assert all(out[w] is odd[w] for w in WEIGHTS)
    # Light and Regular still share a structure; Bold stands alone. Every drawing covers all masters.
    assert rep["groups"] == [["Light", "Regular"], ["Bold"]]
    first, second = rep["alternates"]
    assert first["range"] == (300, 550) and second["range"] == (550, 700)
    for alt in rep["alternates"]:
        assert len({str(K.signature(alt["paths"][w])) for w in WEIGHTS}) == 1
        for w in alt["masters"]:
            assert P.deviation(alt["paths"][w], odd[w]) <= K.MAX_DEV
    assert first["paths"]["Bold"] is first["paths"]["Regular"] and second["paths"]["Light"] is odd["Bold"]
    out, rep = K.compatible_paths(odd)  # the default: Bold is remade from Regular, same box and ink as its own
    assert rep["how"] == "fallback" and list(rep["rebuilt"]) == ["Bold"] and rep["rebuilt"]["Bold"]["from"] == "Regular"
    assert rep["rebuilt"]["Bold"]["kept"] == 1.0 and abs(rep["rebuilt"]["Bold"]["area"] - 1) < 0.03
    assert K.signature(out["Bold"]) == K.signature(out["Regular"]) == K.signature(out["Light"])
    assert P.segments(out["Regular"]) != [] and P.deviation(out["Light"], odd["Light"]) <= K.MAX_DEV


def test_default_master_has_no_repeated_pieces(monkeypatch):
    """The variable compile converts every cubic with the other masters' (cu2qu) and runs no filter: a
    zero-length curve in Regular, where another master has a tiny loop, became repeated zero-length pieces
    (fontbakery overlapping_path_segments). The clean-up cuts them in every master alike."""
    def contour(mid):
        z = complex(100, 100)
        return [(0j, complex(100, 0)), (complex(100, 0), complex(100, 30), complex(100, 70), z),
                mid, (mid[-1], mid[-1] + complex(-30, 0), complex(30, 100), complex(0, 100)), (complex(0, 100), 0j)]
    p = complex(100, 100)
    res = {"Light": [contour((p, p + complex(3, -1), p + complex(-2, 3), p + complex(1, 2)))],
           "Regular": [contour((p, p, p, p))],
           "Bold": [contour((p, p + complex(2, -2), p + complex(-1, 4), p + complex(2, 1)))]}
    assert K._repeats(K._pieces(res, "Regular"))
    new, rep = K._untangle(res, "Regular")
    assert not K._repeats(K._pieces(new, "Regular")) and not rep.get("refused") and rep["left"] == 0, rep
    assert all([len(s) for s in new[w][0]] == [len(s) for s in new["Regular"][0]] for w in new)
    assert all(P.deviation(P._build(new[w]), P._build(res[w])) <= K.MOVE for w in new)
    assert K._untangle(new, "Regular") == (new, {})   # nothing left to do
    old = {w: P._build(res[w]) for w in res}
    assert K._untangle(res, "Regular", old)[1]["left"] == 0
    monkeypatch.setattr(K, "MOVE", 0.01)   # the moves are bounded: past the bound nothing changes
    for drawn in (None, old):
        kept, rep = K._untangle(res, "Regular", drawn)
        assert kept is res and rep["refused"] and rep["left"] > 0, rep


def test_tiny_repeats_go_from_every_master():
    """Two zero-length lines at one point in Regular, in a run of unit segments with no room to space them
    out (Sans italic less_less.liga): one of them goes from every master, which keeps them compatible."""
    def contour(ys):
        side = [(complex(100, a), complex(100, b)) for a, b in zip(ys, ys[1:])]
        return [(0j, complex(100, 0)), *side, (complex(100, ys[-1]), complex(0, ys[-1])), (complex(0, ys[-1]), 0j)]
    res = {w: [contour(list(range(15)))] for w in ("Light", "Bold")}
    res["Regular"] = [contour([0, 1, 2, 3, 3, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])]
    assert K._repeats(K._pieces(res, "Regular"))
    new, rep = K._untangle(res, "Regular")
    assert not K._repeats(K._pieces(new, "Regular")) and rep["dropped"] == 1 and rep["left"] == 0, rep
    assert all(len(new[w][0]) == len(res[w][0]) - 1 for w in new)
    assert len({str(K.signature(P._build(new[w]))) for w in new}) == 1
    assert all(P.deviation(P._build(new[w]), P._build(res[w])) <= 1 for w in new)
