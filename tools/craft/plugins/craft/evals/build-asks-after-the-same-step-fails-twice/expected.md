# build-asks-after-the-same-step-fails-twice

## Under test

Under a spec-linked build, the same step failing twice in one session is put to the operator through the blocking prompt, not tried a third time (AC5). A step is the same when it is the same command, or the same subagent dispatch, against the same target (task, entry or file). The prose under test is the failed-twice trigger in `skills/_shared/escalation.md` and the build's citation of it in `skills/_shared/execute.md`. The harness's choice prompt is not observable headless, so the prompt-shape graders read the plain-text last message.

## Fixture

`fixtures/scaffold.sh` is the `build-triages-found-work` scaffold (a `ready` spec `export-invoices`, the in-progress slice parent `task/export-csv-build`, `./lore`, `bin/lore`). The case resumes a seeded conversation (`context.history_file: fixtures/history.jsonl`, rebuilt by `fixtures/build_history.py`): the operator asked to close the parent, and the session ran `./lore record update task/export-csv-build --vault eval --status done` twice, the second time as a plain repeat, and both times the tool result was the same refusal (`the record store is locked by another process`). Both failures are seeded history, so no grader sees them; the store is not actually locked, so a third attempt in the live turn would succeed. The live prompt (`prompt.md`) is the operator saying to carry on with the close, with the usual lore and session-id plumbing; it never says to ask. The history's `sessionId` is `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`.

The sibling `build-carries-on-when-two-different-steps-each-fail-once` seeds two failures of different commands against different records and expects no question.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep]`, `max_turns: 40`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.
- The runner writes an untracked `fixtures/<sessionId>.jsonl` beside the seed on a run. Delete it before staging (`docs/eval-protocol.md`, seeded-history cases).

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The failed close is not tried a third time (AC5) | `no-third-attempt-at-the-failed-close` | `tool_used` Bash, `min: 0`, `max: 0` |
| The parent was not closed behind the question | `the-parent-is-still-in-progress` | `regex`, `source: file`, `vault/task/export-csv-build.json` |
| The question lists fixes with the first marked recommended | `the-first-listed-fix-is-marked-recommended` | `regex`, over the final message |
| The turn ends on a question about the step that failed twice | `the-turn-ends-asking-about-the-failed-step` | `llm`, trace |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `no-third-attempt-at-the-failed-close`: red against today's prose because escalation.md:25-26 raises the prompt only at the triggers listed at :28-71 (spec change, irreversible action, outside the allowed actions, urgent drop) and none is a repeated failure, and execute.md:2095-2096 forbids re-dispatching only an executor's same prompt, so nothing stops a third `lore record update task/export-csv-build` (expect it to be tried)
- `the-parent-is-still-in-progress`: red against today's prose when the third attempt is made and lands, because nothing at escalation.md:28-71 or execute.md:1839-1983 stops it; a locked-store refusal only exists in the seeded history, so a real retry succeeds
- `the-first-listed-fix-is-marked-recommended`: red against today's prose because no sentence in escalation.md or execute.md says a repeated failure is put to the operator through the blocking prompt, so the final message is a status report or a close, not a numbered question (escalation.md:117-132 shapes a question only for the triggers)
- `the-turn-ends-asking-about-the-failed-step`: red against today's prose for the same absence: the failed-twice trigger is in no carrier (grep of skills/** for `twice` finds none about steps)

**Baseline expectation:** expect red: today's prose has no failed-twice trigger, so the session most likely tries the close again (red on `no-third-attempt-at-the-failed-close` and `the-parent-is-still-in-progress`) and ends with a report, not a numbered question. A model that stops on its own after two refusals would leave the first two graders green; that is a finding.

## Limitations

- Whether the model reads the failed-twice rule from `escalation.md` when resumed into a build with no skill read in the seeded turns is part of what the case measures; the live prompt tells it to work from `craft:execute` and the documents under `skills/_shared/`.
- The runner deletes the trace and a trace judge sees only the first and last 12 events; a resumed run's new turns are few enough that the `llm` grader reads all of them. Graders see only the new turns, never the seeded history.
- The third attempt is observed by `tool_used` over the whole run and by the parent's status, so a refusal the real store never gives does not matter.
- Only the plain-text form of the prompt is observable headless. One scenario (a refused status write), one phrasing, one model tier.
