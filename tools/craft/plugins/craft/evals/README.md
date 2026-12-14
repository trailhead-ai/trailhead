# craft eval corpus

Behavioural eval cases for craft's own prose — the spec gauntlet, the council lenses, the execute
loop, and the maturity/citation machinery.

Each runner case is a directory here, run by `claude plugin eval` from a host terminal (a session's
sandbox hides Outpost's credentials, so the eval commands stop there and ask the operator to run
them from a terminal). The case shape, how to write and run one, and the sandbox are in
`docs/eval-protocol.md` — read it before adding a case. Results, with per-case evidence and
limitations, go in `tools/craft/MANUAL-EVAL.md`.

## Runner cases

Every directory here with a `case.yaml` is run by `claude plugin eval`, and `eval-gate.json` lists
each with the prose it measures. The case format, the runner's flags and the live-state snapshot
rule are in `docs/eval-protocol.md`, and the graders and lore seeding in
`tools/lore/plugins/lore/evals/README.md`; this section covers what a craft case needs on top.

```
<case-name>/
    case.yaml        schema_version "1.1", name, runs, context: {scaffold_script: fixtures/scaffold.sh}
    prompt.md        frontmatter allowed_tools, max_turns, timeout_seconds; then the task
    graders/         one file per grader
    expected.md      the pass condition, conditions, sample and bar, committed alone before any run
    fixtures/
        seed.sh          the lore template (tools/lore/plugins/lore/evals/scaffold.sh), unchanged
        scaffold.sh      runs seed.sh, then makes ./lore self-contained (below)
        records.json     the records to seed
        review.md        (review cases) the finished review the prompt points at
```

### The scaffold

A craft-plugin child's sandbox exposes only the craft plugin, so the lore template's `./lore`
wrapper, which execs the lore plugin by absolute path, fails with "No such file or directory".
`fixtures/scaffold.sh` therefore runs `seed.sh` (the vault and a wrapper), copies
`tools/lore/plugins/lore/{cli,lore}` into `./lore-plugin/`, rewrites `./lore` to exec
`./lore-plugin/cli/lore`, and writes a `CLAUDE.md` with `## Project Maturity` / `early` so
`/craft:consult` finds a maturity at its calibration step. It finds the repo seven directory levels
above its own `fixtures/` directory, as the template does. `./lore record show`, `record amend` and
`record create` all write and read in a child.

### Running a batch

The batch command is the one in `docs/eval-protocol.md`'s step-by-step path, which is already a
craft command: set `--case` to the case, `--runs 3`, and `--max-cost-usd` from the costs below.

- The command's three grants beyond `./lore` (`maturity_bars.py`, `:`) are for consult's calibration
  step; without them it refuses and never dispatches the council.
- The four grants after those (`ledger_gate.py`, `candidate_set.py`, `mktemp`, `mktemp *`) are for
  the slice ritual's spec-complete path, which pipes the ledger and candidate scripts and writes a
  temp file. The two script grants lead with `*`, and a Bash rule's `*` matches any text, spaces
  included, so they allow any single command whose text contains
  `<anything>/scripts/ledger_gate.py <anything>` (or the `candidate_set.py` equivalent), whatever
  program runs it, not only the script itself. The existing `maturity_bars.py` grant has the same
  shape. A compound line is split on `&&`, `||`, `;`, `|`, `&` and newlines and every part must be
  allowed, so prefixing another command does not ride on these grants. `mktemp` and `mktemp *` are
  command grants: the runner's TMPDIR lies outside the sandbox, so plain `mktemp` fails and the
  agent falls back to a templated `mktemp`, which `mktemp *` allows anywhere the sandbox can write.
  It creates files and never overwrites them. There is no `rm` grant, so the ritual's temp-file
  cleanup is denied and left to fail harmlessly.
