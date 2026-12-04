"""Bake the Clank eye glyph outlines into sources/clank-eye/eye.json.

The Clank eye is the Open Clank mark (eye in a triangle), drawn here from the mark's
proportions. The owner picked "light line, medium dynamics" for the outline and the
solid version (prototype P4 / Q4). Run this only to redraw the glyph on purpose: the
build reads the baked JSON, so retuning the letters never changes the approved eye.

  uv run python scripts/make_clank_eye.py
"""
import json
import sys
from pathlib import Path as FsPath

ROOT = FsPath(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fontTools.pens.svgPathPen import SVGPathPen  # noqa: E402
from pathops import LineCap, LineJoin  # noqa: E402

from pipeline import config as C, dynamics  # noqa: E402
from pipeline.geom import Path, bounds, clean, difference, intersect, is_empty, rect, remap, scale, translate, union  # noqa: E402

OUT = ROOT / "sources" / "clank-eye" / "eye.json"
FAR = 5000

# Mark proportions, measured on the 1024px logo (y down): stroke centre lines.
APEX, BL, BR = (512, 185), (160, 808), (865, 808)
LENS_L, LENS_R, LENS_UP, LENS_DOWN = (300, 577), (725, 577), (512, 297), (512, 857)  # quad control points
IRIS, IRIS_R, GLINT, GLINT_R = (512, 575), 112, (546, 532), 35
BOX = (185 - 26, 808 + 26)

HEIGHT, BASE = 760, -30      # a bit taller than caps, so the eye has room
DYNAMICS = 0.9               # owner: "medium dynamics"
XH = C.XH + (C.DYS_XH - C.XH) * DYNAMICS
SIDE = 45                    # sidebearing
MONO_WIDTH = 580

# Triangle stroke per weight (owner picked the 44 "light line"; other weights follow it),
# and the eye outline's share of it (lighter, so the eye stays open).
STROKE = {"Light": (38, 0.9), "Regular": (44, 0.9), "Medium": (49, 0.87), "SemiBold": (53, 0.83), "Bold": (58, 0.8)}
SLAB_STROKE = {"Light": (62, 0.75), "Regular": (72, 0.7), "Medium": (77, 0.67), "SemiBold": (81, 0.63), "Bold": (86, 0.6)}  # even stroke, no dynamics


def stroked(draw, w):
    p = Path()
    draw(p.getPen())
    p.stroke(w, LineCap.ROUND_CAP, LineJoin.ROUND_JOIN, 4)
    p.convertConicsToQuads()
    return clean(p)


def disc(c, r):
    p = Path()
    pen = p.getPen()
    k = 0.5523 * r
    x, y = c
    pen.moveTo((x + r, y))
    pen.curveTo((x + r, y + k), (x + k, y + r), (x, y + r))
    pen.curveTo((x - k, y + r), (x - r, y + k), (x - r, y))
    pen.curveTo((x - r, y - k), (x - k, y - r), (x, y - r))
    pen.curveTo((x + k, y - r), (x + r, y - k), (x + r, y))
    pen.closePath()
    return p


def tri(pen):
    pen.moveTo(APEX); pen.lineTo(BR); pen.lineTo(BL); pen.closePath()


def lens(pen):
    pen.moveTo(LENS_L); pen.qCurveTo(LENS_UP, LENS_R); pen.qCurveTo(LENS_DOWN, LENS_L); pen.closePath()


def mark(stroke, eye, solid, max_width=None, iris_k=1.0):
    """The mark in font units, HEIGHT tall from BASE. stroke = triangle stroke in font units.
    iris_k: the iris (and its glint) drawn this much smaller about its own centre."""
    def build(w):
        gx, gy = IRIS[0] + (GLINT[0] - IRIS[0]) * iris_k, IRIS[1] + (GLINT[1] - IRIS[1]) * iris_k
        iris = difference(disc(IRIS, IRIS_R * iris_k), disc((gx, gy), GLINT_R * iris_k))
        if solid:  # filled triangle, eye knocked out, iris left solid
            fill, inner = Path(), Path()
            tri(fill.getPen())
            lens(inner.getPen())
            return union(difference(union(clean(fill), stroked(tri, w)), clean(inner)), iris)
        return union(stroked(tri, w), union(stroked(lens, w * eye), iris))

    k = HEIGHT / (BOX[1] - BOX[0])
    for _ in range(3):  # stroke depends on scale, scale on the stroked bounds
        p = build(stroke / k)
        x0, y0, x1, y1 = bounds(p)
        k = HEIGHT / (y1 - y0)
        if max_width:
            k = min(k, max_width / (x1 - x0))
    return clean(translate(scale(translate(p, -x0, -y1), k, -k), 0, BASE))


def bottom_weight(p, s, r):
    """The letters' bottom bands as approved on the prototype: sideways growth, 28/14 units
    (x s x r) joined by ramps. Copied here on purpose, so this glyph is frozen."""
    d1, d2 = 28 * s * r, 14 * s * r
    knots = [(-FAR, d1), (0.12 * XH, d1), (0.28 * XH, d2), (0.34 * XH, d2), (0.50 * XH, 0.0)]
    out = p
    for (ya, wa), (yb, wb) in zip(knots, knots[1:]):
        piece = intersect(p, rect(-FAR, ya, FAR, yb))
        if is_empty(piece):
            continue
        k = (wb - wa) / (yb - ya)
        for f in (1, 0.5, -0.5, -1):
            out = union(out, remap(piece, lambda x, y, f=f: (x + f * (wa + k * (y - ya)), y)))
    return out


def jazzy(p, stroke):
    r = stroke / 72
    return dynamics.top_flare(bottom_weight(p, DYNAMICS, r), DYNAMICS, XH, r, stroke)


def entry(p, mono):
    p = clean(p)
    x0, _, x1, _ = bounds(p)
    if mono:  # smaller to fit the cell, so centre it on the cap height
        _, y0, _, y1 = bounds(p)
        p, adv = translate(p, (C.MONO_ADV - (x1 - x0)) / 2 - x0, C.CAP / 2 - (y0 + y1) / 2), C.MONO_ADV
    else:
        p, adv = translate(p, SIDE - x0), round((x1 - x0) + 2 * SIDE)
    pen = SVGPathPen(None, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
    p.draw(pen)
    return {"d": pen.getCommands(), "adv": adv}


IRIS_GAP = 8.0   # units of white a redrawn iris keeps to the lids (the approved light weights keep 2 to 10)
IRIS_STEPS = (1.0, 0.96, 0.92, 0.88, 0.84, 0.8, 0.76, 0.72, 0.68, 0.64, 0.6)


def iris_clear(p, gap):
    """Is the iris a piece of its own, `gap` away from the lids? (From Medium up the heavier
    line and the dynamics welded it to the upper lid in the mono eye, at Bold in the others:
    the mark then changed its pieces with the weight.)"""
    from pipeline import unweld
    from pipeline.sans import components
    parts = [c for c in components(p) if abs(c.area) >= 30]
    return len(parts) == 2 and not (gap and unweld._welds(parts, [bounds(c) for c in parts], gap / 2))


def main():
    """Entries whose iris stands clear stay exactly as baked (the approved drawings). One whose
    iris meets a lid is drawn again with the iris smaller, in steps, until it is clear: lines
    and dynamics keep their weight."""
    data = json.loads(OUT.read_text()) if OUT.exists() else {}
    redrawn = {}
    for weight in C.WEIGHTS:
        stroke, eye = STROKE[weight]
        m = 0.8 * stroke   # the mono eye is ~0.65 the size: lighter line and dynamics, or the eye fills in at Bold
        ss, se = SLAB_STROKE[weight]
        variants = (("", lambda k: jazzy(mark(stroke, eye, False, iris_k=k), stroke), False, stroke * eye),
                    ("/mono", lambda k: jazzy(mark(m, eye, False, MONO_WIDTH - 20, iris_k=k), 0.65 * m), True, m * eye),
                    ("/slab", lambda k: mark(ss, se, False, iris_k=k), False, ss * se))
        for suffix, draw, mono, line in variants:
            key = f"clank.eye/{weight}{suffix}"
            for k in IRIS_STEPS:
                p = draw(k)
                # as drawn: any white at all will do (that is the approved eye). Smaller: a real gap.
                if iris_clear(p, 0.0 if k == 1 else IRIS_GAP):
                    break
            if k < 1 or key not in data:
                data[key] = entry(p, mono)
                redrawn[key] = k
            skey = f"clank.eye.solid/{weight}{suffix}"
            if skey not in data:  # the solid eye has no line to meet: baked once
                sdraw = {"": lambda: jazzy(mark(stroke, eye, True), stroke), "/mono": lambda: jazzy(mark(m, eye, True, MONO_WIDTH - 20), 0.65 * m),
                         "/slab": lambda: mark(ss, se, True)}[suffix]
                data[skey] = entry(sdraw(), mono)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1) + "\n")
    print("wrote", OUT, len(data), "outlines; iris drawn smaller in", redrawn)


if __name__ == "__main__":
    main()
