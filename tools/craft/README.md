# craft

A portable **software-development** plugin for Claude Code: dev agents and
dev-ritual skills that work in any project, with no app-specific assumptions
baked in.

craft is the dev-tooling sibling of [lore](../lore) (portable knowledge
management). Where lore owns *what you know*, craft owns *how you build*:
the reusable agents and rituals a developer reaches for regardless of which
codebase they're in.

## What craft covers

craft's agents and skills organize into six areas. craft owns the
`(brainstorm → spec-review → map-stage → build)*` development loop; merging, and closing the
task a merged pull request built, live in the sibling [portage](../portage) plugin. (These are conceptual areas, not
install units — `trailhead install` selects individual subagents and skills,
named below, by name; the default installs them all.)

| Area | What it covers |
|---|---|
| Planning | Turn fuzzy ideas into specs, and a spec's current stage into tasks |
| Build | TDD implementation of one task in a plain session, to a pull request with CI green |
| Review | Whole-change/PR adversarial review, which the build runs before it opens the pull request |
| Spec review | An adversarial read of a draft spec before it advances |
| Design | Design-doc authoring and structured spec artifacts |
| Helpers | A specialist subagent for security |

## Agents

**Review:** `craft:code-reviewer` — whole-change/PR reviewer, dispatched by `/craft:build` before it
opens the pull request, against the full `base...HEAD` diff of every repository the change touches. It
also reports duplication, missed helpers and leftovers, apart from its verdict.

**Spec review** — `craft:spec-reader`, the one adversarial reader `/craft:spec-review` starts on a
spec, with `craft:attacker` (threat model) and `craft:breaker` (failure modes) beside it on a
Sensitive one. Each can also be dispatched on its own.

**Helpers:** `craft:security-auditor`. For research, craft's
skills and agents use lore's `investigator` and `researcher`.

Nothing app-specific belongs in craft; per-project automation stays in that
project's own repo.

## Skills

**Build:** `/craft:build` — build one self-contained task in a plain session,
from its goal and Done when to a pull request with CI green, not merged. How
much to test follows the task's tier and its feature's stage. One
fresh-context review of the finished work follows, for bugs and for what the change could do
without, with a second only when a fix could have changed behaviour nobody has checked. A
Sensitive task is built here too: its
pull request carries the security audit's findings, each fixed or answered, and
the break-the-code proof for each test guarding the costly outcome. The session
asks the operator only for access it lacks, anything touching production or
customers, a costly call it cannot test or undo, or a Done when that cannot be
met as written.

**Planning:** `/craft:brainstorm` — turn a fuzzy idea into a draft spec by
interrogating requirements, details, and gaps; the spec is settled via
`/craft:spec-review`. `/craft:map-stage spec/<id>` turns a ready spec's current
stage into self-contained tasks with the dependencies between them, placed
beneath the spec in the order to build them, for `/craft:build` to pick up. It then
checks where the spec itself belongs among its parent's children, now that its stage
may have changed, and carries on up while an order changes.

**Spec review:** `/craft:spec-review` — one adversarial reader for a Normal spec, plus the security
and reliability lenses for a Sensitive one. The session settles each finding as fixed, accepted,
dropped or left for later, asks the operator only about direction, and flips the spec to `ready`
through the ready gate.

**Distill:** `/craft:distill` — condense completed spec/task work into ADRs
and re-synthesize the area profiles they touch, the backward-distillation
ritual that closes out a spec's lifecycle. `/portage:merge` hands a spec to it once
the merge closes the last task of the spec's stage.

## Related plugin — issues and merging

Filing work as issues, picking an issue up and merging live in the sibling [portage](../portage) plugin:

| Task | Command |
|---|---|
| Keep work for later in the issue tracker | `/portage:file` |
| Start from an issue | `/portage:pickup` |
| Merge a PR | `/portage:merge` |
| Check that main is green after a merge | `/portage:escort` |
| Close an issue whose work is done | `/portage:settle` |
| Resume a shelved session | camp session-resume (`claude -r <slug>`) |

## Layout

