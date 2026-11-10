"""GlyphSet -> UFO with names, metrics and features. Parent-owned."""
import ufoLib2

from . import config as C
from .geom import CubicPen, is_empty


def to_ufo(gs, family: str, weight: str, italic: bool) -> ufoLib2.Font:
    fam = C.FAMILIES[family]["name"]
    ufo = ufoLib2.Font()
    i = ufo.info
    # RIBBI linking: Regular/Bold (+Italic) share the family; Light is its own legacy family.
    legacy_family = fam if weight in ("Regular", "Bold") else f"{fam} {weight}"
    legacy_style = ("Bold " if weight == "Bold" else "") + ("Italic" if italic else "") or "Regular"
    i.familyName = legacy_family
    i.styleName = legacy_style.strip()
    i.styleMapFamilyName = legacy_family
    i.styleMapStyleName = legacy_style.strip().lower()
    i.openTypeNamePreferredFamilyName = fam
    i.openTypeNamePreferredSubfamilyName = C.style_name(weight, italic)
    i.postscriptFontName = C.file_stem(family, weight, italic)
    i.versionMajor, i.versionMinor = C.VERSION
    i.unitsPerEm = C.UPM
    i.capHeight = C.CAP
    i.xHeight = (C.SLAB["xh"] if C.FAMILIES[family].get("slab") else
                 round(C.XH + (C.DYS_XH - C.XH) * (C.DYS_DYNAMICS if C.FAMILIES[family]["dyslexic"] else C.SANS_DYNAMICS)))
    i.ascender, i.descender = C.ASCENT, C.DESCENT
    i.openTypeHheaAscender, i.openTypeHheaDescender, i.openTypeHheaLineGap = C.ASCENT, C.DESCENT, 0
    i.openTypeOS2TypoAscender, i.openTypeOS2TypoDescender, i.openTypeOS2TypoLineGap = C.ASCENT, C.DESCENT, 0
    i.openTypeOS2WinAscent, i.openTypeOS2WinDescent = C.ASCENT + 100, -C.DESCENT + 100
    i.openTypeOS2Selection = [7]  # USE_TYPO_METRICS
    i.openTypeOS2WeightClass = C.WEIGHTS[weight]
    i.italicAngle = C.ITALIC_ANGLE if italic else 0
    i.postscriptIsFixedPitch = C.FAMILIES[family]["mono"]
    i.copyright = ("Copyright 2026 The Comic Clank Project Authors. Includes material from Comic Neue "
                   "(c) 2014 The Comic Neue Project Authors, Fira Code (c) 2014 The Fira Code Project Authors, "
                   "OpenDyslexic (c) 2012-2019 Abbie Gonzalez.")
    i.openTypeNameLicense = "This Font Software is licensed under the SIL Open Font License, Version 1.1."
    i.openTypeNameLicenseURL = "https://openfontlicense.org"

    for name in gs.order:
        if name not in gs:
            continue
        g = gs[name]
        ug = ufo.newGlyph(name)
        ug.width = round(g.adv)
        ug.unicodes = list(g.unicodes)
        if not is_empty(g.path):
            g.path.draw(CubicPen(ug.getPen()))
    ufo.glyphOrder = [n for n in gs.order if n in gs]
    ufo.kerning.update({tuple(k.lstrip("@") for k in pair): v for pair, v in gs.kerning.items()})
    ufo.groups.update({k.lstrip("@"): v for k, v in gs.groups.items()})
    ufo.features.text = gs.fea
    return ufo
