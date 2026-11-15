"""GlyphSet -> UFO with names, metrics and features. Parent-owned."""
import math

import ufoLib2
from fontTools.designspaceLib import DesignSpaceDocument
from fontTools.otlLib.builder import buildStatTable
from fontTools.pens.recordingPen import RecordingPen

from . import config as C
from .geom import CubicPen, Path, bounds, is_empty
from .glyphs import G, GlyphSet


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


# ---- variable fonts: one master UFO per weight -> designspace -> one font with a wght axis ----

def glyph_set(ufo) -> GlyphSet:
    """The outlines of a master UFO as a GlyphSet: what pipeline.compat.compatible reads and returns."""
    gs = GlyphSet()
    for name in ufo.glyphOrder:
        p = Path()
        ufo[name].draw(p.getPen())
        gs[name] = G(name, p, ufo[name].width, list(ufo[name].unicodes))
    gs.order = list(ufo.glyphOrder)
    return gs


def set_outlines(ufo, gs):
    """Put the outlines of `gs` into `ufo`. Advances, kerning and features stay as they are."""
    for name, g in gs.items():
        ug = ufo[name]
        ug.clearContours()
        if not is_empty(g.path):
            g.path.draw(CubicPen(ug.getPen()))


def structure(glyph):
    """What must be equal in every master: per contour, the type of each point."""
    return [[p.type for p in c.points] for c in glyph.contours]


def incompatible(ufos) -> list:
    """Glyph names whose outlines do not have the same structure in every master."""
    first, *rest = ufos.values()
    return [n for n in first.glyphOrder if any(structure(u[n]) != structure(first[n]) for u in rest)]


def alt_name(name: str, weight: str) -> str:
    """The alternate that holds `weight`'s own drawing of a glyph the masters draw too differently."""
    return name if weight == "Regular" else f"{name}.wght{C.WEIGHTS[weight]}"


def add_alternates(ufos, odd):
    """odd: glyphs that cannot be made point-compatible (pipeline.compat lists them; no master may be bent).
    In the variable font such a glyph keeps Regular's outline, and gets one alternate per other weight
    with that master's outline, which the designspace rules swap in around that weight: at every
    master the glyph is as the master drew it, and it jumps halfway between two. Advances still follow
    the masters, and the alternates kern as the glyph does. Changes the UFOs in place.
    shortcut: an alternate has no mark anchors (they are written in the features, by glyph name);
    copy the base's rules to it if a letter ever lands in `odd`."""
    for n in odd:
        own = {}
        for w, u in ufos.items():
            own[w] = RecordingPen()
            u[n].draw(own[w])
        for u in ufos.values():
            for w in ufos:
                alt = alt_name(n, w)
                g = u[n] if w == "Regular" else u.newGlyph(alt)
                g.clearContours()
                g.width = u[n].width
                own[w].replay(g.getPen())
                if alt != n:
                    for members in u.groups.values():
                        if n in members:
                            members.append(alt)
                    for (left, right), v in list(u.kerning.items()):
                        if n in (left, right):
                            u.kerning[(alt if left == n else left, alt if right == n else right)] = v
            u.glyphOrder = [*u.glyphOrder, *(alt_name(n, w) for w in ufos if w != "Regular")]


def designspace(family: str, italic: bool, paths: dict, odd=()) -> DesignSpaceDocument:
    """paths: weight name -> master UFO path. Weight axis 300-700, default 400 (Regular).
    Every weight is a master and a named instance. odd: glyphs with alternates (add_alternates)."""
    fam = C.FAMILIES[family]["name"]
    doc = DesignSpaceDocument()
    doc.addAxisDescriptor(name="Weight", tag="wght", minimum=min(C.WEIGHTS.values()), default=C.WEIGHTS["Regular"],
                          maximum=max(C.WEIGHTS.values()))
    for w, v in C.WEIGHTS.items():
        doc.addSourceDescriptor(path=str(paths[w]), familyName=fam, styleName=C.style_name(w, italic), location={"Weight": v})
        doc.addInstanceDescriptor(familyName=fam, styleName=C.style_name(w, italic),
                                  postScriptFontName=C.file_stem(family, w, italic), location={"Weight": v})
    doc.rulesProcessingLast = True  # 'rclt': after the ligatures, so a ligature's glyph is swapped too
    at = list(C.WEIGHTS.values())
    for k, w in enumerate(C.WEIGHTS):
        if odd and w != "Regular":  # from halfway to the lighter neighbour to halfway to the heavier one
            lo, hi = (at[max(k - 1, 0)] + at[k]) / 2, (at[k] + at[min(k + 1, len(at) - 1)]) / 2
            doc.addRuleDescriptor(name=f"wght{at[k]}", conditionSets=[[dict(name="Weight", minimum=lo, maximum=hi)]],
                                  subs=[(n, alt_name(n, w)) for n in odd])
    return doc


def _name(font, name_id, text):
    font["name"].setName(text, name_id, 3, 1, 0x409)


def finish_variable(font, family: str, italic: bool):
    """STAT and the PostScript name prefix of a compiled variable font. Upright and italic are
    separate files, so the italic axis is in STAT only: the upright says ital 0 (linked to 1),
    the italic says ital 1."""
    wght = [dict(value=v, name=w, **(dict(flags=0x2, linkedValue=C.WEIGHTS["Bold"]) if w == "Regular" else {}))
            for w, v in C.WEIGHTS.items()]
    ital = [dict(value=1, name="Italic")] if italic else [dict(value=0, name="Roman", flags=0x2, linkedValue=1)]
    buildStatTable(font, [dict(tag="wght", name="Weight", values=wght), dict(tag="ital", name="Italic", values=ital)])
    _name(font, 25, C.FAMILIES[family]["name"].replace(" ", "") + ("Italic" if italic else ""))
