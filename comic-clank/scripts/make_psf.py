"""Export Comic Clank Mono as Linux console fonts (PSF2 bitmaps, the kind `setfont` loads), and
Comic Clank Serif Mono as GRUB fonts (PF2, the kind a GRUB theme loads).

  uv run --with freetype-py python scripts/make_psf.py        (after scripts/build.py)

Writes build/console/ComicClankMono-<Weight>-<W>x<H>.psfu.gz and build/grub/ComicClankSerifMono-Regular-<px>.pf2.
The console takes at most 512 glyphs, 1-bit, no ligatures. GRUB takes every glyph, also 1-bit;
there East Asian wide characters take two cells, as the font sets them.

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
GRUB_OUT = ROOT / "build" / "grub"
# GRUB fonts by size in px: the weight drawn, then lighter fallbacks for clogged symbols. Strokes must land on whole
# pixels: Light's stem (75 units) is 1.05-1.2 px at 14-16 px; Regular's (98) is 1.96-3.1 px at 20-32 px.
GRUB = {14: ["Light"], 16: ["Light"], 20: ["Regular", "Light"], 24: ["Regular", "Light"], 32: ["Regular", "Light"]}
TALL = (1715, 462)  # Serif Mono's win ascent + descent: accents on capitals stay whole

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


def render(face, ch, w, h, cell, flags, k=1, cells=1):
    """Ink rows (lists of 0/1) of ch in a w*k x h*k cell; cells=2 is two cells side by side (East Asian wide)."""
    units, below = cell
    face.set_char_size(int(w * k / 0.6 * 64), int(h * k * 1000 / units * 64), 72, 72)
    face.load_char(ch, flags)
    g, b = face.glyph, face.glyph.bitmap
    buf = b.buffer  # freetype-py copies the whole buffer on every access
    rows = [[0] * (w * k * cells) for _ in range(h * k)]
    x0, y0 = g.bitmap_left, round((units - below) / units * h * k) - g.bitmap_top
    for r in range(b.rows):
        for c in range(b.width):
            v = buf[r * b.pitch + c] >= 128 if flags == GREY else buf[r * b.pitch + (c >> 3)] >> (7 - (c & 7)) & 1
            if v and 0 <= y0 + r < h * k and 0 <= x0 + c < w * k * cells:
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
    def starts(seq):  # strokes (runs of ink) starting before each index, and in all
        before, n = [], 0
        for i, v in enumerate(seq):
            before.append(n)
            n += bool(v and (i == 0 or not seq[i - 1]))
        return before, n
    across, down = [starts(r) for r in rows], [starts(c) for c in zip(*rows)]
    # at a white pixel, the strokes after it are the total minus those before it
    return sum(min(across[y][0][x], across[y][1] - across[y][0][x], down[x][0][y], down[x][1] - down[x][0][y]) >= 2
               for y, r in enumerate(rows) for x, v in enumerate(r) if not v)


def draw(faces, ch, w, h, cell, k=REF, cells=1):
    """1-bit rows of ch from faces[0]; a symbol whose counters clog there comes from the first lighter face that keeps them."""
    # letters and digits never switch weight: one thin letter in a bold word reads worse than a tight counter
    if ch.isalnum():
        return render(faces[0], ch, w, h, cell, MONO, cells=cells), 0
    # a counter must be at least ~0.6 px of the final bitmap to count
    ref = render(faces[0], ch, w, h, cell, GREY, k, cells)
    want = counters(ref, 0.6 * k * k)
    inner = nested(ref) / k ** 2  # in final pixels
    best = None
    for i, face in enumerate(faces):
        rows = render(face, ch, w, h, cell, MONO, cells=cells)
        miss = max(0, want - counters(rows)) + (inner >= 1 and nested(rows) < 0.5 * inner)
        if best is None or miss < best[0]:
            best = (miss, rows, i)
        if not miss:
            break
    return best[1], best[2]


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
        rows, i = draw(faces, ch, w, h, LETTER)
        lighter += i > 0
        glyphs.append(pack(rows))
    per = h * ((w + 7) // 8)
    assert all(len(g) == per for g in glyphs) and len(chars) <= MAX
    assert chars[65] == 65, "ASCII must sit at its own index"
    data = struct.pack("<4B7I", 0x72, 0xB5, 0x4A, 0x86, 0, 32, 1, len(glyphs), per, h, w)
    data += b"".join(glyphs) + b"".join(chr(u).encode() + b"\xff" for u in chars)
    out = OUT / f"ComicClankMono-{weight}-{w}x{h}.psfu.gz"
    out.write_bytes(gzip.compress(data, mtime=0))
    return out, len(glyphs), lighter


def pf2(size):
    """GRUB font of Serif Mono, size px to the em, named "Comic Clank Serif Mono Regular <size>" as grub-mkfont names it."""
    paths = [ROOT / "build" / "fonts" / "SerifMono" / f"ComicClankSerifMono-{wt}.ttf" for wt in GRUB[size]]
    faces = [freetype.Face(str(p)) for p in paths]
    units, below = TALL
    w, h = round(0.6 * size), round(units * size / 1000)
    base = round((units - below) / units * h)  # the first row below the baseline, as render() places it
    data, index, asce, desc, maxw, maxh, lighter = bytearray(), [], 0, 0, 0, 0, 0
    font = TTFont(paths[0], lazy=True)
    cmap = font.getBestCmap()
    for u in sorted(cmap):
        cells = 2 if font["hmtx"][cmap[u]][0] == 1200 else 1  # East Asian wide: two cells, as the font sets them
        rows, i = draw(faces, chr(u), w, h, TALL, max(2, round(REF * 20 / h)), cells)  # reference about as tall as the console's
        lighter += i > 0
        ink = [y for y, r in enumerate(rows) if any(r)]
        xs = [x for r in rows for x, v in enumerate(r) if v]
        x0, x1, y0, y1 = (min(xs), max(xs), ink[0], ink[-1]) if ink else (0, -1, base, base - 1)  # a space has no bitmap
        asce, desc = max(asce, base - y0), max(desc, y1 + 1 - base)
        maxw, maxh = max(maxw, x1 - x0 + 1), max(maxh, y1 - y0 + 1)
        index.append((u, len(data)))
        # width, height, x offset, bitmap bottom above the baseline, advance; bits packed across rows
        data += struct.pack(">HHhhh", x1 - x0 + 1, y1 - y0 + 1, x0, base - y1 - 1, w * cells)
        data += pack([[v for r in rows[y0:y1 + 1] for v in r[x0:x1 + 1]]])

    def section(tag, body):
        return tag + struct.pack(">I", len(body)) + body
    head = section(b"FILE", b"PFF2") + section(b"NAME", b"Comic Clank Serif Mono Regular %d\0" % size)
    head += section(b"FAMI", b"Comic Clank Serif Mono\0") + section(b"WEIG", b"normal\0") + section(b"SLAN", b"normal\0")
    for tag, v in ((b"PTSZ", size), (b"MAXW", maxw), (b"MAXH", maxh), (b"ASCE", asce), (b"DESC", desc)):
        head += section(tag, struct.pack(">H", v))
    start = len(head) + 8 + 9 * len(index) + 8  # glyphs follow the CHIX section and the DATA tag
    chix = b"".join(struct.pack(">IBI", u, 0, start + off) for u, off in index)
    out = GRUB_OUT / f"ComicClankSerifMono-Regular-{size}.pf2"
    out.write_bytes(head + section(b"CHIX", chix) + b"DATA\xff\xff\xff\xff" + data)
    return out, len(index), lighter


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for weight in FALLBACK:
        for w, h in SIZES:
            out, n, lighter = export(weight, w, h)
            print(out.relative_to(ROOT), n, "glyphs,", lighter, "drawn from a lighter weight")
    GRUB_OUT.mkdir(parents=True, exist_ok=True)
    for size in GRUB:
        out, n, lighter = pf2(size)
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
