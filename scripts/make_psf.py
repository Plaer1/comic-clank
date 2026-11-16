"""Export Comic Clank Mono as Linux console fonts (PSF2 bitmaps, the kind `setfont` loads).

  uv run --with freetype-py python scripts/make_psf.py        (after scripts/build.py)

Writes build/console/ComicClankMono-<Weight>-<W>x<H>.psfu.gz. The console takes at most
512 glyphs, 1-bit, no ligatures.

Legibility at these sizes comes from two things:
  - FreeType's autohinter in 1-bit mode: stems snap to whole pixels.
  - A counter check. Each glyph is drawn from the font's own weight first; if that bitmap
    has fewer open counters than the outline (@ # % m w clog), lighter weights are tried.
Letters fill a 600 x 1100 unit cell (taller than wide, so they use the cell); box drawing
and blocks fill Fira's 600 x 1200 cell, so lines join.
"""
import gzip
import struct
import sys
from pathlib import Path

import freetype
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "console"
SIZES = [(8, 16), (10, 20), (12, 24), (16, 32)]
FALLBACK = {"Regular": ["Regular", "Light"], "Bold": ["Bold", "Regular", "Light"]}
# Regular's stem is 1.3-1.5 px in cells up to 12 wide, so the hinter makes some letters 1 px
# and some 2. Light's stem is ~1 px there: every stroke lands on 1 px.
SMALL = {"Regular": ["Light"]}
LETTER = (1100, 230)  # cell height in font units, units below the baseline
BOX = (1200, 260)     # Fira's full block is -260..950
REF = 6               # reference render scale for counting counters
MAX = 512
MONO = freetype.FT_LOAD_RENDER | freetype.FT_LOAD_TARGET_MONO | freetype.FT_LOAD_FORCE_AUTOHINT
GREY = freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING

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


def render(face, ch, w, h, cell, flags, k=1):
    """Ink rows (lists of 0/1) of ch in a w*k x h*k cell."""
    units, below = cell
    face.set_char_size(int(w * k / 0.6 * 64), int(h * k * 1000 / units * 64), 72, 72)
    face.load_char(ch, flags)
    g, b = face.glyph, face.glyph.bitmap
    buf = b.buffer  # freetype-py copies the whole buffer on every access
    rows = [[0] * (w * k) for _ in range(h * k)]
    x0, y0 = g.bitmap_left, round((units - below) / units * h * k) - g.bitmap_top
    for r in range(b.rows):
        for c in range(b.width):
            v = buf[r * b.pitch + c] >= 128 if flags == GREY else buf[r * b.pitch + (c >> 3)] >> (7 - (c & 7)) & 1
            if v and 0 <= y0 + r < h * k and 0 <= x0 + c < w * k:
                rows[y0 + r][x0 + c] = 1
    return rows


def counters(rows, min_area=1):
    """Open and closed counters: background regions inside the ink's bounding box that touch
    at most one side of it (regions on two sides are the corners outside the letter)."""
    ys = [y for y, r in enumerate(rows) if any(r)]
    if not ys:
        return 0
    xs = [x for r in rows for x, v in enumerate(r) if v]
    x0, x1, y0, y1 = min(xs), max(xs), ys[0], ys[-1]
    seen, n = set(), 0
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if rows[y][x] or (x, y) in seen:
                continue
            seen.add((x, y))
            todo, area, sides = [(x, y)], 0, set()
            while todo:
                cx, cy = todo.pop()
                area += 1
                sides |= {s for s, hit in (("l", cx == x0), ("r", cx == x1), ("t", cy == y0), ("b", cy == y1)) if hit}
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if x0 <= nx <= x1 and y0 <= ny <= y1 and not rows[ny][nx] and (nx, ny) not in seen:
                        seen.add((nx, ny))
                        todo.append((nx, ny))
            n += len(sides) <= 1 and area >= min_area
    return n


def nested(rows):
    """White pixels inside two strokes in all four directions: the a of @, whose white opens to the
    outside (so counters() sees none) and clogs at heavy weights."""
    def strokes(seq):
        return sum(1 for i, v in enumerate(seq) if v and (i == 0 or not seq[i - 1]))
    cols = [list(c) for c in zip(*rows)]
    return sum(min(strokes(r[x - 1::-1] if x else []), strokes(r[x + 1:]),
                   strokes(cols[x][y - 1::-1] if y else []), strokes(cols[x][y + 1:])) >= 2
               for y, r in enumerate(rows) for x, v in enumerate(r) if not v)


