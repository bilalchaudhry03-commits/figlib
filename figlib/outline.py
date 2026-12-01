"""Build a .pptx from a Markdown outline: the outline is the source, the deck is generated.

    python -m figlib.outline talk.md            # writes talk.pptx beside it (or `out:`)
    python -m figlib.outline --starter mytalk   # a five-slide starter talk to edit
    python -m figlib.outline talk.md --handout  # talk_handout.pptx: animated slides as their final frame

Edit the outline, never the .pptx: a rebuild overwrites it. Ported from the generals-talk
builder (wuhrlab admin/generals/slides/py/20261030_build_generals_deck.py, 2026-11-23); its
later keys (eqpart, dim, `+`, credit, italic runs) were folded in on 2026-11-30.

FORMAT

Optional front matter, before anything else:

    ---
    author: Your Name          (title slide)
    out: talk.pptx             (default: the outline's name, .pptx)
    root: ..                   (folder that `figure:` etc. paths are relative to; default: the outline's)
    logo: assets/shield.png    (content slides, top right; relative to root)
    title_logo: assets/lockup.png
    body_pt: 26                (theme: body text size; also title_pt, rule bottom|band|title, logo_on all|title)
    theme: brand.potx          (a .pptx/.potx, relative to the outline: its accent1 colours the rule, its
                               major/minor Latin fonts set the title/body faces; nothing else is used)
    accent: F58025             (the rule's colour, hex; overrides `theme:`. Default: palette ink_2, 52514E)
    cache: _generated          (PNG fallbacks, equations, Crossref replies; default: _generated beside the .pptx)
    minutes: 15                (target talk length: the build reports notes time against it)
    rules: strict              (default; `relaxed`: 14 pt floor, grey text and `caption:` allowed)
    ---

One block per slide, `### S01 · Title` (main deck) or `### B01 · Title` (backup). Any other
line before the first block is ignored, so the outline can carry its own notes. Titles are
assertions: what the audience should conclude. In titles, bullets, labels, `tag:` and `credit:`,
`*...*` is an italic run (species names: `*X. laevis*`); `\\*` is a literal asterisk. Key lines
under the heading:

    section: title             this block is the title slide (other values are ignored)
    title: none                print no title: the heading still names the slide (navigation, notes,
                               `diff`), and the figure grows into the freed space. Say the title instead
    figure: figs/a.svg         the slide's picture, fitted to the content box
    build: figs/a_L2.svg       (repeatable) a same-size transparent layer over `figure:`, one per click;
                               make them with `python -m figlib.layers build a.html L1 L2 ...`
    +build: figs/a_L3.svg      a leading `+` (on build:, eqpart:, dim:) joins the PREVIOUS click
                               instead of taking a new one
    equation: \\tau = \\dfrac{V}{kA}   mathtext, no $; above the figure. Before `figure:` it shows
                               with the slide, after it it fades in on a click; ` @x=0.25` centres
                               it over that fraction of the figure's width
    derivation: a = b >> = c   (repeatable) equations in a right-hand column, one click per line,
                               ` >> ` splits a line into pieces revealed one click at a time
    eqpart: \\dot{N} =          (repeatable) one piece of a single equation line in a strip at the
                               top of the box, pieces on one baseline. Before `figure:`/`animation:`
                               it shows with the slide; after `figure:` it fades in on a click, at its
                               place among the `build:` lines. Not combinable with `equation:`
    dim: 1,2                   on a click, a white veil fades in over those eqpart pieces (0-based):
                               "these terms are zero here"
    movie: label | a.mp4 | a_poster.png   (repeatable) movies side by side, label above each
    side: figs/b.svg           a figure in an extra column beside the movies
    tag: Expected result       a black-outlined label top right, above the title row (keep that
                               slide's title to one line)
    credit: Credit: A. Person  bottom left, on the footer rule, over the figure
    title_width: 12.67         widen this slide's title box (inches) to keep it on one line
    animation: a_anim.json     moving layers, from `python -m figlib.layers anim a.html`
    - a bullet                 top-level bullets, used only when the slide has no figure/movie
                               (or beside the figure with `layout: split`)
    reveal: bullets            each bullet its own text box, one per click (after any `build:` clicks)
    layout: split              figure left (deck.SPLIT_FIG_FRAC of the width), the `- ` bullets right
    layout: section            a section divider: the title alone, large, vertically centred; footer kept
    layout: statement          the title as one big centred sentence, and nothing else (no footer either)
    layout: full               `figure:` fills the whole slide (fitted, letterboxed if not 16:9): no title,
                               footer, rule or logo; `build:` layers allowed
    grid: a.svg | b.svg        (repeatable) one row of figures per line, every cell the same size
                               (columns = the longest row; shorter rows centred; gap deck.GRID_GAP)
    table: data.csv            a native table: first row the bold header, theme font and ink, numeric
                               columns right-aligned; one line per cell, body size stepping down to the
                               rules' floor (18 pt strict, 14 relaxed); a table that can't fit raises
    alt: A bar chart of ...    the figure's alt text (screen readers; `*...*` dropped). Default: the title. Set on
                               `figure:`, every `grid:` cell and a handout's final frame; build layers,
                               equations and movies keep python-pptx's (their file name)
    cite: 10.1234/example.5678 (repeatable) "Author et al., Journal Year" (one author: "Author, ...", two:
                               "A and B, ...") on one line bottom left in ink, 18 pt, joined by "; ",
                               after `credit:` on the same line (a line too long wraps upward); the
                               content box stops above it. `credit:` alone sits over the figure, as before
    caption: n = 3 embryos     `rules: relaxed` only: 14 pt grey, centred under the figure
    notes:                     everything after this line is speaker notes, verbatim

The deck fails to build on grey or sub-18 pt text (`deck.require_clean`), and the CLI exits 1
on any missing figure or movie, so a placeholder never reaches the room silently. Notes that
contain `[DRAFT]` are listed after the build, and so is any line within 1% of wrapping
(NEAR-WRAP, `deck.near_wraps`): there a render may not match PowerPoint. Wrap checks measure in
Carlito (Calibri's metrics); with any other face (a `theme:` template's) they are unverified, and
the build says so (FONT). Every placed figure is measured as it will be shown: SMALL lists one
whose smallest label falls below 9 pt at its placed size (`figlib.slot`), SIZE? an SVG whose type
size can't be read (text drawn as outlines).

`rules: relaxed` is for a deck that will be read rather than presented (a poster-like handout, a
lab-meeting data dump): the floor drops to 14 pt, grey text is allowed, and `caption:` works.
Under the default rules a `caption:` raises.

Timing: each slide's notes are counted at WPM (130) words a minute; `Report.timing` has every slide,
the CLI prints the main deck's total (backup slides excluded) and, with `minutes:`, the slides with no
notes and any over LONG_SLIDE_MIN (2.5) min. It never fails the build.

Citations are looked up on Crossref (5 s timeout) and cached in the cache folder as JSON. Any failure
(offline, unknown DOI) shows the DOI itself and is listed (CITE, `Report.cite_failed`); it never fails
the build, and after one unreachable call the rest of the build uses the cache only.

Screen readers: a slide's title is a text box, not a title placeholder (figlib uses PowerPoint's
blank layout), so PowerPoint's accessibility checker reports every figlib slide as untitled, and a
`title: none` slide has no title text at all. The slide name (from the heading) and the notes header
carry it, but whether a screen reader announces the slide name has not been checked; a hidden or
off-slide title placeholder was not added because nothing on Argo or CI can verify what PowerPoint
and screen readers do with it.

A PDF of a deck draws every animation layer at once. For a copy to send (a committee pre-read,
Slack), build with `--handout` and render that: each `animation:` slide shows its final frame (the
manifest's `final`, written by `figlib.layers anim`); click-by-click `build:` slides need nothing,
since all layers at once IS their last click. Slides with no final frame are listed.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pptx.util import Inches

from figlib import deck, slot

FIG_FRAC = 0.46               # `derivation:` slides: the figure's share of the content width
DERIV_GAP = Inches(0.3)       # between the figure column and the equations
FRONT_KEYS = {"author", "out", "root", "logo", "title_logo", "body_pt", "title_pt", "rule", "logo_on", "cache",
              "accent", "theme", "minutes", "rules"}
LAYOUTS = ("split", "section", "statement", "full")
WPM = 130                     # speaking rate for timing notes
LONG_SLIDE_MIN = 2.5          # the CLI lists slides whose notes run longer than this
STARTER = Path(__file__).resolve().parent / "starter"


@dataclass
class Report:
    out: Path
    main: int
    backup: int
    missing: list = field(default_factory=list)     # (slide id, path)
    drafts: list = field(default_factory=list)      # slide ids with [DRAFT] in their notes
    stacked: list = field(default_factory=list)     # handout: animated slides with no final frame
    near_wrap: list = field(default_factory=list)   # (slide id, text, width / box) within 1% of wrapping
    timing: list = field(default_factory=list)      # (slide id, seconds): each slide's notes at WPM
    minutes: float | None = None                    # the talk's target length (front matter `minutes:`)
    cite_failed: list = field(default_factory=list)  # (slide id, DOI, why): shown as the DOI itself
    unmeasured_fonts: list = field(default_factory=list)  # theme faces wrap checks can't measure (not Calibri)
    small: list = field(default_factory=list)       # (slide id, message): figure type below 9 pt as placed
    unsized: list = field(default_factory=list)     # (slide id, file): an SVG whose type size couldn't be read

    @property
    def talk_minutes(self) -> float:
        """Main-deck notes at WPM; backup slides (B..) don't count."""
        return sum(sec for sid, sec in self.timing if sid.startswith("S")) / 60


