"""figlib.deck: geometry, SVG embedding, movies, and the no-secondary-text linter."""

import zipfile

import pytest
from PIL import Image
from pptx.util import Emu, Inches, Pt

from figlib import deck

def _deck_with_content(theme):
    prs = deck.new_presentation()
    deck.title_slide(prs, theme, "A title", "A. Presenter")
    s, box = deck.content_slide(prs, theme, "Content", "Aim 1 · 2")
    deck.bullets(s, box, ["one", "two"], theme)
    return prs, s, box


def test_slide_is_exact_16x9():
    prs = deck.new_presentation()
    assert (prs.slide_width, prs.slide_height) == (12192000, 6858000)
    assert "type" not in prs._element.find(deck.qn("p:sldSz")).attrib


def test_svg_rides_on_png_blip(tmp_path, svg_file):
    svg = svg_file
    prs, s, box = _deck_with_content(deck.Theme())
    pic = deck.add_figure(s, svg, box, tmp_path / "cache")
    assert pic.width / pic.height == pytest.approx(2.0, rel=0.01)
    out = tmp_path / "d.pptx"
    prs.save(out)
    names = zipfile.ZipFile(out).namelist()
    assert any(n.endswith(".svg") for n in names)
    assert any(n.endswith(".png") for n in names)


def test_movie_embeds_with_poster(tmp_path):
    poster = tmp_path / "p.png"
    Image.new("RGB", (160, 90), "white").save(poster)
    mp4 = tmp_path / "m.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")  # content is not parsed by python-pptx
    prs, s, box = _deck_with_content(deck.Theme())
    deck.add_movie(s, mp4, poster, box)
    out = tmp_path / "d.pptx"
    prs.save(out)
    assert any(n.endswith(".mp4") for n in zipfile.ZipFile(out).namelist())


def test_every_theme_lints_clean():
    for rule in ("bottom", "band", "title"):
        for logo_on in ("all", "title"):
            prs, *_ = _deck_with_content(deck.Theme(rule=rule, logo_on=logo_on))
            assert deck.lint_deck(prs) == [], (rule, logo_on)


def test_lint_catches_grey_subtitle_and_small_caption():
    theme = deck.Theme()
    prs, s, box = _deck_with_content(theme)
    deck._text(s, (Inches(1), Inches(6), Inches(5), Inches(0.4)), "n = 96 frames",
               pt=12, color="000000")
    deck._text(s, (Inches(1), Inches(2), Inches(5), Inches(0.4)), "a subtitle",
               pt=20, color=deck.MUTED)
    errs = deck.lint_deck(prs)
    assert any("12pt" in e for e in errs)
    assert any("grey" in e for e in errs)


def test_footer_is_exempt_by_name_not_position():
    prs, s, _ = _deck_with_content(deck.Theme())
    tb = deck._text(s, (Inches(1), Inches(7), Inches(5), Inches(0.3)), "caption", pt=11,
                    color=deck.MUTED)
    assert deck.lint_deck(prs), "a low-sitting caption must not pass as a footer"
    tb.name = deck.FOOTER_NAME
    assert deck.lint_deck(prs) == []


def test_bullets_have_no_levels():
    prs, s, box = _deck_with_content(deck.Theme())
    tb = deck.bullets(s, box, ["a", "b"], deck.Theme())
    assert all(p.level == 0 for p in tb.text_frame.paragraphs)
    assert all(r.font.size >= Pt(deck.MIN_BODY_PT) for p in tb.text_frame.paragraphs
               for r in p.runs)


def test_anim_writes_playable_outputs(tmp_path):
    import numpy as np

    from figlib import anim
    frames = (np.full((91, 161, 3), i * 20, np.uint8) for i in range(10))  # odd dims
    out = anim.write(frames, tmp_path / "clip", fps=10, gif_width=80, contact_n=4)
    assert out.n_frames == 10
    for p in (out.mp4, out.gif, out.poster, out.contact):
        assert p.exists() and p.stat().st_size > 0
    # thumbnail() never upscales, so 4 columns of the 161x91 frame, one row
    assert Image.open(out.contact).size == (4 * 161, 91)


