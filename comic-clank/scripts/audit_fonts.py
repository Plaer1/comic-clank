"""Size and outline audit of built fonts: the things that make a font heavy or slow.

  uv run python scripts/audit_fonts.py [font files or dirs...]   (default: build/fonts)
  uv run python scripts/audit_fonts.py --topology [files or dirs...]   filled counters, slits, broken letters

Prints one row per font: file size, glyphs, outline points (total, mean per glyph, worst
glyph), table sizes that dominate, and outline defects (dust contours, off-grid or
duplicate points, wrong winding).
"""
import sys
from pathlib import Path

from fontTools.pens.areaPen import AreaPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent


def audit(path):
    f = TTFont(path)
    gs = f.getGlyphSet()
    names = f.getGlyphOrder()
    pts, worst, dust, dup, wind = 0, (0, ""), 0, 0, 0
    for name in names:
        rec = RecordingPen()
        gs[name].draw(rec)
        n, prev, cont, areas = 0, None, [], []
        for op, args in rec.value:
            n += len(args)
            if op == "moveTo":
                cont = [(op, args)]
            elif op == "closePath":
                pen = AreaPen()
                for o, a in cont + [("closePath", ())]:
                    getattr(pen, o)(*a)
                areas.append(pen.value)
                dust += abs(pen.value) < 30
            else:
                cont.append((op, args))
            if args:
                dup += args[-1] == prev
                prev = args[-1]
        pts += n
        worst = max(worst, (n, name))
        # the biggest contour is the outer one: CFF wants it counter-clockwise (+), glyf clockwise (-)
        if areas:
            big = max(areas, key=abs)
            wind += (big < 0) if "CFF " in f else (big > 0)
    size = Path(path).stat().st_size
    tables = sorted(((f.reader.tables[t].length, t) for t in f.reader.keys()), reverse=True)[:4]
    return dict(file=Path(path).name, kb=size // 1024, glyphs=len(names), pts=pts, mean=pts / len(names),
                worst=worst, dust=dust, dup=dup, wind=wind,
                tables=" ".join(f"{t.strip()}={n // 1024}k" for n, t in tables))


def topology_report(files):
    """Filled counters, new holes and broken letters per font (pipeline/topology.py)."""
    sys.path.insert(0, str(ROOT))
    from pipeline import topology
    total = 0
    for path in files:
        d = topology.compare(topology.of_font(TTFont(path)))
        if "Dyslexic" in Path(path).name:  # dotted zero: one more piece by design
            d["BROKE APART"] = [n for n in d["BROKE APART"] if n != "zero"]
        total += topology.count(d)
        print(f"{Path(path).name}: {topology.count(d)} topology defects, {len(d['merged'])} merged")
        for kind, names in d.items():
            if names:
                print(f"  {kind} {len(names)}: {' '.join(names)}")
    return total


def main():
    if sys.argv[1:2] == ["--topology"]:
        args = sys.argv[2:] or [str(ROOT / "build" / "fonts")]
        files = [p for a in args for p in (sorted(Path(a).rglob("*.otf")) if Path(a).is_dir() else [Path(a)])]
        sys.exit(1 if topology_report(files) else 0)
    args = sys.argv[1:] or [str(ROOT / "build" / "fonts")]
    files = [p for a in args for p in (sorted(Path(a).rglob("*.[ot]tf")) if Path(a).is_dir() else [Path(a)])]
    print(f"{'file':44} {'KB':>5} {'glyphs':>6} {'points':>7} {'mean':>5} {'worst glyph':>28} dust dup wind  tables")
    for p in files:
        r = audit(p)
        print(f"{r['file']:44} {r['kb']:5} {r['glyphs']:6} {r['pts']:7} {r['mean']:5.0f} "
              f"{r['worst'][1][:20]:>20} {r['worst'][0]:6} {r['dust']:4} {r['dup']:3} {r['wind']:4}  {r['tables']}")


if __name__ == "__main__":
    main()
