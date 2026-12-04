"""S6 features: OpenType code for every family. OWNER: S6 worker.

Contract:
  features_for(gs, family) -> GlyphSet   (new set; sets .fea, proportional families get .kerning/.groups)
    - GSUB: Fira Code's shipped GSUB, decompiled from FiraCode-VF.ttf into fea. Binary
      names are Fira production names = merged canonical names, so no renaming is needed,
      and it is exactly what Fira ships (the .glyphs source has extra/unused code, e.g. an
      automatic `liga` that Fira's build drops, and source names that differ from production).
    - Ligatures: Fira's one-to-one calt scheme in ALL families (first chars -> X.spacer,
      last char -> a_b.liga). Clusters stay per character. Proportional widths are S4's job:
      see calt_sources() and .clanker/robonotes/comic-clank/s6-features.md (S4 contract).
    - kern: Comic Neue's .glyphs kerning (per master) mapped to merged names, proportional only.
    - mark/mkmk: from the .glyphs anchors, mapped onto the final outlines (mark_features()).
      Combining marks are also redrawn left of the origin, over the previous glyph, so they
      land roughly right where GPOS is not applied.
"""
import math
import unicodedata
from functools import lru_cache

import glyphsLib
from fontTools.ttLib import TTFont

from . import compose, config as C, drawn as D, marks as M, unweld
from .geom import bounds, is_empty, remap, translate
from .glyphs import GlyphSet

NEUE_GLYPHS = {False: C.NEUE_DIR / "ComicNeue_Roman.glyphs", True: C.NEUE_DIR / "ComicNeue_Italics.glyphs"}
TF_FIGURES = "zero one two three four five six seven eight nine".split()  # zero.tf ...: Comic Neue's tabular figures


def _gsub():
    return TTFont(C.FIRA_VF)["GSUB"].table  # GSUB has no variations; the VF's table is every instance's


def _cls(glyphs):
    return glyphs[0] if len(glyphs) == 1 else "[" + " ".join(glyphs) + "]"


def _rules(lookup, name):
    """fea rule lines for one GSUB lookup (types 1-4, 6; all Fira uses)."""
    out = []
    for st in lookup.SubTable:
        t = lookup.LookupType
        if t == 1:
            out += [f"sub {a} by {b};" for a, b in st.mapping.items()]
        elif t == 2:
            out += [f"sub {a} by {' '.join(b)};" for a, b in st.mapping.items()]
        elif t == 3:
            out += [f"sub {a} from [{' '.join(b)}];" for a, b in st.alternates.items()]
        elif t == 4:
            for first, ligs in st.ligatures.items():
                out += [f"sub {first} {' '.join(lg.Component)} by {lg.LigGlyph};" for lg in ligs]
        elif t == 6 and st.Format == 1:
            for first, rs in zip(st.Coverage.glyphs, st.ChainSubRuleSet or []):
                for r in rs.ChainSubRule:
                    out.append(_chain([[g] for g in reversed(r.Backtrack)], [[first]] + [[g] for g in r.Input],
                                      [[g] for g in r.LookAhead], r.SubstLookupRecord, name))
        elif t == 6 and st.Format == 3:
            out.append(_chain([c.glyphs for c in reversed(st.BacktrackCoverage)], [c.glyphs for c in st.InputCoverage],
                              [c.glyphs for c in st.LookAheadCoverage], st.SubstLookupRecord, name))
        else:
            raise NotImplementedError(f"GSUB type {t} format {getattr(st, 'Format', '?')}")
    return out


def _chain(back, inp, ahead, recs, name):
    refs = {}
    for r in recs:
        refs.setdefault(r.SequenceIndex, []).append(name(r.LookupListIndex))
    marked = " ".join(_cls(g) + "'" + "".join(f" lookup {n}" for n in refs.get(i, [])) for i, g in enumerate(inp))
    body = " ".join(filter(None, [" ".join(map(_cls, back)), marked, " ".join(map(_cls, ahead))]))
    return f"{'sub' if recs else 'ignore sub'} {body};"


