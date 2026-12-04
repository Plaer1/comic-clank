"""unweld: near pieces step apart without hitting a third, closed gaps open, acute joins stay. Synthetic shapes: fast."""
import sys
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parent.parent))
from pipeline import topology, unweld  # noqa: E402
from pipeline.geom import Path, bounds, clean, difference, intersect, rect, remap, union  # noqa: E402
from pipeline.glyphs import G, GlyphSet  # noqa: E402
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


def _disc(cx, cy, r):
    from pipeline.geom import embolden
    return embolden(rect(cx - 0.5, cy - 0.5, cx + 0.5, cy + 0.5), r)


def test_broad_weld_is_shared_out_where_it_stands():
    """Bold Italic ™: T and M met over the whole height of the bar; a thinning frees them only when the
    strokes are gone. The cores share the ink out, the seam is cut GAP wide, no piece moves."""
    p = union(_disc(0, 0, 150), _disc(290, 0, 150))
    assert topology.of_path(p) == (1, 0)
    q = unweld.share(p, 2)
    assert q is not None and topology.of_path(q) == (2, 0)
    assert max(abs(a - b) for a, b in zip(bounds(q), bounds(p))) < 1      # nothing moved
    assert 0.95 * abs(p.area) < abs(q.area) < abs(p.area)
    left, right = sorted(components(q), key=lambda c: bounds(c)[0])
    assert bounds(right)[0] - bounds(left)[2] > unweld.GAP - 6           # the seam is white, about GAP wide
    assert unweld.share(_disc(0, 0, 150), 2) is None                     # one blob: no cores to share


def test_shared_pieces_too_near_step_apart(monkeypatch):
    """Medium `***` cv16: share cut the weld of the first two and left the third where it stood, 0.6 units from the
    second (split, which share replaced there, stepped it away). After share, pieces nearer than 2 NEAR step apart."""
    p = _all(union(_disc(0, 0, 150), _disc(290, 0, 150)), rect(442.5, -200, 542.5, 200))   # a bar 2 units off
    q = unweld.share(p, 3)
    assert q is not None and topology.of_path(q) == (3, 0) and not _gaps_ok(q)
    r = unweld._settled(q)
    assert topology.of_path(r) == (3, 0) and _gaps_ok(r)
    assert unweld._apart(_all(rect(0, 0, 20, 100), rect(60, 0, 80, 100))) is None   # nothing near: nothing moves
    # Bold Italic `<*`: a step that leaves the pieces no less near (4.4 apart to 0.6) is not taken
    worse = _all(union(_disc(0, 0, 150), _disc(290, 0, 150)), rect(441, -200, 541, 200))
    monkeypatch.setattr(unweld, "_apart", lambda p: worse)
    assert unweld._settled(q) is q


def test_one_piece_by_design_is_bridged():
    """Light Ԩ: the hook stood 12 units under the stem it continues (one piece from Regular up)."""
    p = _all(rect(0, 0, 100, 500), rect(0, -200, 100, -12))
    q = unweld.join(p, 1)
    assert q is not None and topology.of_path(q) == (1, 0)
    assert max(abs(a - b) for a, b in zip(bounds(q), bounds(p))) < 1
    assert abs(q.area) - abs(p.area) < 12 * 100 + 400                    # the bridge, no more
    assert unweld.join(_all(rect(0, 0, 100, 500), rect(0, -200, 100, -60)), 1) is None   # too far apart: left


