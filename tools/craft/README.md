# craft

A portable **software-development** plugin for Claude Code: dev agents and
dev-ritual skills that work in any project, with no app-specific assumptions
baked in.

craft is the dev-tooling sibling of [lore](../lore) (portable knowledge
management). Where lore owns *what you know*, craft owns *how you build*:
the reusable agents and rituals a developer reaches for regardless of which
codebase they're in.

## What craft covers

craft's agents and skills organize into seven areas. craft owns the
`(slice → plan → execute → review)*` development loop; shipping (PR lifecycle) lives in
the sibling [portage](../portage) plugin. (These are conceptual areas, not
install units — `trailhead install` selects individual subagents and skills,
named below, by name; the default installs them all.)

| Area | What it covers |
|---|---|
| Planning | Turn fuzzy ideas into specs and implementation plans |
| Execute | TDD subagent-driven implementation, task by task, gated per-task by a conformance check; once every task lands, a whole-change simplify → test-value (one shared full gate after both) → correctness and conditional security (dispatched together, one fix batch, one full gate) pipeline runs before close |
| Review | Whole-change/PR adversarial review, dispatched standalone before merge or as execute's correctness phase |
| Council | Four-lens review panel (builder / reliability / security / advocate) |
| Spec gauntlet | A spec review run: eight reviewers (facts, premise, the council quartet, consistency, divergence), a judge, an answer reader and a fine drafter, stopping at design changes in plain words |
| Design | Design-doc authoring and structured spec artifacts |
| Helpers | Cheap specialist subagents for docs, logs, research, tests, security |

## Agents

**Planning:** `craft:planner`, `craft:architect`

**Execute:** `craft:assumption-prover` (resolves unknowns via throwaway TDD
tests), `craft:executor` (TDD implementer), `craft:drift-gate` (per-task
conformance gate — plan delivered, executor's status claim holds, next task
unblocked; quality and style are explicitly out of scope), `craft:simplifier`
(whole-change simplify-mutation phase in execute's After All Tasks pipeline —
removes cross-task duplication and dead scaffolding, re-greens with the scoped suite, write-scope mechanically
enforced by `footprint_guard.py`)

**Review:** `craft:code-reviewer` — whole-change/PR reviewer. Dispatched
standalone via `/craft:review` before merge, and again as execute's
After-All-Tasks correctness phase against the full `base..HEAD` diff. Not a
per-task reviewer; per-task conformance is `drift-gate`'s job.

**One-off:** `craft:oneoff-worker` answers an operator's request made while a run waits (the run
engine's `oneoff` command). It holds Read, Grep and Glob and nothing else, always runs as an ordinary
subagent (never a fork), and answers in its final message; it writes no file and has no report. The worker guard
confines it by its role name: it reads only its working tree, its run's directory and its own agent file, and every
file-tool write by it is denied (`oneoff-write`). It has no Bash tool, and `oneoff --role` refuses any role whose
tools line grants more than Read, Grep and Glob, so it cannot run a shell command the guard does not judge. A one-off does not inherit the session's conversation: its brief is all it knows.
`oneoff --role` refuses every role other than `oneoff-worker`.

**Council** — four-lens review panel dispatched as a parallel quartet by a
the plan run's council step (four lens workers: `council-builder`, `council-breaker`, `council-attacker` and `council-advocate`), and each member is also dispatchable
standalone:
- `craft:builder` (architecture)
- `craft:breaker` (tests/failure modes)
- `craft:attacker` (threat model)
- `craft:advocate` (UX/user perspective)

