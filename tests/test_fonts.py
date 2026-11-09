"""S10 checks on built fonts (build/fonts). Skips fonts that aren't built yet."""
import os
from pathlib import Path

import pytest
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = sorted((Path(os.environ.get("CC_BUILD_DIR", ROOT / "build")) / "fonts").glob("*/*.ttf"))
UP = ROOT / "sources" / "upstream"


@pytest.fixture(scope="session")
def required_cmap():
    fira = set(TTFont(UP / "fira-code" / "FiraCode-VF.ttf").getBestCmap())
    neue = set(TTFont(UP / "comic-neue" / "ComicNeue-Regular.otf").getBestCmap())
    return fira | neue


pytestmark = pytest.mark.skipif(not FONTS, reason="no built fonts; run make build")


@pytest.mark.parametrize("path", FONTS, ids=lambda p: p.stem)
def test_coverage(path, required_cmap):
    missing = required_cmap - set(TTFont(path).getBestCmap())
    assert not missing, f"{len(missing)} missing, e.g. {sorted(hex(u) for u in missing)[:10]}"


@pytest.mark.parametrize("path", [p for p in FONTS if "Mono" in p.stem], ids=lambda p: p.stem)
def test_mono_widths(path):
    f = TTFont(path)
    widths = {w for n, (w, _) in f["hmtx"].metrics.items() if w}
    assert widths == {600}, f"non-600 advances: {sorted(widths - {600})[:10]}"


@pytest.mark.parametrize("path", FONTS, ids=lambda p: p.stem)
def test_no_upstream_reserved_names(path):
    names = " ".join(str(r) for r in TTFont(path)["name"].names if r.nameID in (1, 4, 6, 16))
    for bad in ("OpenDyslexic", "Comic Sans", "Comic Neue", "Fira"):
        assert bad not in names
