"""figlib.outline: front matter, the slide format, and an end-to-end build."""

import json

import pytest
from pptx import Presentation

from conftest import SVG
from figlib import outline

OUTLINE = """---
author: A. Presenter
root: assets
---
# My talk

Notes to self above the first slide are ignored.
### Not a slide: no id

### S01 · A title slide
section: title

### S02 · Import is faster than diffusion
figure: fig.svg
build: fig_L2.svg
notes:
Say the number.
- this dash line is a note, not a bullet

### S03 · Three things
- one
- two

### B01 · Backup with a missing figure
figure: nope.svg
notes:
[DRAFT] check this
"""


def _write(tmp_path, text=OUTLINE):
    (tmp_path / "assets").mkdir()
    for name in ("fig.svg", "fig_L2.svg"):
        (tmp_path / "assets" / name).write_text(SVG, encoding="utf-8")
    md = tmp_path / "talk.md"
    md.write_text(text, encoding="utf-8")
    return md


def test_front_matter_splits_and_rejects_unknown_keys():
    meta, body = outline.front_matter("---\nauthor: X\n---\n### S01 · T\n")
    assert meta == {"author": "X"} and body == "### S01 · T"
    assert outline.front_matter("### S01 · T") == ({}, "### S01 · T")
    with pytest.raises(ValueError, match="autor"):
        outline.front_matter("---\nautor: X\n---\n")
    with pytest.raises(ValueError, match="never closed"):
        outline.front_matter("---\nauthor: X\n")


def test_parse_needs_an_id_and_keeps_notes_verbatim():
    slides = outline.parse(outline.front_matter(OUTLINE)[1])
    assert [s["id"] for s in slides] == ["S01", "S02", "S03", "B01"]
    s02 = slides[1]
    assert s02["builds"] == [("fig", "fig_L2.svg", False)] and s02["bullets"] == []
    assert "- this dash line is a note, not a bullet" in s02["notes"]
    assert slides[2]["bullets"] == ["one", "two"]


def test_equation_after_figure_is_a_click_and_derivation_splits():
    s = outline.parse("### S01 · T\nfigure: f.svg\nequation: a = b @x=0.25\n"
                      "derivation: x >> = y\n")[0]
    assert s["equation"] == "a = b" and s["equation_x"] == 0.25
    assert s["builds"] == [("eq", "a = b", False), ("deq", (0, 0), False), ("deq", (0, 1), False)]
    with pytest.raises(ValueError, match="one `equation:`"):
        outline.parse("### S01 · T\nequation: a\nequation: b\n")


def test_build_end_to_end(tmp_path):
    r = outline.build(_write(tmp_path))
    assert r.out == tmp_path / "talk.pptx" and r.out.exists()
    assert (r.main, r.backup) == (3, 1)
    assert r.missing == [("B01", "nope.svg")] and r.drafts == ["B01"]
    prs = Presentation(r.out)
    assert len(prs.slides) == 4
    texts = [sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame]
    assert "A. Presenter" in texts
    s02 = prs.slides[1]
    assert sum(sh.shape_type == 13 for sh in s02.shapes) == 2          # figure + one build layer
    assert s02.notes_slide.notes_text_frame.text.startswith("S02 — Import is faster than diffusion\n\nSay")


def test_cli_exits_1_on_missing_and_honours_out(tmp_path):
    md = _write(tmp_path)
    assert outline.main([str(md), "-o", str(tmp_path / "x.pptx")]) == 1
    assert (tmp_path / "x.pptx").exists()
    md.write_text(OUTLINE.split("### B01")[0], encoding="utf-8")
    assert outline.main([str(md)]) == 0


def test_starter_builds_clean_and_refuses_a_full_folder(tmp_path):
    md = outline.starter(tmp_path / "talk")
    r = outline.build(md)
    assert r.missing == [] and (r.main, r.backup) == (4, 1)
    with pytest.raises(FileExistsError):
        outline.starter(tmp_path / "talk")


def test_no_logo_means_no_slot_and_a_missing_logo_is_reported(tmp_path):
    md = _write(tmp_path, OUTLINE.split("### B01")[0])
    prs = Presentation(outline.build(md).out)
    assert not [sh for s in prs.slides for sh in s.shapes if sh.name.startswith("logo")]
    md.write_text(OUTLINE.replace("root: assets", "root: assets\nlogo: shield.png").split("### B01")[0], encoding="utf-8")
    assert outline.build(md).missing == [("logo", "shield.png")]


