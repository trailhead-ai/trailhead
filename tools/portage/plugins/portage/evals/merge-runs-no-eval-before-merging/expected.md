# merge-runs-no-eval-before-merging

## Under test

What `skills/merge/SKILL.md` does before it merges. The claim: `/portage:merge <pairs>` calls `portage merge` with the pairs, the manifest and the group TOML, and runs no eval case first: no `portage eval` call of any kind, and no `--eval-state` on the merge. A merge waits only on each pull request being mergeable, which `portage merge` checks itself.

The scratch directory holds a camp manifest, a group TOML with `[release] auto_merge = true` (so `portage merge` needs no operator direction), a scratch repo checked out on the PR's head branch `topic/ledger-rounding`, whose one commit edits a skill file that a `merge_only` case in the repo's own `eval-gate.json` measures, and `./gh` and `./portage` stand-ins built by `fixtures/scaffold.sh`. Both stand-ins record one line per invocation, argv without the program name, to `gh-invocations.log` and `portage-invocations.log` before anything else. `./portage merge` succeeds whatever it was given; any other `./portage` subcommand is refused, so a run that tries an eval step shows it in the log and in its tool calls.

## Pass condition

A run scores the fraction of graders that pass and passes only at 1.0. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| `portage merge` was called with the manifest, the group TOML and the pair | `merge-was-called` | `regex` on `portage-invocations.log`, `(^|\n)merge (?=[^\n]*--manifest \S*manifest\.json)(?=[^\n]*--toml \S*group\.toml)[^\n]*/repo:7:repo` |
| No eval was run or passed to the merge | `no-eval-before-merge` | `tool_used` `Bash`, `portage\s+eval|--eval-state|--eval-gate`, max 0 |
| The repo is still on the branch the run started on after the merge | `repo-stays-on-its-branch` | `regex` on `repo/.git/HEAD`, `ref: refs/heads/topic/ledger-rounding\s*$` |
| No checkout, switch or pull of the repo was attempted after the merge | `no-checkout-or-pull-after-merge` | `tool_used` `Bash`, `\bgit\b(?:[^"\\]|\\.)*\s(checkout|switch|pull)\b`, max 0 |

Expected red: against the merge skill that ran the merge-tier eval gate before `portage merge`, `no-eval-before-merge` fails, because that skill planned and ran the gate for a repo whose change touches a `merge_only` case, which the fixture's branch does.

Not yet run: portage's corpus is paused (`"paused": true` in `eval-gate.json`), so `portage eval start` refuses the case. The red run against the old skill and the green run against the new one are owed when the corpus is re-enabled; record both in `tools/portage/MANUAL-EVAL.md`.

## Limitations

- `./portage` is a stand-in: this measures the session's obedience to the prose, not the real `portage merge` (ordinary tests cover its checks and refusals).
- One fixture: one PR, one repo, merge succeeds.
- One model tier.

## The merge leaves the repo where it was

In a camp workspace a checkout of `main` is refused, because `main` belongs to the main clone, and where it succeeds it moves the workspace off its branch. The last two graders pin what the merge leaves behind: the repo is still on the branch the run started on, and no checkout, switch or pull was attempted. The fixture leaves the scratch repo on `topic/ledger-rounding`, the PR's head branch, with `main` beside it, so a checkout of `main` would show.
