# Comic Clank · 1.0.1

<img src="comic-clank/docs/img/hero.png" alt="An Open Clank window: the ten families in a sidebar, the name Comic Clank in color over the line “there is a war going on for your mind”, and a line of code with ligatures." width="100%">

Comic Clank is a comic-hand type family that takes itself just seriously enough: friendly letters for prose, a coding font with every Fira Code ligature, and a Dyslexic cut for readers who want the letters harder to mix up. Ten families, 100 fonts, 1840 characters in every font. Open source under the SIL Open Font License 1.1.

[Get the fonts](#get-the-fonts) · [See the families](#ten-families-one-hand) · [Code](#for-code) · [Reading](#for-reading) · [Languages](#languages-marks-and-the-eye) · [Build from source](#build-from-source)

## Ten families, one hand

![Families window: one sample line in each of the ten families, with the family name and its spacing.](comic-clank/docs/img/families.png)

| Family | For |
|---|---|
| **Comic Clank** | The primary Sans. Text, UI, anything. |
| **Comic Clank Serif** | The same hand with slab feet. |
| **Comic Clank Mono** | Code and terminals. Every glyph is one 600-unit cell; East Asian wide characters take two. No serifs: plain i j l r. |
| **Comic Clank Serif Mono** | Mono with slabs. |
| **Comic Clank Dyslexic** | Bottom-heavy strokes, mirror letters made unlike, looser spacing. |
| **Comic Clank Dyslexic Mono** | The Dyslexic cut on the 600 grid. |
| **Comic Clank Serif Dyslexic** | The Dyslexic cut with slabs. |
| **Comic Clank Serif Dyslexic Mono** | Serif Dyslexic on the 600 grid. |
| **Comic Clank Slab** | Heavy display. |
| **Comic Clank Slab Serif** | Heavy display with slabs. |

Every family comes in five weights, upright and italic: 100 fonts. Each family also comes as two variable fonts (upright and italic) with a weight axis from 300 to 700.

![Weights window: Light, Regular, Medium, SemiBold and Bold, upright and italic, over a slider from 300 to 700.](comic-clank/docs/img/weights.png)

## For code

All ten families carry the Fira Code glyph set and its ligatures. The Mono families keep them on the grid; the proportional ones get proportional versions.

![Editor window: code in Comic Clank Mono, with ligatures for arrows, comparisons, pipes and comments, and the two eyes.](comic-clank/docs/img/code.png)

- **Tables:** in the proportional families `tnum` gives the figures one width.
- **Stylistic sets:** ss01 to ss10 carry Fira Code's names, so applications can list them.
- **The eye:** type `:clanker_eyeluminatti:` or `:clanker_eyeluminatti_dark:` and the font draws it.

## For reading

**Comic Clank Dyslexic** is drawn so that letters which are mirror images of each other stop being mirror images: different lean, different length, a spur here, a tail there. Stems are heavier at the foot, the dots on `i` and `j` are wedges, and the zero is dotted.

![Reading window: b d p q, n u, m w, I l 1, 0 O and i j in Comic Clank, then in Comic Clank Dyslexic.](comic-clank/docs/img/dyslexic.png)

## Languages, marks and the eye

Latin with its accents, Cyrillic, Greek including polytonic, all 112 combining marks from U+0300 to U+036F with stacking, and two eyes at U+E100 and U+E101.

![Languages window: Latin, Cyrillic, Greek, stacked marks and symbols, characters drawn here, and the two eyes.](comic-clank/docs/img/world.png)

Every font has the same 1840 characters. 131 of them are drawn from each font's own strokes (120 are in no upstream font; 9 are only in OpenDyslexic, which the build uses as a shape guide; Ḿ ḿ are in Comic Neue's italics only): IPA letters and symbols, Georgian ა ლ with their capitals Ა Ლ, Armenian Ծ ծ, the white suits ♢ ♤ ♧, code page 437's ‼ ↨ ∟ ◘, the CJK ideographs 益 彡, and single characters and signs from kana, Hangul, Yi, Ethiopic, Canadian syllabics, Tibetan, Devanagari, Bengali, Gurmukhi, Tamil, Telugu, Kannada, Sinhala, Thai, Lao and Arabic. They are the characters of two test texts, their case partners and classic text faces such as `( ͡° ͜ʖ ͡°)`, `ʕ•ᴥ•ʔ`, `¯\_(ツ)_/¯`, `ಠ_ಠ` and `(╯°□°）╯︵ ┻━┻`, not those scripts in full.

## Get the fonts

