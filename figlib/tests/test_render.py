"""figlib.render: picking an engine, finding LibreOffice, slide flags, the font check, and (where installed) real renders."""

import pytest

from conftest import SVG
from figlib import outline, render

OUTLINE = """### S01 · A static slide
- one bullet

### S02 · A slide that builds
figure: f.svg
build: f.svg
"""


def _deck(tmp_path):
    (tmp_path / "f.svg").write_text(SVG, encoding="utf-8")
    (tmp_path / "talk.md").write_text(OUTLINE, encoding="utf-8")
    return outline.build(tmp_path / "talk.md").out


def test_find_soffice_prefers_env_and_explains_when_missing(monkeypatch):
    monkeypatch.setenv("FIGLIB_SOFFICE", "/x/soffice")
    assert render.find_soffice() == ["/x/soffice"]
    assert render.find_soffice("/y/soffice") == ["/y/soffice"]
    monkeypatch.delenv("FIGLIB_SOFFICE")
    monkeypatch.setenv("FIGLIB_LIBREOFFICE_SIF", "/x/lo.sif")
    assert render.find_soffice() == ["apptainer", "exec", "/x/lo.sif", "soffice"]
    monkeypatch.delenv("FIGLIB_LIBREOFFICE_SIF")
    monkeypatch.setattr(render.shutil, "which", lambda name: None)
    monkeypatch.setattr(render, "MAC_SOFFICE", "/nonexistent")
    monkeypatch.setattr(render, "WIN_SOFFICE", [])
    with pytest.raises(FileNotFoundError, match="LibreOffice"):
        render.find_soffice()


def test_pick_engine_order_and_override(monkeypatch):
    monkeypatch.delenv("FIGLIB_RENDERER", raising=False)
    monkeypatch.setattr(render, "find_soffice", lambda explicit=None: ["soffice"])
    monkeypatch.setattr(render, "has_powerpoint", lambda: True)
    assert render.pick_engine() == "powerpoint"
    assert render.pick_engine("/y/soffice") == "libreoffice"        # an explicit soffice means LibreOffice
    monkeypatch.setenv("FIGLIB_RENDERER", "libreoffice")
    assert render.pick_engine() == "libreoffice"
    monkeypatch.setattr(render, "has_powerpoint", lambda: False)
    monkeypatch.delenv("FIGLIB_RENDERER")
    assert render.pick_engine() == "libreoffice"                    # Argo: no PowerPoint
    monkeypatch.setenv("FIGLIB_RENDERER", "powerpoint")
    with pytest.raises(FileNotFoundError, match="PowerPoint is not installed"):
        render.pick_engine()
    monkeypatch.setenv("FIGLIB_RENDERER", "keynote")
    with pytest.raises(ValueError, match="powerpoint or libreoffice"):
        render.pick_engine()


def test_pick_engine_without_either_explains(monkeypatch):
    monkeypatch.delenv("FIGLIB_RENDERER", raising=False)
    monkeypatch.setattr(render, "has_powerpoint", lambda: False)

    def missing(explicit=None):
        raise FileNotFoundError("LibreOffice not found: install it")
    monkeypatch.setattr(render, "find_soffice", missing)
    with pytest.raises(FileNotFoundError, match="PowerPoint is not installed, and LibreOffice not found"):
        render.pick_engine()


def test_render_reports_the_engine(tmp_path, monkeypatch):
    pytest.importorskip("pypdfium2")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    monkeypatch.setattr(render, "pick_engine", lambda soffice=None: "powerpoint")

    def fake_pdf(deck):                     # stands in for PowerPoint: any one-page PDF
        fig = plt.figure(figsize=(4, 2.25))
        fig.savefig(deck.with_suffix(".pdf"))
        plt.close(fig)
        return deck.with_suffix(".pdf")
    monkeypatch.setattr(render, "_pdf_powerpoint", fake_pdf)
    r = render.render(_deck(tmp_path))
    assert r.engine == "powerpoint" and len(r.pngs) == 1


