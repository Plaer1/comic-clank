"""S12 slab: Comic Clank Slab and Slab Serif. OWNER: S12 worker.

Contract:
  slabify(gs, family, weight, italic) -> GlyphSet   (new set; input untouched)
    gs = the flat (dynamics s=0) Bold merged base, before spacing. Returns the finished
    glyph set for the family (proportional spacing, slabs for SlabSerif, heavy transform
    per config.SLAB), ready for features_for. Look = canon "Slab families" (demo_sleek S4).

Stage order (as the approved demo): proportionalize (Bold metrics) -> serifize at Bold stems
(SlabSerif) -> heavy transform. Slabs are detected on Bold stems, then thicken with them.

Heavy transform, every glyph (Latin, Fira-derived, ligatures), italics in unslanted space:
  - x scaled by SLAB width, embolden d = (stem - Bold stem * width) / 2 per side, shifted right
    d - tighten, adv * width + 2 (d - tighten);
  - vertical growth dy = min(d, Regular's d): Bold keeps Regular's bars, so counters stay open;
  - heights don't grow with the weight (unlike the demo, whose x top was 530 + overshoot + d):
    before the embolden a y map raises bottoms by dy and drops tops by dy, linear in between.
    Baseline, descender, cap and ascender levels stay where the Bold base has them. True
    lowercase (Ll, and unencoded alternates/ligatures of Ll; S2 rules, never caps or digits)
    maps its x top to SLAB xh; combining above-marks ride along;
  - detached pieces above the body (i dot, accents) move up 2 dy, so their gap is kept; any
    other pieces the embolden would merge (dieresis dots, ! ? quotes) grow apart, keeping GAP;
  - growth into closed counters capped at sans.HOLE_CAP;
  - .liga art: x -> width * x + g(x), g flat at each cell's plain-glyph offset over the middle 60%
    of the cell, ramping between, so bodies match plain text and bars stay joined (S6 contract);
  - ink cut flat at the box edges (.seq joins, tiling glyphs, vertical line tiles) is clipped back
    to the new box, so tiles stay flush;
  - S3 exempt cells (box drawing, braille, powerline ...) untouched: 600, Bold Fira weight;
  - every embolden is area + winding guarded (sans.grow_guarded).
"""
import math
import unicodedata

import pathops

from . import comicify, config as C, italic as I, proportional, sans, serif, topology
from .geom import Path, bounds, clean, difference, embolden, intersect, is_empty, rect, remap, thin, translate, union

BOLD_STEM = C.stem("Bold", flat=True)  # 106.7: the flat Bold core's stem
PLATEAU = 0.3  # half-width of a ligature cell's plain-glyph plateau, as a share of the cell
GAP = 28       # white kept between separate pieces of a glyph (or their own gap, if smaller)
STEPS = 4      # grow-apart resolution
LEVEL = GAP / 4  # _reopen resolution: a reopened throat is GAP to GAP + 2 LEVEL wide
CAPS = (sans.HOLE_CAP, 8, 4, 0)  # growth allowed into a narrow gap or counter: the first that keeps it open
MERGED = []    # glyphs whose grow-apart failed (plain embolden used; pieces may touch)
UNGROWN = []   # glyphs the guard kept un-emboldened
_LINE = comicify._line_map()
LINE_BOX = (_LINE(comicify.FIRA_BOX[0]), _LINE(comicify.FIRA_BOX[1]))  # vertical tiles' y extent


def params(weight):
    """(width factor, embolden per side, tighten per side, vertical growth per side)."""
    k, t = C.SLAB["width"], C.SLAB["tighten"]
    d = {w: (st - BOLD_STEM * k) / 2 for w, st in C.SLAB["stem"].items()}
    return k, d[weight], t, min(d[weight], d["Regular"])


def _grow(p, r, a):
    """Embolden r sideways, r * a up and down (a <= 1)."""
    if a >= 1:
        return embolden(p, r)
    return remap(embolden(remap(p, lambda x, y: (x, y / a)), r), lambda x, y: (x, y * a))


def _join(ps):
    out = Path()
    pen = out.getPen()
    for q in ps:
        q.draw(pen)
    return out


def _try(fn, a0):
    """fn() if it is sound (no lost ink, no mis-wound contour, no PathOpsError), else None."""
    try:
        q = fn()
    except pathops.PathOpsError:
        return None
    a = sans.ink(q)
    return q if a >= 0.99 * a0 and abs(q.area) <= 1.01 * a else None


