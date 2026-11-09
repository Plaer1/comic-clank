"""Proof pages: SVG glyph grids for comparing GlyphSets side by side.

  from pipeline.proof import write_proof
  write_proof("s2/regular.html", "S2 Regular", [("CC", cc_gs, names), ("Neue", neue_gs, names)])

Pages go to .clanker/artifacts/proofs/ (private: proofs may show reference fonts).
"""
import html
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen

from . import config as C
from .geom import is_empty

PROOFS = C.ROOT / ".clanker" / "artifacts" / "proofs"
TOP, BOTTOM = 1000, 300


def _d(path):
    pen = SVGPathPen(None)
    path.draw(pen)
    return pen.getCommands()


def glyph_svg(g):
    adv = max(g.adv, 1)
    body = "" if is_empty(g.path) else f'<path transform="scale(1,-1)" d="{_d(g.path)}"/>'
    return f'<svg class="g" viewBox="0 {-TOP} {adv:.0f} {TOP + BOTTOM}" style="aspect-ratio:{adv:.0f}/{TOP + BOTTOM}">{body}</svg>'


def line_svg(gs, names):
    parts, x = [], 0
    for n in names:
        g = gs.get(n)
        if g is None:
            continue
        if not is_empty(g.path):
            parts.append(f'<path transform="translate({x:.0f},0) scale(1,-1)" d="{_d(g.path)}"/>')
        x += g.adv
    return f'<svg class="line" viewBox="0 {-TOP} {max(x, 1):.0f} {TOP + BOTTOM}">{"".join(parts)}</svg>'


def names_for_text(gs, text):
    cmap = gs.by_unicode()
    return [cmap[ord(c)] for c in text if ord(c) in cmap]


def write_proof(rel_path, title, rows, sample=None):
    """rows: [(label, GlyphSet, [glyph names])]. sample: optional text set per row."""
    out = PROOFS / rel_path
    out.parent.mkdir(parents=True, exist_ok=True)
    secs = []
    for label, gs, names in rows:
        cells = "".join(
            f'<figure>{glyph_svg(gs[n])}<figcaption>{html.escape(n)}</figcaption></figure>'
            for n in names if n in gs)
        line = line_svg(gs, names_for_text(gs, sample)) if sample else ""
        secs.append(f'<section><h2>{html.escape(label)}</h2>{line}<div class="grid">{cells}</div></section>')
    out.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>
:root{{--bg:#fbf8f2;--ink:#1d1b18;--muted:#6d665c;--card:#fff;--line:#e6dfd3}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16151a;--ink:#f1ede6;--muted:#a39d93;--card:#1f1e24;--line:#2f2d35}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.4 system-ui,sans-serif}}
main{{max-width:1200px;margin:0 auto;padding:16px}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin:0 0 14px}}
h1{{font-size:20px}} h2{{font-size:14px;margin:0 0 8px;color:var(--muted)}}
svg{{fill:var(--ink);display:block}} .line{{height:56px;width:auto;max-width:100%;margin:0 0 10px}}
.grid{{display:flex;flex-wrap:wrap;gap:3px}} figure{{margin:0;padding:2px 3px;border-radius:5px;background:color-mix(in srgb,var(--line) 35%,transparent)}}
.g{{height:44px;width:auto}} figcaption{{font:9px/1 ui-monospace,monospace;color:var(--muted);text-align:center;max-width:60px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
</style></head><body><main><h1>{html.escape(title)}</h1>{''.join(secs)}</main></body></html>""")
    return out
