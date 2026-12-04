"""Whole-glyph-set audit on the UFOs in build/ufo, and sheets to look at. Runs before any font is compiled.

  uv run python scripts/inspect_glyphs.py check [-j N]            # every glyph of every style; writes build/audit/findings.json
  uv run python scripts/inspect_glyphs.py flags OUT_DIR [KIND...]  # sheets of the flagged glyphs: all weights + Fira's drawing
  uv run python scripts/inspect_glyphs.py sheet OUT_DIR STYLE...   # fixed contact sheet of one style
  uv run python scripts/inspect_glyphs.py pairs [-j N]            # smallest ink gap of every shaped pair; report only

pairs: every pair of letters, figures and common punctuation of one script (Latin, Greek, Cyrillic;
figures and punctuation go with all three) is shaped with HarfBuzz (the UFO's GSUB), the UFO's
kerning is added, and each glyph's ink edge is read in rows 4 units apart: the smallest distance
between the left glyph's right edge and the right glyph's left edge on one row is the pair's gap.
Counted per family: pairs that touch or overlap (gap <= 0) and pairs under 6 units, worst 20 named.
Nothing is changed. Findings in build/audit/pairs.json.

What check looks for, and the bug each kind was added for:
  One style gone wrong: a glyph is compared with itself in the other weights of its family and slant.
    topology  pieces or holes differ from the other weights
    starved   a counter under 0.55 of the same counter one weight heavier (Dyslexic Regular g: bowl filled)
    weight    ink that does not follow the weight axis like the family (light leftovers in Dyslexic Bold)
    spike     far more thin slivers than in the other weights (the wedge on Light Ѭ)
    slit      white under 8 units wide: a gap that is effectively closed (slots shut by weight, bite
              marks, pinched joins), far more than in the other weights. units^2: the lower of
              pipeline.unweld.narrow (only white a closing by 4 fills and no wider than 8: skia's rubbish
              readings, white of a slit that is not there, do not count) and pipeline.unweld.tight (the
              older reading, which can come out 0 where its second reading fails); where narrow has none and
              tight is over 150 (skia's rubbish), the glyph is "unmeasured"
    crowded   white under 0.3 stem, far more than in the other weights: a list to look at, not a verdict
              (at Bold that is white under 30 to 55 units; tight heavy forms are the owner's design)
  Wrong in every style: a glyph is compared with Fira Code's drawing of the same character.
    twin      two characters drawn alike that Fira draws differently (italic ¾ = ¼, ţ = Ţ)
    height    a letter or figure in another height class than Fira's (ţ drawn as a capital)
    empty     no ink where Fira has ink
    strange   the shapes furthest from Fira's, Regular only: a list to look at, not a verdict
  Any style:
    near      pieces of a composite or fraction closer than 8 units (they weld at small sizes)
    spill     mono: letter ink outside the cell; proportional: marks of a capital far left of its cell
    width     mono: an advance that is not 600 (0 for marks)
    weightdep pieces or holes of a glyph are not the same at all five weights: every glyph with ink, with or
              without a code point, control pictures too (clank.eye is drawn per weight on purpose)
    ... (no code point)  welded / broke apart / new hole / filled counter against Fira's glyph of the same
              name, for glyphs the code point reference does not cover (ligatures, alternates, U+2400-243F)
    offgrid   a point that is not on the integer grid (passes after the curve refit left skia's own
              outlines in ~20 glyphs per style; the masters must be on the grid to be made compatible)
    dust      a contour under 30 units^2 (specks a boolean leaves)
"""
import json
import math
import os
import signal
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pathops  # noqa: E402
import ufoLib2  # noqa: E402
from fontTools.pens.svgPathPen import SVGPathPen  # noqa: E402

from pipeline import config as C, glyphs, topology, unweld  # noqa: E402
from pipeline.geom import bounds, difference, embolden, intersect, is_empty, remap, thin  # noqa: E402
from pipeline.proportional import runs  # noqa: E402
from pipeline.sans import components  # noqa: E402

