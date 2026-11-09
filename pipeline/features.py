"""S6 features: OpenType code for every family. OWNER: S6 worker.

Contract:
  features_for(gs, family) -> GlyphSet   (sets gs.fea, may extend gs.kerning/groups)
    Fira's GSUB (calt ligatures, ss/cv, frac, sups...) + Neue kern/mark, rewritten
    to the merged glyph names; proportional families use proportional ligature glyphs.
Placeholder: no features.
"""


def features_for(gs, family):
    return gs
