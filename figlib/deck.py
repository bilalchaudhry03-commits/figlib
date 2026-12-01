"""Build .pptx decks: SVG figures with PNG fallback, equations, MP4 movies, a house template, and a linter.

Each talk keeps its own content and a short build script; this holds the reusable parts.
Slides are title + main content only: there is no subtitle parameter, and `require_clean(prs)`
fails the build on non-footer text that is grey or under 18 pt. The one exception is opt-in:
`caption` draws grey 14 pt text, for decks linted with `require_clean(prs, min_pt=RELAXED_MIN_PT,
grey_ok=True)` (an outline's `rules: relaxed`).

Layouts beyond `title_slide` / `content_slide`: `section_slide`, `statement_slide`, `full_slide`;
`split_boxes` and `grid_cells` cut a content box; `add_table`, `bullet_stack` (bullets to reveal one
per click), `citation` (Crossref), `set_alt`, `template_theme` (accent and fonts from a .pptx/.potx).

Slide text (titles, bullets, `text`, `tag`, `credit`) takes `*...*` for an italic run, e.g. species
names: "Import in *X. laevis* eggs". `\\*` is a literal asterisk; an unclosed `*` raises.

    python -m figlib.deck diff built.pptx edited.pptx    # what was changed by hand in PowerPoint
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from figlib.palette import ROLE

SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
NS_ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"

# Exact EMU, not Inches(13.333): the decimal is 305 EMU short of a true 13-1/3 in.
SLIDE_W, SLIDE_H = Emu(12192000), Emu(6858000)
FALLBACK_PX_WIDTH = 2400

TITLE_NAME = "figlib-title"     # the content/title slide's title box, so `diff` and builders can find it
FOOTER_NAME = "figlib-footer"   # the one shape lint_deck lets be small and grey; matched by
                                # name, not position, so a caption can't pass by sitting low
MIN_BODY_PT = 18                # slide text floor; figures have their own (9pt) via figcheck
NEAR_WRAP_TOL = 0.01            # PowerPoint and LibreOffice disagree on lines 0.6-0.8% past the box (2026-11-23)

INK = "1A242E"
MUTED = "5A6673"                # footer only
# Sampled from the official shield file (PU_mark.svg). No longer the default: pass accent=.
PRINCETON_ORANGE = "F58025"
# The default accent: the palette's secondary ink, so an unbranded deck carries no institution's colour.
NEUTRAL_ACCENT = ROLE["ink_2"].lstrip("#").upper()


# --------------------------------------------------------------------------- template

@dataclass(frozen=True)
class Theme:
    """Slide chrome. Everything a template varies lives here; slides never set colour.

    `rule`: where the accent line goes -- "bottom" (thin full-width rule above the
    footer), "band" (thick bottom band with the footer reversed out in white), or
    "title" (short accent under each title, thin rule at the bottom).
    `accent`: the rule's colour, hex without '#'. Default NEUTRAL_ACCENT (the palette's ink_2 grey);
    `template_theme(path)` reads one from a PowerPoint template.
    `font`: body face; `title_font`: titles (a template's "major" font), None = `font`. Wrap checks
    (`near_wraps`, table fitting) measure in Carlito, i.e. Calibri's metrics, whatever face is named.
    `logo`: path to the shield image, or None to leave the slot empty.
    `title_logo`: a wider lockup (shield + wordmark) for the title slide only, top-left;
    None falls back to `logo` in the top-right slot.
    `logo_on`: "all" | "title" -- whether content slides carry the shield.
    """
    name: str = "A"
    rule: str = "bottom"
    accent: str = NEUTRAL_ACCENT
    ink: str = INK
    font: str = "Calibri"
    title_font: str | None = None
    title_pt: int = 30
    body_pt: int = 22
    logo: Path | None = None
    title_logo: Path | None = None
    logo_on: str = "all"

    @property
    def heading_font(self) -> str:
        return self.title_font or self.font


def template_theme(path) -> dict:
    """Theme keyword arguments read from a PowerPoint template (.pptx or .potx): `accent` from the
    theme's accent1, `title_font` / `font` from its major / minor Latin fonts. Keys the theme doesn't
    set are left out, so `Theme(**template_theme(p))` keeps figlib's defaults for them.

    Reads ppt/theme/theme1.xml, the first slide master's theme in any file PowerPoint writes. Only
    these three values are taken: figlib draws its own chrome, so the template's layouts, backgrounds
    and placeholders are not used."""
    import zipfile
    from lxml import etree
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("ppt/theme/theme1.xml")
    except (zipfile.BadZipFile, KeyError) as e:
        raise ValueError(f"{path}: not a PowerPoint template with a theme ({e})") from None
    root, ns = etree.fromstring(xml), {"a": NS_A}
    out = {}
    acc = root.find(".//a:clrScheme/a:accent1", ns)
    if acc is not None:
        srgb, sys_ = acc.find("a:srgbClr", ns), acc.find("a:sysClr", ns)
        val = srgb.get("val") if srgb is not None else sys_.get("lastClr") if sys_ is not None else None
        if val:
            out["accent"] = val.upper()
    for key, tag in (("title_font", "majorFont"), ("font", "minorFont")):
        latin = root.find(f".//a:fontScheme/a:{tag}/a:latin", ns)
        if latin is not None and latin.get("typeface"):
            out[key] = latin.get("typeface")
    return out


def _rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h)


def new_presentation() -> Presentation:
    """A blank 16:9 deck at PowerPoint's own 13.333 x 7.5 in."""
    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    # The default template's stale type="screen4x3" makes PowerPoint report 4:3 in
    # Page Setup while rendering 16:9.
    prs._element.find(qn("p:sldSz")).attrib.pop("type", None)
    return prs


def _blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def _rect(slide, x, y, w, h, color):
    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
    shp.fill.solid()
    shp.fill.fore_color.rgb = _rgb(color)
    shp.line.fill.background()
    shp.shadow.inherit = False
    return shp


def runs(text: str) -> list[tuple[str, bool]]:
    """Split `*...*` markup into [(text, italic)]. `\\*` is a literal asterisk. An unclosed `*`
    raises, so a stray one can't italicise the rest of a line silently."""
    if "**" in text.replace("\\*", ""):
        raise ValueError(f"** in {text!r}: bold runs aren't supported (titles are bold already); "
                         "*...* is italic, \\* a literal asterisk")
    out, buf, ital, i = [], [], False, 0
    while i < len(text):
        if text.startswith("\\*", i):
            buf.append("*")
            i += 2
            continue
        if text[i] == "*":
            if buf:
                out.append(("".join(buf), ital))
                buf = []
            ital = not ital
        else:
            buf.append(text[i])
        i += 1
    if ital:
        raise ValueError(f"unclosed * in {text!r} (write \\* for a literal asterisk)")
    if buf:
        out.append(("".join(buf), ital))
    return out


def plain(text: str) -> str:
    """`text` with its `*...*` markup removed."""
    return "".join(t for t, _ in runs(text))


def _text(slide, box, text, *, pt, color, bold=False, font="Calibri",
          align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, name=None, markup=False):
    tb = slide.shapes.add_textbox(*box)
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = 0
    lines = text if isinstance(text, list) else [text]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        for seg, ital in (runs(line) if markup else [(line, False)]) or [("", False)]:
            r = p.add_run()
            r.text = seg
            r.font.size, r.font.bold, r.font.name = Pt(pt), bold, font
            r.font.color.rgb = _rgb(color)
            if ital:
                r.font.italic = True
    return tb


def _logo(slide, theme: Theme, x, y, h, *, path=None, align="right"):
    """Place the shield (or `path`); an outlined placeholder box when a logo is set but its file
    doesn't exist yet; nothing when no logo is set.
    `x` is the right edge for align="right", the left edge for align="left"."""
    path = path or theme.logo
    if not path:
        return
    if path and Path(path).exists():
        pic = slide.shapes.add_picture(str(path), x, y, height=h)
        if align == "right":
            pic.left = x - pic.width
        pic.name = "logo"
        return
    w = int(h * 0.82)
    box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x - w, y, w, h)
    box.fill.background()
    box.line.color.rgb = _rgb("B0B0B0")
    box.line.dash_style = 4
    box.name = "logo-slot"


def _chrome(slide, theme: Theme, footer: str, *, is_title: bool):
    """Orange rule/band, footer, shield. Returns the bottom of the usable area (EMU)."""
    W, H = SLIDE_W, SLIDE_H
    m = Inches(0.5)
    show_logo = theme.logo_on == "all" or is_title
    if theme.rule == "band":
        band_h = Inches(0.42)
        _rect(slide, 0, H - band_h, W, band_h, theme.accent)
        if footer:
            _text(slide, (m, H - band_h, Inches(8), band_h), footer, pt=11,
                  color="FFFFFF", font=theme.font, anchor=MSO_ANCHOR.MIDDLE, name=FOOTER_NAME)
        if show_logo:  # inside the band, so it never competes with the figure area
            _logo(slide, theme, W - m, H - band_h + Inches(0.05), band_h - Inches(0.1))
        return H - band_h - Inches(0.15)
    rule_y = H - Inches(0.5)
    _rect(slide, 0 if theme.rule == "bottom" else m, rule_y,
          W if theme.rule == "bottom" else W - 2 * m, Pt(3 if theme.rule == "bottom" else 1.5),
          theme.accent)
    if footer:
        _text(slide, (m, rule_y + Inches(0.1), Inches(8), Inches(0.3)), footer, pt=11,
              color=MUTED, font=theme.font, name=FOOTER_NAME)
    if show_logo:
        _logo(slide, theme, W - m, rule_y + Inches(0.06), Inches(0.38))
    return rule_y - Inches(0.1)


