"""Small JavaScript helpers for HTML+SVG figures, copied next to the figure that loads them.

    python -m figlib.jslib figs/                 # -> figs/figlib_scatter.js, figs/figlib_cell.js
    python -m figlib.jslib figs/ scatter         # just one

- `figlib_scatter.js`: `figlibScatter(group, {n, r, bbox, inside, avoid, draw, ...})` places n copies of
  something in a region, clear of obstacles and of each other, deterministically, and records n in the
  group's `data-expected-count`, so `figlib.check_layout` fails (COUNT) when fewer fit.
- `figlib_cell.js`: `figlibCell.chromatin / nucleolus / er / golgi / mitochondrion(g, {...})`, flat
  grey cell context; each returns obstacle circles for figlibScatter's `avoid`.

Usage is in each file's header. Copies, not links, so a figure folder stays self-contained; re-run
to update them (each carries the figlib version it came from).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from figlib import __version__

JS = Path(__file__).resolve().parent / "js"
NAMES = {"scatter": "figlib_scatter.js", "cell": "figlib_cell.js"}


def copy(dest: Path, which: list[str] | None = None) -> list[Path]:
    """Write the helpers (all, or `which` of scatter/cell) into `dest`. Returns the files written."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for key in which or list(NAMES):
        name = NAMES[key]
        text = (JS / name).read_text(encoding="utf-8")
        (dest / name).write_text(f"/* figlib {__version__} */\n{text}", encoding="utf-8")
        out.append(dest / name)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.jslib", description=__doc__.split("\n")[0])
    ap.add_argument("dest", type=Path, help="the figure's folder")
    # no `choices=`: with nargs="*", argparse checks the empty default against them and refuses it
    ap.add_argument("which", nargs="*", help=f"any of {', '.join(sorted(NAMES))} (default: all)")
    a = ap.parse_args(argv)
    bad = [w for w in a.which if w not in NAMES]
    if bad:
        ap.error(f"unknown helper(s) {', '.join(bad)}; choose from {', '.join(sorted(NAMES))}")
    for p in copy(a.dest, a.which):
        print("wrote", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
