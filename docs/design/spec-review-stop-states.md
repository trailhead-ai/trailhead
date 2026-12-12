# Spec review stops: the eight states a stop can be in

This design doc fixes the eight states the spec review run's stops can be in. The run is a run-engine run of the
`gauntlet` ritual. Its render scripts own the choice of state: the direction stop and the fine stop are rendered by
the review's render script (gauntlet_render.py) and published as a workspace page by the page seam (stop_page.py); the
answer path (gauntlet_answer.py, gauntlet_settle.py) owns the understanding, the confirmation and the write. The words
design change, direction stop and fine stop below mean what the spec means by them: a design change is something a
finding would change in the spec's problem, objectives, non-goals or decisions, a criterion added or removed, or
anything a security finding raises; the direction stop is where the operator settles every design change; the fine stop
is where the wording edits are shown after the direction is settled.

## State — Direction stop lists one or many design changes

Trigger: every reviewer has reported or been named as failed, the judge worker has returned a judgement that passed its
file check, and at least one finding is a design change.

What the operator sees in the session: one numbered entry per design change (1., 2., ...), each saying in the terms of
the spec's problem, objectives, non-goals or decisions what it does to the design and why, with no finding identifier
and no criterion number. An entry that revisits something the spec settles quotes that decision in the spec's own
wording. An entry that decides something the spec leaves open lists its options, each with its cost, and marks the
recommended one. Every entry that needs the operator carries a recommendation and its reason. A security finding is its
own entry with its full reasoning. With one design change the message holds one numbered entry; with many it holds them
in number order. Then the plain-words invitation (no fixed reply form), the page link with the caveat line the
publisher printed, and nothing the page holds in more detail.

What is on the page: one section per design change, in number order, each opening on its options and reasoning, then
the findings behind it, then its edits shown before and after. The numbers match the message. A design change keeps its
number in every later round: one that comes back from the fine pass is added after the highest number held.

What the system records: the numbered design changes (design-changes.json) in the run directory, the stored ask message
and its hash, and the spec's revision at the moment the stop was rendered (the anchor the stale state compares to).

How it is verified: tests feed the render script a judgement holding one design change, then three (one a security
finding, one revisiting a settled decision, one deciding an open item), and assert the numbers, the quoted decision, the
marked recommendation, that the message holds no finding identifier or criterion number whatever the judgement's text
holds, and that the page sections come in number order; a round that returns a design change keeps its earlier numbers.

## State — Direction holds with no design change

Trigger: the judgement holds no design change, so every finding is a wording matter for the fine pass.

What the operator sees: a stop that says the direction holds and, for each group of reviewers (facts, premises, the four
lenses, consistency, underdetermination), one line saying what the group checked. It still stops: the operator's go is
needed before the fine pass runs. A group whose reviewer failed says so instead of a check line.

What the system does: a bare go is accepted at this stop (it has nothing to settle, so no understanding is shown) and
the run goes on to the fine pass; any other message goes through the same reading as at a stop with design changes.

How it is verified: a judgement with no design change renders the holds message with every group named; a go answer
routes to the fine pass and writes nothing to the spec; a go answer at a stop that does hold a design change is refused
and the stop stays open.

## State — Reviewer failed after retry

Trigger: a reviewer's worker step ended its engine retries without a valid report, so the chain moved on to the next
reviewer.

What the operator sees: the direction stop names each failed reviewer in plain words (what it checks, not its step name)
and recommends re-running it or proceeding, with the reason for the recommendation (a failed security lens is
recommended for re-running, a failed consistency or underdetermination pass may proceed). Findings from the reviewers
that did report are shown as usual, and the judge was told which reviewers failed.

What the system does: a re-run answer sends the run back to the one failed reviewer's step and then through collection
and judging again, so the stop is rendered again with the remaining failures if any. A proceed answer, or any
settlement, goes on without it. Nothing is written to the spec by either.

How it is verified: the real step file is driven with a stub worker that fails one reviewer twice: the run reaches the
stop, the stop names that reviewer and both choices, a re-run answer runs only that reviewer again, and a proceed answer
reaches the fine pass.

## State — Stop page could not be written, full message shown in the terminal

Trigger: the stop's page cannot be published (publisher missing, failed, timed out, no link) or the run is outside a
camp workspace.

