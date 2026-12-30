---
name: spec-review
description: >
  Review a draft spec adversarially and move it to `ready`, in this session: one
  fresh-context reader for a Normal spec, and the security and reliability lenses beside it for a
  Sensitive one. The session settles every finding itself (fixed, accepted, dropped or left for
  later) and asks the operator only about direction: a change to what the spec is for.
  TRIGGER when: the user says "review this spec", "spec review", "review the spec before it advances",
  "adversarial spec review", "is this spec ready", or invokes /craft:spec-review, with a spec name.
  DO NOT TRIGGER when: the spec is already `ready` (a settled spec is changed with /lore:correct),
  the record is not a spec, or the ask is to review a plan or code.
---

# Spec review

A spec is cheapest to fix before anything is built from it. Review it once, adversarially, settle
what the review finds, and move it to `ready`.

**Done when** the spec is `ready`, a builder could work from it without guessing at anything that
changes what a user gets at this stage, and the operator has a short report of what was fixed,
accepted, dropped or left for later. Or, when it cannot be made ready yet, the spec is left a draft
and the report says exactly what holds it.

## Argument

A spec id or bare name (`/craft:spec-review spec/<name>` or `<name>`). If it is missing, ask which
spec. Check the bare name against `^[A-Za-z0-9._-]+$` before it goes into any command; a value that
fails is never put in a command: say it failed validation and stop.

## Read the spec

`lore record show spec/<name> --json` gives the body, its status and its `revision`. Only a `draft`
is reviewed. Its vault is the one in `lore vault ls` whose path holds `spec/<name>.md`; when more
than one does, ask which. Take the stage from its `## Stage` section.

**Tier.** Take it from the spec's `Tier:` line, else judge it by what a mistake in the feature would
cost: Sensitive when it could lose or leak data, cost money, or be hard to undo, or when it touches
a surface on the repo's `area/sensitive-surfaces-<repo>` list (a path on the list is a reason to
look, not a tier by itself). Normal otherwise. The tier only goes up: when the review shows the work
is Sensitive, add the Sensitive lenses then.

## Review

Start each reader in a fresh context, with the spec's name, its text, its stage and its tier, the
`lore` command this session runs, and no opinion of yours:

- **Normal:** one reader, `craft:spec-reader`.
- **Sensitive:** `craft:spec-reader`, `craft:attacker` (security) and `craft:breaker` (reliability),
  started together. Ask the two lenses to review the spec as a design before it is built, and to
  rate each finding Critical, Important or Minor with its fix.

Readers never see each other's answers. A finding two readers reached on their own outranks one a
reader asserted forcefully.

## Settle the findings

Every finding ends in exactly one of four places, decided by you:

- **Fixed:** the spec is changed to close it. Write the fix in the spec's own terms, as what the
  feature does, never how it is coded.
- **Accepted:** real at this stage, but left as it is, because the cost of the fix outweighs the risk.
- **Left for later:** it matters only at a later stage. It goes nowhere in the spec, the review
  summary included; the operator sees it in the report and picks its place.
- **Dropped:** wrong, already covered, or a preference, with the reason in one line.

Weigh by the cost of being wrong. Fix only a Critical or Important finding that matters at the
current stage; a Minor finding is accepted, dropped or left for later and never changes a criterion,
so a sound spec reaches `ready` as it was written. A fix that would undo a shortcut or non-goal the spec writes down
is a direction question, not a fix. Check a factual claim before you act on it. On a Sensitive spec
a security finding that is exposed at the current stage is fixed or put to the operator, never
dropped or left for later.

**Ask the operator only about direction**: a fix that changes
the spec's problem, its objectives, its scope or its stage, or that goes against a decision the
operator recorded in the vault. Put all such questions in one message, each as "I think we should do
X, because A, B and C", and take their answer as settled. Every other call is yours; never put a
wording or a per-finding decision to the operator.

Write the fixes into the spec with one update, from a file: `lore record update spec/<name> --vault
<vault> --base <revision> < <file>`, the file holding the whole new body and `<revision>` the one
from a read just before it. A refusal for a stale base means someone else changed the spec: read it
again and re-apply, once; a second stale refusal is reported and the review stops.

## Move it to ready

Write the review's summary to a file, one plain line each, no line starting with `#`: first
`spec-review` with the tier and which readers ran, then one line per finding saying fixed, accepted
or dropped and why. The summary is stored in the spec, so leave out every finding left for later.
Then:

```
${CLAUDE_PLUGIN_ROOT}/scripts/ready_flip.py --spec <name> --vault <vault> --stamp-file <summary file>
```

It runs the ready gate over the spec and flips it only when the gate passes, adding the summary to
the spec's review section in the same write. When the spec carries a `craft/supersedes=spec/<old>`
label, it then supersedes that earlier spec and prints `superseded: spec/<old>`; until then the earlier
spec stays in force, so never retire it yourself before the flip. A refusal prints a `reason:` line naming each
criterion it holds and why (a code name in a criterion, a missing or unreadable verification
method): fix them and run it again. A criterion refused a second time is reported and the spec stays
a draft. A refusal over the label is reported, not worked around: which spec this one replaces is the
operator's to say. Exit 2 means it could not finish: report the reason and stop, except that for
`supersede-failed` the spec is already `ready`, so run the command the reason gives, once, and report
what came of it.

## Report

Lead with the outcome: the spec is `ready`, or it stays a draft and why. When it replaced an earlier
spec, name that spec and say it is now superseded; when that step failed, say instead that both specs
are in force and give the operator the command. Then the findings, grouped
Fixed, Accepted and Dropped, one line each in plain words, and the answers the operator gave. Do not
start the next ritual: the operator chooses when to map a stage or build.

The findings left for later come last. For how to show them, before you write the report:

Read `../_shared/later-work.md` now and follow it in full.

The parent here is the record this spec itself sits beneath, when it has one. One the operator wants
done now goes into this spec: through `/lore:correct` once it is `ready`, by a plain update while it
is a draft.