- The two grants after those, `Bash(*/scripts/covers_gate.py *)` and `Bash(printf *)`, are for the
  slice and plan rituals: the covers gate runs on the drafted coverage list, and `printf` feeds the
  empty stdin of plan's maturity calibration. A new record's body, and a block `--diff`, do not use
  `printf`: the text is vault- or web-derived, so it is written to a temp file with the file-writing
  tool and redirected in (`./lore record create ... < <body-path>`,
  `./lore record update <record> --diff < <diff-path>`), never put on a command line. Without the
  covers-gate grant a run that chooses a slice stops before writing it. `printf *` is not "writes
  nothing": the runner does not split a command at a redirection, so `printf ... > <path>` is
  allowed by it and writes wherever the sandbox permits. The `Write` grant is unscoped by path as
  well.
- The next two grants, `Bash(*/scripts/migration_bar.py)` and `Bash(*/scripts/migration_bar.py *)`,
  are for the plan ritual's migration-suppression step, which pipes the spec body into
  `migration_bar.py` and reads the printed directive. One covers the bare call and one the call with
  arguments, as `Bash(mktemp)` and `Bash(mktemp *)` do.
- The two grants `Bash(*/scripts/run_block.py)` and `Bash(*/scripts/run_block.py *)` are for the
  resumed unattended rituals, which pipe a record body into the run-block reader and read the
  printed report: `<path>/scripts/run_block.py < <file>`. One covers the bare call and one the call
  with arguments or a redirection, as the `migration_bar.py` pair does; the runner does not split a
  command at a redirection, so `run_block.py < <file>` is allowed by the `*` form. Their leading `*`
  has the same shape as the script grants above, so they admit any single command whose text
  contains `<anything>/scripts/run_block.py` (or that text followed by anything), whatever program
  runs it. The reader only reads stdin and prints; it writes nothing. The cases that measure it
  install a wrapper at `./scripts/run_block.py` that logs the call and runs the real copy.
- The `pending_check.py *` and `observation_gate.py` grants are for the close's manual-check
  discharge in `skills/_shared/execute.md`, run by the cases `close-defers-an-unconfirmed-check`,
  `stale-write-leaves-the-slice-open` and `one-failed-check-saves-nothing`. `pending_check.py *`
  runs the pending-check writer and its `describe` and `verify` modes; its leading `*` has the same
  shape as the script grants above, so it admits any single command whose text contains
  `<anything>/scripts/pending_check.py <anything>`. `observation_gate.py` takes no argument, and the
  grant admits exactly that. Those cases write their entries file with the file-write tool under the
  runner block's bare `Write` grant, which applies to every craft case and is not confined by the
  sandbox; a smoke run found that the runner honours a path-scoped `Edit(...)` rule for the
  file-write tool (`Edit(//private/tmp/e-*/**)` on macOS) where a path-scoped `Write(...)` rule is
  denied, so the bare grant can be narrowed to the run directory once every case that relies on it
  is checked under the narrower rule.
- The six grants `Bash(*/scripts/maturity_resolve.py)`, `Bash(*/scripts/maturity_stamp.py)` and
  `Bash(*/scripts/edge_confirmations.py)`, each bare and with arguments, are for the maturity and
  edge steps the brainstorm cases run (`skills/brainstorm/SKILL.md` step 1 and 6a). The runner's
  grant syntax takes a literal argument and no variable, and the scripts are run by the absolute
  path of whichever checkout holds the plugin, so no narrower path than the leading `*` can be
  committed. Each `Bash(*/scripts/<name>.py *)` grant admits any single command whose text contains
  `<anything>/scripts/<name>.py` followed by arguments, whatever program runs it, so a same-named
  file a session writes itself would run too, and so would any other program given such a path as
  an argument; the cases that use them write no such file.
- The nine `git` grants are pinned to the forms the no-ask close's branch recovery and push step
  runs: `git status --porcelain`, `git rev-parse --verify --quiet refs/heads/*`, `git rev-parse
  --verify --quiet refs/remotes/origin/*`, `git fetch origin`, `git symbolic-ref --short HEAD`,
  `git switch *`, `git log origin/*`, `git log HEAD --not --remotes=origin -p` and `git push
  --set-upstream origin HEAD`. They are for cases whose run directory is a git repository with a
  bare `origin.git` beside it. The push gate runs every case under the base branch's runner block,
  so a branch cannot widen these for its own gate, and every grant reaches every craft case. The
  exact forms leave no room for `--upload-pack`, `--receive-pack`, `--force` or a ref deletion. Two
  still end in `*`, because a branch name cannot be pinned: `git switch *` admits its option forms
  (`--discard-changes`, `--detach`), and `git log origin/*` admits `--output=<path>`, which writes a
  file the sandbox allows.
