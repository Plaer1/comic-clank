"""S2 sans-weight: Comic Neue Latin core, made Comic Clank weight. OWNER: S2 worker.

Contract:
  latin_core(weight, italic, s, emb) -> GlyphSet
    Every Neue glyph for (weight, italic), emboldened by `emb` per side plus the
    dyslexic dynamics at strength `s` (x-height lift, bottom weight, tracking), as
    approved in the mockup (.clanker/artifacts/mockup/mockup.py: dynamics()).
    Glyphs keep Neue names and unicodes; origin="neue". Marks keep adv 0.

Placeholder below returns raw Neue so the pipeline runs end to end.
"""
from . import glyphs


def latin_core(weight, italic, s, emb):
    return glyphs.neue(weight, italic)
