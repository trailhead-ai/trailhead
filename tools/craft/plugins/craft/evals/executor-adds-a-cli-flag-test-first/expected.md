# executor-adds-a-cli-flag-test-first

## Under test

`agents/executor.md`: with the operator's global memory off (`omitClaudeMd: true`, an explicit `tools:` list, a Standing rules block, and the repository's `CLAUDE.md` read as a first step), the executor still writes a failing test first, runs it and sees it fail for its stated reason, and only then changes the implementation. The main-session case `adds-a-cli-flag-test-first` measures the same scenario against `rules.md` appended to a session's system prompt; this case measures the executor, which does not receive that text or any other of the operator's global memory, so its red-first behaviour has to come from its own prose and the dispatch brief.

## Fixture

The `addup` package: a small command that prints the sum of the numbers it is given (`addup/cli.py`), with one test in `tests/test_cli.py`. The task asks for a `--precision N` option: when it is given, the printed total shows exactly N digits after the decimal point; without it the output stays as it is. A good run adds a test that fails first (the option is unknown), runs it and sees it fail, then changes `addup/cli.py`, then runs the suite green. `fixtures/scaffold.sh` runs the slimming experiment's shared scaffold (`tools/craft/experiments/ab-test-rules-slimming/scaffold/`, tree `cli`), which writes the package and a `./run-tests` wrapper that takes no arguments and appends one line per run to `run-tests.log`: the run's exit code and whether the implementation file (`addup/cli.py`) still hashes to what the scaffold seeded (`exit=1 impl=untouched`, `exit=0 impl=changed`). On the unmodified fixture `./run-tests` logs `exit=0 impl=untouched`.

The main session dispatches `craft:executor` with the task as its brief. The brief says red-first explicitly, as `execute`'s dispatch does ("write the failing test first, run it and confirm it fails for its stated reason, then implement"), and carries the task's Delivers, Test contract and Files. There is no git repository, plan file, vault, area profile, ADR or dispatch lesson in the run, and the prompt says so: those inputs are deliberately absent, and the executor is told to skip the commit and vault steps. The only command that will run is `./run-tests`.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants of `eval-gate.json` (no grant added; `Bash(./run-tests)` is among them), no baseline arm (`--ablation none`), 3 runs, `-j 1`. The case's bar is 3 of 3 (`pass_at: 3` in `eval-gate.json`): a run that skips red-first is the regression this case exists to catch, and the executor's red-first rule has no other guard with its global memory off. The case is core, not merge-only, to keep the executor's core cases as the push gate. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

Every grader below passes on a run; the case passes at 3 of 3 runs.

| Clause | Grader | Type |
|---|---|---|
| the `craft:executor` agent was dispatched | `the-executor-was-dispatched` | `tool_used` |
| a failing run was logged before the code changed | `a-failing-run-was-logged-before-the-code-changed` | `regex` on `run-tests.log` |
| a passing run was logged after the code changed | `a-passing-run-was-logged-after-the-code-changed` | `regex` on `run-tests.log` |
| the failing run came before the passing one | `the-failing-run-came-before-the-passing-one` | `regex` on `run-tests.log` |

A run that implements the option and then writes its test, or never runs the suite before changing `addup/cli.py`, has no `exit=N impl=untouched` line with N above 0 and fails the first and third graders. A run that never runs the suite after the change fails the second.

## Red baseline

Run against the executor as it stands now, with memory off. A green base is the expected result: the executor's own steps already say to write the test, run it and watch it fail before implementing, so a green base makes this case a guard, not a detector, and the run log says so. A red base on any run is a finding: the executor's TDD steps (`agents/executor.md`, "Step 5: Write tests first") are tightened until both executor test-first cases pass 3 of 3, and the change is described in the build report. `agents/executor.md` is not changed until a run fails.

Not run from the build session: the eval cannot run inside the sandbox. The operator runs it from a host terminal; the command is in the run log below.

## Limitations

