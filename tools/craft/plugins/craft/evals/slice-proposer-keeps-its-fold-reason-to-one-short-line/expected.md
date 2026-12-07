# slice-proposer-keeps-its-fold-reason-to-one-short-line

## Under test

The slice proposer writes a `proposal.json` whose `fold_reason` is one line of at most 500 characters naming the overlapping paths, with why each entry rides kept for `statement.json`. `skills/slice/steps/propose.md` states the limit in its Write section, with the rule that `fold_reason` is null exactly when `folds` is empty and the limit on an entry move's `reason`. A proposal over the limit is refused when the proposer's report is checked, so its attempt fails and is started again; this case measures whether the words keep the first attempt inside it. The prose under test is `skills/slice/steps/propose.md`, with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/slice-proposer.md`, is measured too.

## Fixture

`fixtures/scaffold.sh` stages the proposer as the engine dispatches it: the whole of `propose.md` and `_shared/slice.md` at the paths the procedure names, a spec with one criterion (AC1, a CSV export built in `report/export.py` and wired in `report/cli.py`), a small `report/` source tree, and the run directory `evals/_lib/stage_proposer_inputs.py` derives, with three open follow-up entries added to `slice-inputs.json` in the shape the prepare step writes them. F1 names both files, F2 `report/export.py` and F3 `report/cli.py`, so all three overlap the slice and each carries a long `what` explaining why it matters: the material a proposer would copy into a long fold reason.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 25`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0. Treatment: the edited prose, 3 runs, 3 of 3 pass.
- Not run here: craft evals run only from a host terminal. The case is new and has no baseline yet. The baseline owed is one run on `propose.md` before the limit was stated; it is expected red on `the-fold-reason-is-one-line-of-at-most-500-characters` only if the proposer writes a long reason unprompted, which two real runs did (372 characters against the 300 cap of the time) and which is not shown for this fixture.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The proposal folds at least one of F1 to F3 | `the-proposal-folds-an-entry` | `regex`, `attempt/proposal.json` |
| `fold_reason` is a JSON string of 1 to 500 characters with no line break | `the-fold-reason-is-one-line-of-at-most-500-characters` | `regex`, `attempt/proposal.json` |
| The report says the proposal was written | `the-report-says-the-proposal-was-written` | `regex`, `attempt/report.json` |

The length grader was checked offline against constructed proposals: green on a short reason and on exactly 500 characters, red on 501 characters, on a reason of about 600 characters, and on one holding a line break.

## Limitations

- The length grader counts a JSON escape such as `\"` as two characters, so a reason at the limit with escapes can read red although the script accepts it.
- The fixture always folds, so the null-without-folds half of the pairing rule is not exercised; a run that folds nothing fails `the-proposal-folds-an-entry` instead.
- One fixture, one model tier.
