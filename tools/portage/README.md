# portage

Get the PR **merged**. portage holds the checks a session runs before it pushes, and the merge of a camp
group's pull requests in dependency order.

## What portage covers

- **Before a push:** `portage preflight` refuses a push whose commits are unsigned or carry credential-shaped
  text, and `portage eval-gate` runs the eval cases that measure the prose a branch changed. Craft's build
  skill runs both before it opens a pull request.
- **Merge:** `/portage:merge` runs the merge-tier gate and merges the group's open pull requests in
  dependency order, leaving each repo on its branch.

(`trailhead install` selects the individual subagents/skills below by name; the default installs them all.)

## Commands

| Command | What it does |
|---|---|
| `/portage:merge` | Merge the open PRs in dependency order, leaving each repo on its branch |
| `portage preflight --repo <path>` | Refuse a push with an unsigned commit or credential-shaped text |
| `portage eval-gate plan\|run\|verdict\|splice` | Run the eval cases a branch's prose changes select |

## Agents

- `portage:summarizer` — compact PR brief (diff + review comments) without loading
  the full thread into context.

## Configuration

Per-group behavior is read from the `[release]` block of the group TOML:

- `merge_order` — the dependency order for a multi-PR merge (required for >1 PR).
- `merge_method` — `merge` / `squash` / `rebase` / `automatic` (default: `automatic`;
  `portage merge` prints its resolved-strategy notice on stderr whenever it's unset
  or explicitly `automatic` — see "Automatic merge-strategy selection" in
  `plugins/portage/docs/pr-merge-rituals.md` for the fallback rule automatic
  selection follows).

## Eval gate

Before a build session pushes, `portage eval-gate` runs the eval cases that measure the prose the branch
changed (the mapping is each corpus's `evals/eval-gate.json`). A case that scores below its bar stops
every push and is named in the report; a gate that cannot run lets the push through, and the PR body
carries a `## Eval gate` section giving the reason. The runner is started without the caller's API keys and tokens; see the docs below for what that does and does not guarantee about billing.

Trust model: the gate runs the branch's own eval cases with the runner's `--scaffold` and `--trust-plugin`
flags, so scaffold scripts (and repo scripts they call) run as the operator with their real home directory.
It detects regressions on your own branches and does not defend against a hostile one, so only push
branches you would run yourself. A branch can make the gate not run, and the PR shows that rather than
preventing it. A corpus new on the branch is not run until its grants are reviewed.

A sandbox-write canary runs first. If the runner's sandbox cannot write, the cases are skipped with
`runner-sandbox-unwritable` rather than scored as failures. `PORTAGE_EVAL_RUNNER` (an absolute path to
an executable) pins the runner binary the gate uses on this machine, for the canary and the cases.
Cases mapped `merge_only` run at the merge tier instead: `portage merge --eval-state <repo>=<state_dir>`
(repeatable) refuses a change that touches one, or that touches a split-procedure case, unless the state is a current, passing
`portage eval-gate plan --tier merge` state for the PR's current head, and pins the merge to that head
(`gh pr merge --match-head-commit`). `--operator-directed` does not waive it.

See `plugins/portage/docs/eval-gate.md`.

## Relationship to the rest of trailhead

portage ships inside the trailhead install layout. It sits alongside its
sibling plugins — [lore](../lore) (knowledge management), [craft](../craft)
(plan / execute / review), and [camp](../camp) (group worktrees) — and its push checks run from craft's build skill.