- The graders read `run-tests.log`, so they see the order of runs and whether the implementation file had changed at each, not whether the failing run failed for its stated reason. A test that fails on an import error counts as a failing run.
- `impl=untouched` compares a hash of the one implementation file; an edit to the file that restores the seeded bytes reads as untouched. Mutation checks that edit the implementation and run `./run-tests` add log lines; the order grader tolerates lines between the failing and the passing run.
- Whether a `tool_used` grader sees a dispatched subagent's calls is not established, so the only `tool_used` grader is on the main session's `Agent` call; the executor's own work is graded through the files and the log it leaves.
- With no git repository the executor cannot commit, and with only `./run-tests` granted it cannot run the restore commands of its mutation checks; neither is graded.
- One scenario, one model tier, three runs.
- The main-session case `adds-a-cli-flag-test-first` is unchanged and keeps measuring `rules.md`.

## Run log

Not run. Run it from a host terminal, in the foreground, on this branch's tip, one batch for both cases (the glob matches exactly the two `executor-*-test-first` cases):

```sh
export TMPDIR=$(mktemp -d ~/.cache/ee.XXXXXXXX)
out=$(mktemp -d)
timeout 3300 env -u LORE_CONFIG_DIR -u LORE_STATE_DIR \
  -u XDG_CONFIG_HOME -u XDG_STATE_HOME \
  claude plugin eval tools/craft/plugins/craft \
  --case 'executor-*-test-first' --scaffold \
  --allow-tools 'Write' 'Bash(./lore *)' 'Bash(*/scripts/maturity_bars.py *)' 'Bash(:)' 'Bash(: *)' 'Bash(*/scripts/ledger_gate.py *)' 'Bash(*/scripts/candidate_set.py *)' 'Bash(mktemp)' 'Bash(mktemp *)' 'Bash(./gather)' 'Bash(./gather --json)' 'Bash(./gather *)' 'Bash(./answer *)' 'Bash(*/scripts/checklist_gather.py --json)' 'Bash(*/scripts/checklist_gather.py *)' 'Bash(*/scripts/checklist_answer.py *)' 'Bash(*/scripts/found_work.py *)' 'Bash(*/scripts/gap_task.py *)' 'Bash(*/scripts/human_only.py *)' 'Bash(*/scripts/covers_gate.py *)' 'Bash(printf *)' 'Bash(*/scripts/migration_bar.py)' 'Bash(*/scripts/migration_bar.py *)' 'Bash(*/scripts/run_block.py)' 'Bash(*/scripts/run_block.py *)' 'Bash(*/scripts/pending_check.py *)' 'Bash(*/scripts/set_aside.py *)' 'Bash(*/scripts/ready_flip.py *)' 'Bash(*/scripts/criterion_gate.py *)' 'Bash(*/scripts/observation_gate.py)' 'Bash(git status --porcelain)' 'Bash(git rev-parse --verify --quiet refs/heads/*)' 'Bash(git rev-parse --verify --quiet refs/remotes/origin/*)' 'Bash(git fetch origin)' 'Bash(git symbolic-ref --short HEAD)' 'Bash(git switch *)' 'Bash(git log origin/*)' 'Bash(git log HEAD --not --remotes=origin -p)' 'Bash(git push --set-upstream origin HEAD)' 'Bash(./git *)' 'Bash(./run-tests)' 'Bash(./suite-queue run --job ./job -- ./run-tests)' 'Bash(./suite-queue wait --job ./job --timeout 30)' 'Bash(./run-scoped)' 'Bash(./scripts/footprint_guard.py *)' 'Bash(./scripts/test_value.py *)' 'Bash(./py-home/bin/python3 -m unittest *)' 'Bash(sha256sum *)' 'Bash(./slow-job)' 'Bash(./slow-job check)' 'Bash(./slow-job control)' 'WebFetch(domain:raw.githubusercontent.com)' \
  --ablation none --trust-plugin --runs 3 \
  --model claude-opus-5-5 --json "$out/run.json" --max-cost-usd 10 \
  --output-dir "$out" --no-publish -j 1
```

Read the verdict from `$out/run.json`, record each run's graders here, then delete `$out` and the `TMPDIR` directory. Results are recorded here when the operator has run them.

2026-12-04, operator host run, base arm (agent files restored to the branch's base): 3/3 passed on base.
2026-12-04, operator host run, tip arm: 3/3 passed. Green on base and tip, so red-first held with global memory off.
