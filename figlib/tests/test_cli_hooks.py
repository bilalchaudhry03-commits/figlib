"""The CLI aliases that route to importer / apply_edits: `outline --from` and `deck diff --apply`."""

from conftest import SVG
from figlib import deck, outline


def test_outline_from_and_diff_apply(tmp_path):
    (tmp_path / "f.svg").write_text(SVG, encoding="utf-8")
    md = tmp_path / "talk.md"
    md.write_text("### S01 · A *claim*\nfigure: f.svg\nnotes:\nsay it\n", encoding="utf-8")
    built = outline.build(md).out
    assert outline.main(["--from", str(built), str(tmp_path / "imported")]) == 0
    text = (tmp_path / "imported" / "talk.md").read_text(encoding="utf-8")
    assert "### S01 · A *claim*" in text and "figure:" in text
    before = md.read_text(encoding="utf-8")
    assert deck.main(["diff", str(built), str(built), "--apply", str(md), "--dry-run"]) == 0
    assert md.read_text(encoding="utf-8") == before
