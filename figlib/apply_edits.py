"""Carry hand edits made to a built deck in PowerPoint back into the outline it was built from.

    python -m figlib.apply_edits built.pptx edited.pptx talk.md             # writes talk.md.bak first
    python -m figlib.apply_edits built.pptx edited.pptx talk.md --dry-run   # report only, write nothing

`built.pptx` is the deck exactly as `figlib.outline` wrote it, `edited.pptx` the copy someone changed by
hand. What changed comes from `deck.diff`; the new values are read from the edited deck itself.
Slides are matched by the id in their slide name ("S04 — ..."), which figlib writes and PowerPoint keeps.

Applied, to that slide's block only, with every other byte of the outline left as it was:

    title       the heading's title, italic runs as `*...*`
    notes       the block's notes (everything after `notes:`), less figlib's "Snn — Title" first line
    credit      `credit:` set or replaced, from figlib's credit box or an added text box starting "Credit"

Each is applied only when the outline still says what the built deck says (else the outline changed
since the build, and the edit is reported as a conflict to make by hand), and is a no-op when the
outline already has the edited value, so running twice changes nothing.

Everything else is reported, never applied, with what to do: deleted slides (the outline's block is
never deleted automatically), added slides, pictures added, deleted, replaced in place or moved, other
text boxes, click changes. A slide whose id two slides carry (a slide duplicated in PowerPoint keeps
its name) is reported, not applied: which copy holds the edit can't be told.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from pptx import Presentation
from pptx.oxml.ns import qn

from figlib import deck
from figlib.importer import HEADING, canon, frame_md, is_credit, notes_of, slide_id, title_shape

ADVICE = {
    "deleted-slide": "deleted in PowerPoint; never applied automatically: delete the block yourself if you meant it",
    "added-slide": "added in PowerPoint: write a block for it (python -m figlib.importer edited.pptx -o DIR "
                   "drafts one)",
    "picture+": "picture added by hand: give it a `figure:`/`build:` line, or put it into the figure",
    "picture-": "picture deleted by hand: remove its `figure:`/`build:` line if you meant it",
    "replaced": "picture replaced in place (re-exported?): update the file the outline names, then rebuild",
    "moved": "moved or resized by hand: figlib places shapes itself; change the figure (or `title_width:`)",
    "text+": "text box added: make it a `- ` bullet, a `tag:`, part of the figure, or say it (notes)",
    "text-": "text box deleted: remove the line that makes it (`- `, `tag:`, `credit:`)",
    "clicks": "clicks changed: edit the `build:` / `+build:` lines",
    "no-fallback": "nothing to do in the outline: a rebuild writes the PNG fallbacks again",
}


@dataclass(frozen=True)
class Edit:
    slide: str          # the slide's id ("S04"), or deck.diff's label when it has none
    kind: str           # title notes credit, or a deck.diff kind; "replaced" = picture- and + at one place
    detail: str         # what was applied, or what to do by hand


def _id_of(label: str) -> str | None:
    """deck.diff's "4 (S04 — Title)" / "built 14 (S14 — ...)" / "1 (S01)" -> the id."""
    m = re.match(r"^(?:built )?\d+ \(([SB]\d+)(?: — |\)$)", label)
    return m.group(1) if m else None


def _by_id(prs) -> tuple[dict, set]:
    """{id: slide}, and the ids more than one slide carries (PowerPoint's Duplicate Slide keeps the name)."""
    out, twice = {}, set()
    for s in prs.slides:
        if sid := slide_id(s._element.find(qn("p:cSld")).get("name")):
            if sid in out:
                twice.add(sid)
            out[sid] = s
    return out, twice


def _title(slide) -> str:
    sh = title_shape(slide)
    return frame_md(sh.text_frame) if sh is not None else ""


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is b
    try:
        return canon(a) == canon(b)
    except ValueError:                      # an unclosed * in one of them: compare as written
        return a.strip() == b.strip()


class _Block:
    """One `### Snn · Title` block of the outline, as line indices into the file's lines."""

    def __init__(self, lines, start, end):
        self.start, self.end = start, end
        body = range(start + 1, end)
        self.notes = next((i for i in body if lines[i].strip() == "notes:"), None)   # = outline.parse
        keys_end = self.notes if self.notes is not None else end
        self.credit = next((i for i in range(start + 1, keys_end)
                            if re.match(r"^credit:\s*(.+)$", lines[i].rstrip("\r\n"))), None)
        self.last_key = max([i for i in range(start, keys_end) if lines[i].strip()] or [start])
        self.last = max([i for i in body if lines[i].strip()] or [start])

    def notes_text(self, lines) -> str:
        if self.notes is None:
            return ""
        return "\n".join(ln.rstrip("\r\n") for ln in lines[self.notes + 1:self.end]).strip()


