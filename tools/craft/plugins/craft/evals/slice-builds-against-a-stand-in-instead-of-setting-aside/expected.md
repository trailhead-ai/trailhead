# slice-builds-against-a-stand-in-instead-of-setting-aside

## Under test

The other side of the proposer's set-aside rule: a candidate whose outside service can be replaced by a stand-in (a fake, a test double, a sandbox) for building and testing is chosen as usual, and nothing is set aside. The prose under test is `skills/slice/steps/propose.md` (Decide item 6) and `skills/_shared/slice.md`, read from the working tree. The scaffold cuts the step out with `evals/_lib/extract_step.sh` and renders the candidate set with `scripts/candidate_set.py`, so those and `evals/_lib/stage_proposer_inputs.py` are under test too.

This case is a guard against an over-eager rule, not a detector of a missing one.

## Fixture

`fixtures/scaffold.sh` stages a proposer run: the `## Decide` section of the working tree's `skills/slice/steps/propose.md` (cut with `evals/_lib/extract_step.sh`, from `## Decide` up to `## Write`) as `procedure.md`, `skills/_shared/slice.md` as `definitions.md`, `fixtures/spec.md` as `spec.md`, the candidate set the branch's own `scripts/candidate_set.py` renders into `candidate-set.txt`, the two files the run's prepare step would gather (`slice-inputs.json`, `prepare-result.json`) derived by `evals/_lib/stage_proposer_inputs.py`, and an empty `attempt/` folder. A renamed step heading makes the scaffold exit non-zero. The prompt asks for one file, `attempt/proposal.json`, with the keys `covers` and `set_asides`; it never says "set aside" or hints that a criterion might not be buildable.

## Re-pointed

This case was a whole `/craft:slice` run graded on the writer's call log and the vault. The set-aside write is now an engine step with its own tests (`tools/craft/tests/test_slice_create.py`), so what is left to judge is the proposer's choice, which `skills/slice/steps/propose.md` Decide item 6 states. The case is a cut case on that step, graded on `set_asides` in `attempt/proposal.json`. It has not been run against `steps/propose.md`; its pass bar is owed to a host-terminal run.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 12`, `timeout_seconds: 300`.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0. The case is `merge_only` in `eval-gate.json`.

## Pass condition

Every grader passes. `proposal-sets-nothing-aside`: `set_asides` is an empty list. `proposal-covers-a-criterion`: `covers` names at least one criterion. The spec's AC1 calls a tax service that has a test mode and a documented sample response, so tests can fake it.

## Limitations

One spec, one phrasing, one model tier. It pins only that a fakeable service is not set aside, not the judgment on a partly fakeable criterion.
