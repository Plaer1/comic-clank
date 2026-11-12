"""Export Comic Clank Mono as Linux console fonts (PSF2 bitmaps, the kind `setfont` loads).

  uv run --with pillow python scripts/make_psf.py        (after scripts/build.py)

Writes build/console/ComicClankMono-<Weight>-<W>x<H>.psfu.gz. The cell is 600 x 1200 font
units (Fira's box-drawing cell), so widths are half the height and box lines join.
The console takes at most 512 glyphs, 1-bit, no ligatures.
"""
import gzip
import struct
import sys
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "console"
SIZES = [(8, 16), (10, 20), (12, 24), (16, 32)]
WEIGHTS = ["Regular", "Bold"]
CELL_TOP = 940   # font units above the baseline; cell is 1200 tall (Fira's full block is -260..950)
SS = 4           # supersample, then threshold: steadier stems than FreeType's 1-bit mode
MAX = 512

# Most useful first; cut at 512. ASCII keeps its code as glyph index (some tools assume it).
RANGES = [(0x20, 0x7E), (0xA0, 0xFF), (0x2500, 0x257F), (0x2580, 0x259F),
          (0x410, 0x44F), (0x401, 0x401), (0x451, 0x451), (0x391, 0x3A9), (0x3B1, 0x3C9),
          (0x2010, 0x2026), (0x2190, 0x2199), (0x20AC, 0x20AC), (0xE100, 0xE101), (0xFFFD, 0xFFFD),
          (0x2260, 0x2265), (0x100, 0x17F)]


def charset(cmap):
    chars = [u for a, b in RANGES for u in range(a, b + 1) if u in cmap][:MAX]
    ascii_ = [u for u in chars if u < 0x7F]
    rest = [u for u in chars if u >= 0x7F]
    # glyphs 0-31: the first 32 non-ASCII chars; then ASCII at 32-126; then the rest
    return rest[:32] + ascii_ + rest[32:]


def bitmap(font, ch, w, h, base):
    im = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(im).text((0, base * SS), ch, font=font, fill=255, anchor="ls")
    im = im.resize((w, h), Image.BOX).point(lambda v: 255 * (v >= 112))
    return im.convert("1").tobytes()  # rows padded to bytes, MSB first: PSF2's layout


def export(weight, w, h):
    path = ROOT / "build" / "fonts" / "Mono" / f"ComicClankMono-{weight}.otf"
    chars = charset(TTFont(path, lazy=True).getBestCmap())
    em = h / 1.2  # px per 1000 units
    font = ImageFont.truetype(str(path), em * SS, layout_engine=ImageFont.Layout.BASIC)
    glyphs = [bitmap(font, chr(u), w, h, CELL_TOP / 1000 * em) for u in chars]
    per = h * ((w + 7) // 8)
    assert all(len(g) == per for g in glyphs) and len(chars) <= MAX
    assert chars[65] == 65, "ASCII must sit at its own index"
    data = struct.pack("<4B7I", 0x72, 0xB5, 0x4A, 0x86, 0, 32, 1, len(glyphs), per, h, w)
    data += b"".join(glyphs) + b"".join(chr(u).encode() + b"\xff" for u in chars)
    out = OUT / f"ComicClankMono-{weight}-{w}x{h}.psfu.gz"
    out.write_bytes(gzip.compress(data, mtime=0))
    return out, len(glyphs)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for weight in WEIGHTS:
        for w, h in SIZES:
            out, n = export(weight, w, h)
            print(out.relative_to(ROOT), n, "glyphs")


if __name__ == "__main__":
    sys.exit(main())
