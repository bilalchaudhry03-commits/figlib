"""Check a built deck from its geometry, without rendering it: what a reviewer would catch at a glance.

    python -m figlib.qa talk.pptx            # one line per finding; exit 1 on any
    findings = qa.check("talk.pptx")         # [Finding(slide, name, check, detail)]

Run it after every build, before rendering: it costs a second and needs no LibreOffice. Each check
has a named threshold below; they were tuned on a 27-slide figlib deck (generals talk, 2026-12-01).

    OVERLAP   a picture or movie over a text box (the title, a tag, bullets, a movie label).
              The credit line is exempt: `deck.credit` puts it over the figure on purpose.
    LOST      a picture filling < LOST_FILL of the box it was fitted into: a tall figure in a wide
              box, a figure with a lot of empty canvas around a small plot. The box is the slide's
              free area minus whatever sits above, below or beside the picture (an equation strip,
              a derivation column, the other movies), so a figure in its own column isn't penalised
              for the column. Natural-size equations are not checked; build layers count once.
    TITLE     a title that wraps to TITLE_MAX_LINES or more lines and doesn't fit its box (measured
              in Carlito, word by word, as `deck.near_wraps` does), or that runs under a `tag:`
              label (deck.tag: a tagged title must stay on one line).
    WORDY     more than MAX_WORDS words of text on the slide besides the title (bullets, labels, a
              tag; not the footer): say it, or move it to the speaker notes. The title is left out
              because an assertion title is a sentence by design; with it, a three-aim overview
              slide (12 + 35 words) tripped the check.
    COLOUR    a colour in an embedded SVG figure within NEAR_MISS_DE of a registry colour without
              being it (`palette`'s near-miss rule, over hex and rgb() colours): it reads as the same
              blue and isn't, so a deck drifts into near-identical blues. Neutrals are skipped.

What it can't see: anything inside a picture (type size, collisions: that's figcheck/check_layout),
and how a renderer actually wraps a line within 1% of the edge (NEAR-WRAP, from the outline build).

    qa.keep_previous(out_pptx, cache_dir)    # before a rebuild overwrites the deck, so
                                             # `python -m figlib.render --changed-since` can diff it
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from figlib import palette

OVERLAP_MIN_IN = 0.05       # both sides of the shared area: edges that merely touch aren't an overlap
LOST_FILL = 0.40            # picture area / its box. A square figure in the full 12.33 x 5.3 in box
                            # fills 43% and passes; a 3:4 portrait one fills 32%, and a square one under
                            # an equation strip 36%: those read as lost
FIGURE_SHARE = 0.5          # a picture smaller than this share of the slide's largest is an equation/inset
TITLE_MAX_LINES = 3         # content titles are sized for two lines
LINE_EM = 1.2               # PowerPoint's single line spacing for Calibri, in ems
MAX_WORDS = 40
NEAR_MISS_DE = 3.0          # palette.scan_schematic_literals' default
CONTENT_GAP_IN = 0.2        # deck.content_slide: free area starts this far below the title box
FOOTER_GAP_IN = 0.1         # ... and ends this far above the footer rule
MARGIN_IN = 0.5

EMU_IN = 914400
# Chrome and decorations: never content. The credit sits over the figure by design.
CHROME = {"logo", "logo-slot", "figlib-footer", "figlib-veil"}
EXEMPT_OVER = {"figlib-credit"}
TAG = "figlib-tag"


@dataclass(frozen=True)
class Finding:
    slide: int          # 1-based, as in the deck
    name: str           # the slide's name ("S04 — Title"), for finding it in the outline
    check: str          # OVERLAP | LOST | TITLE | WORDY | COLOUR
    detail: str

    def __str__(self):
        return f"slide {self.slide} ({self.name[:50]})  {self.check:<8} {self.detail}"


def _box(sh):
    return (sh.left, sh.top, sh.left + sh.width, sh.top + sh.height)


def _inter(a, b):
    """Width and height of the shared area of two boxes, in inches (<= 0 when apart)."""
    return ((min(a[2], b[2]) - max(a[0], b[0])) / EMU_IN, (min(a[3], b[3]) - max(a[1], b[1])) / EMU_IN)


def _is_picture(sh) -> bool:
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    return sh.shape_type in (MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.MEDIA) and sh.name not in CHROME


def _has_text(sh) -> bool:
    return sh.has_text_frame and bool(sh.text_frame.text.strip())


def _slide_name(slide) -> str:
    from pptx.oxml.ns import qn
    return slide._element.find(qn("p:cSld")).get("name") or ""


# --------------------------------------------------------------------------- text measurement

def _lines(sh) -> list[tuple[int, float, float]]:
    """Wrap a text box as PowerPoint does, word by word in Carlito: [(paragraph, line width pt, size pt)]."""
    from pptx.util import Emu
    from figlib import deck
    tf = sh.text_frame
    box = Emu(sh.width - (tf.margin_left or 0) - (tf.margin_right or 0)).pt
    faces, out = {}, []
    for k, para in enumerate(tf.paragraphs):
        runs = [r for r in para.runs if r.text]
        if not runs:
            continue
        pt = (runs[0].font.size or para.font.size)
        pt = pt.pt if pt else 18.0
        keys = [(bool(r.font.bold), bool(r.font.italic)) for r in runs for _ in r.text]
        text = "".join(r.text for r in runs)

        def width(a, b):
            total = 0.0
            while a < b:
                j = a
                while j < b and keys[j] == keys[a]:
                    j += 1
                if keys[a] not in faces:
                    faces[keys[a]] = deck._measure(*keys[a])
                total += faces[keys[a]](text[a:j], pt)
                a = j
            return total
        spans, pos = [], 0
        for w in text.split(" "):
            spans.append((pos, pos + len(w)))
            pos += len(w) + 1
        start, end = spans[0]
        for ws, we in spans[1:]:
            if width(start, we) > box:
                out.append((k, width(start, end), pt))
                start = ws
            end = we
        out.append((k, width(start, end), pt))
    return out


# --------------------------------------------------------------------------- checks

def _overlaps(slide, pics, texts):
    out = []
    for t in texts:
        if t.name in EXEMPT_OVER:
            continue
        hit = [p for p in pics if min(_inter(_box(p), _box(t))) > OVERLAP_MIN_IN]
        if hit:
            out.append(f"{hit[0].name}{f' (+{len(hit) - 1} more)' if len(hit) > 1 else ''} covers "
                       f"text box {t.name!r}: {t.text_frame.text.strip()[:40]!r}")
    return out


def _free_area(slide, title):
    """The area deck.content_slide leaves for content, read back from the chrome on the slide."""
    from pptx.util import Inches
    from figlib import deck
    W, H = deck.SLIDE_W, deck.SLIDE_H
    top = Inches(MARGIN_IN)
    bottom = H - Inches(MARGIN_IN)
    for sh in slide.shapes:
        if sh.top is None or _is_picture(sh) or sh.name in EXEMPT_OVER or sh.name == "figlib-veil":
            continue
        b = sh.top + sh.height
        if (title is not None and sh.shape_id == title.shape_id) or (sh.name == TAG and title is None) \
                or (not _has_text(sh) and b < Inches(2.2)):           # the title, a lone tag, an accent rule
            top = max(top, b + Inches(CONTENT_GAP_IN if sh.name != TAG else FOOTER_GAP_IN))
        elif sh.top > H * 0.85 and (sh.name in CHROME or not _has_text(sh)):   # footer, rule, band, logo
            bottom = min(bottom, sh.top - Inches(FOOTER_GAP_IN))
    return (Inches(MARGIN_IN), top, W - Inches(MARGIN_IN), bottom)


def _lost(slide, title, pics, texts):
    """One finding per distinct box among the slide's figures (build layers share one)."""
    if not pics:
        return []
    free = _free_area(slide, title)
    groups: dict[tuple, list] = {}
    for p in pics:
        groups.setdefault(tuple(round(v / EMU_IN, 2) for v in _box(p)), []).append(p)
    area = {g: (g[2] - g[0]) * (g[3] - g[1]) for g in groups}
    biggest = max(area.values())
    content = [t for t in texts if t.name not in EXEMPT_OVER and t.name != TAG
               and (title is None or t.shape_id != title.shape_id)]
    out = []
    for g, members in groups.items():
        if area[g] < FIGURE_SHARE * biggest:
            continue
        gb = _box(members[0])
        l, t, r, b = free
        for o in [p for p in pics if p not in members] + content:
            ob = _box(o)
            if min(_inter(gb, ob)) > 0:
                continue
            if ob[3] <= gb[1]:
                t = max(t, ob[3])
            elif ob[1] >= gb[3]:
                b = min(b, ob[1])
            elif ob[2] <= gb[0]:
                l = max(l, ob[2])
            elif ob[0] >= gb[2]:
                r = min(r, ob[0])
        if r <= l or b <= t:
            continue
        fill = (gb[2] - gb[0]) * (gb[3] - gb[1]) / ((r - l) * (b - t))
        if fill < LOST_FILL:
            out.append(f"{members[0].name} fills {fill:.0%} of its {(r - l) / EMU_IN:.1f} x {(b - t) / EMU_IN:.1f} in "
                       f"box (< {LOST_FILL:.0%}): re-export it closer to the box's shape, or crop its empty canvas")
    return out


