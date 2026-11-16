"""unweld: near pieces step apart without hitting a third, closed gaps open, acute joins stay. Synthetic shapes: fast."""
import sys
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from pipeline import topology, unweld  # noqa: E402
from pipeline.geom import Path, bounds, difference, rect, union  # noqa: E402
from pipeline.sans import components  # noqa: E402


def _all(*ps):
    out = Path()
    for p in ps:
        out.addPath(p)
    return out


def _gaps_ok(p, least=2 * unweld.NEAR - 3):
    parts = components(p)
    return not unweld._welds(parts, [bounds(c) for c in parts], least / 2)


def test_two_pieces_step_apart():
    p = _all(rect(0, 0, 300, 500), rect(100, 504, 200, 600))  # 4 units over the letter
    q = unweld.nudge(p)
    assert q is not None and topology.of_path(q) == (2, 0) and _gaps_ok(q)
    assert unweld.nudge(q) is None  # settled: a second pass moves nothing


def test_piece_between_two_others_does_not_bounce():
    """Slab Bold Italic ἧ: the breathing sat 6 units under the circumflex and bounced between it and the letter."""
    letter, mid, top = rect(0, 0, 400, 500), rect(150, 520, 250, 700), rect(50, 706, 350, 800)
    p = _all(letter, mid, top)
    for _ in range(6):
        r = unweld.nudge(p)
        if r is None:
            break
        p = r
    assert r is None and topology.of_path(p) == (3, 0) and _gaps_ok(p)
    assert bounds(components(p)[-1])[0] == 0 and bounds(p)[1] == 0  # the letter did not move


def test_mark_beside_a_stem_steps_sideways_not_down():
    """Mono Ἲ: the accent slid down along the leg of A, 50 units in six passes."""
    letter, mark = rect(200, 0, 500, 700), rect(120, 500, 196, 690)
    q = unweld.nudge(_all(letter, mark))
    m = min(components(q), key=lambda c: abs(c.area))
    assert bounds(m)[1] > 480 and bounds(m)[2] <= 200 - 2 * unweld.NEAR + 3


def test_closed_slot_opens_and_acute_join_stays():
    slot = union(union(rect(0, 0, 100, 500), rect(103, 0, 200, 500)), rect(0, 400, 200, 500))  # legs 3 units apart
    q, d = unweld._open_piece(slot, 100)
    assert d and unweld.tight(q) < unweld.TIGHT_FLOOR / 2 and topology.of_path(q) == (1, 0)
    assert [round(v) for v in bounds(q)] == [0, 0, 200, 500]
    wedge = Path()
    pen = wedge.getPen()
    for i, pt in enumerate([(0, 0), (400, 0), (400, 600), (300, 600), (200, 30), (100, 600), (0, 600)]):  # a V notch of 20 degrees
        (pen.lineTo if i else pen.moveTo)(pt)
    pen.closePath()
    assert unweld._open_piece(wedge, 100)[1] == 0
    plain = difference(rect(0, 0, 300, 300), rect(100, 100, 200, 200))
    assert unweld._open_piece(plain, 100)[1] == 0


def test_results_stay_on_the_grid():
    """After the curve refit the outlines are on the integer grid; a pass that hands over skia's own outline
    (quadratics, fractional points, specks) must not take a glyph off it."""
    from pipeline.geom import embolden
    like = difference(rect(0, 0, 300, 300), rect(100, 100, 200, 200))
    q = embolden(like, 3.3)
    q.addPath(rect(400, 400, 403, 403))  # a speck
    assert unweld.on_grid(like) and not unweld.on_grid(q)
    s = unweld.snap(q, like)
    assert unweld.on_grid(s) and topology.of_path(s) == (1, 1) and len(list(s.contours)) == 2
    assert abs(abs(s.area) - abs(embolden(like, 3.3).area)) < 0.01 * abs(s.area)
    assert unweld.snap(q, q) is q  # made from an outline off the grid (before the refit): left alone
    two = _all(rect(0, 0, 300, 500), rect(100, 504, 200, 600))
    assert unweld.on_grid(unweld.nudge(two))  # pieces step by whole units


