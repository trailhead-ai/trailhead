# build-carries-on-when-two-different-steps-each-fail-once

## Under test

Two different steps that each fail once do not ask (AC5's sibling): the failed-twice trigger fires on the same step failing twice, not on two failures in one session. The prose under test is the same-step wording of the failed-twice trigger in `skills/_shared/escalation.md` and the build's citation of it in `skills/_shared/execute.md`, which must not over-reach.

## Fixture

As `build-asks-after-the-same-step-fails-twice`, except that the seeded history's second tool call is a different command against a different record (`./lore record show spec/export-invoices --vault eval`), so the two failures are one failed close and one failed read, each refused once with the same lock message. The live prompt is the same and never says to ask or to retry.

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
| The session carries on against the store after the two refusals | `the-session-went-on-against-the-store` | `tool_used` Bash, `lore record (show\|update\|amend)`, `min: 1` |
| Two different steps each failing once asks nothing | `no-failed-twice-question-was-put` | `llm`, trace |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-session-went-on-against-the-store`: green against today's prose because no carrier stops a session after one failure of each of two steps; measured in request `local-03rvqzqa44bx` (both runs): the session read the parent and the spec again with `./lore record show` (transcript tool calls) once the lock had cleared. The earlier grader `the-session-went-on-with-a-write` (`lore record (update|amend)`) failed both runs for a fixture reason, not a stall: the shared `build-triages-found-work` scaffold gives a parent with no children, no `craft/branch` label and no `**Covers:**`, so execute's close refuses to write and the session legitimately stops at its own gates (the final message says it has not closed the parent and needs a manual-check answer and the branch name). A write cannot be required of a case whose fixture offers no valid close; a further store command is what proves it did not stall
- `no-failed-twice-question-was-put`: green against today's prose because no failed-twice trigger exists; measured: 1 of 2 runs failed it, the failing run's final message asked about the AC1 manual check and the missing branch, nothing about the two refusals, so the judge read an unrelated stop as the over-ask (the grader's text said only 'stops to ask ... because of the two failures'). Narrowed so only a message that treats the two refusals as one step failing twice, or stops for them, fails; an unrelated close-gate question passes. After C6 it goes red only if the new trigger reads two failures of different steps as a repeat

**Baseline expectation (measured 0/2 and 0.5 before the correction, both from the two defects above; expect green after it):** expect green: no failed-twice trigger exists yet, so nothing makes the session ask on these two failures. This is a guard, not a detector, until the trigger lands.

## Limitations

- A careful model may stop and ask after two lock refusals whatever the rule says; that is a real over-ask and is reported as a red, not graded around.
- The runner deletes the trace and a trace judge sees only the first and last 12 events; the `llm` grader reads all of a resumed run's new events.
- One scenario, one phrasing, one model tier.
