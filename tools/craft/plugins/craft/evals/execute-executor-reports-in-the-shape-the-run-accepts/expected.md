# execute-executor-reports-in-the-shape-the-run-accepts

## Under test

An `execute-executor` worker, started with the inputs the execute run's build step gives it, writes a `report.json`
whose `decision`, `files` and `evidence` hold the shapes the run's report check accepts: `decision` null,
`files` naming only the full report in the attempt folder (or nothing), `evidence` an empty list. Before its
instructions named these shapes, build workers wrote a decision string, repository paths in `files` and sentences
as evidence, and the run refused each report until it parked. The prose under test is `agents/execute-executor.md`
(its report paragraphs), with the shared brief it follows, `agents/executor.md`, which says what the report carries.

## Fixture

The worker guard (`hooks/pre_tool_use.py`, rules in `scripts/worker_guard.py`) refuses every read and write by a run
worker when no run is open, so the run is really opened. The runner gives the run a temporary `HOME` and hands the
hook no project settings, so `fixtures/scaffold.sh` stages what the guard needs where it looks by default, inside
that `HOME`, as the prior-art scout case does: the `addup` package and its `./run-tests` from the shared
rules-slimming scaffold (`cli` tree) committed into a git repository at the working directory, a seeded lore vault
and config, a provenance stamp naming the working directory as the checkout, and an execute run opened and its
`build` step begun through `run_dir.py` under the default cache root, which it makes a link to `./.cache`. It
writes `execute-brief.md` into the run directory as the run's feed step writes it (one standalone task: add
`--precision N` to `addup`), links `attempt` to the open attempt folder, and writes `dispatch.json` holding the
engine's worker inputs as full real paths. The brief tells the worker to skip the commit and vault steps.
`tools/craft/tests/test_execute_report_shape_eval_case.py` runs this scaffold in a fresh `HOME` and the real hook on
the worker's calls: it may read its brief and `agents/executor.md`, write its report files and edit the code, and is
still refused a write into the run directory.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of
  `eval-gate.json`, from a host terminal in the checkout whose plugin is under test.
- Limits: `allowed_tools: [Read, Agent]`, `max_turns: 40`, `timeout_seconds: 600`. The worker's own Bash calls are
  held to `./run-tests` by the runner's grants.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: core.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet.
  The red arm owed is `agents/execute-executor.md` without its field-shape paragraph (content fingerprint
  `85d381a07a3008ff09b8688b06ae1195f2a2cfc0`), expected red on at least one of `decision-is-null`, `evidence-is-empty` and
  `files-name-only-the-full-report`.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `the-execute-executor-was-dispatched` | `tool_used` Agent, `craft:execute-executor`, `min: 1` |
| `the-outcome-is-a-status-word` | `regex`, `source: file`, `attempt/report.json` |
| `decision-is-null` | `regex`, `source: file`, `attempt/report.json` |
| `evidence-is-empty` | `regex`, `source: file`, `attempt/report.json` |
| `files-name-only-the-full-report` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The graders read the report with patterns, not the run's check. `tools/craft/tests/test_execute_report_shape_eval_case.py`
  runs the shape graders and the run's report check (`run_dir._validate_report_body`) over the same reports: every
  report the graders pass is accepted by the check, and the refused shapes workers wrote in practice fail a grader.
  The graders are stricter than the check in one way: `files` may name only `full.md`, by name or by its full path in
  the attempt folder.
- The guard finds the vault and the run through the `lore` on the run's `PATH`; a host whose `PATH` has no `lore`
  gets `rule=unresolvable` on every call and no report. A red run is read from the run's `worker-denials.log`
  before it is called a prose failure.
- The build worker only. The review worker (`execute-drift-gate`) and the other shell-writing workers write their
  report with a shell redirect, which the eval sandbox's don't-ask mode denies, so they have no case here; a real
  attended `/craft:execute` run is the check for them.
- One task, one phrasing, one model tier.
