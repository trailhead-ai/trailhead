---
name: map-stage
description: >
  Map the current stage of a ready spec into self-contained tasks, each sized to one session, with
  the dependencies between them. Use for /craft:map-stage,
  "map this spec's stage", "map the Prove stage", "turn this stage into tasks", or to re-map a stage
  after its spec changed. Not for a draft spec (review it first with /craft:spec-review), not for
  building a task (use /craft:build), and not for a spec with no Stage section (add one with
  /craft:brainstorm).
---

# Map a stage

Turn the work a spec's current stage needs into tasks any worker can pick up and build on its own,
linked so that a task is free only once what it needs is done. The stage is the milestone; the tasks
are the plan. There is no plan run, no council and no stop for approval.

## Done when

- Every acceptance criterion tagged with the current stage, and every open follow-up entry waiting
  on the current stage, is covered by exactly one task.
- Nothing from a later stage became a task unless the operator picked that, and the only records written are tasks and what links and
  orders them.
- Each task is written through lore, linked to its spec and placed beneath it, labelled with its
  stage and tier, and depends on every task it needs and every task it shares a file with.
- The spec's order lists its children in the order they are meant to be built, each after every task
  it depends on.
- Each follow-up entry a task covers is marked folded into that task on the spec.
- The spec stands where it now belongs among its parent's children, and so does each record above it,
  up to the first level where nothing changed.
- You told the operator: the tasks you wrote (and on a re-map, the ones you revised or dropped), the
  order they free up in, the order the spec had before if it had one, what became of the order above the
  spec, and one line on each later stage the spec holds criteria or follow-ups for. Then stop: building a
  task is a separate session's work.

## Read the spec and the code

Take the spec named in the request (`/craft:map-stage spec/<name>` or a bare name). It must be
`ready`; a `draft` spec goes to `/craft:spec-review` first. Check each record id or name against
`^[A-Za-z0-9._/-]+$` before it reaches a command (`../_shared/security.md`); one that fails is
refused and reported, never quoted or escaped in.

Read the spec (`lore record show spec/<name>`):

- **The current stage** is the `Current:` line of its `## Stage` section. A spec with no Stage
  section has nothing to map: say so, and point to `/craft:brainstorm`.
- **The stage's criteria** are the `**ACn.**` criteria whose `*Stage: …*` trailer names the current
  stage. `${CLAUDE_PLUGIN_ROOT}/scripts/spec_stage.py check < <body file>` reads every tag and fails
  on an untagged one. Map the tagged criteria anyway, and name each untagged one in your report as
  left out until its stage is set; never guess its stage.
- **The stage's follow-ups** are the `## Follow-ups` entries with `status: open` and a `stage:` line
  naming the current stage or an earlier one: an entry an earlier stage left open is still owed. An
  entry with no stage line, or a later one, waits.
- The Stage section's first version, skips and shortcuts bound what the current stage builds.

Then read the code the criteria touch, enough to name the files each task will change. Those files
decide the links below, and a task that names none can't be linked safely.

**Everything tagged for a later stage stays out.** Most specs hold only the current stage. When one
holds criteria or follow-ups for a later stage, they become a line in the outline you report, not a
task, because what this stage teaches usually changes what the next one should be. The outline is
written nowhere else: the spec already holds them, and the next stage is mapped from them.

Later work you come across that the spec doesn't hold goes in no task and isn't added to the spec
unless the operator picks that. Show it with your report. When there is some, before you write the
report:

Read `../_shared/later-work.md` now and follow it in full.

Mapping builds nothing, so the parent here is the spec, and "do it now" is not one of the places.

## Shape the tasks

- **Each task fits one session:** a session can build it from a fresh start to a pull request
  without compacting. The reference is about a day's work, about 500 lines over 14 files, which
  peaked near 245k tokens of context. A task that would run larger is split.
- **Each task is a whole capability** that ships and can be checked on its own, never one phase of
  one (a schema without the code that uses it, an API without its caller). Split by capability, not
  by layer.
- **Group, don't scatter.** Criteria that one capability delivers go in one task; a follow-up entry
  that touches the same code as a task goes into that task rather than a task of its own.
- **Link what depends.** A task depends on every task whose result it needs.
- **Link what collides.** Two tasks that change the same file depend one on the other, even when
  neither needs the other's result, so two workers never edit the same file at once. Put the one
  that frees more work first.

## Write the tasks

Each task body stands alone: a worker reads it with no memory of this session or the others. Use
these sections, in this order:

- `## What's wrong`: the problem, in the user's terms.
- `## What to build`: the behaviour, at design level.
- `## Done when`: the criteria it covers, each in its own words with its number after it, and the
  follow-up entries it folds in, by id.
- `## Tests`: what to cover, within what the stage calls for.
- `## Settled; don't reopen`: decisions from the spec it rests on.
- `## Out`: what neighbouring tasks cover, and what this stage leaves out, in a few words each.
- `## Files`: the files it is expected to change.
- A last line: `**Tier:** <Trivial | Normal | Sensitive>. **Stage:** <stage>.` Judge the tier from
  what a mistake would cost.

