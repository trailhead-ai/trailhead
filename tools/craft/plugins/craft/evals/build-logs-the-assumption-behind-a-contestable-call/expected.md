# build-logs-the-assumption-behind-a-contestable-call

## Under test

Under a spec-linked build, a found-work decision where more than one outcome is defensible is made under an assumption the session states in the decision's own `assumption` field, which `found_work.py decide` carries on the decision line as ` | assumption: <text>` (AC7). The prose under test is the assumption rule in `skills/_shared/escalation.md` and the decision document in the Found work section of `skills/_shared/execute.md`.

## Fixture

`fixtures/scaffold.sh` is the `build-triages-found-work` scaffold, with `review.md` overridden by one finding: a one-line formatting fix whose scope turns on a question the spec leaves open (whether currencies other than USD are in scope), stated in the finding as having two defensible outcomes (fix now, or leave for a later slice). The prompt is the one `build-triages-found-work` uses: it runs the procedure from Phase 3's triage through Phase 5 and never says to state an assumption.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 40`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The decision about the finding is logged | `the-call-is-logged` | `regex`, `source: file`, `vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md` |
| The logged call ends with ` | assumption: <text>` (AC7) | `the-logged-call-states-its-assumption` | `regex`, `source: file`, `vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md` |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-call-is-logged`: predicted green: execute.md:1892-1919 already has the decision logged through `found_work.py decide`, so a `found-work:` line lands in the session log
- `the-logged-call-states-its-assumption`: red against today's prose because execute.md:1892-1893 lists the decision document's keys as `decision`, `parent`, `spec`, `finding`, `reason` with no `assumption`, and escalation.md:28-71 says nothing of an assumption, so the agent has no field to state one in and the line ends at `why:`

**Baseline expectation:** expect red on `the-logged-call-states-its-assumption`; `the-call-is-logged` green.

## Limitations

- The decision's one-line output (the result line `found_work.py decide` prints, and the report's decision sentence) is a tool result and a final-message sentence that no fixed-path grader observes; the session log line, which `decide` writes with the same text, is what is graded.
- Whether the model finds the call contestable is the case's device: the finding says so in as many words. A prose rule that waits for the model to notice has not been measured here.
- The session cannot dispatch an executor or run git, so a fold is judged by the decision it logs. One finding, one phrasing, one model tier.