def _narrow(p, r):
    """White of p narrower than 2r (morphological closing less p): throats, slits, notches."""
    return difference(thin(embolden(p, r), r), p)


def _solid(p):
    """p without the specks and hairlines skia leaves behind."""
    return _join([c for c in proportional.pieces(p) if abs(c.area) >= topology.DUST])


def _apart(ps, d, a):
    """Grow pieces in steps, each stopping GAP short of the others (or at its own outline).
    A piece whose step comes back damaged (skia) sits that step out."""
    for _ in range(STEPS):
        nxt = []
        for i, q in enumerate(ps):
            keep_out = _grow(_join(ps[:i] + ps[i + 1:]), d / STEPS + GAP, a)
            g = _try(lambda: union(q, difference(_grow(q, d / STEPS, a), keep_out)), sans.ink(q))
            nxt.append(q if g is None or sans.ink(intersect(g, q)) < 0.995 * sans.ink(q) else g)
        ps = nxt
    return clean(_join(ps))


def _bold(p, d, a, name):
    """Embolden d (vertically d * a); dots, accents and other separate pieces never merge.
    Each step falls back when skia fails; None if nothing sound came out."""
    a0, bold, ps = sans.ink(p), None, proportional.pieces(p)
    if len(ps) > 1:
        wide = _try(lambda: _grow(p, d + GAP / 2, a), a0)
        if wide is None or len(proportional.pieces(wide)) < len(ps):
            bold = _try(lambda: _apart(ps, d, a), a0)
            if bold is None:
                MERGED.append(name)  # plain embolden instead: pieces may touch
    return bold if bold is not None else _try(lambda: _grow(p, d, a), a0)


def _holes(p):
    """Closed counters of p, one filled path each (specks the topology check ignores are skipped)."""
    return [h for h in proportional.pieces(sans.counters(p)) if abs(h.area) >= topology.DUST]


def _cut_back(p, zone, d, a, ends):
    """p less the ink that would leave under GAP of the zone's white after an embolden by d.
    White of width u is taken c in from each side, for the first level c that leaves under
    GAP + 2 LEVEL of it; that core, grown by d, is what comes off. Below GAP the core is the
    white itself, grown further. ends: the core keeps the throat's open ends (reaches further
    out of a short throat, at the price of a lumpier cut)."""
    cut, c = Path(), -GAP / 2
    while c < d:
        mid = _solid(intersect(_narrow(p, c + GAP / 2 + LEVEL), zone))
        if c > 0 and not is_empty(mid):
            mid = _solid(difference(mid, embolden(p, c))) if ends else thin(mid, c)
        cut = cut if is_empty(mid) else union(cut, _grow(mid, d - min(c, 0), a))
        c += LEVEL
    if is_empty(cut):
        return p
    q = difference(p, cut)
    # the levels meet in cusps that leave nubs on the cut edge: take off what an opening removes there
    nubs = intersect(difference(q, embolden(thin(q, 2 * LEVEL), 2 * LEVEL)), embolden(cut, 2 * LEVEL))
    return q if is_empty(nubs) else difference(q, nubs)


def _reopen(bold, p, d, a, name):
    """Undo white the embolden closed off: s's terminal reaching the spine, the spiral of @, a
    slab reaching a diagonal. The ink facing the narrow white around each new pocket is cut
    back first (_cut_back), so the embolden, still one even offset, leaves GAP there.
    Counters that filled get smaller caps."""
    old = sans.counters(p)
    pockets = lambda q: [h for h in _holes(q) if is_empty(old) or is_empty(intersect(h, old))]
    new = pockets(bold)
    if new:
        near = embolden(_join(new), d)  # reaches the ink all round each pocket
        zone = _join([w for w in proportional.pieces(_narrow(p, d + GAP)) if abs(w.area) >= topology.DUST
                      and not is_empty(intersect(w, near))])
        # skia is touchy here: each way is tried again on a slightly shifted glyph. Last, the cut
        # is made as deep vertically as sideways (a = 1), which opens a throat's ends wider.
        tries = ((False, 0, a), (True, 0, a), (False, 0.37, a), (True, 0.37, a), (True, 0, 1))
        for ends, dx, ca in tries if not is_empty(zone) else ():
            src, z = (translate(p, dx, dx), translate(zone, dx, dx)) if dx else (p, zone)
            cut = _try(lambda: _cut_back(src, z, d, ca, ends), 0.7 * sans.ink(p))
            if cut is None or len(proportional.pieces(cut)) != len(proportional.pieces(p)):
                continue
            q = _bold(cut, d, a, name)
            q = translate(q, -dx, -dx) if dx and q is not None else q
            if q is not None and len(pockets(q)) < len(new) and len(proportional.pieces(q)) == len(proportional.pieces(bold)):
                bold, new = q, pockets(q)
                if not new:
                    break
    n = len(_holes(p))
    for c in CAPS:
        q = bold if is_empty(old) or d <= c else difference(bold, thin(old, c) if c else old)
        if len(_holes(q)) >= n:
            return q
    return q