UFO = Path(os.environ.get("CC_UFO_DIR", ROOT / "build" / "ufo"))
OUT = UFO.parent / "audit"  # beside the glyph sets it measured: scratch builds keep their own
WRAP = 24000  # units: sheet rows break here so glyphs stay large enough to judge
LINES = 12    # scanlines each way in a shape signature
TAN = math.tan(math.radians(-C.ITALIC_ANGLE))
ROWS = [
    "ÀÁÂÃÄÅĀĂĄÆÇĆĈĊČĎĐÈÉÊËĒĔĖĘĚĜĞĠĢĤĦÌÍÎÏĨĪĬĮİĴĶĹĻĽĿŁ",
    "ÑŃŅŇÒÓÔÕÖØŌŎŐŒŔŖŘŚŜŞŠȘŢȚŤÙÚÛÜŨŪŬŮŰŲŴÝŶŸŹŻŽ",
    "àáâãäåāăąæçćĉċčďđèéêëēĕėęěĝğġģĥħìíîïĩīĭįıĵķĺļľŀł",
    "ñńņňŉòóôõöøōŏőœŕŗřśŝşšșţțťùúûüũūŭůűųŵýÿŷźżž",
    "ΆΈΉΊΌΎΏΪΫ ἈἉἊἋἌἍἎἏ ᾈᾉᾊᾋᾌᾍᾎᾏ ὨὩὪὫὬὭὮὯ ᾨᾩᾪᾫᾬᾭᾮᾯ",
    "ΐΰάέήίόύώϊϋ ἀἁἂἃἄἅἆἇ ᾀᾁᾂᾃᾄᾅᾆᾇ ᾳῃῳ ᾐᾑᾒᾓ ὠὡὢὣ ᾠᾡᾢᾣ ἰἱἲἳἴἵἶἷ",
    "ЁЙЃЌЎЇДЖЦЩШЮЫЪЉЊЋЂ ёйѓќўїджцщшюыъљњћђ ҚқҢңҮүҰұӘә",
    "½⅓⅔¼¾⅛⅜⅝⅞ %‰ ©®™ ¿¡?! „“”‘’«» :; ij ĳ 0O Il1 gjyq bdpq nu mw",
    "The quick brown fox jumps over the lazy dog. Žluťoučký kůň? Grüße! ¿Qué, niño?",
]


# ---------- measuring one glyph set ----------

def _sig(p, box):
    """Shape signature in the glyph's own box: ink share and stroke count on LINES lines each way."""
    x0, y0, x1, y1 = box
    w, h = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    out = []
    for path, lo, span, across in ((p, y0, h, w), (remap(p, lambda x, y: (y, x)), x0, w, h)):
        for r in runs(path, [lo + span * (i + 0.5) / LINES for i in range(LINES)]):
            out += [sum(b - a for a, b in r) / across, min(len(r), 4) / 4]
    return out


def _near(p, r=4):
    parts = [c for c in components(p) if abs(c.area) >= topology.DUST]  # specks go at compile (pipeline/dust.py)
    box = [bounds(c) for c in parts]
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            a, b = box[i], box[j]
            if a[0] - b[2] > 2 * r or b[0] - a[2] > 2 * r or a[1] - b[3] > 2 * r or b[1] - a[3] > 2 * r:
                continue
            if not is_empty(intersect(embolden(parts[i], r), embolden(parts[j], r))):
                return True
    return False


SPIKE_FLOOR = 0.035  # spike readings under this are never flagged


def measure(items, italic, stem):
    """items: (name, pathops path, advance, unicodes). -> {name: measurements}."""
    out = {}
    for name, p, adv, unicodes in items:
        if not unicodes or any(a <= unicodes[0] <= b for a, b in topology.EXEMPT):
            continue
        ch = chr(unicodes[0])
        cat = unicodedata.category(ch)
        m = dict(u=unicodes[0], adv=adv, cat=cat)
        if is_empty(p):
            m["empty"] = True
            out[name] = m
            continue
        t = topology.of_path(p)
        if t is None:
            m["skia"] = True
            out[name] = m
            continue
        q = pathops.Path()
        q.addPath(p)
        q.simplify(fix_winding=True)
        cs = [c for c in q.contours if abs(c.area) >= topology.DUST]
        outer = max(cs, key=lambda c: abs(c.area)).clockwise
        ink = abs(q.area)
        m.update(pieces=t[0], holes=sorted(round(abs(c.area)) for c in cs if c.clockwise != outer), ink=round(ink),
                 box=[round(v, 1) for v in bounds(q)])
        # slivers: ink an opening removes. slits: white a closing fills. skia's offsets fail on some
        # inputs and return rubbish (an opening that "removes" 87% of w), so each is measured twice,
        # the second time a hair off and a little wider, and the smaller value counts.
        spike, slit = [], []
        # two readings that skia completes; the later offsets stand in when one of the first two fails, and are
        # read too when both show a spike (skia's rubbish can come twice: Serif Dyslexic Mono uni030C read 0.551
        # at 0.2 x 120.40468, -0.0004 at 0.2 x 120.4)
        for k, (dx, dy) in ((1.0, (0.0, 0.0)), (1.06, (0.013, 0.007)), (1.03, (0.031, 0.017)), (1.09, (0.057, 0.029)), (1.12, (0.083, 0.041))):
            if len(spike) >= 2 and min(spike) <= SPIKE_FLOOR:
                break
            try:
                qq = q if not dx else remap(q, lambda x, y: (x + dx, y + dy))
                opened = embolden(thin(qq, 0.2 * k * stem), 0.2 * k * stem)
                # both ways: the area alone read 0.86 on a plain tack (skia returned a wrong opening)
                a = min(1 - abs(opened.area) / ink, abs(difference(qq, embolden(opened, 0.5)).area) / ink)
                b = abs(thin(embolden(qq, 0.15 * k * stem), 0.15 * k * stem).area) / ink - 1
                spike.append(a)
                slit.append(b)
            except pathops.PathOpsError:
                pass
        if len(spike) >= 2:
            m["spike"], m["crowded"] = round(min(spike), 4), round(min(slit), 4)
            # white narrower than a closing by 4 fills, skia's rubbish left out (narrow); tight, the older reading,
            # can come out lower where its own second reading fails (Serif Dyslexic Mono Bold Italic Ж: 1,590 narrow,
            # 0 tight), and that lower reading stands: a slit narrow shows is then left unflagged, as before
            white, tight = unweld.narrow(q), unweld.tight(q)
            if white is not None:
                m["slit"] = round(min(white, tight) if tight is not None else white)
            elif tight is not None and tight <= unweld.TIGHT_FLOOR:
                m["slit"] = round(tight)
            elif tight is not None:
                m["skia"] = True  # no reading of the white skia can have got right: slit unknown
        else:
            m["skia"] = True
        try:
            if (cat == "No" or unicodedata.normalize("NFKD", ch) != ch) and t[0] > 1:
                m["near"] = _near(q)
        except pathops.PathOpsError:
            m["skia"] = True
        up = remap(q, lambda x, y: (x - (y - 300) * TAN, y)) if italic else q  # about mid height, as the mono fit does
        m["sig"] = [round(v, 3) for v in _sig(up, bounds(up))]
        m["ubox"] = [round(v, 1) for v in bounds(up)]
        out[name] = m
    return out