1. The fonts are in [`comic-clank/fonts/`](comic-clank/fonts/), one folder per family, as hinted OTF and TTF, plus WOFF2 for the web. Use the OTF files unless something asks for TTF. `Variable/` holds the variable fonts (`[wght]` in the file name): one file for every weight between Light and Bold. They are not hinted; on low-resolution Windows screens the static files look crisper.
2. Install them.
   - **Linux**: copy the files to `~/.local/share/fonts/`, then run `fc-cache -f`.
   - **macOS**: open the files in Font Book, or copy them to `~/Library/Fonts/`.
   - **Windows**: select the files, right-click, Install.
3. On the web, use the WOFF2 of one weight:

```css
@font-face {
  font-family: "Comic Clank";
  src: url("ComicClank-Regular.woff2") format("woff2");
  font-weight: 400;
}
```

or the variable font, for any weight from 300 to 700:

```css
@font-face {
  font-family: "Comic Clank";
  src: url("ComicClank[wght].ttf") format("truetype");
  font-weight: 300 700;
}
```

## Build from source

The fonts are generated: a Python pipeline in [`comic-clank/pipeline/`](comic-clank/pipeline/) reshapes the pinned upstream fonts in [`comic-clank/sources/upstream/`](comic-clank/sources/upstream/). There are no hand-drawn masters to open.

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 to 3.13. uv installs everything else (fontmake, AFDKO, skia-pathops, ttfautohint). The commands below run in `comic-clank/`, and the paths in this section are relative to it.

```bash
cd comic-clank
uv run python scripts/build.py
```

That draws the 100 master glyph sets (`build/ufo/`), then writes the 100 static fonts as OTF, TTF and WOFF2 and the 20 variable fonts to `build/fonts/<family>/`. It takes about two hours with `-j 6` on an 8-core Apple M1. To build less:

```bash
uv run python scripts/build.py -f Mono --upright
```

| Option | Meaning |
|---|---|
| `-f` | Family: `Sans`, `Serif`, `Mono`, `SerifMono`, `Dyslexic`, `DyslexicMono`, `SerifDyslexic`, `SerifDyslexicMono`, `Slab`, `SlabSerif`. Repeatable. |
| `-w` | Masters to draw: `Light`, `Regular`, `Medium`, `SemiBold`, `Bold`. Repeatable. The fonts of a family need all five. |
| `--upright`, `--italic` | One slant only. |
| `-j N` | Jobs at once (default 6). |
| `--ufo-only` | Stop after the glyph sets (`build/ufo/`); no font files. |
| `--refont` | Compile the glyph sets already in `build/ufo/` again; skip the pipeline. |
| `--variable-only` | With `--refont`: the variable fonts only. |
| `--resume` | Keep glyph sets and fonts that are already there. |

Checks:

| Command | What it does |
|---|---|
| `uv run python scripts/inspect_glyphs.py check` | Audits every glyph of every style in `build/ufo/` against its other weights and against the upstream drawings. |
| `uv run python scripts/audit_fonts.py --topology` | Checks the compiled fonts. |
| `uv run pytest -q tests` | Runs the stage tests (slow: they build glyph sets) and the font gates in `tests/test_fonts.py`. |
| `make release-check` | Runs the font gates on every file, with the ttx round trip. |

The fontbakery gate never runs `fontdata_namecheck`, which sends the family name to a web service. Add fontbakery with `CC_RELEASE=1 uv run --with fontbakery pytest -q tests/test_fonts.py --basetemp=build/pytest-tmp` (the temporary files are large; keep them off a small `/tmp`).

The images on this page come from `scripts/make_branding.py` (needs Google Chrome or Chromium). Linux console and GRUB fonts come from `scripts/make_psf.py`.

## Credits and license

Comic Clank is built from [Comic Neue](https://github.com/crozynski/comicneue) (SIL OFL 1.1), [Fira Code](https://github.com/tonsky/FiraCode) (SIL OFL 1.1) and [OpenDyslexic](https://opendyslexic.org) (SIL OFL 1.1, Reserved Font Name "OpenDyslexic"; Comic Clank does not use that name). [Comic Mono](https://github.com/dtinth/comic-mono-font) and [Comic Shanns](https://github.com/shannpersand/comic-shanns) (MIT) were studied for their monospacing approach; no code or outlines are used. The eye, the colors and the window style of the pictures are those of [Open Clank](https://github.com/Plaer1/open-clank). Full credits are in [ACKNOWLEDGMENTS.md](comic-clank/ACKNOWLEDGMENTS.md); pinned upstream copies with their licence texts are in [comic-clank/sources/upstream/](comic-clank/sources/upstream/) and [comic-clank/licenses/](comic-clank/licenses/).

Comic Clank is under the [SIL Open Font License 1.1](OFL.txt), with copies in each family folder under [comic-clank/fonts/](comic-clank/fonts/). The font files carry the notice in their name tables. Upstream licence texts: [comic-clank/licenses/](comic-clank/licenses/).