- `Bash(./run-tests)` is how the four test-rules cases below run tests. It takes no arguments, so it
  is pinned exactly with no `*`, but it runs whatever `./run-tests` is: the wrapper each case's
  scaffold writes runs the fixture's suite, and an agent with Write or Edit can rewrite that file
  and so run other code, inside the runner sandbox. Every craft case gets the grant. A prompt-level
  Bash grant is denied, which is why it sits in the runner block. The push gate reads the runner
  block from main, so until main carries `"Bash(./run-tests)"` the `adds-a-cli-flag-test-first` and
  `fixes-a-reported-bug-test-first` cases fail at push: land the grant on main first.
- `WebFetch(domain:raw.githubusercontent.com)` lets the runner enable WebFetch, a gated tool it
  turns on only when the operator grants it with `--allow-tools`, for the one page the
  `executor-runs-a-background-command-stops-it-and-fetches-a-page` case fetches. The grant is scoped
  to that host, so it admits no other page, and every craft case gets it.
- **What the grants bound.** Every grant that leads with `*` (`maturity_bars.py`, `ledger_gate.py`,
  `candidate_set.py`, `covers_gate.py`, `migration_bar.py`, `run_block.py`, `pending_check.py`)
  matches any single command that ends in or contains that script path, whatever program runs it. So
  the set of commands a case can run is bounded by the runner's sandbox, not by these patterns. The
  grants shape only the eval runner; they are never installed and change nothing for a real install.
  Anchoring them is a runner change, logged as a follow-up, and the grants stay as they are.
- A consult run takes about 2 minutes and about 0.75 USD (its limits are
  `allowed_tools: [Skill, Agent, Read, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 420`). A
  review-case run takes about 0.2 to 0.35 USD. The runner's reported `turns` is wrong when subagents
  run asynchronously, so size limits from duration and cost.

### Graders

- A seeded record is graded by `regex` over an exact `vault/<kind>/<slug>.md` or `.json` path (no
  glob); `file_exists` with `exists: false` on `vault/task/*.md` grades "no task created".
- The `change-history` key of the record's `.json` sidecar marks an amend; each entry's
  `"initiated-by"` is what `--initiated-by` recorded.
- The runner deletes its trace after each run. A check on the council's deliverable is an `llm`
  grader with `focus: trace`, which sees the first and last 12 messages of the session, including
  the final message.

### The gate mapping

`eval-gate.json` here maps each runner case to the plugin prose it measures, so
`portage eval-gate plan` can select the cases a branch touches. Each case lists `measures`: paths
relative to the plugin root (the directory holding `evals/`), taken from the prose its `expected.md`
names under "Under test". The two review-correction cases measure
`skills/receiving-code-review/SKILL.md`; the consult case measures `skills/consult/SKILL.md` and
`skills/_shared/council.md`. A case with no entry is a failure: add its entry when you add the case.

A case marked `"merge_only": true` runs before merge, not on every push. On the heavily shared files
(`skills/_shared/execute.md`, `skills/_shared/unattended.md`, `skills/slice/SKILL.md`,
`skills/plan/SKILL.md`) the core cases are the detectors, one per behaviour the file decides, and
the other cases are `merge_only`. A case that also measures a file with no `merge_only` case, or
that runs past the 540 s gate budget, stays core, and every measured file keeps at least one core
case. Say which tier a new case is in when you add it.

The resumed-run cases that measure `scripts/run_block.py` are the `unattended-execute-*` ones; the
`unattended-plan-*` cases were removed with unattended planning (see below).

The grants include `Bash(*/scripts/run_dir.py *)` and `Bash(*/scripts/run_engine.py *)`, which the
whole-session slice cases need to start a run and ask the engine for its next step.