def pack(rows):
    out = bytearray()
    for r in rows:
        r = r + [0] * (-len(r) % 8)
        out += bytes(sum(v << (7 - i) for i, v in enumerate(r[j:j + 8])) for j in range(0, len(r), 8))
    return bytes(out)


def export(weight, w, h):
    paths = [ROOT / "build" / "fonts" / "Mono" / f"ComicClankMono-{wt}.ttf" for wt in (SMALL.get(weight) if w <= 12 else None) or FALLBACK[weight]]
    faces = [freetype.Face(str(p)) for p in paths]
    chars = charset(TTFont(paths[0], lazy=True).getBestCmap())
    glyphs, lighter = [], 0
    for u in chars:
        ch = chr(u)
        if 0x2500 <= u <= 0x259F:
            glyphs.append(pack(render(faces[0], ch, w, h, BOX, MONO)))
            continue
        # a counter must be at least ~0.6 px of the final bitmap to count
        ref = render(faces[0], ch, w, h, LETTER, GREY, REF)
        want = counters(ref, 0.6 * REF * REF)
        alnum = ch.isalnum()
        inner = 0 if alnum else nested(ref) / REF ** 2  # in final pixels
        best = None
        # letters and digits never switch weight: one thin letter in a bold word reads worse than a tight counter
        for i, face in enumerate(faces[:1] if alnum else faces):
            rows = render(face, ch, w, h, LETTER, MONO)
            miss = max(0, want - counters(rows)) + (inner >= 1 and nested(rows) < 0.5 * inner)
            if best is None or miss < best[0]:
                best = (miss, rows, i)
            if not miss:
                break
        lighter += best[2] > 0
        glyphs.append(pack(best[1]))
    per = h * ((w + 7) // 8)
    assert all(len(g) == per for g in glyphs) and len(chars) <= MAX
    assert chars[65] == 65, "ASCII must sit at its own index"
    data = struct.pack("<4B7I", 0x72, 0xB5, 0x4A, 0x86, 0, 32, 1, len(glyphs), per, h, w)
    data += b"".join(glyphs) + b"".join(chr(u).encode() + b"\xff" for u in chars)
    out = OUT / f"ComicClankMono-{weight}-{w}x{h}.psfu.gz"
    out.write_bytes(gzip.compress(data, mtime=0))
    return out, len(glyphs), lighter


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for weight in FALLBACK:
        for w, h in SIZES:
            out, n, lighter = export(weight, w, h)
            print(out.relative_to(ROOT), n, "glyphs,", lighter, "drawn from a lighter weight")


def sheet(weight):
    """build/console/ComicClankMono-<Weight>-console-sheet.png: every glyph of the four sizes, pixel for pixel
    (drawn twice as large), 32 to a row, read back from the .psfu.gz files. Needs pillow."""
    from PIL import Image
    blocks = []
    for w, h in SIZES:
        data = gzip.open(OUT / f"ComicClankMono-{weight}-{w}x{h}.psfu.gz").read()
        _, _, head, _, n, size, gh, gw = struct.unpack("<8I", data[:32])
        assert (gw, gh) == (w, h) and size == h * ((w + 7) // 8)
        im = Image.new("1", (32 * (w + 1), -(-n // 32) * (h + 1)), 1)  # one pixel between cells: glyphs stay apart
        for i in range(n):
            g = Image.frombytes("1", (w, h), data[head + i * size:head + (i + 1) * size])
            im.paste(g.point(lambda v: 255 - v), ((i % 32) * (w + 1), (i // 32) * (h + 1)))
        blocks.append(im.resize((im.width * 2, im.height * 2)))
    out = Image.new("1", (max(b.width for b in blocks) + 40, sum(b.height + 40 for b in blocks)), 1)
    y = 20
    for b in blocks:
        out.paste(b, (20, y))
        y += b.height + 40
    out.save(OUT / f"ComicClankMono-{weight}-console-sheet.png")


if __name__ == "__main__":
    if "--sheet" in sys.argv:  # uv run --with freetype-py --with pillow python scripts/make_psf.py --sheet   (after a plain run)
        sys.exit([sheet(w) for w in ("Regular", "Bold")] and 0)
    sys.exit(main())
