"""marks.add_missing: the combining small letters U+0363-036F and U+035B (the family's own letters at 0.55, grown
back toward the accents' stroke), on the Slab stage at two weights (slab.slabify: about 5 minutes). The Dyslexic
thin tops are checked in tests/test_s9_dyslexic.py."""
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import family, marks, sans, slab, unweld  # noqa: E402
from pipeline.geom import embolden, rect, stem_widths, union  # noqa: E402

SMALL = [0x35B] + list(range(0x363, 0x370))


@lru_cache(maxsize=None)
def slab_marks(w):
    """The small letters of Comic Clank Slab at weight w, as features_for draws them (from the slabbed letters)."""
    gs = slab.slabify(unweld.unweld(family._base("Bold", False, False, flat=True)), "Slab", w, False)
    out, _ = marks.add_missing(gs, False, False)
    return {u: sans.ink(out[f"uni{u:04X}"].path) for u in SMALL}


def test_slab_small_letters_follow_the_weight():
    """Slab keeps its accents at Regular's weight from Regular up (slab.params) while the stems grow on. The small
    letters were grown toward that fixed stroke less and less as the stem grew, so they lost ink with every weight
    (ͣ Regular to Medium 0.974). They are grown as at Regular now and follow their letter."""
    reg, med = slab_marks("Regular"), slab_marks("Medium")
    falls = {chr(u): round(med[u] / reg[u], 3) for u in SMALL if med[u] < 0.98 * reg[u]}
    assert not falls, falls


def test_small_i_dot_steps_clear():
    """The small i of a mark grows in full: a dot too near its stem is raised first (here 30 units away, d 17), and the
    growth is not damped. (0.25 of it kept the dot apart at Bold, and ͥ lost ink SemiBold to Bold: 0.928.)"""
    i = union(rect(0, 0, 60, 300), rect(0, 330, 60, 390))
    lifted = marks._dot_apart(i, 17)
    grown = marks._open(lifted, 17)
    assert sans.ink(grown) > 0.99 * sans.ink(embolden(lifted, 17))
    assert sans.ink(marks._open(i, 17)) < 0.99 * sans.ink(embolden(i, 17))  # without the lift: damped
    cs = sorted(grown.contours, key=lambda c: c.bounds[1])
    assert len(cs) == 2 and cs[1].bounds[1] - cs[0].bounds[3] >= marks.CLEAR - 1
    assert marks._dot_apart(rect(0, 0, 60, 300), 17) is not None  # one piece: nothing to raise


def test_growth_shut_altogether_is_refused():
    """The small m of Dyslexic Mono Bold: its legs 24 apart, grown by 14 each side, were one blob, which had no opening
    left to count as pinched."""
    m = union(union(rect(0, 0, 60, 300), rect(84, 0, 144, 300)), union(rect(168, 0, 228, 300), rect(0, 240, 228, 300)))
    q = marks._open(m, 14)
    assert len(stem_widths(q, 60)) == 3
    assert sans.ink(q) < sans.ink(embolden(m, 14))
