<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/hero-dark.png">
    <img src="docs/img/hero.png" alt="Comic Clank, with the Clank eye in a gold burst. 10 families, 100 fonts, code ligatures, 4+ formats." width="100%">
  </picture>
</p>

# Comic Clank

A comic-hand type family that takes itself just seriously enough: friendly letters for prose, a real coding font with every Fira Code ligature, and a Dyslexic cut for readers who want the letters harder to mix up.

Open source under the SIL Open Font License 1.1. Version 1.0.

## The families

<p align="center"><img src="docs/img/families.png" alt="One sample line in each of the ten families: Comic Clank, Serif, Mono, Serif Mono, Dyslexic, Dyslexic Mono, Serif Dyslexic, Serif Dyslexic Mono, Slab and Slab Serif." width="100%"></p>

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

<p align="center"><img src="docs/img/weights.png" alt="Light, Regular, Medium, SemiBold and Bold, upright and italic, with their weight values 300 to 700." width="100%"></p>

## For code

All ten families carry the Fira Code glyph set and its ligatures; the Mono families keep them on the grid, the proportional ones get proportional versions. In the proportional families `tnum` gives the figures one width for tables. The stylistic sets ss01 to ss10 carry Fira Code's names, so applications can list them.

<p align="center"><img src="docs/img/code.png" alt="Code set in Comic Clank Mono showing ligatures for arrows, comparisons and comments." width="100%"></p>

## For reading

Comic Clank Dyslexic is drawn so that letters which are mirror images of each other stop being mirror images: different lean, different length, a spur here, a tail there. Stems are heavier at the foot, the dots on `i` and `j` are wedges, and the zero is dotted.

<p align="center"><img src="docs/img/dyslexic.png" alt="The letters b d p q, n u, m w, I l 1, 0 O and i j in Comic Clank and in Comic Clank Dyslexic." width="100%"></p>

## Languages, marks and the eye

Latin with its accents, Cyrillic, Greek including polytonic, all 112 combining marks from U+0300 to U+036F with stacking, and two eyes at U+E100 and U+E101. Type `:clanker_eyeluminatti:` or `:clanker_eyeluminatti_dark:` and the font draws the eye.

Every font has the same 1799 characters. 90 of them are drawn from each font's own strokes (88 are in no upstream font, Ḿ ḿ are in Comic Neue's italics only): IPA letters and symbols, Georgian ა ლ with their capitals Ა Ლ, Armenian Ծ ծ, and single characters and signs from kana, Hangul, Yi, Ethiopic, Canadian syllabics, Tibetan, Devanagari, Bengali, Gurmukhi, Tamil, Telugu, Kannada, Lao and Arabic. They are the characters of one test text and their case partners, not those scripts in full.

<p align="center"><img src="docs/img/world.png" alt="Sample lines in Latin, Cyrillic and Greek, stacked combining marks, fractions and symbols, and the two eye glyphs." width="100%"></p>

## Install

The fonts are in [`fonts/`](fonts/), one folder per family, as hinted OTF and TTF, plus WOFF2 for the web. Use the OTF files unless something asks for TTF. `Variable/` holds the variable fonts (`[wght]` in the file name): one file for every weight between Light and Bold. They are not hinted; on low-resolution Windows screens the static files look crisper.

- **Linux**: copy the files to `~/.local/share/fonts/`, then run `fc-cache -f`.
- **macOS**: open the files in Font Book, or copy them to `~/Library/Fonts/`.
- **Windows**: select the files, right-click, Install.

Web:

```css
@font-face {
  font-family: "Comic Clank";
  src: url("ComicClank-Regular.woff2") format("woff2");
  font-weight: 400;
}
```

Variable, any weight from 300 to 700:

```css
@font-face {
  font-family: "Comic Clank";
  src: url("ComicClank[wght].ttf") format("truetype");
  font-weight: 300 700;
}
```

## Build from source

The fonts are generated: a Python pipeline in [`pipeline/`](pipeline/) reshapes the pinned upstream fonts in [`sources/upstream/`](sources/upstream/). There are no hand-drawn masters to open.

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 to 3.13. uv installs everything else (fontmake, AFDKO, skia-pathops, ttfautohint).

```bash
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

```bash
uv run python scripts/inspect_glyphs.py check
```

audits every glyph of every style in `build/ufo/` against its other weights and against the upstream drawings.

```bash
uv run python scripts/audit_fonts.py --topology
```

checks the compiled fonts.

```bash
uv run pytest -q tests
```

runs the stage tests (slow: they build glyph sets) and the font gates in `tests/test_fonts.py`.

```bash
make release-check
```

runs the font gates on every file, with the ttx round trip. The fontbakery gate never runs `fontdata_namecheck`, which sends the family name to a web service. Add fontbakery with `CC_RELEASE=1 uv run --with fontbakery pytest -q tests/test_fonts.py --basetemp=build/pytest-tmp` (the temporary files are large; keep them off a small `/tmp`).

The images on this page come from `scripts/make_branding.py` (needs ImageMagick or Google Chrome). Linux console and GRUB fonts come from `scripts/make_psf.py`.

## Credits

Comic Clank is built from [Comic Neue](https://github.com/crozynski/comicneue) (SIL OFL 1.1), [Fira Code](https://github.com/tonsky/FiraCode) (SIL OFL 1.1) and [OpenDyslexic](https://opendyslexic.org) (SIL OFL 1.1, Reserved Font Name "OpenDyslexic"; Comic Clank does not use that name). [Comic Mono](https://github.com/dtinth/comic-mono-font) and [Comic Shanns](https://github.com/shannpersand/comic-shanns) (MIT) were studied for their monospacing approach; no code or outlines are used. Full credits are in [ACKNOWLEDGMENTS.md](ACKNOWLEDGMENTS.md); pinned upstream copies with their licence texts are in [sources/upstream/](sources/upstream/) and [licenses/](licenses/).

## License

SIL Open Font License 1.1. The full licence is in [OFL.txt](OFL.txt), with copies in each family folder under [fonts/](fonts/). The font files carry the notice in their name tables. Upstream licence texts: [licenses/](licenses/).

<p align="center"><img src="docs/img/social-pop.png" alt="Comic Clank!" width="70%"></p>
