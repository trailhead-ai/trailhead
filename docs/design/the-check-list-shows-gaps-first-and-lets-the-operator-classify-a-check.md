# The check list shows gaps first and lets the operator classify a check

The check list's view and walk, once each waiting check has a class. A check is a **stopgap** (a
machine could check it once a missing means exists, and it names the gap task that would build that
means), **human-only** (it needs a person's body or senses, named), or **unclassified** (it states
neither). The list leads with the gap tasks, ranked by how many waiting checks each would clear,
then shows the human-only checks, then the unclassified ones, then the set-aside criteria. From the
walk the operator can give an unclassified check a class, move a human-only check to a stopgap, and
still answer a stopgap or human-only check by hand.

```
/craft:checks             # the skill: shows the list, then walks it
checklist_gather.py       # the text view, now grouped by class
checklist_gather.py --json  # the same entries, each with its class and the choices it offers
checklist_answer.py       # saves passed or failed; refuses an unclassified check
checklist_classify.py     # saves a class on one waiting check; the only writer of a class
```

## Where a check's class comes from

A ready spec's criterion text is frozen, so a class given on the list is written to the check's own
waiting entry, as one field after `changed behaviour` and before the history lines:

```
- **AC32.** pending check — task/an-owner-subscribes-with-tax-calculated-on-their-invoices
  - check: Checkout asks for a billing address and tax id, and the invoice shows tax
  - how: run a test-mode checkout from the Billing page with a UK address
  - changed behaviour: no
  - class: stopgap — trailhead/task/stripe-test-mode-checkouts-run-in-ci
  - 2026-11-02 waiting: closed with this check not yet carried out
```

```
  - class: human-only — hearing the voice reply played on a phone speaker
```

A check's class is read in this order, and the first that answers decides:

1. the entry's own `class` field;
2. the class its criterion states in the spec, a `*Stopgap: …*` or `*Human-only: …*` qualifier the
   spec review wrote before the spec went ready;
3. otherwise the check is unclassified. A bare manual check, and a check on a criterion the spec
   calls machine-verified, are unclassified here: the list cannot tell what would check them.

A set-aside criterion has no class and is shown as it is today. The waiting section stays at the end
of the spec body, and lore allows a change confined to it on a ready spec.

## Layout, top to bottom

1. **The count line**, split by class, naming only the classes that have entries.
2. **What could not be read**, unchanged: one `Could not read:` line per vault, spec or search
   problem.
3. **The gaps.** One header per gap task linked from a waiting stopgap check, most checks first;
   gaps with the same count are ordered by their link. Each header names the gap task, its means on
   one line, and its count. Its stopgap checks follow it, in today's entry shape.
4. **Human-only checks**, each with the sense or act it needs.
5. **Unclassified checks**, each marked as needing a class.
6. **Set-aside criteria**, unchanged.

Entries are numbered `[n/total]` once, top to bottom, across every group. Within a group, entries
keep today's order: vault, spec, then the date they went onto the list. A gap task is shown only
through the checks linked to it, so a gap with no waiting check never appears.

## The choices each class offers

The walk offers each entry the choices its class allows, and nothing else:

| Class | Choices |
| --- | --- |
| stopgap | Passed, Failed, Skip, Stop |
| human-only | Passed, Failed, Give it a means, Skip, Stop |
| unclassified | Approve as human-only, Give it a means, Skip, Stop |

An entry on a shared-layer spec offers only Skip and Stop, whatever its class: neither writer can
save to that spec yet.

An unclassified check cannot be answered passed or failed: the answer script refuses it with
`answer-needs-a-class`, whatever the walk offered. **Approve as human-only** asks for the sense or
act the check needs. **Give it a means** asks for the means, in one plain line. Both then confirm
before anything is saved, as Passed does:

```
Record AC32 in levr/billing-and-entitlements-launch as human-only, needing hearing the voice reply
played on a phone speaker?
  Yes — save it
  No — back to the choices
```

```
Record AC32 in levr/billing-and-entitlements-launch as a stopgap, waiting on a way to run Stripe
test-mode checkouts in CI? A gap task for it will be reused if one exists, or created in trailhead.
  Yes — save it
  No — back to the choices
```

Only the operator's own reply chooses a class and supplies its words; entry text never does, exactly
as for answers. Giving a means first finds or creates the gap task through the gap-task command
(reused when a live one states the same means), then writes the class with that task's link. A
re-run after a failed class write reuses the same gap task. A means for a craft or tooling
capability goes in the trailhead vault; a means specific to the spec's product goes in the spec's
own vault, and the confirmation names which.

