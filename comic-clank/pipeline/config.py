"""Family matrix and design knobs. One place for every number the stages share."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = ROOT / "sources" / "upstream"
NEUE_DIR = UPSTREAM / "comic-neue"
NEUE_DERIVED = ROOT / "sources" / "derived" / "comic-neue"  # Medium/SemiBold: scripts/make_neue_weights.py
FIRA_VF = UPSTREAM / "fira-code" / "FiraCode-VF.ttf"
OD_DIR = UPSTREAM / "opendyslexic"
OVERRIDES = ROOT / "sources" / "overrides"  # hand-fixed glyphs, per family/style (optional)

# Font version follows pyproject: 0.2.0 -> (0, 200), written "Version 0.200" (minor has three digits).
_v = [int(x) for x in tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"].split(".")]
VERSION = (_v[0], _v[1] * 100 + _v[2])
UPM = 1000

# Vertical metrics. Neue cap/x-height; line metrics follow Fira (scaled) so box drawing tiles.
CAP = 670
XH = 487
ASCENT = 950
DESCENT = -260
FIRA_SCALE = 0.5  # Fira UPM 2000 -> 1000

ITALIC_ANGLE = -12.0  # Neue's italic angle; Fira-derived glyphs are slanted to match
MONO_ADV = 600

# Measured Neue `l` stems per weight (S1 audit). Medium and SemiBold are instances of Neue's
# own masters at wght 500 and 600 (scripts/make_neue_weights.py).
NEUE_STEM = {"Light": 43, "Regular": 63, "Medium": 74, "SemiBold": 85, "Bold": 96}
# Neue master whose kerning a weight uses (Neue has three).
NEUE_MASTER = {"Light": "Light", "Regular": "Regular", "Medium": "Regular", "SemiBold": "Bold", "Bold": "Bold"}

# Owner-approved look (mockup): Sans Regular = Neue + 3.5/side + 25% dyslexic dynamics.
# Other weights keep the same ratio to their Neue stem.
SANS_EMBOLDEN = {w: 3.5 * NEUE_STEM[w] / NEUE_STEM["Regular"] for w in NEUE_STEM}
SANS_DYNAMICS = 0.25

# Dyslexic: base embolden 8.5 at Regular, full dynamics.
DYS_EMBOLDEN = {w: 8.5 * NEUE_STEM[w] / NEUE_STEM["Regular"] for w in NEUE_STEM}
DYS_DYNAMICS = 1.0
DYS_XH = 545  # x-height of the retired s=1 core (sans.latin_core / comicify at s >= 1; the eye script reads it)

# Comic Clank Dyslexic (owner-approved 2026-11-13; drawn by pipeline/dyslexic.py from the flat bases).
DYS_SIZE = 1.05   # the design is drawn at x-height DYS_HEIGHT / DYS_SIZE, then scaled
DYS_HEIGHT = 530  # x-height of the finished letters: the same as Sans, so the families mix
# Stroke wedge per weight, before DYS_SIZE: (stem at the x-height, stem at the baseline). The top
# stems are the Sans stems / DYS_SIZE, so a Dyslexic weight matches its Sans weight at the top.
DYS_STEMS = {"Light": (50.0, 92.5), "Regular": (73.0, 135.0), "Medium": (86.0, 159.0),
             "SemiBold": (99.0, 180.0), "Bold": (112.0, 196.0)}
# Flat base each weight is grown from (lighter, so the wedge has room to grow into).
DYS_SRC = {"Light": "Light", "Regular": "Light", "Medium": "Regular", "SemiBold": "Medium", "Bold": "SemiBold"}
DYS_TRACK = 46.8  # extra sidebearing per side, before DYS_SIZE
DYS_WORD = 280.0  # extra word space, before DYS_SIZE

WEIGHTS = {
    # name: (OS/2 usWeightClass)
    "Light": 300,
    "Regular": 400,
    "Medium": 500,
    "SemiBold": 600,
    "Bold": 700,
}
STYLES = [(w, it) for w in WEIGHTS for it in (False, True)]


def stem(weight: str, dyslexic: bool = False, flat: bool = False) -> float:
    """Mid-height stem of `l`, as sans.latin_core draws it (Regular: base 77, Dyslexic 88).
    flat=True: the dynamics-off core the Slab families start from (Bold 106.7)."""
    if flat:
        return NEUE_STEM[weight] + 2 * SANS_EMBOLDEN[weight]
    if dyslexic:  # mid x-height stem of the wedge (Regular 104)
        top, foot = DYS_STEMS[weight]
        return (top + (foot - top) * 0.5 ** 1.25) * DYS_SIZE
    return NEUE_STEM[weight] * (1 + 2 * BASE["emb"] / NEUE_STEM["Regular"])


def xh(dyslexic: bool = False) -> float:
    """Lowercase x-height of the finished letters."""
    return DYS_HEIGHT if dyslexic else BASE["xh"]


FAMILIES = {
    # key: family name and switches. Owner-final names; don't change.
    "Sans": dict(name="Comic Clank", mono=False, serif=False, dyslexic=False),
    "Serif": dict(name="Comic Clank Serif", mono=False, serif=True, dyslexic=False),
    "Mono": dict(name="Comic Clank Mono", mono=True, serif=False, dyslexic=False),
    "SerifMono": dict(name="Comic Clank Serif Mono", mono=True, serif=True, dyslexic=False),
    "Dyslexic": dict(name="Comic Clank Dyslexic", mono=False, serif=False, dyslexic=True),
    "DyslexicMono": dict(name="Comic Clank Dyslexic Mono", mono=True, serif=False, dyslexic=True),
    "SerifDyslexic": dict(name="Comic Clank Serif Dyslexic", mono=False, serif=True, dyslexic=True),
    "SerifDyslexicMono": dict(name="Comic Clank Serif Dyslexic Mono", mono=True, serif=True, dyslexic=True),
    "Slab": dict(name="Comic Clank Slab", mono=False, serif=False, dyslexic=False, slab=True),
    "SlabSerif": dict(name="Comic Clank Slab Serif", mono=False, serif=True, dyslexic=False, slab=True),
}

# Owner-approved Slab look (sleek demo S4): Bold core at dynamics 0, x-height 530,
# width 102%, embolden to stem, tighten per side. Weight stems are a parent default.
SLAB = dict(xh=530, width=1.02, tighten=12, stem={"Light": 125, "Regular": 150, "Medium": 160, "SemiBold": 170, "Bold": 180})


# Dyslexic (owner, 2026-11-10): keep the heavy bottoms and give the top half the same
# level of dynamics. top_flare at 1.7 grows ~54 units per stroke top, like the bands' 56.
DYS_BAND = 0.8  # bottom-band strength at s=1 (1.0 read as bone-shaped strokes at Bold)
DYS_TOP = 1.3   # top-flare strength at s=1 (same top-to-bottom balance as 1.7 at band 1.0)


# THE BASE LOOK (owner, 2026-11-10: "the PERFECT base font"): the homework sheet's
# "DE Marker without the dyslexic extras". Values are for Regular; scale emb and cone by
# NEUE_STEM[weight] / NEUE_STEM["Regular"] for Light and Bold. Every non-Dyslexic,
# non-Slab family starts from this. It replaces SANS_EMBOLDEN + the bulb bands there.
BASE = dict(
    xh=530,        # lowercase x-height
    emb=7.0,       # embolden per side (Regular stem 63 -> 77)
    track=7.5,     # extra sidebearing per side
    cone=16.0,     # dynamics.cone: sideways growth per side at the baseline
    cone_top=0.6,  # cone starts at this share of the x-height
    top=0.7,       # dynamics.top_flare strength (lean-in tops)
)


def band_s(s: float) -> float:
    """Dynamics strength to use for the bottom bands."""
    return DYS_BAND if s >= 1 else s


def top_s(s: float) -> float:
    """Dynamics strength to use for dynamics.top_flare."""
    return DYS_TOP if s >= 1 else BASE["top"]


# Clank eye glyphs (the Open Clank mark): baked outlines in sources/clank-eye/eye.json.
EYE = {"clank.eye": 0xE100, "clank.eye.solid": 0xE101}


def style_name(weight: str, italic: bool) -> str:
    if italic:
        return "Italic" if weight == "Regular" else f"{weight} Italic"
    return weight


def file_stem(family: str, weight: str, italic: bool) -> str:
    fam = FAMILIES[family]["name"].replace(" ", "")
    return f"{fam}-{style_name(weight, italic).replace(' ', '')}"


def var_stem(family: str, italic: bool) -> str:
    """File name of a variable font: ComicClankMono[wght], ComicClankMono-Italic[wght]."""
    return FAMILIES[family]["name"].replace(" ", "") + ("-Italic" if italic else "") + "[wght]"