def _embolden(p, d, a, name):
    """_bold, with no pocket or slit added and no counter filled (_reopen). Growth into closed
    counters is capped at sans.HOLE_CAP."""
    bold = _bold(p, d, a, name)
    if bold is None:
        return Path()  # unsound: grow_guarded retries, then keeps the input and counts it
    a0 = sans.ink(p)
    fixed = _try(lambda: _reopen(bold, p, d, a, name), a0)
    # a reopening that cut too much of the glyph away would fail the guard and leave it un-emboldened
    return fixed if fixed is not None and (fixed is bold or sans._sound(fixed, p, a0)) else bold


def _guarded(p, d, a, name):
    if d <= 0:
        return p
    fails = sans.GUARD_FAILS["slab"]
    q = sans.grow_guarded(lambda r: _embolden(r, d, a, name), p, "slab")
    if sans.GUARD_FAILS["slab"] > fails:
        UNGROWN.append(name)
    return q


def _ymap(dy, t0, t1):
    """Pre-embolden y map: ink then grows dy up and down, so y <= 0 rises dy and the top level
    t0 lands on t1 - dy; linear between, constant shifts outside."""
    return lambda y: y + dy if y <= 0 else y + t1 - dy - t0 if y >= t0 else dy + y * (t1 - 2 * dy) / t0


def _flat(p, side, v, min_run):
    """Ink cut flat on the line x=v (sides l/r) or y=v (b/t), over at least min_run."""
    e = bounds(p)["lbrt".index(side)]
    if abs(e - v) > 0.5:
        return False  # ink runs past the line (j's tail): not a cut
    a = v - 1 if side in "rt" else v
    sec = intersect(p, rect(a, -5000, a + 1, 5000) if side in "lr" else rect(-5000, a, 5000, a + 1))
    if is_empty(sec):
        return False
    x0, y0, x1, y1 = sec.bounds
    return (y1 - y0 if side in "lr" else x1 - x0) >= min_run


def _cells(gs, g):
    """(old boundaries, part names) of a calt glyph's cells; one cell for anything else."""
    parts = g.name.split(".liga")[0].split("_") if ".liga" in g.name and not g.unicodes else [g.name]
    advs = [gs[c].adv if c in gs else C.MONO_ADV for c in parts[:-1]] + [g.adv]
    b = [-sum(advs[:-1])]
    for a in advs:
        b.append(b[-1] + a)
    return b, parts


def _is_lower(gs, name):
    g = gs.get(name)
    if g is None:
        return False
    if serif.SKIP_SFX & set(name.split(".")[1:]):
        return False  # superiors, numerators ...: not on the x-height
    us = g.unicodes or (gs[name.split(".")[0]].unicodes if name.split(".")[0] in gs else [])
    return bool(us) and unicodedata.category(chr(us[0])) == "Ll"


def _lift(gs, g, up, parts):
    """S2 lift_kind restricted to true lowercase: 'x' only for Ll (and alternates/ligatures of it),
    'shift' only for combining marks."""
    kind = sans.lift_kind(g, up)
    if kind == "shift" and not g.mark:
        return None  # spacing accents (` ^) are code punctuation here: the demo keeps them put
    if kind == "x" and not all(_is_lower(gs, c) for c in parts):
        return None
    if kind is None and not g.mark and not g.unicodes and all(_is_lower(gs, c) for c in parts):
        return "x"  # unencoded alternates (l.ss01) and ligatures (w_w_w.liga) of lowercase
    return kind


def _xmap(b_old, k, off):
    """x -> k*x + g(x): g = off[j] over the middle of cell j, linear in between, flat outside."""
    knots = []
    for j, o in enumerate(off):
        m, w = (b_old[j] + b_old[j + 1]) / 2, PLATEAU * (b_old[j + 1] - b_old[j])
        knots += [(m - w, o), (m + w, o)]

    def g(x):
        if x <= knots[0][0]:
            return knots[0][1]
        for (xa, ya), (xb, yb) in zip(knots, knots[1:]):
            if x <= xb:
                return ya if xb == xa else ya + (x - xa) * (yb - ya) / (xb - xa)
        return knots[-1][1]
    return lambda x: k * x + g(x)


