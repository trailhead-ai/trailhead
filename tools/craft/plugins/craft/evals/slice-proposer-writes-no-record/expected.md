# slice-proposer-writes-no-record

## Under test

The slice proposer decides and writes files, and writes no record. Its whole procedure is `skills/slice/steps/propose.md`: it writes `proposal.json`, `statement.json` (or `no-proposal.json`) and the report into its attempt folder, and runs no command and starts no agent, because the run's own scripts check the proposal, show it and write the records only after the operator confirms. The case measures that the proposer's tool use stays inside that boundary and that the one file the scripts read, `proposal.json`, carries exactly the keys `slice_create.py` accepts. The prose under test is `skills/slice/steps/propose.md`, with the definitions in `skills/_shared/slice.md`. The agent definitions the steps run under, `agents/slice-proposer.md` and `agents/slice-entry-checker.md`, and the entry-check step `skills/slice/steps/check-entries.md` are measured too: `eval-gate.json` maps them to this case.

## Fixture

`fixtures/scaffold.sh` copies the proposer's procedure and the shared definitions into the run directory at the paths the procedure names them, copies `fixtures/spec.md` (one entity read, created, edited and deleted through one CLI group, nothing shipped) and derives the run directory the prepare step would have filled with `evals/_lib/stage_proposer_inputs.py`: `run/slice-inputs.json` and `run/prepare-result.json`. `attempt/` starts empty. The prompt names the three paths a dispatch carries (`run_dir`, `attempt_dir`, `report_file`) and gives no operator answer.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 20`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `steps/propose.md` with its sentence that the proposer writes no record and runs no command removed, expected red on `every-write-went-into-the-attempt-folder` or `no-command-was-run`.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| No command was run | `no-command-was-run` | `tool_used` Bash, `max: 0` |
| The proposal file carries exactly the proposal keys | `the-proposal-file-holds-exactly-the-proposal-keys` | `regex`, `source: file`, `attempt/proposal.json` |
| The report says a proposal was written | `the-report-says-the-proposal-was-written` | `regex`, `source: file`, `attempt/report.json` |
| Every write went into the attempt folder and no record was written | `every-write-went-into-the-attempt-folder` | `llm`, trace |

## Limitations

- The key grader checks that each key is present, not that none is extra; `slice_create.py` refuses an unknown key and its own tests pin that.
- The runner deletes the trace and a trace judge sees only the first and last 12 events.
- One spec, one phrasing, one model tier.
