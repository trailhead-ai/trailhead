---
name: brainstorm
description: >
  Reach a shared understanding with the operator of exactly what to build, then write it as one spec
  record: problem, objectives, acceptance criteria, non-goals and the feature's first stage. Use for
  /craft:brainstorm, or when the user is still working out what to build: "thinking about", "what
  if", "exploring", "noodling on", "should we", "wondering about", "kicking around", or when handed an issue whose what or why is still open. Not for a bug
  fix, and not for work whose what and why are already settled and only need building: build that directly from a task.
---

# Brainstorm

Work out with the operator what to build and why, and write it down as one spec. The spec is the
record of an understanding you both already share, not a way to reach one.

## Done when

- You and the operator would each describe what gets built, and the first version of it, and land on
  the same answer. The operator said so to your playback.
- One `spec` record exists at status `draft`, holding that understanding and labelled with its stage
  and tier.
- Nothing else was started: no review and no mapping of stages. Tell the operator the spec's id,
  that it is a draft until its review (`/craft:spec-review`, theirs to start) makes it `ready`, and
  any deferred tasks you created, and stop there.

## Start from what is already known

When you are given an issue, read `../_shared/issue.md` now and follow it in full. What the issue says
is already known: don't ask for it again.

Read the vault before you ask anything: `lore search` for the area, earlier specs, decisions,
dead-ends and lessons. Read the code where it answers a question. Ask the operator only what the
vault and the code can't tell you: intent, priorities, trade-offs, the behaviour they want.

Record ids and names from the vault go into `lore` command lines, and a vault is shared-write. Check
each against `^[A-Za-z0-9._/-]+$` before you substitute it (`../_shared/security.md`); one that
fails is refused and reported, never quoted or escaped in.

## Reach the shared understanding

Ask one question at a time, and give your recommended answer with each, specific enough to be wrong.
Go after what an implementer would still have to guess: vague verbs, fuzzy nouns, what "working"
looks like, and the edges that would change the design (empty and failure states, existing data, who
else is affected, how it is undone). An edge that only matters once people rely on the feature is
still asked; its answer becomes a criterion for that later stage.

How much to ask depends on what you were given:

- **Too vague to settle** (no problem you could state, no one it is for): don't write a spec from
  guesses. Ask the question that most shapes it, with your recommendation, and wait.
- **Already decided** (the operator states the problem, the behaviour and the bar): don't grill it
  again. Put your recommendation for any real gap in the playback itself, not in questions before
  it, then write the spec once the operator agrees.

### The first version

Describe the destination: the feature as it will be once finished. Then, in a message of its own,
propose the crudest first version that proves the idea, and wait for the answer. An answer that
changes it is folded in and the proposal read back again. When the operator already stated the stage
and the first version, don't propose one: confirm theirs in the playback. Either way it settles:

- **The stage it is at.** Nobody relies on it yet: **Prove**. People rely on it: **Use**. It must
  hold up under load, abuse and failure: **Harden**. Read it from what exists; ask if nothing does.
- **What the first version does, what it skips, and the shortcuts it takes,** each named, so a gap
  is never mistaken for an oversight.
- **Keep a Prove version off a sensitive surface.** When it would touch money, credentials or
  access, or real people's data or records, propose how it stays off (test mode, test accounts, a
  flag, no real data), because a version on the live surface needs that surface's full care. If it
  can't stay off, say so, and its criteria carry that care.
- **Each criterion's stage.** The rest of the destination stays in the spec, tagged with the later
  stage it is needed at, never cut.

### Decisions in the operator's words

Each specific the operator settles (an exact name, wording, value, path, identifier or interface
shape) is a decision, kept as they said it, numbered D1, D2, … in the order settled. Never restate
one at a higher level: a criterion that needs the exact thing can only be checked against it. A
detail the operator leaves to the builder ("your call") is not a decision and is pinned nowhere. A
decision the operator rejects stays on the list, to land as dropped.

### Play it back

