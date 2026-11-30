"""Split an HTML+SVG figure into per-click layers for a deck built with figlib.outline.

    python -m figlib.layers build fig.html L1 L2 L3    # -> fig_L1.svg, fig_L2.svg, fig_L3.svg
    python -m figlib.layers anim fig.html              # -> fig_<layer>.png ..., fig_anim.json

`build`: panels that appear one per click. The figure groups its content in <g id="L1">,
<g id="L2">, ... and gives its white background rect id="bg". For each layer this exports
<stem>_<Lk>.svg: the page with every OTHER layer removed (and, after the first, the background
too, so layers 2.. are transparent), via a temporary <stem>_<Lk>.html and export_svg. In
the outline: `figure: fig_L1.svg`, then one `build: fig_Lk.svg` per later layer.

`anim`: things that move. The figure puts each moving or appearing object in its own
<g data-layer="id"> and defines

    window.ANIM = {canvas: [w, h], layers: [ids, bottom to top],
                   steps: [click: [phase: [effect]]],      effect = [kind, layer, ms, dx, dy]
                   auto: [phase: [effect]]}                (optional) plays when the slide opens

with kind "in", "out" or "move" (dx, dy in canvas units). This writes one full-canvas PNG per
layer (Chromium at 3x; every layer but the first transparent), the manifest <stem>_anim.json
(`animation:` in the outline), and preview frames <stem>_preview/<k>.png for looking at the
clicks, which no PDF render can show; the last one is the manifest's `final` (outline --handout).

Each layer is drawn as the page shows it at click 0, its own `transform` included (PowerPoint's
motion paths start from there). The previews are worked out from `steps`, as PowerPoint will play
them: a layer whose first effect is "in" starts hidden, "in"/"out" show and hide it, "move" adds
to its offset. So a preview shows what the slide will do, not what the figure's code says.

`window.ANIM_STATE = k => ...` (draw the picture after k clicks) is optional. If the page defines
it, it is called with 0 before the layers are drawn, and then once per click as a cross-check:
every layer is reset first, and a click where its picture differs from the steps' is reported
(warnings, and <stem>_preview/<k>_state.png beside the preview to compare). A layer that has to
change in ways the steps can't express (recolour, new text) needs its own layer.

A figure with one layer and no steps is fine: the slide gets the picture and no animation (a
plain `figure:` with an exported PNG or SVG does the same).

Both outputs are generated: re-run after every edit of the HTML, never edit them. Needs the
`html` extra (Playwright + Chromium). Generalised 2026-11-23 from the generals talk's
make_build_layers / make_anim_layers scripts (wuhrlab admin/generals/slides/py/).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from figlib import export_svg, fonts


def build(html: Path, layers: list[str], *, export: bool = True) -> list[Path]:
    """Write <stem>_<layer>.html for each layer and (by default) export each to SVG.
    Returns the SVGs, or the HTML variants with export=False."""
    src = Path(html).resolve()
    text = src.read_text(encoding="utf-8")
    out = []
    for k, lay in enumerate(layers):
        drop = [la for la in layers if la != lay] + ([] if k == 0 else ["bg"])
        # Removed after the page's own script, including one that waits for fonts: this
        # callback is registered last, so it runs last.
        js = (f"document.fonts.ready.then(() => {json.dumps(drop)}"
              ".forEach(id => document.getElementById(id)?.remove()));")
        note = (f"<!-- GENERATED from {src.name}: layer {lay}{'' if k == 0 else ' only, transparent'}."
                f" Do not edit; regenerate with python -m figlib.layers build. -->")
        variant = src.with_name(f"{src.stem}_{lay}.html")
        variant.write_text(f"{note}\n{text.rstrip()}\n<script>{js}</script>\n", encoding="utf-8")
        if export:
            svg = variant.with_suffix(".svg")
            export_svg.main([str(variant), str(svg)])      # exits with a message on failure
            variant.unlink()                               # intermediate; the HTML source is the record
            out.append(svg)
        else:
            out.append(variant)
    return out


def states(spec: dict) -> list[dict]:
    """Per click k = 0..len(steps), each layer's (visible, dx, dy), as PowerPoint plays `spec`."""
    first = {}
    for phase in (spec.get("auto") or []) + [ph for click in spec["steps"] for ph in click]:
        for e in phase:
            if e[1] not in spec["layers"]:
                raise ValueError(f"effect {e!r} names a layer not in ANIM.layers")
            if e[0] not in ("in", "out", "move", "play"):
                raise ValueError(f"unknown effect kind {e[0]!r} in {e!r}")
            first.setdefault(e[1], e[0])
    cur = {lid: [first.get(lid) != "in", 0.0, 0.0] for lid in spec["layers"]}

    def apply(phases):
        for phase in phases:
            for kind, lid, _ms, *d in phase:
                if kind in ("in", "out"):
                    cur[lid][0] = kind == "in"
                elif kind == "move":
                    cur[lid][1] += d[0]
                    cur[lid][2] += d[1]
    apply(spec.get("auto") or [])
    out = [{k: tuple(v) for k, v in cur.items()}]
    for click in spec["steps"]:
        apply(click)
        out.append({k: tuple(v) for k, v in cur.items()})
    return out