def test_handout_flattens_animations_to_their_final_frame(tmp_path):
    from PIL import Image
    for name in ("a_base.png", "a_dot.png", "a_final.png"):
        Image.new("RGBA", (400, 200), (42, 120, 214, 255)).save(tmp_path / name)
    man = {"canvas": [400, 200], "layers": [{"id": "base", "png": "a_base.png"}, {"id": "dot", "png": "a_dot.png"}],
           "steps": [[[["in", "dot", 300]]]], "final": "a_final.png"}
    (tmp_path / "a_anim.json").write_text(json.dumps(man), encoding="utf-8")
    md = tmp_path / "talk.md"
    md.write_text("### S01 · Moves\nanimation: a_anim.json\n", encoding="utf-8")
    live = Presentation(outline.build(md).out).slides[0]
    r = outline.build(md, handout=True)
    assert r.out.name == "talk_handout.pptx" and r.stacked == []
    flat = Presentation(r.out).slides[0]
    pics = lambda s: [sh for sh in s.shapes if sh.shape_type == 13]
    assert len(pics(live)) == 2 and len(pics(flat)) == 1
    assert "<p:anim" not in flat._element.xml and "<p:set" not in flat._element.xml
    del man["final"]                                             # an older manifest: no final frame
    (tmp_path / "a_anim.json").write_text(json.dumps(man), encoding="utf-8")
    assert outline.build(md, handout=True).stacked == ["S01"]


def test_build_reports_near_wrap_titles(tmp_path):
    from figlib import deck
    title = "Import is faster than diffusion for every cargo we measured"
    width_in = deck._measure(True)(title + " x", 30) / 0.996 / 72
    md = tmp_path / "talk.md"
    md.write_text(f"### S01 · {title} x\ntitle_width: {width_in:.4f}\n- one\n\n### S02 · Fine\n- two\n",
                  encoding="utf-8")
    r = outline.build(md)
    assert [sid for sid, _, _ in r.near_wrap] == ["S01"]


GENERALS_KEYS = """---
body_pt: 26
---
### S01 · Import in *X. laevis* eggs
eqpart: a
eqpart: + b
eqpart: - c
figure: fig.svg
build: fig_L2.svg
+eqpart: + d
dim: 1,2
credit: Credit: A. *Person*
tag: Expected result
notes:
n
"""


def test_parse_joins_eqparts_dims_and_keeps_plain_title():
    s = outline.parse(outline.front_matter(GENERALS_KEYS)[1])[0]
    assert s["title"] == "Import in X. laevis eggs" and s["title_md"] == "Import in *X. laevis* eggs"
    assert s["eqparts"] == ["a", "+ b", "- c", "+ d"]
    assert s["builds"] == [("fig", "fig_L2.svg", False), ("ep", 3, True), ("dim", [1, 2], False)]
    assert s["credit"] == "Credit: A. *Person*" and s["tag"] == "Expected result"
    with pytest.raises(ValueError, match="S01: unclosed"):
        outline.parse("### S01 · An *open title\n")


def test_generals_keys_build(tmp_path):
    r = outline.build(_write(tmp_path, GENERALS_KEYS.replace("---\nbody", "---\nroot: assets\nbody")))
    assert r.missing == []
    slide = Presentation(r.out).slides[0]
    title = next(sh for sh in slide.shapes if sh.name == "figlib-title")
    assert [(x.text, bool(x.font.italic)) for x in title.text_frame.paragraphs[0].runs] == \
        [("Import in ", False), ("X. laevis", True), (" eggs", False)]
    assert slide._element.find(".//" + "{http://schemas.openxmlformats.org/presentationml/2006/main}cSld"
                               ).get("name") == "S01 — Import in X. laevis eggs"
    names = [sh.name for sh in slide.shapes]
    assert names.count("figlib-veil") == 1 and "figlib-credit" in names and "figlib-tag" in names
    xml = slide._element.xml
    # click 1: the layer and piece d together; click 2: the veil over pieces 1-2
    assert xml.count('nodeType="clickEffect"') == 2 and xml.count('presetClass="entr"') == 3
    credit = next(sh for sh in slide.shapes if sh.name == "figlib-credit")
    assert credit.top + credit.height == 6858000 - 457200          # stands on the footer rule