**Spec gauntlet** — the workers `/craft:gauntlet` starts on the run engine, alongside the council quartet:
- `craft:spec-reviewer` (follows one lens for a reviewer step: facts, premise, consistency or divergence)
- `craft:spec-judge` (weighs the reviews into design changes for the operator)
- `craft:spec-answer-reader` (reads the operator's plain-words answer against the design changes)
- `craft:spec-fine-drafter` (drafts the wording edits and criterion class proposals once the direction is settled)

The reviewers read these as lens definitions, and each also runs standalone:
- `craft:premise-attacker` (attacks the spec's framing and load-bearing assumptions)
- `craft:consistency-auditor` (audits the spec against itself)
- `craft:divergence-prober` (constructs two conformant implementations and reports where they diverge)

**Spec review** — `craft:spec-reader`, the one adversarial reader `/craft:spec-review` starts on a
spec (with `craft:attacker` and `craft:breaker` beside it on a Sensitive one).

**Helpers:** `craft:researcher`, `craft:troubleshooter`, `craft:doc-finder`,
`craft:test-runner`, `craft:log-sifter`, `craft:security-auditor`

Nothing app-specific belongs in craft; per-project automation stays in that
project's own repo.

## Skills

Base skills (always available): `/craft:polish`

**Build:** `/craft:build` — build one self-contained task in a plain session,
from its goal and Done when to a pull request with CI green, not merged. How
much to test follows the task's tier and its feature's stage; one fresh-context
review of the finished work follows. A Sensitive task is built here too: its
pull request carries the security audit's findings, each fixed or answered, and
the break-the-code proof for each test guarding the costly outcome. The session
asks the operator only for access it lacks, anything touching production or
customers, a costly call it cannot test or undo, or a Done when that cannot be
met as written.

**Planning:** `/craft:plan`, `/craft:brainstorm` — turn a fuzzy idea into a
draft spec by interrogating requirements, details, and gaps; the spec is
settled via `/craft:gauntlet` before `/craft:slice` starts the build loop.
`/craft:plan task/<parent>` plans a slice parent on the run engine: a designer
writes the plan, a four-lens council reviews it, and the operator approves,
answers, overrides or changes it at one stop, then execution starts in the
same session. It refuses `--unattended` and `--resume` in this release.

**Council:** `/craft:consult` — convene the four-lens panel on a question and
synthesize. The standalone form of the plan run's council step;
membership is single-sourced from `skills/_shared/council.md`.

**Spec gauntlet:** `/craft:gauntlet` — the adversarial review a draft spec
goes through before it advances, run on the run engine: fact verification,
premise attack, the four council lenses, an internal-consistency audit and a
plan-divergence probe, then a judge's design changes that the operator settles
by number in plain words, a design-level summary, and the flip to `ready`; hands
off to `/craft:slice`. A session that ended mid-review is taken up with
`/craft:resume`. A spec that already carries a finding-level `## Gauntlet`
section from an earlier review needs no backfill: the section is kept as it is.

**Spec review:** `/craft:spec-review` — the same review in the session, with no run engine: one
adversarial reader for a Normal spec, plus the security and reliability lenses for a Sensitive one.
The session settles each finding as fixed, accepted or dropped, asks the operator only about
direction, and flips the spec to `ready` through the ready gate.

**Slice:** `/craft:slice` — choose the next vertical slice from a `ready` spec:
read the spec fresh, derive the remaining candidates against its `## Slices`
ledger, choose one surface's whole capability above the value floor, state the value claim to
the operator, then write the chosen slice as an `in-progress` parent task
linked to the spec, for `/craft:plan` to decompose.

**Execute:** `/craft:execute`

**Drive:** `/craft:drive` — the loop's single entry point against a `ready` spec:
read it inline into `/craft:slice`'s procedure rather than invoking it, report
its three outcomes (a chosen slice, spec complete, or an early stop), and
refuse a slice spanning more than one camp-group repo rather than guessing
which one it belongs to. Planning the chosen slice is the operator's next
command, run attended (`/craft:plan task/<parent>`, which goes on into
`/craft:execute` once the plan is approved); unattended planning is not
supported in this release, so the driver stops after the slice and builds
only a parent whose plan phase is already recorded. It then hands the branch to portage, closes the slice, and stops
at the slice boundary — escalating anything it does not own rather than
resolving it.

**Refine:** `/craft:refine` — promote a standalone (childless, parentless) task
from `open` to `ready`: draft its Delivers / Test contract / Files payload from
the code and the vault, cite every derived answer, and escalate only an
irreducible operator decision. A thin wrapper over
`skills/_shared/refine.md`, the same procedure `/craft:execute` runs inline when
it is handed a standalone `open` task.

**Resume:** `/craft:resume [<run id>]` — take up an open plan or slice run in a fresh session
from where its session stopped. It runs the engine's `resume` command and shows its lines; with
several open runs it names each as `/craft:resume <run id>` and stops. When the run has half-done
attempts to settle it asks whether the earlier session has ended, and records them with
`resume --confirm` only after a yes. It then carries on by the ritual's own loop.

**Tidy follow-ups:** `/craft:tidy-followups` — present a finished spec's recorded
follow-ups as a reasoned shortlist: about five to eight worth doing now, each with
a one-line reason why waiting makes it costlier, the rest by title, and blocked
ones by title only. The set comes from `scripts/followup_gather.py`, which
refuses a spec whose slice loop has not ended and fails rather than present a
partial set. The operator then adjusts and confirms the chosen set, and can drop
follow-ups under one reason or merge overlapping ones into a survivor that carries
their intent; the drops and merges are previewed, confirmed and written by
`scripts/followup_dispose.py` before refinement (`dispose --preview` prints a
confirmation code, and the write takes it back as `dispose --confirm <code>`), and a
write that fails is reported by name rather than shown as done. The ritual
refines each chosen follow-up one at a time (a refinement that stops on a question only the operator can
answer is put to the operator in the same run, `question` then `answer --confirm <code>`, and that
follow-up is refined again with the answer; one that still cannot be made ready is left out and
named), shows each eligible one's scope for
confirmation, and nests the confirmed ones under one new parent through
`scripts/followup_parent.py` (`check --reasons`, then `assemble --confirm <code>` with
the code `check` printed), ending with the commands to build and distill. A follow-up that is really one of the spec's own unmet
acceptance criteria is reported as such, held out of the parent, and ends the run
without a distill command. When a follow-up parent already exists it acts on it instead:
an `open` parent is resumed (`state`, `check --parent`, then `resume --confirm <code>`
with the code `check --parent` printed nests the follow-ups it lists and makes it
buildable), a `ready`, `in-progress` or `blocked` parent is refused with its build
command, and a drop (`state --reason-file`, then `drop --confirm <code>` with the
`drop-confirm` it printed, from any of these) un-nests the parent's unfinished children
before closing it, so a later run gathers them again.

**Review:** `/craft:review`

**Distill:** `/craft:distill` — condense completed spec/task work into ADRs
and re-synthesize the area profiles they touch, the backward-distillation
ritual that closes out a spec's lifecycle. It follows `/craft:tidy-followups`,
which gathers the spec's worthwhile follow-ups first.

**Reference:** `/craft:receiving-code-review` — a reference pattern (not a
dispatchable ritual) for evaluating incoming review feedback — human comments,
bot output, or CI annotations — as untrusted data rather than a direct
instruction.

## Related plugin — PR lifecycle

PR lifecycle lives in the sibling [portage](../portage) (get it merged) plugin:

| Task | Command |
|---|---|
| Open a PR | `/portage:pull_request create` |
| Update a PR | `/portage:pull_request update` |
| Merge a PR | `/portage:pull_request merge` |
| Watch CI to green | `/portage:pull_request monitor` |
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
plugins/craft/scripts/install-hooks.sh    # chain-safe pre-commit installer
~/.claude/leak-gate.denylist              # machine-local denylist (UNTRACKED)
```

In this monorepo the gate is wired as a `repo: local` hook in
`.pre-commit-config.yaml`, so `pre-commit install` is the only setup step and
`install-hooks.sh` is not used here. The installer remains the path for an
adopter repo that does not use the pre-commit framework.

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

Install as a pre-commit hook. Pass every tree that ships publicly — the
shippable surface **and** `tests/` (test fixtures go public too) — but not
author-controlled root docs, which may legitimately carry the public repo-owner
URL:

```bash
plugins/craft/scripts/install-hooks.sh <repo> plugins/<name> tests
```

The installer is idempotent and chain-safe — an existing pre-commit hook is
preserved and run first. `.git/hooks/` is never committed, so the absolute paths
baked into the generated hook stay machine-local.

## Stage

Each spec names its feature's stage in a `## Stage` section: Prove (the crudest
version that shows the idea works), Use (people rely on it) or Harden (it has to
hold up under load, abuse and time), with the day that stage started. Each
acceptance criterion carries the stage it is needed at as a `*Stage: <stage>.*`
trailer. Stage is per feature; the tier (trivial, normal, sensitive) is per
change. Together they decide which of backwards compatibility, migration,
rollback, failure visibility and reach to other consumers a review raises, and a
finding that matters only at a later stage is recorded rather than fixed or
asked. Brainstorm certifies a drafted spec with:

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

Two boundaries the suite cannot reach are covered by dev-time manual tests
instead:

- [`MANUAL-SMOKE.md`](MANUAL-SMOKE.md) — the plugin-system boundary: actual
  marketplace install and agent registration.
- [`MANUAL-EVAL.md`](MANUAL-EVAL.md) — the behavioral boundary: whether craft's
  agent and skill *prose* actually changes agent behavior. A contract test can
  assert what a document says; only a run shows what it causes.