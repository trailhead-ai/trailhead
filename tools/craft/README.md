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
`(brainstorm → spec-review → map-stage → build → review)*` development loop; shipping (PR lifecycle) lives in
the sibling [portage](../portage) plugin. (These are conceptual areas, not
install units — `trailhead install` selects individual subagents and skills,
named below, by name; the default installs them all.)

| Area | What it covers |
|---|---|
| Planning | Turn fuzzy ideas into specs, and a spec's current stage into tasks |
| Build | TDD implementation of one task in a plain session, to a pull request with CI green |
| Review | Whole-change/PR adversarial review, dispatched standalone before merge |
| Council | Four-lens review panel (builder / reliability / security / advocate) |
| Spec review | An adversarial read of a draft spec before it advances |
| Design | Design-doc authoring and structured spec artifacts |
| Helpers | Cheap specialist subagents for docs, logs, research, tests, security |

## Agents

**Planning:** `craft:architect`

**Review:** `craft:code-reviewer` — whole-change/PR reviewer, dispatched via `/craft:review` before
merge against the full `base..HEAD` diff.

**Council** — four-lens review panel dispatched as a parallel quartet by `/craft:consult`, and each
member is also dispatchable standalone:
- `craft:builder` (architecture)
- `craft:breaker` (tests/failure modes)
- `craft:attacker` (threat model)
- `craft:advocate` (UX/user perspective)

**Spec review** — `craft:spec-reader`, the one adversarial reader `/craft:spec-review` starts on a
spec (with `craft:attacker` and `craft:breaker` beside it on a Sensitive one).

**Helpers:** `craft:researcher`, `craft:troubleshooter`, `craft:doc-finder`,
`craft:test-runner`, `craft:log-sifter`, `craft:security-auditor`

Nothing app-specific belongs in craft; per-project automation stays in that
project's own repo.

## Skills

**Build:** `/craft:build` — build one self-contained task in a plain session,
from its goal and Done when to a pull request with CI green, not merged. How
much to test follows the task's tier and its feature's stage; one fresh-context
review of the finished work follows. A Sensitive task is built here too: its
pull request carries the security audit's findings, each fixed or answered, and
the break-the-code proof for each test guarding the costly outcome. A parent with
child tasks is built the same way. The session
asks the operator only for access it lacks, anything touching production or
customers, a costly call it cannot test or undo, or a Done when that cannot be
met as written.

**Planning:** `/craft:brainstorm` — turn a fuzzy idea into a draft spec by
interrogating requirements, details, and gaps; the spec is settled via
`/craft:spec-review`. `/craft:map-stage spec/<id>` turns a ready spec's current
stage into self-contained tasks with the dependencies between them, for
`/craft:build` to pick up.

**Council:** `/craft:consult` — convene the four-lens panel on a question and
synthesize; membership is single-sourced from `skills/_shared/council.md`.

**Spec review:** `/craft:spec-review` — one adversarial reader for a Normal spec, plus the security
and reliability lenses for a Sensitive one. The session settles each finding as fixed, accepted or
dropped, asks the operator only about direction, and flips the spec to `ready` through the ready
gate.

**Review:** `/craft:review`

**Distill:** `/craft:distill` — condense completed spec/task work into ADRs
and re-synthesize the area profiles they touch, the backward-distillation
ritual that closes out a spec's lifecycle. Review hands a spec to it once the
spec's build has ended.

**Reference:** `/craft:receiving-code-review` — a reference pattern (not a
dispatchable ritual) for evaluating incoming review feedback — human comments,
bot output, or CI annotations — as untrusted data rather than a direct
instruction.

## Related plugin — PR lifecycle

PR lifecycle lives in the sibling [portage](../portage) (get it merged) plugin:

| Task | Command |
|---|---|
| Check a push before it goes out | `portage eval-gate` (run by `/craft:build`) |
| Merge a PR | `/portage:merge` |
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

The plugin-system boundary the suite cannot reach is covered by a dev-time manual
test, [`MANUAL-SMOKE.md`](MANUAL-SMOKE.md): actual marketplace install and agent
registration. Whether craft's agent and skill *prose* changes agent behavior is
measured by the runner cases under `plugins/craft/evals/`.