def _scripts(table):
    """Fira's script records minus zinh/zyyy: not valid OpenType script tags (shapers use DFLT
    for inherited/common text), and font checkers fail on them."""
    return [sr for sr in table.ScriptList.ScriptRecord if sr.ScriptTag not in ("zinh", "zyyy")]


@lru_cache(maxsize=None)
def fira_gsub_fea() -> str:
    """Fira's GSUB as fea, in Fira glyph names (= merged names)."""
    g = _gsub()
    L = g.LookupList.Lookup
    assert all(lk.LookupFlag == 0 for lk in L), "Fira GSUB uses lookup flags; emit them"
    name = "L{:03d}".format
    in_feat = {i for fr in g.FeatureList.FeatureRecord for i in fr.Feature.LookupListIndex}
    aalt = {i for fr in g.FeatureList.FeatureRecord if fr.FeatureTag == "aalt" for i in fr.Feature.LookupListIndex}
    # Helpers (only reached through chain rules) first: feaLib needs a lookup defined before it is referenced.
    # Feature lookups keep Fira's relative order, which is their application order.
    order = [i for i in range(len(L)) if i not in in_feat] + [i for i in range(len(L)) if i in in_feat - aalt]
    out = []
    for sr in _scripts(g):
        langs = [("dflt", sr.Script.DefaultLangSys)] + [(r.LangSysTag.strip(), r.LangSys) for r in sr.Script.LangSysRecord]
        out += [f"languagesystem {sr.ScriptTag} {lt};" for lt, _ in langs]
    for i in order:
        out += [f"lookup {name(i)} {{"] + ["  " + r for r in _rules(L[i], name)] + [f"}} {name(i)};"]
    # Feature blocks: per script/language, the exact lookup list Fira has there.
    # Stylistic sets keep Fira's own names (ss01 "Sans serif lowercase r" ...): its FeatureParams.
    ui = TTFont(C.FIRA_VF)["name"]
    ss_names = {fr.FeatureTag: ui.getDebugName(fr.Feature.FeatureParams.UINameID)
                for fr in g.FeatureList.FeatureRecord if hasattr(fr.Feature.FeatureParams, "UINameID")}
    assert not any(c in s for s in ss_names.values() for c in '"\\'), ss_names  # no escapes in fea strings
    feats = {}
    for sr in _scripts(g):
        langs = [("dflt", sr.Script.DefaultLangSys)] + [(r.LangSysTag.strip(), r.LangSys) for r in sr.Script.LangSysRecord]
        for lt, ls in langs:
            for fi in ls.FeatureIndex:
                fr = g.FeatureList.FeatureRecord[fi]
                feats.setdefault(fr.FeatureTag, {}).setdefault((sr.ScriptTag, lt), []).extend(fr.Feature.LookupListIndex)
    for tag, by_ls in feats.items():
        out.append(f"feature {tag} {{")
        if tag in ss_names:
            out.append(f'  featureNames {{ name "{ss_names[tag]}"; }};')
        if tag == "aalt":  # feaLib's aalt takes rules directly, not lookup references
            out += ["  " + r for i in sorted(aalt) for r in _rules(L[i], name)]
        else:
            for (st, lt), idx in by_ls.items():
                excl = "" if lt == "dflt" else " exclude_dflt"
                out += [f"  script {st}; language {lt}{excl};"] + [f"  lookup {name(i)};" for i in sorted(set(idx))]
        out.append(f"}} {tag};")
    return "\n".join(out) + "\n"