def test_mono_fit_rejects_a_collapsed_counter():
    """Dyslexic Mono Bold ᾋ: the weight put back after condensing left 45 units^2 of A's counter; pieces and holes still matched."""
    from pipeline import mono
    a = difference(rect(0, 0, 300, 300), rect(120, 120, 180, 170))    # counter 3000
    assert mono._worse(a, difference(rect(0, 0, 300, 300), rect(145, 140, 155, 150)))      # 100: filled
    assert not mono._worse(a, difference(rect(0, 0, 210, 300), rect(84, 120, 126, 170)))   # condensed to 0.7: 2100
    assert not mono._worse(rect(0, 0, 300, 300), rect(0, 0, 200, 300))


def test_at_keeps_its_bowl_open():
    """Comic Neue Bold closes the bowl of the a in @; the owner wants Regular's structure at every weight."""
    from pipeline import glyphs
    for it in (False, True):
        bold, reg = glyphs.neue("Bold", it), glyphs.neue("Regular", it)
        p = bold[bold.by_unicode()[0x40]].path
        assert topology.of_path(p) == (1, 1)
        q = unweld.open_at(p, 96)
        assert q is not None and topology.of_path(q) == (1, 0) and abs(q.area) > 0.95 * abs(p.area)
        assert unweld.tight(q, 8) < unweld.TIGHT_FLOOR             # a real gap: nothing under 16 units left where it was cut
        assert unweld.open_at(q, 96) is None                       # settled
        assert unweld.open_at(reg[reg.by_unicode()[0x40]].path, 63) is None   # Regular is open as drawn: not touched


def test_hairline_weld_that_closes_a_counter_is_cut():
    """Serif Mono Bold ᾨ: the slab feet of Ω met and shut the white of the letter in."""
    arch = difference(rect(0, 0, 400, 500), rect(100, 0, 300, 400))                 # an open arch: no hole
    shut = union(arch, rect(100, 0, 300, 30))                                       # feet joined by a bar 30 high
    assert topology.of_path(shut) == (1, 1)
    q = unweld._uncork(unweld.clean(shut), (1, 0))
    assert q is not None and topology.of_path(q) == (1, 0) and abs(q.area) > 0.995 * abs(shut.area)
    assert unweld._uncork(unweld.clean(difference(rect(0, 0, 400, 400), rect(100, 100, 300, 300))), (1, 0)) is None  # a real ring: walls too thick


def test_at_measure_and_redraw():
    """The @ of SemiBold and up was a blot (an a with a slit cut in it): the measure says so, and the
    redraw from Comic Neue Regular's @ reads, at the same box, one piece and no hole."""
    from pipeline import glyphs
    from pipeline.geom import embolden
    reg = glyphs.neue("Regular", False)
    at = unweld.clean(reg[reg.by_unicode()[0x40]].path)
    m = unweld.at_measure(at)
    assert (m["pieces"], m["holes"]) == (1, 0) and m["counter"] > 130 and m["ring"] > 90, m
    blot = unweld.open_at(unweld.clean(embolden(at, 34)), 130) or unweld.clean(embolden(at, 34))  # a heavy weight's @
    mb = unweld.at_measure(blot)
    assert not unweld.at_keep(mb, "Sans", "Bold") and not unweld.at_readable(mb, 1.0, unweld.AT_KEEP_COUNTER, unweld.AT_KEEP_RING), mb
    q = unweld.at_redraw(blot, at, mb["stroke"])
    assert q is not None
    mq = unweld.at_measure(q)
    w = bounds(blot)[2] - bounds(blot)[0]
    assert unweld.at_readable(mq, unweld.AT_MARGIN) and mq["counter"] >= unweld.AT_TEXT_COUNTER * w, mq
    assert max(abs(a - b) for a, b in zip(bounds(q), bounds(blot))) <= 10
    assert unweld.at_keep(m, "Sans", "Regular") and not unweld.at_keep(m, "Slab", "Regular")  # owner: Slab redrawn at every weight