def test_slide_flags_mark_builds_not_static(tmp_path):
    stacked, movies = render.slide_flags(_deck(tmp_path))
    assert stacked == [2] and movies == []


def test_declared_fonts_and_substitution():
    used = ["Carlito", "Carlito-Bold", "DejaVuSans"]
    assert render._substituted(used, {"Calibri"}) == ["DejaVuSans"]
    assert render._substituted(["ArialMT", "Arial-BoldMT"], {"Arial"}) == []


def test_declared_fonts_are_the_slides_not_the_themes_script_lists(tmp_path):
    # The default theme lists Arial, Times New Roman, ... for other scripts; counting them would
    # let a Calibri -> Arial fallback pass. Found 2026-11-23, after 0.2.6.
    assert render.declared_fonts(_deck(tmp_path)) == {"Calibri"}


def test_pdf_fonts_are_the_fonts_that_draw_characters(tmp_path):
    pytest.importorskip("pypdfium2")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from figlib import fonts
    fonts.register()
    fig = plt.figure(figsize=(3, 1))
    fig.text(0.1, 0.5, "Carlito text", family="Carlito")
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        fig.savefig(tmp_path / "x.pdf")
    plt.close(fig)
    used = render.pdf_fonts(tmp_path / "x.pdf")
    assert used and all(f.startswith("Carlito") for f in used), used


def test_contact_sheet(tmp_path):
    from PIL import Image
    pngs = []
    for i in range(5):
        p = tmp_path / f"s{i}.png"
        Image.new("RGB", (1600, 900), "white").save(p)
        pngs.append(p)
    out = render._contact(pngs, [str(i) for i in range(5)], tmp_path / "contact.png")
    w, h = Image.open(out).size
    assert w > 4 * render.THUMB_W and h > 2 * 270          # 4 columns, 2 rows


def test_real_render(tmp_path, soffice, monkeypatch):
    pytest.importorskip("pypdfium2")
    monkeypatch.setenv("FIGLIB_RENDERER", "libreoffice")
    r = render.render(_deck(tmp_path))
    assert len(r.pngs) == 2 and r.contact.exists() and r.pdf.exists()
    assert r.engine == "libreoffice" and r.stacked == [2]
    assert r.fonts and not r.substituted, r.fonts
    assert not list(r.contact.parent.glob(".work_*"))       # temp profile cleaned up


def test_real_render_powerpoint(tmp_path, powerpoint, monkeypatch):
    pytest.importorskip("pypdfium2")
    monkeypatch.setenv("FIGLIB_RENDERER", "powerpoint")
    r = render.render(_deck(tmp_path))
    assert r.engine == "powerpoint" and len(r.pngs) == 2 and r.stacked == [2]
    assert r.fonts and not r.substituted, r.fonts
    assert not list(r.contact.parent.glob(".work_*"))


def test_powerpoint_failure_falls_back_to_libreoffice_only_when_automatic(tmp_path, monkeypatch):
    pytest.importorskip("pypdfium2")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def fake_lo(deck, soffice):
        fig = plt.figure(figsize=(4, 2.25))
        fig.savefig(deck.with_suffix(".pdf"))
        plt.close(fig)
        return deck.with_suffix(".pdf")

    def refused(deck):
        raise RuntimeError("PowerPoint made no PDF (osascript exit 1): automation not allowed")

    monkeypatch.delenv("FIGLIB_RENDERER", raising=False)
    monkeypatch.setattr(render, "has_powerpoint", lambda: True)
    monkeypatch.setattr(render, "find_soffice", lambda explicit=None: ["soffice"])
    monkeypatch.setattr(render, "_pdf_powerpoint", refused)
    monkeypatch.setattr(render, "_pdf_libreoffice", fake_lo)
    deck_path = _deck(tmp_path)
    r = render.render(deck_path)
    assert r.engine == "libreoffice" and "PowerPoint failed" in r.fallback and "automation" in r.fallback
    monkeypatch.setenv("FIGLIB_RENDERER", "powerpoint")              # forced: no fallback
    with pytest.raises(RuntimeError, match="automation"):
        render.render(deck_path)
    monkeypatch.delenv("FIGLIB_RENDERER")

    def no_lo(explicit=None):
        raise FileNotFoundError("LibreOffice not found")
    monkeypatch.setattr(render, "find_soffice", no_lo)
    monkeypatch.setattr(render, "pick_engine", lambda soffice=None: "powerpoint")
    with pytest.raises(RuntimeError, match="automation"):             # nothing to fall back to
        render.render(deck_path)


