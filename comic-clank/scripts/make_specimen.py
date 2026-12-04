"""Write specimen.html into a deployed font folder: every family and style in it, live.

  uv run python scripts/make_specimen.py ["~/Downloads/Comic Clank"]

The page loads the font files next to it (relative @font-face URLs), so it shows exactly
what is in the folder. Open it from that folder; it does not embed the fonts.
A family folder with a `Variable` subfolder (ComicClank[wght].ttf, ComicClank-Italic[wght].ttf)
also gets a row set in the variable font, with a weight slider (300-700).
"""
import html
import sys
from pathlib import Path
from urllib.parse import quote

WEIGHTS = {"Light": 300, "Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700}
ORDER = ["Comic Clank", "Comic Clank Serif", "Comic Clank Mono", "Comic Clank Serif Mono", "Comic Clank Dyslexic",
         "Comic Clank Dyslexic Mono", "Comic Clank Serif Dyslexic", "Comic Clank Serif Dyslexic Mono",
         "Comic Clank Slab", "Comic Clank Slab Serif"]
LINES = [
    ("Letters", "ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz"),
    ("Figures and punctuation", "0123456789 !\"#$%&'()*+,-./:;<=>?@[\\]^_{|}~"),
    ("Code ligatures", "!= == === >= <= -> => <- |> :: ... www /* */ <!-- -->"),
    ("Mirror letters", "bdpq nu mw Il1 0O ij"),
    ("Latin with accents", "Žluťoučký kůň? Grüße! ¿Qué, niño? łódź ßẞ Æ Œ Ø"),
    ("Cyrillic and Greek", "Широкая южная ёлка гу ту  Ψυχή Ωμέγα λόγος"),
    ("Stacked marks", "Z̴̧̛͉͎a̷̧͍l̴͕͝g̶̢͠o̵͉͝ ạ ẹ ọ ṛ ḍ ṭ"),
    ("Clank eyes", ":clanker_eyeluminatti: :clanker_eyeluminatti_dark:  "),
]
SAMPLE = "The quick brown fox jumps over the lazy dog. Was it a bad pub quiz? No: dab, bad, pad, qat."

CSS = """
:root{--bg:#fbf8f2;--ink:#1d1b18;--muted:#6d665c;--card:#fff;--line:#e2dacb;--accent:#b4541a}
@media (prefers-color-scheme:dark){:root{--bg:#16151a;--ink:#f1ede6;--muted:#a39d93;--card:#1f1e24;--line:#33313a;--accent:#f0a05c}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}
main{max-width:1280px;margin:0 auto;padding:16px 16px 48px}
h1{font-size:26px;margin:8px 0 2px} h2{font-size:20px;margin:0 0 2px} h3{font-size:12px;margin:18px 0 4px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;font-weight:600}
.lede,.note{color:var(--muted);max-width:80ch;margin:0 0 12px}
.bar{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 0;margin:0 0 16px;display:flex;gap:12px;flex-wrap:wrap;align-items:center}
.bar label{font-size:13px;color:var(--muted);display:flex;gap:8px;align-items:center}
.bar input[type=text]{flex:1 1 320px;min-width:0;font:inherit;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink)}
.bar input[type=range]{accent-color:var(--accent)}
nav{display:flex;gap:6px 14px;flex-wrap:wrap;margin:0 0 16px} nav a{color:var(--accent)}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:0 0 16px}
.style{display:grid;grid-template-columns:120px 1fr;gap:4px 12px;align-items:baseline;padding:6px 0;border-top:1px dashed var(--line)}
.style:first-of-type{border-top:0}
.style small,.row small{color:var(--muted);font:12px/1.4 system-ui,sans-serif}
.text{font-size:var(--size,30px);line-height:1.25;overflow-wrap:anywhere}
.row{padding:4px 0} .row .text{font-size:calc(var(--size,30px)*.8)}
.files{font:13px/1.6 ui-monospace,monospace;color:var(--muted);columns:2;column-gap:24px} @media (max-width:700px){.files{columns:1}.style{grid-template-columns:1fr}}
"""

JS = """
const t=document.getElementById('t'), s=document.getElementById('s'), out=document.getElementById('sv');
const apply=()=>{document.querySelectorAll('.sample').forEach(e=>e.textContent=t.value||t.placeholder);
  document.documentElement.style.setProperty('--size',s.value+'px');out.textContent=s.value+' px';};
t.addEventListener('input',apply);s.addEventListener('input',apply);apply();
document.querySelectorAll('input.wght').forEach(r=>{const set=()=>{r.closest('.var').querySelectorAll('.text').forEach(e=>e.style.fontWeight=r.value);
  r.nextElementSibling.textContent=r.value;};r.addEventListener('input',set);set();});
document.fonts.ready.then(()=>{const bad=[...document.querySelectorAll('[data-font]')].filter(e=>!document.fonts.check('20px "'+e.dataset.font+'"'));
  if(bad.length)document.getElementById('warn').textContent='Fonts did not load for '+bad.length+' rows. Open this file from inside the font folder.';});
"""


def styles(folder):
    """[(css weight, italic, label, file)] of one family folder, light to bold, upright first."""
    sub = next((d for d in ("WOFF2", "OTF", "TTF") if (folder / d).is_dir()), None)
    if not sub:
        return []
    out = []
    for f in sorted((folder / sub).iterdir()):
        style = f.stem.split("-")[-1]
        italic = style.endswith("Italic")
        weight = style[:-6] if italic else style
        weight = weight or "Regular"
        if weight in WEIGHTS:
            out.append((WEIGHTS[weight], italic, f"{weight}{' Italic' if italic else ''}".replace("Regular Italic", "Italic"), f))
    return sorted(out, key=lambda s: (s[1], s[0]))


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "~/Downloads/Comic Clank").expanduser()
    fams = sorted((d for d in root.iterdir() if d.is_dir() and styles(d)), key=lambda d: (ORDER.index(d.name) if d.name in ORDER else 99, d.name))
    faces, secs, total = [], [], 0
    for i, d in enumerate(fams):
        css_name = f"cc{i}"
        st = styles(d)
        total += len(st)
        for w, it, _, f in st:
            fmt = {"otf": "opentype", "ttf": "truetype", "woff2": "woff2"}[f.suffix[1:]]
            faces.append(f'@font-face{{font-family:"{css_name}";font-weight:{w};font-style:{"italic" if it else "normal"};'
                         f'src:url("{quote(str(f.relative_to(root)))}") format("{fmt}")}}')
        var = sorted((d / "Variable").glob("*[[]wght].*")) if (d / "Variable").is_dir() else []
        for f in var:
            faces.append(f'@font-face{{font-family:"{css_name}v";font-weight:300 700;font-style:{"italic" if "Italic" in f.name else "normal"};'
                         f'src:url("{quote(str(f.relative_to(root)))}") format("{"woff2" if f.suffix == ".woff2" else "truetype"}")}}')
        slider = var and (
            f'<h3>Variable font</h3><div class="var"><div class="bar" style="position:static;border:0;margin:0"><label>Weight '
            f'<input class="wght" type="range" min="300" max="700" value="400" aria-label="Weight of {html.escape(d.name)}"><span></span></label></div>'
            + "".join(f'<div class="style"><small>{html.escape(f.name)}</small><div class="text sample" data-font="{css_name}v" '
                      f'style="font-family:{css_name}v;font-style:{"italic" if "Italic" in f.name else "normal"}"></div></div>' for f in var)
            + "</div>") or ""
        rows = "".join(
            f'<div class="style"><small>{html.escape(label)} · {w}</small>'
            f'<div class="text sample" data-font="{css_name}" style="font-family:{css_name};font-weight:{w};font-style:{"italic" if it else "normal"}"></div></div>'
            for w, it, label, _ in st)
        extra = "".join(
            f'<div class="row"><small>{html.escape(name)}</small><div class="text" style="font-family:{css_name}">{html.escape(text)}</div></div>'
            for name, text in LINES)
        kinds = ", ".join(s.name for s in sorted(d.iterdir()) if s.is_dir())
        secs.append(f'<section id="f{i}"><h2>{html.escape(d.name)}</h2><p class="note">{len(st)} styles · formats in the folder: {kinds}</p>'
                    f'{slider}<h3>Every style</h3>{rows}<h3>Character sets, Regular</h3>{extra}</section>')
    other = []
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not styles(p)):
        files = "".join(f"<div>{html.escape(f.name)}</div>" for f in sorted(d.iterdir()))
        what = {"Console": "Linux console bitmap fonts (PSF2). A browser cannot show these: try one with setfont on a TTY.",
                "GRUB": "GRUB boot menu fonts (PF2). A browser cannot show these."}.get(d.name, "Not a font family.")
        other.append(f'<section><h2>{html.escape(d.name)}</h2><p class="note">{what}</p><div class="files">{files}</div></section>')
    nav = "".join(f'<a href="#f{i}">{html.escape(d.name)}</a>' for i, d in enumerate(fams))
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Comic Clank specimen</title>
<style>{CSS}{''.join(faces)}</style></head><body><main>
<h1>Comic Clank</h1>
<p class="lede">{len(fams)} families, {total} fonts, read live from this folder. Type your own text; drag to resize.</p>
<p class="lede" id="warn" role="status"></p>
<div class="bar"><input id="t" type="text" aria-label="Sample text" placeholder="{html.escape(SAMPLE, quote=True)}">
<label>Size <input id="s" type="range" min="12" max="96" value="30" aria-label="Font size"><span id="sv"></span></label></div>
<nav aria-label="Families">{nav}</nav>
{''.join(secs)}{''.join(other)}
</main><script>{JS}</script></body></html>"""
    out = root / "specimen.html"
    out.write_text(page)
    print(out, f"{len(page) // 1024} KB,", len(fams), "families,", total, "fonts")


if __name__ == "__main__":
    main()