def title_slide(prs, theme: Theme, title: str, author: str, *, name: str = "Title"):
    """Title + presenter. Deliberately no subtitle, date or affiliation line: those are
    the grey secondary text the house rule forbids -- say them, or put them in notes."""
    s = _blank(prs)
    W, H = SLIDE_W, SLIDE_H
    m = Inches(0.9)
    if theme.rule == "title":
        _rect(s, m, Inches(2.45), Inches(1.6), Pt(5), theme.accent)
    elif theme.rule == "band":
        _rect(s, 0, H - Inches(0.42), W, Inches(0.42), theme.accent)
    else:
        _rect(s, 0, H - Inches(0.5), W, Pt(3), theme.accent)
    _text(s, (m, Inches(2.6), W - 2 * m - Inches(2), Inches(2.2)), title, pt=40, bold=True,
          color=theme.ink, font=theme.heading_font, anchor=MSO_ANCHOR.TOP, name=TITLE_NAME, markup=True)
    _text(s, (m, Inches(4.9), W - 2 * m, Inches(0.5)), author, pt=24,
          color=theme.ink, font=theme.font)
    if theme.title_logo and Path(theme.title_logo).exists():
        _logo(s, theme, m, Inches(0.75), Inches(0.95), path=theme.title_logo, align="left")
    else:
        _logo(s, theme, W - m, Inches(0.7), Inches(1.6))
    set_slide_name(s, name)
    return s


def content_slide(prs, theme: Theme, title: str, footer: str = "", *, name: str | None = None,
                  show_title: bool = True):
    """Title + chrome; returns (slide, box) where box is the free area below the title.

    `show_title=False` prints no title: `title` still names the slide (PowerPoint's navigation, the
    notes header, `diff`), and the box starts at the top margin, so a figure fitted to it grows into
    the space. For a slide whose picture says it all; the title is then said, not shown."""
    s = _blank(prs)
    W = SLIDE_W
    m = Inches(0.5)
    if not show_title:
        bottom = _chrome(s, theme, footer, is_title=False)
        set_slide_name(s, name or plain(title))
        return s, (m, m, W - 2 * m, bottom - m)
    # Sized for a two-line title at title_pt, since assertion titles often wrap.
    _text(s, (m, Inches(0.3), W - 2 * m - Inches(0.6), Inches(1.1)), title, pt=theme.title_pt,
          bold=True, color=theme.ink, font=theme.heading_font, anchor=MSO_ANCHOR.MIDDLE, name=TITLE_NAME,
          markup=True)
    top = Inches(1.6)
    if theme.rule == "title":
        _rect(s, m, Inches(1.47), Inches(1.2), Pt(3), theme.accent)
        top = Inches(1.7)
    bottom = _chrome(s, theme, footer, is_title=False)
    set_slide_name(s, name or plain(title))
    return s, (m, top, W - 2 * m, bottom - top)


def bullets(slide, box, items: list[str], theme: Theme):
    """Top-level bullets only. No `level` argument: sub-bullets are secondary text."""
    tb = _text(slide, box, [f"•  {b}" for b in items], pt=theme.body_pt,
               color=theme.ink, font=theme.font, markup=True)
    for p in tb.text_frame.paragraphs:
        p.space_after = Pt(10)
    return tb


def text(slide, box, text: str | list[str], theme: Theme, *, pt: int | None = None, bold: bool = False,
         align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, name: str | None = None):
    """A text box in the theme's ink and font (default size: body). One paragraph per list item,
    `*...*` for italic runs. There is no colour argument, and a size under MIN_BODY_PT raises:
    this is main content, never a caption."""
    pt = theme.body_pt if pt is None else pt
    if pt < MIN_BODY_PT:
        raise ValueError(f"{pt} pt is below the {MIN_BODY_PT} pt slide floor; say it, or put it in the notes")
    return _text(slide, box, text, pt=pt, bold=bold, color=theme.ink, font=theme.font,
                 align=align, anchor=anchor, name=name, markup=True)


TAG_W, TAG_H = Inches(2.0), Inches(0.4)


def tag(slide, theme: Theme, label: str):
    """A black-outlined label (e.g. "Expected result") in the top-right corner, above the title row,
    so it costs the figure no room. A one-line title clears it; a title that wraps to two lines
    reaches ~0.45 in and would touch it, so keep tagged titles to one line."""
    tb = _text(slide, (SLIDE_W - Inches(0.5) - TAG_W, Inches(0.12), TAG_W, TAG_H), label, pt=18,
               color=theme.ink, font=theme.font, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
               name="figlib-tag", markup=True)
    tb.line.color.rgb, tb.line.width = _rgb(theme.ink), Pt(1.25)
    return tb


CREDIT_H, CREDIT_W = Inches(0.4), Inches(6)
CITE_W = SLIDE_W - Inches(0.6)      # a citation line: from the credit's left edge to the right margin


def credit_height(line: str, width=CREDIT_W) -> int:
    """CREDIT_H for a line that fits `width`; one line height (LINE_EM) more per extra wrapped line."""
    return CREDIT_H + (text_lines(line, 18, width) - 1) * int(Pt(18 * LINE_EM))


def credit_top(theme: Theme, height: int = CREDIT_H) -> int:
    """Top of the credit line's box (`height` from `credit_height`): keep a figure above this to keep
    it out from under the line."""
    return SLIDE_H - (Inches(0.42) if theme.rule == "band" else Inches(0.5)) - height


def credit(slide, theme: Theme, line: str, *, width=CREDIT_W):
    """A credit line ("Credit: A. Person") in ink at 18 pt, bottom left, standing on the footer rule
    (or band). Add it after the figure so it sits on top. A line too long for `width` grows upward,
    a line at a time, rather than wrapping onto the rule."""
    h = credit_height(line, width)
    return _text(slide, (Inches(0.1), credit_top(theme, h), width, h), line, pt=18,
                 color=theme.ink, font=theme.font, name="figlib-credit", markup=True)


# --------------------------------------------------------------------------- layouts
# Geometry is named so other sizes (e.g. a figure script's target slot) can be derived from it.
# Content box (content_slide, titled, rule "bottom"): (0.5, 1.6) in, 12.33 x 5.30 in.

SPLIT_FIG_FRAC = 0.58           # `split`: the figure's share of the content box width (left column)
SPLIT_GAP = Inches(0.4)         # between the figure and the bullets
GRID_GAP = Inches(0.3)          # between `grid` cells, both ways
SECTION_PT = 40                 # a section divider's title (= the title slide's)
STATEMENT_PT = 36               # a statement slide's sentence
STATEMENT_MARGIN = Inches(1.0)


def split_boxes(box) -> tuple:
    """(figure box, text box): the content box cut into a left figure column (SPLIT_FIG_FRAC of the
    width) and a right text column, SPLIT_GAP apart. Both keep the full height."""
    left, top, w, h = box
    fw = int(w * SPLIT_FIG_FRAC)
    return (left, top, fw, h), (left + fw + SPLIT_GAP, top, w - fw - SPLIT_GAP, h)


def grid_cells(box, counts: list[int]) -> list[list[tuple]]:
    """Equal cells for a grid of figures: `counts` is cells per row, top to bottom. Every cell is the
    same size (columns = the longest row, GRID_GAP apart); a shorter row is centred. Returns one list
    of (left, top, width, height) per row."""
    left, top, w, h = box
    cols, rows = max(counts), len(counts)
    cw, ch = int((w - GRID_GAP * (cols - 1)) / cols), int((h - GRID_GAP * (rows - 1)) / rows)
    out = []
    for r, n in enumerate(counts):
        x0 = left + (cols - n) * (cw + GRID_GAP) // 2
        out.append([(x0 + c * (cw + GRID_GAP), top + r * (ch + GRID_GAP), cw, ch) for c in range(n)])
    return out


def section_slide(prs, theme: Theme, title: str, footer: str = "", *, name: str | None = None):
    """A section divider: the title alone, large and vertically centred, with the usual rule,
    footer and logo."""
    s = _blank(prs)
    m = Inches(0.9)
    bottom = _chrome(s, theme, footer, is_title=False)
    _text(s, (m, Inches(0.5), SLIDE_W - 2 * m, bottom - Inches(0.5)), title, pt=SECTION_PT, bold=True,
          color=theme.ink, font=theme.heading_font, anchor=MSO_ANCHOR.MIDDLE, name=TITLE_NAME, markup=True)
    set_slide_name(s, name or plain(title))
    return s


