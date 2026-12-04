"""Proof sheet of the variable fonts: one line per weight, 300 to 700 in steps of 50, upright then italic.

  uv run --with pillow python scripts/proof_variable.py OUT_DIR [family key ...]

Reads build/fonts/<family key>/*[wght].ttf; writes OUT_DIR/<family key>-variable.png. The in-between weights
(350, 450, 550, 650) are where interpolation faults show: kinks, flips, outlines crossing themselves.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
TEXT = "Hamburgefonstiv ĳ fix ⊀ ℗ ཤ ꉺ இ ᕗ ㅍ 0123 @&"
SIZE, STEPS = 56, range(300, 701, 50)


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    fams = sys.argv[2:] or sorted(p.name for p in (ROOT / "build" / "fonts").iterdir() if p.is_dir())
    label = ImageFont.load_default(size=14)
    for fam in fams:
        files = sorted((ROOT / "build" / "fonts" / fam).glob("*[[]wght[]].ttf"), key=lambda p: "Italic" in p.name)
        rows = []
        for f in files:
            for w in STEPS:
                font = ImageFont.truetype(str(f), SIZE)
                font.set_variation_by_axes([w])
                rows.append((f"{f.stem}  wght {w}", font))
        im = Image.new("L", (2200, 20 + len(rows) * (SIZE + 26)), 255)
        d = ImageDraw.Draw(im)
        y = 10
        for title, font in rows:
            d.text((10, y), title, fill=120, font=label)
            d.text((300, y + SIZE * 0.85), TEXT, fill=0, font=font, anchor="ls")
            y += SIZE + 26
        im.save(out / f"{fam}-variable.png")
        print(out / f"{fam}-variable.png", len(rows), "lines")


if __name__ == "__main__":
    main()
