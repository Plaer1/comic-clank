"""S3 comicify: Fira Code glyphs restyled to Comic Clank. OWNER: S3 worker.

Contract:
  fira_glyphs(weight, s, emb_target_stem) -> GlyphSet
    All Fira glyphs (UPM 1000, Fira names, origin="fira"), stem-matched to
    config.stem(weight[, dyslexic]), corners/terminals rounded, dynamics at
    strength `s`. Box drawing / blocks / braille / powerline stay sharp and
    keep their tiling geometry. Widths stay Fira's (600 per cell); S4/S7 respace.

Placeholder below returns raw Fira at the nearest wght.
"""
from . import glyphs


def fira_glyphs(weight, s, target_stem):
    return glyphs.fira({"Light": 300, "Regular": 340, "Bold": 480}[weight])
