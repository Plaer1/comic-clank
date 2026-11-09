"""S5 italics: slant Fira-derived glyphs to config.ITALIC_ANGLE. OWNER: S5 worker.

Contract:
  italicize(gs) -> GlyphSet   (only origin="fira" glyphs change; Neue italics come from S2)
Placeholder: identity.
"""


def italicize(gs):
    return gs
