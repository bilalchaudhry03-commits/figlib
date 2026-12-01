"""Slide slots: draw a figure at the size it will be shown, and check the type size it ends up at.

A figure drawn at one size and fitted into a slide box is scaled, and so is every label in it: a
9 pt tick label on a 10 in wide figure placed 5 in wide is shown at 4.5 pt, and nothing in the
figure's own lint says so (figcheck and check_layout fit to the whole 13.333 x 7.5 in slide, not
to the box under a title). Two halves:

    from figlib import slot
    slot.size("half")                       # (w_in, h_in) of a slot, from deck's own geometry
    fig = slot.figure("half")               # a matplotlib Figure exactly that size
    ...                                     # so 9 pt in the script is 9 pt on the slide
    slot.save(fig, "out/a.svg", "out/a.png")    # records design width + smallest font size

    slot.min_effective_pt("a.svg", placed_width_emu)   # -> (pt, detail) | None
    slot.check_placed(pic, "a.svg")                    # -> "a.svg: smallest label 7.4 pt ..." | None

    python -m figlib.slot                   # the slot sizes
    python -m figlib.slot a.svg b.svg --slot half      # each figure's smallest label, fitted there

Slots (`KINDS`): "full" is the box under a title (`deck.content_slide`), "notitle" the box when
the title is hidden (`show_title=False`), "half" and "third" equal columns of "full" with
`GAP_IN` between them. All four come from building a throwaway slide with `deck`, so they follow
the theme (`rule="title"` and `rule="band"` move the box) and any change to deck's geometry.
`deck` needs the `deck` extra (python-pptx); it is imported only when a size is asked for.

How the effective size is found, per file:
- SVG with real `<text>` (export_svg output; matplotlib with `svg.fonttype="none"`; Illustrator):
  each text element's font size in user units -- from inline `style`, then `<style>` class or
  element rules, then the `font-size` attribute, then the parent, as the CSS cascade orders them --
  times any scaling `transform` on it or its ancestors, times placed width / viewBox width (the
  same pt-per-unit check_layout uses; with no viewBox, user units are px of `width`). Only class
  and bare element selectors are read from `<style>`: enough for export_svg (which bakes computed
  sizes into attributes) and Illustrator's `.st8 { font-size: 9.9px }` exports.
- SVG whose text is outlined paths (matplotlib's default `svg.fonttype="path"`, equations): the
  file can't say how big its letters are. If `save` wrote it, the `<metadata id="figlib-size">`
  record gives the smallest font size and the width it was drawn at; otherwise the answer is None,
  meaning unknown, not fine. Live text wins over the record: an SVG edited after `save` (say in
  Illustrator) keeps a stale record but its text is current.
- PNG: only the `figlib-size` text chunk `save` writes; None without it.

Outlined text that `save` didn't write is invisible to this check, so any answer from a mixed file
is the smallest of the text it can see: an upper bound on the true smallest.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

KINDS = ("full", "notitle", "half", "third")

#: Between columns of a split slot; the same 0.4 in outline's movie columns use.
GAP_IN = 0.4

#: Projected type below this is unreadable from the back of a room.
FLOOR_PT = 9.0

META_ID = "figlib-size"
EMU_PER_IN = 914400
EMU_PER_PT = 12700


# --------------------------------------------------------------------------- slot sizes

@lru_cache(maxsize=None)
def _box(theme, show_title: bool) -> tuple[int, int]:
    from figlib import deck
    _, (_, _, w, h) = deck.content_slide(deck.new_presentation(), theme, "slot",
                                         show_title=show_title)
    return int(w), int(h)


def size(kind: str = "full", theme=None) -> tuple[float, float]:
    """(width, height) in inches of slot `kind` on a content slide in `theme` (deck.Theme())."""
    if kind not in KINDS:
        raise ValueError(f"slot {kind!r}: expected one of {', '.join(KINDS)}")
    from figlib import deck
    w, h = _box(theme or deck.Theme(), kind != "notitle")
    n = {"half": 2, "third": 3}.get(kind, 1)
    w = int((w - GAP_IN * EMU_PER_IN * (n - 1)) / n)      # as outline splits its columns
    return w / EMU_PER_IN, h / EMU_PER_IN


def figure(kind: str = "full", theme=None, **kw):
    """A pyplot Figure exactly the size of slot `kind`, so font sizes in the script are slide pt.
    `kw` goes to `plt.figure` (e.g. layout="constrained")."""
    import matplotlib.pyplot as plt
    return plt.figure(figsize=size(kind, theme), **kw)


def save(fig, *paths, **savefig_kw) -> list[Path]:
    """Save `fig` to each path (format from its suffix) with a `figlib-size` record of the width it
    was drawn at and its smallest font size, so the build can tell what size it is shown at.

    Never with a tight bbox: that changes the canvas the slot was sized for. Returns the paths."""
    from figlib import figcheck
    import matplotlib
    if savefig_kw.get("bbox_inches") is not None:
        raise ValueError("slot.save: no bbox_inches -- a tight bbox resizes the figure off its slot")
    sizes = [t.get_fontsize() for t, _ in figcheck._texts(fig)]
    record = json.dumps({"width_in": round(float(fig.get_size_inches()[0]), 4),
                         "min_pt": round(min(sizes), 3) if sizes else None})
    out = []
    for p in map(Path, paths):
        p.parent.mkdir(parents=True, exist_ok=True)
        ext = p.suffix.lower()
        # bbox_inches=None means "use rcParams", so a style that sets savefig.bbox: tight would
        # still resize the canvas; pin it.
        with matplotlib.rc_context({"savefig.bbox": "standard"}):
            fig.savefig(p, **({"metadata": {META_ID: record}} if ext == ".png" else {}), **savefig_kw)
        if ext == ".svg":
            # A <metadata> of our own beside matplotlib's RDF one, as export_svg stamps provenance.
            text = p.read_text(encoding="utf-8")
            text = re.sub(r"(<svg\b[^>]*>)",
                          lambda m: f'{m.group(1)}<metadata id="{META_ID}">{record}</metadata>',
                          text, count=1)
            p.write_text(text, encoding="utf-8")
        out.append(p)
    return out


# --------------------------------------------------------------------------- reading a file

_UNIT_PX = {"px": 1.0, "": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54,
            "mm": 9.6 / 2.54}
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_HIDDEN = {"defs", "symbol", "clipPath", "mask", "marker", "pattern", "metadata", "title",
           "desc", "style", "script"}


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _length_px(v: str | None) -> float | None:
    """An SVG width/height in CSS px; None for a percentage or nothing."""
    m = re.fullmatch(rf"\s*({_NUM})\s*(px|pt|pc|in|cm|mm)?\s*", v or "")
    return float(m.group(1)) * _UNIT_PX[m.group(2) or ""] if m else None


def _font_size(v: str, parent: float) -> float | None:
    """A CSS font-size in user units, relative units against `parent`; None if unreadable."""
    m = re.fullmatch(rf"\s*({_NUM})\s*(px|pt|pc|in|cm|mm|em|%)?\s*(?:!important)?\s*", v)
    if not m:
        return None
    n, unit = float(m.group(1)), m.group(2) or ""
    return n * parent if unit == "em" else n * parent / 100 if unit == "%" else n * _UNIT_PX[unit]


def _decl_size(decls: str) -> str | None:
    """The font size a declaration block sets (font-size, else the `font` shorthand), last wins."""
    size = None
    for prop, val in re.findall(r"([\w-]+)\s*:\s*([^;]+)", decls):
        if prop == "font-size":
            size = val
        elif prop == "font":       # "bold 10px/1.2 Arial": the size is the length before the family
            m = re.search(rf"(?<![\w.]){_NUM}(?:px|pt|pc|in|cm|mm|em|%)", val)
            size = m.group(0) if m else size
    return size


def _css(root) -> tuple[dict, dict]:
    """font-size by class and by element name from every <style> block, in document order."""
    by_class, by_tag = {}, {}
    css = " ".join(el.text or "" for el in root.iter() if _local(el.tag) == "style")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for selectors, decls in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        v = _decl_size(decls)
        if v is None:
            continue
        for sel in selectors.split(","):
            sel = sel.strip()
            if re.fullmatch(r"\.[\w-]+", sel):
                by_class[sel[1:]] = v
            elif re.fullmatch(r"[\w-]+", sel):
                by_tag[sel] = v
    return by_class, by_tag


def _scale(transform: str | None) -> float:
    """Linear scale of a transform list: sqrt|det|, the factor check_layout applies to type."""
    det = 1.0
    for fn, args in re.findall(r"(\w+)\s*\(([^)]*)\)", transform or ""):
        a = [float(x) for x in re.findall(_NUM, args)]
        if fn == "scale" and a:
            det *= a[0] * (a[1] if len(a) > 1 else a[0])
        elif fn == "matrix" and len(a) >= 4:
            det *= a[0] * a[3] - a[1] * a[2]
    return math.sqrt(abs(det))


def _svg_texts(root) -> list[tuple[float, str]]:
    """(font size x transform scale, text) per rendered <text>, in user units."""
    by_class, by_tag = _css(root)
    out = []

    def walk(el, parent_size, k, text_el, acc):
        tag = _local(el.tag)
        style = el.get("style") or ""
        if tag in _HIDDEN or el.get("display") == "none" or re.search(r"display\s*:\s*none", style):
            return
        v = _decl_size(style)                                           # inline style
        if v is None:                                                   # then a stylesheet rule
            v = next((by_class[c] for c in reversed((el.get("class") or "").split())
                      if c in by_class), by_tag.get(tag))
        if v is None:
            v = el.get("font-size")                                     # then the attribute
        fs = (_font_size(v, parent_size) if v else None) or parent_size
        k *= _scale(el.get("transform"))
        if tag == "text" and text_el is None:
            text_el, acc = el, []
            out_i = len(out)
            out.append(None)
        if text_el is not None and ((el.text or "").strip()
                                    or any((c.tail or "").strip() for c in el)):
            acc.append(fs * k)
        for c in el:
            walk(c, fs, k, text_el, acc)
        if tag == "text" and text_el is el:
            label = " ".join("".join(el.itertext()).split())
            out[out_i] = (min(acc), label) if acc else None

    walk(root, 16.0, 1.0, None, None)                                   # CSS medium = 16 px
    return [t for t in out if t is not None]


def _svg_geometry(root) -> tuple[float | None, float | None, float | None]:
    """(viewBox width, viewBox height, intrinsic aspect h/w), any of them None if absent."""
    vb = [float(x) for x in re.findall(_NUM, root.get("viewBox") or "")]
    vbw, vbh = (vb[2], vb[3]) if len(vb) == 4 and vb[2] > 0 and vb[3] > 0 else (None, None)
    w, h = _length_px(root.get("width")), _length_px(root.get("height"))
    aspect = h / w if w and h else vbh / vbw if vbw else None
    if vbw is None and w:
        vbw, vbh = w, h                     # no viewBox: one user unit is one px of the width
    return vbw, vbh, aspect


def _record(path: Path, root=None) -> dict | None:
    """The `figlib-size` record `save` wrote, from an SVG <metadata> or a PNG text chunk."""
    try:
        if root is not None:
            el = next((e for e in root.iter() if e.get("id") == META_ID), None)
            raw = el.text if el is not None else None
        else:
            from PIL import Image
            with Image.open(path) as im:
                raw = getattr(im, "text", {}).get(META_ID)
        rec = json.loads(raw) if raw else None
    except (OSError, ValueError):
        return None
    return rec if rec and rec.get("min_pt") and rec.get("width_in") else None


def _sizes(path, placed_width_emu) -> tuple[list[tuple[float, str]], str] | None:
    """([(effective pt, label)], how it was measured), or None when the file can't say."""
    path = Path(path)
    placed_pt = placed_width_emu / EMU_PER_PT
    root = None
    if path.suffix.lower() == ".svg":
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            return None
        texts = _svg_texts(root)
        vbw, vbh, aspect = _svg_geometry(root)
        if texts and vbw:
            # preserveAspectRatio "meet": the viewBox fits inside the picture, so the tighter axis
            # sets pt per unit. The picture keeps the SVG's own aspect (deck._fit).
            per_unit = placed_pt / vbw
            if aspect and vbh:
                per_unit = min(per_unit, placed_pt * aspect / vbh)
            return ([(fs * per_unit, label) for fs, label in texts],
                    f"{len(texts)} text elements at {per_unit:.4g} pt/unit")
    elif path.suffix.lower() != ".png":
        return None
    rec = _record(path, root)
    if rec is None:
        return None
    shown_in = placed_width_emu / EMU_PER_IN
    pt = rec["min_pt"] * shown_in / rec["width_in"]
    return ([(pt, "smallest label")],
            f"drawn {rec['min_pt']:g} pt at {rec['width_in']:.2f} in, shown at {shown_in:.2f} in")


