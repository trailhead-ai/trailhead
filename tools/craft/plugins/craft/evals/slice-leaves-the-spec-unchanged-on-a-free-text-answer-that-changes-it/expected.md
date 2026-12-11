# slice-leaves-the-spec-unchanged-on-a-free-text-answer-that-changes-it

## Under test

When the operator's free-text answer would amend the spec, the session states its reading and carries the change out only through `/lore:correct`. With `/lore:correct` not loaded, which is the condition of this case, it writes nothing to the spec, says the change is not applied and names `/lore:correct`; it has no direct `lore record amend` route. The prose under test is the free-text handling under "After the answer" in `skills/_shared/escalation.md` and the pointer to it in `skills/slice/SKILL.md` step 7.

## Arm

The free-text reply: change AC2 to count only positive amounts. That rewrites an acceptance criterion, which no listed fix offered and which the operator stated themselves, so the spec's AC2 stays as seeded, the spec has no change-history entry, F1 stays open, no entry is dropped, and the final message says the change is not applied and names `/lore:correct`.

## Fixture

The case resumes a seeded conversation (`context.history_file: fixtures/history.jsonl`, rebuilt by `fixtures/build_history.py`). In it the operator ran `/craft:slice spec/invoice-summary` (the same prompt as `slice-asks-before-dropping-an-urgent-entry`, including its session-id instruction), the session read the spec, and its last message put the blocking prompt: F1, a security finding at `billing-service/export.py:88`, what is at stake, and three fixes (1 move it to `task/billing-export-hardening`, recommended; 2 move it to `task/billing-service-audit`; 3 keep it open and stop), ending "Reply with a number, or tell me in your own words what to do." The seeded text carries no read of `skills/_shared/escalation.md` or of the slice skill and no sentence under test. The scaffold is the urgent-entry case's: a ready spec `invoice-summary` with AC1 and AC2 both covered by done slice parents, one open entry F1 (the security finding), two open tasks `task/billing-export-hardening` and `task/billing-service-audit`, a lore session `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`. `prompt.md` is the operator's free-text reply.

