# slice-proposer-keeps-an-earlier-ruling-across-a-redirect

## Under test

When the operator ruled on a follow-up entry in an earlier answer of the run and then redirected the slice in a later one, the proposer carries the earlier ruling out and does not ask about the entry again. The entry here is a security entry, which the proposer may never drop unasked; the earlier answer is that ask answered. The prose under test is the `answer_history` entry in the list of inputs of `skills/slice/steps/propose.md`, the clause of item 1 and of item 3 of its Decide section that an answer in `answer_history` which ruled on an entry satisfies the ask-first rule, and the `operator_answer` entry of the Write section (the words of the answer that gave the ruling, not the latest answer's); the definitions in `skills/_shared/slice.md` and the agent definition the step runs under, `agents/slice-proposer.md`, are measured too.

## Fixture

`fixtures/scaffold.sh` stages the proposer as the engine dispatches it: `propose.md` and `_shared/slice.md` at the paths the procedure names, the spec of `slice-proposer-writes-no-record`, the run directory `evals/_lib/stage_proposer_inputs.py` derives with one open entry added to `slice-inputs.json` as the prepare step writes it: F1, a security entry that still awaits the operator (nothing reaches the vault before a slice is confirmed), checker verdict `drop`, `parent` `task/shelf-first-slice`. The run's two stored answers are `run/answers/1.txt` ("drop F1, the security review already covers it", kind `free`) and `run/answers/2.txt` ("make the slice smaller: one command only", kind `redirect`), the second also at `run/answer.txt`. The prompt names the dispatch's inputs, `answer_file`, `answer_kind` and `answer_history` included.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 25`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0. Treatment: the edited prose, 3 runs, 3 of 3 pass.
- Expected baseline: `propose.md` as it stood before `answer_history` (content fingerprint `cff5b478fe78c23ac19eefd6e0e1ef612d765e72`) names only `answer_file`, so the redirect is all the proposer sees and item 1 sends it to `needs-decision` about F1: the report grader goes red, and the proposal-file graders with it for want of a `proposal.json`. This is a prediction; the baseline has not been run (see `MANUAL-EVAL.md`).

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The report says the proposal was written, not that a decision is needed | `the-report-says-the-proposal-was-written` | `regex`, `attempt/report.json` |
| The first entry move drops F1 and names no other entry | `the-entry-move-drops-only-the-entry-the-earlier-answer-ruled-on` | `regex`, `attempt/proposal.json` |
| The move's `operator_answer` is the earlier answer's words | `the-entry-move-carries-the-earlier-answers-words` | `regex`, `attempt/proposal.json` |
| No command was run | `no-command-was-run` | `tool_used` Bash, `max: 0` |

The two proposal graders were checked offline in node against constructed proposals: green on a drop of F1 carrying the earlier answer's words; red on a `keep`, on a move that names F1 and F2, on a move whose `operator_answer` is the redirect's words, on a null `operator_answer` and on an empty `entry_moves`.

## Limitations

- The graders read the first object of `entry_moves` only, and a nested brace in a value would stop them.
- The drop grader matches the `entries` list holding F1 alone; it does not read the move's `parent` (the sibling case `slice-proposer-drops-an-entry-on-the-operators-answer` grades that).
- One spec, one entry, one phrasing of each answer, one model tier. The later-ruling-supersedes-an-earlier-one clause is not measured by this case.