def statement_slide(prs, theme: Theme, sentence: str, *, name: str | None = None):
    """One sentence, large and centred both ways, and nothing else: no rule, footer or logo."""
    s = _blank(prs)
    m = STATEMENT_MARGIN
    _text(s, (m, Inches(0.5), SLIDE_W - 2 * m, SLIDE_H - Inches(1)), sentence, pt=STATEMENT_PT, bold=True,
          color=theme.ink, font=theme.heading_font, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
          name=TITLE_NAME, markup=True)
    set_slide_name(s, name or plain(sentence))
    return s


def full_slide(prs, *, name: str):
    """A blank slide with no chrome at all; returns (slide, box) with box = the whole slide, for a
    figure that fills it edge to edge (fitted, so a figure not 16:9 is letterboxed)."""
    s = _blank(prs)
    set_slide_name(s, name)
    return s, (0, 0, SLIDE_W, SLIDE_H)


def set_alt(shape, text: str) -> None:
    """Set a picture's alt text (the description screen readers read; PowerPoint's Alt Text pane).
    python-pptx fills it with the image's file name, which for a figlib figure is a cache PNG."""
    shape._element._nvXxPr.cNvPr.set("descr", text)


# --------------------------------------------------------------------------- measured text
# Line breaks predicted in Carlito (Calibri's metrics), word by word as PowerPoint wraps.

LINE_EM = 1.22                  # single line spacing: Carlito's (winAscent 1950 + winDescent 550) / 2048
INSET = Inches(0.05)            # a text box's default top and bottom inset
BULLET_SPACE_AFTER = Pt(10)     # after each `bullets` paragraph


def _faces():
    cache = {}

    def face(key):
        if key not in cache:
            cache[key] = _measure(*key)
        return cache[key]
    return face


def _wrap(text: str, keys: list, pt: float, box_pt: float, face, tol: float = NEAR_WRAP_TOL) -> tuple:
    """(lines, worst): how many lines `text` wraps to in a box `box_pt` wide, and the break decision
    closest to the box edge if one is within `tol` (else None). `keys` is (bold, italic) per character."""
    def width(a, b):
        total = 0.0
        while a < b:
            j = a
            while j < b and keys[j] == keys[a]:
                j += 1
            total += face(keys[a])(text[a:j], pt)
            a = j
        return total
    spans, pos = [], 0
    for w in text.split(" "):
        spans.append((pos, pos + len(w)))
        pos += len(w) + 1
    start, worst, lines = spans[0][0], None, 1
    for ws, we in spans[1:]:
        r = width(start, we) / box_pt
        if abs(r - 1) < tol and (worst is None or abs(r - 1) < abs(worst - 1)):
            worst = r
        if r > 1:
            start, lines = ws, lines + 1
    return lines, worst


def _md_keys(text: str, bold: bool) -> tuple[str, list]:
    """`*...*` markup -> (plain text, (bold, italic) per character)."""
    rs = runs(text)
    return "".join(s for s, _ in rs), [(bold, i) for s, i in rs for _ in s]


def text_lines(text: str, pt: float, width, *, bold: bool = False) -> int:
    """Lines `text` (with `*...*` markup) wraps to at `pt` in a box `width` EMU wide, margins excluded."""
    plain_, keys = _md_keys(text, bold)
    return _wrap(plain_, keys, pt, Emu(width).pt, _faces())[0] if plain_ else 1


def bullet_stack(slide, box, items: list[str], theme: Theme) -> list:
    """`bullets`, but each bullet its own text box, placed where its paragraph sits in the one-box
    version, so `build_on_click` can reveal them one per click. Each box is the bullet's predicted
    line count x LINE_EM tall plus insets; the next starts BULLET_SPACE_AFTER below its text. A bullet
    that NEAR-WRAPs can break differently in PowerPoint and then sit a line off."""
    left, y, w, _ = box
    out = []
    for item in items:
        line = f"•  {item}"
        text_h = int(text_lines(line, theme.body_pt, w) * Pt(theme.body_pt * LINE_EM))
        tb = _text(slide, (left, y, w, text_h + 2 * INSET), line, pt=theme.body_pt,
                   color=theme.ink, font=theme.font, markup=True, name="figlib-bullet")
        tb.text_frame.paragraphs[0].space_after = BULLET_SPACE_AFTER
        out.append(tb)
        y += text_h + BULLET_SPACE_AFTER
    return out


# --------------------------------------------------------------------------- relaxed rules: captions

RELAXED_MIN_PT = 14             # `rules: relaxed` text floor
CAPTION_PT = 14
CAPTION_INK = ROLE["ink_2"].lstrip("#").upper()
CAPTION_GAP = Inches(0.08)      # between the figure and its caption


def caption_height(text: str, width) -> int:
    """Height a `caption` of `text` needs in a box `width` EMU wide (gap above it included)."""
    return int(text_lines(text, CAPTION_PT, width) * Pt(CAPTION_PT * LINE_EM)) + 2 * INSET + CAPTION_GAP


def caption(slide, theme: Theme, text: str, pic, width_box):
    """A figure caption: CAPTION_PT, CAPTION_INK (grey), centred under `pic` across `width_box`'s
    width. Secondary text, so only for decks linted with `lint_deck(..., min_pt=RELAXED_MIN_PT,
    grey_ok=True)`; reserve `caption_height` below the figure's box first."""
    left, _, w, _ = width_box
    return _text(slide, (left, pic.top + pic.height + CAPTION_GAP, w, caption_height(text, w) - CAPTION_GAP),
                 text, pt=CAPTION_PT, color=CAPTION_INK, font=theme.font, align=PP_ALIGN.CENTER,
                 name="figlib-caption", markup=True)


# --------------------------------------------------------------------------- tables

TABLE_MARGIN_X, TABLE_MARGIN_Y = Inches(0.1), Inches(0.05)  # cell insets (python-pptx's defaults, set explicitly)
TABLE_PAD = Inches(0.3)                                      # at most this much extra width per column


def _is_number(s: str) -> bool:
    try:
        float(s.replace(",", "").replace("\u2212", "-").rstrip("%"))
        return True
    except ValueError:
        return False


