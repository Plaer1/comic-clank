"""Make Comic Neue Medium and SemiBold (+ italics) from the upstream Glyphs sources.

  uv run python scripts/make_neue_weights.py

Upstream ships Light/Regular/Bold only, but its sources interpolate. This builds a variable
font per slope with fontmake and instances it at wght 500 and 600 into
sources/derived/comic-neue/. Run it only when the upstream pin changes; the build reads the
committed files.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import OverlapMode, instantiateVariableFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline import config as C  # noqa: E402

WGHT = {"Medium": 500, "SemiBold": 600}


def main():
    C.NEUE_DERIVED.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for source, suffix in (("Roman", ""), ("Italics", "Italic")):
            vf = Path(tmp) / f"{source}.ttf"
            subprocess.check_call(["fontmake", "-g", str(C.NEUE_DIR / f"ComicNeue_{source}.glyphs"), "-o", "variable",
                                   "--output-path", str(vf), "--master-dir", f"{tmp}/m", "--instance-dir", f"{tmp}/i"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # the build is only right if it reproduces the release: check Regular's l stem
            for name, wght in {"Regular": 400, **WGHT}.items():
                font = instantiateVariableFont(TTFont(vf), {"wght": wght}, overlap=OverlapMode.REMOVE)
                if name == "Regular":
                    ref = TTFont(C.NEUE_DIR / f"ComicNeue-{suffix or 'Regular'}.otf")
                    assert abs(font["hmtx"]["l"][0] - ref["hmtx"]["l"][0]) <= 1, "instance does not match the release"
                    continue
                out = C.NEUE_DERIVED / f"ComicNeue-{name}{suffix}.ttf"
                font.save(out)
                print(out.relative_to(ROOT))


if __name__ == "__main__":
    main()