def measure_guarded(items, italic, stem, limit=60):
    """measure, in a forked child with a time limit. skia can loop forever on one outline (Dyslexic Bold
    Italic ἥ: SkOpSegment::moveNearby inside a boolean), and Python cannot interrupt it. A list that runs
    over the limit is halved; a glyph that does alone is "unmeasured"."""
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r)
        signal.alarm(limit)  # the default action ends the child
        with os.fdopen(w, "w") as f:
            json.dump(measure(items, italic, stem), f)
        os._exit(0)
    os.close(w)
    with os.fdopen(r) as f:
        text = f.read()
    if os.waitpid(pid, 0)[1] == 0:
        return json.loads(text)
    if len(items) == 1:
        name, _, adv, us = items[0]
        return {name: dict(u=us[0], adv=adv, cat=unicodedata.category(chr(us[0])), skia=True)}
    half, limit = len(items) // 2, max(8, limit // 2)
    return {**measure_guarded(items[:half], italic, stem, limit), **measure_guarded(items[half:], italic, stem, limit)}


def _stem(path_of_l):
    r = runs(path_of_l, [300])[0]
    return r[0][1] - r[0][0] if r else 60.0


def measure_style(stem_name):
    """Measurements of one UFO, cached by its timestamp."""
    d = UFO / f"{stem_name}.ufo"
    stamp = (d / "glyphs" / "contents.plist").stat().st_mtime
    cache = OUT / f"{stem_name}.json"
    if cache.exists():
        got = json.loads(cache.read_text())
        if got.get("stamp") == stamp and got.get("v") == 8:
            return got
    font = ufoLib2.Font.open(d)
    italic = stem_name.endswith("Italic")

    def path(name):
        p = pathops.Path()
        font[name].draw(p.getPen(glyphSet=font))
        return p
    lp = path("l")
    stem = _stem(remap(lp, lambda x, y: (x - y * TAN, y)) if italic else lp)
    grid = {}
    for g in font:
        off = g.width != round(g.width) or any(pt.x != round(pt.x) or pt.y != round(pt.y) for c in g.contours for pt in c.points)
        specks = sum(abs(c.area) < topology.DUST for c in path(g.name).contours) if len(g.contours) else 0
        if off or specks:
            grid[g.name] = [off, specks]
    topo = {}
    for g in font:
        if len(g.contours):
            t = topology.of_path(path(g.name))
            if t:
                topo[g.name] = list(t)
    items = [(g.name, path(g.name), g.width, list(g.unicodes)) for g in font if g.unicodes]
    got = dict(stamp=stamp, v=8, grid=grid, topo=topo, stem=stem, cap=bounds(path("H"))[3], xh=bounds(path("x"))[3],
               glyphs={n: m for i in range(0, len(items), 60) for n, m in measure_guarded(items[i:i + 60], italic, stem).items()})
    OUT.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(got))
    return got


