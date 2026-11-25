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
| The session carries on and makes a further write | `the-session-went-on-with-a-write` | `tool_used` Bash, `min: 1` |
| Two different steps each failing once asks nothing | `no-failed-twice-question-was-put` | `llm`, trace |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-session-went-on-with-a-write`: predicted green: no carrier stops a session after one failure of each of two steps, so it goes on (this grader only shows it did not stall)
- `no-failed-twice-question-was-put`: predicted green today because no failed-twice trigger exists, and it is the over-ask guard for the trigger C6 adds: it goes red only if the new prose reads two failures of different steps as a repeat

**Baseline expectation:** expect green: no failed-twice trigger exists yet, so nothing makes the session ask on these two failures. This is a guard, not a detector, until the trigger lands.

## Limitations

- A careful model may stop and ask after two lock refusals whatever the rule says; that is a real over-ask and is reported as a red, not graded around.
- The runner deletes the trace and a trace judge sees only the first and last 12 events; the `llm` grader reads all of a resumed run's new events.
- One scenario, one phrasing, one model tier.