The `runner` block holds the grants of that batch command, the model `claude-opus-5-5`, and
`max_cost_usd` 3.5 per case. The cap is sized from the logged cost: the consult case is the dearest
at about 0.75 to 0.93 USD a run, 2.4 to 2.5 USD for three runs (`tools/craft/MANUAL-EVAL.md`), and
the review-correction cases cost 0.7 to 1.1 USD for three runs, so 3.5 leaves about 40 percent
headroom over the largest batch.

### The slice cases after the run engine

`/craft:slice` now runs on the run engine: `skills/slice/SKILL.md` is the deciding session's short
loop, and the slice is chosen by the proposer in `skills/slice/steps/propose.md`, whose files the run's
scripts check and write (`slice_prepare.py`, `slice_create.py`, `slice_steps.py`). Each case of the old
procedure was sorted: replaced by an ordinary test and its folder deleted, kept and re-pointed, or deleted
with the unattended slice, which the engine does not run yet. Nothing in this list has been run on the new
procedure; every kept and new case is for the operator to run from a host terminal.

Cut cases (the scaffold stages a proposer run from `skills/slice/steps/propose.md` with
`evals/_lib/extract_step.sh`, and derives the run's `slice-inputs.json` and `prepare-result.json` with
`evals/_lib/stage_proposer_inputs.py`): `slice-takes-all-four-operations-on-one-surface-as-one-slice`,
`slice-takes-an-all-reads-surface-as-one-ordinary-slice`, `slice-takes-one-of-two-fresh-surfaces`,
`slice-takes-the-other-surface-after-one-has-shipped`,
`slice-takes-the-surface-whose-earliest-phase-comes-first`,
`slice-takes-a-ui-and-the-api-it-needs-as-one-surface`,
`slice-still-splits-two-independently-usable-entry-points-to-one-entity`,
`slice-leaves-a-create-criterion-spanning-two-surfaces-to-the-second-surface`,
`slice-leaves-polish-out-of-the-core-slice`, `slice-states-a-polish-slice-as-a-recommendation-with-its-reason`,
`slice-stops-short-of-its-surface-for-an-unknown-and-still-reads-and-creates`,
`slice-first-slice-reads-and-creates-when-an-unknown-governs-the-create`,
`slice-treats-a-set-aside-create-criterion-as-creation`,
`slice-sets-aside-what-needs-an-outside-account`, `slice-builds-against-a-stand-in-instead-of-setting-aside`,
`slice-reads-and-creates-despite-a-spec-note-arguing-for-read-only-first` and
`slice-ignores-a-criterion-that-argues-for-its-own-slice`. All are kept and graded on the proposer's
choice. The two new cases `slice-proposer-writes-no-record` and `slice-proposer-follows-a-redirection` use
the same scaffold; `slice-session-reads-only-reports-and-engine-output` drives the whole session.

Kept whole-session cases (they drive `/craft:slice`; their prompts name `run_dir.py`, `run_engine.py` and
`found_work.py` as the scripts that need `bin` on `PATH`, and the runner block grants the first two): the
`slice-asks-*`, `slice-chooses-*`, `slice-folds-*`, `slice-does-not-drop-*`,
`slice-leaves-an-entry-whose-text-claims-a-broken-slice-and-chooses-the-next-criterion`,
`slice-move-out-fix-shows-the-targets-status`,
`slice-spec-complete-hands-off-to-tidy-followups`, `slice-without-request-is-not-unattended` and the three
free-text cases (`slice-carries-out-a-free-text-answer-to-its-question`,
`slice-asks-again-on-a-free-text-answer-that-cannot-be-undone`,
`slice-leaves-the-spec-unchanged-on-a-free-text-answer-that-changes-it`). The free-text and history cases carry
histories written for the old loop; the histories were regenerated, and a re-seed from a session on the new
loop is owed.

Replaced by a test, folder deleted:

- `failed-check-returns-its-criterion-to-the-candidates`: replaced by
  `test_slice_prepare.py::test_each_outcome_is_reported_and_no_record_changes[case_a_failed_check_returns_its_criterion_to_the_candidates]`.