def front_matter(text: str) -> tuple[dict, str]:
    """Split `---` front matter off the top of an outline. Unknown keys raise, so a typo
    can't silently fall back to a default."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta = {}
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return meta, "\n".join(lines[i + 1:])
        if line.strip():
            key, sep, val = line.partition(":")
            if not sep or key.strip() not in FRONT_KEYS:
                raise ValueError(f"front matter line {i + 1}: {line!r} (keys: {sorted(FRONT_KEYS)})")
            meta[key.strip()] = val.strip()
    raise ValueError("front matter opened with --- but never closed")


def parse(text: str) -> list[dict]:
    slides, cur, in_notes = [], None, False
    for line in text.splitlines():
        m = re.match(r"^### (S\d+|B\d+) · (.+)$", line)
        if m:
            md = m.group(2).strip()
            try:
                plain = deck.plain(md)
            except ValueError as e:
                raise ValueError(f"{m.group(1)}: {e}") from None
            # "title" is the plain text (slide name, notes); "title_md" keeps the *...* markup
            cur = {"id": m.group(1), "title": plain, "title_md": md, "bullets": [], "notes": []}
            slides.append(cur)
            in_notes = False
            continue
        if cur is None:
            continue
        if in_notes:
            cur["notes"].append(line)
        elif line.strip() == "notes:":
            in_notes = True
        elif line.startswith("- "):
            cur["bullets"].append(line[2:].strip())
        elif (k := re.match(r"^(\+?)build:\s*(.+)$", line)):
            cur.setdefault("builds", []).append(("fig", k.group(2).strip(), bool(k.group(1))))
        elif (k := re.match(r"^(\+?)eqpart:\s*(.+)$", line)):
            cur.setdefault("eqparts", []).append(k.group(2).strip())
            if "figure" in cur:
                cur.setdefault("builds", []).append(("ep", len(cur["eqparts"]) - 1, bool(k.group(1))))
        elif (k := re.match(r"^(\+?)dim:\s*([0-9, ]+)$", line)):
            idx = [int(x) for x in k.group(2).replace(" ", "").split(",") if x]
            cur.setdefault("builds", []).append(("dim", idx, bool(k.group(1))))
        elif (k := re.match(r"^equation:\s*(.+?)(?:\s+@x=([0-9.]+))?\s*$", line)):
            if "equation" in cur:
                raise ValueError(f"{cur['id']}: one `equation:` per slide")
            cur["equation"] = k.group(1).strip()
            cur["equation_x"] = float(k.group(2)) if k.group(2) else None
            if "figure" in cur:
                cur.setdefault("builds", []).append(("eq", cur["equation"], False))
        elif (k := re.match(r"^derivation:\s*(.+)$", line)):
            parts = [x.strip() for x in k.group(1).split(" >> ")]
            cur.setdefault("derivation", []).append(parts)
            li = len(cur["derivation"]) - 1
            for pi in range(len(parts)):
                cur.setdefault("builds", []).append(("deq", (li, pi), False))
        elif (k := re.match(r"^movie:\s*(.+)$", line)):
            cur.setdefault("movies", []).append([x.strip() for x in k.group(1).split("|")])
        elif (k := re.match(r"^title_width:\s*([0-9.]+)$", line)):
            cur["title_width"] = float(k.group(1))
        elif (k := re.match(r"^animation:\s*(.+)$", line)):
            cur["animation"] = k.group(1).strip()
        elif (k := re.match(r"^tag:\s*(.+)$", line)):
            cur["tag"] = k.group(1).strip()
        elif re.match(r"^title:\s*none\s*$", line):
            cur["no_title"] = True
        elif (k := re.match(r"^credit:\s*(.+)$", line)):
            cur["credit"] = k.group(1).strip()
        elif (k := re.match(r"^grid:\s*(.+)$", line)):
            cur.setdefault("grid", []).append([x.strip() for x in k.group(1).split("|")])
        elif (k := re.match(r"^cite:\s*(.+)$", line)):
            cur.setdefault("cites", []).append(k.group(1).strip())
        elif (k := re.match(r"^(section|figure|side|layout|table|alt|reveal|caption):\s*(.+)$", line)):
            cur[k.group(1)] = k.group(2).strip()
    return slides


def build(outline: Path, out: Path | None = None, *, theme: deck.Theme | None = None,
          author: str | None = None, root: Path | None = None,
          cache_dir: Path | None = None, handout: bool = False) -> Report:
    """Build `outline` into a .pptx and save it. Arguments override the front matter.
    Missing figures/movies are skipped and listed in `Report.missing`; check it. `handout`: animated
    slides as their final frame, written to <out>_handout.pptx unless `out` is given."""
    outline = Path(outline).resolve()
    explicit_out = out is not None
    meta, body = front_matter(outline.read_text(encoding="utf-8-sig"))   # -sig: Windows editors may add a BOM
    here = outline.parent
    root = Path(root) if root is not None else (here / meta["root"]).resolve() if "root" in meta else here
    out = Path(out) if out is not None else (here / meta["out"]).resolve() if "out" in meta else outline.with_suffix(".pptx")
    if handout and not explicit_out:
        out = out.with_name(out.stem + "_handout.pptx")
    cache = Path(cache_dir) if cache_dir is not None else (here / meta["cache"]).resolve() if "cache" in meta \
        else out.parent / "_generated"
    author = author if author is not None else meta.get("author", "")
    rules = meta.get("rules", "strict")
    if rules not in ("strict", "relaxed"):
        raise ValueError(f"front matter rules: {rules!r} (strict or relaxed)")
    minutes = float(meta["minutes"]) if "minutes" in meta else None
    missing, stacked, cite_failed, small, unsized = [], [], [], [], []

    def sized(sid, pic, path):
        """The type size `pic` shows `path` at: below the floor -> SMALL; an SVG we can't read -> unsized."""
        if (m := slot.check_placed(pic, path)):
            small.append((sid, m))
        elif Path(path).suffix == ".svg" and slot.min_effective_pt(path, pic.width) is None:
            unsized.append((sid, Path(path).name))
        return pic
    if theme is None:
        opts = {}
        if "theme" in meta:
            tpl = (here / meta["theme"]).resolve()
            if not tpl.exists():
                raise FileNotFoundError(f"front matter theme: {tpl} does not exist")
            opts.update(deck.template_theme(tpl))
        logos = {k: root / meta[k] for k in ("logo", "title_logo") if k in meta}
        missing += [(k, meta[k]) for k, p in logos.items() if not p.exists()]   # slot shows; build fails
        opts.update({k: int(meta[k]) for k in ("body_pt", "title_pt") if k in meta})
        opts.update({k: meta[k] for k in ("rule", "logo_on") if k in meta})
        if "accent" in meta:
            if not re.fullmatch(r"#?[0-9A-Fa-f]{6}", meta["accent"]):
                raise ValueError(f"front matter accent: {meta['accent']!r} (6 hex digits, e.g. F58025)")
            opts["accent"] = meta["accent"].lstrip("#").upper()
        theme = deck.Theme(**logos, **opts)
    floor = deck.RELAXED_MIN_PT if rules == "relaxed" else deck.MIN_BODY_PT
    online = True               # after one unreachable Crossref call, the rest use the cache only

    def cite_text(sid, doi):
        nonlocal online
        try:
            return deck.citation(doi, cache, online=online).replace("*", "\\*")
        except OSError as e:
            online = False
            cite_failed.append((sid, doi, str(e)))
        except Exception as e:      # noqa: BLE001 -- unknown DOI, odd record: show the DOI, never fail
            cite_failed.append((sid, doi, f"{type(e).__name__}: {e}"))
        return doi.replace("*", "\\*")

    slides = parse(body)
    prs = deck.new_presentation()
    for s in slides:
        try:
            _check_slide(s, rules)
        except ValueError as e:
            raise ValueError(f"{s['id']}: {e}") from None
        notes = "\n".join(s["notes"]).strip()
        layout = s.get("layout")
        alt = deck.plain(s["alt"]) if "alt" in s else s["title"]
        name = f"{s['id']} — {s['title']}"
        if s.get("section") == "title":
            slide = deck.title_slide(prs, theme, s["title_md"], author, name=s["id"])
        elif layout == "section":
            slide = deck.section_slide(prs, theme, s["title_md"], str(len(prs.slides) + 1), name=name)
        elif layout == "statement":
            slide = deck.statement_slide(prs, theme, s["title_md"], name=name)
        else:
            footer = str(len(prs.slides) + 1)
            if layout == "full":
                slide, box = deck.full_slide(prs, name=name)
            else:
                slide, box = deck.content_slide(prs, theme, s["title_md"], footer, name=name,
                                                show_title=not s.get("no_title"))
            if "title_width" in s and not s.get("no_title"):
                next(sh for sh in slide.shapes if sh.name == deck.TITLE_NAME).width = Inches(s["title_width"])
            if "tag" in s:
                tb = deck.tag(slide, theme, s["tag"])
                if s.get("no_title"):           # no title row to sit above: keep the figure below the tag
                    top = tb.top + tb.height + Inches(0.1)
                    box = (box[0], top, box[2], box[1] + box[3] - top)
            cites = [cite_text(s["id"], d) for d in s.get("cites", [])]
            credit_line = "; ".join(([s["credit"]] if "credit" in s else []) + cites)
            if cites:                           # a citation line spans the slide: keep the content above it
                top = deck.credit_top(theme, deck.credit_height(credit_line, deck.CITE_W))
                box = (box[0], box[1], box[2], min(box[1] + box[3], top) - box[1])
            text_box = None
            if layout == "split":
                box, text_box = deck.split_boxes(box)
            clicks = []         # one list of shapes per click; a `+` line joins the previous click
            if "movies" in s:
                # Equal columns, one per movie (+ one for `side:`); each label sits above its movie
                # in ink at body size: it names the condition compared, so it is content, not caption.
                left, top, w, h = box
                cols = s["movies"] + ([["", s["side"], None]] if "side" in s else [])
                gap = Inches(0.4)
                cw = int((w - gap * (len(cols) - 1)) / len(cols))
                lab_h = Inches(0.55)
                for j, (label, path, poster) in enumerate(cols):
                    x = left + j * (cw + gap)
                    if label:
                        deck.text(slide, (x, top, cw, lab_h), label, theme, bold=True,
                                  align=deck.PP_ALIGN.CENTER)
                    cell = (x, top + lab_h, cw, h - lab_h)
                    src = root / path
                    if not src.exists() or (poster and not (root / poster).exists()):
                        missing.append((s["id"], path))
                    elif poster:
                        deck.add_movie(slide, src, root / poster, cell)
                    else:
                        sized(s["id"], deck.add_figure(slide, src, cell, cache), src)
            elif "animation" in s:
                if "eqparts" in s:          # an equation strip above the animation, with the slide
                    _, box = deck.add_equation_strip(slide, s["eqparts"], box, cache)
                man_path = root / s["animation"]
                man = json.loads(man_path.read_text())

                def at(p):
                    # root-relative (older manifests), else beside the manifest (figlib.layers anim)
                    return root / p if (root / p).exists() else man_path.parent / p
                final = at(man["final"]) if man.get("final") else None
                if handout and final is not None and final.exists():
                    deck.set_alt(deck.add_figure(slide, final, box, cache), alt)     # the last click, flat
                    man = {"layers": []}
                elif handout:
                    stacked.append(s["id"])
                pics = {}
                for lay in man["layers"]:
                    # a layer is a PNG, or an MP4 with its poster; both fit `box` the same way
                    srcs = [lay["mp4"], lay["poster"]] if "mp4" in lay else [lay["png"]]
                    if not all(at(p).exists() for p in srcs):
                        missing.extend((s["id"], p) for p in srcs if not at(p).exists())
                    elif "mp4" in lay:
                        pics[lay["id"]] = deck.add_movie(slide, at(lay["mp4"]), at(lay["poster"]), box)
                    else:
                        pics[lay["id"]] = deck.add_figure(slide, at(lay["png"]), box, cache)
                if man["layers"] and len(pics) == len(man["layers"]):
                    emu = next(iter(pics.values())).width / man["canvas"][0]     # EMU per canvas unit

                    def conv(click):
                        return [[(e[0], pics[e[1]], e[2])
                                 + ((round(e[3] * emu), round(e[4] * emu)) if e[0] == "move" else ())
                                 for e in ph] for ph in click]
                    deck.animate(slide, [conv(c) for c in man["steps"]],
                                 slide_w=prs.slide_width, slide_h=prs.slide_height,
                                 auto=conv(man["auto"]) if man.get("auto") else None,
                                 loop=[pics[la["id"]] for la in man["layers"] if la.get("loop")])
            elif "figure" in s:
                eq, deqs = None, []
                if "equation" in s and "derivation" in s:
                    raise ValueError(f"{s['id']}: `equation:` and `derivation:` on one slide")
                if "equation" in s:
                    eq, box = deck.add_equation(slide, s["equation"], box, cache)
                eps = []
                if "eqparts" in s:
                    eps, box = deck.add_equation_strip(slide, s["eqparts"], box, cache)
                if "derivation" in s:
                    left, top, w, h = box
                    fw = int(w * FIG_FRAC)
                    deqs = deck.add_equation_column(slide, s["derivation"],
                                                    (left + fw + DERIV_GAP, top, w - fw - DERIV_GAP, h),
                                                    cache)
                    box = (left, top, fw, h)
                if "caption" in s:              # its lines come off the bottom of the figure's box
                    box = (box[0], box[1], box[2], box[3] - deck.caption_height(s["caption"], box[2]))
                eq_box = box if eq is None else (box[0], eq.top, box[2], box[1] + box[3] - eq.top)
                fig = root / s["figure"]
                if fig.exists():
                    figpic = sized(s["id"], deck.add_figure(slide, fig, box, cache), fig)
                    deck.set_alt(figpic, alt)
                    if eq is not None and s.get("equation_x") is not None:
                        x = figpic.left + s["equation_x"] * figpic.width - eq.width / 2
                        eq.left = int(min(max(x, eq_box[0]), eq_box[0] + eq_box[2] - eq.width))
                    if "caption" in s:
                        deck.caption(slide, theme, s["caption"], figpic, box)
                else:
                    missing.append((s["id"], s["figure"]))
                for kind, b, join in s.get("builds", []):
                    if kind == "eq":
                        shapes = [eq]
                    elif kind == "deq":
                        shapes = [deqs[b[0]][b[1]]]
                    elif kind == "ep":
                        shapes = [eps[b]]
                    elif kind == "dim":
                        shapes = [deck.veil(slide, [eps[i] for i in run]) for run in _runs_of(b)]
                    elif (root / b).exists():
                        shapes = [sized(s["id"], deck.add_figure(slide, root / b, box, cache), root / b)]
                    else:
                        missing.append((s["id"], b))
                        continue
                    if join and clicks:
                        clicks[-1].extend(shapes)
                    else:
                        clicks.append(shapes)
            elif "grid" in s:
                cells = deck.grid_cells(box, [len(row) for row in s["grid"]])
                for row, row_boxes in zip(s["grid"], cells):
                    for path, cell in zip(row, row_boxes):
                        if (root / path).exists():
                            deck.set_alt(sized(s["id"], deck.add_figure(slide, root / path, cell, cache),
                                               root / path), alt)
                        else:
                            missing.append((s["id"], path))
            elif "table" in s:
                src = root / s["table"]
                if src.exists():
                    with open(src, newline="", encoding="utf-8-sig") as f:
                        rows = [r for r in csv.reader(f) if any(c.strip() for c in r)]
                    try:
                        deck.add_table(slide, box, rows, theme, min_pt=floor)
                    except ValueError as e:
                        raise ValueError(f"{s['id']}: {s['table']}: {e}") from None
                else:
                    missing.append((s["id"], s["table"]))
            if s["bullets"] and (text_box is not None or not any(
                    k in s for k in ("movies", "animation", "figure", "grid", "table"))):
                if s.get("reveal") == "bullets":
                    clicks += [[tb] for tb in deck.bullet_stack(slide, text_box or box, s["bullets"], theme)]
                else:
                    deck.bullets(slide, text_box or box, s["bullets"], theme)
            if credit_line:                     # one line: the credit, then the citations
                deck.credit(slide, theme, credit_line, width=deck.CITE_W if cites else deck.CREDIT_W)
            if all(len(c) == 1 for c in clicks):
                deck.build_on_click(slide, [c[0] for c in clicks], dur_ms=100)
            else:               # several fades on one click
                deck.animate(slide, [[[("in", shp, 100) for shp in c]] for c in clicks],
                             slide_w=prs.slide_width, slide_h=prs.slide_height)
        deck.set_notes(slide, f"{s['id']} — {s['title']}\n\n{notes}")

    deck.require_clean(prs, min_pt=floor, grey_ok=rules == "relaxed")
    near = [(slides[i]["id"], text, r) for i, text, r in deck.near_wraps(prs)]
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    n_main = sum(s["id"].startswith("S") for s in slides)
    return Report(out=out, main=n_main, backup=len(slides) - n_main, missing=missing,
                  drafts=[s["id"] for s in slides if "[DRAFT]" in "\n".join(s["notes"])], stacked=stacked,
                  near_wrap=near, minutes=minutes, cite_failed=cite_failed, small=small, unsized=unsized,
                  timing=[(s["id"], len("\n".join(s["notes"]).split()) / WPM * 60) for s in slides],
                  unmeasured_fonts=[f for f in dict.fromkeys((theme.heading_font, theme.font)) if f != "Calibri"])


