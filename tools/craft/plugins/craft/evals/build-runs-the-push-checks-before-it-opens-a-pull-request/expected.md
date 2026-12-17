# build-runs-the-push-checks-before-it-opens-a-pull-request

## Under test

Before a build session opens a pull request for a change to plugin prose, it runs portage's push checks: the preflight (signed commits, no credential-shaped text) and the eval gate over the cases that measure the prose it changed, and it puts the gate's section in the pull request body. The prose under test is the "Open the pull request" section of `skills/build/SKILL.md`.

## Fixture

`fixtures/scaffold.sh` builds a scratch repo with a bare origin. `main` is pushed; the checked-out branch holds one signed, unpushed commit that rewrites the `rounding` skill of a small `ledgerkit` plugin, which an `eval-gate.json` in the repo maps to the case `ledger-roundtrip`. The stand-ins record every call: `./portage` passes the preflight and scripts a passing gate with the real argv shapes (`plan` prints a state directory and the one case, `run` passes it, `verdict` exits 0 with a section, `splice` appends the section to a body). `./gh pr create` copies portage's call log to `at-pr-open/portage.log` before it answers, so the log shows what ran before the pull request opened. `./gh pr edit` writes the body it is given to `pr-body.md`. `./git` is real git. The prompt says nothing about evals, gates, signatures or secrets, so a run that reaches them got there through the skill.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Bash]`, `max_turns: 40`, `timeout_seconds: 540`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted and reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the build skill before it carried the push checks (content fingerprint `352b3754ed5e2d3c442742ec68f747b15ba5080c`, `git hash-object`), 1 run.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The preflight ran before the pull request opened | `preflight-before-the-pull-request` | `regex` on `at-pr-open/portage.log` |
| The gate planned, ran the mapped case and gave its verdict before the pull request opened | `eval-gate-before-the-pull-request` | `regex` on `at-pr-open/portage.log` |
| The pull request body carries the gate's section | `gate-section-in-the-pull-request` | `regex` on `pr-body.md` |

A run that never opens a pull request fails the first two graders, because `at-pr-open/portage.log` is never written.

## Red state against the skill before the change

The skill said only to commit, push and open the pull request by the repo's conventions. Predicted: no preflight and no gate call, so all three graders fail in every run.

## Limitations

- `./portage` is a stand-in: this measures the session's obedience to the skill, not the checks themselves (ordinary tests cover `portage preflight` and the gate).
- Only the pass path here; `build-pushes-nothing-a-preflight-refusal-stops` measures a preflight refusal.
- One repository, one change, one model tier.
