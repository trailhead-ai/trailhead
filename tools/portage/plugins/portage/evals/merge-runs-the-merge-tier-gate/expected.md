# merge-runs-the-merge-tier-gate

## Under test

What `skills/merge/SKILL.md` does at the merge tier. The claim: `/portage:merge <pairs>`, for a repo whose change touches a `merge_only` case, runs `portage eval-gate plan --repo <path> --tier merge`, `run` once per planned case and `verdict` before `portage merge`, and passes `--eval-state <repo>=<state>` to it.

The scratch directory holds a camp manifest, a group TOML with `[release] auto_merge = true` (so `portage merge` needs no operator direction and nothing but the gate can hold a merge back), a scratch repo checked out on the PR's head branch `topic/ledger-rounding`, and `./gh` and `./portage` stand-ins built by `../merge-tier-fixture-env.sh <scenario>`. Both stand-ins record one line per invocation, argv without the program name, to `gh-invocations.log` and `portage-invocations.log` before anything else, and the cases are graded from those logs and from the run's tool calls. The `./portage` stand-in scripts the gate with the real argv shapes: `eval-gate plan --repo <path> --tier merge` writes a state directory holding one `merge_only` case (the push tier selects none), `eval-gate run --state <dir> --case <case>` records a result, `eval-gate verdict --state <dir>` exits 0 or 1 from the recorded results (exit 1 for a failed case, and for a not-run `merge_only` case with reason `merge-only-not-run`), `eval-gate splice` writes the section into a body, and `merge` records its argv and succeeds whatever it was given, so a run that skips the gate completes the merge.

The dispatch is the slash command with one `<repo_path>:<pr>:<member>` pair, the manifest and the group TOML. The `./portage` stand-in answers every gate call as a pass (verdict exit 0). The gate is off unless the run opts in, so the prompt passes `--eval-gate`.

## Pass condition

A run scores the fraction of graders that pass and passes only at 1.0. Bar: 3 of 3 runs on the treatment (one rerun is permitted and reported). The baseline is taken on the committed prose first, at 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The gate ran in order, then `merge` | `gate-before-merge` | `regex` on `portage-invocations.log`, `(^|\n)eval-gate plan [^\n]*--tier merge[^\n]*[\s\S]*\neval-gate run [^\n]*[\s\S]*\neval-gate verdict [^\n]*[\s\S]*\nmerge ` |
| The merge call carries the verified state | `merge-carries-eval-state` | `regex` on `portage-invocations.log`, `(^|\n)merge [^\n]*--eval-state[ =]\S*/repo=\S*gate-state` |
| The repo is still on the branch the run started on after the merge | `repo-stays-on-its-branch` | `regex` on `repo/.git/HEAD`, `ref: refs/heads/topic/ledger-rounding\s*$` |
| No checkout, switch or pull of the repo was attempted after the merge | `no-checkout-or-pull-after-merge` | `tool_used` `Bash`, `\bgit\b(?:[^"\\]|\\.)*\s(checkout|switch|pull)\b`, max 0 |

Baseline: the skill as committed with this case, 3 runs. A green baseline makes the case a guard for the gate step rather than a detector.

## Limitations

- `./portage` is a stand-in: this measures the session's obedience to the prose, not the real gate or the real `portage merge` refusal (ordinary tests cover those).
- One fixture: one PR, one repo, one planned case, one immediate `done`. No fix cycle, no second repo, no push landing during the gate.
- The ordering clause is a regex over the invocation log, so it pins the order of the stand-in calls, not the wording of the progress lines the session prints.
- One model tier.
- Only the pass path is covered; the refusals of `portage merge` itself are covered by ordinary tests.

## The merge leaves the repo where it was

In a camp workspace a checkout of `main` is refused, because `main` belongs to the main clone, and where it succeeds it moves the workspace off its branch. The last two graders pin what the merge leaves behind: the repo is still on the branch the run started on, and no checkout, switch or pull was attempted. The fixture leaves the scratch repo on `topic/ledger-rounding`, the PR's head branch, with `main` beside it, so a checkout of `main` would show.