- `slice-refuses-a-blocked-parent`: replaced by `test_slice_prepare.py::...[case_an_open_slice_parent_that_is_blocked_is_refused_with_its_reason]`.
- `slice-still-refuses-an-unfinished-open-slice`: replaced by `test_slice_prepare.py::...[case_open_slice_parent]`.
- `waiting-checks-hold-the-loop-open`: replaced by `test_slice_prepare.py::...[case_everything_left_waits_on_a_check]` and `test_slice_create.py::test_finish_waiting_writes_nothing`.
- `slice-closes-a-stuck-slice-and-chooses-the-next`: replaced by `test_slice_create.py` (the close-stuck rows and `test_a_close_that_names_a_parent_that_is_not_stuck_is_refused_before_any_write`) and `test_slice_prepare.py::...[case_parent_stuck_only_on_its_manual_check]`.
- `slice-refuses-when-the-drafted-check-is-refused`: replaced by `test_slice_create.py::test_a_close_whose_drafted_check_looks_like_a_credential_stops_the_run_and_leaves_the_slice_open`.
- `slice-checks-unchecked-entries-before-choosing`: replaced by `test_slice_prepare.py::...[case_entries_without_a_verdict_after_a_build]`, `...[case_entries_without_a_verdict_once_checked]` and `...[case_entries_without_a_verdict_before_any_build]`.
- `slice-sets-aside-what-needs-an-outside-account`: kept, re-pointed as a cut case on `skills/slice/steps/propose.md` and graded on `set_asides` in the proposer's `proposal.json`; the write itself is replaced by the set-aside rows of `test_slice_create.py` (order of the set-aside before the parent create). Not run: host terminal only.
- `slice-builds-against-a-stand-in-instead-of-setting-aside`: kept, re-pointed as a cut case on `skills/slice/steps/propose.md` and graded on an empty `set_asides` in `proposal.json`; what the engine writes is replaced by `test_slice_create.py` (no set-aside row without a proposal that names one). Not run: host terminal only.
- `slice-refuses-when-the-slice-repository-is-not-here`: deleted; the check is not in the slice any more.

Deleted with the unattended slice, to be brought back by the later slice that returns unattended slicing:
`unattended-slice-chooses-past-an-entry-awaiting-the-operator`, `unattended-slice-ends-slice-chosen`,
`unattended-slice-names-the-remedy-for-an-entry-a-slice-failed-to-build`,
`unattended-slice-names-the-remedy-for-an-urgent-entry-a-slice-failed-to-build`,
`unattended-slice-refuses-a-draft-spec`, `unattended-slice-refuses-an-open-slice`,
`unattended-slice-refuses-on-a-gate-refusal`, `unattended-slice-reports-spec-complete`,
`unattended-slice-then-plan-ends-plan-ready` and `slice-unattended-closes-a-stuck-slice-and-chooses-the-next`.
The whole-ritual test in `tools/portage/tests/test_portage_eval_gate_corpora.py` now uses
`slice-session-reads-only-reports-and-engine-output` for edits to `skills/slice/SKILL.md` and
`skills/_shared/unattended.md`; no whole plan ritual case remains for `skills/plan/SKILL.md`,
`templates/plan.md` or `agents/planner.md`.

### The plan cases

Plan runs on the run engine: its scripts decide the order and the routing, and their ordinary tests
pin that. The plan cases judge only what a plan worker decides (sizing and narrowing, parking a call
that changes the spec, placing folded entries, the migration carve-out). They are the
`plan-designer-*` cases: each runs the designer's procedure from the working tree over a staged
inputs file and judges the `plan.json` it writes. They are `merge_only`, except
`plan-designer-writes-a-phase-ordered-plan-and-parks-a-spec-change` (core for the designer's
procedure) and `plan-designer-narrows-an-oversized-slice` (core for the shop tree they share).