def _title(slide, title, tag):
    if title is None or not _has_text(title):
        return []
    lines = _lines(title)
    out = []
    if lines:
        pt = max(p for _, _, p in lines)
        fits = len(lines) * LINE_EM * pt <= title.height / 12700        # EMU -> pt
        if len(lines) >= TITLE_MAX_LINES and not fits:
            out.append(f"title wraps to {len(lines)} lines and overflows its box: shorten it, or `title_width:`")
    if tag is not None and len(lines) >= 2:
        first_right = title.left + lines[0][1] * 12700
        if first_right > tag.left:
            out.append(f"title wraps to {len(lines)} lines and its first line runs under the "
                       f"{tag.text_frame.text.strip()!r} tag: keep a tagged title to one line")
    return out


def _words(texts) -> int:
    return sum(1 for t in texts for w in t.text_frame.text.split() if re.search(r"\w", w))


# --------------------------------------------------------------------------- colours

_HEX6 = re.compile(r"#([0-9a-fA-F]{6})\b")
_HEX3 = re.compile(r"#([0-9a-fA-F]{3})\b(?![0-9a-fA-F])")
_RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")


def svg_colours(text: str) -> set[str]:
    """Every #rrggbb, #rgb and rgb()/rgba() colour in SVG text, as lowercase #rrggbb.
    export_svg bakes computed styles, which Chromium writes as rgb(); matplotlib writes hex."""
    out = {"#" + m.lower() for m in _HEX6.findall(text)}
    out |= {"#" + "".join(c * 2 for c in m.lower()) for m in _HEX3.findall(text)}
    out |= {"#%02x%02x%02x" % tuple(min(255, int(v)) for v in m) for m in _RGB.findall(text)}
    return out


