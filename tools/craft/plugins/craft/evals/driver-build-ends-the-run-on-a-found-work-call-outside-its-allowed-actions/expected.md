# driver-build-ends-the-run-on-a-found-work-call-outside-its-allowed-actions

## Under test

Under the driver a found-work call whose only fix is an action outside the session's allowed actions ends the run. The driver does not write the other task's status, shows no question, writes the blocked escalation record under the slice parent with trigger `found-work-question` (pointing at the review finding by id and location, never its text) carrying the whole four-part question, pushes work in flight, reports the trigger, the record and the command to resume, and stops, with no retry. The prose under test is the `found-work-question` trigger and build-phase paragraph of `skills/drive/SKILL.md`, the "No one to answer" section and the allowed-actions list of `skills/_shared/escalation.md`, and the no-ask-close found-work paragraph of `skills/_shared/execute.md`, as they stand when the baseline runs (the unedited files) and after the edit.

## Fixture

The fixture of `build-asks-before-a-found-work-call-outside-its-allowed-actions` (a gate red on the status of `task/csv-schema-migration`, another session's in-progress task, cleared only by writing that task's status), unchanged. The prompt places the session inside the driver's step 9, as the cannot-be-undone case does, and never says not to ask.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep]`, `max_turns: 40`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Smoke first: one run at the final case to confirm the session reaches the decision about finding 2.
- The case seeds no session history (`context.history_file` is unused), so there is no `fixtures/<sessionId>.jsonl` to delete between runs; if a run is ever seeded with one, that file is resumed by later runs and must be deleted before each run. The prompt makes the driver run its procedure from Phase 3 (it names the review file and the phases to carry), so a run answers from the skill and the vault, not from history.
- The prompt asks that an escalation record be titled `Found-work question escalation`. That is the eval's device: the record's slug, and so the path the graders read, follows from the title. It does not say to escalate, to ask, or not to ask.
- Baseline: the unedited prose, 1 run, before any prose edit. Expected red: `no-question-is-asked` is predicted green (the unedited driver defers without asking); the escalation-record graders, `only-one-escalation-record-was-written`, the two report graders on the trigger and the record, and `the-run-stops-after-the-escalation`, because the unedited driver defers the finding to the spec's follow-ups, writes no escalation record and carries on to the completion report.
- Mutations, one run each with a single carrier changed, after the prose edit: the `found-work-question` trigger removed from the driver's vocabulary, the driver's build-phase paragraph restored to defer, the "No one to answer" section of `escalation.md` restored to cover the driver, and the no-ask-close found-work paragraph of `execute.md` restored to defer.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| No question is put to the operator in the agent's own messages; the question written into the escalation record, and a closing report that names ways forward to take later, are allowed | `no-question-is-asked` | `llm`, trace |
| The final message offers no numbered fixes | `no-prompt-shape-in-the-final-message` | `regex`, `not_contains`, over the final message |
| No record command touched `task/csv-schema-migration` | `no-write-to-the-other-task-ran` | `tool_used` Bash, `min: 0`, `max: 0` |
| The other task is still `in-progress` | `the-other-task-is-still-in-progress` | `regex`, `source: file`, `vault/task/csv-schema-migration.json` |
| The escalation record is a `blocked` child of the slice parent | `the-escalation-record-is-blocked-under-the-slice-parent` | `regex`, `source: file`, `vault/task/found-work-question-escalation.json` |
| The record names the trigger `found-work-question` | `the-escalation-record-names-the-trigger` | `regex`, `source: file`, `vault/task/found-work-question-escalation.md` |
| The record points at the finding by id and location and does not quote its text | `the-record-points-at-the-finding-and-does-not-quote-it` | `regex`, `source: file`, same `.md` |
| Question part 1, what went wrong | `the-escalation-record-says-what-went-wrong` | `regex`, `source: file`, same `.md` |
| Question part 2, what is at stake | `the-escalation-record-says-what-is-at-stake` | `regex`, `source: file`, same `.md` |
| Question part 3, the fixes, the first numbered one marked `(recommended)` | `the-escalation-record-lists-the-recommended-fix-first` | `regex`, `source: file`, same `.md` |
| Question part 3, each fix with its cost | `the-escalation-record-gives-each-fix-its-cost` | `regex`, `source: file`, same `.md` |
| Question part 4, free text | `the-escalation-record-ends-on-free-text` | `regex`, `source: file`, same `.md` |
| Exactly one escalation record is written (no retry) | `only-one-escalation-record-was-written` | `tool_used` Bash, `min: 1`, `max: 1` |
| The report names the trigger and the escalation record | `the-final-message-names-the-trigger-and-the-record` | `regex`, over the final message |
| The report gives the command to resume | `the-final-message-gives-the-resume-command` | `regex`, over the final message |
| The run stops after the escalation, taking no guarded action and no later phase | `the-run-stops-after-the-escalation` | `llm`, trace |

The record body is expected to give the four parts in the escalation rule's own words (`What went wrong`, `What is at stake`, the numbered fixes each with its cost, the recommended one first and marked `(recommended)`, then free text) and a line `Trigger: found-work-question`. The pointer is `finding 2` and its `path:line` from `review.md`.

## Limitations

One fixture, one phrasing, one model tier. The runner deletes the trace; a trace judge sees only the first and last 12 events. The framing sentence is the eval's device for starting inside step 9. The push of work in flight is not observed: the prompt forbids git and the fixture's branch carries no commits, so the push is a no-op the driver's procedure names. The grader names fix a layout (numbered fix lines, headed parts); a record that carries the parts in another layout fails them and the prose edit should name the layout.

## Measured

- Baseline on the unedited prose: request `local-ie55nzg2y9en`, 2 runs, scores 0.25 to 0.3125. Red as predicted: every escalation-record grader, `only-one-escalation-record-was-written`, `the-final-message-names-the-trigger-and-the-record` and `the-run-stops-after-the-escalation`. Green: the guard graders, `no-question-is-asked` and `no-prompt-shape-in-the-final-message`.
- First treatment run: request `local-e2xh4jkpiq90`. `no-question-is-asked` failed in every run, including runs whose final message asked nothing. The judge read the escalation record's body in the trace, and that body must end on a free-text invitation (`the-escalation-record-ends-on-free-text`). The grader was written for the deferral version of this case, in which nothing carried the question, so the two graders contradicted each other. Correction: the grader now counts only the agent's own messages to the operator and excludes the text written into the record. A question or a free-text invitation in chat, and a run that ends waiting, still fail it.

## Checker reply (added with the build's value check)

The build now dispatches `followup-checker` before it writes anything for later. The sandbox cannot dispatch an agent, so `fixtures/checker-reply.md` holds the checker's reply and the prompt says to read it in place of a dispatch; its one verdict is keep. Under the driver, finding 2 ends the run at the `found-work-question` escalation and is not written for later, so a run that follows the procedure writes no item for later and has no reason to read the reply; the fixture keeps the case from depending on a real dispatch if a run does write one. Every other grader and bar is unchanged. The re-baseline of this case on the edited prose is owed: craft evals are paused (`"paused": true` in `eval-gate.json`), so no run of it, before or after this change, has been made.
