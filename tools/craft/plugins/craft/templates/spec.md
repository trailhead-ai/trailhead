# {{name}}

## Problem
<!-- What situation or gap is this spec addressing? Why does it matter now? -->

## Objectives
<!-- Measurable outcomes this work achieves. Each bullet is a concrete goal. -->

## Stage
<!-- Where this feature stands, and the first version that proves it. The stages, in order:
Prove (nobody relies on it yet: the crudest version that shows the idea works), Use (people rely
on it: it has to keep working for them), Harden (it has to hold up under load, abuse and failure).

- Current: <Prove | Use | Harden> — <one line on why: who relies on it today>
- Since: <YYYY-MM-DD, the day the feature entered the current stage>
- First version: <what the current stage's version does, in a sentence or two>
- Skips: <what that version leaves out, in a few words each, so nobody mistakes it for an oversight>
- Shortcuts:
  - <a shortcut taken, named so nobody takes it for finished work>

A first version that would sit on a sensitive surface (money, credentials or access, real
people's data or stored records) says here how it is kept off it: test mode, test accounts, a
flag, no real data. -->

## Acceptance Criteria
<!-- The bar that must be met for this to be considered done. Specific and
testable: name the observation that distinguishes pass from fail.

One top-level `- ` bullet per criterion, each prefixed `**ACn.**`. A `###`
sub-heading may group criteria without itself being one. A nested sub-bullet
qualifies its parent rather than forming a criterion of its own.

Atomicity bar: a criterion carries exactly one independently deliverable
assertion — one half could ship, alone, and be useful. The test is
deliverability, never surface conjunction: an "and" does not itself make a
criterion compound, and a criterion with no "and" can still be compound.

  - Compound (split it): "a reviewer can approve a submission, and the
    submitter is notified." The halves land in different phases and either
    ships useful without the other — two ACs.
  - Not compound (leave it): "a manager can change a shift's start and end
    times, with validation against the store's opening hours." The
    validation is not separately shippable from the edit it guards — one AC.

No implementation identifier bar: a criterion names the artifact it is about by its role
or purpose, never by its literal identifier — no function name, file path, endpoint, or
symbol. One move covers every shape: say what the artifact does or means, not where it
lives.

  - Refused (names the endpoint): "- **AC1.** The `POST /users` endpoint returns `201`.
    *Verified by: automated assertion.*"
  - Conformant (names the role): "- **AC1.** A client creating a user gets a response
    confirming the user was created. *Verified by: automated assertion.*"

Stage tag: every criterion also names the stage it is needed at, as a second trailer after the
verification one — `*Stage: <Prove | Use | Harden>.*`. That is the current stage: a spec covers
one version, and what the destination needs later is not in it.

  - Conformant, in a spec at Use: "- **AC2.** Each client keeps its own rules. *Verified by:
    automated assertion.* *Stage: Use.*"

Verification method bar: every criterion names exactly one of three sanctioned
verification methods, appended as a trailer — `*Verified by: <method>.*` — where
`<method>` is `automated assertion`, `design doc review`, or `manual check`. The trailer
is required on every criterion, including one an automated assertion verifies — there is
no exemption for that case. Free text ("verified by: manual testing") is not sanctioned.

  - Refused (omits the trailer): "- **AC1.** A client creating a user gets a response
    confirming the user was created."
  - Conformant (states the method): "- **AC1.** A client creating a user gets a response
    confirming the user was created. *Verified by: automated assertion.*"

Pinning an exact name or wording: when the literal spelling is the contract, keep the
criterion in role terms and pin the literal as a nested sub-bullet under it. The sub-bullet
qualifies its parent and is not a criterion of its own, but it is read with the criterion,
so an implementation identifier in a code span there is refused just as in the criterion.

  - Conformant (pins the wording in a sub-bullet): "- **AC1.** A user who submits an empty
    form sees a message that a name is required. *Verified by: automated assertion.*
    - The message reads: Name is required"
  - Refused (pins an identifier in a sub-bullet): "- **AC1.** A user who submits an empty
    form sees a message that a name is required. *Verified by: automated assertion.*
    - Raised by `validate_name` in the signup form"

Named limits: the identifier bar above only inspects inline code spans — a path or symbol
written in bare prose, without backticks, is a false negative it accepts. A spec predating
the `**ACn.**` identifier convention is exempt from both bars until it adopts identifiers.
And naming a status or error value by its role trades away the criterion's ability to pin
that value's exact literal wire spelling — when the literal spelling itself is the
contract, a human still maps role to literal when writing the assertion. -->

## Required Interfaces
<!-- Name each boundary this spec implies and the acceptance criteria that boundary
must satisfy. This section does not define an interface's shape — a boundary is
named here and defined at slice time, once a slice actually needs to build it.
The exception is an interface shape the operator already decided: record that shape
here, in the operator's words, as a decision landed where it belongs. Implementation
identifiers (function names, file paths, endpoints) belong in this section, never in
an acceptance criterion. -->

## Non-Goals
<!-- Explicitly out of scope. Prevents scope creep and clarifies boundaries. -->

## Constraints
<!-- Hard limits: time, cost, compatibility, team capacity, external dependencies.
A decided implementation identifier or fixed value (a flag name, a file path, a limit)
the operator settled lands here when it constrains the work rather than defines a
boundary; it never goes in an acceptance criterion. -->

## UI Direction
<!-- If this touches a user-facing surface: wireframe sketch, interaction notes.
n/a — describe here if there is no UI surface involved. -->

## Open Questions / Risks
<!-- Unresolved decisions, unknowns, or risks that could affect the design.
Each item takes one of these two forms — no other shape is sanctioned:
  - `Accepted risk: <risk>. Owner: <who>. Mitigation: <mitigation>. Revisit if <condition>.`
  - `Settled: <decision already made, and why>.` It names no owner and carries no revisit
    condition.
Work put off to a later version is not an item here, or anywhere else in the spec. -->

## Decisions
<!-- The decisions settled in this brainstorm, each landed where it belongs. One top-level
bullet per decision, in this shape, with the literal arrow:

- **D1.** <decision, in the operator's words> → <landing>

`<landing>` is the criterion the decision was written into (`AC1, AC3`) or the section, written with its
literal `## ` heading marker (`## Acceptance Criteria`, `## Required Interfaces`, `## Constraints`,
`## Non-Goals`, ...). Never drop the `## `. A decision left for later has no entry.
`Dropped — <reason>`, with the literal em dash, is kept for a decision the operator rejected. Two
entries, one landing on a section and one on a criterion:

- **D3.** It saves its output to the summary file. → ## Required Interfaces
- **D1.** The command is called invoice-summary. → AC1

When nothing was settled, the section is the single sentence: None settled in this brainstorm.

A list brainstorm writes, with no operator to confirm it, opens with this one sentence,
copied verbatim: The operator has not confirmed this list. -->

## Related
<!-- Links to related specs, decisions, or plans. Use [[wikilink]] or bare path. -->
