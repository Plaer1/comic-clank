"""S12 slab: Comic Clank Slab and Slab Serif. OWNER: S12 worker.

Contract:
  slabify(gs, family, weight, italic) -> GlyphSet
    gs = the flat (dynamics s=0) Bold merged base, before spacing. Return the finished
    glyph set for the family (heavy transform per config.SLAB, proportional spacing,
    slabs for SlabSerif), ready for features_for. Look = canon "Slab families".
Placeholder: proportional spacing only.
"""
from . import proportional, serif


def slabify(gs, family, weight, italic):
    gs = proportional.proportionalize(gs, "Sans")
    return serif.serifize(gs, "Bold", italic) if family == "SlabSerif" else gs
