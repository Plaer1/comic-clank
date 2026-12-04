"""S1: copy pinned upstream inputs into tracked sources/upstream/.

Reads a local reference checkout once (default .clanker/references). After this,
the build reads only sources/upstream/, never the reference copies.

  uv run python scripts/import_upstream.py [--refs PATH]
"""
import argparse
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "sources" / "upstream"

# name: (repo dir, [(src relative path, dest file name)], license file)
UPSTREAMS = {
    "comic-neue": ("comicneue", [
        *[(f"Fonts/OTF/ComicNeue/ComicNeue-{s}.otf", f"ComicNeue-{s}.otf")
          for s in ("Light", "LightItalic", "Regular", "Italic", "Bold", "BoldItalic")],
        ("Source/ComicNeue/ComicNeue_Roman.glyphs", "ComicNeue_Roman.glyphs"),
        ("Source/ComicNeue/ComicNeue_Italics.glyphs", "ComicNeue_Italics.glyphs"),
    ], "OFL.txt"),
    "fira-code": ("FiraCode", [
        ("FiraCode.glyphs", "FiraCode.glyphs"),
    ], "LICENSE"),
    "opendyslexic": ("opendyslexic", [
        *[(f"compiled/OpenDyslexic-{s}.otf", f"OpenDyslexic-{s}.otf")
          for s in ("Regular", "Bold", "Italic", "BoldItalic")],
        ("sources/opendyslexic-mono/OpenDyslexic-Mono.glyphs", "OpenDyslexic-Mono.glyphs"),
    ], "OFL.txt"),
}


def pin(repo: Path) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refs", type=Path, default=ROOT / ".clanker" / "references")
    args = ap.parse_args()

    for name, (repo_dir, files, license_file) in UPSTREAMS.items():
        repo = args.refs / repo_dir
        out = DEST / name
        out.mkdir(parents=True, exist_ok=True)
        for src, dst in files:
            shutil.copy2(repo / src, out / dst)
        shutil.copy2(repo / license_file, out / license_file)
        (out / "PIN").write_text(f"{pin(repo)}\n")
        print(f"{name}: {len(files)} files @ {pin(repo)[:7]}")

    # Fira ships no binaries in-repo; build the variable font once from its pinned source.
    vf = DEST / "fira-code" / "FiraCode-VF.ttf"
    if not vf.exists():
        subprocess.check_call(["fontmake", "-g", str(DEST / "fira-code" / "FiraCode.glyphs"),
                               "-o", "variable", "--output-path", str(vf)])
    print("fira-code: FiraCode-VF.ttf ready")


if __name__ == "__main__":
    main()
