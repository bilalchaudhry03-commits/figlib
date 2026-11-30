"""HTML+SVG figure -> PNG, the counterpart of export_svg for places that don't take SVG.

    python -m figlib.export_png fig.html fig.png               # 3x, white background
    python -m figlib.export_png fig.html fig.png --scale 4 --transparent

Screenshots the page's first <svg> in headless Chromium at `scale` device pixels per CSS pixel,
with Carlito registered as Calibri before the figure's own script runs (as check_layout and
export_svg do), so the PNG has the deck's letter widths. For a slide, prefer the SVG
(`figure: fig.svg` in an outline; the deck embeds a PNG fallback itself). A PNG is for Slack, a
document, a poster tool, or `figure:` when the SVG export loses something the browser draws.
Needs the `html` extra (Playwright + Chromium).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from figlib import fonts


def export_png(html: Path, png: Path | None = None, *, scale: float = 3, transparent: bool = False,
               viewport: tuple[int, int] = (1700, 1000)) -> Path:
    """Write `html`'s first <svg> as a PNG (default: beside it, same name). Returns the PNG."""
    from playwright.sync_api import sync_playwright
    src = Path(html).resolve()
    out = Path(png) if png else src.with_suffix(".png")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]},
                                device_scale_factor=scale)
        fonts.use_in_browser(page)          # Carlito as 'Calibri', before the figure's script runs
        page.goto(src.as_uri())
        page.wait_for_load_state("networkidle")
        page.evaluate("document.fonts.ready")
        svg = page.query_selector("svg")
        if svg is None:
            browser.close()
            raise ValueError(f"{src.name} has no <svg>")
        if transparent:
            page.evaluate("""() => { for (const el of [document.documentElement, document.body])
                                       el.style.background = 'transparent'; }""")
        svg.screenshot(path=str(out), omit_background=transparent)
        browser.close()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.export_png", description=__doc__.split("\n")[0])
    ap.add_argument("html", type=Path)
    ap.add_argument("png", type=Path, nargs="?", help="default: beside the HTML, .png")
    ap.add_argument("--scale", type=float, default=3, help="device pixels per CSS pixel (default 3)")
    ap.add_argument("--transparent", action="store_true", help="no page background (the figure's own rects stay)")
    a = ap.parse_args(argv)
    print("wrote", export_png(a.html, a.png, scale=a.scale, transparent=a.transparent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