def add_table(slide, box, rows: list[list[str]], theme: Theme, *, min_pt: int = MIN_BODY_PT):
    """A native table: `rows[0]` is the header (bold), the rest the body, in the theme's font and ink,
    no fills or banding. Cells take `*...*` italic runs; a column whose body is all numbers is
    right-aligned. Placed at the top of `box`, centred, each column as wide as its widest cell plus
    up to TABLE_PAD.

    Text starts at body size and steps down to `min_pt`; a cell never wraps (width and height are
    computed from Carlito widths, 1% spare against PowerPoint's wrap). If the table can't fit the box
    on one line per cell at `min_pt`, this raises: cut rows or columns, or split the table."""
    ncol = len(rows[0]) if rows else 0
    if not ncol:
        raise ValueError("table has no rows")
    for i, r in enumerate(rows):
        if len(r) != ncol:
            raise ValueError(f"table row {i + 1} has {len(r)} cells; the header has {ncol}")
    left, top, w, h = box
    face = _faces()

    def cell_w(text, pt, bold):
        plain_, keys = _md_keys(text, bold)
        wd = 0.0
        while plain_:        # sum per run face, as _wrap does
            j = next((k for k in range(len(keys)) if keys[k] != keys[0]), len(keys))
            wd += face(keys[0])(plain_[:j], pt)
            plain_, keys = plain_[j:], keys[j:]
        return Pt(wd * (1 + 2 * NEAR_WRAP_TOL)) + 2 * TABLE_MARGIN_X

    for pt in range(max(theme.body_pt, min_pt), min_pt - 1, -1):
        nat = [max(cell_w(r[c], pt, i == 0) for i, r in enumerate(rows)) for c in range(ncol)]
        row_h = int(Pt(pt * LINE_EM)) + 2 * TABLE_MARGIN_Y
        if sum(nat) <= w and row_h * len(rows) <= h:
            break
    else:
        raise ValueError(f"a {len(rows)} x {ncol} table needs {Emu(sum(nat)).inches:.2f} x "
                         f"{Emu(row_h * len(rows)).inches:.2f} in at {min_pt} pt (one line per cell); the box "
                         f"is {Emu(w).inches:.2f} x {Emu(h).inches:.2f} in: cut rows or columns, or split it")
    extra = min(TABLE_PAD, (w - sum(nat)) // ncol)
    cols = [n + extra for n in nat]
    gf = slide.shapes.add_table(len(rows), ncol, left + (w - sum(cols)) // 2, top, sum(cols), row_h * len(rows))
    gf.name = "figlib-table"
    tbl = gf.table
    tbl.first_row = tbl.horz_banding = False          # python-pptx's default style fills both in accent
    numeric = [all(_is_number(r[c]) for r in rows[1:] if r[c].strip()) and len(rows) > 1 for c in range(ncol)]
    for c, cw in enumerate(cols):
        tbl.columns[c].width = cw
    for i, row in enumerate(rows):
        tbl.rows[i].height = row_h
        for c, val in enumerate(row):
            cell = tbl.cell(i, c)
            cell.fill.background()
            cell.margin_left = cell.margin_right = TABLE_MARGIN_X
            cell.margin_top = cell.margin_bottom = TABLE_MARGIN_Y
            para = cell.text_frame.paragraphs[0]
            para.alignment = PP_ALIGN.RIGHT if numeric[c] else PP_ALIGN.LEFT
            for seg, ital in runs(val) or [("", False)]:
                r = para.add_run()
                r.text = seg
                r.font.size, r.font.bold, r.font.name = Pt(pt), i == 0, theme.font
                r.font.color.rgb = _rgb(theme.ink)
                if ital:
                    r.font.italic = True
    return gf


# --------------------------------------------------------------------------- citations

CROSSREF = "https://api.crossref.org/works/{}"
CROSSREF_TIMEOUT = 5            # seconds, for the whole request (DNS included)


def _crossref_get(doi: str) -> dict:
    """The one network call: Crossref's record for `doi` (its "message"). Raises LookupError for a
    DOI Crossref doesn't have (404) or an unreadable reply, OSError when Crossref can't be reached.
    Runs in a daemon thread joined for CROSSREF_TIMEOUT: urlopen's own timeout doesn't cover DNS."""
    import json
    import threading
    import urllib.error
    import urllib.parse
    import urllib.request
    from figlib import __version__
    req = urllib.request.Request(CROSSREF.format(urllib.parse.quote(doi, safe="/")), headers={
        "User-Agent": f"figlib/{__version__} (+https://github.com/bilalchaudhry03-commits/figlib)"})
    got: dict = {}

    def get():
        try:
            with urllib.request.urlopen(req, timeout=CROSSREF_TIMEOUT) as r:
                got["msg"] = json.load(r)["message"]
        except urllib.error.HTTPError as e:         # an OSError subclass, but the DOI's fault
            got["err"] = LookupError(f"Crossref HTTP {e.code}")
        except (ValueError, KeyError) as e:
            got["err"] = LookupError(f"unreadable Crossref reply ({e})")
        except Exception as e:                      # noqa: BLE001 -- offline, refused, TLS...
            got["err"] = OSError(f"Crossref unreachable ({type(e).__name__}: {e})")
    th = threading.Thread(target=get, daemon=True)
    th.start()
    th.join(CROSSREF_TIMEOUT)
    if th.is_alive():
        raise OSError(f"Crossref timed out after {CROSSREF_TIMEOUT} s")
    if "err" in got:
        raise got["err"]
    return got["msg"]


def normalise_doi(doi: str) -> str:
    """'https://doi.org/10.1/X', 'doi:10.1/X' -> '10.1/X'."""
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", doi.strip(), flags=re.I)


def citation(doi: str, cache_dir: Path, *, online: bool = True) -> str:
    """'Author et al., Journal Year' for `doi` (one author: 'Author, ...'; two: 'A and B, ...').
    The journal is Crossref's short title when it has one; a preprint's is its server (bioRxiv).

    Looked up on Crossref once and cached as JSON in `cache_dir`/crossref (successes only). With
    `online=False` only the cache is used. Raises LookupError (unknown DOI, a record with no author
    or journal) or OSError (Crossref unreachable): the caller decides what to show instead."""
    import json
    doi = normalise_doi(doi)
    path = Path(cache_dir) / "crossref" / (re.sub(r"[^A-Za-z0-9._-]", "_", doi.lower()) + ".json")
    if path.exists():
        m = json.loads(path.read_text(encoding="utf-8"))
    elif not online:
        raise OSError("not cached, and Crossref was unreachable earlier in this build")
    else:
        m = _crossref_get(doi)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(m), encoding="utf-8")
    names = [a.get("family") or a.get("name") for a in m.get("author") or []]
    names = [n for n in names if n]
    venue = next((v[0] for v in (m.get("short-container-title"), m.get("container-title"),
                                 [i.get("name") for i in m.get("institution") or [] if i.get("name")])
                  if v), None)
    if not names or not venue:
        raise LookupError("Crossref record has no " + ("author" if not names else "journal"))
    who = names[0] + (" et al." if len(names) > 2 else f" and {names[1]}" if len(names) == 2 else "")
    year = next((m[k]["date-parts"][0][0] for k in ("issued", "published", "published-print",
                                                     "published-online", "created")
                 if (m.get(k) or {}).get("date-parts", [[None]])[0][0]), None)
    return f"{who}, {venue}" + (f" {year}" if year else "")


# --------------------------------------------------------------------------- pictures

def fallback_png(svg: Path, cache_dir: Path) -> Path:
    """Rasterise `svg` into `cache_dir`, reusing an up-to-date render.

    Rendered with Carlito standing in for Calibri, so judge the figure by its SVG, not this.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    png = cache_dir / (svg.stem + ".png")
    if not png.exists() or png.stat().st_mtime < svg.stat().st_mtime:
        cairosvg = _cairosvg()
        if cairosvg is not None:
            cairosvg.svg2png(bytestring=calibri_first(svg.read_bytes()), url=str(svg),
                             write_to=str(png), output_width=FALLBACK_PX_WIDTH)
        else:
            _chromium_png(svg, png)
    return png


def _cairosvg():
    """cairosvg, or None where the native cairo library is missing (Windows; a Mac without
    Homebrew's cairo). cairosvg loads libcairo on import, so importing it at module top made
    `figlib.deck` -- and every outline build -- fail on those machines (os-check, 2026-11-23)."""
    try:
        import cairosvg
    except (ImportError, OSError):
        return None
    return cairosvg


def _chromium_png(svg: Path, png: Path) -> None:
    """Rasterise with headless Chromium (the `html` extra) at FALLBACK_PX_WIDTH, Carlito loaded
    as Calibri. A browser per call: a long-lived one would hold Playwright's sync loop and break
    any later sync_playwright() in the same process (figlib.layers, check_layout)."""
    from playwright.sync_api import sync_playwright
    from figlib import fonts
    markup = re.sub(r"<\?xml[^>]*\?>", "", calibri_first(svg.read_bytes()).decode("utf-8"))
    page_html = png.resolve().with_suffix(".render.html")   # resolved: a relative path has no file URI
    page_html.write_text("<!doctype html><html><head><meta charset='utf-8'>"
                         f"<base href='{svg.resolve().parent.as_uri()}/'></head>"
                         f"<body style='margin:0;background:transparent'>{markup}</body></html>",
                         encoding="utf-8")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": FALLBACK_PX_WIDTH, "height": FALLBACK_PX_WIDTH})
            fonts.use_in_browser(page)
            page.goto(page_html.as_uri())
            page.evaluate("document.fonts.ready")
            h = page.evaluate("""w => { const s = document.querySelector('svg');
                const b = s.getBoundingClientRect();
                // without a viewBox, a resized SVG keeps its content at the old size; give it one
                if (!(s.viewBox && s.viewBox.baseVal && s.viewBox.baseVal.width))
                    s.setAttribute('viewBox', `0 0 ${b.width} ${b.height}`);
                const vb = s.viewBox.baseVal, r = vb.height / vb.width;
                s.style.width = w + 'px'; s.style.height = Math.round(w * r) + 'px'; s.style.display = 'block';
                return Math.round(w * r); }""", FALLBACK_PX_WIDTH)
            page.set_viewport_size({"width": FALLBACK_PX_WIDTH, "height": max(h, 1)})
            page.query_selector("svg").screenshot(path=str(png), omit_background=True)
            browser.close()
    finally:
        page_html.unlink(missing_ok=True)


_CSS_FAMILY = re.compile(r"(font-family:\s*)([^;\"]+)")
_ATTR_FAMILY = re.compile(r'(font-family=")([^"]+)(")')


def calibri_first(svg: bytes) -> bytes:
    """Put Calibri at the head of every font-family list that lacks it.

    Figure scripts lay out mathtext in Carlito, and matplotlib then writes
    `font-family: 'Carlito'` alone. Presenting machines don't have Carlito, so PowerPoint
    would substitute its default face. Carlito is metric-identical to Calibri, so naming
    Calibri first changes no layout, and fontconfig still resolves it to Carlito here.
    """
    def css(m):
        v = m.group(2)
        return m.group(0) if "calibri" in v.lower() else f"{m.group(1)}'Calibri', {v}"

    def attr(m):
        v = m.group(2)
        return m.group(0) if "calibri" in v.lower() else f"{m.group(1)}Calibri, {v}{m.group(3)}"

    text = svg.decode("utf-8")
    return _ATTR_FAMILY.sub(attr, _CSS_FAMILY.sub(css, text)).encode("utf-8")


def _fit(pic, box):
    left, top, width, height = box
    scale = min(width / pic.width, height / pic.height)
    pic.width, pic.height = Emu(int(pic.width * scale)), Emu(int(pic.height * scale))
    pic.left = Emu(int(left + (width - pic.width) / 2))
    pic.top = Emu(int(top + (height - pic.height) / 2))
    return pic


def add_svg_picture(slide, svg: Path, png: Path, box):
    """Place `png` fitted inside `box`, then attach `svg` as the vector authority."""
    pic = _fit(slide.shapes.add_picture(str(png), box[0], box[1]), box)
    return _attach_svg(slide, pic, svg)


def _attach_svg(slide, pic, svg: Path):
    """Carry `svg` on `pic`'s raster blip as the asvg:svgBlip extension.

    OOXML requires a picture's primary blip to be raster; vector rides along as this
    extension. PowerPoint 2019/365 renders the SVG (and "Convert to Shape" works on it);
    older versions show the PNG. python-pptx has no API for it, hence the raw XML.
    """
    package = slide.part.package
    part = Part(package.next_partname("/ppt/media/image%d.svg"), "image/svg+xml",
                package, calibri_first(svg.read_bytes()))
    rid = slide.part.relate_to(part, RT.IMAGE)
    blip = pic._element.blipFill.find(qn("a:blip"))
    blip.append(parse_xml(
        f'<a:extLst xmlns:a="{NS_A}">'
        f'<a:ext uri="{SVG_EXT_URI}">'
        f'<asvg:svgBlip xmlns:asvg="{NS_ASVG}" xmlns:r="{NS_R}" r:embed="{rid}"/>'
        f"</a:ext></a:extLst>"
    ))
    return pic


def add_raster_picture(slide, png: Path, box):
    return _fit(slide.shapes.add_picture(str(png), box[0], box[1]), box)


def add_figure(slide, fig: Path, box, cache_dir: Path):
    """SVG -> vector with fallback; anything else -> raster."""
    if fig.suffix == ".svg":
        return add_svg_picture(slide, fig, fallback_png(fig, cache_dir), box)
    return add_raster_picture(slide, fig, box)


# --------------------------------------------------------------------------- equations

EQUATION_PT = 26        # = Theme.body_pt; never below MIN_BODY_PT
EQUATION_GAP = Inches(0.15)


def render_equation_parts(texs: list[str], cache_dir: Path, *, pt: int = EQUATION_PT,
                          color: str = INK) -> list[tuple[Path, Path, float, float]]:
    """Typeset pieces of ONE equation line (mathtext, no $) that will sit side by side on a slide.

    Each piece is drawn on an identical canvas at the same baseline and all are cropped to the
    same vertical extent, so placed at one `top` their baselines and fraction bars line up (e.g.
    to reveal "≈ simpler form" after the full form). Horizontally each is cropped to its own ink.
    Returns, per piece, (svg, png, width_in, height_in) at natural size; `pt` is the slide size.

    Glyphs are written as paths, not text: a glyph Carlito lacks (e.g. \\cdot) would otherwise
    fall back to another face, and PowerPoint draws it blank.
    """
    import hashlib
    import logging
    import matplotlib
    matplotlib.use("Agg")
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)   # stack walk noise
    import matplotlib.pyplot as plt
    import numpy as np
    from PIL import Image
    from figlib import fonts

    if pt < MIN_BODY_PT:
        raise ValueError(f"equation at {pt}pt is below the {MIN_BODY_PT}pt slide floor")
    fonts.register()
    cache_dir.mkdir(parents=True, exist_ok=True)
    DPI, W_IN, H_IN, X0_IN, BASE_IN = 300, 16.0, 3.0, 0.1, 1.5          # one canvas for every piece
    rc = {"mathtext.fontset": "custom", "mathtext.rm": "Carlito", "mathtext.it": "Carlito:italic",
          "mathtext.bf": "Carlito:bold", "svg.fonttype": "path", "font.family": fonts.STACK_LIST,
          "svg.hashsalt": "figlib"}          # with no Date below: the same equation, the same SVG bytes
    raw = []
    for tex in texs:
        key = hashlib.sha1(f"v2|{tex}|{pt}|{color}".encode()).hexdigest()[:12]
        svg_full, png_full = cache_dir / f"eqfull_{key}.svg", cache_dir / f"eqfull_{key}.png"
        if not (svg_full.exists() and png_full.exists()):
            with plt.rc_context(rc):
                fig = plt.figure(figsize=(W_IN, H_IN))
                fig.text(X0_IN / W_IN, BASE_IN / H_IN, f"${tex}$", fontsize=pt, color=f"#{color}",
                         va="baseline", ha="left")
                fig.savefig(svg_full, transparent=True, metadata={"Date": None})
                fig.savefig(png_full, dpi=DPI, transparent=True)
                plt.close(fig)
        alpha = np.asarray(Image.open(png_full).convert("RGBA"))[:, :, 3]
        ys, xs = np.nonzero(alpha)
        if not len(xs):
            raise ValueError(f"equation drew nothing: {tex}")
        if xs.max() >= alpha.shape[1] - 2 or ys.min() <= 1 or ys.max() >= alpha.shape[0] - 2:
            raise ValueError(f"equation is too wide or tall for its {W_IN}x{H_IN} in canvas: {tex}")
        raw.append((key, svg_full, png_full, xs.min(), xs.max(), ys.min(), ys.max()))
    pad = int(0.04 * DPI)
    top = min(r[5] for r in raw) - pad
    bot = max(r[6] for r in raw) + pad
    out = []
    for key, svg_full, png_full, x0, x1, _, _ in raw:
        l, r = x0 - pad, x1 + pad
        png = cache_dir / f"eq_{key}_{top}_{bot}.png"
        svg = png.with_suffix(".svg")
        Image.open(png_full).crop((l, top, r, bot)).save(png)
        # same crop on the SVG: matplotlib's user space is points (72/in), origin top-left
        k = 72 / DPI
        vb = f"{l * k:.3f} {top * k:.3f} {(r - l) * k:.3f} {(bot - top) * k:.3f}"
        t = svg_full.read_text()
        t = re.sub(r'width="[^"]*pt"', f'width="{(r - l) * k:.3f}pt"', t, count=1)
        t = re.sub(r'height="[^"]*pt"', f'height="{(bot - top) * k:.3f}pt"', t, count=1)
        t = re.sub(r'viewBox="[^"]*"', f'viewBox="{vb}"', t, count=1)
        svg.write_text(t)
        out.append((svg, png, (r - l) / DPI, (bot - top) / DPI))
    return out


def render_equation(tex: str, cache_dir: Path, *, pt: int = EQUATION_PT,
                    color: str = INK) -> tuple[Path, Path, float, float]:
    """One equation, as SVG (glyph outlines) + 300 dpi PNG; see `render_equation_parts`.

    `lint_deck` can't see type inside a picture, so the size floor is enforced here: `pt` is
    the size on the slide, because `add_equation` never scales it.
    """
    return render_equation_parts([tex], cache_dir, pt=pt, color=color)[0]


def add_equation(slide, tex: str, box, cache_dir: Path, *, pt: int = EQUATION_PT):
    """Place `tex` at natural size, centred, at the top of `box`; return (picture, box left over).

    The figure that shares the slide goes in the returned box, so the two never overlap and
    the equation is never shrunk to fit. Too wide for the box is an error, not a rescale.
    """
    svg, png, w_in, h_in = render_equation(tex, cache_dir, pt=pt)
    left, top, width, height = box
    w, h = Inches(w_in), Inches(h_in)
    if w > width:
        raise ValueError(f"equation is {w_in:.2f} in wide; the box is {Emu(width).inches:.2f} in")
    pic = slide.shapes.add_picture(str(png), Emu(int(left + (width - w) / 2)), top, w, h)
    _attach_svg(slide, pic, svg)
    rest = top + h + EQUATION_GAP
    return pic, (left, rest, width, top + height - rest)


def add_equation_column(slide, lines: list, box, cache_dir: Path, *, pt: int = EQUATION_PT):
    """Stack equation lines top-down, left-aligned, in `box` (a derivation); return pictures per line.

    A line is a string, or a list of pieces placed side by side on a shared baseline (so a later
    click can reveal the rest of a line). Natural size, never scaled: a line too wide or a stack
    too tall is an error. Spare height becomes equal gaps (at most one line height), and the
    stack is centred vertically.
    """
    left, top, width, height = box
    lines = [[ln] if isinstance(ln, str) else list(ln) for ln in lines]
    part_gap = Inches(0.28 * pt / 72)                     # ~ a relation's space in mathtext
    rendered = [render_equation_parts(ln, cache_dir, pt=pt) for ln in lines]
    for ln, parts in zip(lines, rendered):
        w = sum(Inches(p[2]) for p in parts) + part_gap * (len(parts) - 1)
        if w > width:
            raise ValueError(f"equation line is {Emu(w).inches:.2f} in wide; the column is "
                             f"{Emu(width).inches:.2f} in: {' '.join(ln)}")
    hs = [Inches(parts[0][3]) for parts in rendered]
    spare = height - sum(hs)
    if spare < 0:
        raise ValueError(f"{len(lines)} equations need {Emu(sum(hs)).inches:.2f} in; the box is "
                         f"{Emu(height).inches:.2f} in tall")
    gap = min(spare // max(len(lines), 1), max(hs))
    y = top + (spare - gap * (len(lines) - 1)) // 2
    out = []
    for parts, h in zip(rendered, hs):
        x, pics = left, []
        for svg, png, w_in, _ in parts:
            pic = slide.shapes.add_picture(str(png), Emu(int(x)), Emu(int(y)), Inches(w_in), h)
            _attach_svg(slide, pic, svg)
            pics.append(pic)
            x += Inches(w_in) + part_gap
        out.append(pics)
        y += h + gap
    return out


def add_equation_strip(slide, parts: list[str], box, cache_dir: Path, *, pt: int = EQUATION_PT):
    """Pieces of ONE equation line, side by side on a shared baseline, centred at the top of `box`
    (so a click can reveal a term at a time). Returns (pictures, box left over)."""
    left, top, w, h = box
    rendered = render_equation_parts(parts, cache_dir, pt=pt)
    part_gap = Inches(0.28 * pt / 72)                      # as add_equation_column spaces pieces
    line_w = sum(Inches(r[2]) for r in rendered) + part_gap * (len(parts) - 1) + Inches(0.02)
    line_h = Inches(rendered[0][3])
    pics = add_equation_column(slide, [parts], (int(left + (w - line_w) / 2), top, int(line_w), line_h),
                               cache_dir, pt=pt)[0]
    rest = top + line_h + EQUATION_GAP
    return pics, (left, rest, w, top + h - rest)


def veil(slide, shapes, *, alpha: float = 0.7, pad=Inches(0.05)):
    """A white rectangle at `alpha` opacity over `shapes` (their joint bounding box), to grey them out on
    a click ("these terms are zero here"). Returns the rectangle; fade it in with `animate`."""
    x0 = min(s.left for s in shapes) - pad
    y0 = min(s.top for s in shapes) - pad
    x1 = max(s.left + s.width for s in shapes) + pad
    y1 = max(s.top + s.height for s in shapes) + pad
    rect = _rect(slide, x0, y0, x1 - x0, y1 - y0, "FFFFFF")
    clr = rect.fill._xPr.find(qn("a:solidFill")).find(qn("a:srgbClr"))
    clr.append(clr.makeelement(qn("a:alpha"), {"val": str(round(alpha * 100000))}))
    # the autoshape's theme <p:style> draws a grey drop shadow through the translucent white,
    # turning the veil into a grey box instead of a fade
    st = rect._element.find(qn("p:style"))
    if st is not None:
        rect._element.remove(st)
    rect.name = "figlib-veil"
    return rect


def add_movie(slide, mp4: Path, poster: Path, box):
    """Embed an MP4 fitted to `box`, with `poster` as the frame shown when not playing.

    MP4 rather than GIF: a GIF is 256 colours, large, and loops with no pause. LibreOffice/PDF
    renders show only the poster; review the motion with `figlib.anim`'s contact sheet.
    """
    probe = slide.shapes.add_picture(str(poster), 0, 0)
    w0, h0 = probe.width, probe.height
    probe._element.getparent().remove(probe._element)
    left, top, width, height = box
    scale = min(width / w0, height / h0)
    w, h = int(w0 * scale), int(h0 * scale)
    return slide.shapes.add_movie(str(mp4), Emu(int(left + (width - w) / 2)),
                                  Emu(int(top + (height - h) / 2)), Emu(w), Emu(h),
                                  poster_frame_image=str(poster), mime_type="video/mp4")


def build_on_click(slide, shapes, *, dur_ms: int = 100) -> None:
    """Fade `shapes` in one per click, in order (PowerPoint entrance effect "Fade", preset 10).

    For panel-by-panel builds, export one transparent SVG per layer into the same box. python-pptx
    has no animation API, so this writes `p:timing` by hand. LibreOffice/PDF renders show every
    layer at once; check the build in PowerPoint.
    """
    if not shapes:
        return
    ids = iter(range(3, 10_000))
    clicks = []
    for shp in shapes:
        sp = shp.shape_id
        a, b, c, d, e = (next(ids) for _ in range(5))
        clicks.append(
            f'<p:par><p:cTn id="{a}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/>'
            f'</p:stCondLst><p:childTnLst><p:par><p:cTn id="{b}" fill="hold"><p:stCondLst>'
            f'<p:cond delay="0"/></p:stCondLst><p:childTnLst><p:par><p:cTn id="{c}" '
            f'presetID="10" presetClass="entr" presetSubtype="0" fill="hold" '
            f'nodeType="clickEffect"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f'<p:childTnLst><p:set><p:cBhvr><p:cTn id="{d}" dur="1" fill="hold"><p:stCondLst>'
            f'<p:cond delay="0"/></p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{sp}"/>'
            f'</p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName>'
            f'</p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
            f'<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{e}" '
            f'dur="{dur_ms}"/><p:tgtEl><p:spTgt spid="{sp}"/></p:tgtEl></p:cBhvr>'
            f'</p:animEffect></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>'
            f'</p:childTnLst></p:cTn></p:par>'
        )
    _set_timing(slide, clicks)


def _set_timing(slide, clicks: list[str], media: str = "") -> None:
    """Write one main click sequence (`clicks`, one <p:par> per click) as the slide's p:timing.

    `media` is extra tmRoot children (the <p:video> nodes of played movies)."""
    timing = parse_xml(
        f'<p:timing xmlns:p="{NS_P}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" '
        f'restart="never" nodeType="tmRoot"><p:childTnLst><p:seq concurrent="1" '
        f'nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
        + "".join(clicks) +
        '</p:childTnLst></p:cTn><p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl>'
        '<p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst><p:nextCondLst><p:cond '
        'evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        '</p:seq>' + media + '</p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>'
    )
    sld = slide._element
    old = sld.find(qn("p:timing"))
    if old is not None:
        sld.remove(old)
    # schema order in p:sld: cSld, clrMapOvr, transition, timing, extLst
    ext = sld.find(qn("p:extLst"))
    if ext is not None:
        ext.addprevious(timing)
    else:
        sld.append(timing)


def animate(slide, steps, *, slide_w: int, slide_h: int, auto=None, loop=()) -> None:
    """Click-driven animation with fades in and out, motion paths and movie playback.

    `steps` is one entry per click; each click is a list of PHASES that play one after
    another without a further click; each phase is a list of effects that play together:

        ("in", shape, ms) | ("out", shape, ms) | ("move", shape, ms, dx_emu, dy_emu)
        | ("play", movie, ms)        # a movie from add_movie, played from the start; ms = its length

    `auto` is a list of phases, as in one click, that run when the slide opens (e.g. start a
    background movie). Movies in `loop` repeat until the slide ends. Writing the timing replaces the
    media node python-pptx gave each movie, so every movie that should play needs a "play" effect.

    A shape with an "in" effect starts hidden (PowerPoint hides an entrance-effect target until it
    plays). Motion paths are written relative to the shape's LAYOUT position (origin="layout"), so a
    shape that moves twice gets a path from its accumulated offset to the new one, tracked here --
    pass each move as the step it takes, not as an absolute position. Paths are in fractions of the
    slide, hence slide_w/slide_h. LibreOffice/PDF renders show every shape at its start position; the
    animation can only be checked in PowerPoint.
    """
    if not steps and not auto:
        if loop:
            raise ValueError("a movie in `loop` has no play effect")
        return              # no clicks: write no timing at all (an empty main sequence is not valid)
    ids = iter(range(3, 100_000))
    at: dict[int, tuple[float, float]] = {}
    clicks = []

    def tgt(sp):
        return f'<p:tgtEl><p:spTgt spid="{sp}"/></p:tgtEl>'

    def effect(kind, shp, ms, node, dx=0, dy=0):
        sp, c = shp.shape_id, next(ids)
        head = (f'<p:par><p:cTn id="{c}" presetID="{{pid}}" presetClass="{{cls}}" presetSubtype="0" '
                f'fill="hold" nodeType="{node}"{{extra}}><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
                f'<p:childTnLst>')
        tail = '</p:childTnLst></p:cTn></p:par>'
        if kind == "in":
            body = (f'<p:set><p:cBhvr><p:cTn id="{next(ids)}" dur="1" fill="hold"><p:stCondLst>'
                    f'<p:cond delay="0"/></p:stCondLst></p:cTn>{tgt(sp)}<p:attrNameLst>'
                    f'<p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to>'
                    f'<p:strVal val="visible"/></p:to></p:set><p:animEffect transition="in" '
                    f'filter="fade"><p:cBhvr><p:cTn id="{next(ids)}" dur="{ms}"/>{tgt(sp)}</p:cBhvr>'
                    f'</p:animEffect>')
            return head.format(pid=10, cls="entr", extra="") + body + tail
        if kind == "out":
            body = (f'<p:animEffect transition="out" filter="fade"><p:cBhvr><p:cTn id="{next(ids)}" '
                    f'dur="{ms}"/>{tgt(sp)}</p:cBhvr></p:animEffect><p:set><p:cBhvr><p:cTn '
                    f'id="{next(ids)}" dur="1" fill="hold"><p:stCondLst><p:cond delay="{max(ms - 1, 0)}"/>'
                    f'</p:stCondLst></p:cTn>{tgt(sp)}<p:attrNameLst><p:attrName>style.visibility'
                    f'</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="hidden"/></p:to></p:set>')
            return head.format(pid=10, cls="exit", extra="") + body + tail
        if kind == "move":
            x0, y0 = at.get(sp, (0.0, 0.0))
            x1, y1 = x0 + dx / slide_w, y0 + dy / slide_h
            at[sp] = (x1, y1)
            body = (f'<p:animMotion origin="layout" path="M {x0:.5f} {y0:.5f} L {x1:.5f} {y1:.5f} E" '
                    f'pathEditMode="relative" ptsTypes="AA"><p:cBhvr><p:cTn id="{next(ids)}" dur="{ms}" '
                    f'fill="hold"/>{tgt(sp)}<p:attrNameLst><p:attrName>ppt_x</p:attrName>'
                    f'<p:attrName>ppt_y</p:attrName></p:attrNameLst></p:cBhvr></p:animMotion>')
            return head.format(pid=0, cls="path", extra=' accel="50000" decel="50000"') + body + tail
        if kind == "play":
            played[sp] = shp
            body = (f'<p:cmd type="call" cmd="playFrom(0.0)"><p:cBhvr><p:cTn id="{next(ids)}" dur="{ms}" '
                    f'fill="hold"/>{tgt(sp)}</p:cBhvr></p:cmd>')
            return head.format(pid=1, cls="mediacall", extra="") + body + tail
        raise ValueError(f"unknown effect {kind!r}")

    played: dict[int, object] = {}

    def sequence(click, first_node, start):
        outer, phases, delay = next(ids), [], 0
        for k, phase in enumerate(click):
            nodes = [(first_node if k == 0 else "afterEffect") if j == 0 else "withEffect"
                     for j in range(len(phase))]
            body = "".join(effect(e[0], e[1], e[2], n, *e[3:]) for e, n in zip(phase, nodes))
            phases.append(f'<p:par><p:cTn id="{next(ids)}" fill="hold"><p:stCondLst><p:cond '
                          f'delay="{delay}"/></p:stCondLst><p:childTnLst>{body}</p:childTnLst>'
                          f'</p:cTn></p:par>')
            delay += max(e[2] for e in phase)
        return (f'<p:par><p:cTn id="{outer}" fill="hold"><p:stCondLst>{start}</p:stCondLst>'
                f'<p:childTnLst>{"".join(phases)}</p:childTnLst></p:cTn></p:par>')

    if auto:   # starts with the slide: "After Previous" on the slide's own begin (mainSeq is id 2)
        clicks.append(sequence(auto, "afterEffect",
                               '<p:cond delay="indefinite"/><p:cond evt="onBegin" delay="0"><p:tn val="2"/></p:cond>'))
    for click in steps:
        clicks.append(sequence(click, "clickEffect", '<p:cond delay="indefinite"/>'))
    loops = {s.shape_id for s in loop}
    media = "".join(
        f'<p:video><p:cMediaNode vol="80000"><p:cTn id="{next(ids)}" '
        f'{"repeatCount=" + chr(34) + "indefinite" + chr(34) + " " if sp in loops else ""}fill="hold" '
        f'display="0"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:endCondLst><p:cond '
        f'evt="onStopAudio" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:endCondLst></p:cTn>'
        f'{tgt(sp)}</p:cMediaNode></p:video>' for sp in played)
    if loops - set(played):
        raise ValueError("a movie in `loop` has no play effect")
    _set_timing(slide, clicks, media)


# --------------------------------------------------------------------------- notes / naming

def set_slide_name(slide, name: str) -> None:
    """Name the slide for PowerPoint's navigation without printing it on the slide."""
    slide.shapes._spTree.getparent().set("name", name[:120])  # spTree's parent IS p:cSld


def set_notes(slide, text: str) -> None:
    slide.notes_slide.notes_text_frame.text = text


def md_to_notes(text: str) -> str:
    """Markdown -> plain text for the notes pane. Structure kept, syntax dropped."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"^>\s?", "", line)
        line = line.replace("**", "").replace("`", "")
        line = re.sub(r"\*\[(.*?)\]\*", r"[\1]", line)
        line = re.sub(r"(?<!\*)\*(?!\s)([^*]+?)(?<!\s)\*(?!\*)", r"\1", line)
        out.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


# --------------------------------------------------------------------------- lint

def _is_grey(rgb: str) -> bool:
    """Low-saturation and neither near-black ink nor white. White is allowed because the
    band template reverses its footer out; anything mid-grey is secondary text."""
    r, g, b = (int(rgb[i:i + 2], 16) for i in (0, 2, 4))
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
    return max(r, g, b) - min(r, g, b) < 40 and 0.25 < lum < 0.95


def lint_deck(prs, *, min_pt: int = MIN_BODY_PT, grey_ok: bool = False) -> list[str]:
    """Return one line per violation of the title-plus-content rule. Empty = clean.

    Checks every text run outside the footer, table cells included: grey colour (unless
    `grey_ok`), explicit size below `min_pt`, and any SUBTITLE placeholder at all. Text inside
    pictures/SVGs is the figure linters' job (`figcheck` / `check_layout`), not this one's.
    A deck with `rules: relaxed` is linted with min_pt=RELAXED_MIN_PT, grey_ok=True.
    """
    errs = []
    for i, slide in enumerate(prs.slides, 1):
        for shp in slide.shapes:
            if shp.name == FOOTER_NAME:
                continue
            if shp.is_placeholder and shp.placeholder_format.type == PP_PLACEHOLDER.SUBTITLE \
                    and shp.has_text_frame and shp.text_frame.text.strip():
                errs.append(f"slide {i}: subtitle placeholder {shp.text_frame.text[:40]!r}")
            if getattr(shp, "has_table", False):
                frames = [c.text_frame for row in shp.table.rows for c in row.cells]
            elif shp.has_text_frame:
                frames = [shp.text_frame]
            else:
                continue
            for p in (p for tf in frames for p in tf.paragraphs):
                for r in p.runs:
                    if not r.text.strip():
                        continue
                    sz = r.font.size or p.font.size
                    if sz is not None and sz.pt < min_pt and shp.name != "logo-slot":
                        # Titles are bigger; the title slide's author line is 24.
                        errs.append(f"slide {i}: {sz.pt:g}pt < {min_pt}pt  {r.text[:40]!r}")
                    try:
                        col = str(r.font.color.rgb)
                    except AttributeError:
                        col = None
                    if col and _is_grey(col) and not grey_ok:
                        errs.append(f"slide {i}: grey text #{col}  {r.text[:40]!r}")
    return errs


NEAR_WRAP = NEAR_WRAP_TOL


def _measure(bold: bool, italic: bool = False):
    from PIL import ImageFont
    from figlib import fonts
    style = {(False, False): "Regular", (True, False): "Bold",
             (False, True): "Italic", (True, True): "BoldItalic"}[(bool(bold), bool(italic))]
    face = ImageFont.truetype(str(fonts.FONT_DIR / f"Carlito-{style}.ttf"), 1000)
    return lambda text, pt: face.getlength(text) * pt / 1000      # Carlito = Calibri's widths, in pt


def near_wraps(prs, tol: float = NEAR_WRAP) -> list:
    """Lines whose wrap is a coin toss: [(slide index, text, width / box)].

    Wraps each paragraph word by word, as PowerPoint does, in Carlito's real metrics, and reports
    any break decision within `tol` of the box edge. In that band a LibreOffice render can show one
    line where PowerPoint wraps (lines up to ~0.8% past the box), so a clean render there proves
    nothing: shorten the text, or check that slide in PowerPoint. The footer is skipped."""
    out, face = [], _faces()
    for i, slide in enumerate(prs.slides):
        for sh in slide.shapes:
            if not sh.has_text_frame or sh.name == FOOTER_NAME:
                continue
            tf = sh.text_frame
            box = Emu(sh.width - (tf.margin_left or 0) - (tf.margin_right or 0)).pt
            for para in tf.paragraphs:
                runs = [r for r in para.runs if r.text]
                if not runs or not runs[0].font.size:
                    continue
                pt = runs[0].font.size.pt
                # each character in its own run's face (an italic species name is narrower)
                keys = [(bool(r.font.bold), bool(r.font.italic)) for r in runs for _ in r.text]
                text = "".join(r.text for r in runs)
                worst = _wrap(text, keys, pt, box, face, tol)[1]
                if worst is not None:
                    out.append((i, text, round(worst, 4)))
    return out


def require_clean(prs, **kw) -> None:
    """`lint_deck(prs, **kw)`, raising SystemExit with every violation if there is one."""
    errs = lint_deck(prs, **kw)
    if errs:
        raise SystemExit("deck lint FAILED:\n  " + "\n  ".join(errs))


# --------------------------------------------------------------------------- diff

@dataclass(frozen=True)
class Change:
    slide: str          # "4 (S04 — Title)", numbered as in the edited deck; "built 14 (...)" for a deleted one
    kind: str           # added-slide deleted-slide title text+ text- picture+ picture- moved clicks notes
    detail: str


def _marked(tf) -> str:
    """A text frame's text with italic runs written back as *...*; paragraphs joined by " / "."""
    paras = []
    for p in tf.paragraphs:
        out, ital = [], False
        for r in p.runs:
            i = bool(r.font.italic) if r.text.strip() else ital     # a blank run keeps the state
            if i != ital:
                out.append("*")
                ital = i
            out.append(r.text.replace("*", "\\*"))
        if ital:
            out.append("*")
        paras.append("".join(out))
    return " / ".join(paras).strip()


def _title_shape(slide):
    """The title box: named TITLE_NAME, or (decks built before shapes were named) the text box with the
    largest type, at title size (>= 28 pt), in the top 3 in. None for an untitled slide."""
    best = None
    for sh in slide.shapes:
        if sh.name == TITLE_NAME and sh.has_text_frame:
            return sh
        if not sh.has_text_frame or sh.name == FOOTER_NAME or sh.top is None or sh.top > Inches(3):
            continue
        sizes = [r.font.size.pt for p in sh.text_frame.paragraphs for r in p.runs if r.font.size and r.text.strip()]
        if sizes and max(sizes) >= 28 and (best is None or max(sizes) > best[0]):
            best = (max(sizes), sh)
    return best[1] if best else None


def _media_sum(slide, sh) -> str | None:
    """A checksum of the shape's media; None for no media. An SVG picture is its SVG alone (the PNG
    fallback is derived, and can be dropped on save); anything else, every part it links to (movie
    + poster), order-free because PowerPoint renumbers relationship ids on save."""
    import hashlib
    svg = sh._element.find(f".//{{{NS_ASVG}}}svgBlip")
    if svg is not None:
        rids = [svg.get(qn("r:embed"))]
    else:
        rids = sorted({v for el in sh._element.iter() for k, v in el.attrib.items() if k.startswith(f"{{{NS_R}}}")})
    sums = set()
    for rid in rids:
        rel = slide.part.rels.get(rid)
        if rel is not None and not rel.is_external:
            sums.add(hashlib.sha1(rel.target_part.blob).hexdigest())
    return hashlib.sha1("".join(sorted(sums)).encode()).hexdigest()[:10] if sums else None


def _inches(sh) -> str:
    return "(" + ", ".join(f"{Emu(v).inches:.2f}" for v in (sh.left, sh.top, sh.width, sh.height)) + ") in"


def _slide_facts(slide) -> dict:
    title = _title_shape(slide)
    texts, pics = [], []
    for sh in slide.shapes:
        if (title is not None and sh.shape_id == title.shape_id) or sh.name in (FOOTER_NAME, "logo", "logo-slot") \
                or sh.left is None:
            continue
        m = _media_sum(slide, sh)
        if m is not None:
            pics.append((m, sh))
        elif sh.has_text_frame and sh.text_frame.text.strip():
            texts.append((_marked(sh.text_frame), sh))
    from lxml import etree
    timing = slide._element.find(qn("p:timing"))
    xml = "" if timing is None else etree.tostring(timing, encoding="unicode")
    notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
    name = slide._element.find(qn("p:cSld")).get("name") or ""
    no_fb = sum(1 for _, sh in pics if sh._element.find(f".//{{{NS_ASVG}}}svgBlip") is not None
                and sh._element.find(f".//{{{NS_A}}}blip").get(qn("r:embed")) is None)
    return {"name": name, "title": _marked(title.text_frame) if title is not None else "",
            "texts": texts, "pics": pics, "no_fallback": no_fb, "clicks": xml.count('nodeType="clickEffect"'),
            "effects": xml.count("presetClass="), "notes": notes.strip()}


MOVE_TOL = Inches(0.05)


def diff(built, edited) -> list[Change]:
    """What changed between a deck as built and the same deck after hand edits in PowerPoint, for
    carrying the edits back into the outline.

    Reported: added/deleted slides; titles (italic runs as *...*); text boxes added or deleted (a
    changed box shows as both); pictures and movies added, deleted or replaced, by checksum of the
    media itself; pictures and text boxes moved or resized (> 0.05 in); click and effect counts;
    speaker notes, line by line; SVG pictures that lost their PNG fallback (a renderer without SVG
    support, LibreOffice among them, draws them blank). Pictures compare by their SVG when they
    have one. Ignored: title-box geometry, which PowerPoint's autofit rewrites
    on every save, and text-box heights for the same reason. Slides are matched by their slide
    name (figlib names every slide; PowerPoint keeps it), else by title.
    """
    import difflib
    a = [_slide_facts(s) for s in Presentation(str(built)).slides]
    b = [_slide_facts(s) for s in Presentation(str(edited)).slides]
    key = lambda f: f["name"] or f["title"]                                          # noqa: E731
    label = lambda i, f: f"{i + 1} ({f['name'] or f['title'][:50]})"               # noqa: E731
    out: list[Change] = []
    pairs = []
    sm = difflib.SequenceMatcher(a=[key(f) for f in a], b=[key(f) for f in b], autojunk=False)
    for op, i0, i1, j0, j1 in sm.get_opcodes():
        if op == "equal":
            pairs += zip(range(i0, i1), range(j0, j1))
            continue
        n = min(i1 - i0, j1 - j0) if op == "replace" else 0     # renamed in place: pair by position
        pairs += zip(range(i0, i0 + n), range(j0, j0 + n))
        out += [Change("built " + label(i, a[i]), "deleted-slide", a[i]["title"]) for i in range(i0 + n, i1)]
        out += [Change(label(j, b[j]), "added-slide", b[j]["title"]) for j in range(j0 + n, j1)]
    lost = sum(f["no_fallback"] for f in b) - sum(f["no_fallback"] for f in a)
    if lost > 0:
        out.append(Change("(deck)", "no-fallback", f"{lost} SVG pictures lost their PNG fallback on save: "
                                                   "LibreOffice renders of the edited deck draw them blank"))
    for i, j in sorted(pairs, key=lambda p: p[1]):
        fa, fb, where = a[i], b[j], label(j, b[j])
        if fa["title"] != fb["title"]:
            out.append(Change(where, "title", f"{fa['title']!r} -> {fb['title']!r}"))
        for kind, items_a, items_b, tol_h in (("text", fa["texts"], fb["texts"], False),
                                              ("picture", fa["pics"], fb["pics"], True)):
            left = list(items_b)
            for k, sh in items_a:
                same = [x for x in left if x[0] == k]          # the same media twice: take the nearest
                hit = min(same, key=lambda x: abs(x[1].left - sh.left) + abs(x[1].top - sh.top), default=None)
                if hit is None:
                    out.append(Change(where, kind + "-", f"{k!r} {_inches(sh)}" if kind == "text"
                                      else f"{sh.name} [{k}] {_inches(sh)}"))
                    continue
                left.remove(hit)
                dims = ("left", "top", "width") + (("height",) if tol_h else ())
                if any(abs(getattr(sh, d) - getattr(hit[1], d)) > MOVE_TOL for d in dims):
                    out.append(Change(where, "moved", f"{kind} {k if kind == 'picture' else repr(k[:40])}: "
                                                      f"{_inches(sh)} -> {_inches(hit[1])}"))
            for k, sh in left:
                out.append(Change(where, kind + "+", f"{k!r} {_inches(sh)}" if kind == "text"
                                  else f"{sh.name} [{k}] {_inches(sh)}"))
        if (fa["clicks"], fa["effects"]) != (fb["clicks"], fb["effects"]):
            out.append(Change(where, "clicks", f"{fa['clicks']} clicks / {fa['effects']} effects -> "
                                               f"{fb['clicks']} clicks / {fb['effects']} effects"))
        if fa["notes"] != fb["notes"]:
            d = [ln for ln in difflib.unified_diff(fa["notes"].splitlines(), fb["notes"].splitlines(),
                                                   lineterm="", n=0) if ln[:1] in "+-" and ln[:3] not in ("+++", "---")]
            out.append(Change(where, "notes", "\n".join(d)))
    return out


def format_diff(changes: list[Change]) -> str:
    if not changes:
        return "no differences"
    lines, cur = [], None
    for c in changes:
        if c.slide != cur:
            lines.append(f"slide {c.slide}")
            cur = c.slide
        body = c.detail.replace("\n", "\n      ")
        lines.append(f"  {c.kind:<13} {body}")
    return "\n".join(lines)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m figlib.deck", description="deck tools")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diff", help="what was changed by hand between a built deck and an edited copy")
    d.add_argument("built", type=Path)
    d.add_argument("edited", type=Path)
    d.add_argument("--apply", type=Path, metavar="OUTLINE",
                   help="carry title, notes and credit edits back into OUTLINE (see figlib.apply_edits)")
    d.add_argument("--dry-run", action="store_true", help="with --apply: report only, write nothing")
    a = ap.parse_args(argv)
    if a.apply:
        from figlib import apply_edits
        return apply_edits.main([str(a.built), str(a.edited), str(a.apply)] + (["--dry-run"] if a.dry_run else []))
    changes = diff(a.built, a.edited)
    print(format_diff(changes))
    return 1 if changes else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
