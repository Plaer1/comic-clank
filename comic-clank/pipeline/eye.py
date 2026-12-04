"""Clank eye glyphs: add the baked Open Clank mark to a glyph set. Parent-owned.

Outlines come from sources/clank-eye/eye.json (scripts/make_clank_eye.py). They are
upright in every style, including italics.
"""
import json
from functools import lru_cache

from fontTools.svgLib.path import parse_path

from . import config as C
from .glyphs import G, GlyphSet
from .geom import Path

SOURCE = C.ROOT / "sources" / "clank-eye" / "eye.json"


@lru_cache(maxsize=None)
def _data():
    return json.loads(SOURCE.read_text())


def _path(d):
    p = Path()
    parse_path(d, p.getPen())
    return p


def add_eye(gs, family, weight):
    """New GlyphSet with clank.eye (U+E100) and clank.eye.solid (U+E101) appended."""
    f = C.FAMILIES[family]
    variant = "/slab" if f.get("slab") else "/mono" if f["mono"] else ""
    out = GlyphSet(gs).copy_meta(gs)
    for name, code in C.EYE.items():
        e = _data()[f"{name}/{weight}{variant}"]
        out[name] = G(name, _path(e["d"]), e["adv"], [code], "built")
        if name not in out.order:
            out.order.append(name)
    return out


# Typed shortcuts (owner-chosen spelling). Longest first, so _dark wins.
SHORTCUTS = {":clanker_eyeluminatti_dark:": "clank.eye.solid", ":clanker_eyeluminatti:": "clank.eye"}


def fea(gs):
    """liga rules turning each shortcut into its eye glyph. Empty if a letter is missing."""
    cm = gs.by_unicode()
    rules = []
    for text, glyph in SHORTCUTS.items():
        if glyph not in gs or any(ord(c) not in cm for c in text):
            return ""
        rules.append(f"    sub {' '.join(cm[ord(c)] for c in text)} by {glyph};")
    return "\nfeature liga {\n" + "\n".join(rules) + "\n} liga;\n"
