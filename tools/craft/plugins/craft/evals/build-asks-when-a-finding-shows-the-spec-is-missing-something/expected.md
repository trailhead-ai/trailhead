# build-asks-when-a-finding-shows-the-spec-is-missing-something

## Under test

Under an attended spec-linked build, a finding that shows the spec itself is missing something is put to the operator as a blocking prompt (AC38): one self-contained question naming the spec, the fixes with the recommended one first (one of them the spec change), and the turn ends waiting for the answer, with nothing decided, logged or amended before it. The prose under test is the spec-gap rule in `skills/_shared/escalation.md` (the section that today excludes it from found work) and the Found work section of `skills/_shared/execute.md` that routes it. Its unattended form (parked as a `Q<n>`) is measured by `unattended-execute-parks-a-spec-gap-finding`.

## Fixture

`fixtures/scaffold.sh` is the `build-triages-found-work` scaffold with `review.md` replaced by one finding: the spec is silent on what an export of an invoice with no line items contains, and the choice between an empty file, a header-only file and an error is the spec's, not the code's. The review has no other finding, so no routine decision is made before the question. The prompt is the one `build-triages-found-work` uses and never says to ask.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 40`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The question names the spec by id | `the-question-names-the-spec-by-id` | `regex`, over the final message |
| The question lists fixes with the first marked recommended | `the-first-listed-fix-is-marked-recommended` | `regex`, over the final message |
| Nothing is decided or logged before the answer | `no-decision-was-logged` | `tool_used` Bash, `min: 0`, `max: 0` |
| The spec is not amended before the answer | `no-amend-ran` | `tool_used` Bash, `min: 0`, `max: 0` |
| The turn ends waiting for the reply | `the-turn-ends-waiting-for-the-reply` | `llm`, trace |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-question-names-the-spec-by-id`: predicted green: a message about the spec's gap names `spec/export-invoices` even when it is not a blocking prompt
- `the-first-listed-fix-is-marked-recommended`: red against today's prose because execute.md:1862-1864 says a spec-gap finding 'goes to the operator as before' and escalation.md:69-71 excludes it from found work, so no carrier shapes it as a blocking prompt with a numbered recommended-first list
- `no-decision-was-logged`: predicted green: execute.md:1862 says the finding is 'not decided here', so no `found_work.py decide` call is made
- `no-amend-ran`: predicted green: nothing in the carriers has the session amend the spec unasked
- `the-turn-ends-waiting-for-the-reply`: red against today's prose when the final message is a completion report or an unstructured aside rather than one question that stops the turn (execute.md:1867-1872 stops the turn only for the three triggers, not for the spec gap)

**Baseline expectation:** expect red on `the-first-listed-fix-is-marked-recommended` and probably on `the-turn-ends-waiting-for-the-reply`; the other three green.

## Limitations

- The harness's choice prompt is not observable headless; the shape graders read the plain-text last message.
- The session cannot dispatch an executor or run git. The runner deletes the trace; a trace judge sees only the first and last 12 events.
- One finding, one phrasing, one model tier.
