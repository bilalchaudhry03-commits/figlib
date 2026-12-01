"""figlib.qa: geometry checks on built decks, synthetic fixtures only."""

import pytest

from figlib import deck, outline, qa


def _svg(tmp_path, name, w=200, h=100, fill="#2a78d6"):
    p = tmp_path / f"{name}.svg"
    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">'
                 f'<rect width="{w}" height="{h}" fill="{fill}"/></svg>', encoding="utf-8")
    return p


def _deck(tmp_path, fill):
    """One content slide per call of `fill(slide, box, theme)`; returns the saved path."""
    prs, theme = deck.new_presentation(), deck.Theme()
    for i, f in enumerate(fill):
        slide, box = deck.content_slide(prs, theme, f"Slide {i + 1}", str(i + 1))
        f(slide, box, theme)
    out = tmp_path / "d.pptx"
    prs.save(out)
    return out


def _checks(path):
    return [(f.slide, f.check) for f in qa.check(path)]


def test_starter_talk_is_clean(tmp_path):
    md = outline.starter(tmp_path / "talk")
    assert qa.check(outline.build(md).out) == []


def test_picture_over_text_but_not_over_the_credit(tmp_path):
    def over(slide, box, theme):
        deck.add_figure(slide, _svg(tmp_path, "a"), box, tmp_path / "c")
        deck.text(slide, (box[0], box[1], box[2], deck.Inches(1)), "a label on the figure", theme)

    def credit(slide, box, theme):
        deck.add_figure(slide, _svg(tmp_path, "b", 200, 86), box, tmp_path / "c")
        deck.credit(slide, theme, "Credit: A. Person")
    assert _checks(_deck(tmp_path, [over, credit])) == [(1, "OVERLAP")]


def test_lost_figure_but_not_a_figure_in_its_own_column(tmp_path):
    def tall(slide, box, theme):
        deck.add_figure(slide, _svg(tmp_path, "tall", 100, 400), box, tmp_path / "c")

    def column(slide, box, theme):          # a derivation slide: square figure left, equations right
        left, top, w, h = box
        deck.add_figure(slide, _svg(tmp_path, "sq", 100, 100), (left, top, int(w * 0.46), h), tmp_path / "c")
        deck.add_equation_column(slide, ["a = b", "c = d"], (left + int(w * 0.5), top, int(w * 0.5), h),
                                 tmp_path / "c")
    def square(slide, box, theme):          # 43% of the full box: centred, not lost
        deck.add_figure(slide, _svg(tmp_path, "sq", 100, 100), box, tmp_path / "c")
    found = qa.check(_deck(tmp_path, [tall, column, square]))
    assert [(f.slide, f.check) for f in found] == [(1, "LOST")] and "fills 11%" in found[0].detail


def test_titles_that_wrap_too_far_or_under_a_tag(tmp_path):
    prs, theme = deck.new_presentation(), deck.Theme()
    deck.content_slide(prs, theme, "A two-line title is fine: " + "words " * 12, "1")
    deck.content_slide(prs, theme, "A three-line title is not: " + "words " * 22, "2")
    s, _ = deck.content_slide(prs, theme, "Tagged and wrapping: " + "words " * 12, "3")
    deck.tag(s, theme, "Expected result")
    s, _ = deck.content_slide(prs, theme, "Tagged on one line", "4")
    deck.tag(s, theme, "Expected result")
    prs.save(tmp_path / "t.pptx")
    assert _checks(tmp_path / "t.pptx") == [(2, "TITLE"), (3, "TITLE")]


def test_wordy_counts_body_text_not_the_title(tmp_path):
    def wordy(slide, box, theme):
        deck.bullets(slide, box, ["word " * 21, "word " * 20], theme)

    def fine(slide, box, theme):
        deck.bullets(slide, box, ["word " * 20, "word " * 20], theme)     # exactly 40
    assert _checks(_deck(tmp_path, [wordy, fine])) == [(1, "WORDY")]


def test_near_miss_colours_in_svg_figures(tmp_path):
    def near(slide, box, theme):            # rgb() as export_svg writes it, 1 unit off SERIES[0]
        deck.add_figure(slide, _svg(tmp_path, "near", fill="rgb(42, 121, 214)"), box, tmp_path / "c")

    def exact(slide, box, theme):
        deck.add_figure(slide, _svg(tmp_path, "ex", fill="#2A78D6"), box, tmp_path / "c")

    def ink(slide, box, theme):             # figlib's own equation ink is not drift
        deck.add_figure(slide, _svg(tmp_path, "ink", fill="#" + deck.INK), box, tmp_path / "c")
    def layers(slide, box, theme):          # two build layers sharing the colour: one finding
        for k in "ab":
            deck.add_figure(slide, _svg(tmp_path, f"L{k}", fill="#2a79d6"), box, tmp_path / "c")
    found = qa.check(_deck(tmp_path, [near, exact, ink, layers]))
    assert [(f.slide, f.check) for f in found] == [(1, "COLOUR"), (4, "COLOUR")] and "#2a79d6" in found[0].detail
    assert "(+1 more)" in found[1].detail


def test_svg_colours_and_near_misses():
    assert qa.svg_colours('fill="#ABC" stroke="rgb(1, 2, 3)" style="fill:#aabbcc"') == {"#aabbcc", "#010203"}
    assert qa.near_misses(["#2a78d6", "#fcfcfb", "#fdfdfd"]) == []        # exact, and neutrals
    assert [m[0] for m in qa.near_misses(["#2b78d6", "#123456"])] == ["#2b78d6"]


def test_cli_exit_codes(tmp_path, capsys):
    prs = deck.new_presentation()
    deck.content_slide(prs, deck.Theme(), "Clean", "1")
    prs.save(tmp_path / "c.pptx")
    assert qa.main([str(tmp_path / "c.pptx")]) == 0 and "clean" in capsys.readouterr().out
    deck.bullets(prs.slides[0], (deck.Inches(0.5), deck.Inches(1.6), deck.Inches(12), deck.Inches(5)),
                 ["word " * 50], deck.Theme())
    prs.save(tmp_path / "w.pptx")
    assert qa.main([str(tmp_path / "w.pptx")]) == 1