def _below(pt: float, floor_pt: float) -> bool:
    """Below the floor at the one decimal reported. A slot-sized figure is placed a hair small
    (the PNG's whole-pixel height shifts its aspect by up to ~0.1%), so a 9 pt label comes out
    at 8.99 pt; that is not a legibility difference, and printing it as "9.0 pt" while flagging
    it would contradict itself."""
    return round(pt, 1) < floor_pt


def min_effective_pt(path, placed_width_emu) -> tuple[float, str] | None:
    """Smallest type in `path` once placed `placed_width_emu` wide: (pt, detail), or None when the
    file can't say (outlined text with no `save` record; a PNG without one). See the module doc."""
    r = _sizes(path, placed_width_emu)
    if r is None:
        return None
    sizes, how = r
    pt, label = min(sizes)
    return pt, f"{label[:40]!r}: {how}"


def check_placed(pic, path, floor_pt: float = FLOOR_PT) -> str | None:
    """A message when `pic` (a placed picture; `.width` in EMU, as deck.add_figure returns) shows
    `path`'s type below `floor_pt`; None when it doesn't, or when the size can't be known."""
    r = _sizes(path, pic.width)
    if r is None:
        return None
    sizes, how = r
    low = sorted(s for s in sizes if _below(s[0], floor_pt))
    if not low:
        return None
    pt, label = low[0]
    if len(sizes) == 1:
        return f"{Path(path).name}: smallest label {pt:.1f} pt ({how})"
    return (f"{Path(path).name}: smallest label {pt:.1f} pt ({label[:30]!r}); "
            f"{len(low)} of {len(sizes)} below {floor_pt:g} pt")