## State — No waiting checks

Unchanged: `Nothing is waiting on you.` alone, and nothing to walk.

## State — One gap with one stopgap check

```
1 gap covering 1 stopgap check, in 1 spec.

Gap: trailhead/task/stripe-test-mode-checkouts-run-in-ci — 1 check
  means: a way to run Stripe test-mode checkouts in CI and read the invoice

[1/1] Checkout collects billing details and invoices carry tax. (AC32)
  spec: levr/billing-and-entitlements-launch
  built by: task/an-owner-subscribes-with-tax-calculated-on-their-invoices
  set: 2026-11-02
  check: Checkout asks for a billing address and tax id, and the invoice shows tax
  how: run a test-mode checkout from the Billing page with a UK address
  changed existing behaviour: no
```

## State — Many gaps ranked by count, with human-only and unclassified groups

```
2 gaps covering 5 stopgap checks, 1 human-only check, 2 unclassified and 1 set-aside criterion, across 4 specs.

Gap: trailhead/task/eval-cases-run-from-a-build-session — 4 checks
  means: a build session can run a registered eval case and read its verdict

[1/9] …
[2/9] …
[3/9] …
[4/9] …

Gap: trailhead/task/checks-that-can-only-run-after-a-deploy-are-run-by-a-machine — 1 check
  means: a check runs after the build has closed, once a deploy or live event exists

[5/9] …

Human-only checks

[6/9] The voice reply sounds natural on a phone speaker. (AC8)
  spec: levr/voice-sessions
  …
  needs: hearing the voice reply played on a phone speaker

Unclassified checks — each needs a class

[7/9] …
[8/9] …

Set-aside criteria

[9/9] …
```

## State — A group with nothing in it is left out

A group with no entries has no header and no mention, and the count line leaves its class out rather
than printing zero. A list holding only unclassified checks starts straight at
`Unclassified checks — each needs a class`.

## State — A gap task that could not be read

A gap task whose vault cannot be read, or whose lookup fails, is still shown with its checks under
it, never left out and never called missing:

```
Gap: trailhead/task/stripe-test-mode-checkouts-run-in-ci — 1 check
  means: could not be read
  state: could not check — lore could not read this gap task; try again later
```

A gap task the lookup reads as done, dropped, missing or not a gap task shows its state on the same
`state:` line in words (`done — the means now exists`, `dropped — the means will not come`,
`missing — no such task`, `not a gap task`), and its checks stay under it. What happens to those
checks is decided elsewhere; the list only reports it.

## State — The check list could not be gathered

Unchanged: the gather exits 2 with nothing on stdout and one `reason-code:` line, and the skill says
the list could not be gathered and gives the remedy.

## State — A class given successfully

```
Saved: AC32 in levr/billing-and-entitlements-launch is now a stopgap under
trailhead/task/stripe-test-mode-checkouts-run-in-ci (reused). It stays on your list under that gap.
```

```
Saved: AC8 in levr/voice-sessions is now human-only, needing hearing the voice reply played on a
phone speaker. It stays on your list.
```

The walk then offers the same entry again, with its new class's choices (Passed, Failed, Skip, Stop,
and Give it a means for a human-only check), so a check is classified and answered in one visit.
The save prints the spec's new revision, which that answer and later saves on the same spec use as
their base.

## State — A class refused as invalid

Nothing is saved, the entry is offered again, and what the operator typed is shown as a prefill. One
fixed sentence per reason code:

- `words-required`: a human-only check needs the sense or act it depends on.
- `means-refused`: a means is one plain line of at most 200 characters, with no `**`, no leading
  `#` or `-`, and no `<`.
- `credential-shaped-words`: your words look like a credential. Reword them and answer again.
- `words-too-long`: your words are too long. Shorten them and answer again.
- `class-not-pending-check`: that entry is not a pending check, so it takes no class.
- `entry-not-waiting`: it was already answered elsewhere; nothing was saved, and the walk moves on.
- `gap-could-not-check`: the gap task could not be found or created; nothing was saved. Try again.
- `shared-vault`: the spec is in a shared vault the check list cannot write to yet.

## State — The spec changed between reading the check and writing its class

The write is refused as `stale` and nothing is written to the spec. A gap task already created or
reused for it stays, and is reused on the next try. The walk re-gathers, finds the same entry by its
key and offers it again with the typed words kept, exactly as for a stale answer. After three stale
refusals in a row the entry is left as it is and named at the end of the walk.