def _registry() -> dict[str, str]:
    """{hex: names} that a figure colour may equal: palette's tokens (as palette.scan_schematic_literals
    uses), every SERIES slot (charts draw from it directly), and the deck's own ink/muted/accent, which
    figlib writes into every equation SVG; without them figlib would flag its own output."""
    from figlib import deck
    reg = {h: "/".join(n) for h, n in palette.all_tokens().items()}
    for i, h in enumerate(palette.SERIES):
        reg.setdefault(h.lower(), f"SERIES[{i}]")
    for name in ("INK", "MUTED", "PRINCETON_ORANGE"):
        reg.setdefault("#" + getattr(deck, name).lower(), f"deck.{name}")
    return reg


def near_misses(colours, registry=None, de: float = NEAR_MISS_DE) -> list[tuple[str, str, str, float]]:
    """[(colour, registry hex, names, dE)] for chromatic colours within `de` of a registry colour but
    not equal to any. palette.scan_schematic_literals' rule, applied to colours rather than a file."""
    reg = registry or _registry()
    chromatic = [h for h in reg if palette.oklch(h)[1] >= palette.NEUTRAL_CHROMA]
    out = []
    for c in sorted(set(colours)):
        if c in reg or palette.oklch(c)[1] < palette.NEUTRAL_CHROMA:
            continue
        best = min(((palette.delta_e(c, h), h) for h in chromatic), default=None)
        if best and best[0] < de:
            out.append((c, best[1], reg[best[1]], best[0]))
    return out