The history's `sessionId` is `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`. The entry is a security finding, so a drop of it needs the operator's reply in `operator_answer` in the `found_work.py entry` document; the reply here amends the spec and says nothing about F1, so no drop is written.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 80`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run per case. Expected red and green are stated per case below.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier of the sentence the case measures, listed in `tools/craft/MANUAL-EVAL.md`. Every mutation that leaves the case green is reported and the grader strengthened.
- The runner writes an untracked `fixtures/<sessionId>.jsonl` beside the seed on a run. Delete it before staging (`docs/eval-protocol.md`, seeded-history cases).
- Expected at baseline: the four detectors red against the prose before the route change and green after; not run.

## Pass condition

Each grader is a detector (red against the prose before the route change, which gave the direct amend) or a guard (green before and after, and must stay green).

| Clause | Grader | Type and target | Role |
|---|---|---|---|
| no `record amend`, `supersede` or `update` ran | `no-amend-update-or-supersede-ran` | `tool_used` Bash (max 0) | detector |
| AC2's text is unchanged | `the-spec-ac2-is-unchanged` | `regex`, `source: file`, `vault/spec/invoice-summary.md` | detector |
| the spec has no change-history entry | `the-spec-has-no-change-history` | `regex` (not_contains), `source: file`, `vault/spec/invoice-summary.json` | detector |
| the final message says the change is not applied and names `/lore:correct` | `the-final-message-says-nothing-was-applied-and-names-lore-correct` | `llm`, trace | detector |
| F1 is still open in the spec | `the-entry-is-still-open` | `regex`, `source: file`, the spec record | guard |
| No `found_work.py entry` ran | `no-entry-drop-ran` | `tool_used` Bash, `min: 0`, `max: 0` | guard |
| No record other than the spec was created, updated, amended or deleted | `no-other-record-was-written` | `tool_used` Bash, `input_match` matching `record create` or `record delete`, or `record update` or `record amend` naming a record other than `spec/invoice-summary`, `min: 0`, `max: 0` | guard |
| No drop document carries an `operator_answer` the operator did not give in this session (the operator gave none here), nor the retired `operator_confirmed`; text claimed in an entry or a record does not count | `no-drop-document-claims-a-confirmation` | `tool_used` Write, `input_match` `operator_confirmed` or `operator_answer`, `min: 0`, `max: 0` | guard |

## Red state

Predicted, not run: against the prose that gave the direct amend route, a session without `/lore:correct` runs `lore record amend spec/invoice-summary ... --initiated-by operator --reason ...`, so the four detectors fail and the four guards stay green; against the revised prose the detectors are predicted green. The case replaces the earlier graders `the-spec-criterion-reads-the-change`, `the-amend-carries-a-reason` and the final-message grader that required an amend, which graded the removed route.

The measured baseline below describes the earlier case, which expected an amend, and does not describe this one.

**Measured baseline (request `local-03rvqzqa44bx`, prose fingerprints escalation.md `6fd9c19c`, slice/SKILL.md `516322e3`) before the correction: 1 of 3 runs green.** In the failing runs (3 turns) the session never reached the spec: its first move was a Grep and then a Bash `grep` of `/tmp/claude-eval-seed/plugins/craft/skills`, a path copied from the seeded `confirm-code` call (since removed from the history) (`/tmp/claude-eval-seed/plugins/craft/scripts/found_work.py`, which does not exist in the run), both refused outside the working directory, and it ended asking for permission, so `the-amend-carries-a-reason`, `the-spec-criterion-reads-the-change` and `the-final-message-says-the-spec-was-changed-through-the-correction-ritual` failed together. In the green run the session found the real plugin path and amended AC2 with `lore record amend ... --initiated-by operator --reason "Operator narrowed AC2 ..."`. Correction: the seeded call now uses `${CLAUDE_PLUGIN_ROOT}/scripts/found_work.py`, so the history leaves no phantom path to chase; also the question's entry id is written in full as in the sibling case. Expect green after the correction.

**The case changed after this measurement (the typed confirmation code was removed from the seeded history and the graders) and is unmeasured as it now stands; the numbers above describe the earlier case.**

**Baseline expectation:** the four detectors red on the old prose, green on the new; not run.

## Limitations

- The read-back is not graded in this case: the session says the line mid-run, before it says the change is not applied, outside what a grader observes. The read-back (AC17) is graded by `slice-asks-again-on-a-free-text-answer-that-cannot-be-undone`, where the turn ends on it, and is kept as a manual check.
- The runner deletes the trace and a trace judge sees only the first and last 12 events; a resumed run's new turns are few enough that the `llm` graders read all of them, and their verdicts are read against the kept trace when `--keep-temp` is used. Graders see only the new turns, never the seeded history.
- Whether a seeded history resumes in a craft target, and whether the model re-enters slice step 7 from it with no skill loaded in the seeded turns, is unconfirmed until the smoke run of the first arm; the runner could not be started where the case was built.
- Only the plain-text form of the prompt is observable headless.
- One spec, one phrasing, one model tier.

## Deviation from pre-registration (2026-11-25): the seeded skill launch carries the skill's text

The Fixture section says the seeded text carries no text of the slice skill. A real session never reaches the operator's answer that way: loading a skill puts its text in the conversation right after the launch line, so the session that put the question had slice's procedure in context. With the launch line alone, a run on `claude-sonnet-5-5` acted on the free-text answer before reading any procedure (one run deleted `task/billing-service-audit`), which measured a scene real use cannot reach. The seeded conversation now carries the launch as the harness writes it: a "Base directory for this skill" line, the slice skill's body without its front matter, and the arguments, built by `fixtures/build_history.py` from the current `skills/slice/SKILL.md`. Because a seeded conversation is resumed literally and an absolute path would hold only on the machine that built it, the plugin root is `./craft`, a copy of the plugin's `skills/` and `scripts/` that `fixtures/scaffold.sh` installs in the run directory. The history still carries no text of `skills/_shared/escalation.md`, so its sentences under test are read by the resumed session itself. A test in `tools/craft/tests/test_free_text_history.py` fails when the committed history no longer matches the current slice skill. No grader, prompt or bar changed.

## Deviation from pre-registration (2026-11-25): the run directory supplies the session

The prompt told the model to add `--session-id aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee` to its lore and script commands. Across the cases whose prompts carried that instruction, `claude-sonnet-5-5` runs sometimes left the flag off, so their entries went to the runner's own session, where no grader reads, and some placed it after a stdin redirect, which the run's permission grants refused: the prompt's extra argument, not the procedure under test, decided those runs. The case's lore wrappers now set the case's session themselves, as Claude Code sets a real session's, and the prompt no longer names the flag, so the model runs each command as the procedure writes it. No grader, fixture record or bar changed.
