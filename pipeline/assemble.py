"""GlyphSet -> UFO with names, metrics and features. Parent-owned."""
import math

import ufoLib2

from . import config as C
from .geom import CubicPen, bounds, is_empty


def to_ufo(gs, family: str, weight: str, italic: bool) -> ufoLib2.Font:
    fam = C.FAMILIES[family]["name"]
    ufo = ufoLib2.Font()
    i = ufo.info
    # One family name in every name record, so font menus list Light, Medium and SemiBold as styles of the family
    # and not as extra "<family> Light" families. nameID 2 of the other weights is set by hand below:
    # ufo2ft only writes the four RIBBI words there.
    style = C.style_name(weight, italic)
    ribbi = ("Bold " if weight == "Bold" else "") + ("Italic" if italic else "") or "Regular"
    i.familyName = i.styleMapFamilyName = fam
    i.styleName = style
    i.styleMapStyleName = ribbi.strip().lower()
    if weight not in ("Regular", "Bold"):
        i.openTypeNameRecords = [dict(nameID=n, platformID=3, encodingID=1, languageID=0x409, string=v)
                                 for n, v in ((2, style), (4, f"{fam} {style}"))]
    i.postscriptFontName = C.file_stem(family, weight, italic)
    i.versionMajor, i.versionMinor = C.VERSION
    i.unitsPerEm = C.UPM
    i.capHeight = C.CAP
    i.xHeight = C.SLAB["xh"] if C.FAMILIES[family].get("slab") else round(C.xh(C.FAMILIES[family]["dyslexic"]))
    i.ascender, i.descender = C.ASCENT, C.DESCENT
    # PostScript hint zones (otfautohint needs them): baseline, x-height, cap height, descender.
    slab = C.FAMILIES[family].get("slab")
    stem = round(C.SLAB["stem"][weight] if slab else C.stem(weight, C.FAMILIES[family]["dyslexic"]))
    i.postscriptBlueValues = [-15, 0, i.xHeight, i.xHeight + 20, C.CAP, C.CAP + 15]
    i.postscriptOtherBlues = [-215, -200]
    i.postscriptStemSnapV, i.postscriptStemSnapH = [stem], [round(0.9 * stem)]
    i.openTypeHheaAscender, i.openTypeHheaDescender, i.openTypeHheaLineGap = C.ASCENT, C.DESCENT, 0
    i.openTypeOS2TypoAscender, i.openTypeOS2TypoDescender, i.openTypeOS2TypoLineGap = C.ASCENT, C.DESCENT, 0
    i.openTypeOS2Selection = [7]  # USE_TYPO_METRICS
    i.openTypeOS2WeightClass = C.WEIGHTS[weight]
    i.italicAngle = C.ITALIC_ANGLE if italic else 0
    i.postscriptIsFixedPitch = C.FAMILIES[family]["mono"]
    i.openTypeOS2Type = []  # installable embedding: the OFL allows it (ufo2ft's default is "restricted")
    i.openTypeOS2VendorID = "CLNK"
    # PANOSE: Latin text, proportion 9 = monospaced (apps use it to list fixed-width fonts)
    i.openTypeOS2Panose = [2, 0, 5, 9 if C.FAMILIES[family]["mono"] else 3, 0, 0, 0, 0, 0, 0]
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
    # Win metrics must cover the tallest glyph (box drawing, stacked accents), or Windows clips it.
    # Line spacing still comes from the typo metrics (USE_TYPO_METRICS).
    # Not the marks drawn by pipeline/marks.py (origin "mark"): zalgo stacks leave any metric anyway.
    ys = [b for g in gs.values() if not is_empty(g.path) and g.origin != "mark" for b in (bounds(g.path),)]
    i.openTypeOS2WinAscent = max(C.ASCENT + 100, math.ceil(max(b[3] for b in ys)))
    i.openTypeOS2WinDescent = max(-C.DESCENT + 100, math.ceil(-min(b[1] for b in ys)))
    ufo.kerning.update({tuple(k.lstrip("@") for k in pair): v for pair, v in gs.kerning.items()})
    ufo.groups.update({k.lstrip("@"): v for k, v in gs.groups.items()})
    ufo.features.text = gs.fea
    return ufo