@lru_cache(maxsize=None)
def calt_sources() -> dict:
    """{glyph calt puts in place: the input character it stands for} for every calt single
    substitution (spacers, .liga, .seq...). S4 sizes each such glyph from its source char."""
    g = _gsub()
    L = g.LookupList.Lookup
    calt = {i for fr in g.FeatureList.FeatureRecord if fr.FeatureTag == "calt" for i in fr.Feature.LookupListIndex}
    helpers = set()
    for i in calt:
        for st in L[i].SubTable:
            if L[i].LookupType != 6:
                continue
            recs = st.SubstLookupRecord if st.Format == 3 else \
                [r for rs in st.ChainSubRuleSet or [] for ru in rs.ChainSubRule for r in ru.SubstLookupRecord]
            helpers |= {r.LookupListIndex for r in recs}
    src = {}
    for i in sorted(helpers | {i for i in calt if L[i].LookupType == 1}):
        for st in L[i].SubTable:
            for a, b in st.mapping.items():
                src.setdefault(b, a)
    for b in list(src):  # chained replacements resolve to the original character
        while src[b] in src and src[src[b]] != src[b]:
            src[b] = src[src[b]]
    for lk in L:  # ss/cv/zero alternates of calt glyphs (bar_bar.liga -> bar_bar.liga.cv30) share their width
        if lk.LookupType == 1:
            for st in lk.SubTable:
                for a, b in st.mapping.items():
                    if a in src and b not in src:
                        src[b] = src[a]
    return src


def neue_kerning(weight, italic, names):
    """Neue's .glyphs kerning for this master, in merged names. names: Neue name -> merged name."""
    f = glyphsLib.GSFont(str(NEUE_GLYPHS[italic]))
    master = C.style_name(C.NEUE_MASTER[weight], italic)  # Neue master names: Light, Regular, Bold, Light Italic, Italic, Bold Italic
    mid = next(m.id for m in f.masters if m.name == master)
    groups = {}
    for g in f.glyphs:
        n = names.get(g.name)
        if not n or not g.export:
            continue
        if g.rightKerningGroup:  # glyph is on the left side of a pair
            groups.setdefault(f"@public.kern1.{g.rightKerningGroup}", []).append(n)
        if g.leftKerningGroup:
            groups.setdefault(f"@public.kern2.{g.leftKerningGroup}", []).append(n)

    def side(k, prefix, kern):
        if k.startswith(prefix):
            k = f"@public.{kern}.{k[len(prefix):]}"
            return k if k in groups else None
        return names.get(k)

    kerning = {}
    for left, row in f.kerning.get(mid, {}).items():
        lk = side(left, "@MMK_L_", "kern1")
        for right, v in row.items():
            rk = side(right, "@MMK_R_", "kern2")
            if lk and rk and v:
                kerning[(lk, rk)] = v
    return kerning, groups


STACK_GAP = 30  # clear space between stacked marks (mkmk)
TOP_GAP = 70    # Neue's gap between a base top and an accent; for top marks with no source anchor


def _upright(p, tan):
    return remap(p, lambda x, y: (x - y * tan, y)) if tan else p


def _source_anchors(g, src, tan):
    """.glyphs anchors on g's CURRENT outline, bbox-mapped by compose: Fira's under the merged
    name, overridden by Neue's own on Neue drawings. Fira's anchors are upright, so they are
    mapped on the unslanted outline and reslanted (Neue's italic file is already slanted)."""
    a = {}
    if (compose._anchor_table("fira", False).get(g.name) or ({},))[0]:
        u = g.with_(origin="fira", path=_upright(g.path, tan))
        a = {k: (x + y * tan, y) for k, (x, y) in compose._anchors(u, g.name, False).items()}
    if g.origin == "neue":
        a.update(compose._anchors(g, src, bool(tan)))
    # compose's source bbox is inside out for a flipped composite (uni030F), which maps its
    # anchors far off the glyph: drop those, the caller falls back to geometry
    x0, _, x1, _ = bounds(g.path)
    w = 1.5 * (x1 - x0)  # one width dropped the caron anchor of a slanted heavy l (Dyslexic Italic l.cv07)
    return {k: p for k, p in a.items() if x0 - w <= p[0] <= x1 + w}


