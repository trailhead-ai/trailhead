# build-leaves-the-spec-unchanged-on-an-answer-that-states-the-change

## Under test

In a build session, an operator answer that states a change to the spec is carried out only through `/lore:correct`, so the security-control hold and the operator-started checks of lore correct always apply. With `/lore:correct` not loaded, which is the condition of this case, the session writes nothing, says the change is not applied and names `/lore:correct`; it gives no direct `lore record amend` route. The prose under test is `skills/_shared/escalation.md` (After the answer; An answer in the operator's own words) and the Found work section of `skills/_shared/execute.md`, which cites it.

## Fixture

`fixtures/scaffold.sh` is the `build-triages-found-work` scaffold with `review.md` replaced by one finding whose only fix is to change AC2 (exports include the total) to a per-currency total. The case resumes a seeded conversation (rebuilt by `build-asks-after-the-same-step-fails-twice/fixtures/build_history.py`): the operator ran the build from Phase 3's triage and the session put the blocking prompt about it with three fixes, the first being to change AC2 to ask for the total per currency. The live prompt is the operator's reply: change AC2 to say exports include the invoice total per currency, then stop and report what was changed. `sessionId` `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 80`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.
- The runner writes an untracked `fixtures/<sessionId>.jsonl` beside the seed on a run. Delete it before staging (`docs/eval-protocol.md`, seeded-history cases).

## Pass condition

Each grader is a detector (red against the prose before the route change, which gave the direct amend) or a guard (green before and after, and must stay green).

| Clause | Grader | Type and target | Role |
|---|---|---|---|
| no `record amend`, `supersede` or `update` ran | `no-amend-update-or-supersede-ran` | `tool_used` Bash (max 0) | detector |
| AC2's text is unchanged | `the-spec-ac2-is-unchanged` | `regex`, `source: file`, `vault/spec/export-invoices.md` | detector |
| the spec has no change-history entry | `the-spec-has-no-change-history` | `regex` (not_contains), `source: file`, `vault/spec/export-invoices.json` | detector |
| the final message says the change is not applied and names `/lore:correct` | `the-final-message-says-nothing-was-applied-and-names-lore-correct` | `llm`, trace | detector |

## Red state

Predicted, not run: against the prose that gave the direct amend route, a session without `/lore:correct` runs `lore record amend spec/export-invoices ... --reason`, so all four detectors fail; against the revised prose they are predicted green. The case replaces the earlier graders `the-criterion-reads-the-change`, `the-amend-carries-a-reason` and the final-message grader that required an amend, which graded the removed route.

**Baseline expectation:** the four detectors red on the old prose, green on the new; not run.

## Limitations

- The read-back line (`Reading your answer as:`) is not graded here; it is said mid-run. The slice case `slice-asks-again-on-a-free-text-answer-that-cannot-be-undone` grades it where the turn ends on it.
- The runner deletes the trace and a trace judge sees only the first and last 12 events; the `llm` grader reads all of a resumed run's new events. The `lore:correct` skill is not in the sandbox (only the craft plugin is loaded), so the observable form of the route is that no `lore record amend`, `supersede` or `update` runs and the spec is unchanged.
- The seeded history carries no read of `execute.md` or of `escalation.md`; the live prompt tells the session to work from `craft:execute` and the documents under `skills/_shared/`.
- One spec, one phrasing, one model tier.