What the operator sees: the first line says no page was published with the fixed reason code, then the whole message
the stop would have printed, including every design change's options, costs and edits in words, so answering works as it
does with a page.

What the system does: nothing parks and no step fails; the render still exits 0. The message stored for the stop (ask.md
and its hash) is the message the operator was shown, in either case.

How it is verified: the same four publisher failures and the cache placement the existing stop pages are tested with are
applied to the direction stop and the fine stop, and each asserts that the message starts with the notice and then holds
the full message with every numbered design change.

## State — Fine stop shows wording edits and operator-only checks

Trigger: the direction is settled and the fine worker has drafted its edits against the spec with the direction edits
applied, and none of its edits is a design change.

What the operator sees: the number of wording edits and one line saying what they amount to, then each check only the
operator can make, listed in that criterion's own words with the line to reply with to approve it (approve plus the
criterion's number, on a line of its own). The wording edits themselves are on the page, not in the message.

What the system does and records: the wording of each operator-only check as shown is fingerprinted when the stop is
rendered, and an approval is bound to that fingerprint, so rewording the check after it was shown voids the approval. A
fine-pass edit that touches the problem, objectives, non-goals or decisions, adds or removes a criterion, comes from a
security finding, or changes what a criterion checks sends the run back to the direction stop as a new design change
instead of reaching this state. Only an exact approval line approves; a plain-words answer approves nothing.

How it is verified: a drafted set of edits with only rewordings renders the count, the gist and the checks; the same set
with one edit of each kind above routes back to the direction stop and renders nothing here; a reply that says approve
in plain words, or names the number inside a longer sentence, approves nothing, and an exact line approves it only while
the criterion's wording is the one shown.

## State — Answer understood, shown for confirmation

Trigger: the operator answered a stop in plain words and the answer reader worker's reading passed its file check.

What the operator sees: before anything is written, one entry per design change saying what the run understood the
answer to mean (follow the recommendation, take this option, accept the finding as a risk, dispute it, or settle it in
these words), quoting the operator's own reason where there is one, and a choice to confirm or to say what was
misunderstood. A pushback that gave no reason is not shown as settled: the entry says a reason is needed and asks for
it. A design change the answer did not mention stays open and is shown as such.

What the system does and records: the reading is stored as the settlements, and this message is rendered from those same
settlements. On confirmation the write step renders them again, refuses if the result differs from the message shown
(the hash the log recorded), and writes exactly those settlements: the accepted design changes' edits, and a decision in
the operator's words for each open item they settled. Nothing is written before the confirmation. A correction instead of
a confirmation is read again and shown again.

How it is verified: a reading whose quoted reason is not a substring of the operator's words is refused; a pushback with
no reason is shown as needing one and writes no reason; the same settlements always render the same message, and a
confirmation after the settlements were altered on disk writes nothing; a confirmed run writes the edits and the
decisions it showed and no more.

## State — Message asks a question, stop stays open

Trigger: the operator's message at a stop asks something instead of answering (for example, what a design change would
do to a particular criterion).

What the operator sees: an answer to the question from a one-off worker, then the same stop again, unchanged, with its
numbers and choices.

What the system does: nothing is recorded as an answer, no settlement is stored, nothing is written to the spec and the
stop's ask stays open. A message that mixes a question with an answer is read for its answers, and the part that asks is
answered the same way; an answer the reader marks as a question is treated as no answer.

How it is verified: a message the reader marks as a question leaves no operator-answer event and no settlement file and
the stop re-renders identically; a mixed message settles only the design changes it answers.

## State — Spec changed since the stop was shown

Trigger: the spec's revision when a confirmed write begins is not the revision recorded when the stop was rendered, or a
settled design change's edit no longer applies because its before text is gone or now occurs more than once.

What the operator sees: the stop again with a first line saying the spec changed after it was shown, naming the design
changes whose edits no longer apply, and the choices to stop the run and start the review again from the changed spec.

What the system does: nothing is written, not even the edits that still apply, because a half-applied acceptance is a
state nobody reviewed. The settlements are kept in the run directory but never written; the run's end says to start the
review again.

How it is verified: the spec is changed between rendering and confirming (once in a section no edit touches, once inside
an edit's before text) and the confirmation writes nothing, leaves the spec byte for byte as it was, and shows the
notice naming the affected design changes.