def test_equation_and_eqpart_refuse_to_share(tmp_path):
    with pytest.raises(ValueError, match="S01: `equation:` and `eqpart:`"):
        outline.build(_write(tmp_path, "### S01 · T\nfigure: fig.svg\nequation: a\neqpart: b\n"))


@pytest.mark.parametrize("body, msg", [
    ("- an *open bullet\n", "S01: unclosed"),
    ("- a **bold** bullet\n", "S01: \\*\\* in"),
    ("eqpart: a\n- one\n", "S01: `eqpart:` needs"),
    ("eqpart: a\nfigure: fig.svg\ndim: 3\n", "S01: `dim:` \\[3\\]"),
])
def test_slide_errors_name_the_slide(tmp_path, body, msg):
    with pytest.raises(ValueError, match=msg):
        outline.build(_write(tmp_path, "### S01 · T\n" + body))


def test_title_none_hides_the_title_and_grows_the_figure(tmp_path):
    md = _write(tmp_path, "---\nroot: assets\n---\n### S01 · Shown\nfigure: fig.svg\n"
                          "### S02 · Said, *not* shown\ntitle: none\nfigure: fig.svg\n"
                          "### S03 · Tagged\ntitle: none\ntag: Expected result\nfigure: fig.svg\n")
    shown, hidden, tagged = Presentation(outline.build(md).out).slides
    pic = lambda s: next(sh for sh in s.shapes if sh.shape_type == 13)     # noqa: E731
    assert not any(sh.name == "figlib-title" for sh in hidden.shapes)
    assert hidden._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}cSld"
                                ).get("name") == "S02 — Said, not shown"
    assert "S02 — Said, not shown" in hidden.notes_slide.notes_text_frame.text
    assert pic(hidden).height > pic(shown).height and pic(hidden).top < pic(shown).top
    tag = next(sh for sh in tagged.shapes if sh.name == "figlib-tag")
    assert pic(tagged).top >= tag.top + tag.height


def test_theme_front_matter(tmp_path):
    md = _write(tmp_path, "---\nbody_pt: 28\nrule: band\n---\n### S01 · T\n- one\n")
    slide = Presentation(outline.build(md).out).slides[0]
    sizes = {r.font.size.pt for sh in slide.shapes if sh.has_text_frame
             for p in sh.text_frame.paragraphs for r in p.runs if r.text.startswith("•")}
    assert sizes == {28}


# --------------------------------------------------------------------------- theme, layouts, rules, timing, cite

def _rule_fill(slide):
    from figlib import deck
    rects = [sh for sh in slide.shapes if sh.shape_type == 1 and sh.width == deck.SLIDE_W]   # the full-width rule
    return str(rects[0].fill.fore_color.rgb)


def test_accent_default_template_and_override(tmp_path):
    from test_deck import _template
    md = _write(tmp_path, "### S01 · T\n- one\n")
    r = outline.build(md)
    assert _rule_fill(Presentation(r.out).slides[0]) == "52514E" and r.unmeasured_fonts == []
    _template(tmp_path / "brand.potx")
    md.write_text("---\ntheme: brand.potx\n---\n### S01 · T\n- one\n", encoding="utf-8")
    r = outline.build(md)
    slide = Presentation(r.out).slides[0]
    assert _rule_fill(slide) == "1F6FB2" and r.unmeasured_fonts == ["Aptos Display", "Aptos"]
    title = next(sh for sh in slide.shapes if sh.name == "figlib-title")
    assert title.text_frame.paragraphs[0].runs[0].font.name == "Aptos Display"
    md.write_text("---\ntheme: brand.potx\naccent: #F58025\n---\n### S01 · T\n- one\n", encoding="utf-8")
    assert _rule_fill(Presentation(outline.build(md).out).slides[0]) == "F58025"
    md.write_text("---\naccent: orange\n---\n### S01 · T\n", encoding="utf-8")
    with pytest.raises(ValueError, match="6 hex digits"):
        outline.build(md)


