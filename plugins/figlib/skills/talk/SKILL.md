---
name: talk
description: Build and iterate on a slide deck (talk, lab meeting, journal club, committee meeting, defense, conference talk) as a Markdown outline that figlib turns into a .pptx, rendering the slides to look at after every change. Use whenever someone asks for slides, a deck, a presentation or a talk, or to revise one made this way. Not for a single figure (see the figlib and scientific-figure-design skills).
---

# Talks as outlines

The outline (`talk.md`) is the source; the `.pptx` is generated from it and overwritten on every
build. You edit the outline, build, render, look at the slides, and edit again. That loop, done
many times, is what makes the deck good — so run it every time, not just at the end.

## Setup (once per session)

figlib must be installed: follow the setup block in the `figlib` skill. Then:

```bash
python -m figlib.doctor            # OK / NOTE / FAIL per requirement, with the fix for each FAIL
```

Fix every FAIL before building (it prints the command). A render engine of `powerpoint` means
LibreOffice is optional. If a render prints
"PowerPoint failed … used LibreOffice" (on a Mac, usually a refused automation prompt), tell the user
how to allow it: System Settings > Privacy & Security > Automation.

If it raises (neither is installed), ask the user to install LibreOffice (libreoffice.org/download, or
`brew install --cask libreoffice` on a Mac, `winget install TheDocumentFoundation.LibreOffice` on
Windows) — about 1 GB, once. On a cluster without it, an Apptainer image can be named in
`FIGLIB_LIBREOFFICE_SIF` (run renders on a compute node). Without a render you are building blind:
say so rather than skipping it.

## Starting a talk

**Intake, before any slide.** Ask these together, in one message, and offer a guess for each from
what you already know so the user can just confirm. Don't build until you have answers to 1–4:

1. **Audience and setting**: who is in the room (committee, lab, conference, non-specialists), and
   in person or recorded.
2. **Length**: minutes of talking, plus questions. It goes in the front matter as `minutes:`.
3. **The one sentence**: what should someone who slept through the middle still repeat afterwards?
   If the user can't say it yet, draft three candidates and ask them to pick.
4. **Material**: an existing deck, a paper or draft, figures, data, scripts. An existing .pptx is
   imported, not redrawn: `python -m figlib.importer old.pptx -o talk/` writes an outline with
   its titles, notes and pictures (it lists what it couldn't place).
5. **Template and look**: a lab or institution template (`theme: template.pptx` in the front
   matter takes its accent colour and fonts), a logo, colours that must match earlier talks.
6. **Fixed points**: slides that must appear (funding, collaborators, a required aims slide) and
   anything they don't want shown.

**Then the skeleton, as an outline, before figures.** Write titles only, one claim per slide, and
show it to the user as a numbered list before doing any figure work. The usual shape:

- **Hook** (1 slide): the question, in the audience's terms.
- **Why it's open** (1–2 slides): what is known, and the gap.
- **Approach** (1–2 slides): how you attack it; one schematic, not a methods list.
- **Results** (2–4 slides): one claim each, each title stating the finding.
- **So what** (1 slide): the one sentence from intake, as the title.
- **Backup** (`B01` …): the questions you expect, answered in advance.

Budget about 1–1.5 minutes per main slide; at `minutes: 15` that is 10–14 main slides. Each title
is a claim the audience should walk away with ("Larger proteins enter the nucleus more slowly"), not
a topic ("Results").

**Then build.** `python -m figlib.outline --starter <folder>` copies a five-slide starter (outline, a
figcheck'd matplotlib script, a click-by-click schematic) if you're starting from nothing; replace
its slides with the skeleton. Write each slide's speaker notes under `notes:` as you go (what to
say, numbers, caveats): they are also what the build's timing estimate counts.

## The format

```markdown
---
author: Your Name
---
### S01 · Talk title
section: title

### S02 · The claim this slide makes
figure: figs/panel.svg
notes:
What to say.

### B01 · A backup slide
- one-line bullet
```

`### S01 · …` main slides, `### B01 · …` backup (a heading without an id is not a slide). Other key
lines: `build:`, `equation:`, `eqpart:`, `dim:`, `derivation:`, `movie:`, `tag:`, `credit:`, `cite:`
(a DOI; looked up once and cached), `alt:`, `animation:` (a leading `+` joins the previous click),
`title: none` (no printed title: the figure grows into the space; keep the heading, it still names
the slide, and say the title instead), `reveal: bullets` (one bullet per click), `grid: a.svg | b.svg`,
`table: data.csv`, and `layout:` `split` (figure + bullets side by side), `section` (a divider),
`statement` (one big sentence), `full` (the figure edge to edge). Front matter: `theme:` (their
template's colours and fonts), `accent:`, `minutes:` (the timing target), `rules: relaxed` (only if the
user asks for captions or small text). `*...*` in a title or bullet is italic: write species names
that way (`*X. laevis*`, `*E. coli*`). Pick the layout that fits the claim: one figure → default;
figure that needs 2–3 words of support → `split`; comparison → `grid`; numbers people must read →
`table`; a turn in the story → `section`; the take-home → `statement`. Their syntax is the
module docstring, the one reference: `python -c "import figlib.outline as o; help(o)"`. Paths are
relative to the outline, or to `root:` in the front matter.

## The loop

```bash
python -m figlib.outline talk.md                     # build; exits 1 and lists any MISSING figure
python -m figlib.qa talk.pptx                        # geometry checks: overlap, lost figure, long title, wordy, colour
python -m figlib.render talk.pptx --changed-since    # only slides that changed since the last render
```

The first render (and any after a `theme:`/front-matter change) is a full one: drop `--changed-since`.
After that, `--changed-since` re-renders only what changed and rebuilds `talk_render/contact.png`.

1. Build. Act on every line it prints:
   - MISSING: a figure you still owe; make it or remove the line.
   - NEAR-WRAP: text within 1% of wrapping, where a render can disagree with PowerPoint; shorten it.
   - SMALL: a figure whose smallest label shows under 9 pt where it's placed; redraw it for its slot
     (`figlib.slot`, see the figlib skill) or give it a bigger box. SIZE?: its size couldn't be read.
   - CITE: a DOI that couldn't be looked up (offline?); it shows as the DOI.
   - timing / LONG / no notes (with `minutes:`): too long a talk means cutting slides, not talking faster.
2. `figlib.qa`: fix each finding or say why it stays (a dense backup slide may be fine).
3. Render, then **Read `talk_render/contact.png`** for the whole deck, and the full-size
   `slide-NN.png` of every slide you changed.
4. Critique each changed slide against the checklist below, fix the outline or the figure, repeat.
5. Tell the user what changed, by slide id ("S04: title shortened; S07: new panel B"), and which
   slides they should look at in PowerPoint.

**Read the render's warnings.** `layers stacked` slides have click builds or animations: the render
draws every layer at once, so overlapping layers there are expected — check the HTML layers or
`<stem>_preview/` frames instead, and tell the user to check those clicks in PowerPoint. A `FONT`
line (exit 1) means text was measured in the wrong typeface; the render's line breaks can't be
trusted until it's fixed.

## Checklist for every slide

- The title is one claim and fits on one line (two at most). If it wraps badly, shorten it.
- One idea per slide; the figure is the evidence for the title, legible from the back of the room.
- No secondary text: no subtitles, captions, footnotes or grey text. `deck.require_clean` fails the
  build on grey or sub-18 pt text; detail goes in `notes:`.
- Figures: made with figlib's checks (figcheck for matplotlib; check_layout + export_svg for
  schematics, via the `scientific-figure-design` skill). One colour per entity across the whole deck.