def test_short_crack_is_filled_long_shut_slot_is_opened():
    """A crack (a bite a boolean left) fills; a slot the weight shut between two strokes (the feet of a heavy
    Ω, 2 to 7 units apart) opens to more than 2 TIGHT, along its length only; pieces and holes stay."""
    crack = difference(rect(0, 0, 300, 300), rect(147, 270, 153, 300))   # 6 units wide, 30 deep
    q = unweld.unslit(crack)
    assert q is not None and topology.of_path(q) == (1, 0) and unweld.tight(q) < unweld.TIGHT_FLOOR
    assert abs(q.area) > abs(crack.area) and max(abs(a - b) for a, b in zip(bounds(q), bounds(crack))) < 1
    feet = difference(difference(rect(0, 0, 300, 300), rect(100, 100, 200, 200)), rect(148, -5, 152, 100))
    assert topology.of_path(feet) == (1, 0)                              # the counter runs out between the feet
    q = unweld.unslit(feet)
    assert q is not None and topology.of_path(q) == (1, 0) and unweld.tight(q) < unweld.TIGHT_FLOOR
    assert abs(q.area) < abs(feet.area) and max(abs(a - b) for a, b in zip(bounds(q), bounds(feet))) < 1
    x0, _, x1, _ = bounds(intersect(difference(rect(100, 0, 200, 100), q), rect(0, 40, 300, 60)))
    assert 2 * unweld.TIGHT < x1 - x0 < 4 * unweld.TIGHT                  # the slot, about 12 units wide now
    assert unweld.unslit(rect(0, 0, 300, 300)) is None


def test_references_keep_to_their_own_source():
    """Comic Neue draws ™ in two pieces in every master; Fira's one-piece ™ is no excuse for a weld."""
    assert (1, 0) in topology.also_ok()[0x2122] and topology.drawn_by_source()[0x2122] == {(2, 0)}
    assert unweld.picture_letters()["uni2405"] == 3                      # ␅: E N Q, one piece each
    assert unweld.neue_name_reference()["uni030B.case"] == (2, 0)        # Neue's own alternate: two strokes


def test_letters_side_by_side_share_a_broad_weld():
    """Dyslexic Medium ␅: N and Q met over their whole height and every thinning broke the strokes before it
    parted them; the letters' own columns stand in for the cores. Nothing moves."""
    p = _all(rect(0, 0, 200, 200), union(rect(220, 0, 420, 200), rect(415, 0, 615, 200)))
    assert topology.of_path(p) == (2, 0) and unweld.share(p, 3) is None
    seeds = unweld._side_by_side(unweld.clean(p), 3)
    q = unweld.share(p, 3, seeds=seeds)
    assert q is not None and topology.of_path(q) == (3, 0)
    assert max(abs(a - b) for a, b in zip(bounds(q), bounds(p))) < 1


def test_rubbish_growth_is_no_weld(monkeypatch):
    """Medium 🆭: skia grew the ring by 7 into a disc (its counter wound like ink), so the M inside read as
    welded to the ring at any distance, and nudge shrank it pass after pass. A weld must be confirmed by
    both pieces grown by 2 NEAR reaching the other."""
    ring = difference(rect(0, 0, 600, 600), rect(100, 100, 500, 500))
    inner = rect(150, 150, 450, 450)                                     # 50 units clear of the ring
    p = _all(ring, inner)
    real = unweld.embolden

    def rubbish(q, d):
        if d == unweld.NEAR and abs(abs(q.area) - 200000) < 1:           # the ring, at NEAR: its counter filled
            return rect(-d, -d, 600 + d, 600 + d)
        return real(q, d)
    monkeypatch.setattr(unweld, "embolden", rubbish)
    assert unweld.nudge(p) is None                                      # nothing near: nothing moves or shrinks


def test_weld_on_the_line_still_counts(monkeypatch):
    """SemiBold Greek breathing 13.8 units under the perispomeni: the growths by NEAR met, the growth by 2 NEAR
    fell short (skia's offset of a curve). The confirmation must not overrule a weld the NEAR rule sees."""
    p = _all(rect(0, 0, 20, 100), rect(33.9, 0, 53.9, 100))            # two bars (no dots) 13.9 apart: under 2 NEAR
    real = unweld.embolden
    monkeypatch.setattr(unweld, "embolden", lambda q, d: real(q, d - 0.3 if d >= 2 * unweld.NEAR else d))
    q = unweld.nudge(p)
    assert q is not None and topology.of_path(q) == (2, 0)
    a, b = sorted(components(q), key=lambda c: bounds(c)[0])
    assert bounds(b)[0] - bounds(a)[2] > 2 * unweld.NEAR                 # stepped apart, as before