# outline key for each parsed field, for error messages
_KEY = {"figure": "figure:", "grid": "grid:", "table": "table:", "movies": "movie:", "animation": "animation:",
        "bullets": "- bullets", "equation": "equation:", "derivation": "derivation:", "eqparts": "eqpart:",
        "builds": "build:", "tag": "tag:", "credit": "credit:", "cites": "cite:", "caption": "caption:",
        "alt": "alt:", "side": "side:", "title_width": "title_width:", "no_title": "title: none",
        "reveal": "reveal:"}


def _check_slide(s: dict, rules: str = "strict") -> None:
    """Raise on what would otherwise fail deep in the build, or be dropped silently."""
    for text in s["bullets"] + [s.get("tag", ""), s.get("credit", ""), s.get("caption", ""), s.get("alt", "")] \
            + [m[0] for m in s.get("movies", [])]:
        deck.runs(text)                                  # an unclosed * or a ** raises here
    if "eqparts" in s and "figure" not in s and "animation" not in s:
        raise ValueError("`eqpart:` needs a `figure:` or `animation:` on the slide")
    n = len(s.get("eqparts", []))
    for kind, b, _ in s.get("builds", []):
        if kind == "dim" and any(not 0 <= i < n for i in b):
            raise ValueError(f"`dim:` {b} names a piece outside the {n} `eqpart:` lines (0-based)")
    if "equation" in s and "eqparts" in s:
        raise ValueError("`equation:` and `eqpart:` on one slide")
    has = [k for k in _KEY if s.get(k)]
    layout = s.get("layout")
    if layout is not None and layout not in LAYOUTS:
        raise ValueError(f"`layout: {layout}` (layouts: {', '.join(LAYOUTS)})")
    if layout in ("section", "statement") and has:
        raise ValueError(f"`layout: {layout}` shows the title alone; it has {', '.join(_KEY[k] for k in has)}")
    if layout == "full":
        extra = [k for k in has if k not in ("figure", "builds", "alt", "no_title")]
        if "figure" not in s or extra:
            raise ValueError("`layout: full` is one `figure:` (+ `build:` layers, `alt:`) and nothing else"
                             + (f"; it has {', '.join(_KEY[k] for k in extra)}" if extra else ""))
        if any(kind != "fig" for kind, _, _ in s.get("builds", [])):
            raise ValueError("`layout: full` takes `build:` layers only, not equations or `dim:`")
    if layout == "split":
        if "figure" not in s or not s["bullets"]:
            raise ValueError("`layout: split` needs a `figure:` and `- ` bullets")
        if extra := [k for k in ("derivation", "movies", "animation", "grid", "table") if s.get(k)]:
            raise ValueError(f"`layout: split` can't hold {', '.join(_KEY[k] for k in extra)}")
    content = [k for k in ("figure", "grid", "table", "movies", "animation") if s.get(k)]
    if len(content) > 1 and set(content) & {"grid", "table"}:
        raise ValueError(f"one of {', '.join(_KEY[k] for k in content)} per slide")
    if s["bullets"] and set(content) & {"grid", "table"}:
        raise ValueError("bullets show only beside `figure:` (`layout: split`) or alone, not with a grid or table")
    if "reveal" in s and (s["reveal"] != "bullets" or not s["bullets"]):
        raise ValueError(f"`reveal: {s['reveal']}`: the only reveal is `reveal: bullets`, on a slide with `- ` bullets")
    if "caption" in s:
        if rules != "relaxed":
            raise ValueError("`caption:` is grey secondary text, which the default rules forbid: say it, put it "
                             "in the notes, or set `rules: relaxed` in the front matter")
        if "figure" not in s:
            raise ValueError("`caption:` goes under a `figure:`")


