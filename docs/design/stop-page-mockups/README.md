# Stop page mockups

Hand-built mockups of the slice and plan stop pages, written to settle how the pages look and how the
operator answers from them. They are visual references, not generated output: the content is typed
into each file by hand, and the page generators do not read them.

Open either file in a browser straight from disk.

- `plan-stop.html`: a plan stop for a made-up slice (camp teardown refusing while a workspace holds
  unpushed work). Its record links point at an `example` vault that does not exist.
- `slice-stop.html`: a slice stop (run 20261212t021819z-190e1b, stop 8).

## What they establish

- **Look.** Trailhead's palette and type, as the public site uses them: paper, pine and blaze, with
  Fraunces headings over Inter. A pine header band carries the site's contour lines and draws the
  slice loop (spec, slice, plan, execute) as a trail, with this stop marked by a blaze diamond.
- **Order.** The page opens with what the operator gets: a plan stop shows the behaviour the slice
  delivers, and a slice stop maps every criterion of the spec by its status. Next come the numbered
  items that need a decision, stated against what the slice delivers or risks. Build detail (tasks,
  build order, the worker's build-level choices) comes last, behind a one-line count.
- **Answering on the page.** Each numbered item offers its choices: accept the recommendation, one
  of the item's own options, push back in the operator's words, or ask a question. A side panel that
  stays in view composes one plain-words answer from those choices, which the operator copies into
  the session:
  - nothing changed: `go`
  - changes: `Not yet. Please change these:` and one line per item, by number, in the operator's words
  - any question: the questions first, plus the changes the operator is leaning toward. The panel
    says this is a question, so the stop stays open.
  - stop chosen: `stop`

  Choices live only in the open page. Nothing is saved or sent, and a reload starts again.

## What the real pages must do differently

- **Load nothing from outside.** A stop page loads nothing from outside (see
  `stop-pages-on-the-workspace.md`). These mockups fetch Fraunces and Inter from Google Fonts. The
  real pages either ship the font files beside the page, which needs a dependency entry in
  `CLAUDE.md` like the scratch pad's font, or fall back to system serif and sans faces.
- **Build from structured content.** The real pages build from each stop's structured content, with
  every worker word HTML-escaped. The numbered items come from the same list that the stop message
  is rendered from.