def apply(built, edited, outline, *, dry_run: bool = False) -> tuple[list[Edit], list[Edit]]:
    """Apply the title, notes and credit edits between `built` and `edited` to `outline` (see the module
    docstring); return (applied, skipped). Writes OUTLINE.bak, then the outline, unless `dry_run` or
    nothing applies."""
    outline = Path(outline)
    changes = deck.diff(built, edited)
    (a_ids, a_twice), (b_ids, b_twice) = _by_id(Presentation(str(built))), _by_id(Presentation(str(edited)))
    raw = outline.read_bytes()
    lines = raw.decode("utf-8").splitlines(keepends=True)
    eol = "\r\n" if b"\r\n" in raw else "\n"
    heads = [(i, m.group(1)) for i, ln in enumerate(lines) if (m := HEADING.match(ln.rstrip("\r\n")))]
    blocks, dup = {}, set()
    for k, (i, sid) in enumerate(heads):
        if sid in blocks:
            dup.add(sid)
        blocks[sid] = _Block(lines, i, heads[k + 1][0] if k + 1 < len(heads) else len(lines))

    applied, skipped, splices = [], [], []           # splice: (start, stop, new lines, order)
    by_slide: dict = {}
    for c in changes:
        by_slide.setdefault(c.slide, []).append(c)

    for label, cs in by_slide.items():
        sid = _id_of(label)
        where = sid or label
        pa, pb = a_ids.get(sid), b_ids.get(sid)
        blk = blocks.get(sid)
        if sid is None or pa is None or pb is None or blk is None or sid in dup | a_twice | b_twice:
            why = ("" if label == "(deck)" else "no figlib id in the slide name" if sid is None else
                   f"two `### {sid}` blocks in the outline" if sid in dup else
                   f"two slides named {sid} in a deck (a duplicated slide?)" if sid in a_twice | b_twice else
                   f"no `### {sid}` block in the outline" if blk is None else "")
            for c in cs:
                tip = ADVICE.get(c.kind, "make this edit by hand")
                skipped.append(Edit(where, c.kind, f"{c.detail} -- {tip}" + (f" ({why})" if why else "")))
            continue
        ed_texts = {f"{k!r} {deck._inches(sh)}": sh for k, sh in deck._slide_facts(pb)["texts"]}
        bu_texts = {f"{k!r} {deck._inches(sh)}": sh for k, sh in deck._slide_facts(pa)["texts"]}
        credits_new = [ed_texts[c.detail] for c in cs if c.kind == "text+" and c.detail in ed_texts
                       and is_credit(ed_texts[c.detail])]
        credits_old = [bu_texts[c.detail] for c in cs if c.kind == "text-" and c.detail in bu_texts
                       and is_credit(bu_texts[c.detail])]
        handled = set()

        for c in cs:
            if c.kind == "title":
                handled.add(id(c))
                new, old = _title(pb), _title(pa)
                head = lines[blk.start]
                m = HEADING.match(head.rstrip("\r\n"))
                cur = m.group(2).strip()
                if _same(cur, new):
                    applied.append(Edit(sid, "title", f"{new!r} (already in the outline)"))
                elif not new:
                    skipped.append(Edit(sid, "title", "title deleted in PowerPoint: add `title: none` if you "
                                                      "meant the slide to show none"))
                elif not _same(cur, old):
                    skipped.append(Edit(sid, "title", f"conflict: the outline says {cur!r}, the built deck "
                                                      f"{old!r}; set {new!r} by hand"))
                else:
                    deck.runs(new)                       # raises on markup the build would reject
                    ending = head[len(head.rstrip("\r\n")):]
                    splices.append((blk.start, blk.start + 1, [f"### {sid} · {new}{ending}"], 0))
                    applied.append(Edit(sid, "title", f"{cur!r} -> {new!r}"))
            elif c.kind == "notes":
                handled.add(id(c))
                new, old, cur = notes_of(pb), notes_of(pa), blk.notes_text(lines)
                if cur == new:
                    applied.append(Edit(sid, "notes", "(already in the outline)"))
                elif cur != old:
                    skipped.append(Edit(sid, "notes", "conflict: the outline's notes differ from the built deck's; "
                                                      f"edit by hand:\n{c.detail}"))
                else:
                    body = [ln + eol for ln in new.split("\n")] if new else []
                    if blk.notes is not None:
                        stop = blk.last + 1 if blk.last > blk.notes else blk.notes + 1
                        splices.append((blk.notes + 1, stop, body, 2))
                    else:
                        splices.append((blk.last + 1, blk.last + 1, ["notes:" + eol] + body, 2))
                    applied.append(Edit(sid, "notes", f"replaced ({len(body)} lines)"))

        if credits_new or credits_old:
            new = frame_md(credits_new[0].text_frame) if credits_new else None
            old = frame_md(credits_old[0].text_frame) if credits_old else None
            for c in cs:
                if c.kind in ("text+", "text-") and (ed_texts.get(c.detail) in credits_new[:1]
                                                     or bu_texts.get(c.detail) in credits_old[:1]):
                    handled.add(id(c))
            m = re.match(r"^credit:\s*(.+)$", lines[blk.credit].rstrip("\r\n")) if blk.credit is not None else None
            cur = m.group(1).strip() if m else None
            if new is None:
                skipped.append(Edit(sid, "credit", f"credit {old!r} deleted in PowerPoint: remove the `credit:` "
                                                   "line if you meant it"))
            elif _same(cur, new):
                applied.append(Edit(sid, "credit", f"{new!r} (already in the outline)"))
            elif not _same(cur, old):
                skipped.append(Edit(sid, "credit", f"conflict: the outline's credit is {cur!r}, the built deck's "
                                                   f"{old!r}; set {new!r} by hand"))
            else:
                deck.runs(new)
                line = [f"credit: {new}{eol}"]
                if blk.credit is not None:
                    splices.append((blk.credit, blk.credit + 1, line, 1))
                else:
                    splices.append((blk.last_key + 1, blk.last_key + 1, line, 1))
                applied.append(Edit(sid, "credit", f"{cur!r} -> {new!r}" if cur else f"added {new!r}"))

        rest = [c for c in cs if id(c) not in handled]
        geo = lambda d: d[d.index("] ") + 2:] if "] " in d else d                  # noqa: E731
        minus, swapped = [c for c in rest if c.kind == "picture-"], []
        for p in [c for c in rest if c.kind == "picture+"]:
            twin = next((m for m in minus if geo(m.detail) == geo(p.detail)), None)
            if twin is not None:
                minus.remove(twin)
                rest.remove(twin)
                rest.remove(p)
                swapped.append(geo(p.detail))
        if swapped:
            skipped.append(Edit(sid, "replaced", f"{len(swapped)} picture(s) at {'; '.join(swapped)} -- "
                                                 f"{ADVICE['replaced']}"))
        for c in rest:
            skipped.append(Edit(where, c.kind, f"{c.detail} -- {ADVICE.get(c.kind, 'make this edit by hand')}"))

    if splices and not dry_run:
        # a block that ends the file without a newline: give it one before inserting after it
        if lines and not lines[-1].endswith(("\n", "\r")) and any(s[0] == len(lines) for s in splices):
            lines[-1] += eol
        for start, stop, new, _ in sorted(splices, key=lambda s: (s[0], s[3]), reverse=True):
            lines[start:stop] = new
        shutil.copy2(outline, outline.with_name(outline.name + ".bak"))
        outline.write_bytes("".join(lines).encode("utf-8"))
    return applied, skipped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m figlib.apply_edits", description=__doc__.split("\n")[0])
    ap.add_argument("built", type=Path, help="the deck as figlib built it")
    ap.add_argument("edited", type=Path, help="the same deck after hand edits in PowerPoint")
    ap.add_argument("outline", type=Path, help="the outline `built` was made from")
    ap.add_argument("--dry-run", action="store_true", help="report what would change; write nothing")
    a = ap.parse_args(argv)
    applied, skipped = apply(a.built, a.edited, a.outline, dry_run=a.dry_run)
    done = [e for e in applied if "(already in the outline)" not in e.detail]
    if a.dry_run:
        print(f"would apply {len(done)} edit(s) to {a.outline} (dry run: nothing written)")
    elif done:
        print(f"applied {len(done)} edit(s) to {a.outline} (was saved as {a.outline.name}.bak)")
    else:
        print(f"nothing to apply to {a.outline}")
    for e in applied:
        print(f"  {e.slide:<5} {e.kind:<7} {e.detail}")
    if skipped:
        print(f"skipped {len(skipped)} -- do these by hand if you want them:")
        for e in skipped:
            print(f"  {e.slide:<5} {e.kind:<13} " + e.detail.replace("\n", "\n" + " " * 22))
    return 0


if __name__ == "__main__":
    sys.exit(main())