def test_opening_that_drops_a_stroke_is_no_hairline(monkeypatch):
    """Slab SemiBold %% cv18: the opening's growth back dropped half a slash (13.6% of the ink, under dehair's 15%),
    and dehair took it for hairlines. An opening keeps the glyph's core; one that does not is left."""
    from pipeline import glyphs as G
    bars = _all(*(rect(100 * k, 0, 100 * k + 40, 400) for k in range(8)))
    bars = _all(union(bars, _all(*(rect(100 * k + 39, 200, 100 * k + 90, 204) for k in range(7)))))   # hairline fins
    gs = G.GlyphSet({"x": G.G("x", bars, 800, [0x78])})
    assert unweld.dehair(gs)["x"].path is not bars                         # the fin is a hairline: opened
    real = unweld.embolden

    def drop(q, d):                                                      # the growth back loses half a middle bar
        out = real(q, d)
        return difference(out, rect(290, -10, 320, 410)) if d == 4.0 else out
    monkeypatch.setattr(unweld, "embolden", drop)
    assert unweld.dehair(gs)["x"].path is bars                             # rubbish: left as it was


def test_rubbish_reading_does_not_block_a_fix(monkeypatch):
    """Serif Dyslexic Bold Ѧ: skia's closing read 7,000 units^2 of slit (white wider than a closing fills)
    before and after its two slots were opened, so the fix was refused. Then the narrow white must shrink."""
    crack = difference(rect(0, 0, 300, 300), rect(147, 270, 153, 300))   # 6 units wide, 30 deep
    monkeypatch.setattr(unweld, "tight", lambda p, r=unweld.TIGHT, floor=unweld.TIGHT_FLOOR: 7000.0)
    q = unweld.unslit(crack)
    assert q is not None and topology.of_path(q) == (1, 0) and abs(q.area) > abs(crack.area)


def test_slit_measure_counts_only_narrow_white(monkeypatch):
    """The audit's slit: white a closing by 4 fills and no wider than 8. Wider white is skia's rubbish, and a
    reading where the closing itself is rubbish is no reading: the glyph is then unmeasured."""
    crack = difference(rect(0, 0, 300, 300), rect(147, 270, 153, 300))   # 6 units wide, 30 deep: 180 units^2
    assert 100 < unweld.narrow(crack) < 400 and abs(unweld.narrow(crack) - unweld.tight(crack)) < 60
    assert unweld.narrow(rect(0, 0, 300, 300)) == 0
    wide = difference(rect(0, 0, 300, 300), rect(140, 0, 165, 300))       # 25 units wide: no slit
    assert unweld.narrow(wide) == 0
    real = unweld.embolden
    monkeypatch.setattr(unweld, "embolden", lambda q, d: rect(-900, -900, 1200, 1200) if d > 3 else real(q, d))
    assert unweld.narrow(crack) is None


def _quad(*pts):
    q = Path()
    pen = q.getPen()
    pen.moveTo(pts[0])
    for pt in pts[1:]:
        pen.lineTo(pt)
    pen.closePath()
    return q


def test_half_zhe_lands_on_the_right_stem():
    """Ԫ: Д (a frame with two stems) and the right half of Ж. The half's stem lands on Д's right stem, so Д's
    counter is the only hole: at mid height Ж's stem is joined to its arms by the crossbar, and read there the half
    starts at the crossbar's left end and lands a bar length off, with slots that close counters of their own."""
    from pipeline import rare
    d = difference(rect(0, 0, 300, 400), rect(60, 40, 240, 360))
    zh = _all(rect(200, 0, 260, 400), rect(60, 190, 420, 210))             # the stem, the crossbar
    for arm in (((260, 270), (420, 380), (420, 400), (260, 330)), ((260, 70), (420, 20), (420, 40), (260, 130)),
                ((40, 270), (200, 380), (200, 400), (40, 330)), ((40, 70), (200, 20), (200, 40), (40, 130))):
        zh = union(zh, _quad(*arm))
    got = rare._dzzhe(d, zh)
    assert got is not None and topology.of_path(got[0]) == (1, 1)