def test_parse_and_keep_slides(tmp_path):
    from pptx import Presentation
    assert render.parse_slides("2,6-8, 6") == [2, 6, 7, 8]
    deck = _deck(tmp_path)
    render.keep_slides(deck, [2])
    prs = Presentation(deck)
    assert len(prs.slides) == 1
    assert "builds" in prs.slides[0]._element.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}cSld").get("name")
    with pytest.raises(ValueError, match="not in"):
        render.keep_slides(deck, [5])


def test_render_selected_slides_keeps_deck_numbers(tmp_path, monkeypatch):
    pytest.importorskip("pypdfium2")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from pptx import Presentation
    monkeypatch.setattr(render, "pick_engine", lambda soffice=None: "powerpoint")

    def fake_pdf(deck):                     # one page per slide left in the copy
        n = len(Presentation(deck).slides)
        with PdfPages(deck.with_suffix(".pdf")) as pdf:
            for _ in range(n):
                fig = plt.figure(figsize=(4, 2.25))
                pdf.savefig(fig)
                plt.close(fig)
        return deck.with_suffix(".pdf")
    monkeypatch.setattr(render, "_pdf_powerpoint", fake_pdf)
    d = _deck(tmp_path)
    full = render.render(d)
    assert [p.name for p in full.pngs] == ["slide-01.png", "slide-02.png"]
    part = render.render(d, slides=[2])
    assert [p.name for p in part.pngs] == ["slide-02.png"] and part.slides == [2] and part.stacked == [2]
    assert part.contact.name == "contact_slides-2.png" and part.pdf.name == "talk_slides-2.pdf"
    assert (full.contact.parent / "slide-01.png").exists()            # the rest of the full render stays


THREE = """### S01 · First
- alpha
notes:
say one

### S02 · Second
- beta

### S03 · Third
- gamma
"""


def _build(tmp_path, text, name):
    (tmp_path / f"{name}.md").write_text(text, encoding="utf-8")
    return outline.build(tmp_path / f"{name}.md").out


def test_changed_slides_follow_deck_diff(tmp_path):
    a = _build(tmp_path, THREE, "a")
    assert render.changed_slides(a, _build(tmp_path, THREE, "same")) == []          # a rebuild is byte-stable
    assert render.changed_slides(a, _build(tmp_path, THREE.replace("say one", "say two"), "notes")) == []
    assert render.changed_slides(a, _build(tmp_path, THREE.replace("- beta", "- beta two"), "text")) == [2]
    assert render.changed_slides(a, _build(tmp_path, THREE.replace("· Third", "· Third, retitled"), "title")) == [3]
    added = THREE.replace("### S02", "### S09 · Inserted\n- new\n\n### S02")
    assert render.changed_slides(a, _build(tmp_path, added, "added")) == [2, 3, 4]   # later slides renumbered
    dropped = THREE.replace("### S02 · Second\n- beta\n", "")
    assert render.changed_slides(a, _build(tmp_path, dropped, "dropped")) == [2]


def _fake_engine(monkeypatch, calls):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from pptx import Presentation
    monkeypatch.setattr(render, "pick_engine", lambda soffice=None: "powerpoint")

    def fake_pdf(deck):                     # one page per slide left in the copy
        n = len(Presentation(deck).slides)
        calls.append(n)
        with PdfPages(deck.with_suffix(".pdf")) as pdf:
            for _ in range(n):
                fig = plt.figure(figsize=(4, 2.25))
                pdf.savefig(fig)
                plt.close(fig)
        return deck.with_suffix(".pdf")
    monkeypatch.setattr(render, "_pdf_powerpoint", fake_pdf)