def test_anim_long_dark_clip_skips_gif_and_is_not_clipped(tmp_path):
    import numpy as np

    from figlib import anim
    dark = (14, 17, 22)
    frames = (np.full((40, 64, 3), dark, np.uint8) for _ in range(50))   # 25 s at 2 fps
    out = anim.write(frames, tmp_path / "dark", fps=2, contact_n=3, bg=dark)
    assert out.gif is None                       # > GIF_MAX_S, not asked for
    assert out.clipped == ()                     # a uniform dark frame matches bg=dark
    assert Image.open(out.contact).size == (4 * 64, 40)   # 4 columns, one row of 3 thumbs


def test_anim_poster_defaults_to_middle_and_delivery_copy(tmp_path):
    import numpy as np

    from figlib import anim
    frames = (np.full((40, 64, 3), 0 if i < 5 else 200, np.uint8) for i in range(10))
    out = anim.write(frames, tmp_path / "fade", fps=10, gif=False, contact_n=0)
    assert np.asarray(Image.open(out.poster).convert("L")).mean() > 150   # not the black frame 0
    small = anim.delivery_copy(out.mp4, height=20)
    assert small.name == "fade_send.mp4" and small.stat().st_size > 0


def test_touches_edge_flags_content_on_border():
    import numpy as np

    from figlib import anim
    a = np.full((20, 30, 3), 255, np.uint8)
    a[5:10, 5:10] = 0
    assert not anim.touches_edge(a)
    a[0, 12] = (213, 94, 0)
    assert anim.touches_edge(a)


def test_calibri_first_fixes_carlito_only_mathtext():
    svg = (b'<svg><text style="font-size: 9px; font-family: \'Carlito\'">k</text>'
           b'<text style="font-family: \'Calibri\', \'Carlito\'; fill: #000">a</text>'
           b'<text font-family="Arial, sans-serif">b</text></svg>')
    out = deck.calibri_first(svg).decode()
    assert "font-family: 'Calibri', 'Carlito'\"" in out
    assert out.count("Calibri") == 3          # the already-correct one is untouched
    assert 'font-family="Calibri, Arial, sans-serif"' in out


def test_build_on_click_fades_each_layer_in_order(tmp_path, svg_file):
    svg = svg_file
    prs, s, box = _deck_with_content(deck.Theme())
    pics = [deck.add_figure(s, svg, box, tmp_path / "cache") for _ in range(3)]
    deck.build_on_click(s, pics[1:], dur_ms=100)
    out = tmp_path / "d.pptx"
    prs.save(out)
    from pptx import Presentation
    sld = Presentation(out).slides[1]._element
    timing = sld.find(deck.qn("p:timing"))
    assert timing is not None and sld[-1] is timing          # after cSld/clrMapOvr
    effects = timing.findall(".//" + deck.qn("p:animEffect"))
    assert [e.get("filter") for e in effects] == ["fade", "fade"]
    targets = [t.get("spid") for t in timing.findall(".//" + deck.qn("p:spTgt"))]
    want = [str(p.shape_id) for p in pics[1:]]
    assert targets == [want[0], want[0], want[1], want[1]]   # set + fade per layer
    ids = [int(c.get("id")) for c in timing.iter(deck.qn("p:cTn"))]
    assert len(ids) == len(set(ids))
    assert {c.find(deck.qn("p:cBhvr")).find(deck.qn("p:cTn")).get("dur") for c in effects} == {"100"}


