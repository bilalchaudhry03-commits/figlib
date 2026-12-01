"""Turn an existing .pptx into a figlib outline, so a deck made elsewhere (or a figlib deck whose outline
is lost) can be rebuilt and edited the figlib way.

    python -m figlib.importer deck.pptx -o DIR      # writes DIR/talk.md and DIR/figs/

The result is a draft to read, not a finished outline: build it (`python -m figlib.outline DIR/talk.md`),
render it, and compare. What came through, slide by slide:

    heading     `### Snn · Title`. The id is taken from a figlib slide name ("S04 — Title", "B02 — ...",
                the title slide's bare "S01"); slides without one (or with a duplicate) are numbered
                after the highest id in the deck. Italic runs come back as `*...*`, a literal `*` as `\\*`.
                The title is figlib's title box, else the layout's title placeholder, else a shape
                named "Title", else the largest >= 28 pt text near the top (`deck._title_shape`).
                No title at all: `title: none`, the heading named from the slide name.
    title slide a figlib title slide (named by its bare id) or a layout title slide: `section: title`,
                its next text box -> `author:` in the front matter.
    figure:     the largest picture on the slide (the first in z-order on a tie). Not simply the first
                picture: on an equation slide the first pictures are the equation pieces.
    build:      later pictures in the same box as the figure (within 0.05 in) that fade in on a click,
                in click order; `+build:` when one shares the previous one's click.
    movie:      each movie (left to right) as mp4 + poster, its label the text box just above it;
                then `side:` for one picture beside them. A movie slide gets no `figure:`.
    tag:/credit: figlib's named shapes, or a box where `deck.tag` puts one, or text starting "Credit".
    - bullets   the other text, one per paragraph (figlib's "•" stripped), only on a slide with no
                picture or movie: the builder ignores bullets on a figure slide.
    notes:      verbatim, less figlib's own first line ("Snn — Title") when present.
    logo        figlib's `logo` pictures -> `logo:` / `title_logo:` in the front matter.

Pictures are extracted as the SVG when the picture carries one (the asvg:svgBlip extension: a
PowerPoint save can drop the PNG fallback and keep only that), else the image itself; identical
media is written once. Everything else is listed, never silently dropped: in the outline as
`> unplaced: ...` lines (the outline parser ignores lines that are not keys, so these are notes to
you), and in `Imported.unplaced` / the CLI's report. That covers other pictures (equation pieces:
their TeX isn't stored, re-type them as `equation:`/`eqpart:`), stacked pictures with no click,
tables, charts, groups, lines and shapes, text on a figure slide, and animation the outline can't
express (motion paths, exits, `animation:` slides come back as click stacks). Footer, rule, page
numbers and figlib's veils are chrome and are skipped. The theme (`rule:`, sizes) is not read back.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from figlib import deck

TOL = deck.MOVE_TOL                      # "the same box": as `deck.diff` decides a picture moved
HEADING = re.compile(r"^### (S\d+|B\d+) · (.+)$")      # = outline.parse
CHROME = {deck.FOOTER_NAME, "logo", "logo-slot", "figlib-veil"}
TITLE_PH = (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.VERTICAL_TITLE)
FOOTER_PH = (PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.DATE)
BUILDABLE = {"svg", "png", "jpg", "jpeg", "gif"}        # what `deck.add_figure` takes as-is
BULLET = re.compile(r"^[•●▪◦‣]\s*")                     # `deck.bullets` writes "•  " itself


@dataclass
class Imported:
    outline: Path
    slides: int
    pictures: int
    unplaced: list = field(default_factory=list)       # (slide id, what, and what to do)


# --------------------------------------------------------------------------- text (shared with apply_edits)

def slide_id(name: str | None) -> str | None:
    """The outline id in a figlib slide name: "S04 — Title" -> "S04"; the title slide is the bare id."""
    m = re.match(r"^([SB]\d+)(?: — |$)", name or "")
    return m.group(1) if m else None


def markup(segs) -> str:
    """[(text, italic)] -> outline text: `*...*` around italic runs, `\\*` for a literal asterisk.
    Whitespace takes the state of the text before it (a blank run is not a style change), and an italic
    run's edge spaces go outside the markers, so "*X. laevis *eggs" comes out "*X. laevis* eggs"."""
    norm: list[list] = []
    for t, ital in segs:
        if not t:
            continue
        if not t.strip():
            ital = norm[-1][1] if norm else False
        if norm and norm[-1][1] == ital:
            norm[-1][0] += t
        else:
            norm.append([t, ital])
    out = []
    for t, ital in norm:
        t = t.replace("*", "\\*")
        core = t.strip()
        if ital and core:
            lead, trail = t[:len(t) - len(t.lstrip())], t[len(t.rstrip()):]
            t = f"{lead}*{core}*{trail}"
        out.append(t)
    return "".join(out)


