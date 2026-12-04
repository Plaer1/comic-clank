"""GlyphSet -> UFO with names, metrics and features. Parent-owned."""
import math

import ufoLib2
from fontTools.designspaceLib import DesignSpaceDocument
from fontTools.otlLib.builder import buildStatTable
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import newTable
from fontTools.ttLib.tables.ttProgram import Program

from . import config as C
from .geom import CubicPen, Path, bounds, is_empty
from .glyphs import G, GlyphSet


def legacy_family(fam, weight):
    """nameID 1. Over 31 characters Word on Windows falls back on accented letters: the weight is abbreviated
    (Med, Semi: prefixes of the weight, so the full name still begins with nameID 1), then "Dyslexic" too
    (Comic Clank Serif Dyslexic Mono is 31 characters: no room for a weight). Lt and Dys are no prefixes."""
    if weight in ("Regular", "Bold"):
        return fam
    short = {"Light": "Lt", "Medium": "Med", "SemiBold": "Semi"}[weight]
    for name in (f"{fam} {weight}", f"{fam} {short}", f"{fam.replace('Dyslexic', 'Dys')} {short}"):
        if len(name) <= 31:
            return name
    raise ValueError(f"no family name of 31 characters for {fam} {weight}")


def names(i, fam, weight, italic):
    """Standard naming: nameID 1/2 hold the four-style group ("<family> Light" + Regular/Italic for the
    weights outside Regular and Bold), nameID 16/17 the whole family and the style (ufo2ft writes those)."""
    linked = weight in ("Regular", "Bold")
    i.familyName, i.styleName = fam, C.style_name(weight, italic)
    i.styleMapFamilyName = legacy_family(fam, weight)
    i.styleMapStyleName = (("bold " if weight == "Bold" else "") + ("italic" if italic else "")).strip() or "regular"
    i.openTypeNameRecords = []


def to_ufo(gs, family: str, weight: str, italic: bool) -> ufoLib2.Font:
    fam = C.FAMILIES[family]["name"]
    ufo = ufoLib2.Font()
    i = ufo.info
    names(i, fam, weight, italic)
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


def _contours(path):
    """Closed contours of a path: [(start point, [(point, type or None for a handle), ...])]."""
    rec = RecordingPen()
    path.draw(CubicPen(rec))
    out = []
    for op, pts in rec.value:
        if op == "moveTo":
            out.append((pts[0], []))
        elif op == "lineTo":
            out[-1][1].append((pts[0], "line"))
        elif op == "curveTo":
            out[-1][1].extend([(pts[0], None), (pts[1], None), (pts[2], "curve")])
        else:
            assert op == "closePath", op
    return out


def set_outlines(ufos, sets):
    """Put the outlines of `sets` (weight -> GlyphSet, point-compatible) into the UFOs (weight -> UFO).
    Advances, kerning and features stay as they are.
    Not through a segment pen: that drops a contour's last point when it lands on the first, and
    pipeline.compat leaves such zero-length ends in single masters, which would then be a point
    short. The two are merged only where they coincide in every master."""
    for name in next(iter(sets.values())):
        cons = {w: _contours(sets[w][name].path) if not is_empty(sets[w][name].path) else [] for w in ufos}
        counts = {len(c) for c in cons.values()}
        for w, u in ufos.items():
            u[name].clearContours()
            pen = u[name].getPointPen()
            for k, (start, pts) in enumerate(cons[w]):
                merge = len(counts) == 1 and all(c[k][1] and c[k][1][-1][0] == c[k][0] for c in cons.values())
                kind = pts[-1][1] if merge else "line"
                pen.beginPath()
                pen.addPoint(start, kind)
                for pt, t in (pts[:-1] if merge else pts):
                    pen.addPoint(pt, t)
                pen.endPath()


def structure(glyph):
    """What must be equal in every master: per contour, the type of each point."""
    return [[p.type for p in c.points] for c in glyph.contours]


def incompatible(ufos) -> list:
    """Glyph names whose outlines do not have the same structure in every master."""
    first, *rest = ufos.values()
    return [n for n in first.glyphOrder if any(structure(u[n]) != structure(first[n]) for u in rest)]


def designspace(family: str, italic: bool, paths: dict) -> DesignSpaceDocument:
    """paths: weight name -> master UFO path. Weight axis 300-700, default 400 (Regular).
    Every weight is a master and a named instance."""
    fam = C.FAMILIES[family]["name"]
    doc = DesignSpaceDocument()
    doc.addAxisDescriptor(name="Weight", tag="wght", minimum=min(C.WEIGHTS.values()), default=C.WEIGHTS["Regular"],
                          maximum=max(C.WEIGHTS.values()))
    for w, v in C.WEIGHTS.items():
        doc.addSourceDescriptor(path=str(paths[w]), familyName=fam, styleName=C.style_name(w, italic), location={"Weight": v})
        doc.addInstanceDescriptor(familyName=fam, styleName=C.style_name(w, italic),
                                  postScriptFontName=C.file_stem(family, w, italic), location={"Weight": v})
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
    buildStatTable(font, [dict(tag="wght", name="Weight", values=wght), dict(tag="ital", name="Italic", values=ital)],
                   macNames=False)
    # Unhinted TrueType: say so, the way checkers and rasterizers expect (smart dropout control on,
    # grey-scale and symmetric smoothing at every size).
    font["prep"] = newTable("prep")
    font["prep"].program = Program()
    font["prep"].program.fromAssembly(["PUSHW[]", "511", "SCANCTRL[]", "PUSHB[]", "4", "SCANTYPE[]"])
    font["gasp"] = newTable("gasp")
    font["gasp"].gaspRange = {0xFFFF: 15}
    font["head"].flags |= 1 << 3
    _name(font, 25, C.FAMILIES[family]["name"].replace(" ", "") + ("Italic" if italic else ""))