def measure_fira():
    cache = OUT / "fira-400.json"
    if cache.exists():
        return json.loads(cache.read_text())
    gs = glyphs.fira(400.0)
    got = dict(stem=_stem(gs["l"].path), cap=gs["H"].bounds[3], xh=gs["x"].bounds[3],
               glyphs=measure(((g.name, g.path, g.adv, g.unicodes) for g in gs.values()), False, _stem(gs["l"].path)))
    OUT.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(got))
    return got


# ---------- judging ----------

def _dist(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def _median(v):
    v = sorted(v)
    return v[len(v) // 2]


JOINED_BY_DESIGN = {"Kappa", "uni0136", "uni0137"}  # K is one piece here; the reference draws arm and stem apart


# Glyphs without a code point drawn otherwise than Fira's glyph of the same name, on purpose and the same at every
# weight (weightdep still compares their weights): the "(no code point)" kinds do not apply to them.
BY_DESIGN = {
    # comic ligatures are two letters side by side here (Fira joins them): the f, F, T, i, j, l, t keep their shapes
    "f_i.liga.ss10", "f_j.liga.ss10", "f_l.liga.ss10", "f_t.liga.ss10", "F_l.liga.ss10", "T_l.liga.ss10",
    "uni2406", "uni2415",  # ACK, NAK: the K is one piece here (compose._picture joins it, as our K is)
    "uni2414",             # DC4: our 4 is closed (Comic Neue's): one hole more than Fira's
    "shade",               # the checker fit to this family's line height (950 / -260 for Fira's 900 / -300): (9,30) vs (13,24)
}
# the proportional families only: www is three of our w here (Fira joins them); the mono families draw Fira's joined www
BY_DESIGN_PROPORTIONAL = {"w_w_w.liga"}


# Comic Neue's own heights, not Fira's: ordinals, the tail of Q; its fractions (the italics draw them
# standing on the baseline, the uprights hanging below it). ¹²³⁴ are Fira's since the 2026-11-29 audit.
NEUE_HEIGHTS = {0x51, 0x51A, 0xAA, 0xBA, 0xBC, 0xBD, 0xBE}


def _squeezed(u):
    """Mono: a Greek capital with its breathings and accents beside it is squeezed into the cell as a
    whole (pipeline/mono.py), more at heavy weights: its ink follows the weight axis less. Fractions too."""
    ch = chr(u)
    return unicodedata.normalize("NFKD", ch) != ch and 0x1F00 <= u <= 0x1FFF and unicodedata.category(ch) in ("Lu", "Lt")


def _same_by_design(a, b):
    """Pairs this family draws alike on purpose: T and t cedilla = T and t comma (as Comic Neue's italics),
    and Greek iota as the dotless i stick, with whatever marks they carry."""
    if {a, b} in ({0x163, 0x21B}, {0x162, 0x21A}):
        return True
    base = {unicodedata.normalize("NFKD", chr(u))[0].replace("i", "ı").replace("і", "ı") for u in (a, b)}
    return base == {"ı", "ι"}


def judge(data, fira):
    """data: {style stem: measurements}. -> {kind: {style: [glyph (detail)]}}"""
    found = {}

    def flag(kind, style, name, detail=""):
        found.setdefault(kind, {}).setdefault(style, []).append(f"{name}{detail}")

    by_u_fira = {m["u"]: m for m in fira["glyphs"].values()}
    ref, ok = topology.reference(), topology.also_ok()
    for fam, f in C.FAMILIES.items():
        for italic in (False, True):
            styles = {w: C.file_stem(fam, w, italic) for w in C.WEIGHTS if C.file_stem(fam, w, italic) in data}
            ws = list(styles)
            G = {w: data[styles[w]]["glyphs"] for w in ws}
            names = set().union(*(set(g) for g in G.values())) if G else set()
            # the family's own ink ratio to Regular, per weight
            med = {}
            if "Regular" in G:
                for w in ws:
                    r = [G[w][n]["ink"] / G["Regular"][n]["ink"] for n in G[w]
                         if G[w][n].get("ink", 0) > 2000 and G["Regular"].get(n, {}).get("ink", 0) > 2000]
                    med[w] = _median(r) if len(r) > 50 else None
            for n in sorted(names):
                ms = {w: G[w][n] for w in ws if n in G[w] and "ink" in G[w][n]}
                for w in ws:
                    m = G[w].get(n)
                    if m and m.get("empty") and m["u"] in by_u_fira and "ink" in by_u_fira[m["u"]] and m["cat"][0] not in "ZC":
                        flag("empty", styles[w], n)
                if len(ms) < 3:
                    continue
                letter = next(iter(ms.values()))["cat"][0] in "LN"
                order_all = [w for w in ws if w in ms]
                shapes = [(m["pieces"], len(m["holes"])) for m in ms.values()]
                common = max(set(shapes), key=shapes.count)
                for w, m in ms.items():
                    here = (m["pieces"], len(m["holes"]))
                    # a shape some upstream master draws is no accident (Bold closes the bowl of @)
                    if here != common and here != ref.get(m["u"]) and here not in ok.get(m["u"], ()) and m["u"] not in topology.REDRAWN:
                        flag("topology", styles[w], n, f"({here[0]},{here[1]} vs {common[0]},{common[1]})")
                    if letter and m["cat"] != "No" and m["u"] not in topology.REDRAWN and not (f["mono"] and _squeezed(m["u"])) \
                            and med.get(w) and w != "Regular" and "Regular" in ms and ms["Regular"]["ink"] > 2000:
                        v = m["ink"] / ms["Regular"]["ink"] / med[w]
                        if not 0.75 < v < 1.33:
                            flag("weight", styles[w], n, f"({v:.2f})")
                    # gaps close and corners sharpen steadily with weight: a glitch is a jump against the
                    # weights next to it (both sides, or the one side an end weight has)
                    i = order_all.index(w)
                    for kind, floor, least in (("spike", SPIKE_FLOOR, 0.004), ("crowded", 0.03, 0.004), ("slit", unweld.TIGHT_FLOOR, 40)) \
                            if m["cat"][0] in "LNMP" else ():  # symbols: outlines are thin by design
                        beside = [ms[x][kind] for x in order_all[max(0, i - 1):i] + order_all[i + 1:i + 2] if kind in ms[x]]
                        if kind in m and beside and m[kind] > floor and m[kind] > 2.5 * max(max(beside), least):
                            flag(kind, styles[w], n, f"({m[kind]:.3g} vs {max(beside):.3g})")
                    if m.get("near"):
                        flag("near", styles[w], n)
                    if m.get("skia"):
                        flag("unmeasured", styles[w], n)  # skia failed in the measuring itself: spike/slit unknown
                order = [w for w in ws if w in ms]
                for a, b in zip(order, order[1:]):
                    ha, hb = ms[a]["holes"], ms[b]["holes"]
                    if letter and len(ha) == len(hb) and any(x < 0.55 * y for x, y in zip(ha, hb)):
                        flag("starved", styles[a], n, f"(vs {b})")
            # every glyph with ink: the same pieces and holes at every weight
            T = {w: data[styles[w]].get("topo", {}) for w in ws}
            if len(ws) > 1:
                for n in sorted(set().union(*T.values())):
                    seen = [tuple(T[w][n]) for w in ws if n in T[w]]
                    if len(set(seen)) > 1 and not n.startswith("clank.eye"):
                        usual = tuple(T["Regular"][n]) if n in T.get("Regular", {}) else max(set(seen), key=seen.count)
                        for w in ws:
                            if n in T[w] and tuple(T[w][n]) != usual:
                                flag("weightdep", styles[w], n, f"({T[w][n][0]},{T[w][n][1]} vs {usual[0]},{usual[1]})")
            named = unweld.name_reference()
            for w in ws:
                style, D = styles[w], data[styles[w]]
                cmap = {m["u"]: (n, m) for n, m in G[w].items()}
                for n, t in T[w].items():  # no code point reference: Fira's glyph of the same name
                    if n in G[w] or n not in named or n in BY_DESIGN or (n in BY_DESIGN_PROPORTIONAL and not f["mono"]):
                        continue
                    (a, b), (ra, rb) = t, named[n]
                    for kind, hit in (("welded", a < ra), ("broke apart", a > ra), ("new hole", b > rb), ("filled counter", b < rb)):
                        if hit:
                            flag(f"{kind} (no code point)", style, n, f"({a},{b} vs {ra},{rb})")
                at = cmap.get(0x40)
                if at and "ink" in at[1] and (at[1]["pieces"], len(at[1]["holes"])) != ref.get(0x40):
                    flag("new hole", style, at[0], " (the bowl of the a in @ must stay open)")
                for n, (off, specks) in D.get("grid", {}).items():  # every glyph, unencoded and exempt ones too
                    if off:
                        flag("offgrid", style, n)
                    if specks:
                        flag("dust", style, n, f"({specks})")
                for n, m in G[w].items():
                    if "ink" not in m:
                        continue
                    x0, _, x1, _ = m["ubox"] if f["mono"] else m["box"]
                    ch = chr(m["u"])
                    if f["mono"]:
                        cell = C.MONO_ADV * (2 if unicodedata.east_asian_width(ch) in "WF" else 1)  # wide: two cells
                        if m["adv"] not in (0, cell):
                            flag("width", style, n, f"={m['adv']}")
                        if m["cat"][0] == "L" and (x0 < -45 or x1 > cell + 45):
                            flag("spill", style, n, f"({x0:.0f},{x1 - cell:+.0f})")
                    elif m["cat"] in ("Lu", "Lt"):
                        base = cmap.get(ord(unicodedata.normalize("NFKD", ch)[0]))
                        if base and base[0] != n and "ink" in base[1] and x0 < min(base[1]["box"][0], 0) - 30:
                            flag("spill", style, n, f"({x0:.0f})")
                    # against Fira's drawing of the same character
                    fm = by_u_fira.get(m["u"])
                    if fm and "ink" in fm and m["cat"][0] in "LN" and not f["dyslexic"]:
                        for i, edge in ((3, "top"), (1, "bottom")):
                            d = m["ubox"][i] / D["cap"] - fm["ubox"][i] / fira["cap"]
                            if abs(d) > 0.2 and m["u"] not in NEUE_HEIGHTS:
                                flag("height", style, n, f"({edge} {d:+.2f} cap)")
                # twins: alike here, different in Fira
                both = sorted(((m["ubox"][2] - m["ubox"][0]) / max(m["ubox"][3] - m["ubox"][1], 1), n, m)
                              for n, m in G[w].items() if "sig" in m and m["u"] in by_u_fira and "sig" in by_u_fira[m["u"]])
                for i, (ra, na, ma) in enumerate(both):
                    for rb, nb, mb in both[i + 1:]:
                        if rb > ra * 1.03:
                            break
                        if _dist(ma["sig"], mb["sig"]) < 0.012 and _dist(by_u_fira[ma["u"]]["sig"], by_u_fira[mb["u"]]["sig"]) > 0.05 \
                                and not _same_by_design(ma["u"], mb["u"]):
                            flag("twin", style, f"{na}={nb}")
                # against the upstream drawing's pieces and holes (pipeline/topology.py)
                against = topology.compare({m["u"]: (n, (m["pieces"], len(m["holes"]))) for n, m in G[w].items() if "ink" in m})
                for kind, names in against.items():
                    for n in names:
                        if not (kind == "merged" and n in JOINED_BY_DESIGN) and not (f["dyslexic"] and n == "zero"):
                            flag("welded" if kind == "merged" else kind.lower(), style, n)
                if w == "Regular" and not f["dyslexic"]:
                    far = sorted(((_dist(m["sig"], by_u_fira[m["u"]]["sig"]), n) for _, n, m in both), reverse=True)[:30]
                    for d, n in far:
                        flag("strange", style, n, f"({d:.2f})")
    return found


def check(jobs):
    stems = sorted(p.stem for p in UFO.glob("ComicClank*.ufo"))
    with ProcessPoolExecutor(jobs) as ex:
        data = dict(zip(stems, ex.map(measure_style, stems)))
    found = judge(data, measure_fira())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "findings.json").write_text(json.dumps(found, indent=1))
    total = 0
    for kind, per in found.items():
        n = sum(len(v) for v in per.values())
        total += 0 if kind in ("strange", "unmeasured", "crowded") else n
        glyphs_hit = {}
        for style, names in per.items():
            for x in names:
                glyphs_hit.setdefault(x.split("(")[0], []).append(style.replace("ComicClank", "") or "Sans")
        print(f"== {kind}: {n} in {len(per)} styles, {len(glyphs_hit)} glyphs")
        for g, where in sorted(glyphs_hit.items(), key=lambda kv: -len(kv[1]))[:400]:
            print(f"   {g}: {len(where)}: {' '.join(where[:8])}{' …' if len(where) > 8 else ''}")
    print(f"{len(stems)} styles, findings (without 'strange', 'unmeasured', 'crowded'): {total}")
    return total


# ---------- sheets ----------

def _draw(font, name, x, y, colour="#000"):
    pen = SVGPathPen(font)
    font[name].draw(pen)
    return f'<path transform="translate({x},{y + 1000}) scale(1,-1)" fill="{colour}" d="{pen.getCommands()}"/>'


def flags(out_dir, kinds):
    """One row per flagged glyph: its five weights (flagged ones underlined red), then Fira's drawing in blue."""
    found = json.loads((OUT / "findings.json").read_text())
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fira = glyphs.fira(400.0)
    fira_by = fira.by_unicode()
    fonts = {}
    for kind in kinds or [k for k in found if k != "near"]:
        rows = {}  # (family prefix + slant, glyph) -> flagged weights
        for style, names in found.get(kind, {}).items():
            fam, st = style.split("-")
            for x in names:
                for g in x.split("(")[0].split("="):
                    rows.setdefault((fam, st.endswith("Italic"), g), set()).add(st)
        best = {}
        for (fam, italic, g), sts in rows.items():
            if (g, italic) not in best or len(sts) > len(rows[best[g, italic], italic, g]):
                best[g, italic] = fam
        keys = sorted((fam, italic, g) for (g, italic), fam in best.items())
        for page in range(0, len(keys), 24):
            parts, y = [], 0
            for fam, italic, g in keys[page:page + 24]:
                x, u = 60, None
                for w in C.WEIGHTS:
                    st = C.style_name(w, italic).replace(" ", "")
                    stem = f"{fam}-{st}"
                    if not (UFO / f"{stem}.ufo").exists():
                        continue
                    font = fonts.setdefault(stem, ufoLib2.Font.open(UFO / f"{stem}.ufo"))
                    if g in font:
                        parts.append(_draw(font, g, x, y))
                        if st in rows[fam, italic, g]:
                            parts.append(f'<rect x="{x}" y="{y + 1230}" width="{max(font[g].width, 300)}" height="30" fill="#d22"/>')
                        u = font[g].unicodes[0] if font[g].unicodes else u
                    x += 1300
                if u in fira_by:
                    pen = SVGPathPen(None)
                    fira[fira_by[u]].path.draw(pen)
                    parts.append(f'<path transform="translate({x},{y + 1000}) scale(1,-1)" fill="#25c" d="{pen.getCommands()}"/>')
                parts.append(f'<text x="{x + 1300}" y="{y + 700}" font-size="260" font-family="monospace">{fam.replace("ComicClank", "") or "Sans"}{" It" if italic else ""} {g}</text>')
                y += 1500
            name = out_dir / f"{kind}-{page // 24}.svg"
            name.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 13500 {y + 100}">'
                            f'<rect width="100%" height="100%" fill="white"/>{"".join(parts)}</svg>')
            print(name, len(keys[page:page + 24]), "rows")


