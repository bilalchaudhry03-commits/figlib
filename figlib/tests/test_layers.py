"""figlib.layers: per-click SVG layers and animation manifests from an HTML+SVG figure."""

import json

import pytest

pytest.importorskip("playwright")

from figlib import layers, outline, render  # noqa: E402

BUILD_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
text { font-family: Calibri, Arial, sans-serif; font-size: 40px; }</style></head><body>
<svg viewBox="0 0 800 400" xmlns="http://www.w3.org/2000/svg">
<rect id="bg" width="800" height="400" fill="#ffffff"/>
<g id="L1"><text x="40" y="100">one</text></g>
<g id="L2"><text x="40" y="200">two</text></g>
</svg></body></html>"""

ANIM_HTML = """<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0">
<svg viewBox="0 0 400 200" width="400" height="200" xmlns="http://www.w3.org/2000/svg">
<rect id="bg" width="400" height="200" fill="#ffffff"/>
<g id="base" data-layer="base"><rect x="10" y="10" width="60" height="60" fill="#2a78d6"/></g>
<g id="dot" data-layer="dot"><circle cx="100" cy="100" r="20" fill="#eb6834"/></g>
</svg><script>
window.ANIM = {canvas: [400, 200], layers: ["base", "dot"],
               steps: [[[["in", "dot", 300]]], [[["move", "dot", 500, 200, 0]]]]};
window.ANIM_STATE = k => {
  document.getElementById("dot").style.display = k >= 1 ? "" : "none";
  document.getElementById("dot").setAttribute("transform", k >= 2 ? "translate(200,0)" : "");
};
</script></body></html>"""


def test_variants_drop_the_other_layers(tmp_path):
    html = tmp_path / "f.html"
    html.write_text(BUILD_HTML, encoding="utf-8")
    v1, v2 = layers.build(html, ["L1", "L2"], export=False)
    assert '["L2"]' in v1.read_text() and '["L1", "bg"]' in v2.read_text()


def test_build_exports_transparent_later_layers(tmp_path, chromium):
    html = tmp_path / "f.html"
    html.write_text(BUILD_HTML, encoding="utf-8")
    s1, s2 = layers.build(html, ["L1", "L2"])
    a, b = s1.read_text(), s2.read_text()
    assert ">one<" in a and ">two<" not in a and 'id="bg"' in a
    assert ">two<" in b and ">one<" not in b and 'id="bg"' not in b
    assert not list(tmp_path.glob("f_L*.html"))              # intermediates removed


def test_anim_manifest_builds_an_animated_slide(tmp_path, chromium):
    html = tmp_path / "figs" / "a.html"
    html.parent.mkdir()
    html.write_text(ANIM_HTML, encoding="utf-8")
    man = layers.anim(html)
    spec = json.loads(man.read_text())
    assert [la["png"] for la in spec["layers"]] == ["a_base.png", "a_dot.png"]
    assert len(list((tmp_path / "figs" / "a_preview").glob("*.png"))) == 3
    assert spec["final"] == "a_preview/2.png" and (tmp_path / "figs" / spec["final"]).exists()
    md = tmp_path / "talk.md"
    md.write_text("### S01 · Moves\nanimation: figs/a_anim.json\n", encoding="utf-8")
    r = outline.build(md)
    assert r.missing == []
    assert render.slide_flags(r.out)[0] == [1]
    h = outline.build(md, handout=True)
    assert h.stacked == [] and render.slide_flags(h.out)[0] == []           # flat: nothing stacks in a PDF


MOVE_HTML = """<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0">
<svg viewBox="0 0 400 200" width="400" height="200" xmlns="http://www.w3.org/2000/svg">
<rect id="bg" width="400" height="200" fill="#ffffff"/>
<g id="base" data-layer="base"><rect x="10" y="10" width="60" height="60" fill="#2a78d6"/></g>
<g id="dot" data-layer="dot" transform="translate(0,50)"><circle cx="100" cy="50" r="20" fill="#eb6834"/></g>
</svg><script>
window.ANIM = {canvas: [400, 200], layers: ["base", "dot"],
               steps: [[[["in", "dot", 300]]], [[["move", "dot", 500, 200, 0]]]]};
STATE
</script></body></html>"""


def _px(png, x, y):
    from PIL import Image
    return Image.open(png).convert("RGB").getpixel((3 * x, 3 * y))      # previews are at 3x


def test_states_follow_powerpoint():
    spec = {"layers": ["a", "b", "c"], "auto": [[["move", "c", 1, 0, 5]]],
            "steps": [[[["in", "b", 3]]], [[["move", "b", 3, 10, 0]], [["out", "a", 3]]]]}
    assert layers.states(spec) == [
        {"a": (True, 0, 0), "b": (False, 0, 0), "c": (True, 0, 5)},
        {"a": (True, 0, 0), "b": (True, 0, 0), "c": (True, 0, 5)},
        {"a": (False, 0, 0), "b": (True, 10, 0), "c": (True, 0, 5)}]
    with pytest.raises(ValueError, match="not in ANIM.layers"):
        layers.states({"layers": ["a"], "steps": [[[["in", "z", 3]]]]})


def test_anim_previews_come_from_steps_and_keep_authored_transforms(tmp_path, chromium):
    html = tmp_path / "m.html"
    html.write_text(MOVE_HTML.replace("STATE", ""), encoding="utf-8")       # no ANIM_STATE at all
    man = layers.anim(html, out_dir=tmp_path / "out")
    out = man.parent
    orange = (235, 104, 52)
    assert _px(out / "m_dot.png", 100, 100) == orange                       # the group's own translate kept
    assert _px(out / "m_preview/0.png", 100, 100) == (255, 255, 255)        # "in" first: hidden at click 0
    assert _px(out / "m_preview/1.png", 100, 100) == orange
    assert _px(out / "m_preview/2.png", 300, 100) == orange                 # moved 200 on click 2
    assert _px(out / "m_preview/2.png", 40, 40) == (42, 120, 214)           # base still there
    assert not html.with_name("m_anim.json").exists()                        # out_dir honoured


def test_anim_state_that_disagrees_with_the_steps_warns(tmp_path, chromium):
    html = tmp_path / "m.html"
    state = 'window.ANIM_STATE = k => { document.getElementById("dot").style.display = k >= 1 ? "" : "none"; };'
    html.write_text(MOVE_HTML.replace("STATE", state), encoding="utf-8")   # forgets the move
    with pytest.warns(UserWarning, match="click 2"):
        man = layers.anim(html)
    prev = man.parent / "m_preview"
    assert (prev / "2_state.png").exists() and not (prev / "1_state.png").exists()


def test_one_layer_no_clicks_builds_a_slide_without_timing(tmp_path, chromium):
    html = tmp_path / "one.html"
    html.write_text(MOVE_HTML.replace("STATE", "").replace(
        'layers: ["base", "dot"],\n               steps: [[[["in", "dot", 300]]], [[["move", "dot", 500, 200, 0]]]]',
        'layers: ["base"], steps: []'), encoding="utf-8")
    man = layers.anim(html)
    assert json.loads(man.read_text())["final"] == "one_preview/0.png"
    md = tmp_path / "talk.md"
    md.write_text("### S01 · Still\nanimation: one_anim.json\n", encoding="utf-8")
    r = outline.build(md)
    from pptx import Presentation
    s = Presentation(r.out).slides[0]
    assert r.missing == [] and s._element.find(
        "{http://schemas.openxmlformats.org/presentationml/2006/main}timing") is None
