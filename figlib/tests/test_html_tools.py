"""figlib.export_png, figlib.jslib, and check_layout's COUNT and LEADER checks."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright")

from figlib import export_png, jslib  # noqa: E402

FIG = """<!doctype html><html><head><meta charset="utf-8"><style>
text { font-family: Calibri, Carlito, sans-serif; font-size: 30px; fill: #0b0b0b; }</style></head>
<body style="margin:0"><svg viewBox="0 0 800 400" width="800" height="400" xmlns="http://www.w3.org/2000/svg">
<rect id="bg" width="800" height="400" fill="#ffffff"/>
<g id="ctx"></g><g id="copies"></g>
<line data-leader="" x1="560" y1="200" x2="700" y2="200" stroke="#52514e" stroke-width="2"/>
<text x="710" y="210">here</text>
</svg>
<script src="figlib_scatter.js"></script><script src="figlib_cell.js"></script>
<script>
  const NS = "http://www.w3.org/2000/svg", rnd = figlibRandom(3);
  const ctx = document.getElementById("ctx"), copies = document.getElementById("copies");
  const avoid = [...figlibCell.mitochondrion(ctx, {x: 200, y: 300, len: 84, w: 32, deg: 20}),
                 ...figlibCell.golgi(ctx, {x: 420, y: 120, facing: -125}),
                 ...figlibCell.er(ctx, {cx: 250, cy: 150, r: 60}),
                 ...figlibCell.chromatin(ctx, {cx: 250, cy: 150, r: 60, rnd}),
                 ...figlibCell.nucleolus(ctx, {x: 260, y: 140, r: 12})];
  const r = figlibScatter(copies, {n: N, r: 10, bbox: [40, 40, 520, 360], inside: (x, y) => LANE,
    avoid, rnd, draw: (x, y) => { const c = document.createElementNS(NS, "circle");
      c.setAttribute("cx", x); c.setAttribute("cy", y); c.setAttribute("r", 10); c.setAttribute("fill", "#2a78d6");
      copies.appendChild(c); }});
</script></body></html>"""


def _fig(tmp_path, n=20, lane="true"):
    jslib.copy(tmp_path)
    html = tmp_path / "f.html"
    html.write_text(FIG.replace("N,", f"{n},").replace("LANE", lane), encoding="utf-8")
    return html


def _check(html):
    r = subprocess.run([sys.executable, "-m", "figlib.check_layout", str(html), "--margin", "0", "--json"],
                       capture_output=True, text=True, cwd=Path(__file__).resolve().parents[2])
    return {f["kind"] for f in json.loads(r.stdout)["fails"]}, r


def test_jslib_copies_versioned_helpers(tmp_path):
    from figlib import __version__
    files = jslib.copy(tmp_path, ["scatter"])
    assert [f.name for f in files] == ["figlib_scatter.js"]
    assert files[0].read_text().startswith(f"/* figlib {__version__} */")


def test_jslib_cli_defaults_to_all_and_refuses_unknown(tmp_path):
    assert jslib.main([str(tmp_path)]) == 0
    assert sorted(f.name for f in tmp_path.iterdir()) == ["figlib_cell.js", "figlib_scatter.js"]
    with pytest.raises(SystemExit):
        jslib.main([str(tmp_path), "nope"])


def test_scatter_count_is_checked(tmp_path, chromium):
    kinds, r = _check(_fig(tmp_path))
    assert "COUNT" not in kinds, r.stdout
    kinds, r = _check(_fig(tmp_path, n=5000))              # far more than fit: some never placed
    assert "COUNT" in kinds


def test_leader_through_artwork_fails_and_a_clear_one_passes(tmp_path, chromium):
    kinds, r = _check(_fig(tmp_path, lane="x < 540"))       # copies kept left of the leader
    assert "LEADER" not in kinds, r.stdout
    html = _fig(tmp_path, n=2, lane="true")
    html.write_text(html.read_text().replace('x1="560" y1="200" x2="700" y2="200"',
                                             'x1="10" y1="300" x2="700" y2="300"'))   # through the mitochondrion
    kinds, r = _check(html)
    assert "LEADER" in kinds and "rect" in r.stdout, r.stdout


def test_export_png_at_scale(tmp_path, chromium):
    from PIL import Image
    html = _fig(tmp_path)
    png = export_png.export_png(html, tmp_path / "f.png", scale=2)
    assert Image.open(png).size == (1600, 800)
    t = export_png.export_png(html, tmp_path / "t.png", scale=1, transparent=True)
    assert Image.open(t).size == (800, 400)
