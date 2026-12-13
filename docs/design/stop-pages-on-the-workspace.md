# Stop pages: the full message on a workspace page, the decision in the session

This design doc fixes the three states a slice or plan stop can be in once its full message goes to a page. The
render scripts (slice_render.py for the proposal stop, plan_render.py for the plan stop) own the choice. Each builds the
stop's structured content, asks the page seam (stop_page.py) to publish it, and prints one message: the decision-only
message when a page was published, or a notice followed by the full message when not.

## State — Page published

Trigger: the run is placed in a camp workspace, the publish-site script is found beside craft, and it exits 0 printing a
link of the expected shape.

What the operator sees in the session: the stop's title, only what needs their decision (the recommended move, each
item blocking approval, each open Critical as its own "- C<n>. " line with the worker's recommendation, each
unanswered parked question with its options for a plan; the claim and the confirm-or-redirect choice for a slice), the
choices they can reply with, and the page link with the caveat line the publisher printed (relayed, with the name of
the publishing host the link carries). The session neither opens the page nor retypes it.

What is on the page: Trailhead's look (paper, pine and blaze, serif headings over a sans body, both falling back to the
system's own faces). A pine header band draws the route (spec, slice, plan, execute) as a trail with this stop marked.
The decision sits in a side panel that stays in view beside the detail; it comes first in document order, so a narrow
screen shows it on top. A slice page maps every criterion of the spec as one mark per criterion, a row per spec
heading, ahead of the lists. Then the detail built from the structured content: for a slice, every
criterion of the spec grouped under the spec's own headings with a badge saying whether this slice covers it, covers
it partly, leaves it for later, waits on a check or is set aside; for a plan, each planned task with what it delivers,
the calls the worker made alone, council Criticals grouped by disposition, parked questions with their options and
costs, the narrowing and the prior-art note. Each kind is its own element with its own class, not Markdown run
through a converter. Every worker word is HTML-escaped; the page loads nothing from outside.

What the system records: the stored ask message (ask.md and its hash in the ask event) is the decision-only message the
operator was shown, so plan_dispose.py's check that a disposed Critical was shown still reads the open Critical lines
from it. The page lives under the workspace's sites/ tree and goes with the workspace.

How it is verified: unit tests build a page from structured content and read it back with an HTML parser; a
seam smoke runs the real publish-site script against a temporary camp state root; the plan integration test answers
a Critical from the shortened message and sees it disposed.

## State — Page cannot be published

Trigger: the run is in a workspace but the publish-site script is not found, exits non-zero, times out, or prints no
link of the expected shape.

What the operator sees: a first line saying that no page was published and the fixed reason code (publisher-missing,
publish-failed, publish-timed-out or no-link; none of the publisher's own words), then the whole full message exactly as
the stop printed it before pages existed. Every choice and every Critical line is in it, so replying works as it
always did.

What the system does: nothing is parked and no step fails; the render still exits 0, so a missing sibling plugin never
blocks a run (the full-adoption path publishes, the vanilla path reads the terminal). The temporary folder the page was
built in is removed on every path.

How it is verified: tests make the publisher missing, exit non-zero, time out and print no link, one at a time, and
assert the message starts with the notice naming that reason and then holds the full message byte for byte.

## State — Run outside a camp workspace

Trigger: the run's placement is the cache (its opened workspace is "none"), so there is no workspace to scope a page to.

What the operator sees: a first line saying the run is outside a camp workspace so no page was published, then the
full message, as in the previous state. No vault is ever published to: a stop page is workspace-scoped or it does not
exist.

What the system does: the page seam is not asked to publish and the publisher is not started; no folder is built.

How it is verified: a run opened from a plain checkout (cache placement) renders the notice and the full message and
starts no publisher; a run opened from a workspace root or a member of one resolves its workspace directory.