def test_render_changed_since_renders_only_what_changed(tmp_path, monkeypatch):
    pytest.importorskip("pypdfium2")
    calls = []
    _fake_engine(monkeypatch, calls)
    md = tmp_path / "talk.md"
    md.write_text(THREE, encoding="utf-8")
    deck_path = outline.build(md).out
    out = tmp_path / "talk_render"
    kept = out / render.RENDERED
    r = render.render(deck_path, changed_since=True)                  # nothing rendered here yet: everything
    assert r.slides == [1, 2, 3] and "no previous deck" in r.note and calls == [3] and kept.exists()

    outline.build(md)                                                 # rebuilt twice, unchanged
    outline.build(md)
    calls.clear()
    r = render.render(deck_path, changed_since=True)
    assert r.pngs == [] and r.pdf is None and calls == [] and "nothing rendered" in r.note
    assert r.skipped == [1, 2, 3]
    assert render.main([str(deck_path), "--changed-since"]) == 0 and calls == []

    md.write_text(THREE.replace("- beta", "- beta two"), encoding="utf-8")
    outline.build(md)
    md.write_text(THREE.replace("- beta", "- beta two").replace("- gamma", "- gamma two"), encoding="utf-8")
    outline.build(md)                                                 # two builds between renders
    r = render.render(deck_path, changed_since=True)
    assert [p.name for p in r.pngs] == ["slide-02.png", "slide-03.png"] and r.skipped == [1] and calls == [2]
    assert render.render(deck_path, changed_since=True).pngs == []   # the copy moved on with the render

    md.write_text(THREE.replace("### S02 · Second\n- beta\n", ""), encoding="utf-8")
    outline.build(md)                                                 # slide 2 deleted: 3 becomes 2
    r = render.render(deck_path, changed_since=True)
    assert r.slides == [2] and not (out / "slide-03.png").exists()    # the old last slide's PNG is gone

    (out / "slide-01.png").unlink()                                   # no earlier render of slide 1
    r = render.render(deck_path, changed_since=True)
    assert r.slides == [1] and r.skipped == [2] and "no earlier render" in r.note

    prev = tmp_path / "prev.pptx"                                     # an explicit earlier build still works
    import shutil
    shutil.copy(deck_path, prev)
    md.write_text(THREE.replace("### S02 · Second\n- beta\n", "").replace("- alpha", "- alpha two"), encoding="utf-8")
    outline.build(md)
    assert render.render(deck_path, changed_since=prev).slides == [1]
    with pytest.raises(ValueError, match="not both"):
        render.render(deck_path, slides=[1], changed_since=True)


def test_slides_render_leaves_the_kept_deck_and_rebuilds_the_contact_sheet(tmp_path, monkeypatch):
    pytest.importorskip("pypdfium2")
    from PIL import Image
    calls = []
    _fake_engine(monkeypatch, calls)
    md = tmp_path / "talk.md"
    md.write_text(THREE, encoding="utf-8")
    deck_path = outline.build(md).out
    full = render.render(deck_path)
    kept = full.contact.parent / render.RENDERED
    assert full.sheet is None and kept.exists()
    before = kept.stat().st_mtime_ns
    one_row = Image.open(full.contact).size
    md.write_text(THREE.replace("- beta", "- beta two"), encoding="utf-8")
    outline.build(md)
    part = render.render(deck_path, slides=[2])
    assert part.contact.name == "contact_slides-2.png" and part.sheet.name == "contact.png"
    assert Image.open(part.sheet).size == one_row                      # all three slides, not just slide 2
    assert kept.stat().st_mtime_ns == before                          # slides 1 and 3 weren't checked
    assert render.render(deck_path, changed_since=True).slides == [2]   # against the last full render: again