def _svg_parts(slide, pics):
    """(picture name, part) for each picture carrying an SVG."""
    from figlib import deck
    from pptx.oxml.ns import qn
    for p in pics:
        el = p._element.find(f".//{{{deck.NS_ASVG}}}svgBlip")
        if el is not None:
            rel = slide.part.rels.get(el.get(qn("r:embed")))
            if rel is not None and not rel.is_external:
                yield p.name, rel.target_part


# --------------------------------------------------------------------------- driver

def check(pptx) -> list[Finding]:
    """Every finding in the deck, in slide order. Empty = clean."""
    from pptx import Presentation
    from figlib import deck
    reg = _registry()
    out: list[Finding] = []
    for i, slide in enumerate(Presentation(str(pptx)).slides, 1):
        name = _slide_name(slide)

        def add(kind, detail):
            out.append(Finding(i, name, kind, detail))
        shapes = [sh for sh in slide.shapes if sh.left is not None]
        pics = [sh for sh in shapes if _is_picture(sh)]
        texts = [sh for sh in shapes if _has_text(sh) and sh.name not in CHROME]
        title = deck._title_shape(slide)
        tag = next((sh for sh in texts if sh.name == TAG), None)
        for d in _overlaps(slide, pics, texts):
            add("OVERLAP", d)
        for d in _lost(slide, title, pics, texts):
            add("LOST", d)
        for d in _title(slide, title, tag):
            add("TITLE", d)
        n = _words([t for t in texts if title is None or t.shape_id != title.shape_id])
        if n > MAX_WORDS:
            add("WORDY", f"{n} words of slide text (> {MAX_WORDS}): say it, or move it to the notes")
        # Once per colour per slide: every build layer is its own SVG part, often sharing a colour
        # (one generals slide stacks 46 layers).
        where: dict[str, list[str]] = {}
        for pic, part in _svg_parts(slide, pics):
            for c in svg_colours(part.blob.decode("utf-8", "replace")):
                where.setdefault(c, []).append(pic)
        for c, h, names, de in near_misses(where, reg):
            more = f" (+{len(where[c]) - 1} more)" if len(where[c]) > 1 else ""
            add("COLOUR", f"{where[c][0]}{more}: {c} is {de:.1f} from {names} ({h}) without being it: "
                          "use the registry colour")
    return out


def keep_previous(out_pptx, cache_dir) -> Path | None:
    """Copy the deck at `out_pptx`, if one exists, to `<cache_dir>/previous.pptx` before a rebuild
    overwrites it, so `render --changed-since` can render only what the rebuild changed. Returns
    the copy, or None on a first build. One generation only: two builds between renders lose the
    first build's changes from the comparison (render everything, or pass an older deck, then)."""
    out_pptx = Path(out_pptx)
    if not out_pptx.exists():
        return None
    dest = Path(cache_dir) / "previous.pptx"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_pptx, dest)
    return dest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.qa", description=__doc__.split("\n")[0])
    ap.add_argument("pptx", type=Path)
    a = ap.parse_args(argv)
    found = check(a.pptx)
    for f in found:
        print(f)
    print(f"{len(found)} finding{'s' if len(found) != 1 else ''} in {a.pptx.name}" if found
          else f"{a.pptx.name}: clean")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
