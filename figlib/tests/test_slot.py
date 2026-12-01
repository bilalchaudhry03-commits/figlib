"""figlib.slot: slot sizes from deck's geometry, the size record `save` writes, and the type size a
placed SVG or PNG is shown at."""
from __future__ import annotations

import json
from types import SimpleNamespace

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from figlib import slot  # noqa: E402

EMU = slot.EMU_PER_IN


def _svg(tmp_path, body, head='viewBox="0 0 1600 700"', name="f.svg"):
    p = tmp_path / name
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" {head}>{body}</svg>', encoding="utf-8")
    return p


# --------------------------------------------------------------- slot sizes
def test_full_and_notitle_are_deck_content_boxes():
    deck = pytest.importorskip("figlib.deck")
    theme = deck.Theme()
    for kind, show in (("full", True), ("notitle", False)):
        _, (_, _, w, h) = deck.content_slide(deck.new_presentation(), theme, "t", show_title=show)
        assert slot.size(kind) == pytest.approx((w / EMU, h / EMU))
    assert slot.size("notitle")[1] > slot.size("full")[1]


def test_columns_split_full_with_the_gap():
    w, h = slot.size("full")
    for kind, n in (("half", 2), ("third", 3)):
        cw, ch = slot.size(kind)
        assert ch == h
        assert n * cw + (n - 1) * slot.GAP_IN == pytest.approx(w, abs=1e-5)


def test_theme_moves_the_box():
    deck = pytest.importorskip("figlib.deck")
    assert slot.size("full", deck.Theme(rule="title"))[1] < slot.size("full")[1]


def test_unknown_slot_raises():
    with pytest.raises(ValueError, match="quarter"):
        slot.size("quarter")


def test_figure_is_exactly_the_slot():
    fig = slot.figure("half")
    try:
        assert tuple(fig.get_size_inches()) == pytest.approx(slot.size("half"))
    finally:
        plt.close(fig)


# --------------------------------------------------------------- save + record
@pytest.fixture
def small_fig():
    fig = plt.figure(figsize=(6, 3))
    ax = fig.add_subplot()
    ax.plot([0, 1], [0, 1])
    ax.set_xlabel("time (h)", fontsize=12)
    ax.tick_params(labelsize=8)
    yield fig
    plt.close(fig)


def test_save_records_width_and_smallest_font(tmp_path, small_fig):
    svg, png = slot.save(small_fig, tmp_path / "svg" / "a.svg", tmp_path / "png" / "a.png")
    rec = slot._record(svg, slot.ET.parse(svg).getroot())
    assert rec == {"width_in": 6.0, "min_pt": 8.0}
    assert slot._record(png) == rec
    # drawn 6 in wide, shown 3 in wide: 8 pt becomes 4 pt
    assert slot.min_effective_pt(png, 3 * EMU)[0] == pytest.approx(4.0)


def test_outlined_svg_falls_back_to_the_record(tmp_path, small_fig):
    with matplotlib.rc_context({"svg.fonttype": "path"}):
        (svg,) = slot.save(small_fig, tmp_path / "a.svg")
    assert "<text" not in svg.read_text()
    pt, detail = slot.min_effective_pt(svg, int(4.5 * EMU))
    assert pt == pytest.approx(6.0)
    assert "drawn 8 pt at 6.00 in" in detail


def test_live_text_agrees_with_the_record(tmp_path, small_fig):
    with matplotlib.rc_context({"svg.fonttype": "none"}):
        (svg,) = slot.save(small_fig, tmp_path / "a.svg")
    texts = slot._svg_texts(slot.ET.parse(svg).getroot())
    assert texts and min(texts)[0] == pytest.approx(8.0)          # matplotlib: 1 user unit = 1 pt
    assert slot.min_effective_pt(svg, 3 * EMU)[0] == pytest.approx(4.0)


def test_save_refuses_a_tight_bbox(tmp_path, small_fig):
    with pytest.raises(ValueError, match="bbox"):
        slot.save(small_fig, tmp_path / "a.svg", bbox_inches="tight")


