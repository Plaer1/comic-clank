"""S7 mono: every glyph 600 wide (marks 0). OWNER: S7 worker.

Contract:
  monospace(gs, weight, dyslexic) -> GlyphSet
Placeholder: centers each glyph in a 600 cell (no condensing).
"""
from . import config as C
from .geom import bounds, translate


def monospace(gs, weight, dyslexic):
    def fit(g):
        if g.mark:
            return g
        x0, _, x1, _ = bounds(g.path)
        return g.with_(path=translate(g.path, (C.MONO_ADV - (x1 - x0)) / 2 - x0), adv=C.MONO_ADV)
    return gs.mapped(fit)
