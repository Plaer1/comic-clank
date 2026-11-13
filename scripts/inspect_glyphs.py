"""Glyph inspection on the UFOs in build/ufo: checks the topology count cannot see, and contact sheets to look at.

  uv run python scripts/inspect_glyphs.py check [--since EPOCH]   # near-welds, starved counters, spill, mono widths
  uv run python scripts/inspect_glyphs.py sheet OUT_DIR STYLE...  # e.g. ComicClankSlab-Bold -> OUT_DIR/<style>.svg

check, per family across its weights:
  near     two pieces of one letter closer than 8 units (they weld in the curve refit or at small sizes)
  starved  a counter less than 0.55 of the same counter one weight heavier (a fill the hole count misses)
  spill    mono: letter ink outside the cell by more than 20; proportional: an accented capital whose
           marks reach more than 30 further left than its plain letter and the cell edge
  width    mono: an advance that is not 600 (or 0 for marks)
  weight   a glyph whose ink does not follow the weight axis like the rest of its family (stuck heavy, or
           left light by a fallback)
"""
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pathops  # noqa: E402
import ufoLib2  # noqa: E402
from fontTools.pens.svgPathPen import SVGPathPen  # noqa: E402

from pipeline import config as C, topology  # noqa: E402
from pipeline.geom import bounds, embolden, intersect, is_empty  # noqa: E402
from pipeline.sans import components  # noqa: E402

UFO = Path(__import__("os").environ.get("CC_UFO_DIR", ROOT / "build" / "ufo"))
WRAP = 24000  # units: sheet rows break here so glyphs stay large enough to judge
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


def path_of(font, name):
    p = pathops.Path()
    font[name].draw(p.getPen(glyphSet=font))
    return p


def holes(p):
    cs = [c for c in p.contours if abs(c.area) >= topology.DUST]
    if not cs:
        return []
    outer = max(cs, key=lambda c: abs(c.area)).clockwise
    return sorted(abs(c.area) for c in cs if c.clockwise != outer)


def near(p, r=4):
    parts = components(p)
    box = [bounds(c) for c in parts]
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            a, b = box[i], box[j]
            if a[0] - b[2] > 2 * r or b[0] - a[2] > 2 * r or a[1] - b[3] > 2 * r or b[1] - a[3] > 2 * r:
                continue
            if not is_empty(intersect(embolden(parts[i], r), embolden(parts[j], r))):
                return True
    return False


def check(since):
    bad = 0
    for fam, f in C.FAMILIES.items():
        for italic in (False, True):
            seen = {}  # weight -> {glyph: sorted hole areas}
            ink = {}   # weight -> {glyph: ink area}
            for w in C.WEIGHTS:
                stem = C.file_stem(fam, w, italic)
                d = UFO / f"{stem}.ufo"
                if not d.exists() or (d / "glyphs" / "contents.plist").stat().st_mtime < since:
                    continue
                font = ufoLib2.Font.open(d)
                cmap = {u: g.name for g in font for u in g.unicodes}
                out = {"near": [], "spill": [], "width": []}
                seen[w] = {}
                for g in font:
                    if not g.unicodes or any(a <= g.unicodes[0] <= b for a, b in topology.EXEMPT):
                        continue
                    ch = chr(g.unicodes[0])
                    cat = unicodedata.category(ch)
                    p = path_of(font, g.name)
                    if is_empty(p):
                        continue
                    letter = cat[0] == "L"
                    if letter or cat == "No":
                        seen[w][g.name] = holes(p)
                        ink.setdefault(w, {})[g.name] = abs(p.area) if abs(p.area) > 2000 else None
                        try:  # plain letters may be drawn in close pieces (Fira's k): only composites count
                            if (cat == "No" or unicodedata.normalize("NFKD", ch) != ch) and near(p):
                                out["near"].append(g.name)
                        except pathops.PathOpsError:
                            out["near"].append(g.name + "(skia)")
                    x0, _, x1, _ = bounds(p)
                    if f["mono"]:
                        if g.width not in (0, C.MONO_ADV):
                            out["width"].append(f"{g.name}={g.width}")
                        tol = 20 + (130 if italic else 0)  # the lean itself reaches out of the cell
                        if letter and (x0 < -tol or x1 > C.MONO_ADV + tol):
                            out["spill"].append(f"{g.name}({x0:.0f},{x1 - C.MONO_ADV:+.0f})")
                    elif cat in ("Lu", "Lt"):
                        base = cmap.get(ord(unicodedata.normalize("NFKD", ch)[0]))
                        if base and base != g.name:
                            bx0 = bounds(path_of(font, base))[0]
                            if x0 < min(bx0, 0) - 30:
                                out["spill"].append(f"{g.name}({x0:.0f})")
                for kind, names in out.items():
                    if names:
                        bad += len(names)
                        print(f"{stem}: {kind} {len(names)}: {' '.join(names[:40])}")
            ws = [w for w in C.WEIGHTS if w in seen]
            if "Regular" in ink:  # a glyph that does not follow the weight axis: stuck heavy, or left light by a fallback
                for w in ws:
                    r = {n: a / ink["Regular"][n] for n, a in ink[w].items() if a and ink["Regular"].get(n)}
                    if w == "Regular" or len(r) < 50:
                        continue
                    med = sorted(r.values())[len(r) // 2]
                    off = [f"{n}({v / med:.2f})" for n, v in r.items() if not 0.8 < v / med < 1.25]
                    if off:
                        bad += len(off)
                        print(f"{C.file_stem(fam, w, italic)}: weight {len(off)} (ink vs Regular, x family median): {' '.join(off[:40])}")
            for a, b in zip(ws, ws[1:]):  # a lighter, b heavier
                starved = [n for n, ha in seen[a].items()
                           if n in seen[b] and len(ha) == len(seen[b][n]) and any(x < 0.55 * y for x, y in zip(ha, seen[b][n]))]
                if starved:
                    bad += len(starved)
                    print(f"{C.file_stem(fam, a, italic)}: starved {len(starved)} (vs {b}): {' '.join(starved[:40])}")
    print("findings:", bad)
    return bad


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
                pen = SVGPathPen(font)
                g.draw(pen)
                parts.append(f'<g transform="translate({x},{y + 1000}) scale(1,-1)"><path d="{pen.getCommands()}"/>'
                             f'<path d="M0 -40V-90M{g.width} -40V-90" stroke="#39f" stroke-width="5" fill="none"/></g>')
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
    else:
        sys.exit(1 if check(float(a[a.index("--since") + 1]) if "--since" in a else 0.0) else 0)