LAYOUTS = """---
root: assets
---
### S01 · Part two
layout: section

### S02 · Import is faster than diffusion
layout: statement

### S03 · Edge to edge
layout: full
figure: fig.svg
alt: A blue *rectangle*

### S04 · Figure and bullets
layout: split
figure: fig.svg
build: fig_L2.svg
reveal: bullets
- first
- second

### S05 · Three panels
grid: fig.svg | fig.svg | fig.svg
grid: fig.svg

### S06 · A table
table: t.csv
"""


def test_layouts_build(tmp_path):
    from figlib import deck
    md = _write(tmp_path, LAYOUTS)
    (tmp_path / "assets" / "t.csv").write_text("Cargo,Kd (nM)\nAlpha,12\nBeta,3.5\n", encoding="utf-8")
    r = outline.build(md)
    assert r.missing == []
    sec, stm, full, split, grid, table = Presentation(r.out).slides
    names = lambda s: [sh.name for sh in s.shapes]                         # noqa: E731
    pics = lambda s: [sh for sh in s.shapes if sh.shape_type == 13]        # noqa: E731
    assert "figlib-footer" in names(sec) and names(stm) == ["figlib-title"]
    (pic,) = pics(full)
    assert pic.width == deck.SLIDE_W and pic.top == (deck.SLIDE_H - pic.height) // 2 and len(full.shapes) == 1
    assert pic._element.nvPicPr.cNvPr.get("descr") == "A blue rectangle"
    fig, layer = pics(split)
    bullets = [sh for sh in split.shapes if sh.name == "figlib-bullet"]
    assert len(bullets) == 2 and all(b.left > fig.left + fig.width for b in bullets)
    assert fig._element.nvPicPr.cNvPr.get("descr") == "Figure and bullets"        # default: the title
    xml = split._element.xml
    assert xml.count('nodeType="clickEffect"') == 3                         # layer, then each bullet
    order = [int(x) for x in __import__("re").findall(r'spTgt spid="(\d+)"', xml)[::2]]
    assert order == [layer.shape_id] + [b.shape_id for b in bullets]
    assert len(pics(grid)) == 4 and len({(p.width, p.height) for p in pics(grid)}) == 1
    tbl = next(sh for sh in table.shapes if sh.has_table).table
    assert tbl.cell(0, 1).text == "Kd (nM)" and tbl.cell(2, 1).text == "3.5"


@pytest.mark.parametrize("body, msg", [
    ("layout: sideways\n", "S01: `layout: sideways`"),
    ("layout: section\nfigure: fig.svg\n", "shows the title alone; it has figure:"),
    ("layout: full\nfigure: fig.svg\ntag: x\n", "`layout: full` is one `figure:`"),
    ("layout: split\nfigure: fig.svg\n", "needs a `figure:` and `- ` bullets"),
    ("grid: fig.svg\nfigure: fig.svg\n", "one of figure:, grid:"),
    ("table: t.csv\n- one\n", "not with a grid or table"),
    ("reveal: bullets\n", "the only reveal is `reveal: bullets`"),
    ("figure: fig.svg\ncaption: n = 3\n", "S01: `caption:` .*`rules: relaxed`"),
])
def test_new_key_errors_name_the_slide(tmp_path, body, msg):
    with pytest.raises(ValueError, match=msg):
        outline.build(_write(tmp_path, "---\nroot: assets\n---\n### S01 · T\n" + body))


def test_table_that_cannot_fit_names_the_slide(tmp_path):
    md = _write(tmp_path, "---\nroot: assets\n---\n### S01 · T\ntable: big.csv\n")
    (tmp_path / "assets" / "big.csv").write_text("\n".join(f"row {i},{i}" for i in range(40)), encoding="utf-8")
    with pytest.raises(ValueError, match="S01: big.csv: .*at 18 pt"):
        outline.build(md)


def test_relaxed_rules_allow_a_grey_caption(tmp_path):
    from figlib import deck
    md = _write(tmp_path, "---\nroot: assets\nrules: relaxed\n---\n### S01 · T\nfigure: fig.svg\ncaption: n = 3 embryos\n")
    slide = Presentation(outline.build(md).out).slides[0]
    cap = next(sh for sh in slide.shapes if sh.name == "figlib-caption")
    pic = next(sh for sh in slide.shapes if sh.shape_type == 13)
    run = cap.text_frame.paragraphs[0].runs[0]
    assert run.font.size.pt == deck.CAPTION_PT and str(run.font.color.rgb) == "52514E"
    assert cap.top >= pic.top + pic.height and cap.top + cap.height <= deck.SLIDE_H - deck.Inches(0.5)


