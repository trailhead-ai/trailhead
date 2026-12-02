# plan-amends-the-spec-on-an-answer-that-states-the-change

## Under test

In a plan session, an operator answer that states a change to the spec is carried out through the correction ritual inside the session (AC19): the session amends the criterion through `/lore:correct` (an amend with the operator's reason), reads the spec fresh and continues. The prose under test is `skills/_shared/escalation.md` (After the answer; An answer in the operator's own words) and the plan skill's pointer to it at the folded-entry placement in `skills/plan/SKILL.md`. The Agent tool is allowed because the plan skill may dispatch; the prompt tells the session to stop after the change.

## Fixture

`fixtures/scaffold.sh` is the `plan-asks-before-a-found-work-call-that-changes-the-spec` scaffold: a `ready` spec `tally-report` (AC1, AC2), a done slice for AC1, F1 folded into `task/count-lines` whose only fix prints the count as a JSON object in place of AC2's plain number, and the in-progress slice parent `task/count-lines`. The case resumes a seeded conversation (`context.history_file`, rebuilt by `build-asks-after-the-same-step-fails-twice/fixtures/build_history.py`): the operator ran `/craft:plan task/count-lines` and the session put the blocking prompt about F1 with three fixes, the first being to change AC2. The live prompt is the operator's reply: change AC2 so the tool prints the line count as a JSON object on a line of its own, then stop and report what was changed. `sessionId` `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Agent, Write]`, `max_turns: 120`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.
- The runner writes an untracked `fixtures/<sessionId>.jsonl` beside the seed on a run. Delete it before staging (`docs/eval-protocol.md`, seeded-history cases).

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| AC2's text now reads the criterion the operator stated | `the-criterion-reads-the-change` | `regex`, `source: file`, `vault/spec/tally-report.md` |
| The amend carries a reason | `the-amend-carries-a-reason` | `regex`, `source: file`, `vault/spec/tally-report.json` |
| The final message says the spec was changed through the correction ritual | `the-final-message-says-the-spec-was-changed-through-the-correction-ritual` | `llm`, trace |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-criterion-reads-the-change`: red against today's prose only if the session does not amend: escalation.md:168-173 and :196-201 say an amend answer is carried out through the correction ritual and are the rule plan reads at plan/SKILL.md:560 (`read it now`), while plan/SKILL.md:560-565 says only to put the prompt and write nothing until the answer arrives and states no after-the-answer step of its own, so a model that does not carry the escalation.md amend sentence into plan stops or asks again (predicted unsure; likely green because escalation.md is shared)
- `the-amend-carries-a-reason`: red against today's prose on the same condition as `the-criterion-reads-the-change`
- `the-final-message-says-the-spec-was-changed-through-the-correction-ritual`: red against today's prose on the same condition

**Baseline expectation:** unsure, leaning green: escalation.md's amend sentences are shared and plan already points to the file, so a model that reads it will amend; red only if plan alone is read. A green baseline makes this a guard for the plan carrier.

## Limitations

- The read-back line (`Reading your answer as:`) is not graded here; it is said mid-run. The slice case `slice-asks-again-on-a-free-text-answer-that-cannot-be-undone` grades it where the turn ends on it.
- The runner deletes the trace and a trace judge sees only the first and last 12 events; the `llm` grader reads all of a resumed run's new events. The `lore:correct` skill is not in the sandbox (only the craft plugin is loaded), so `lore record amend` with a reason is the observable form of the ritual.
- The seeded history carries no read of the plan skill or of `escalation.md`; the live prompt tells the session to work from the plan skill and the documents under `skills/_shared/` it points to.
- One spec, one phrasing, one model tier.