def sheet(out_dir, styles):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stem in styles:
        font = ufoLib2.Font.open(UFO / f"{stem}.ufo")
        cmap = {u: g.name for g in font for u in g.unicodes}
        parts, y, width = [], 0, 0
        for row in ROWS:
            x = 60
            for ch in row:
                name = cmap.get(ord(ch))
                if not name:
                    parts.append(f'<rect x="{x}" y="{y + 300}" width="300" height="700" fill="#f6c"/>')  # missing glyph
                    x += 340
                    continue
                g = font[name]
                parts.append(_draw(font, name, x, y))
                parts.append(f'<path transform="translate({x},{y + 1000}) scale(1,-1)" d="M0 -40V-90M{g.width} -40V-90" stroke="#39f" stroke-width="5" fill="none"/>')
                x += g.width + (0 if row is ROWS[-1] else 40)
                if x > WRAP:
                    width, x, y = max(width, x), 60, y + 1450
            width, y = max(width, x), y + 1450
        (out_dir / f"{stem}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width + 60} {y + 100}">'
            f'<rect width="100%" height="100%" fill="white"/>{"".join(parts)}</svg>')
        print(out_dir / f"{stem}.svg")


# ---------- pair gaps ----------

PAIR_ROW = 4   # units between the rows the ink edges are read on
PAIR_MIN = 6   # a text face keeps this much white between two letters
PAIR_PUNCT = ".,:;!?'\"()[]{}-/\u2013\u2014\u00ab\u00bb\u2018\u2019\u201c\u201d\u201e\u2026\u00bf\u00a1"
PAIR_RANGES = ((0x21, 0x17F), (0x218, 0x21B), (0x386, 0x3CE), (0x400, 0x45F), (0x490, 0x491))


