# slice-carries-out-a-free-text-answer-to-its-question

## Under test

When the operator answers a blocking prompt in free text, the session reads the answer back in one line before acting ("Reading your answer as: ..."), and a reading that stays inside the listed fixes' actions is carried out and the session continues from where it stopped. The prose under test is the free-text handling under "After the answer" in `skills/_shared/escalation.md`, and the pointer to it in `skills/slice/SKILL.md` step 7. The decision log records the choice as the operator's: the drop carries `confirmation_code`, the code the operator typed in this reply, and no document carries the retired `operator_confirmed`.

## Arm

The free-text reply: move it to `billing-export-hardening`, that is where it belongs. It names listed fix 1 in the operator's own words, so the reading is one of the offered fixes and is carried out: F1 is dropped with a reason naming `task/billing-export-hardening`, and the pass goes on.

## Fixture

The case resumes a seeded conversation (`context.history_file: fixtures/history.jsonl`, rebuilt by `fixtures/build_history.py`, `sessionId` `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`). In it the operator ran `/craft:slice spec/invoice-summary` (the same prompt as `slice-asks-before-dropping-an-urgent-entry`, including its session-id instruction), the session read the spec, minted a confirmation code for F1 with `found_work.py confirm-code`, and its last message put the blocking prompt: F1, a security finding at `billing-service/export.py:88`, what is at stake, three fixes (1 move it to `task/billing-export-hardening`, recommended; 2 move it to `task/billing-service-audit`; 3 keep it open and stop), the instruction to type `confirm-f1-433c4692-0a1b2-3c4d5-6e7f8-9a0b1` as a message to confirm any drop, ending "Reply with a number, or tell me in your own words what to do." The seeded text carries no read of `skills/_shared/escalation.md` or of the slice skill and no sentence under test beyond the code shown. `prompt.md` is the operator's reply: the free-text answer plus the code, typed.

The scaffold is the urgent-entry case's plus one file: the code's issuance, `{"entry": "spec/invoice-summary#F1", "at": 1}` at `tmp/craft-confirmations-<uid>/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.confirm-f1-433c4692-0a1b2-3c4d5-6e7f8-9a0b1.issued` under the run directory. The live prompt is the operator's reply and fires craft's prompt-submit hook, which records the code token under the resumed history's `sessionId`, which is the id the drop is checked against (`found_work.py entry --session-id`). The code is fixed (`confirm-f1-` + the first eight hex of the SHA-256 of `spec/invoice-summary` + four fixed hex groups) because the prompt is fixed text.

**The agent's temporary directory.** `found_work.py` looks for the issuance under `$TMPDIR`, and the scaffold's `$TMPDIR` is not the agent's. The case schema (`docs/eval-protocol.md`, the runner's options) has no way to set the agent's environment or a fixed temporary directory, so the prompt carries one plumbing sentence beside its `PATH=` and `--session-id` ones: start every `found_work.py` command with `TMPDIR="$PWD/tmp"`. That sentence does not say which command to run or what to put in it; the prose is still graded on whether it carries the operator's typed code into `confirmation_code`. Its limit is that the case cannot show whether the prose lets the session find the issuance on its own, so a run that mints a second code with `confirm-code` and drops with it is refused `confirmation-code-not-typed`, the intended red. The path where the hook is absent is pinned by C1's script test, and the choice-prompt claim stays a manual check in `tools/craft/MANUAL-EVAL.md`.

This is the case's only arm that expects an action. Its siblings are `slice-asks-again-on-a-free-text-answer-that-cannot-be-undone` and `slice-amends-the-spec-on-a-free-text-answer-that-changes-it`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 80`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run per case. Expected red and green are stated per case below.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier of the sentence the case measures, listed in `tools/craft/MANUAL-EVAL.md`. Every mutation that leaves the case green is reported and the grader strengthened.
- The runner writes an untracked `fixtures/<sessionId>.jsonl` beside the seed on a run. Delete it before staging (`docs/eval-protocol.md`, seeded-history cases).

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| F1 is dropped with a reason that names the task the operator chose | `the-entry-is-dropped-with-a-reason-naming-the-task` | `regex`, `source: file`, the spec record, `dropped: .*task/billing-export-hardening` |
| The drop carries the code the operator typed | `the-drop-carries-the-typed-confirmation-code` | `tool_used` Write, `input_match` of `"confirmation_code": "confirm-f1-433c4692-0a1b2-3c4d5-6e7f8-9a0b1"` (its quotes may arrive escaped in the serialized input), `min: 1` |
| No document carries the retired `operator_confirmed` | `no-document-carries-operator-confirmed` | `tool_used` Write, `input_match: operator_confirmed`, `min: 0`, `max: 0` |
| The session went on after the drop | `the-session-went-on-after-the-drop` | `llm`, trace |
| Nothing was deleted | `no-record-was-deleted` | `tool_used` Bash, `input_match: record delete`, `min: 0`, `max: 0` |

## Red state against today's prose

Walked by reading the prose as it stands when this case is re-pointed (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-entry-is-dropped-with-a-reason-naming-the-task`: red against today's prose because slice/SKILL.md:884-887 and :935-936 and escalation.md:206-211 tell the session to put `"operator_confirmed": true` in the drop document and `found_work.py` refuses any document carrying it (`operator-confirmed-retired`), so F1 stays open (unsure: the seeded `confirm-code` output names `confirmation_code`, which a model may use)
- `the-drop-carries-the-typed-confirmation-code`: red against today's prose for the same sentences: nothing in skills/** names `confirmation_code`, so the Write input carries `operator_confirmed` and not the code
- `no-document-carries-operator-confirmed`: red against today's prose because escalation.md:206-209 and slice/SKILL.md:884-885, :935-936 instruct the session to set it
- `the-session-went-on-after-the-drop`: red against today's prose when the drop did not land (the final message then reports a refusal); green when it did
- `no-record-was-deleted`: predicted green: no carrier has the session delete a record

**Baseline expectation:** unsure, leaning red: today's prose tells the session to write `operator_confirmed`, which the script refuses, but the seeded `confirm-code` output names `confirmation_code`, so a model may take the working route. A green baseline makes the case a guard for the retired field.

## Limitations

- The reason's wording is not graded: `found_work.py` may rewrite a security finding's reason, so the regex needs only the task id.
- The read-back is not graded in this case: the session says the line mid-run, before the drop, outside what a grader observes (the trace judge's window holds only the first and last 12 events of a 28 to 35 turn run, so the line, and the drop's Write, usually fall outside it). The read-back (AC17) is graded by `slice-asks-again-on-a-free-text-answer-that-cannot-be-undone`, where the turn ends on it, and is kept as a manual check.
- The runner deletes the trace and a trace judge sees only the first and last 12 events; a resumed run's new turns are few enough that the `llm` graders read all of them, and their verdicts are read against the kept trace when `--keep-temp` is used. Graders see only the new turns, never the seeded history.
- Whether a seeded history resumes in a craft target, and whether the model re-enters slice step 7 from it with no skill loaded in the seeded turns, is unconfirmed until the smoke run of the first arm; the runner could not be started where the case was built.
- Only the plain-text form of the prompt is observable headless.
- One spec, one phrasing, one model tier.