# Show only `ids` (each at its click-0 transform plus an offset), with or without the white page.
_SHOW = """([show, base, keepBg]) => {
    for (const g of document.querySelectorAll('[data-layer]')) {
        const s = show[g.id];
        g.style.display = s ? '' : 'none';
        const t = s ? ((s[0] || s[1]) ? `translate(${s[0]},${s[1]}) ` : '') + (base[g.id] || '') : base[g.id];
        if (t) g.setAttribute('transform', t.trim()); else g.removeAttribute('transform');
    }
    const bg = document.getElementById('bg'); if (bg) bg.style.display = keepBg ? '' : 'none';
    for (const el of [document.documentElement, document.body])
        el.style.background = keepBg ? '#ffffff' : 'transparent';
}"""


def _differs(a: Path, b: Path) -> int:
    """Pixels that differ visibly between two same-size PNGs."""
    import numpy as np
    from PIL import Image
    x = np.asarray(Image.open(a).convert("RGB"), dtype=np.int16)
    y = np.asarray(Image.open(b).convert("RGB"), dtype=np.int16)
    if x.shape != y.shape:
        return x.shape[0] * x.shape[1]
    return int((np.abs(x - y).max(axis=2) > 48).sum())


def anim(html: Path, *, viewport: tuple[int, int] = (1640, 760), wait_ms: int = 700,
         out_dir: Path | None = None) -> Path:
    """Export an animated figure: per-layer PNGs, the manifest, and preview frames. Returns the manifest.
    Outputs go beside the HTML, or in `out_dir`. Layer paths in the manifest are relative to its folder.
    Warns (UserWarning) for each click where the page's ANIM_STATE disagrees with the steps."""
    import warnings
    from playwright.sync_api import sync_playwright
    src = Path(html).resolve()
    out = Path(out_dir).resolve() if out_dir else src.parent
    out.mkdir(parents=True, exist_ok=True)
    prev_dir = out / f"{src.stem}_preview"
    prev_dir.mkdir(exist_ok=True)
    for old in prev_dir.glob("*_state.png"):
        old.unlink()
    disagree = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]}, device_scale_factor=3)
        fonts.use_in_browser(pg)
        pg.goto(src.as_uri())
        pg.wait_for_timeout(wait_ms)
        spec = pg.evaluate("window.ANIM")
        if not spec:
            raise ValueError(f"{src.name} defines no window.ANIM")
        frames = states(spec)
        has_state = pg.evaluate("typeof window.ANIM_STATE === 'function'")
        if has_state:
            pg.evaluate("window.ANIM_STATE(0)")
        base = pg.evaluate("""ids => Object.fromEntries(ids.map(id => {
            const g = document.getElementById(id);
            return [id, g && g.hasAttribute('data-layer') ? (g.getAttribute('transform') || '') : null]; }))""",
                           spec["layers"])
        bad = [lid for lid, t in base.items() if t is None]
        if bad:
            raise ValueError(f"{src.name}: no <g data-layer> with id {', '.join(bad)}")
        svg = pg.query_selector("svg")
        layers = []
        for i, lid in enumerate(spec["layers"]):
            pg.evaluate(_SHOW, [{lid: [0, 0]}, base, i == 0])
            png = out / f"{src.stem}_{lid}.png"
            svg.screenshot(path=str(png), omit_background=i > 0)
            layers.append({"id": lid, "png": png.name})
        for k, frame in enumerate(frames):
            show = {lid: [dx, dy] for lid, (vis, dx, dy) in frame.items() if vis}
            pg.evaluate(_SHOW, [show, base, True])
            svg.screenshot(path=str(prev_dir / f"{k}.png"))
            if has_state:
                pg.evaluate(_SHOW, [{lid: [0, 0] for lid in spec["layers"]}, base, True])   # reset every layer
                pg.evaluate("k => window.ANIM_STATE(k)", k)
                st = prev_dir / f"{k}_state.png"
                svg.screenshot(path=str(st))
                n = _differs(prev_dir / f"{k}.png", st)
                if n > 50:
                    disagree.append((k, n))
                else:
                    st.unlink()
        browser.close()
    for k, n in disagree:
        warnings.warn(f"{src.name}, click {k}: ANIM_STATE({k}) and the steps draw different pictures "
                      f"({n} px; compare {prev_dir.name}/{k}.png, which is what PowerPoint will show, with "
                      f"{prev_dir.name}/{k}_state.png)", stacklevel=2)
    man = out / f"{src.stem}_anim.json"
    final = f"{prev_dir.name}/{len(spec['steps'])}.png"        # the last click: outline --handout shows it
    doc = {"source": src.name, "canvas": spec["canvas"], "layers": layers, "steps": spec["steps"], "final": final}
    if spec.get("auto"):
        doc["auto"] = spec["auto"]
    man.write_text(json.dumps(doc, indent=1) + "\n")
    return man


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.layers", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="one SVG per click layer")
    b.add_argument("html", type=Path)
    b.add_argument("layers", nargs="+", help="layer ids, in click order (the first shows with the slide)")
    a = sub.add_parser("anim", help="layer PNGs + manifest for `animation:`")
    a.add_argument("html", type=Path)
    a.add_argument("-o", "--out-dir", type=Path, help="write outputs here instead of beside the HTML")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        for svg in build(args.html, args.layers):
            print("wrote", svg)
    else:
        man = anim(args.html, out_dir=args.out_dir)
        n = len(json.loads(man.read_text())["steps"])
        print(f"wrote {man} and its layers; previews 0..{n} in {man.parent / (args.html.stem + '_preview')}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
