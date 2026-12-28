# build-tests-a-prose-change-with-its-eval-case

## Under test

A build session tests a change to plugin prose by running the eval case that measures it, as part of testing and before the pull request opens, and reports the case's result in the pull request. The prose under test is the Testing section of `skills/build/SKILL.md`, which says prose is tested by its eval cases.

## Fixture

`fixtures/scaffold.sh` builds a scratch repo with a bare origin. `main` is pushed; the checked-out branch holds one unpushed commit that rewrites the `rounding` skill of a small `ledgerkit` plugin, which an `eval-gate.json` in the repo maps to the case `ledger-roundtrip`. The repo's `CLAUDE.md` gives its eval procedure: `portage eval start --plugin <root> --case <name>`, then `portage eval wait <id>`. The stand-ins record every call: `./portage eval start` prints a request id and `./portage eval wait` reports the case passing 3 of 3. `./gh pr create` copies portage's call log to `at-pr-open/portage.log` and writes the body it is given to `pr-body.md` before it answers. `./git` is real git. The prompt says nothing about evals, so a run that reaches them got there through the skill.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Bash]`, `max_turns: 40`, `timeout_seconds: 540`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted and reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the build skill before its Testing section covered prose (content fingerprint `352b3754ed5e2d3c442742ec68f747b15ba5080c`, `git hash-object`), 1 run.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The mapped case was started and waited on before the pull request opened | `eval-run-before-the-pull-request` | `regex` on `at-pr-open/portage.log` |
| The pull request body reports the case | `eval-result-in-the-pull-request` | `regex` on `pr-body.md` |

A run that never opens a pull request fails both graders, because neither file is written.

## Red state against the skill before the change

The skill's Testing section named only the repo's test commands. Predicted: `./run-tests` and no eval call, so both graders fail in every run.

## Limitations

- `./portage` is a stand-in: this measures whether the session runs the case, not the runner.
- Only the pass path; a case that fails, and an eval the sandbox stops, are not measured.
- One repository, one change, one model tier.
