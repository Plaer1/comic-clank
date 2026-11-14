"""Build Comic Clank: pipeline -> UFO -> fontmake (OTF + TTF).

  uv run python scripts/build.py                 # all 30
  uv run python scripts/build.py -f Sans -w Regular --upright
  uv run python scripts/build.py --ufo-only      # skip fontmake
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

from fontTools.ttLib import TTFont  # noqa: E402

from pipeline import assemble, config as C, family, polish, unweld  # noqa: E402

BUILD = Path(os.environ.get("CC_BUILD_DIR", ROOT / "build"))  # per-worker build dirs avoid races
UFO_DIR = BUILD / "ufo"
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


def build_style(args):
    families, weight, italic, ufo_only, resume, refont, since = args
    done = []
    for fam in families:
        stem = C.file_stem(fam, weight, italic)
        otf, ttf = FONT_DIR / fam / f"{stem}.otf", FONT_DIR / fam / f"{stem}.ttf"
        # a retry after a crash: what this run already finished stays
        made = _fresh(UFO_DIR / f"{stem}.ufo" / "glyphs" / "contents.plist", since)
        if made and (ufo_only or (_fresh(ttf.with_suffix(".woff2"), since) and _fresh(otf, since))):
            done.append(stem)
            continue
        refont = refont or made
        if resume and otf.exists() and ttf.exists():  # hinting is the last step: fpgm marks a finished font
            if b"fpgm" not in ttf.read_bytes()[:4096] or not ttf.with_suffix(".woff2").exists():
                hint(otf, ttf)
            done.append(stem)
            continue
        path = UFO_DIR / f"{stem}.ufo"
        if not (refont and path.exists()):  # --refont: recompile the UFO already built (build-step changes only)
            # polish last and only here: it is slow, and stage tests don't need it
            gs = polish.polish(family.build(fam, weight, italic), jobs=2)
            # once more on the refitted curves: skia cannot always judge the raw outlines, and a
            # pair it could not measure before the polish stays 3 units apart (fraction figures)
            gs = unweld.unbubble(unweld.dehair(unweld.unweld(gs)))
            if not C.FAMILIES[fam]["mono"]:
                gs = unweld.tuck_in(gs)  # a mark that stepped left gets its room again
            ufo = assemble.to_ufo(gs, fam, weight, italic)
            ufo.save(path, overwrite=True)
        if not ufo_only:
            subprocess.check_call(
                ["fontmake", "-u", str(path), "-o", "otf", "ttf", "--subroutinizer", "compreffor",
                 "--overlaps-backend", "pathops",  # outlines are already unioned; pathops is much faster
                 "--filter", "...", "--filter", "pipeline.dust::DustFilter",  # after overlap removal
                 "--output-dir", str(FONT_DIR / fam)],
                stdout=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": str(ROOT)})
            hint(otf, ttf)
        done.append(stem)
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-f", "--family", action="append", choices=list(C.FAMILIES))
    ap.add_argument("-w", "--weight", action="append", choices=list(C.WEIGHTS))
    ap.add_argument("--upright", action="store_true")
    ap.add_argument("--italic", action="store_true")
    ap.add_argument("--ufo-only", action="store_true")
    ap.add_argument("--resume", action="store_true", help="keep fonts that are already built and hinted")
    ap.add_argument("--refont", action="store_true", help="recompile fonts from the UFOs in build/ufo; skip the pipeline")
    ap.add_argument("-j", "--jobs", type=int, default=6)
    ap.add_argument("--since", type=float, default=0.0, help="keep glyph sets and fonts newer than this epoch time")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    fams = a.family or list(C.FAMILIES)
    styles = [(w, it) for w, it in C.STYLES
              if (not a.weight or w in a.weight)
              and not (a.upright and it) and not (a.italic and not it)]
    UFO_DIR.mkdir(parents=True, exist_ok=True)
    if a.child:  # one style, in this process
        w, it = styles[0]
        print("built", *build_style((fams, w, it, a.ufo_only, a.resume, a.refont, a.since)), flush=True)
        return
    # One process per style (they share the base cache across families). skia now and then
    # takes a process down with a segmentation fault: only that style is lost, and it is run
    # again, keeping what it had finished. Three tries, then the run fails.
    since = a.since or time.time()
    todo, flags = list(styles), [x for x, on in (("--ufo-only", a.ufo_only), ("--resume", a.resume), ("--refont", a.refont)) if on]
    for attempt in range(3):
        running, failed, queue = [], [], list(todo)
        while queue or running:
            while queue and len(running) < a.jobs:
                w, it = queue.pop(0)
                cmd = [sys.executable, __file__, "--child", "-w", w, "--italic" if it else "--upright", "--since", str(since),
                       *flags, *(x for fam in fams for x in ("-f", fam))]
                running.append(((w, it), subprocess.Popen(cmd)))
            time.sleep(1)
            for job in list(running):
                code = job[1].poll()
                if code is not None:
                    running.remove(job)
                    if code:
                        print(f"style {C.style_name(*job[0])} exited {code} (try {attempt + 1})", flush=True)
                        failed.append(job[0])
        todo = failed
        if not todo:
            return
    sys.exit(f"styles failed three times: {[C.style_name(*t) for t in todo]}")


if __name__ == "__main__":
    main()