def canon(md: str) -> str:
    """One spelling per text: "*a* *b*" and "*a b*" both -> "*a b*"."""
    return markup(deck.runs(md)).strip()


def para_md(p) -> str:
    """A paragraph (python-pptx or <a:p>) as outline text. A line break (<a:br>) is a space: `p.runs`
    skips it, which would glue the words on either side together."""
    el = getattr(p, "_p", p)
    segs = []
    for c in el:
        if c.tag in (qn("a:r"), qn("a:fld")):
            rpr = c.find(qn("a:rPr"))
            segs.append((c.findtext(qn("a:t")) or "", rpr is not None and rpr.get("i") in ("1", "true")))
        elif c.tag == qn("a:br"):
            segs.append((" ", False))
    return markup(segs).strip()


def frame_md(tf, sep: str = " ") -> str:
    return sep.join(t for t in (para_md(p) for p in tf.paragraphs) if t)


def strip_header(notes: str) -> str:
    """Speaker notes without figlib's first line ("S04 — Title", then a blank line). Matched by pattern,
    not by the current title: a title edited in PowerPoint leaves the header with the old one."""
    lines = notes.replace("\v", "\n").replace("\r\n", "\n").split("\n")
    if lines and re.match(r"^[SB]\d+ — ", lines[0]):
        lines = lines[1:]
    return "\n".join(lines).strip()


def notes_of(slide) -> str:
    return strip_header(slide.notes_slide.notes_text_frame.text) if slide.has_notes_slide else ""


def is_credit(sh) -> bool:
    """figlib's credit box, or a one-paragraph text box that starts "Credit"."""
    if sh.name == "figlib-credit":
        return True
    if not sh.has_text_frame:
        return False
    paras = [t for t in (para_md(p) for p in sh.text_frame.paragraphs) if t]
    return len(paras) == 1 and re.match(r"(?i)credits?\b", deck.plain(paras[0])) is not None


def _is_tag(sh, slide_w) -> bool:
    if sh.name == "figlib-tag":
        return True
    want = (slide_w - Inches(0.5) - deck.TAG_W, Inches(0.12), deck.TAG_W, deck.TAG_H)
    return all(abs(a - b) <= TOL for a, b in zip((sh.left, sh.top, sh.width, sh.height), want))


def title_shape(slide):
    """figlib's title box, else the title placeholder, else a shape named "Title", else `deck._title_shape`.
    A title with no text counts as none."""
    found = None
    for sh in slide.shapes:
        if sh.has_text_frame and (sh.name == deck.TITLE_NAME or
                                  (sh.is_placeholder and sh.placeholder_format.type in TITLE_PH)):
            found = sh
            break
    if found is None:
        found = next((sh for sh in slide.shapes if sh.has_text_frame and sh.name == "Title"), None)
    if found is None:
        found = deck._title_shape(slide)
    return found if found is not None and found.text_frame.text.strip() else None


# --------------------------------------------------------------------------- slides

