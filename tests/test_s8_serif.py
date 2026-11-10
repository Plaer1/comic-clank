"""S8: slab detection, i/j dots, spacing, calt advances. Serif vs Sans from family.build."""
import sys
from functools import lru_cache
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # no package config; same as scripts/build.py

from pipeline import family, features, serif
from pipeline.geom import bounds, intersect, is_empty, translate
from pipeline.proof import names_for_text

AZ = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


@lru_cache(maxsize=None)
def pair(w, it):
    return family.build("Sans", w, it), family.build("Serif", w, it)


def slabs(gs, w, it, text):
    rep = {}
    serif.serifize(gs, w, it, report=rep)
    return {c: rep[n] for c, n in zip(text, names_for_text(gs, text))}


@pytest.mark.parametrize("it", [False, True])
def test_bar_letters_get_slabs(it):
    sans, _ = pair("Regular", it)
    got = slabs(sans, "Regular", it, "BDEFPRHnmrupdl")
    assert all(got.values()), got


@pytest.mark.parametrize("it", [False, True])
def test_dots_never_slabbed(it):
    sans, srf = pair("Regular", it)
    for n in names_for_text(sans, "ij"):
        dot = lambda g: max(g.path.contours, key=lambda c: c.bounds[1]).bounds
        a, b = dot(sans[n]), dot(srf[n])
        assert b[2] - b[0] == pytest.approx(a[2] - a[0], abs=0.5)


def test_input_untouched_and_non_letters_sans():
    sans, srf = pair("Regular", False)
    before = {n: (g.adv, bounds(g.path)) for n, g in sans.items()}
    serif.serifize(sans, "Regular", False)
    assert {n: (g.adv, bounds(g.path)) for n, g in sans.items()} == before
    for n in names_for_text(sans, "0123456789.,;:!?(){}[]<>=+-*/#%&@"):
        assert srf[n].adv == sans[n].adv and bounds(srf[n].path) == bounds(sans[n].path)


@pytest.mark.parametrize("w,it", [("Regular", False), ("Bold", True)])
def test_no_new_collisions(w, it):
    def hits(gs):
        names = names_for_text(gs, AZ)
        return {(a, b) for a in names for b in names
                if bounds(gs[a].path)[2] > gs[a].adv + bounds(gs[b].path)[0]
                and not is_empty(intersect(gs[a].path, translate(gs[b].path, gs[a].adv)))}
    sans, srf = pair(w, it)
    assert hits(srf) <= hits(sans)


def test_calt_advances_follow_sources():
    sans, srf = pair("Regular", False)
    for n, s in features.calt_sources().items():
        if n in sans and s in sans:
            assert srf[n].adv - srf[s].adv == pytest.approx(sans[n].adv - sans[s].adv, abs=0.01), n


def test_greek_lowercase_stays_sans():
    sans, srf = pair("Regular", False)
    names = names_for_text(sans, "αβγδεζηθικλμνξοπρστυφχψωάέήίόύώ")
    assert names and all(srf[n].adv == sans[n].adv and bounds(srf[n].path) == bounds(sans[n].path) for n in names)
    assert all(slabs(sans, "Regular", False, "ΓΠΗΜΝ").values())  # Greek capitals keep slabs
    assert all(slabs(sans, "Regular", False, "пнишр").values())  # Cyrillic lowercase keeps slabs