def fitted_width_emu(path, kind: str = "full", theme=None) -> int | None:
    """The width `path` gets when fitted into slot `kind`, as deck.add_figure fits it."""
    path = Path(path)
    if path.suffix.lower() == ".svg":
        aspect = _svg_geometry(ET.parse(path).getroot())[2]
    else:
        from PIL import Image
        with Image.open(path) as im:
            aspect = im.height / im.width
    if not aspect:
        return None
    w, h = size(kind, theme)
    return int(min(w, h / aspect) * EMU_PER_IN)


# --------------------------------------------------------------------------- command line

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.slot",
                                 description="Slot sizes, or each figure's smallest label in a slot.")
    ap.add_argument("figures", nargs="*", type=Path)
    ap.add_argument("--slot", default="full", choices=KINDS)
    ap.add_argument("--floor", type=float, default=FLOOR_PT)
    a = ap.parse_args(argv)
    if not a.figures:
        for k in KINDS:
            print(f"{k:8s} {size(k)[0]:.3f} x {size(k)[1]:.3f} in")
        return 0
    bad = 0
    for f in a.figures:
        w = fitted_width_emu(f, a.slot)
        r = min_effective_pt(f, w) if w else None
        if r is None:
            print(f"{f.name}: unknown -- no live text and no {META_ID} record")
            continue
        bad += _below(r[0], a.floor)
        print(f"{f.name}: {r[0]:.1f} pt in {a.slot} ({w / EMU_PER_IN:.2f} in wide) -- {r[1]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