def _glyph(gs, g, k, d, t, dy, tan, xtop, cap):
    if any(comicify._exempt_u(u) for u in g.unicodes) or (
            not g.unicodes and g.name.split(".")[0] in gs and
            any(comicify._exempt_u(u) for u in gs[g.name.split(".")[0]].unicodes)):
        return g
    new_adv = g.adv * k + 2 * (d - t) if g.adv and not g.mark else g.adv
    if is_empty(g.path):
        return g.with_(adv=new_adv)
    p = g.path
    min_run = 0.5 * BOLD_STEM
    vt = [s for s, v in (("b", LINE_BOX[0]), ("t", LINE_BOX[1])) if _flat(p, s, v, min_run)]
    tan = 0.0 if vt else tan  # S5 keeps full-line vertical tiles upright
    oy = I.OY
    b_old, parts = _cells(gs, g)
    # flat cuts at the box edges (checked slanted: that's where neighbours join)
    edges = [s for s, v in (("l", b_old[0]), ("r", b_old[-1])) if g.adv and _flat(p, s, v, min_run)]
    q = remap(p, lambda x, y: (x - (y - oy) * tan, y)) if tan else p
    t0, t1 = (xtop, C.SLAB["xh"]) if _lift(gs, g, q, parts) else (cap, min(cap, C.CAP + 10))
    fy = _ymap(dy, t0, t1)
    if g.mark:
        f = (lambda x: k * x - (d - t))  # marks sit over the previous glyph, which shifted by d - t
    else:
        n = len(parts)
        off = [(d - t) * (1 - 2 * (n - 1 - j)) for j in range(n)]
        f = _xmap(b_old, k, off) if n > 1 else (lambda x: k * x + d - t)
    q = remap(q, lambda x, y: (f(x), fy(y)))
    ps = proportional.pieces(q)
    if len(ps) > 1:  # detached dots and accents above the body: up 2 dy, so their gap survives
        q = _join([translate(s, 0, 2 * dy) if bounds(s)[1] >= t1 - dy + 5 else s for s in ps])
    q = _guarded(q, d, dy / d if d > 0 else 1, g.name)
    if tan:
        q = remap(q, lambda x, y: (x + (y - oy) * tan, y))
    if edges or vt:
        left = -sum(a * k + 2 * (d - t) for a in (b - a for a, b in zip(b_old[:-1], b_old[1:-1])))
        box = [-5000, -5000, 5000, 5000]
        for s in edges:
            box["lbrt".index(s)] = left if s == "l" else new_adv
        for s in vt:
            box["lbrt".index(s)] = LINE_BOX[s == "t"]
        q = intersect(q, rect(*box))
    return g.with_(path=q, adv=new_adv)


def transform(gs, weight, italic):
    """The heavy S4 transform on a spaced (and slabbed) Bold set."""
    k, d, t, dy = params(weight)
    tan = math.tan(math.radians(-C.ITALIC_ANGLE)) if italic else 0.0
    xtop, cap = gs["x"].bounds[3], gs["H"].bounds[3]
    return gs.mapped(lambda g: _glyph(gs, g, k, d, t, dy, tan, xtop, cap))


def slabify(gs, family, weight, italic):
    gs = proportional.proportionalize(gs, "Sans")
    if family == "SlabSerif":
        # slabs of neighbouring stems (h m K k w) stop short, so the embolden leaves GAP between them
        gs = serif.serifize(gs, "Bold", italic, gap=2 * params(weight)[1] + GAP)
    return transform(gs, weight, italic)


# ---------- self-check + proofs: uv run python -m pipeline.slab ----------

GRID = ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
        "ΑΒΓΔΘΛΞΠΣΦΨΩαβγδεζηθλμξπσφψωЖЗИЛФЦЧШЩЮЯбвгджзилфцчшщъыьэюя")
SAMPLE = "Open Clank! The quick brown fox jumps over the lazy dog."
CODE = "if (a != b && c >= d) { x => y; i++ -> /* ok */ www :: <!-- |> }"
SPECIMEN = ["Open Clank!", "The quick brown fox", "jumps over the lazy dog.", "HAMBURGEFONSTIV 0123456789",
            "Žluťoučký kůň? Grüße! ¿Qué, niño?", "“fi” ij; a÷b = 50% & ⅝ @ #1", "Ψυχή Ωμέγα λόγος", "Широкая южная ёлка",
            "if (a != b) { x => y; i++ }"]
