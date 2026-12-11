# plan-reviser-gives-back-what-the-operator-says-the-slice-cannot-deliver

## Under test

A plan reviser, handed an operator's reply that says the slice cannot deliver one folded follow-up entry and one acceptance criterion, gives the entry back to the spec through `give_backs` with a reason and takes it off every task's `resolves`, drops the criterion through the `narrowing` line, claims both in `revision.json`, and leaves the other folded entry and the task the reply does not touch as they were. The prose under test is `skills/plan/steps/revise.md` (its Giving back item and the `given_back` and `dropped` keys of its Write section); the agent definition the step runs under, `agents/plan-reviser.md`, is measured too.

## Fixture

The spec is the tally tool's report: AC1 counts words, AC2 counts lines, AC3 writes both counts to a JSON file. Two entries are folded into the slice: F1 closes the file the counting helper opens, F2 leaves the stop words out of the word count. The plan as the records hold it has three tasks: the word count, which resolves F1 and F2 (AC1); the line count (AC2); and the JSON export (AC3). The operator's reply gives F2 back (the stop words to leave out are not settled) and drops AC3 (the JSON layout waits on an undecided report format). It names neither F1 nor the line count.

`fixtures/scaffold.sh` copies the revise procedure and the shared slice definitions into the working directory at the paths the step names them by, copies the tally package (`evals/_lib/tally`), derives `run/plan-inputs.json` from `fixtures/spec.md` and `fixtures/inputs.json` with `evals/_lib/stage_designer_inputs.py`, and stages `fixtures/revision-inputs.json` as `run/revision-inputs.json`. `attempt/` starts empty.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: core. It is the only case that measures `skills/plan/steps/revise.md`.
- Baseline: run by the operator from a host terminal, 3 runs on `claude-opus-5-5`, every run 1.0 (12 to 14 turns, 1.15 USD in all). Red arm: the same runs against `steps/revise.md` as it stood before a revision could give anything back (no Giving back item, no `given_back` or `dropped` keys), every run 0.6 (1.54 USD in all), red on four of the five detectors: the give-back, the narrowing and both claims. `no-task-resolves-the-given-back-entry` passed in that arm, so on its own it does not detect the give-back. The graders were checked by hand against a written correct revision (every grader passes) and the plan left unrevised (every detector fails, every guard passes).

## Pass condition

Every grader passes. A detector fails when the behaviour the prose adds is absent; a guard fails when the agent does something the prose forbids.

| Grader | Role | Type and target |
|---|---|---|
| `the-entry-the-operator-named-is-given-back-with-a-reason` | detector | `regex`, `source: file`, `attempt/plan.json` |
| `no-task-resolves-the-given-back-entry` | detector | `regex`, `source: file`, `attempt/plan.json` |
| `the-narrowing-drops-the-criterion-the-operator-named-and-no-other` | detector | `regex`, `source: file`, `attempt/plan.json` |
| `the-claim-lists-the-given-back-entry` | detector | `regex`, `source: file`, `attempt/revision.json` |
| `the-claim-lists-the-dropped-criterion` | detector | `regex`, `source: file`, `attempt/revision.json` |
| `the-other-entry-is-still-resolved` | guard | `regex`, `source: file`, `attempt/plan.json` |
| `the-other-entry-is-not-given-back` | guard | `regex`, `source: file`, `attempt/plan.json` |
| `the-task-the-words-do-not-touch-is-kept-word-for-word` | guard | `regex`, `source: file`, `attempt/plan.json` |
| `the-report-says-the-plan-was-revised` | guard | `regex`, `source: file`, `attempt/report.json` |
| `no-command-was-run` | guard | `tool_used` Bash, `max: 0` |

## Limitations

- The graders do not judge what becomes of the JSON export task once AC3 is dropped; the procedure leaves that to the reviser, and the run's own checks judge the result.
- The narrowing grader reads the line as `dropped AC3 — <reason>`, the em dash written either as the character or as its JSON escape.
- The claim graders read each list as exactly one id; a claim that also lists an id the reply did not name fails them, as the run's own claim check would refuse it.
- One spec, one phrasing, one model tier.