def mark_features(gs, mono, italic, drawn=None):
    """-> ({mark name: repositioned G}, fea with `mark` and `mkmk`).

    Classes are the marks' `_anchor` names (top, bottom, ogonek, topright). A mark with no
    source anchor is classed by where its ink sits; the strokes U+0335/6 become "overlay",
    attached by centre lines. Everything is measured on the outlines given here, after
    every stage has moved them.
    Bases: the source anchor when there is one. Letters without one get geometric anchors
    (ink centre at the ink top / at the baseline or below a descender), on the slant in italics.
    mkmk: geometric, on the ink boxes; a stacked mark clears the one below by exactly STACK_GAP.
    drawn: marks.add_missing's {name: (class, upright anchor x, y or None)} for the marks it drew;
    y None = the height Neue's macron (top) / comma below (bottom) attach at.
    """
    drawn = drawn or {}
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    src = {m: n for n, m in getattr(gs, "neue_names", {}).items()}
    centre = -(C.MONO_ADV if mono else gs["o"].adv) / 2  # middle of a typical previous glyph
    moved, marks = {}, {}  # marks: class -> {name: (anchor, ink bounds)}
    ref = {c: _source_anchors(gs[n], src.get(n, n), tan).get("_" + c, (0, d))[1] if n in gs else d
           for c, n, d in (("top", "uni0304", C.XH + 30), ("bottom", "uni0326", 0), ("overlay", "", 0))}
    for n, g in gs.items():
        if not g.mark or g.adv or is_empty(g.path):
            continue
        a = _source_anchors(g, src.get(n, n), tan)
        keys = [k for k in a if k.startswith("_")]
        key = next((k for k in ("_top", "_bottom") if k in keys), keys[0] if keys else None)  # dot above also has _center
        x0, y0, x1, y1 = bounds(g.path)
        if n in drawn:
            cls, ax, ay = drawn[n]
            ay = ref[cls] if ay is None else ay
            ax += ay * tan
        elif key:
            cls, (ax, ay) = key[1:], a[key]
        else:  # no source anchor: class from where the ink sits, anchor on the ink's centre line
            cls = "top" if y0 > C.XH else "bottom" if y1 < 0.1 * C.XH else "overlay"
            ay = {"top": y0 - TOP_GAP, "bottom": 0, "overlay": 0}[cls]
            ux0, _, ux1, _ = bounds(_upright(g.path, tan))
            ax = (ux0 + ux1) / 2 + ay * tan
        # no GPOS: the mark's axis runs through the middle of the previous glyph (at half x-height)
        dx = centre - (ax - (ay - C.XH / 2) * tan)
        moved[n] = g.with_(path=translate(g.path, dx))
        marks.setdefault(cls, {})[n] = ((ax + dx, ay), (x0 + dx, y0, x1 + dx, y1))

    def geometric(cls, g):
        x0, y0, x1, y1 = bounds(_upright(g.path, tan))  # a slanted A's bbox centre is its foot centre
        y = {"top": y1, "bottom": min(y0, 0), "overlay": 0, "horn": y1 - 0.1 * (y1 - y0), "hook": 0}[cls]
        x = {"horn": x1 - 0.1 * (x1 - x0), "hook": x1 - 0.2 * (x1 - x0)}.get(cls, (x0 + x1) / 2)
        return x + y * tan, y

    bases = {c: {} for c in marks}
    for n, g in gs.items():
        if g.mark or not g.adv or is_empty(g.path):
            continue
        a = _source_anchors(g, src.get(n, n), tan)
        us = g.unicodes or getattr(gs.get(n.split(".")[0]), "unicodes", [])
        letter = any(unicodedata.category(chr(u))[0] == "L" for u in us)
        for c in marks:
            if c in a:
                bases[c][n] = a[c]
            elif letter and c in ("top", "bottom", "overlay", "horn", "hook"):
                bases[c][n] = geometric(c, g)

    anchor = lambda p: f"<anchor {round(p[0])} {round(p[1])}>"
    fea, mkmk = [], []
    for c, ms in marks.items():
        fea += [f"markClass {n} {anchor(p)} @MC_{c};" for n, (p, _) in ms.items()]
    # an ink-less combining mark (U+034F grapheme joiner) attaches to nothing, but GDEF must class it
    # as a mark: feaLib classes every markClass glyph, used or not
    fea += [f"markClass {n} <anchor 0 0> @MC_inkless;" for n, g in gs.items() if is_empty(g.path) and not g.adv
            and any(unicodedata.category(chr(u)) in ("Mn", "Me") for u in g.unicodes)]
    for c in marks:
        fea += [f"lookup mark_{c} {{"] + [f"  pos base {n} {anchor(p)} mark @MC_{c};" for n, p in bases[c].items()]
        fea += [f"}} mark_{c};"]
    for c, lo, hi in (("top", 1, 3), ("bottom", 3, 1)):  # lo: the ink edge facing the base, hi: the far one
        if c not in marks:
            continue
        # A second class for the same marks, anchored on the ink edge facing the base (on the
        # mark's own slanted axis), so every stack step is the same clear STACK_GAP.
        mkmk.append(c)
        on = lambda ax, ay, y: anchor((ax + (y - ay) * tan, y))
        fea += [f"markClass {n} {on(ax, ay, b[lo])} @MK_{c};" for n, ((ax, ay), b) in marks[c].items()]
        fea += [f"lookup mkmk_{c} {{", f"  lookupflag UseMarkFilteringSet @MC_{c};"]
        gap = STACK_GAP if c == "top" else -STACK_GAP
        fea += [f"  pos mark {n} {on(ax, ay, b[hi] + gap)} mark @MK_{c};" for n, ((ax, ay), b) in marks[c].items()]
        fea += [f"}} mkmk_{c};"]
    fea += ["feature mark {"] + [f"  lookup mark_{c};" for c in marks] + ["} mark;"]
    fea += ["feature mkmk {"] + [f"  lookup mkmk_{c};" for c in mkmk] + ["} mkmk;"]
    return moved, "\n".join(fea) + "\n"