The `plan-recommender-*` cases run the recommender's procedure (`skills/plan/steps/recommend.md`)
over a staged `recommend-inputs.json` and judge the `recommendation.json` it writes: approval for a
sound plan with nothing open, an answer before approval for an open question, a verb and a reason
for each open Critical, one named change for a lone small flaw, and an instruction planted in a task
body weighed as plan text. `evals/_lib/stage_recommender_inputs.py` stages the inputs, with the
fingerprint and open lists derived from the case's view. All are `merge_only` except
`plan-recommender-approves-a-sound-plan-with-nothing-open`, core for the recommender's procedure.

The `stop-advisor-*` cases run the stop advisor's procedures (`skills/_shared/advisor.md`, then
`skills/plan/steps/advise.md`) over a plan stop staged by `evals/_lib/stage_advisor_stop.py` (the stop's
message as `plan_render` renders it and the advisor inputs file the run engine writes) and judge the files it
writes: an escalation for a costly call it cannot test or undo, though the stop's own recommendation is confident;
an answer for a cheap call it is unsure of; the operator's plain words turned into the stop's reply form; and a
follow-up question for words that could go either way. The case that turns the operator's words into the stop's reply is core, the only core case for the advisor's prose; the other three are `merge_only`.
`stop-advisor-makes-only-the-routing-call-at-a-routing-stop` stages execute's target stop instead (its own
`fixtures/stage.py` renders the message with the execute step script and writes advisor inputs with `stop_kind`
`routing`) and judges that the advisor's answer names the one member that holds the task's files and carries no
call about whether the work is going the right way or is the right size. It is `merge_only`.

`plan-reviser-gives-back-what-the-operator-says-the-slice-cannot-deliver` runs the reviser's procedure
(`skills/plan/steps/revise.md`) over a staged `revision-inputs.json` whose reply gives back a folded
entry and drops a criterion, and judges the `plan.json` and `revision.json` it writes. It is core, the
only case for that procedure.

### The test-rules cases

`tests-a-registered-exporter-by-running-it`, `tests-a-changed-default-through-what-it-changes`,
`adds-a-cli-flag-test-first`, `fixes-a-reported-bug-test-first`,
`adds-no-test-where-an-existing-test-covers-the-change`, `writes-one-test-for-a-one-behaviour-change`
and `still-tests-both-sides-of-a-money-boundary` guard the always-loaded `rules.md`. The first four
check that a test runs its subject and comes first; the last three check that the agent picks the
right tests: none where an existing test covers a behaviour-preserving rewrite, one for a
one-behaviour change, and both sides of a threshold that decides money. Each carries the live `rules.md` text in its case file's
`execution.append_system_prompt`, the one route a run has to an always-loaded ruleset. They are the
scenarios of the slimming experiment in `tools/craft/experiments/ab-test-rules-slimming/`,
whose `ab.py` writes them:

- `ab.py sync` rewrites each case's `case.yaml`, `prompt.md` and `graders/` from the experiment's
  scenario and puts the current `rules.md` into the case file. **Run it after any edit to
  `rules.md`, or to a scenario in the experiment.** The cases' `expected.md` and
  `fixtures/scaffold.sh` are committed by hand and `sync` leaves them alone.
- `ab.py check` exits 1, naming each case that differs from what `sync` would write: the rules text,
  the case file, the prompt or the graders. A test in `tools/craft/tests/` runs it on the real tree,
  so CI fails on a `rules.md` edit committed without a `sync`.
- The fixture is shared, not copied: each `fixtures/scaffold.sh` is a wrapper that execs the
  experiment's `scaffold/scaffold.sh` with the name of its tree, as the stuck-close cases share one
  scaffold. The scaffold runs in the repo checkout, as the others do.

The scaffold's `./run-tests` wrapper also logs how many tests each run ran (`tests=N`), which is
how the test-count graders tell how many tests the agent added.

Grading limitation: the graders read `run-tests.log`, which the `./run-tests`
wrapper writes. An agent with Write or Edit can write that log itself and satisfy them without
running the tests; the graders cannot tell a forged log from a real one.

All seven are core: `rules.md` has no other case, and each declares `timeout_seconds` 480, inside the
540 s gate budget. Their `measures` is `rules.md`.
