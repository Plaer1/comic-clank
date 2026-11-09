"""Create blank Regular UFO sources for each Comic Clank style.

Existing UFOs are skipped, so this never overwrites drawn glyphs.
"""
from pathlib import Path

import ufoLib2

SOURCES = Path(__file__).resolve().parent.parent / "sources"

# Shared vertical metrics keep the styles aligned when mixed in one line.
SHARED = dict(unitsPerEm=1000, ascender=800, descender=-200, capHeight=700, xHeight=500)

STYLES = {
    # style: (familyName, fontinfo overrides)
    "Sans": ("Comic Clank", {}),
    "Serif": ("Comic Clank Serif", {}),
    "Mono": ("Comic Clank Mono", {"postscriptIsFixedPitch": True}),
    # Placeholder: taller x-height is common dyslexia guidance; confirm against references.
    "Dyslexic": ("Comic Clank Dyslexic", {"xHeight": 540}),
}
MONO_ADVANCE = 600
SPACE_ADVANCE = 250


def make(style: str) -> Path:
    family, overrides = STYLES[style]
    path = SOURCES / f"ComicClank{style}-Regular.ufo"
    if path.exists():
        print(f"skip {path.name} (exists)")
        return path

    font = ufoLib2.Font()
    info = font.info
    for key, value in {**SHARED, **overrides}.items():
        setattr(info, key, value)
    info.familyName = family
    info.styleName = "Regular"
    info.versionMajor, info.versionMinor = 0, 1
    info.openTypeOS2WeightClass = 400

    advance = MONO_ADVANCE if style == "Mono" else None

    # .notdef: hollow box
    notdef = font.newGlyph(".notdef")
    notdef.width = advance or 500
    pen = notdef.getPen()
    for contour in (
        [(50, 0), (50, 700), (450, 700), (450, 0)],
        [(100, 50), (400, 50), (400, 650), (100, 650)],
    ):
        pen.moveTo(contour[0])
        for pt in contour[1:]:
            pen.lineTo(pt)
        pen.closePath()

    space = font.newGlyph("space")
    space.width = advance or SPACE_ADVANCE
    space.unicodes = [0x20]

    font.glyphOrder = [".notdef", "space"]
    SOURCES.mkdir(exist_ok=True)
    font.save(path)
    print(f"made {path.name}")
    return path


if __name__ == "__main__":
    for s in STYLES:
        make(s)
