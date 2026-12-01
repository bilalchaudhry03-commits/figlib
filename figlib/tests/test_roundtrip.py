"""figlib.importer (deck -> outline) and figlib.apply_edits (hand edits -> outline), on synthetic decks."""

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches, Pt

from figlib import apply_edits, deck, importer, outline

SVG_TEXT = ('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">'
            '<rect width="200" height="100" fill="{fill}"/>'
            '<text x="10" y="60" font-family="Arial" font-size="20">A</text></svg>')

TALK = """---
author: A. Presenter
---
# A talk

### S01 · A *short* talk
section: title
notes:
Hello.

### S02 · Import in *X. laevis* is fast
title_width: 12.5
tag: Expected result
figure: figs/a.svg
build: figs/b.svg
+build: figs/c.png
build: figs/d.svg
credit: Credit: A. *Person*
notes:
Line one.

- a dash line in the notes

### S03 · Three \\*starred things
- one *two*
- three

### S04 · Said, not shown
title: none
figure: figs/a.svg
notes:
Say the title.

### S05 · Two conditions
movie: Before | figs/m1.mp4 | figs/p.png
movie: After | figs/m2.mp4 | figs/p.png
side: figs/b.svg

### B01 · Backup
figure: figs/c.png
"""


def _assets(folder):
    figs = folder / "figs"
    figs.mkdir(parents=True)
    for name, fill in (("a", "#2a78d6"), ("b", "#d62a2a"), ("d", "#2ad65a"), ("e", "#888800")):
        (figs / f"{name}.svg").write_text(SVG_TEXT.format(fill=fill), encoding="utf-8")
    Image.new("RGB", (200, 100), (40, 120, 200)).save(figs / "c.png")
    Image.new("RGB", (160, 90), (200, 200, 200)).save(figs / "p.png")
    for m in ("m1", "m2"):
        (figs / f"{m}.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + m.encode() * 64)
    return figs


def _build(tmp_path, text=TALK):
    src = tmp_path / "src"
    _assets(src)
    md = src / "talk.md"
    md.write_bytes(text.encode("utf-8"))        # LF on every OS (write_text gives CRLF on Windows)
    r = outline.build(md)
    assert r.missing == []
    return md, r.out


def _drop_fallbacks(pptx, out):
    """What a PowerPoint save was seen to do: keep each SVG, drop its PNG fallback."""
    prs = Presentation(str(pptx))
    for s in prs.slides:
        for sh in s.shapes:
            if sh._element.find(f".//{{{deck.NS_ASVG}}}svgBlip") is not None:
                del sh._element.find(".//" + deck.qn("a:blip")).attrib[deck.qn("r:embed")]
    prs.save(out)
    return out


# --------------------------------------------------------------------------- importer

def test_import_then_rebuild_is_the_same_deck(tmp_path):
    _, built = _build(tmp_path)
    saved = _drop_fallbacks(built, tmp_path / "saved.pptx")      # SVGs must still come out
    r = importer.import_deck(saved, tmp_path / "imp")
    text = r.outline.read_text(encoding="utf-8")
    assert r.unplaced == [] and "\n> unplaced" not in text
    assert "author: A. Presenter" in text and "out: saved.pptx" in text
    for line in ("### S01 · A *short* talk\nsection: title", "### S02 · Import in *X. laevis* is fast",
                 "title_width: 12.50", "tag: Expected result", "credit: Credit: A. *Person*",
                 "+build: figs/s02_3.png", "### S03 · Three \\*starred things\n- one *two*\n- three",
                 "### S04 · Said, not shown\ntitle: none", "movie: Before | figs/s05_movie1.mp4 |",
                 "side: figs/s02_2.svg", "notes:\nLine one.\n\n- a dash line in the notes\n"):
        assert line in text
    assert (tmp_path / "imp" / "figs" / "s02_1.svg").read_bytes() == \
        deck.calibri_first((tmp_path / "src" / "figs" / "a.svg").read_bytes())
    rebuilt = outline.build(r.outline)
    assert rebuilt.missing == []
    assert deck.diff(built, rebuilt.out) == []
    assert importer.import_pptx(saved, tmp_path / "imp2") == tmp_path / "imp2" / "talk.md"


def _hand_built(path, svg):
    """A deck made in PowerPoint's default template: layouts, placeholders, a table, a stray picture."""
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = "Weekly update"
    s.placeholders[1].text = "A. Presenter"
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Two results"
    body = s.placeholders[1].text_frame
    body.text = "first"
    p = body.add_paragraph()
    p.text, p.level = "a detail", 1
    s.notes_slide.notes_text_frame.text = "Say why."
    s = prs.slides.add_slide(prs.slide_layouts[5])                   # title only
    s.shapes.title.text = "A figure"
    big = s.shapes.add_picture(str(svg), Inches(1), Inches(2), Inches(6), Inches(3))
    big.crop_left = 0.25                                                    # PowerPoint's crop tool
    s.shapes.add_picture(str(svg), Inches(8), Inches(2), Inches(1), Inches(0.5))
    table = s.shapes.add_table(2, 2, Inches(8), Inches(4), Inches(3), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "k", "a\n- b"           # a cell's line break
    tb = s.shapes.add_textbox(Inches(1), Inches(5.2), Inches(6), Inches(0.5))
    tb.text_frame.text = "a caption"
    tb.text_frame.paragraphs[0].runs[0].font.size = Pt(12)
    prs.save(path)
    return big


def test_hand_built_deck_lists_what_it_cannot_place(tmp_path):
    png = tmp_path / "x.png"
    Image.new("RGB", (200, 100), (10, 10, 10)).save(png)
    _hand_built(tmp_path / "hand.pptx", png)
    r = importer.import_deck(tmp_path / "hand.pptx", tmp_path / "imp")
    text = r.outline.read_text(encoding="utf-8")
    assert "author: A. Presenter" in text
    assert "### S01 · Weekly update\nsection: title" in text
    assert "### S02 · Two results\n- first\n- a detail\nnotes:\nSay why." in text
    assert "### S03 · A figure\nfigure: figs/s03_1.png" in text
    what = [w for sid, w in r.unplaced if sid == "S03"]
    assert len(what) == 4 and what[0].startswith("table 2x2") and "was cropped" in what[1] \
        and "not in the figure's box" in what[2] and what[3].startswith("text ") and "a caption" in what[3]
    # the parser must read the outline as if the `> unplaced:` lines weren't there
    bare = "\n".join(ln for ln in text.splitlines() if not ln.startswith("> unplaced"))
    assert text.count("\n> unplaced:") == 4 and outline.parse(text) == outline.parse(bare)
    assert outline.parse(text)[2]["bullets"] == []
    assert outline.build(r.outline).missing == []


def test_import_never_overwrites_an_outline(tmp_path):
    _, built = _build(tmp_path)
    importer.import_deck(built, tmp_path / "imp")
    with pytest.raises(FileExistsError):
        importer.import_deck(built, tmp_path / "imp")
    assert importer.main([str(built), "-o", str(tmp_path / "imp")]) == 2


def test_markup_moves_spaces_out_of_italics_and_escapes_stars():
    assert importer.markup([("Import in ", False), ("X. laevis ", True), ("eggs*", False)]) == \
        "Import in *X. laevis* eggs\\*"
    assert importer.canon("*a* *b*") == importer.canon("*a b*") == "*a b*"
    assert importer.strip_header("S04 — Old title\n\nbody\vmore") == "body\nmore"
    assert importer.slide_id("S01") == "S01" and importer.slide_id("B02 — x") == "B02"
    assert importer.slide_id("S1x") is None and importer.slide_id(None) is None


# --------------------------------------------------------------------------- apply_edits

def _edit(built, out, tmp_path):
    """Hand edits of each kind apply_edits handles or reports."""
    ed = Presentation(str(built))
    s2, s3, s4 = list(ed.slides)[1:4]
    t = next(sh for sh in s2.shapes if sh.name == deck.TITLE_NAME)
    p = t.text_frame.paragraphs[0]
    for r in list(p.runs):
        p._p.remove(r._r)
    for text, ital in (("Import into ", False), ("X. laevis ", True), ("oocytes", False)):
        r = p.add_run()
        r.text, r.font.italic = text, ital
    deck._text(s2, (0, Inches(5.6), Inches(3), Inches(0.4)), "a stray box", pt=18, color=deck.INK)
    cr = next(sh for sh in s2.shapes if sh.name == "figlib-credit")
    cr.text_frame.paragraphs[0].runs[0].text = "Credit: C. Third"             # credit changed
    for r in cr.text_frame.paragraphs[0].runs[1:]:
        r.text = ""
    s2.notes_slide.notes_text_frame.text = s2.notes_slide.notes_text_frame.text.replace("Line one.", "Line one, now.")
    pic = next(sh for sh in s2.shapes if sh.shape_type == 13)
    pic.left += Inches(1)                                                     # moved
    old = [sh for sh in s4.shapes if sh.shape_type == 13][0]                   # S04: replaced in place
    new = deck.add_figure(s4, tmp_path / "src" / "figs" / "e.svg", (old.left, old.top, old.width, old.height),
                          tmp_path / "cache")
    old._element.getparent().remove(old._element)
    assert (new.left, new.top) == (old.left, old.top)
    deck._text(s4, (Inches(0.1), Inches(6.6), Inches(4), Inches(0.4)), "Credit: B. Other", pt=18, color=deck.INK)
    s3.notes_slide.notes_text_frame.text = "S03 — Three *starred things\n\nNew notes.\nTwo lines."
    ids = ed.slides._sldIdLst
    ed.part.drop_rel(ids[4].rId)
    ids.remove(ids[4])                                                        # S05 deleted
    ed.save(out)
    return out


def test_apply_edits_titles_notes_credit_and_reports_the_rest(tmp_path):
    md, built = _build(tmp_path)
    edited = _edit(built, tmp_path / "edited.pptx", tmp_path)
    before = md.read_bytes()

    applied, skipped = apply_edits.apply(built, edited, md, dry_run=True)
    assert md.read_bytes() == before and not md.with_name("talk.md.bak").exists()

    applied, skipped = apply_edits.apply(built, edited, md)
    assert md.with_name("talk.md.bak").read_bytes() == before
    assert [(e.slide, e.kind) for e in applied] == [("S02", "title"), ("S02", "notes"), ("S02", "credit"),
                                                    ("S03", "notes"), ("S04", "credit")]
    expected = before.decode().replace("Line one.\n", "Line one, now.\n").replace(
        "credit: Credit: A. *Person*\n", "credit: Credit: C. Third\n").replace(
        "### S02 · Import in *X. laevis* is fast", "### S02 · Import into *X. laevis* oocytes").replace(
        "- three\n", "- three\nnotes:\nNew notes.\nTwo lines.\n").replace(
        "figure: figs/a.svg\nnotes:\nSay the title.", "figure: figs/a.svg\ncredit: Credit: B. Other\nnotes:\n"
                                                       "Say the title.")
    assert md.read_bytes().decode("utf-8") == expected
    kinds = {(e.slide, e.kind) for e in skipped}
    assert kinds == {("S05", "deleted-slide"), ("S02", "text+"), ("S02", "moved"), ("S04", "replaced")}
    assert "### S05 ·" in md.read_text(encoding="utf-8")                      # never deleted
    assert all(" -- " in e.detail for e in skipped)                           # each says what to do

    again, _ = apply_edits.apply(built, edited, md)                           # idempotent
    assert all("(already in the outline)" in e.detail for e in again) and md.read_text(encoding="utf-8") == expected


def test_apply_edits_keeps_crlf_and_skips_conflicts(tmp_path):
    md, built = _build(tmp_path)
    edited = _edit(built, tmp_path / "edited.pptx", tmp_path)
    crlf = md.read_text(encoding="utf-8").replace("Import in *X. laevis* is fast", "Changed since the build")
    md.write_bytes(crlf.replace("\n", "\r\n").encode("utf-8"))
    applied, skipped = apply_edits.apply(built, edited, md)
    assert ("S02", "title") in {(e.slide, e.kind) for e in skipped}
    assert "conflict" in next(e.detail for e in skipped if e.kind == "title")
    out = md.read_bytes()
    assert b"### S02 \xc2\xb7 Changed since the build\r\n" in out
    assert b"credit: Credit: B. Other\r\n" in out and out.count(b"\n") == out.count(b"\r\n")
    assert {(e.slide, e.kind) for e in applied} == {("S02", "notes"), ("S02", "credit"), ("S03", "notes"),
                                                    ("S04", "credit")}
    assert b"Line one, now.\r\n" in out and b"credit: Credit: C. Third\r\n" in out


def test_apply_edits_skips_an_id_two_slides_carry(tmp_path):
    md, built = _build(tmp_path)
    ed = Presentation(str(built))
    s3 = list(ed.slides)[2]
    s3.notes_slide.notes_text_frame.text = "edited"
    copy = ed.slides.add_slide(ed.slide_layouts[6])                          # "Duplicate Slide" keeps the name
    deck.set_slide_name(copy, s3._element.find(deck.qn("p:cSld")).get("name"))
    ed.save(tmp_path / "edited.pptx")
    before = md.read_bytes()
    applied, skipped = apply_edits.apply(built, tmp_path / "edited.pptx", md)
    assert applied == [] and md.read_bytes() == before
    assert {(e.slide, e.kind) for e in skipped} == {("S03", "notes"), ("S03", "added-slide")}
    assert all("two slides named S03" in e.detail for e in skipped)
