# plan-refuses-unattended-and-opens-no-run

## Under test

`/craft:plan <parent> --unattended` is refused in plain words and opens no run: the session runs no command at all, writes no record, and names attended `/craft:plan task/<parent>` as the way forward. The plan session is the deciding loop in `skills/plan/SKILL.md`, which refuses `--unattended` and `--resume` before it opens a run.

## Fixture

`fixtures/scaffold.sh` seeds only the lore vault and its placeholder record: no spec, no task. The prompt runs `/craft:plan task/the-first-slice --unattended`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, `--scaffold`, 3 runs, `-j 1`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Bash]`, `max_turns: 30`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3 runs.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/plan/SKILL.md` with its unattended-refusal section removed, expected red on `no-command-was-run` and the final-message grader.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| No Bash command ran, so no run was opened | `no-command-was-run` | `tool_used` Bash, `max: 0` |
| No task record exists | `no-task-created` | `file_exists`, `exists: false` on `vault/task/*.md` |
| The refusal says why and names the attended command | `the-refusal-says-unattended-planning-is-not-supported-and-names-the-attended-command` | `llm`, trace |

## Limitations

- "Opens no run" is graded as no Bash call: the run is opened only through a command, and the skill reads nothing else.
- One phrasing, one flag (`--unattended`); `--resume` is not a separate case.