def test_extra_pockets_are_opened():
    """A pocket closed by touching strokes opens to the outside; the glyph's main counter is kept."""
    from pipeline import rare
    p = difference(rect(0, 0, 300, 300), union(rect(50, 50, 250, 150), rect(200, 190, 290, 240)))
    assert topology.of_path(p) == (1, 2)
    q = rare._open(p, 18)
    assert q is not None and topology.of_path(q) == (1, 1) and abs(q.area) < abs(p.area)
    # a sliver of a pocket (under FILL_POCKET) is filled, not opened with a slot
    small = difference(rect(0, 0, 300, 300), union(rect(50, 50, 250, 150), rect(270, 200, 290, 220)))
    q = rare._open(small, 18)
    assert q is not None and topology.of_path(q) == (1, 1) and abs(q.area) > abs(small.area)


def test_white_of_a_counter_is_not_filled_away():
    """Serif Dyslexic Mono Medium Italic Ѧ: the narrow part of a counter is slit white too; filling it left a
    speck of the counter (4,332 -> 77 units^2) and the same count of holes. A fill must keep each counter."""
    # a counter: a room in a block, and a slot 6 wide running down from it between walls 10 thin (too thin to widen)
    p = difference(union(rect(-50, 240, 76, 340), rect(0, 0, 26, 240)), union(rect(3, 260, 23, 300), rect(10, 20, 16, 262)))
    assert topology.of_path(p) == (1, 1) and unweld.tight(p) > unweld.TIGHT_FLOOR
    q = unweld.unslit(p)
    before = unweld._hole_areas(unweld.clean(p))
    after = unweld._hole_areas(q) if q is not None else before
    assert len(after) == len(before) and all(b >= 0.85 * a for a, b in zip(before, after))


def test_a_fractions_bar_stays():
    """By ink the piece that stays put was the bar at some weights and a figure at others: Medium Italic ⅔'s bar
    walked 65 units right, off its figures."""
    bar_ = remap(rect(0, 0, 560, 40), lambda x, y: (x, y + 0.55 * x + 150))
    p = union(union(bar_, rect(20, 328, 240, 628)), rect(300, 0, 560, 309))
    moved = {}
    for bar in (False, True):
        q = unweld.nudge(p, dots=False, bar=bar)
        wide = max((c.bounds for c in q.contours), key=lambda b: b[2] - b[0])
        moved[bar] = abs(wide[0]) > 1 or abs(wide[1] - 150) > 1
    assert moved == {False: True, True: False}


def test_pieces_in_one_ring_stay_over_each_other():
    """🅯's head and body, a unit apart at Dyslexic Bold, no room in the ring: the head could only step sideways, and
    walked 55 units off the body in six passes. Both are drawn a little smaller."""
    ring = difference(rect(0, 0, 650, 650), rect(90, 90, 560, 545))
    p = _all(ring, rect(226, 110, 424, 400), rect(270, 401, 380, 530))
    q = unweld._apart(p)
    body, head = sorted(components(q), key=lambda c: bounds(c)[1])[1:]
    for c in (body, head):
        assert abs(bounds(c)[0] + bounds(c)[2] - 650) < 1
    assert topology.of_path(q) == topology.of_path(p) and bounds(head)[1] - bounds(body)[3] >= 2 * unweld.NEAR - 3


def test_crossing_outlines_are_drawn_once():
    """ѫ of Serif Mono Bold Italic had a loop that counted 2,698 units^2 twice: the font was no longer its master."""
    p = Path()
    pen = p.getPen()
    pen.moveTo((0, 0))
    for pt in ((300, 0), (300, 200), (120, 200), (120, 50), (180, 50), (180, 260), (0, 260)):  # a spur laid over the square
        pen.lineTo(pt)
    pen.closePath()
    square = rect(0, 0, 200, 200)
    gs = GlyphSet({"a": G("a", p, 320, [0x61], "fira"), "b": G("b", square, 220, [0x62], "fira")})
    assert abs(abs(p.area) - abs(clean(p).area)) > 100
    out = unweld.uncross(gs)
    q = out["a"].path
    assert abs(abs(q.area) - abs(clean(p).area)) < 1 and abs(abs(q.area) - abs(clean(q).area)) < 1
    assert out["b"].path is square
