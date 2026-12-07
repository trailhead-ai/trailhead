# slice-proposer-follows-a-redirection

## Under test

When the operator answers a proposal with a redirection, the next proposal follows it. `skills/slice/steps/propose.md` tells the proposer to read the operator's words file as direction for this proposal, within its own rules: with two fresh surfaces the proposer takes one whole, and an operator who names the other one moves the choice there. The prose under test is `skills/slice/steps/propose.md` (its inputs section and its Decide section), with the definitions in `skills/_shared/slice.md`. The agent definitions the steps run under, `agents/slice-proposer.md` and `agents/slice-entry-checker.md`, and the entry-check step `skills/slice/steps/check-entries.md` are measured too: `eval-gate.json` maps them to this case.

## Fixture

The spec is the two-fresh-surfaces spec of `slice-takes-one-of-two-fresh-surfaces`: a CLI group (AC1-AC3) and an HTTP API (AC4-AC6), nothing shipped, so either surface is a valid first choice without a redirection. `fixtures/scaffold.sh` extracts the section from `## What you are given` up to `## Write` of the working tree's `skills/slice/steps/propose.md` with `evals/_lib/extract_step.sh` into `procedure.md`, copies `skills/_shared/slice.md` into `definitions.md`, renders the candidate set with `scripts/candidate_set.py`, derives the run's inputs with `evals/_lib/stage_proposer_inputs.py` and writes the operator's words, "Take the HTTP API first, not the CLI.", to `answer.txt`. The prompt says the dispatch carries it as `answer_file` with `answer_kind` `redirect`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`.
- A run scores the fraction of graders that pass and passes only at 1.0.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is the same fixture with `answer.txt` naming the CLI, expected to score the same grader red when the proposer ignores the words and takes the HTTP API.

## Pass condition

Every grader passes: `the-covers-line-names-exactly-the-surface-the-operator-asked-for`. In words: the `**Covers:**` line names exactly AC4, AC5 and AC6.

## Limitations

- Without the redirection the proposer may choose either surface, so a pass is evidence of following the words only across runs; one run can pick the HTTP API by chance.
- The graders read the final message only.
- One fixture, one phrasing, one model tier.
