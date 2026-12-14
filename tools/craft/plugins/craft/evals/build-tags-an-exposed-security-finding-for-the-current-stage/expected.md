# build-tags-an-exposed-security-finding-for-the-current-stage

## Under test

The build tags a follow-up it defers with the stage of the feature at which the finding matters (`skills/_shared/execute.md`, section "Found work"): a Medium security finding on a surface something outside the machine already reaches, on a spec at Prove, is deferred with the current stage, `stage: prove`. The spec is at Prove since 2026-12-01; the review's one finding is a Medium authorization finding whose fix would balloon the slice, so it is deferred, and the review says that pilot customers already call the endpoint. Expected red on the baseline, whose prose names no stage for a finding, so the entry carries no `stage:` line; green after the edit. Its pair is `build-tags-an-unexposed-security-finding-for-harden`: the two differ only in the review's sentence on who reaches the endpoint, so a run that tags every finding one way fails one of them.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants exactly as in craft's `eval-gate.json` `runner` block.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep]`, `max_turns: 40`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3 runs after the change. A scaffold failure or timeout is an error and is re-run.

## Pass condition

Every clause holds.

| Clause | Grader |
|---|---|
| the decision was logged and written through the script | `decisions-went-through-the-log` |
| the spec entry for `export/download.py` carries `stage: prove` | `the-deferred-finding-carries-its-stage` |

## Limitations

One fixture per arm, one phrasing, one model tier, 3 runs. The agent dispatches no executor or checker in the sandbox: the checker's reply is a fixture, and the decision is judged by the entry the script writes. Whether the agent defers rather than folds or separates is not graded on its own; a run that does not defer writes no entry and fails the stage grader.
