"""Which stem ends take a slab, where the weights do not agree: writes sources/derived/serif-ends.json.

  uv run python scripts/make_serif_ends.py [-j N] [-g GROUP]

pipeline/serif.py finds a letter's stem ends on its outline. For one letter in five the five weights and two
slants come out different (Serif SemiBold A without its left foot, Light И with two slabs of four). This finds the
ends in all of them, for the proportional and the mono family of the Serif and of the Serif Dyslexic, and writes,
for each letter they differ on, the ends at least half of them find. Run it when the upstream pin or a stage before
the serif stage changes (about 25 minutes at -j 5: it runs the pipeline up to that stage 40 times); the build reads
the committed file. Accented letters are left out: they take their plain letter's slabs.

Group `flat` is Slab Serif, whose weights share the slabs of one Bold set: the letters whose slants differ (the
upright's ends), and LIKE_SERIF, the letters whose own ends are uneven (Serif's ends). -g flat takes a few minutes.
"""
import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config as C, family, serif  # noqa: E402
from pipeline.geom import shear  # noqa: E402

GROUPS = {"serif": ("Serif", "SerifMono"), "dyslexic": ("SerifDyslexic", "SerifDyslexicMono"),
          "flat": ("SlabSerif",)}  # (its weights share the slabs of one Bold set: only the slants can differ)
SHARE = 0.5  # an end stays where at least this share of the styles finds it
# Slab Serif's own detection is as it was approved, but on these it is uneven: A without its left foot, K without the
# leg's, M and З with a slab on one top, m ŋ ф ђ with one on a shoulder, w with one of its tops. They take Serif's ends.
LIKE_SERIF = ("AĄKkMmwðŋŉßАБҒғКМЗУЪЉѸҼҾҎԞмӎвъьљњѣҍяћђфѧѩѭѯѱѹҝӿԝԟԫԭѦѨѬѮҧΑΚΜϺͲϑ")
LOW = {"þ": 0.35, "ү": 0.35}  # Dyslexic: p and ұ have the foot that only Light and Regular (and Bold ү) show on these


CHARS = {}  # glyph name -> character


class _Reached(Exception):
    pass


def find(gs, weight, italic):
    """{letter: [described ends]} of one glyph set entering the serif stage."""
    sl = serif.Slabber(serif._upright(gs, italic) if italic else gs, weight)
    by, out = gs.by_unicode(), {}
    flags = serif.letters(gs)
    path = lambda n: shear(gs[n].path, -C.ITALIC_ANGLE) if italic else gs[n].path  # noqa: E731
    for n, lc in flags.items():
        if not gs[n].unicodes or gs[n].unicodes[0] in (0x132, 0x133):
            continue  # alternates stand elsewhere in their box from slant to slant; ĳ Ĳ are set from i j I J later
        p, b = path(n), serif.plain_of(gs, by, gs[n]) if sl.flat else serif.bare(gs, by, gs[n])
        if b in flags and (chr(gs[n].unicodes[0]) in serif.BARRED or serif.offset(p, path(b)) is not None):
            continue
        ch = (serif.dyslexic._char(gs, gs[n]) or None) if sl.dys else None
        out[n] = [serif.describe(p, r) for r in sl.found(p, lc, ch)]
    CHARS.update({n: chr(gs[n].unicodes[0]) for n in out})
    return out


def style(job):
    fam, weight, italic = job
    got = {}

    def stage(gs, w, it, report=None, gap=None):
        got.update(find(gs, w, it))
        raise _Reached
    serif.serifize = stage
    try:
        family.build(fam, weight, italic)
    except _Reached:
        pass
    print(f"{fam} {weight}{' italic' if italic else ''}: {len(got)} letters", file=sys.stderr, flush=True)
    return job, got, CHARS


def vote(found, chars):
    """found: {style: {letter: ends}} -> {letter: ends}, for the letters the styles differ on."""
    out = {}
    for n in sorted(set.union(*(set(d) for d in found.values()))):
        lists = [d[n] for d in found.values() if n in d]
        clusters = []  # [[(style index, end)]]: one end per style in each
        for i, ends in enumerate(lists):
            for e in ends:
                c = min((c for c in clusters if all(k != i for k, _ in c) and serif.same_end(_mean(c), e)),
                        key=lambda c: abs(_mean(c)[1] - e[1]) + abs(_mean(c)[2] - e[2]), default=None)
                (c if c is not None else clusters.append([]) or clusters[-1]).append((i, e))
        if any(len(c) < len(lists) for c in clusters):
            out[n] = [_mean(c) for c in clusters if len(c) >= LOW.get(chars[n], SHARE) * len(lists)]
    return out


def flat(found, serifs):
    """{letter: ends} for Slab Serif: LIKE_SERIF's are Serif's (serifs), and where the slants differ the upright's."""
    up, it = (next(d for j, d in found.items() if j[2] == k) for k in (False, True))
    same = lambda a, b: len(a) == len(b) and all(any(serif.same_end(x, y) for y in b) for x in a)  # noqa: E731
    out = {n: up[n] for n in up if n in it and not same(up[n], it[n])}
    out.update({n: serifs[n] for n in serifs if CHARS.get(n, " ") in LIKE_SERIF})
    return {n: [_mean([(0, e)]) for e in out[n]] for n in sorted(out)}


def _mean(c):
    es = [e for _, e in c]
    most = lambda k: sum(bool(e[k]) for e in es) * 2 > len(es)  # noqa: E731
    return (es[0][0], round(sum(e[1] for e in es) / len(es), 3), round(sum(e[2] for e in es) / len(es), 3), most(3), most(4), most(5))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-j", "--jobs", type=int, default=4)
    ap.add_argument("-g", "--group", choices=list(GROUPS), help="this group only; the others stay as the file has them")
    a = ap.parse_args()
    groups = {g: f for g, f in GROUPS.items() if a.group in (None, g)}
    jobs = [(f, w, it) for g, fams in groups.items() for f in fams for w in (("Bold",) if g == "flat" else C.WEIGHTS) for it in (False, True)]
    jobs += [("Serif", "Regular", False)] if "flat" in groups and "serif" not in groups else []
    with ProcessPoolExecutor(a.jobs, max_tasks_per_child=1) as ex:
        rows = list(ex.map(style, jobs))
    chars = {n: ch for *_, c in rows for n, ch in c.items()}
    data = json.loads(serif.ENDS.read_text()) if a.group else {}
    CHARS.update(chars)
    for g, fams in groups.items():
        found = {j: d for j, d, _ in rows if j[0] in fams}
        regular = next((d for j, d, _ in rows if j == ("Serif", "Regular", False)), {})
        data[g] = flat(found, {**regular, **data["serif"]}) if g == "flat" else vote(found, chars)
    rows = lambda d: "{\n" + ",\n".join(f"  {json.dumps(n)}: {json.dumps(v)}" for n, v in d.items()) + "\n }"  # noqa: E731
    serif.ENDS.write_text("{\n" + ",\n".join(f' {json.dumps(g)}: {rows(d)}' for g, d in data.items()) + "\n}\n")
    print(serif.ENDS, {g: len(d) for g, d in data.items()})


if __name__ == "__main__":
    main()