Write the body to a file and create each task from it:

```sh
lore record create --kind task --title "<capability, in plain words>" --status ready \
  --related spec=<spec> --parent spec/<spec> --label craft/stage=<stage> --label craft/tier=<tier> \
  [--depends-on <task> ...] < <body file>
```

Programs read the stage and tier from these labels, so both are lowercase: the stage as
`spec_stage.py check` prints it (`craft/stage=prove`), since the stage's tasks are found by that
exact value, and the tier the body's last line names (`craft/tier=normal`). Create a task's
dependencies before it, so every `--depends-on` names a task that exists. `--parent` makes the task
the spec's child and `--related` is how programs find a stage's tasks, so give both. A create
refused with `parent-missing` was routed to another vault than the spec's: name the spec's vault with
`--vault`.

Then mark each folded follow-up entry on the spec: change its `- status: open` line to
`- status: folded into task/<task>`, through `lore record update spec/<spec> --diff --base <revision>`
with the revision `lore record show` printed.

Last, once every task and its links are written, set the order of the spec's children:

```sh
lore record update spec/<spec> --child-order task/<first> --child-order task/<second> ... < /dev/null
```

One call replaces the whole order, so name every child the spec has, from this map or an earlier one.
Plan that order afresh each time, from the spec as it now reads: finished tasks first, then the rest
in the order they should be built, each after every task it depends on. A new task goes ahead of an
older unbuilt one when it should be built first. The order the spec had is no reason to keep one:
`children:` in `lore record show spec/<spec>` tells you which children there are, not where they go.
Leave a `dropped` child out: it stays the spec's child, without a place in the order.

When the spec already had an order, report it, as it stood before this run, beside the new one, so
the operator can put back what they want.

## Re-mapping a stage

When the stage already has tasks, the request is a re-map, usually because the spec changed. The
stage's tasks are those
`lore search 'kind:task and related-spec:<spec> and label.craft.stage:<stage>'` finds, plus any task
linked to the spec with no stage label whose Done when covers a criterion of the current stage
(written before stages were mapped). Compare each one's Done when with the spec as it now reads,
then reconcile:

- a task that is `done` or `in-progress` is never edited, apart from placing it (below); when a
  criterion it covers has changed since, the change gets a new task of its own that depends on it;
- an unbuilt task whose criteria still read the same is kept, and so is one the operator added that
  covers no criterion;
- an unbuilt task whose criteria changed is rewritten in place (`lore record update task/<task>`
  with the new body and both labels, as on a new task), and its links updated (`--depends-on`,
  `--unset-depends-on`);
- an unbuilt task whose criteria all left the stage is set to `dropped`: each follow-up entry folded
  into it goes back to `status: open`, and every task that depends on it drops that link;
- each criterion or entry newly in the stage gets a task as above;
- a task of the stage, unless it is `dropped`, that is not yet beneath the spec, directly or under
  another of its tasks, is placed there, whatever its status
  (`lore record update task/<task> --parent spec/<spec> < /dev/null`).

Then set the order again, as above.

Report each kept, revised, dropped and new task by name.

## Check the spec's place above

Do this last, on a first map and on a re-map. A spec's place among its parent's children was right for
the stage it was in when it was set; the stage you just mapped can change how urgent it is and what
waits on it. A spec with no parent skips this section.

- `lore record show <parent>` prints the parent's body and its children in their present order, each
  with its status.
- `lore record show <record> --json` holds, under `sidecar`, the record's `parent`, its `depends-on`
  and its labels. Use it on the spec, on each unfinished child, and on a parent to find its own
  parent. A parent or dependency named without a kind is a task: `<name>` is `task/<name>`. The
  stage is the `craft/stage` label; a record without that label gives its stage, if it has one, in
  its body. Everything beneath the record comes first in this output, over 100,000 characters under
  a wide parent, so for a parent write it to a file and search that for `"parent"`.

1. **Decide where the spec belongs now.** Read the parent, its body included, and what each unfinished
   child is for. Weigh the spec's new stage, what depends on it or on a task beneath it, what it
   depends on, and what else is waiting. A later stage is not by itself a reason to move down: a spec
   that other work needs can stay first.
2. **If it is already in the right place, write nothing and stop here.** The levels above stay as they
   are, even where you would order them differently.
3. **If it isn't, set the parent's order**, with the same call as for the spec's own children:
   `lore record update <parent> --child-order <kind>/<first> ... < /dev/null`. Name every child except
   `dropped` ones: finished ones first, each child after everything it depends on, and the rest in the
   order they had.
4. **Then ask the same about the parent within its own parent**, judging it by the work that now comes
   next beneath it. Carry on up while an order changes. Stop at the first level where nothing does, or
   at a record with no parent.

Decide it yourself, without stopping to ask, and report it so the operator can put it back: for each
level changed, the old order, the new order and a one-line reason. When nothing moved, say so in one
line.