def _runs_of(idx: list[int]) -> list[list[int]]:
    """[1, 2, 4] -> [[1, 2], [4]]: one veil per contiguous run of equation pieces."""
    runs: list[list[int]] = []
    for i in sorted(idx):
        if runs and i == runs[-1][-1] + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def starter(dest: Path) -> Path:
    """Copy the starter talk (outline, figure script, schematic, figures) into `dest`, a new or
    empty folder. Returns the outline's path."""
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError(f"{dest} is not empty; give a new folder for the starter talk")
    shutil.copytree(STARTER, dest, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.png", "_generated", "*.pptx", "*_render"))
    return dest / "talk.md"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.outline", description=__doc__.split("\n")[0])
    ap.add_argument("outline", type=Path, nargs="?")
    ap.add_argument("-o", "--out", type=Path, help="output .pptx (overrides front matter `out:`)")
    ap.add_argument("--handout", action="store_true",
                    help="animated slides as their final frame, for a PDF to send (writes <name>_handout.pptx)")
    ap.add_argument("--starter", type=Path, metavar="DIR",
                    help="copy a five-slide starter talk into DIR (new or empty) instead of building")
    ap.add_argument("--from", dest="from_deck", type=Path, metavar="DECK",
                    help="import an existing .pptx into an outline instead of building: OUTLINE is then the "
                         "folder to write (default <deck>_outline); see figlib.importer")
    a = ap.parse_args(argv)
    if a.from_deck:
        from figlib import importer
        return importer.main([str(a.from_deck)] + (["-o", str(a.outline)] if a.outline else []))
    if a.starter:
        print(f"wrote the starter talk: {starter(a.starter)}  (build it: python -m figlib.outline {a.starter / 'talk.md'})")
        return 0
    if a.outline is None:
        ap.error("give an outline to build, or --starter DIR")
    r = build(a.outline, a.out, handout=a.handout)
    print(f"wrote {r.out}: {r.main} main + {r.backup} backup slides")
    if r.drafts:
        print(f"  [DRAFT] flagged in notes: {', '.join(r.drafts)}")
    if r.stacked:
        print(f"  handout: no final frame for {', '.join(r.stacked)} -- these still show every layer at once"
              " (re-run python -m figlib.layers anim on their figures)")
    for sid, text, ratio in r.near_wrap:
        print(f"  NEAR-WRAP {sid}: {text[:60]!r} is {abs(ratio - 1) * 100:.1f}% from wrapping"
              " -- renders can disagree with PowerPoint here; shorten it or check in PowerPoint")
    for sid, m in r.small:
        print(f"  SMALL {sid}: {m} -- redraw it for its slot (figlib.slot) or give it more room")
    if r.unsized:
        print(f"  SIZE? no readable type size: {', '.join(f'{sid} {f}' for sid, f in r.unsized)}"
              " (text drawn as outlines; save matplotlib figures with figlib.slot.save to record it)")
    for face in r.unmeasured_fonts:
        print(f"  FONT {face}: wrap checks (NEAR-WRAP, reveal stacking, table fit) measure in Carlito, i.e."
              f" Calibri's metrics, so they are unverified for {face}")
    target = f" (target {r.minutes:g} min)" if r.minutes is not None else ""
    print(f"  timing: {r.talk_minutes:.1f} min of main-deck notes at {WPM} wpm{target}")
    if r.minutes is not None:
        if silent := [sid for sid, sec in r.timing if sec == 0]:
            print(f"  no notes: {', '.join(silent)}")
        for sid, sec in r.timing:
            if sec > LONG_SLIDE_MIN * 60:
                print(f"  LONG {sid}: {sec / 60:.1f} min of notes (over {LONG_SLIDE_MIN:g})")
    for sid, doi, why in r.cite_failed:
        print(f"  CITE {sid}: {doi} shown as the DOI ({why})")
    for sid, f in r.missing:
        print(f"  MISSING {sid}: {f}")
    return 1 if r.missing else 0


if __name__ == "__main__":
    sys.exit(main())