def test_save_ignores_a_tight_bbox_style(tmp_path, small_fig):
    small_fig.text(1.2, 0.5, "past the right edge")              # tight would grow the canvas
    with matplotlib.rc_context({"savefig.bbox": "tight"}):
        (svg,) = slot.save(small_fig, tmp_path / "a.svg")
    assert slot.ET.parse(svg).getroot().get("width") == "432pt"  # 6 in, as recorded


# --------------------------------------------------------------- reading SVGs
def test_attribute_font_size_scaled_by_viewbox(tmp_path):
    # 11 units in a 1600-wide viewBox, fitted to a 13.333 in slide: 11 * 960 / 1600 = 6.6 pt
    p = _svg(tmp_path, '<text font-size="11px">GDP</text><text font-size="20px">title</text>')
    pt, detail = slot.min_effective_pt(p, int(13.333 * EMU))
    assert pt == pytest.approx(6.6, abs=1e-3)
    assert "'GDP'" in detail and "2 text elements" in detail


def test_inline_style_beats_class_beats_attribute(tmp_path):
    body = ('<style>.a, .b { font-size: 30px; } text { font-size: 50px }</style>'
            '<text class="a" font-size="10">by class</text>'
            '<text class="b" style="font-size: 12px">by style</text>'
            '<text>by element rule</text>')
    got = sorted(fs for fs, _ in slot._svg_texts(slot.ET.parse(_svg(tmp_path, body)).getroot()))
    assert got == [12, 30, 50]


def test_inheritance_units_and_shorthand(tmp_path):
    body = ('<g font-size="20"><text>inherited</text><text font-size="50%">half</text>'
            '<text style="font: bold 9pt Calibri">nine pt</text>'
            '<text><tspan font-size="0.5em">small</tspan> run</text></g>')
    got = {label: fs for fs, label in slot._svg_texts(slot.ET.parse(_svg(tmp_path, body)).getroot())}
    assert got == {"inherited": 20, "half": 10, "nine pt": 12, "small run": 10}


def test_scaling_transforms_multiply(tmp_path):
    body = ('<g transform="translate(5 5) scale(2)"><text font-size="10" '
            'transform="rotate(30) matrix(0.5 0 0 0.5 0 0)">x</text></g>')
    assert slot._svg_texts(slot.ET.parse(_svg(tmp_path, body)).getroot())[0][0] == pytest.approx(10)


def test_hidden_text_is_not_measured(tmp_path):
    body = ('<defs><text font-size="2">def</text></defs><g display="none"><text font-size="3">x</text></g>'
            '<text style="display: none" font-size="4">y</text><text font-size="40">shown</text>')
    assert [fs for fs, _ in slot._svg_texts(slot.ET.parse(_svg(tmp_path, body)).getroot())] == [40]


def test_no_viewbox_means_px_of_the_width(tmp_path):
    # 200 px = 150 pt wide; placed at 300 pt, 12 px text is shown at 12 * 300 / 200 = 18 pt
    p = _svg(tmp_path, '<text font-size="12">a</text>', 'width="200" height="100"')
    assert slot.min_effective_pt(p, 300 * slot.EMU_PER_PT)[0] == pytest.approx(18)


def test_viewbox_letterboxed_inside_a_shorter_box(tmp_path):
    # width/height half as tall as the viewBox: "meet" fits the height, halving the scale
    p = _svg(tmp_path, '<text font-size="10">a</text>', 'width="100pt" height="25pt" viewBox="0 0 100 50"')
    assert slot.min_effective_pt(p, 100 * slot.EMU_PER_PT)[0] == pytest.approx(5)


def test_unknown_is_none(tmp_path, svg_file):
    assert slot.min_effective_pt(svg_file, EMU) is None                     # no text, no record
    from PIL import Image
    Image.new("RGB", (20, 10)).save(tmp_path / "a.png")
    assert slot.min_effective_pt(tmp_path / "a.png", EMU) is None
    assert slot.check_placed(SimpleNamespace(width=EMU), svg_file) is None