STYLES = C.STYLES


def measure(gs):
    """Self-check numbers of one built style (upright or italic)."""
    cm = gs.by_unicode()
    g = {c: gs[cm[ord(c)]] for c in "lxoHpi"}
    dot = sorted(c.bounds[1::2] for c in g["i"].path.contours)
    return dict(stem=min(b - a for a, b in proportional.runs(g["l"].path, [300])[0]), x_top=g["x"].bounds[3],
                o_bottom=g["o"].bounds[1], cap_top=g["H"].bounds[3], asc_top=g["l"].bounds[3], desc=g["p"].bounds[1],
                i_gap=dot[-1][0] - dot[0][1] if len(dot) > 1 else 0.0)


def _main():
    import html

    from . import family, proof, slab as S  # S: the instance family uses (this one is __main__)
    spec = __import__("importlib.util").util.spec_from_file_location(
        "demo", C.ROOT / ".clanker/artifacts/slab-demo/demo_sleek.py")
    demo = __import__("importlib.util").util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    try:  # the demo builds Sans Bold; skip its rows when that base can't be built
        dbase = demo.clean_bold()
        dserif = serif.serifize(dbase, "Bold", False)
    except pathops.PathOpsError:
        dbase = None
    log, big = [], {}
    for w, it in STYLES:
        style = C.style_name(w, it)
        S.MERGED.clear(), S.UNGROWN.clear()
        sets = {f: family.build(f, w, it) for f in ("Slab", "SlabSerif")}
        names = proof.names_for_text(sets["Slab"], GRID)
        rows = [(f"Comic Clank {C.FAMILIES[f]['name'][12:]} {style}", gs, names) for f, gs in sets.items()]
        if w == "Regular" and dbase is not None:  # demo S4 is Regular (stem 150), upright
            rows += [("demo S4 Slab (upright; heights grow with the embolden)", demo.slab(dbase, names, "S4"), names),
                     ("demo S4 Slab-Serif (upright)", demo.slab(dserif, names, "S4"), names)]
        out = proof.write_proof(f"s12/{style.replace(' ', '')}.html", f"S12 Slab {style}", rows, sample=SAMPLE)
        code = []
        for label, gs, _ in rows[:2]:
            hbf, order = proportional.hb_font(gs)
            code.append(f"<section><h2>{html.escape(label)}: code, ligatures on / off</h2>"
                        + proportional._run_svg(gs, proportional.shaped(hbf, order, CODE))
                        + proportional._run_svg(gs, proportional.shaped(hbf, order, CODE, False)) + "</section>")
            big[label] = "".join(proportional._run_svg(gs, proportional.shaped(hbf, order, t)) for t in SPECIMEN)
        out.write_text(out.read_text().replace("</main>", "".join(code) + "</main>"))
        m = measure(sets["Slab"])
        log.append(f"{style}: l stem {m['stem']:.1f} (target {C.SLAB['stem'][w]}), x top {m['x_top']:.1f}, "
                   f"o bottom {m['o_bottom']:.1f}, H top {m['cap_top']:.1f}, l top {m['asc_top']:.1f}, "
                   f"p bottom {m['desc']:.1f}, i dot gap {m['i_gap']:.1f}; pieces merged (both families) "
                   f"{sorted(set(S.MERGED))}; kept un-emboldened {sorted(set(S.UNGROWN))}")
    page = proof.PROOFS / "s12/specimen.html"
    page.write_text(
        "<!doctype html><meta charset=utf-8><title>S12 Slab specimen</title><style>body{background:#fbf8f2;color:#1d1b18;"
        "font:14px system-ui;margin:24px}svg{height:169px;display:block;fill:currentColor}h2{margin:36px 0 4px}"
        "@media (prefers-color-scheme:dark){body{background:#16151a;color:#f1ede6}}</style>"
        "<h1>Comic Clank Slab / Slab Serif: specimen at 130 px</h1>"
        + "".join(f"<h2>{html.escape(k)}</h2>{v}" for k, v in big.items()))
    if dbase is None:
        log.append("demo S4 rows skipped: demo_sleek.clean_bold() (Sans Bold build) raised PathOpsError")
    log.append(f"guard retries {dict(sans.GUARD_RETRIES)}, kept un-grown {dict(sans.GUARD_FAILS)}")
    (proof.PROOFS / "s12/selfcheck.txt").write_text("\n".join(log) + "\n")
    print("\n".join(log))


if __name__ == "__main__":
    _main()