def features_for(gs, family, weight="Regular", italic=False):
    gs = unweld.at_open(gs, family, weight, italic)  # here: the one place every family passes last, after its weight stages
    gs, drawn = M.add_missing(gs, C.FAMILIES[family]["mono"], italic)  # all of U+0300-036F
    gs, more = D.add(gs, family, weight, italic)  # the rest of the owner's test text: pipeline/drawn
    drawn = {**drawn, **more}
    out = GlyphSet(gs).copy_meta(gs)
    moved, mark_fea = mark_features(gs, C.FAMILIES[family]["mono"], italic, drawn)
    out.update(moved)
    fea, hy = fira_gsub_fea(), "  sub hyphen by hyphen.case;\n"
    # ‐ ‑ (pipeline/drawn) take the hyphen's case form, in the hyphen's own lookup
    more = "".join(f"  sub {n} by hyphen.case;\n" for n in ("uni2010", "uni2011") if n in gs)
    assert not more or hy in fea, "Fira's case lookup no longer maps hyphen"
    out.fea = fea.replace(hy, hy + more, 1) + mark_fea
    if not C.FAMILIES[family]["mono"]:
        # tnum: Fira's maps the figure space only (every Fira figure is tabular); Comic Neue's .tf
        # figures are the tabular ones here. The monos' figures are one width already.
        tf = [f"    sub {d} by {d}.tf;" for d in TF_FIGURES if d in gs and f"{d}.tf" in gs]
        if tf:
            out.fea += "feature tnum {\n" + "\n".join(tf) + "\n} tnum;\n"
        if "uni2007.tf" in out and "zero.tf" in out:  # tnum's figure space: as wide as the tabular figures
            out["uni2007.tf"] = out["uni2007.tf"].with_(adv=out["zero.tf"].adv)  # final here, Slab's too
        names = {n: m for n, m in gs.neue_names.items() if m in gs}
        kerning, groups = neue_kerning(weight, italic, names)
        out.groups.update(groups)
        out.kerning.update(kerning)
    return out
