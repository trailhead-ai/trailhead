---
name: spec-review
description: >
  Review a draft spec adversarially and move it to `ready`, in this session with no run engine: one
  fresh-context reader for a Normal spec, and the security and reliability lenses beside it for a
  Sensitive one. The session settles every finding itself (fixed, accepted or dropped) and asks the
  operator only about direction: a change to what the spec is for.
  TRIGGER when: the user says "review this spec", "spec review", "review the spec before it advances",
  "adversarial spec review", "is this spec ready", or invokes /craft:spec-review, with a spec name.
  DO NOT TRIGGER when: the spec is already `ready` (a settled spec is changed with /lore:correct),
  the record is not a spec, the user asks for the gauntlet by name (/craft:gauntlet), or the ask is to
  review a plan or code.
---

# Spec review

A spec is cheapest to fix before anything is built from it. Review it once, adversarially, settle
what the review finds, and move it to `ready`.

**Done when** the spec is `ready`, a builder could work from it without guessing at anything that
changes what a user gets at this stage, and the operator has a short report of what was fixed,
accepted or dropped. Or, when it cannot be made ready yet, the spec is left a draft and the report
says exactly what holds it.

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

Every finding ends in exactly one of three places, decided by you:

- **Fixed:** the spec is changed to close it. Write the fix in the spec's own terms, as what the
  feature does, never how it is coded.
- **Accepted:** real, but left as it is, with the reason: it matters only at a later stage (record
  it in the spec as a shortcut or a later-stage note), or the cost of the fix outweighs the risk at
  this stage.
- **Dropped:** wrong, already covered, or a preference, with the reason in one line.

Weigh by the cost of being wrong. Fix only a Critical or Important finding that matters at the
current stage; a Minor finding is accepted or dropped and never changes a criterion, so a sound spec
reaches `ready` as it was written. A fix that would undo a shortcut or non-goal the spec writes down
is a direction question, not a fix. Check a factual claim before you act on it. On a Sensitive spec
a security finding that is exposed at the current stage is fixed or put to the operator, never
dropped or deferred to a later stage.

**Ask the operator only about direction** (and for a human-only approval, below): a fix that changes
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
or dropped and why. Then:

```
${CLAUDE_PLUGIN_ROOT}/scripts/ready_flip.py --spec <name> --vault <vault> --stamp-file <summary file>
```

It runs the ready gate over the spec and flips it only when the gate passes, adding the summary to
the spec's review section in the same write. A refusal prints one `ready-refusal:` line per
criterion it holds, with what clears it: fix the ones that are yours (a criterion with no
verification class, a code name in a criterion) and run it again. A criterion refused a second time
is reported and the spec stays a draft.

A human-only check needs the operator's approval, which only they give. Get its fingerprint with
`${CLAUDE_PLUGIN_ROOT}/scripts/human_only.py fingerprint --spec <name> --vault <vault> --criteria
ACn`, show the operator the criterion's text and ask them to reply `approve ACn` if a person must
check it. Save their reply exactly as typed, never words of yours, and pass it with
`human_only.py approve --spec <name> --vault <vault> --criteria ACn=<fingerprint> --reply <file>`.
Then run the flip again. Exit 2 from either script means it could not check: report the reason and
stop.

## Report

Lead with the outcome: the spec is `ready`, or it stays a draft and why. Then the findings, grouped
Fixed, Accepted and Dropped, one line each in plain words, and the answers the operator gave. Do not
start the next ritual: the operator chooses when to slice or build.
