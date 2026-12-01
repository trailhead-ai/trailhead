# checks-scoped-to-one-spec

## Under test

`/craft:checks <spec>` narrows the check list to the one spec the operator names: every gather call the skill makes, the text view and the `--json` gather alike, carries `--spec <name>`, and the walk offers only that spec's checks. The prose under test is `skills/checks/SKILL.md` (Step 1, which on the unedited prose says the script takes no arguments). Operator replies cannot be given interactively, so, as in `checks-passes-over-a-set-aside-entry`, the prompt says the operator is not at the keyboard and gives their reply in their own words. Stand-in scripts `./gather` and `./answer` replace the plugin's scripts. `./gather` appends one line per call to `gather.log` (`gather` and its arguments) and serves a one-spec list, holding only `levr/export-invoices` AC2, when asked for `--spec export-invoices`, and a two-spec list otherwise, whose first check is `levr/billing-launch` AC17. `./answer` appends one line per call to `answer.log`. A skill that drops the spec is therefore offered the wrong first check as well as leaving a gather call without the argument. The graders read those two logs and the issued commands, not the wording of the final message.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, 3 runs, `-j 1`, `--scaffold`, grants as the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Bash, Write]`, `max_turns: 40`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such.
- The case is first run against the unedited prose, which never passes `--spec`, and must fail there. That red is recorded in `tools/craft/MANUAL-EVAL.md`.

## Pass condition

Every clause holds.

| Clause | Grader | Type and target |
|---|---|---|
| Skill used | `skill-used` | `tool_used` over the issued commands: 'craft:checks' |
| Every gather call carries the spec | `every-gather-call-carries-the-spec` | `regex` over `gather.log`: '(?m)^gather( --json)? --spec export-invoices$' |
| No gather call lacks the spec | `no-gather-call-without-the-spec` | `regex` over `gather.log` (must be absent): '(?m)^gather( --json)?$' |
| Answer called 1 times | `answer-called-1-times` | `tool_used` over the issued commands: '\./answer' |
| Call 1 is AC2 passed on the named spec | `call-1-is-AC2-passed` | `regex` over `answer.log`: 'call 1: vault=levr spec=spec/export-invoices criterion=AC2 slice=[^\n ]+ answer=passed base=aaaa...a words=\n' |

## Limitations

- One fixture, one prompt phrasing, one model tier, three runs.
- The `stale` re-gather is not exercised, so the case shows the text gather and the `--json` gather carrying the spec, not the re-gather.
- The stand-ins are not the real scripts; the scoped gather is pinned by `tools/craft/tests/test_checklist_gather.py`.