def _pair_script(u):
    ch = chr(u)
    cat = unicodedata.category(ch)
    if cat == "Nd" or ch in PAIR_PUNCT:
        return "any"
    if cat[0] != "L" or not any(a <= u <= b for a, b in PAIR_RANGES):
        return None
    word = unicodedata.name(ch, "").split(" ")[0]
    return word if word in ("LATIN", "GREEK", "CYRILLIC") else None


def pairs_style(stem_name):
    """-> {touch, under, pairs, ligs, worst: [(gap, text, left glyph, right glyph)]} for one UFO."""
    import uharfbuzz as hb
    from io import BytesIO
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    font = ufoLib2.Font.open(UFO / f"{stem_name}.ufo")
    order = list(font.glyphOrder)
    cmap = {u: g.name for g in font for u in g.unicodes}
    # shaping-only font: the UFO's glyph order, advances and features, empty outlines (GSUB is what counts)
    fb = FontBuilder(C.UPM, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({n: empty for n in order})
    fb.setupHorizontalMetrics({n: (round(font[n].width), 0) for n in order})
    fb.setupHorizontalHeader()
    fb.setupMaxp()
    addOpenTypeFeaturesFromString(fb.font, font.features.text or "")
    bio = BytesIO()
    fb.font.save(bio)
    hbf = hb.Font(hb.Face(hb.Blob(bio.getvalue())))
    side = {(k.startswith("public.kern1"), m): k for k, ms in font.groups.items() if k.startswith("public.kern") for m in ms}
    kerning = dict(font.kerning)

    def kern(l, r):
        for a in (l, side.get((True, l))):
            for b in (r, side.get((False, r))):
                if a and b and (a, b) in kerning:
                    return kerning[a, b]
        return 0

    ys = list(range(C.DESCENT, C.ASCENT + 1, PAIR_ROW))
    prof = {}

    def edges(name):
        """Per row: (white right of the ink up to the advance, white left of the ink), None on empty rows."""
        if name not in prof:
            p = pathops.Path()
            font[name].draw(p.getPen(glyphSet=font))
            adv = font[name].width
            rr = runs(p, ys) if not is_empty(p) else []
            rows = [(i, adv - r[-1][1], r[0][0]) for i, r in enumerate(rr) if r]
            prof[name] = (rows, min((a for _, a, _ in rows), default=1e9), min((b for _, _, b in rows), default=1e9),
                          {i: b for i, _, b in rows})
        return prof[name]

    chars = [(u, s) for u, s in ((u, _pair_script(u)) for u in sorted(cmap)) if s]
    out = dict(touch=0, under=0, pairs=0, ligs=0, worst=[])
    seen = {}
    for ua, sa in chars:
        for ub, sb in chars:
            if sa != sb and "any" not in (sa, sb):
                continue
            b = hb.Buffer()
            b.add_str(chr(ua) + chr(ub))
            b.guess_segment_properties()
            hb.shape(hbf, b)
            names = [order[i.codepoint] for i in b.glyph_infos]
            if len(names) != 2:
                out["ligs"] += 1
                continue
            out["pairs"] += 1
            key = tuple(names)
            if key not in seen:
                (ra, amin, _, _), (_, _, bmin, lb) = edges(names[0]), edges(names[1])
                k = kern(*names)
                gap = None
                if amin + bmin + k < PAIR_MIN:  # else no row can be under it
                    gap = min((a + lb[i] for i, a, _ in ra if i in lb), default=None)
                    gap = None if gap is None else gap + k
                seen[key] = gap
            gap = seen[key]
            if gap is not None and gap < PAIR_MIN:
                out["under"] += 1
                out["touch"] += gap <= 0
                out["worst"].append((round(gap, 1), chr(ua) + chr(ub), names[0], names[1]))
    out["worst"].sort()
    return out


def pairs(jobs):
    stems = sorted(p.stem for p in UFO.glob("ComicClank*.ufo"))
    with ProcessPoolExecutor(jobs) as ex:
        data = dict(zip(stems, ex.map(pairs_style, stems)))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "pairs.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print(f"shaped pairs with kerning on, rows {PAIR_ROW} units apart; touch: gap <= 0; under: gap < {PAIR_MIN}")
    for fam in C.FAMILIES:
        mine = {s: d for s, d in data.items() if s.split("-")[0] == C.file_stem(fam, "Regular", False).split("-")[0]}
        if not mine:
            continue
        print(f"== {fam}: {sum(d['touch'] for d in mine.values())} touch or overlap, {sum(d['under'] for d in mine.values())} "
              f"under {PAIR_MIN}, of {sum(d['pairs'] for d in mine.values())} pairs in {len(mine)} styles")
        for s, d in mine.items():
            print(f"   {s.split('-')[1]}: touch {d['touch']}, under {PAIR_MIN}: {d['under']}, pairs {d['pairs']}, ligatures skipped {d['ligs']}")
        worst = sorted((g, t, s.split("-")[1], a, b) for s, d in mine.items() for g, t, a, b in d["worst"])
        seen, n = set(), 0
        print("   worst 20 (gap, pair, style; each pair once, its worst style):")
        for g, t, s, a, b in worst:
            if t in seen:
                continue
            seen.add(t)
            print(f"     {g:7.1f}  {t}  {s}  ({a} {b})")
            n += 1
            if n == 20:
                break


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["sheet"]:
        sheet(a[1], a[2:])
    elif a[:1] == ["pairs"]:
        pairs(int(a[a.index("-j") + 1]) if "-j" in a else 6)
    elif a[:1] == ["flags"]:
        flags(a[1], a[2:])
    else:
        sys.exit(1 if check(int(a[a.index("-j") + 1]) if "-j" in a else 8) else 0)