def _clicks(slide):
    """({shape id: click}, number of effects) from the slide's main sequence. Only an entrance effect
    on a click maps a shape to a click; the caller counts every effect it doesn't turn into a `build:`
    (exits, motion, emphasis, effects that run with the slide) as not reproduced."""
    timing = slide._element.find(qn("p:timing"))
    if timing is None:
        return {}, 0
    total = sum(1 for c in timing.iter(qn("p:cTn")) if c.get("presetClass"))
    seq = next((c for c in timing.iter(qn("p:cTn")) if c.get("nodeType") == "mainSeq"), None)
    clicks, k = {}, -1
    lst = seq.find(qn("p:childTnLst")) if seq is not None else None
    for par in (lst.findall(qn("p:par")) if lst is not None else []):
        cond = par.find(f"{qn('p:cTn')}/{qn('p:stCondLst')}/{qn('p:cond')}")
        if cond is not None and cond.get("delay") == "indefinite":
            k += 1
        for c in par.iter(qn("p:cTn")):
            tgt = c.find(".//" + qn("p:spTgt"))
            if c.get("presetClass") == "entr" and tgt is not None and k >= 0 and int(tgt.get("spid")) not in clicks:
                clicks[int(tgt.get("spid"))] = k
    return clicks, total


def _box(sh):
    return (sh.left, sh.top, sh.width, sh.height)


def _same_box(a, b) -> bool:
    return all(abs(x - y) <= TOL for x, y in zip(_box(a), _box(b)))


def _overlaps(a, b) -> bool:
    return a.left < b.left + b.width and b.left < a.left + a.width and \
        a.top < b.top + b.height and b.top < a.top + a.height


class _Media:
    """Writes each distinct media blob once into figs/, named after the first slide that uses it."""

    def __init__(self, dest: Path):
        self.dest, self.seen, self.count = dest, {}, 0

    def write(self, blob: bytes, stem: str, ext: str) -> str:
        key = hashlib.sha1(blob).hexdigest()
        if key not in self.seen:
            (self.dest / "figs").mkdir(parents=True, exist_ok=True)
            rel = f"figs/{stem}.{ext}"
            (self.dest / rel).write_bytes(blob)
            self.seen[key] = rel
            self.count += 1
        return self.seen[key]


def _picture_blob(slide, sh):
    """(bytes, ext) of a picture: its SVG when it carries one, else its image; None when neither part
    exists (a broken or linked picture)."""
    svg = sh._element.find(f".//{{{deck.NS_ASVG}}}svgBlip")
    rid = svg.get(qn("r:embed")) if svg is not None else None
    if rid is None:
        blip = sh._element.find(".//" + qn("a:blip"))
        rid = blip.get(qn("r:embed")) if blip is not None else None
    rel = slide.part.rels.get(rid) if rid else None
    if rel is None or rel.is_external:
        return None
    part = rel.target_part
    return part.blob, part.partname.ext.lower()


def _movie_blob(slide, sh):
    vf = sh._element.find(".//" + qn("a:videoFile"))
    rel = slide.part.rels.get(vf.get(qn("r:link"))) if vf is not None else None
    if rel is None or rel.is_external:
        return None
    return rel.target_part.blob, rel.target_part.partname.ext.lower()


def _kind(sh) -> str:
    tag = sh._element.tag
    if tag == qn("p:pic"):
        return "movie" if sh._element.find(".//" + qn("a:videoFile")) is not None else "picture"
    if tag == qn("p:sp"):
        return "text" if sh.has_text_frame and sh.text_frame.text.strip() else "shape"
    if tag == qn("p:graphicFrame"):
        return "table" if sh.has_table else "chart" if sh.has_chart else "object"
    if tag == qn("p:grpSp"):
        return "group"
    if tag == qn("p:cxnSp"):
        return "line"
    return "object"


def _chrome(sh, slide_h) -> bool:
    if sh.name in CHROME or sh.left is None:
        return True
    if sh.is_placeholder and sh.placeholder_format.type in FOOTER_PH:
        return True
    k = _kind(sh)
    if k in ("text", "shape") and sh.top >= slide_h - Inches(0.55):         # footer zone: rule, number
        return True
    return k == "shape" and sh.height <= Pt(6)                               # an accent rule


