"""Build Comic Clank: pipeline -> one master UFO per weight, for each family and slant
-> the five static fonts, each compiled from its own master as drawn (OTF, TTF, WOFF2; hinted),
and, from the same masters made point-compatible (pipeline/compat.py), one variable TTF (wght 300-700).

  uv run python scripts/build.py                 # everything: 16 variable fonts, 80 static
  uv run python scripts/build.py -f Sans --upright
  uv run python scripts/build.py --ufo-only      # the master UFOs only (the slow part)
  uv run python scripts/build.py --refont        # fonts from the master UFOs in build/ufo; skip the pipeline
  uv run python scripts/build.py --refont --variable-only
"""
import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import ufoLib2  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402

from pipeline import assemble, config as C, family, polish, unweld  # noqa: E402

BUILD = Path(os.environ.get("CC_BUILD_DIR", ROOT / "build"))  # per-worker build dirs avoid races
UFO_DIR = BUILD / "ufo"
MASTER_DIR = BUILD / "masters"  # compatible masters, designspaces, variable fonts as fontmake writes them; static/: masters as drawn
FONT_DIR = BUILD / "fonts"


def hint(otf, ttf):
    """Hint in place: small text stays crisp where the renderer honours hints.
    OTF: PostScript stem hints from the UFO's blue zones, then re-subroutinized
    (otfautohint expands subroutines). TTF: ttfautohint."""
    quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    skip = []  # safety net: otfautohint asserts on one-segment contours. pipeline/dust.py removes them,
    # so nothing should land here; a glyph that does is left unhinted and reported.
    while True:
        r = subprocess.run(["otfautohint", "-v", "-p", "1", *(["-x", ",".join(skip)] if skip else []), str(otf)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        bad = set(re.findall(r"\((\S+)\) [-|] ERROR", r.stderr)) - set(skip)
        if r.returncode == 0:
            break
        if not bad or len(skip) > 40:
            raise RuntimeError(f"otfautohint failed on {otf.name}: {r.stderr[-400:]}")
        skip += sorted(bad)
        print(f"otfautohint: {otf.name}: left unhinted: {', '.join(sorted(bad))}", flush=True)
    subprocess.check_call(["cffsubr", "-i", str(otf)], **quiet)
    tmp = ttf.with_suffix(".hinted.ttf")
    subprocess.check_call([sys.executable, "-m", "ttfautohint", "--no-info", str(ttf), str(tmp)], **quiet)
    tmp.replace(ttf)
    font = TTFont(ttf)
    font["head"].flags |= 1 << 3  # hinted TrueType: round ppem to integers (OpenType spec recommendation)
    font.save(ttf)
    font.flavor = "woff2"  # web copy of the hinted TTF (owner: ship WOFF2 as well)
    font.save(ttf.with_suffix(".woff2"))


def _fresh(p, since):
    return since and p.exists() and p.stat().st_mtime > since


def build_masters(families, weight, italic, resume, since):
    """Pipeline -> one master UFO per family, for one weight and slant."""
    done = []
    for fam in families:
        stem = C.file_stem(fam, weight, italic)
        path = UFO_DIR / f"{stem}.ufo"
        mark = path / "glyphs" / "contents.plist"
        # a retry after a crash: what this run already finished stays
        if not (_fresh(mark, since) or (resume and mark.exists())):
            # polish last and only here: it is slow, and stage tests don't need it
            gs = polish.polish(family.build(fam, weight, italic), jobs=2)
            # once more on the refitted curves: skia cannot always judge the raw outlines, and a
            # pair it could not measure before the polish stays 3 units apart (fraction figures)
            gs = unweld.unbubble(unweld.dehair(unweld.unweld(gs)))
            if not C.FAMILIES[fam]["mono"]:
                gs = unweld.tuck_in(gs)  # a mark that stepped left gets its room again
            assemble.to_ufo(unweld.uncross(gs), fam, weight, italic).save(path, overwrite=True)
        done.append(stem)
    return done


def stand_in(sets):
    """Chain test only (--stand-in), for use before pipeline/compat.py exists: a glyph whose masters
    differ in structure takes Regular's outline in every master, so it does not change with weight.
    Advances, kerning, marks and features still vary."""
    ops = lambda g: [(v, len(pts)) for v, pts in g.path.segments]  # noqa: E731
    ref = sets["Regular"]
    out = {}
    for w, gs in sets.items():
        out[w] = gs.mapped(lambda g: g if all(ops(s[g.name]) == ops(ref[g.name]) for s in sets.values())
                           else g.with_(path=ref[g.name].path))
    return out, []


def stop(message):
    """A failure that a second try would repeat: run() does not retry exit code 3."""
    print(message, file=sys.stderr, flush=True)
    sys.exit(3)


def compatible(sets, jobs):
    try:
        from pipeline import compat
    except ImportError:
        stop("pipeline/compat.py is missing: the masters cannot be made point-compatible, so no variable font. "
                 "To test the rest of the build pass --stand-in (glyphs that differ between masters stay Regular).")
    # rebuild: a glyph whose masters cannot share one structure is remade from Regular's drawing in the
    # masters that differ (owner's decision), so every glyph can vary. compat.REPORT says which ("fallback").
    out = compat.compatible(sets, jobs=jobs, rebuild=True)
    remade = sorted(n for n, r in compat.REPORT.items() if r["how"] == "fallback")
    print(f"compat: {len(remade)} glyphs remade from Regular in some master: {' '.join(remade)}", flush=True)
    return out, remade


def build_fonts(fam, italic, a):
    """Master UFOs of one family and slant -> variable TTF + the static fonts."""
    out, vstem = FONT_DIR / fam, C.var_stem(fam, italic)
    statics = {w: out / C.file_stem(fam, w, italic) for w in ([] if a.variable_only else C.WEIGHTS)}
    files = [out / f"{vstem}.ttf", *(p.with_name(p.name + x) for p in statics.values() for x in (".otf", ".ttf", ".woff2"))]
    if all(_fresh(p, a.since) for p in files) or (a.resume and all(p.exists() for p in files)):
        return vstem
    ufos = {w: ufoLib2.Font.open(UFO_DIR / f"{C.file_stem(fam, w, italic)}.ufo") for w in C.WEIGHTS}
    paths, drawn = {}, {}
    (MASTER_DIR / "static").mkdir(exist_ok=True)
    for w, u in ufos.items():
        u.info.versionMajor, u.info.versionMinor = C.VERSION  # --refont: master UFOs may be older than the version
        # one set of Windows metrics for the family and slant: they must not change along the axis
        u.info.openTypeOS2WinAscent = max(x.info.openTypeOS2WinAscent for x in ufos.values())
        u.info.openTypeOS2WinDescent = max(x.info.openTypeOS2WinDescent for x in ufos.values())
        paths[w] = MASTER_DIR / f"{C.file_stem(fam, w, italic)}.ufo"
        drawn[w] = MASTER_DIR / "static" / paths[w].name
        if not a.variable_only:
            u.save(drawn[w], overwrite=True)  # the static fonts' source: the master as the pipeline drew it
    sets = {w: assemble.glyph_set(u) for w, u in ufos.items()}
    sets, remade = stand_in(sets) if a.stand_in else compatible(sets, a.jobs)
    assemble.set_outlines(ufos, sets)
    bad = assemble.incompatible(ufos)
    if bad:
        stop(f"{vstem}: {len(bad)} glyphs are not point-compatible across the masters, so no variable font: {' '.join(bad)}")
    for w, u in ufos.items():
        u.save(paths[w], overwrite=True)  # the variable font's masters
    # the glyphs the variable font draws differently from the static fonts (tests/test_fonts.py reads this)
    (MASTER_DIR / f"{vstem}.remade.txt").write_text("".join(f"{n}\n" for n in remade))
    ds = MASTER_DIR / f"{vstem.replace('[wght]', '')}.designspace"
    assemble.designspace(fam, italic, paths).write(ds)
    # The masters' features differ (mark anchors are written as numbers), so ufo2ft compiles
    # each master and varLib merges GPOS: kerning and mark positions then vary with the weight.
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    log = None if a.verbose else subprocess.DEVNULL
    # No overlap removal and no filters in the variable font: either would break the point compatibility.
    subprocess.run(["fontmake", "-m", str(ds), "-o", "variable", "--output-path", str(MASTER_DIR / f"{ds.stem}-VF.ttf")],
                   check=True, timeout=3600, stdout=log, stderr=log, env=env)
    font = TTFont(MASTER_DIR / f"{ds.stem}-VF.ttf")
    assemble.finish_variable(font, fam, italic)
    font.save(files[0])  # unhinted: neither autohinter does variable fonts
    # The static fonts are compiled from the masters as the pipeline drew them, exactly as before the
    # variable fonts: their look must not move, and compat's masters are redrawn (within 1.5 units,
    # and a few glyphs remade from Regular).
    for w, stem in statics.items():
        subprocess.run(
            ["fontmake", "-u", str(drawn[w]), "-o", "otf", "ttf", "--no-subroutinize",  # hint() subroutinizes, after hinting
             "--overlaps-backend", "pathops",  # outlines are already unioned; pathops is much faster
             "--filter", "...", "--filter", "pipeline.dust::DustFilter",  # after overlap removal
             "--output-dir", str(out)], check=True, timeout=3600, stdout=log, stderr=log, env=env)
        hint(stem.with_name(stem.name + ".otf"), stem.with_name(stem.name + ".ttf"))
    return vstem


def run(jobs, n):
    """jobs: [(label, command)]. One process each, at most n at a time. skia now and then takes a
    process down with a segmentation fault: only that job is lost, and it is run again, keeping
    what it had finished. Three tries, then the run fails."""
    todo, fatal = list(jobs), []
    for attempt in range(3):
        running, failed, queue = [], [], list(todo)
        while queue or running:
            while queue and len(running) < n:
                job = queue.pop(0)
                running.append((job, subprocess.Popen(job[1])))
            time.sleep(1)
            for job, proc in list(running):
                code = proc.poll()
                if code is not None:
                    running.remove((job, proc))
                    if code:
                        print(f"{job[0]} exited {code} (try {attempt + 1})", flush=True)
                        (fatal if code == 3 else failed).append(job)
        todo = failed
        if not todo:
            break
    if fatal:
        sys.exit(f"failed, not retried: {[label for label, _ in fatal]}")
    if not todo:
        return
    sys.exit(f"failed three times: {[label for label, _ in todo]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-f", "--family", action="append", choices=list(C.FAMILIES))
    ap.add_argument("-w", "--weight", action="append", choices=list(C.WEIGHTS), help="masters to draw (the fonts need all five)")
    ap.add_argument("--upright", action="store_true")
    ap.add_argument("--italic", action="store_true")
    ap.add_argument("--ufo-only", action="store_true", help="draw the master UFOs; no fonts")
    ap.add_argument("--resume", action="store_true", help="keep master UFOs and fonts that are already there")
    ap.add_argument("--refont", action="store_true", help="fonts from the master UFOs in build/ufo; skip the pipeline")
    ap.add_argument("--variable-only", action="store_true", help="the variable fonts only; no static fonts")
    ap.add_argument("--stand-in", action="store_true", help="chain test without pipeline/compat.py: see stand_in()")
    ap.add_argument("-j", "--jobs", type=int, default=6)
    ap.add_argument("-v", "--verbose", action="store_true", help="show fontmake's log")
    ap.add_argument("--since", type=float, default=0.0, help="keep master UFOs and fonts newer than this epoch time")
    ap.add_argument("--child", choices=("masters", "fonts"), help=argparse.SUPPRESS)
    a = ap.parse_args()
    fams = a.family or list(C.FAMILIES)
    slants = [it for it in (False, True) if not (a.upright and it) and not (a.italic and not it)]
    for d in (UFO_DIR, MASTER_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if a.child:
        if a.child == "masters":  # one weight and slant, every family asked for, in this process
            print("built", *build_masters(fams, a.weight[0], slants[0], a.resume, a.since), flush=True)
        else:  # fonts: one family and slant
            print("built", build_fonts(fams[0], slants[0], a), flush=True)
        sys.stderr.flush()
        # Everything is saved. Leave without the interpreter's teardown: its garbage collection has
        # crashed a finished style (segmentation fault at exit), which cost a whole retry.
        os._exit(0)
    since = a.since or time.time()
    base = [sys.executable, __file__, "--since", str(since),
            *(x for x, on in (("--resume", a.resume), ("--variable-only", a.variable_only), ("--stand-in", a.stand_in), ("-v", a.verbose)) if on)]
    slant = lambda it: "--italic" if it else "--upright"  # noqa: E731
    if not a.refont:
        # one process per master weight and slant: they share the base cache across families
        run([(C.style_name(w, it), [*base, "--child", "masters", "-w", w, slant(it), *(x for fam in fams for x in ("-f", fam))])
             for w in (a.weight or C.WEIGHTS) for it in slants], a.jobs)
    if not a.ufo_only:
        todo = [(fam, it) for fam in fams for it in slants]
        share = str(max(1, a.jobs // len(todo)))  # compat's own worker processes: the spare ones when few fonts are built
        run([(C.var_stem(fam, it), [*base, "-j", share, "--child", "fonts", "-f", fam, slant(it)]) for fam, it in todo], a.jobs)


if __name__ == "__main__":
    main()
