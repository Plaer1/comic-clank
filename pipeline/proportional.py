"""S4 proportional: natural widths for non-mono families. OWNER: S4 worker.

Contract:
  proportionalize(gs, family) -> GlyphSet
    Fira-derived glyphs get proportional spacing; mono-squeezed glyphs widened;
    ligatures sized to their proportional components. Cell glyphs (box drawing,
    blocks, braille, powerline) keep 600. Fills gs.kerning/gs.groups for new scripts.
Placeholder: identity.
"""


def proportionalize(gs, family):
    return gs