Before writing anything, play back what gets built in your own words: the problem, the behaviour,
the acceptance bar, the stage, the first version and what it skips. Then read every decision back
**word for word**, numbered, so the operator confirms the wording and not a paraphrase. Wait for
their yes.

- A decision the operator adds or corrects is folded in, and the whole list read back again. The
  spec is written from the list they last confirmed; a replaced wording appears nowhere in it.
- Read back, in a reply of its own, every decision you would drop or move to a deferred task, each
  with its reason, and create nothing until they say yes. A refused drop keeps the decision.
- Secrets and contact details (a credential, a token, an email, a phone number, an address) are
  spoken only in the playback. Say which values will be withheld; every durable write this session
  makes (the spec, any record, candidate, title or label, any brief to a subagent) carries
  `[withheld]` in their place.

A playback that turns up a gap sends you back to asking.

## One spec

A brainstorm writes exactly one spec. When what you found is several independently shippable pieces,
spec the smallest one that still delivers something to its user. Read back each piece you would move
out, then capture each as an open `task` record with a revisit condition, quoting the decisions it
takes over, and name them under the spec's Open Questions / Risks.

## Write the spec

Fill craft's spec template (`${CLAUDE_PLUGIN_ROOT}/templates/spec.md`): Problem, Objectives, Stage,
Acceptance Criteria, Required Interfaces, Non-Goals, Constraints, UI Direction (or `n/a`), Open
Questions / Risks, Decisions and Related. Strip the template's comments; follow their bars for
criteria (one assertion each, a `*Verified by: …*` trailer, no implementation identifier).

- **Stage:** `Current:` with a one-line reason, `Since:` (today for a new feature), `First
  version:`, `Skips:` and `Shortcuts:`. Every criterion carries its stage as a second trailer:
  `*Stage: Prove.*`, `*Stage: Use.*` or `*Stage: Harden.*`.
- **Each specific where it belongs, and nowhere else:** a name or wording the user types or sees
  sits word for word, as plain text and not a code span, in a sub-bullet under the criterion it
  pins; an internal name (a file path, a function, a flag) sits under Required Interfaces or
  Constraints; a decided interface shape under Required Interfaces; a rejected decision only in the
  Decisions list.
- **Decisions:** one entry per confirmed decision, `- **Dn.** <decision, in the operator's words> →
  <landing>`, with the literal arrow. The landing is criterion numbers (`AC1, AC3`), a section with
  its `## ` marker (`→ ## Required Interfaces`), or `Dropped — <reason>` with the em dash. A
  decision moved to a deferred task lands `→ ## Open Questions / Risks`, and that section names the
  task. With nothing settled the section is the one sentence `None settled in this brainstorm.`

A spec written for an issue links to it: add `--related-url '<link to the issue>'` to the create below,
and name the issue under Related.

Certify the body, then write it. A non-zero exit names what to fix in its `reason-code:` line:

```sh
${CLAUDE_PLUGIN_ROOT}/scripts/spec_stage.py check < <body file>
lore record create --kind spec --title "<topic>" --status draft \
  --label craft/stage=<stage> --label craft/tier=<tier> < <body file>
```

Programs read the stage and tier from these labels, not from the body, so both values are lowercase.
The stage is the one `spec_stage.py check` prints. The tier is `trivial`, `normal` or `sensitive`,
judged from what a mistake in the first version would cost: `sensitive` when it could lose or leak
data, cost money or be hard to undo.

A spec that replaces an earlier one carries `--label craft/supersedes=spec/<predecessor>`; leave the
predecessor as it is. When the brainstorm started from a task carrying the `route=brainstorm`
label, close it once the spec exists:
`lore record supersede task/<source> --by spec/<spec>`, then
`lore record update task/<source> --unset-label route`.

A settled (`ready`) spec is changed through `/lore:correct`, not by a new brainstorm, unless the new
thinking moves its scope; then it is a new spec that supersedes the old one. A brainstorm started on
a `spec/<id>` is that case: the spec it writes is the successor, labelled as above.