- Nothing overflows the slide or collides in the render.
- Illustrative (not real) data carries `tag: Expected result`.

## The audience pass

The per-slide checklist catches layout; it doesn't catch a talk that loses its audience. Once the
deck is complete, and again before a high-stakes talk (a committee, a defense), review it as that
audience would, from the contact sheet and the notes together:

- Read only what is on screen, slide by slide. Where does a viewer get lost, or need something that
  is only in the notes (a number, a control, a definition)? Move it on screen or cut the gap.
- Write the questions this audience will ask, slide by slide, most damaging first. For each, say
  whether the talk already answers it, the notes cover it, or nothing does (a backup-slide candidate).
- Check the arc: does each slide's claim follow from the previous ones, and does the last slide
  answer the first?
- Ignore "layers stacked" slides' overlaps: that is the render, not the deck (check those clicks in
  `<stem>_preview/` or PowerPoint).

Report it to the user as a short list (gaps, top questions, proposed backup slides), not as edits:
they choose what to change.

## Figures and builds

- Keep each figure's source next to it in `figs/` (script or HTML) and regenerate rather than
  hand-editing an SVG.
- Specific proteins or complexes: real silhouettes from structures, not screenshots or made-up blobs:
  `python -m figlib.silhouette <UniProt IDs or cofold.cif> --svg figs/x.svg` (details in the
  `scientific-figure-design` skill). Offer this whenever a slide shows proteins.
- Panel-by-panel builds: group the HTML figure into `<g id="L1">`, `L2`, … with a `<rect id="bg">`,
  then `python -m figlib.layers build figs/fig.html L1 L2 L3`, and in the outline
  `figure: figs/fig_L1.svg` followed by `build:` lines for L2, L3.
- Motion: `python -m figlib.layers anim figs/fig.html` (the figure defines `window.ANIM`; see
  `python -c "import figlib.layers as m; help(m)"`), then `animation:` in the outline. Look at
  `figs/<stem>_preview/` to check each click: the previews are worked out from the steps, as
  PowerPoint will play them. A warning that `ANIM_STATE` disagrees means the figure's own idea of a
  click differs from the steps; compare `<k>.png` with `<k>_state.png` and fix the steps.
- A static picture from an HTML figure: `python -m figlib.export_svg` (preferred), or
  `python -m figlib.export_png fig.html fig.png` (3x) where an SVG won't do.

## Rules

- Never edit the `.pptx`. If the user has edited the .pptx by hand, ask before rebuilding (it will
  overwrite their edits) and carry their changes into the outline first:
  `python -m figlib.deck diff talk.pptx their_copy.pptx --apply talk.md` carries their title, notes and
  credit edits into the outline (`--dry-run` first) and lists the rest; without `--apply` it lists what they changed (titles with italics,
  added/deleted slides and text boxes, replaced or moved pictures, click counts, notes). Keep a copy of
  each deck you hand over, so there is a "built" side to diff against. A `no-fallback` line means their
  PowerPoint dropped the SVG pictures' PNG fallbacks: renders of THEIR file draw those blank, so render
  the rebuilt deck, not theirs.
- Don't renumber slide ids when reordering; they are labels, and the footer numbers come from order.
- Keep the deck building at every step; a build that exits 1 is not a deck to hand over.
- When handing over: the .pptx path, the contact sheet, slides with clicks/animations to check in
  PowerPoint, and anything still MISSING or marked `[DRAFT]` in notes.
- A PDF to send (committee pre-read, Slack) is never a render of the live deck, whose animated
  slides draw every layer at once: `python -m figlib.outline talk.md --handout`, then
  `python -m figlib.render talk_handout.pptx`, and send `talk_handout_render/talk_handout.pdf`.
  Animated slides show their final frame; any listed as having none, re-run `figlib.layers anim`.
