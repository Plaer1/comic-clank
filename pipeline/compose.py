"""S2b compose: rebuild accented/composite glyphs from final CC bases. OWNER: S2 worker.

After merge, Fira composites (e.g. Ā = A + macron) still carry Fira-shaped bases.
Contract:
  recompose(gs) -> GlyphSet
    For every glyph with `components`, redraw it from the merged base + mark glyphs,
    positioning marks by anchors (Neue/Fira .glyphs sources in sources/upstream) or
    bbox fallback. Keeps adv of the base.
Placeholder: identity.
"""


def recompose(gs):
    return gs
