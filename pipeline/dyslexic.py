"""S9 dyslexic: OpenDyslexic letter shapes in Comic Clank style. OWNER: S9 worker.

Contract:
  dyslexify(gs, weight, italic) -> GlyphSet
    gs arrives already built at dyslexic strength (s=1, DYS_EMBOLDEN). This stage
    swaps in OD-guided letter shapes for confusable letters, raises o/e thin parts,
    and anything else the brief asks for.
Placeholder: identity.
"""


def dyslexify(gs, weight, italic):
    return gs
