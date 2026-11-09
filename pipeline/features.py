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
    - mark/mkmk: not emitted; accents are precomposed (S2 recompose).
"""
from functools import lru_cache

import glyphsLib
from fontTools.ttLib import TTFont

from . import config as C
from .glyphs import GlyphSet

NEUE_GLYPHS = {False: C.NEUE_DIR / "ComicNeue_Roman.glyphs", True: C.NEUE_DIR / "ComicNeue_Italics.glyphs"}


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
    for sr in g.ScriptList.ScriptRecord:
        langs = [("dflt", sr.Script.DefaultLangSys)] + [(r.LangSysTag.strip(), r.LangSys) for r in sr.Script.LangSysRecord]
        out += [f"languagesystem {sr.ScriptTag} {lt};" for lt, _ in langs]
    for i in order:
        out += [f"lookup {name(i)} {{"] + ["  " + r for r in _rules(L[i], name)] + [f"}} {name(i)};"]
    # Feature blocks: per script/language, the exact lookup list Fira has there.
    feats = {}
    for sr in g.ScriptList.ScriptRecord:
        langs = [("dflt", sr.Script.DefaultLangSys)] + [(r.LangSysTag.strip(), r.LangSys) for r in sr.Script.LangSysRecord]
        for lt, ls in langs:
            for fi in ls.FeatureIndex:
                fr = g.FeatureList.FeatureRecord[fi]
                feats.setdefault(fr.FeatureTag, {}).setdefault((sr.ScriptTag, lt), []).extend(fr.Feature.LookupListIndex)
    for tag, by_ls in feats.items():
        out.append(f"feature {tag} {{")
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
    master = C.style_name(weight, italic)  # Neue master names: Light, Regular, Bold, Light Italic, Italic, Bold Italic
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


def features_for(gs, family, weight="Regular", italic=False):
    out = GlyphSet(gs).copy_meta(gs)
    out.fea = fira_gsub_fea()
    if not C.FAMILIES[family]["mono"]:
        names = {n: m for n, m in gs.neue_names.items() if m in gs}
        kerning, groups = neue_kerning(weight, italic, names)
        out.groups.update(groups)
        out.kerning.update(kerning)
    return out