# --------------------------------------------------------------- check_placed
def test_check_placed_message(tmp_path):
    p = _svg(tmp_path, '<text font-size="9.9">GDP</text><text font-size="9.9">GTP</text>'
                       '<text font-size="20">big</text>', 'viewBox="0 0 960 420"')
    pic = SimpleNamespace(width=int(960 * 0.75 * slot.EMU_PER_PT))         # 7.425 pt
    assert slot.check_placed(pic, p) == "f.svg: smallest label 7.4 pt ('GDP'); 2 of 3 below 9 pt"
    assert slot.check_placed(SimpleNamespace(width=960 * slot.EMU_PER_PT), p) is None


def test_a_hair_under_the_floor_is_not_flagged(tmp_path):
    # 8.995 pt is what a 9 pt label gives when the picture is fitted 0.05% small: it prints as
    # 9.0, so flagging it would contradict the message
    p = _svg(tmp_path, '<text font-size="9.9">GDP</text>', 'viewBox="0 0 960 420"')
    pic = SimpleNamespace(width=int(960 * 0.9086 * slot.EMU_PER_PT))
    assert slot.min_effective_pt(p, pic.width)[0] < 9
    assert slot.check_placed(pic, p) is None


def test_check_placed_from_a_record(tmp_path):
    p = _svg(tmp_path, f'<metadata id="{slot.META_ID}">'
                       f'{json.dumps({"width_in": 10.0, "min_pt": 10})}</metadata><path d="M0 0h1"/>')
    msg = slot.check_placed(SimpleNamespace(width=5 * EMU), p)
    assert msg == "f.svg: smallest label 5.0 pt (drawn 10 pt at 10.00 in, shown at 5.00 in)"


def test_check_placed_on_a_real_picture(tmp_path):
    deck = pytest.importorskip("figlib.deck")
    fig = slot.figure("full")
    fig.text(0.5, 0.5, "label", fontsize=9)
    png, = slot.save(fig, tmp_path / "a.png", dpi=60)
    plt.close(fig)
    prs = deck.new_presentation()
    s, box = deck.content_slide(prs, deck.Theme(), "t")
    assert slot.check_placed(deck.add_figure(s, png, box, tmp_path), png) is None     # fitted to its slot
    w, h = slot.size("half")
    half = deck.add_figure(s, png, (box[0], box[1], int(w * EMU), int(h * EMU)), tmp_path)
    assert "smallest label 4.4 pt" in slot.check_placed(half, png)     # 9 x 5.97 / 12.33


def test_slot_sized_svg_end_to_end(tmp_path):
    # the main use: draw at "full" with 9 pt labels, place through the deck's SVG path (whose PNG
    # fallback rounds to whole pixels), and get no flag there but one in a half-width column
    deck = pytest.importorskip("figlib.deck")
    fig = slot.figure("full")
    fig.text(0.5, 0.5, "nine", fontsize=9)
    fig.text(0.5, 0.8, "title", fontsize=20)
    with matplotlib.rc_context({"svg.fonttype": "none"}):
        (svg,) = slot.save(fig, tmp_path / "a.svg")
    plt.close(fig)
    prs = deck.new_presentation()
    s, box = deck.content_slide(prs, deck.Theme(), "t")
    full = deck.add_figure(s, svg, box, tmp_path / "cache")
    assert slot.min_effective_pt(svg, full.width)[0] == pytest.approx(9, abs=0.02)
    assert slot.check_placed(full, svg) is None
    w, h = slot.size("half")
    half = deck.add_figure(s, svg, (box[0], box[1], int(w * EMU), int(h * EMU)), tmp_path / "cache")
    assert slot.check_placed(half, svg) == "a.svg: smallest label 4.4 pt ('nine'); 1 of 2 below 9 pt"


def test_width_without_height_or_viewbox(tmp_path):
    p = _svg(tmp_path, '<text font-size="12">a</text>', 'width="200"')
    assert slot.min_effective_pt(p, 300 * slot.EMU_PER_PT)[0] == pytest.approx(18)


def test_fitted_width_matches_deck_fit(tmp_path):
    p = _svg(tmp_path, '<text font-size="9">a</text>')       # 1600 x 700: height-limited in "full"
    w, h = slot.size("full")
    assert slot.fitted_width_emu(p) == int(h * 1600 / 700 * EMU)
