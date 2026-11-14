"""Whole-glyph-set audit on the UFOs in build/ufo, and sheets to look at. Runs before any font is compiled.

  uv run python scripts/inspect_glyphs.py check [-j N]            # every glyph of every style; writes build/audit/findings.json
  uv run python scripts/inspect_glyphs.py flags OUT_DIR [KIND...]  # sheets of the flagged glyphs: all weights + Fira's drawing
  uv run python scripts/inspect_glyphs.py sheet OUT_DIR STYLE...   # fixed contact sheet of one style

What check looks for, and the bug each kind was added for:
  One style gone wrong: a glyph is compared with itself in the other weights of its family and slant.
    topology  pieces or holes differ from the other weights
    starved   a counter under 0.55 of the same counter one weight heavier (Dyslexic Regular g: bowl filled)
    weight    ink that does not follow the weight axis like the family (light leftovers in Dyslexic Bold)
    spike     far more thin slivers than in the other weights (the wedge on Light Ѭ)
    slit      far more hairline white than in the other weights (bite marks, pinched joins)
  Wrong in every style: a glyph is compared with Fira Code's drawing of the same character.
    twin      two characters drawn alike that Fira draws differently (italic ¾ = ¼, ţ = Ţ)
    height    a letter or figure in another height class than Fira's (ţ drawn as a capital)
    empty     no ink where Fira has ink
    strange   the shapes furthest from Fira's, Regular only: a list to look at, not a verdict
  Any style:
    near      pieces of a composite or fraction closer than 8 units (they weld at small sizes)
    spill     mono: letter ink outside the cell; proportional: marks of a capital far left of its cell
    width     mono: an advance that is not 600 (0 for marks)
"""
import json
import math
import os
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pathops  # noqa: E402
import ufoLib2  # noqa: E402
from fontTools.pens.svgPathPen import SVGPathPen  # noqa: E402

from pipeline import config as C, glyphs, topology  # noqa: E402
from pipeline.geom import bounds, embolden, intersect, is_empty, remap, thin  # noqa: E402
from pipeline.proportional import runs  # noqa: E402
from pipeline.sans import components  # noqa: E402

UFO = Path(os.environ.get("CC_UFO_DIR", ROOT / "build" / "ufo"))
OUT = ROOT / "build" / "audit"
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
        for k, (dx, dy) in ((1.0, (0.0, 0.0)), (1.06, (0.013, 0.007))):
            try:
                qq = q if not dx else remap(q, lambda x, y: (x + dx, y + dy))
                a = 1 - abs(embolden(thin(qq, 0.2 * k * stem), 0.2 * k * stem).area) / ink
                b = abs(thin(embolden(qq, 0.15 * k * stem), 0.15 * k * stem).area) / ink - 1
                spike.append(a)
                slit.append(b)
            except pathops.PathOpsError:
                pass
        if len(spike) == 2:
            m["spike"], m["slit"] = round(min(spike), 4), round(min(slit), 4)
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
        if got.get("stamp") == stamp:
            return got
    font = ufoLib2.Font.open(d)
    italic = stem_name.endswith("Italic")

    def path(name):
        p = pathops.Path()
        font[name].draw(p.getPen(glyphSet=font))
        return p
    lp = path("l")
    stem = _stem(remap(lp, lambda x, y: (x - y * TAN, y)) if italic else lp)
    got = dict(stamp=stamp, stem=stem, cap=bounds(path("H"))[3], xh=bounds(path("x"))[3],
               glyphs=measure(((g.name, path(g.name), g.width, list(g.unicodes)) for g in font), italic, stem))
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


# Comic Neue's own heights, not Fira's: superiors, ordinals, the tail of Q; its fractions (the italics
# draw them standing on the baseline, the uprights hanging below it)
NEUE_HEIGHTS = {0xB2, 0xB3, 0xB9, 0x2074, 0x51, 0x51A, 0xAA, 0xBA, 0xBC, 0xBD, 0xBE}


def _squeezed(u):
    """Mono: a Greek capital with its breathings and accents beside it is squeezed into the cell as a
    whole (pipeline/mono.py), more at heavy weights: its ink follows the weight axis less. Fractions too."""
    ch = chr(u)
    return unicodedata.normalize("NFKD", ch) != ch and 0x1F00 <= u <= 0x1FFF and unicodedata.category(ch) in ("Lu", "Lt")


def _same_by_design(a, b):
    """Pairs this family draws alike on purpose: t cedilla = t comma (as Comic Neue's italics),
    and Greek iota as the dotless i stick, with whatever marks they carry."""
    if {a, b} == {0x163, 0x21B}:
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
                    for kind, floor in (("spike", 0.035), ("slit", 0.03)) if m["cat"][0] in "LNMP" else ():  # symbols: outlines are thin by design
                        beside = [ms[x][kind] for x in order_all[max(0, i - 1):i] + order_all[i + 1:i + 2] if kind in ms[x]]
                        if kind in m and beside and m[kind] > floor and m[kind] > 2.5 * max(max(beside), 0.004):
                            flag(kind, styles[w], n, f"({m[kind]:.3f} vs {max(beside):.3f})")
                    if m.get("near"):
                        flag("near", styles[w], n)
                    if m.get("skia"):
                        flag("unmeasured", styles[w], n)  # skia failed in the measuring itself: spike/slit unknown
                order = [w for w in ws if w in ms]
                for a, b in zip(order, order[1:]):
                    ha, hb = ms[a]["holes"], ms[b]["holes"]
                    if letter and len(ha) == len(hb) and any(x < 0.55 * y for x, y in zip(ha, hb)):
                        flag("starved", styles[a], n, f"(vs {b})")
            for w in ws:
                style, D = styles[w], data[styles[w]]
                cmap = {m["u"]: (n, m) for n, m in G[w].items()}
                for n, m in G[w].items():
                    if "ink" not in m:
                        continue
                    x0, _, x1, _ = m["ubox"] if f["mono"] else m["box"]
                    ch = chr(m["u"])
                    if f["mono"]:
                        if m["adv"] not in (0, C.MONO_ADV):
                            flag("width", style, n, f"={m['adv']}")
                        if m["cat"][0] == "L" and (x0 < -45 or x1 > C.MONO_ADV + 45):
                            flag("spill", style, n, f"({x0:.0f},{x1 - C.MONO_ADV:+.0f})")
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
        total += 0 if kind in ("strange", "unmeasured") else n
        glyphs_hit = {}
        for style, names in per.items():
            for x in names:
                glyphs_hit.setdefault(x.split("(")[0], []).append(style.replace("ComicClank", "") or "Sans")
        print(f"== {kind}: {n} in {len(per)} styles, {len(glyphs_hit)} glyphs")
        for g, where in sorted(glyphs_hit.items(), key=lambda kv: -len(kv[1]))[:400]:
            print(f"   {g}: {len(where)}: {' '.join(where[:8])}{' …' if len(where) > 8 else ''}")
    print(f"{len(stems)} styles, findings (without 'strange', 'unmeasured'): {total}")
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


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["sheet"]:
        sheet(a[1], a[2:])
    elif a[:1] == ["flags"]:
        flags(a[1], a[2:])
    else:
        sys.exit(1 if check(int(a[a.index("-j") + 1]) if "-j" in a else 8) else 0)