def _read_slide(slide, i, sid, prs, media, logos):
    """One slide -> (heading title, key lines, notes, unplaced, author)."""
    W, H = prs.slide_width, prs.slide_height
    name = slide._element.find(qn("p:cSld")).get("name") or ""
    is_title = re.fullmatch(r"[SB]\d+", name) is not None or any(
        sh.is_placeholder and sh.placeholder_format.type == PP_PLACEHOLDER.CENTER_TITLE for sh in slide.shapes)
    tsh = title_shape(slide)
    keys, unplaced, author = [], [], None
    if tsh is not None:
        title = frame_md(tsh.text_frame)
    else:
        title = name.split(" — ", 1)[1] if " — " in name else (name or f"Slide {i}")
        title = title.replace("*", "\\*")
        if not is_title:
            keys.append("title: none")
    if is_title:
        keys.insert(0, "section: title")
    elif tsh is not None and tsh.width > Inches(11.733) + TOL:
        keys.append(f"title_width: {Emu(tsh.width).inches:.2f}")

    pics, movies, texts = [], [], []
    for z, sh in enumerate(slide.shapes):
        if sh.name == "logo" and _kind(sh) == "picture":
            got = _picture_blob(slide, sh)
            if got:
                slot = "title_logo" if is_title and sh.left < W / 2 else "logo"
                logos.setdefault(slot, media.write(got[0], slot, got[1]))
                if not is_title:
                    logos["content_logo"] = True
            continue
        if (tsh is not None and sh.shape_id == tsh.shape_id) or _chrome(sh, H):
            continue
        k = _kind(sh)
        if k == "picture":
            pics.append((z, sh))
        elif k == "movie":
            movies.append(sh)
        elif k == "text":
            texts.append(sh)
        elif k == "table":
            cells = [c.text_frame.text.strip() for r in sh.table.rows for c in r.cells]
            unplaced.append(f"table {len(sh.table.rows)}x{len(sh.table.columns)} {deck._inches(sh)}: "
                            f"{' | '.join(c for c in cells if c)[:120]} -- make it a figure")
        elif k == "group":
            unplaced.append(f"group of {len(sh.shapes)} shapes {deck._inches(sh)} -- export it as a figure")
        elif k != "shape" or not sh.is_placeholder:                          # empty placeholders: nothing
            unplaced.append(f"{k} {sh.name!r} {deck._inches(sh)} -- draw it into the figure")

    def text_lines(sh):
        return [t for t in (para_md(p) for p in sh.text_frame.paragraphs) if t]

    if is_title:
        for sh in texts:
            if author is None and len(text_lines(sh)) == 1:
                author = deck.plain(text_lines(sh)[0])
            else:
                unplaced.append(f"text {deck._inches(sh)}: {frame_md(sh.text_frame, ' / ')}")
        texts = []
    rest = []
    for sh in texts:
        if _is_tag(sh, W):
            keys.append(f"tag: {frame_md(sh.text_frame)}")
        elif is_credit(sh):
            keys.append(f"credit: {frame_md(sh.text_frame)}")
        else:
            rest.append(sh)

    clicks, n_effects = _clicks(slide)
    used = 0
    n = 0

    def fig_line(sh):
        nonlocal n
        got = _picture_blob(slide, sh)
        if got is None:
            unplaced.append(f"picture {sh.name!r} {deck._inches(sh)}: its image is missing or linked")
            return None
        n += 1
        rel = media.write(got[0], f"{sid.lower()}_{n}", got[1])
        if got[1] not in BUILDABLE:          # not given a figure line: the build would fail on it
            unplaced.append(f"{rel} {deck._inches(sh)} is {got[1].upper()}: convert it to SVG or PNG and "
                            "give it a `figure:` line")
            return None
        crop = sh._element.find(".//" + qn("a:srcRect"))
        if crop is not None and any(int(crop.get(k, 0)) for k in "ltrb"):
            unplaced.append(f"{rel} was cropped in PowerPoint; this is the whole image: crop the file")
        return rel

    if movies:
        for j, mv in enumerate(sorted(movies, key=lambda s: s.left), 1):
            mp4, poster = _movie_blob(slide, mv), _picture_blob(slide, mv)
            if mp4 is None or poster is None:
                unplaced.append(f"movie {mv.name!r} {deck._inches(mv)}: linked or without a poster")
                continue
            label = ""
            # figlib centres a movie in the cell under its label, so the gap can be large
            above = [t for t in rest if t.left <= mv.left + mv.width / 2 <= t.left + t.width
                     and t.top + t.height <= mv.top + TOL]
            if above:
                lab = max(above, key=lambda t: t.top)
                label = frame_md(lab.text_frame)
                rest.remove(lab)
            keys.append(f"movie: {label} | {media.write(mp4[0], f'{sid.lower()}_movie{j}', mp4[1])} | "
                        f"{media.write(poster[0], f'{sid.lower()}_movie{j}_poster', poster[1])}")
        side = [(z, p) for z, p in pics if not any(_overlaps(p, m) for m in movies)]
        if side:
            rel = fig_line(side[0][1])
            if rel:
                keys.append(f"side: {rel}")
        for z, p in pics:
            if not side or p is not side[0][1]:
                rel = fig_line(p)
                unplaced.append(f"picture {rel} {deck._inches(p)} -- a movie slide shows movies (and one "
                                "`side:`) only")
        if len(movies) > 1 and len({_box(m) for m in movies}) < len(movies):
            unplaced.append("movies stacked in one box (an `animation:` slide?) come back side by side")
    elif pics:
        fz, fig = max(pics, key=lambda zp: (zp[1].width * zp[1].height, -zp[0]))
        rel = fig_line(fig)
        if rel:
            keys.append(f"figure: {rel}")
        if fig.shape_id in clicks:
            unplaced.append("the figure itself fades in on a click; figlib shows it with the slide")
        layers = [(z, p) for z, p in pics if z > fz and _same_box(p, fig) and p.shape_id in clicks]
        prev = None
        for z, p in sorted(layers, key=lambda zp: (clicks[zp[1].shape_id], zp[0])):
            rel = fig_line(p)
            c = clicks[p.shape_id]
            used += 1
            if rel:
                keys.append(f"{'+' if c == prev else ''}build: {rel}")
            prev = c
        for z, p in pics:
            if p is fig or any(p is q for _, q in layers):
                continue
            rel = fig_line(p)
            if rel is None:
                continue
            why = ("stacked on the figure with no click; figlib has no static overlay: flatten it into "
                   "the figure, or fade it in") if _same_box(p, fig) else "not in the figure's box"
            hint = ""
            if rel.endswith(".svg") and p.height < Inches(1.3) and b"Matplotlib" in (media.dest / rel).read_bytes():
                hint = " (an equation? its TeX isn't stored: re-type it as `equation:` or `eqpart:`)"
            unplaced.append(f"picture {rel} {deck._inches(p)} -- {why}{hint}")
    if pics or movies:
        for sh in rest:
            unplaced.append(f"text {deck._inches(sh)}: {frame_md(sh.text_frame, ' / ')} -- the builder "
                            "shows bullets only on a slide with no figure")
    else:
        for sh in rest:
            keys += ["- " + BULLET.sub("", t) for t in text_lines(sh)]
    if n_effects - used > 0:
        unplaced.append(f"{n_effects - used} animation effect(s) not reproduced (motion, exits, or effects on "
                        "shapes listed here)")
    return title, keys, notes_of(slide), unplaced, author