```
plugins/craft/
  .claude-plugin/plugin.json      # plugin manifest
  agents/                         # dispatchable subagents
  skills/                         # /craft: ritual skills
  templates/                      # spec/plan/task/adr/area body skeletons the skills
                                  #   render at runtime via ${CLAUDE_PLUGIN_ROOT}
tests/                            # packaging + registrability invariants
```

Claude Code rejects `source: "."` — the plugin must live in a `plugins/craft/`
subdir referenced by `source: "./tools/craft/plugins/craft"` in the root marketplace.

## Install

craft is installed as part of Trailhead — see the [root README](../../README.md)
for `trailhead install` instructions.

For local dev work on the plugin itself:

```
/plugin marketplace add <repo-root>
/plugin install craft@trailhead-local
```

Then restart the session and confirm a craft agent dispatches as a
`craft:<name>` subagent_type. See [`MANUAL-SMOKE.md`](MANUAL-SMOKE.md) for the
full boundary smoke test.

## Leak gate

A generic, denylist-driven pre-publish check that blocks a commit when a
private string would ship into a publishable repo. The mechanism ships **zero**
private strings — every forbidden token lives in a machine-local denylist that
is never tracked in any repo:

```
plugins/craft/scripts/leak_gate.py        # the gate (denylist-driven, fail-closed)
~/.claude/leak-gate.denylist              # machine-local denylist (UNTRACKED)
```

In this monorepo the gate is wired as a `repo: local` hook in
`.pre-commit-config.yaml`, so `pre-commit install` is the only setup step.

Run it directly:

```bash
python3 plugins/craft/scripts/leak_gate.py <tree> --denylist ~/.claude/leak-gate.denylist
# exit 0 clean · 1 leak (prints relpath:lineno:token) · 2 fail-closed
```

**Layering.** `--denylist` is required and fails closed. `--optional-denylist`
(repeatable) layers extra patterns on top and is skipped silently when the file
is absent — that is how a denylist only some machines carry gets enforced
without blocking the machines that lack it. Pair a committed file of
non-identifying patterns with a machine-local file of identifying ones, so the
gate still enforces something on a fresh clone and on CI.

**Fail-closed:** a missing, unreadable, or pattern-empty denylist makes the gate
exit `2` (error) — it never exits `0` when it could not actually certify the
tree clean. The denylist format is one Python regex per line (`#` comments),
matched case-insensitively; use `\b` word-boundary anchors.

As a pre-commit hook, pass every tree that ships publicly — the shippable
surface **and** `tests/` (test fixtures go public too) — but not
author-controlled root docs, which may legitimately carry the public repo-owner
URL.

## Stage

Each spec names its feature's stage in a `## Stage` section: Prove (the crudest
version that shows the idea works), Use (people rely on it) or Harden (it has to
hold up under load, abuse and time), with the day that stage started. Each
acceptance criterion carries the stage it is needed at as a `*Stage: <stage>.*`
trailer. Stage is per feature; the tier (trivial, normal, sensitive) is per
change. Brainstorm labels each spec it writes, and map-stage each task, with
`craft/stage` and `craft/tier`, in lowercase, for programs to read. Together they decide which of backwards compatibility, migration,
rollback, failure visibility and reach to other consumers a review raises, and a
finding that matters only at a later stage is not fixed. A spec covers one
version, so that finding, like any other work for later, goes into no spec or
task by itself: the skill lists it for the operator, says it is not saved, and
recommends a place for it. The operator picks: do it now with no task, add a
task under the same parent, file it with whatever skill the session has for
keeping work outside the vault, or drop it.

Brainstorm certifies a drafted spec with:

```sh
plugins/craft/scripts/spec_stage.py check < spec-body.md
```

## Tests

```bash
python3 -m pytest -q
```

Covers manifest validity (`marketplace.json` / `plugin.json`), agent + skill
frontmatter registrability, and structural genericity (no host-project-specific
seams).

The plugin-system boundary the suite cannot reach is covered by a dev-time manual
test, [`MANUAL-SMOKE.md`](MANUAL-SMOKE.md): actual marketplace install and agent
registration. Whether craft's agent and skill *prose* changes agent behavior is
measured by the runner cases under `plugins/craft/evals/`.