def test_animate_moves_accumulate_and_phases_chain(tmp_path, svg_file):
    svg = svg_file
    prs, s, box = _deck_with_content(deck.Theme())
    a, b = (deck.add_figure(s, svg, box, tmp_path / "cache") for _ in range(2))
    W, H = prs.slide_width, prs.slide_height
    deck.animate(s, [[[("in", a, 300)]],
                     [[("move", a, 1000, W // 4, 0)], [("in", b, 300), ("out", a, 300)]],
                     [[("move", a, 500, 0, H // 2)]]], slide_w=W, slide_h=H)
    out = tmp_path / "d.pptx"
    prs.save(out)
    from pptx import Presentation
    sld = Presentation(out).slides[1]._element
    t = sld.find(deck.qn("p:timing"))
    seq = t.find(".//" + deck.qn("p:cTn") + "[@nodeType='mainSeq']").find(deck.qn("p:childTnLst"))
    assert len(seq) == 3                                                  # one par per click
    paths = [m.get("path") for m in t.iter(deck.qn("p:animMotion"))]
    assert paths == ["M 0.00000 0.00000 L 0.25000 0.00000 E",            # second move starts where
                     "M 0.25000 0.00000 L 0.25000 0.50000 E"]            # the first one ended
    nodes = [c.get("nodeType") for c in t.iter(deck.qn("p:cTn")) if c.get("presetClass")]
    assert nodes == ["clickEffect", "clickEffect", "afterEffect", "withEffect", "clickEffect"]
    click2 = seq[1].find(".//" + deck.qn("p:childTnLst"))
    delays = [ph.find(deck.qn("p:cTn")).find(".//" + deck.qn("p:cond")).get("delay") for ph in click2]
    assert delays == ["0", "1000"]                                        # phase 2 waits for the move
    classes = [c.get("presetClass") for c in t.iter(deck.qn("p:cTn")) if c.get("presetClass")]
    assert classes == ["entr", "path", "entr", "exit", "path"]
    ids = [int(c.get("id")) for c in t.iter(deck.qn("p:cTn"))]
    assert len(ids) == len(set(ids))


def test_animate_plays_movies_auto_and_on_click(tmp_path):
    """A looping background movie starts with the slide; a click swaps it for a second movie."""
    from PIL import Image
    poster = tmp_path / "p.png"
    Image.new("RGB", (160, 69), "white").save(poster)
    mp4 = tmp_path / "m.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")          # python-pptx embeds the bytes as given
    prs, s, box = _deck_with_content(deck.Theme())
    bgm, split = deck.add_movie(s, mp4, poster, box), deck.add_movie(s, mp4, poster, box)
    W, H = prs.slide_width, prs.slide_height
    deck.animate(s, [[[("out", bgm, 300), ("in", split, 300), ("play", split, 2600)]]],
                 slide_w=W, slide_h=H, auto=[[("play", bgm, 16000)]], loop=[bgm])
    out = tmp_path / "d.pptx"
    prs.save(out)
    from pptx import Presentation
    t = Presentation(out).slides[1]._element.find(deck.qn("p:timing"))
    seq = t.find(".//" + deck.qn("p:cTn") + "[@nodeType='mainSeq']").find(deck.qn("p:childTnLst"))
    assert len(seq) == 2                                                  # the auto start + one click
    begin = seq[0].find(deck.qn("p:cTn")).find(deck.qn("p:stCondLst"))
    assert [c.get("evt") for c in begin] == [None, "onBegin"]             # starts with the slide
    cmds = [(c.get("cmd"), c.find(".//" + deck.qn("p:spTgt")).get("spid")) for c in t.iter(deck.qn("p:cmd"))]
    assert cmds == [("playFrom(0.0)", str(bgm.shape_id)), ("playFrom(0.0)", str(split.shape_id))]
    nodes = {n.find(".//" + deck.qn("p:spTgt")).get("spid"): n.find(deck.qn("p:cTn")).get("repeatCount")
             for n in t.iter(deck.qn("p:cMediaNode"))}
    assert nodes == {str(bgm.shape_id): "indefinite", str(split.shape_id): None}   # one node per movie
    classes = [c.get("presetClass") for c in t.iter(deck.qn("p:cTn")) if c.get("presetClass")]
    assert classes == ["mediacall", "exit", "entr", "mediacall"]
    ids = [int(c.get("id")) for c in t.iter(deck.qn("p:cTn"))]
    assert len(ids) == len(set(ids))


def test_animate_refuses_a_loop_that_never_plays(tmp_path):
    from PIL import Image
    poster = tmp_path / "p.png"
    Image.new("RGB", (160, 69), "white").save(poster)
    mp4 = tmp_path / "m.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    prs, s, box = _deck_with_content(deck.Theme())
    m = deck.add_movie(s, mp4, poster, box)
    with pytest.raises(ValueError, match="no play effect"):
        deck.animate(s, [], slide_w=prs.slide_width, slide_h=prs.slide_height, loop=[m])


def test_equation_sits_above_figure_at_natural_size(tmp_path):
    prs, s, box = _deck_with_content(deck.Theme())
    pic, rest = deck.add_equation(s, r"R = \frac{k_{\mathrm{pas}}}{k_{\mathrm{pas}} + k_{\mathrm{deg}} V_n}",
                                  box, tmp_path / "cache")
    svg, png, w_in, h_in = deck.render_equation(
        r"R = \frac{k_{\mathrm{pas}}}{k_{\mathrm{pas}} + k_{\mathrm{deg}} V_n}", tmp_path / "cache")
    assert abs(pic.width - Inches(w_in)) <= 1 and abs(pic.height - Inches(h_in)) <= 1   # never scaled
    assert pic.top == box[1] and rest[1] >= pic.top + pic.height                        # figure below it
    assert rest[1] + rest[3] == box[1] + box[3]                                          # same bottom
    blip = pic._element.blipFill.find(deck.qn("a:blip"))
    assert blip.find(".//{%s}svgBlip" % deck.NS_ASVG) is not None                       # vector rides along
    assert "<text" not in svg.read_text() and "<path" in svg.read_text()             # glyphs as outlines


def test_equation_refuses_small_type_and_overwide(tmp_path):
    prs, s, box = _deck_with_content(deck.Theme())
    with pytest.raises(ValueError, match="slide floor"):
        deck.add_equation(s, "x", box, tmp_path, pt=deck.MIN_BODY_PT - 1)
    with pytest.raises(ValueError, match="wide"):
        deck.add_equation(s, "x" * 400, box, tmp_path)


def test_equation_column_stacks_in_box_without_overlap(tmp_path):
    prs, s, box = _deck_with_content(deck.Theme())
    texs = [r"a = b", r"\dfrac{c}{d} = e", r"f(r) = \dfrac{g}{r}\,\exp[-h]"]
    pics = [line[0] for line in deck.add_equation_column(s, texs, box, tmp_path / "cache")]
    assert len(pics) == 3 and all(p.left == box[0] for p in pics)                # left-aligned
    for a, b in zip(pics, pics[1:]):
        assert a.top + a.height <= b.top                                          # top-down, no overlap
    assert pics[0].top >= box[1] and pics[-1].top + pics[-1].height <= box[1] + box[3]
    with pytest.raises(ValueError, match="tall"):
        deck.add_equation_column(s, texs * 6, box, tmp_path / "cache")


def test_equation_parts_share_a_baseline(tmp_path):
    """A line revealed in pieces: same height and top, so baselines and fraction bars line up."""
    prs, s, box = _deck_with_content(deck.Theme())
    parts = [r"\tau = \dfrac{1}{k\,(1/V_c + 1/V_n)}", r"\approx \dfrac{V_n}{k}"]
    (line,) = deck.add_equation_column(s, [parts], box, tmp_path / "cache")
    a, b = line
    assert a.top == b.top and a.height == b.height
    assert b.left > a.left + a.width                                             # side by side
    r = deck.render_equation_parts(parts, tmp_path / "cache")
    assert len({round(h, 6) for *_, h in r}) == 1
    assert r"\cdot" not in "" and "<text" not in r[1][0].read_text()


def test_fallback_png_without_native_cairo_uses_chromium(tmp_path, monkeypatch, svg_file, chromium):
    # Windows has no libcairo, so cairosvg can't even be imported there (os-check, 2026-11-23).
    monkeypatch.setattr(deck, "_cairosvg", lambda: None)
    svg = svg_file
    png = deck.fallback_png(svg, tmp_path / "cache")
    im = Image.open(png).convert("RGB")
    assert im.size == (deck.FALLBACK_PX_WIDTH, deck.FALLBACK_PX_WIDTH // 2)
    assert im.getpixel((im.width // 2, im.height // 2)) == (0x2a, 0x78, 0xd6)
    assert not list((tmp_path / "cache").glob("*.html"))


def test_near_wraps_flags_only_lines_at_the_edge():
    title = "Larger proteins enter the nucleus more slowly than small ones"
    w = deck._measure(True)(title + " x", 30)            # the break decision is on the next word
    prs = deck.new_presentation()
    s, box = deck.content_slide(prs, deck.Theme(), "Short title", "")
    for ratio in (0.995, 0.95):                          # 0.5% short of the edge vs 5%
        deck._text(s, (box[0], box[1], Pt(w / ratio), Inches(1)), title + " x", pt=30, color="000000", bold=True)
    hits = deck.near_wraps(prs)
    assert len(hits) == 1 and hits[0][0] == 0 and abs(hits[0][2] - 0.995) < 0.002


# --------------------------------------------------------------------------- italic runs, text, diff

def test_runs_parse_italics_escapes_and_refuse_an_open_star():
    assert deck.runs("in *X. laevis* eggs") == [("in ", False), ("X. laevis", True), (" eggs", False)]
    assert deck.runs(r"p \* q") == [("p * q", False)]
    assert deck.plain("*E. coli* proteins") == "E. coli proteins"
    with pytest.raises(ValueError, match="unclosed"):
        deck.runs("a * b")
    with pytest.raises(ValueError, match="bold"):
        deck.runs("**bold**")


def test_title_italic_runs_and_plain_slide_name():
    prs = deck.new_presentation()
    s, _ = deck.content_slide(prs, deck.Theme(), "Import in *X. laevis* eggs")
    title = next(sh for sh in s.shapes if sh.name == deck.TITLE_NAME)
    assert [(r.text, r.font.italic) for r in title.text_frame.paragraphs[0].runs] == \
        [("Import in ", None), ("X. laevis", True), (" eggs", None)]
    assert s._element.find(deck.qn("p:cSld")).get("name") == "Import in X. laevis eggs"
    assert deck.lint_deck(prs) == []


def test_untitled_slide_box_starts_at_the_margin():
    prs = deck.new_presentation()
    _, titled = deck.content_slide(prs, deck.Theme(), "T")
    s, box = deck.content_slide(prs, deck.Theme(), "Named *only*", show_title=False)
    assert box[1] == Inches(0.5) and box[1] + box[3] == titled[1] + titled[3]
    assert not any(sh.has_text_frame and sh.text_frame.text for sh in s.shapes)
    assert s._element.find(deck.qn("p:cSld")).get("name") == "Named only"


def test_text_tag_credit_are_body_ink_and_lint_clean():
    theme = deck.Theme()
    prs, s, box = _deck_with_content(theme)
    tb = deck.text(s, box, ["one *two*"], theme)
    assert tb.text_frame.paragraphs[0].runs[0].font.size == Pt(theme.body_pt)
    with pytest.raises(ValueError, match="below"):
        deck.text(s, box, "a caption", theme, pt=12)
    tag, credit = deck.tag(s, theme, "Expected result"), deck.credit(s, theme, "Credit: A. Person")
    assert tag.top < Inches(0.5) and credit.top + credit.height == deck.SLIDE_H - Inches(0.5)
    assert deck.lint_deck(prs) == []


def test_animate_without_clicks_writes_no_timing(svg_file, tmp_path):
    prs, s, box = _deck_with_content(deck.Theme())
    pic = deck.add_figure(s, svg_file, box, tmp_path / "cache")
    deck.animate(s, [], slide_w=prs.slide_width, slide_h=prs.slide_height)
    assert s._element.find(deck.qn("p:timing")) is None
    with pytest.raises(ValueError, match="no play effect"):
        deck.animate(s, [], slide_w=prs.slide_width, slide_h=prs.slide_height, loop=[pic])


def test_veil_is_translucent_white_without_a_theme_shadow(svg_file, tmp_path):
    prs, s, box = _deck_with_content(deck.Theme())
    pics = [deck.add_figure(s, svg_file, (box[0] + i * Inches(2), box[1], Inches(1.5), Inches(1)),
                            tmp_path / "cache") for i in range(2)]
    v = deck.veil(s, pics)
    assert v.left < pics[0].left and v.left + v.width > pics[1].left + pics[1].width
    assert v._element.find(deck.qn("p:style")) is None
    assert 'alpha val="70000"' in v._element.xml


def test_near_wraps_measures_italic_runs_in_the_italic_face():
    reg, it = deck._measure(False, False), deck._measure(False, True)
    assert it("X. laevis", 30) != reg("X. laevis", 30)
    prs = deck.new_presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    deck._text(s, (0, 0, Inches(3), Inches(1)), "eggs of *X. laevis*", pt=30, color=deck.INK, markup=True)
    (_, _, ratio), = deck.near_wraps(prs, tol=10)        # every break decision reported
    assert ratio == round((reg("eggs of ", 30) + it("X. laevis", 30)) / Emu(Inches(3)).pt, 4)


def _diff_pair(tmp_path, svg_file):
    """A built deck and an 'edited' copy, changed the ways PowerPoint users change them."""
    from pptx import Presentation
    theme = deck.Theme()
    prs = deck.new_presentation()
    for k in range(3):
        s, box = deck.content_slide(prs, theme, f"Slide {k}", str(k + 1), name=f"S0{k} — Slide {k}")
        pics = [deck.add_figure(s, svg_file, box, tmp_path / "cache") for _ in range(2)]
        deck.build_on_click(s, pics[1:])
        deck.set_notes(s, f"note {k}\nsecond line")
    built = tmp_path / "built.pptx"
    prs.save(built)
    ed = Presentation(built)
    s0, s1, s2 = ed.slides
    t = next(sh for sh in s0.shapes if sh.name == deck.TITLE_NAME)
    t.top, t.height = t.top + Inches(0.25), Inches(0.6)                    # autofit: ignored
    t.text_frame.paragraphs[0].runs[0].text = "Slide in "
    r = t.text_frame.paragraphs[0].add_run()
    r.text, r.font.italic = "E. coli", True
    deck._text(s0, (Inches(0.1), Inches(6.6), Inches(2), Inches(0.4)), "Credit: X", pt=18, color=deck.INK)
    pic = [sh for sh in s1.shapes if sh.shape_type == 13][0]
    pic.left += Inches(1)                                                  # moved
    blip = pic._element.find(".//" + deck.qn("a:blip"))
    del blip.attrib[deck.qn("r:embed")]                                    # PNG fallback dropped on save
    s1._element.remove(s1._element.find(deck.qn("p:timing")))             # build removed
    s1.notes_slide.notes_text_frame.text = "note 1\nchanged line"
    ids = ed.slides._sldIdLst
    ed.part.drop_rel(ids[2].rId)
    ids.remove(ids[2])                                                     # slide deleted
    edited = tmp_path / "edited.pptx"
    ed.save(edited)
    return built, edited


def test_diff_reports_hand_edits_and_ignores_title_geometry(tmp_path, svg_file):
    built, edited = _diff_pair(tmp_path, svg_file)
    ch = deck.diff(built, edited)
    kinds = {(c.slide.split()[0], c.kind) for c in ch}
    assert kinds == {("built", "deleted-slide"), ("(deck)", "no-fallback"), ("1", "title"), ("1", "text+"),
                     ("2", "moved"), ("2", "clicks"), ("2", "notes")}
    title = next(c for c in ch if c.kind == "title")
    assert title.detail == "'Slide 0' -> 'Slide in *E. coli*'"
    notes = next(c for c in ch if c.kind == "notes")
    assert notes.detail == "-second line\n+changed line"
    assert deck.diff(built, built) == []
    assert "no differences" in deck.format_diff([])


# --------------------------------------------------------------------------- theme, layouts, tables, citations

def _template(path, accent='<a:srgbClr val="1f6fb2"/>', major="Aptos Display", minor="Aptos"):
    """A minimal .potx: just the theme part template_theme reads."""
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    xml = (f'<a:theme xmlns:a="{a}" name="T"><a:themeElements><a:clrScheme name="C">'
           f'<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:accent1>{accent}</a:accent1>'
           f'</a:clrScheme><a:fontScheme name="F"><a:majorFont><a:latin typeface="{major}"/></a:majorFont>'
           f'<a:minorFont><a:latin typeface="{minor}"/></a:minorFont></a:fontScheme></a:themeElements></a:theme>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/theme/theme1.xml", xml)
    return path


def test_default_accent_is_neutral_ink2():
    from figlib.palette import ROLE
    assert deck.Theme().accent == ROLE["ink_2"].lstrip("#").upper() == "52514E"
    assert deck.PRINCETON_ORANGE == "F58025"
    assert deck.Theme().heading_font == "Calibri" and deck.Theme(title_font="X").heading_font == "X"


def test_template_theme_reads_accent1_and_fonts(tmp_path):
    t = deck.template_theme(_template(tmp_path / "a.potx"))
    assert t == {"accent": "1F6FB2", "title_font": "Aptos Display", "font": "Aptos"}
    sys_clr = deck.template_theme(_template(tmp_path / "b.pptx", accent='<a:sysClr val="x" lastClr="aa0000"/>'))
    assert sys_clr["accent"] == "AA0000"
    (tmp_path / "c.potx").write_text("not a zip")
    with pytest.raises(ValueError, match="not a PowerPoint template"):
        deck.template_theme(tmp_path / "c.potx")


def test_split_and_grid_geometry():
    box = (Inches(0.5), Inches(1.6), Inches(12), Inches(5))
    fig, txt = deck.split_boxes(box)
    assert fig[2] == int(box[2] * deck.SPLIT_FIG_FRAC) and txt[0] == fig[0] + fig[2] + deck.SPLIT_GAP
    assert txt[0] + txt[2] == box[0] + box[2] and fig[3] == txt[3] == box[3]
    rows = deck.grid_cells(box, [3, 2])
    sizes = {(c[2], c[3]) for r in rows for c in r}
    assert len(sizes) == 1                                                 # every cell the same size
    (a, b, c), (d, e) = rows
    assert b[0] - (a[0] + a[2]) == deck.GRID_GAP and d[1] - (a[1] + a[3]) == deck.GRID_GAP
    assert abs((d[0] - a[0]) - (c[0] + c[2] - e[0] - e[2])) <= 2           # the short row is centred


def test_layout_slides_and_alt_text():
    theme = deck.Theme()
    prs = deck.new_presentation()
    sec = deck.section_slide(prs, theme, "Part two", "3", name="S03")
    stm = deck.statement_slide(prs, theme, "Import beats diffusion", name="S04")
    full, box = deck.full_slide(prs, name="S05")
    assert box == (0, 0, deck.SLIDE_W, deck.SLIDE_H) and len(full.shapes) == 0
    assert {sh.name for sh in stm.shapes} == {deck.TITLE_NAME}             # nothing else: no rule, no footer
    assert deck.FOOTER_NAME in {sh.name for sh in sec.shapes}
    title = next(sh for sh in sec.shapes if sh.name == deck.TITLE_NAME)
    assert title.text_frame.paragraphs[0].runs[0].font.size == Pt(deck.SECTION_PT)
    assert deck.lint_deck(prs) == []
    assert deck._title_shape(stm).text_frame.text == "Import beats diffusion"


def test_set_alt(tmp_path, svg_file):
    prs, s, box = _deck_with_content(deck.Theme())
    pic = deck.add_figure(s, svg_file, box, tmp_path)
    deck.set_alt(pic, "A blue bar")
    assert pic._element.nvPicPr.cNvPr.get("descr") == "A blue bar"


def test_bullet_stack_matches_one_box_spacing():
    theme = deck.Theme()
    prs, s, box = _deck_with_content(theme)
    long = "a bullet long enough to wrap onto a second line in a narrow column of text, and then some"
    narrow = (box[0], box[1], Inches(6), box[3])
    tbs = deck.bullet_stack(s, narrow, ["short", long, "last"], theme)
    lh = Pt(theme.body_pt * deck.LINE_EM)
    assert deck.text_lines("•  " + long, theme.body_pt, Inches(6)) == 2
    assert tbs[1].top - tbs[0].top == int(lh) + deck.BULLET_SPACE_AFTER
    assert tbs[2].top - tbs[1].top == int(2 * lh) + deck.BULLET_SPACE_AFTER
    assert tbs[1].height == int(2 * lh) + 2 * deck.INSET
    assert deck.lint_deck(prs) == []


def test_table_fits_bold_header_numbers_right_and_lints():
    theme = deck.Theme()
    prs, s, box = _deck_with_content(theme)
    gf = deck.add_table(s, box, [["Cargo", "*K*d (nM)"], ["Alpha", "12"], ["Beta", "3.5"]], theme)
    cells = [[c for c in r.cells] for r in gf.table.rows]
    run = lambda c: c.text_frame.paragraphs[0].runs[0]                      # noqa: E731
    assert run(cells[0][0]).font.bold and not run(cells[1][0]).font.bold
    assert run(cells[1][0]).font.size == Pt(theme.body_pt) and str(run(cells[1][0]).font.color.rgb) == theme.ink
    assert cells[1][1].text_frame.paragraphs[0].alignment == deck.PP_ALIGN.RIGHT
    assert cells[1][0].text_frame.paragraphs[0].alignment == deck.PP_ALIGN.LEFT
    assert run(cells[0][1]).font.italic                                    # *K* is an italic run
    assert not gf.table.first_row and not gf.table.horz_banding
    assert gf.left >= box[0] and gf.left + gf.width <= box[0] + box[2]
    assert deck.lint_deck(prs) == []
    run(cells[1][0]).font.size = Pt(12)                                    # lint now sees table cells
    assert any("12pt" in e for e in deck.lint_deck(prs))


def test_table_steps_down_then_raises():
    theme = deck.Theme()
    prs, s, box = _deck_with_content(theme)
    rows = [["h"]] + [[str(i)] for i in range(12)]                         # 13 rows: too tall at 22 pt
    gf = deck.add_table(s, box, rows, theme)
    pt = gf.table.cell(1, 0).text_frame.paragraphs[0].runs[0].font.size.pt
    assert deck.MIN_BODY_PT <= pt < theme.body_pt
    with pytest.raises(ValueError, match="at 18 pt"):
        deck.add_table(s, box, [["h"]] + [[str(i)] for i in range(30)], theme)
    with pytest.raises(ValueError, match="row 2 has 1 cells"):
        deck.add_table(s, box, [["a", "b"], ["c"]], theme)


def test_caption_fails_strict_lint_and_passes_relaxed(tmp_path, svg_file):
    theme = deck.Theme()
    prs, s, box = _deck_with_content(theme)
    pic = deck.add_figure(s, svg_file, box, tmp_path)
    cap = deck.caption(s, theme, "n = 3 embryos", pic, box)
    assert cap.top >= pic.top + pic.height
    assert deck.lint_deck(prs)                                             # grey and 14 pt
    assert deck.lint_deck(prs, min_pt=deck.RELAXED_MIN_PT, grey_ok=True) == []


RECORD = {"author": [{"family": "Smith"}, {"family": "Jones"}, {"family": "Wu"}],
          "container-title": ["Nature"], "short-container-title": ["Nature"],
          "issued": {"date-parts": [[2013, 7, 31]]}}


def test_citation_formats_and_caches(tmp_path, monkeypatch):
    calls = []

    def fake(doi):
        calls.append(doi)
        return {"10.1/three": RECORD,
                "10.1/two": {**RECORD, "author": RECORD["author"][:2]},
                "10.1/one": {**RECORD, "author": [{"name": "A Consortium"}]},
                "10.1101/pre": {"author": RECORD["author"], "container-title": [],
                                "institution": [{"name": "bioRxiv"}], "issued": {"date-parts": [[2021, 10, 4]]}},
                "10.1/none": {"title": ["no authors"]}}[doi]
    monkeypatch.setattr(deck, "_crossref_get", fake)
    assert deck.citation("https://doi.org/10.1/three", tmp_path) == "Smith et al., Nature 2013"
    assert deck.citation("10.1/two", tmp_path) == "Smith and Jones, Nature 2013"
    assert deck.citation("doi:10.1/one", tmp_path) == "A Consortium, Nature 2013"
    assert deck.citation("10.1101/pre", tmp_path) == "Smith et al., bioRxiv 2021"
    assert deck.citation("10.1/three", tmp_path) == "Smith et al., Nature 2013"
    assert calls.count("10.1/three") == 1                                  # second time from the cache
    assert (tmp_path / "crossref" / "10.1_three.json").exists()
    with pytest.raises(LookupError, match="no author"):
        deck.citation("10.1/none", tmp_path)
    with pytest.raises(OSError, match="not cached"):
        deck.citation("10.1/new", tmp_path, online=False)


def test_crossref_get_classifies_failures_and_never_hangs(monkeypatch):
    import io
    import time
    import urllib.error
    import urllib.request
    monkeypatch.setattr(deck, "CROSSREF_TIMEOUT", 0.3)

    def slow(req, timeout):
        time.sleep(5)
    monkeypatch.setattr(urllib.request, "urlopen", slow)
    t0 = time.time()
    with pytest.raises(OSError, match="timed out"):
        deck._crossref_get("10.1/x")
    assert time.time() - t0 < 2

    def missing(req, timeout):
        assert "figlib/" in req.get_header("User-agent") and "+https://github.com/" in req.get_header("User-agent")
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))
    monkeypatch.setattr(urllib.request, "urlopen", missing)
    with pytest.raises(LookupError, match="HTTP 404"):
        deck._crossref_get("10.1/x")

    def offline(req, timeout):
        raise urllib.error.URLError("Name or service not known")
    monkeypatch.setattr(urllib.request, "urlopen", offline)
    with pytest.raises(OSError, match="unreachable"):
        deck._crossref_get("10.1/x")


def test_long_credit_line_grows_upward_off_the_rule():
    theme = deck.Theme()
    prs, s, _ = _deck_with_content(theme)
    short = deck.credit(s, theme, "Credit: A. Person")
    assert short.height == deck.CREDIT_H and short.top + short.height == deck.SLIDE_H - Inches(0.5)
    long = deck.credit(s, theme, "; ".join(["Smith et al., J. Imaginary Results 2020"] * 5), width=deck.CITE_W)
    assert long.height > deck.CREDIT_H and long.top + long.height == deck.SLIDE_H - Inches(0.5)


def test_template_theme_reads_a_real_pptx(tmp_path):
    from pptx import Presentation
    Presentation().save(tmp_path / "default.pptx")
    t = deck.template_theme(tmp_path / "default.pptx")
    assert set(t) == {"accent", "font", "title_font"} and len(t["accent"]) == 6