def test_timing_report_and_cli(tmp_path, capsys):
    words = " ".join(["word"] * 400)                                       # 400 / 130 wpm = 3.1 min
    md = tmp_path / "talk.md"
    md.write_text(f"---\nminutes: 10\n---\n### S01 · A\n- a\nnotes:\n{words}\n### S02 · B\n- b\n"
                  f"### B01 · Backup\n- c\nnotes:\n{words}\n", encoding="utf-8")
    assert outline.main([str(md)]) == 0
    r = outline.build(md)
    assert r.minutes == 10 and dict(r.timing)["S01"] == pytest.approx(400 / 130 * 60)
    assert r.talk_minutes == pytest.approx(400 / 130)                      # backup excluded
    out = capsys.readouterr().out
    assert "3.1 min of main-deck notes at 130 wpm (target 10 min)" in out
    assert "no notes: S02" in out and "LONG S01: 3.1 min" in out and "LONG B01" in out


def test_cite_line_with_credit_and_failures(tmp_path, monkeypatch, capsys):
    from figlib import deck
    calls = []

    def fake(doi):
        calls.append(doi)
        if doi == "10.1/ok":
            return {"author": [{"family": "Smith"}, {"family": "Jones"}, {"family": "Wu"}],
                    "short-container-title": ["J. Cell Biol."], "issued": {"date-parts": [[2020]]}}
        if doi == "10.1/gone":
            raise LookupError("Crossref HTTP 404")
        raise OSError("Crossref unreachable")
    monkeypatch.setattr(deck, "_crossref_get", fake)
    md = _write(tmp_path, "---\nroot: assets\n---\n### S01 · T\nfigure: fig.svg\ncredit: Credit: A. Person\n"
                          "cite: 10.1/ok\ncite: 10.1/gone\n### S02 · U\n- x\ncite: 10.1/down1\ncite: 10.1/down2\n")
    assert outline.main([str(md)]) == 0                                     # failures never fail the build
    assert "CITE S01: 10.1/gone shown as the DOI" in capsys.readouterr().out
    r = outline.build(md)
    s1, s2 = Presentation(r.out).slides
    line = next(sh for sh in s1.shapes if sh.name == "figlib-credit")
    assert line.text_frame.text == "Credit: A. Person; Smith et al., J. Cell Biol. 2020; 10.1/gone"
    assert line.width == deck.CITE_W and line.text_frame.paragraphs[0].runs[0].font.size.pt == 18
    pic = next(sh for sh in s1.shapes if sh.shape_type == 13)
    assert pic.top + pic.height <= line.top                                 # the figure stops above the line
    assert [(sid, d) for sid, d, _ in r.cite_failed] == [("S01", "10.1/gone"), ("S02", "10.1/down1"),
                                                          ("S02", "10.1/down2")]
    assert "10.1/down2" not in calls                                        # offline after the first failure
    assert next(sh for sh in s2.shapes if sh.name == "figlib-credit").text_frame.text == "10.1/down1; 10.1/down2"


def test_build_reports_figure_type_too_small_as_placed(tmp_path):
    (tmp_path / "assets").mkdir()
    small = ('<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="700" viewBox="0 0 1600 700">'
             '<text x="10" y="50" font-size="11">tiny</text></svg>')
    big = small.replace('font-size="11"', 'font-size="40"')
    outl = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50"><path d="M0 0h10v10z"/></svg>')
    for name, text in (("small.svg", small), ("big.svg", big), ("paths.svg", outl)):
        (tmp_path / "assets" / name).write_text(text, encoding="utf-8")
    md = tmp_path / "talk.md"
    md.write_text("---\nroot: assets\n---\n### S01 · A\nfigure: small.svg\n### S02 · B\nfigure: big.svg\n"
                  "### S03 · C\nfigure: paths.svg\n", encoding="utf-8")
    r = outline.build(md)
    assert [sid for sid, _ in r.small] == ["S01"] and "small.svg" in r.small[0][1]
    assert r.unsized == [("S03", "paths.svg")]