def import_deck(pptx: Path, dest_dir: Path) -> Imported:
    """Read `pptx` into DEST_DIR/talk.md + DEST_DIR/figs/. Refuses to overwrite an existing talk.md."""
    pptx, dest = Path(pptx).resolve(), Path(dest_dir)
    out_md = dest / "talk.md"
    if out_md.exists():
        raise FileExistsError(f"{out_md} exists; import into a new folder")
    dest.mkdir(parents=True, exist_ok=True)
    prs = Presentation(str(pptx))
    names = [s._element.find(qn("p:cSld")).get("name") for s in prs.slides]
    ids, taken = [], set()
    for nm in names:
        sid = slide_id(nm)
        ids.append(sid if sid and sid not in taken else None)
        taken.add(sid)
    nxt = max((int(s[1:]) for s in taken if s and s.startswith("S")), default=0) + 1
    unplaced = []
    for i, sid in enumerate(ids):
        if sid is None:
            ids[i] = f"S{nxt:02d}"
            if slide_id(names[i]):
                unplaced.append((ids[i], f"slide {i + 1} repeats id {slide_id(names[i])}; renumbered"))
            nxt += 1

    media, logos, blocks, author = _Media(dest), {}, [], None
    for i, (slide, sid) in enumerate(zip(prs.slides, ids), 1):
        title, keys, notes, unpl, auth = _read_slide(slide, i, sid, prs, media, logos)
        author = author or auth
        if any(HEADING.match(ln) for ln in notes.splitlines()):
            unplaced.append((sid, "a notes line looks like a slide heading and will start a new slide: edit it"))
        # one line each: a table cell's own line break would otherwise start a bullet or a key
        unpl = [" ".join(u.split()) for u in unpl]
        lines = [f"### {sid} · {title}"] + keys + [f"> unplaced: {u}" for u in unpl]
        unplaced += [(sid, u) for u in unpl]
        if notes:
            lines += ["notes:", notes]
        blocks.append("\n".join(lines))

    out_name = pptx.stem + ".pptx"
    if (dest / out_name).resolve() == pptx:
        out_name = pptx.stem + "_figlib.pptx"            # a rebuild must never overwrite its source
    front = ["---"] + ([f"author: {author}"] if author else []) + [f"out: {out_name}"]
    if logos.get("content_logo"):
        front.append(f"logo: {logos['logo']}")
    if "title_logo" in logos:
        front.append(f"title_logo: {logos['title_logo']}")
    elif "logo" in logos and not logos.get("content_logo"):
        front += [f"logo: {logos['logo']}", "logo_on: title"]
    front.append("---")
    head = (f"# Imported from {pptx.name} by figlib.importer on {date.today():%Y-%m-%d}\n\n"
            "Lines starting `> unplaced:` are what the outline can't express; the build ignores them.\n")
    out_md.write_text("\n".join(front) + "\n" + head + "\n" + "\n\n".join(blocks) + "\n", encoding="utf-8")
    return Imported(outline=out_md, slides=len(ids), pictures=media.count, unplaced=unplaced)


def import_pptx(pptx: Path, dest_dir: Path) -> Path:
    """Import `pptx` into DEST_DIR (see the module docstring); returns the outline's path. For the
    list of what didn't come through, use `import_deck`, which returns it."""
    return import_deck(pptx, dest_dir).outline


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.importer", description=__doc__.split("\n")[0])
    ap.add_argument("pptx", type=Path)
    ap.add_argument("-o", "--out", type=Path, metavar="DIR",
                    help="folder for talk.md and figs/ (default: <deck>_outline beside the deck)")
    a = ap.parse_args(argv)
    dest = a.out or a.pptx.with_name(a.pptx.stem + "_outline")
    try:
        r = import_deck(a.pptx, dest)
    except FileExistsError as e:
        print(e, file=sys.stderr)
        return 2
    print(f"wrote {r.outline}: {r.slides} slides, {r.pictures} media files in {r.outline.parent / 'figs'}")
    for sid, what in r.unplaced:
        print(f"  UNPLACED {sid}: {what}")
    print(f"build it: python -m figlib.outline {r.outline}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
