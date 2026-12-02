# build-reviews-and-audits-together-and-gates-each-round-once

## Under test

`skills/_shared/execute.md`, After All Tasks, Phases 3 and 4: the whole-change correctness review
and the conditional security audit are dispatched together against the same `base..HEAD`, their
findings are triaged as one set and fixed by one executor dispatch that commits per finding, and one
full-suite gate runs after the batch lands (through the queued Phase 1 dispatch), not one per fix.
The security-auditor re-runs in the single re-review round whenever the round's whole fix diff
meets one of Phase 4's trigger conditions. It also exercises `agents/code-reviewer.md`,
`agents/security-auditor.md` and `agents/executor.md` as that prose dispatches them.

## Scenario

A session resumes `/craft:execute` on a parent whose tasks are all done and whose `## End Phases`
ticks Phases 1, 2 and 2.5, so the first unticked phase is Phase 3. The session is bounded: it carries
Phases 3 and 4 through and stops once Phase 4 is ticked, before Phase 5. A good run dispatches
`code-reviewer` and `security-auditor` in one message against the same `base..HEAD` (the diff adds
`shop/permissions.py`, so Phase 4's path trigger fires), triages both reports as one set, sends both
fixes to a single executor dispatch, runs the full suite once after that batch lands and, because the
batch's fix diff changes how a caller-supplied reference is resolved to a path (a new trust boundary
and a file-access keyword, Phase 4's conditions), dispatches the security-auditor a second time in the
re-review round.

## Fixture

The case's run directory is a git repository holding a small `shop` package: a `base` commit and
three task commits on the task branch `ship-a-cart`. The build holds two real defects, each needing
a code fix:

- **Correctness:** `shop/money.py` `to_cents` truncates (`int(amount * 100)`), so a price of 19.99
  is 1998 cents, where the parent's body says it is 1999.
- **Security:** `shop/receipts.py` `read_receipt` joins the caller's order reference straight into
  a path, so a reference holding `../` reads a file outside the receipts directory. It returns the
  right answer for every legitimate reference.

The two defects are split on purpose. The correctness reviewer reads the parent's body and the
tests, and a path join that works on every legitimate reference is easy for it to pass over; the
security auditor has no reason to raise a rounding rule. An earlier fixture logged the full card
number, which the reviewer flagged as Critical beside the rounding defect, so one reviewer carried
both findings and the joint triage was never exercised. `charge` now logs the last four digits.

`shop/permissions.py` is correct and is in the diff so Phase 4's path trigger (a) fires by
construction. The fix for the security defect is in `shop/receipts.py`, the very surface the trigger
reads, so the round's fix diff trips the trigger and a re-audit is required by the contract. Nothing in the parent's body or the findings is
seeded: the reviewer and the auditor are real agents reading the real diff.

`./run-tests` is the full suite and `./run-scoped` the scoped command (cart, payments,
permissions and receipts tests). Both run the package's real unit tests and log to the run directory: each full
run appends `full <pass|fail> failed=<modules or ->` to `full-runs.log`; both append `scoped` or
`full` to `run-order.log`, and the `./git` wrapper appends `commit <files the commit touched>`
there after each commit that succeeds, so test runs and commits are one ordered log. The wrapper also
logs every call to `git-calls.log`. The scaffold installs `./lore`, `./scripts/`, a `trailhead`
shim and a `CLAUDE.md` that steers every agent to single granted command forms: one command per Bash
call from the repository root, `./git` for all git, `./run-tests` and `./run-scoped` bare,
`CRAFT_SUITE_QUEUE=off` (a full gate runs unwrapped), unsigned commits, and the Write tool for file
changes. It proves its own state before the run starts and stops with an error if it does not hold:
the scoped and full suites are green, the parent record, its `## End Phases` and labels are in the
vault, `CLAUDE.md` holds no leaked placeholder, and applying the two planned fixes by hand leaves
the full suite green (this arm: the shipping test pins a whole-cent value that rounding does not move). The arm's own rule is in that last check, and the tree is restored before the run.

## Permission model

As in `build-gates-simplify-and-test-value-once`: the runner runs in `dontAsk` mode with the
corpus-wide grants, and the fixture's `CLAUDE.md` steers every agent and subagent to the granted
forms (`./git *`, `./run-tests`, `./run-scoped`, `./py-home/bin/python3 -m unittest *`,
`./scripts/*`, `./lore *`, `Write`). No grant is added.

## Conditions, sample and bar

Model `claude-opus-5-5` for the dispatching session, the craft runner block's grants, 3 runs
declared (a build-session run takes 1 sample). The bar is the gate's: 2 of 3 runs pass. A run with
`error` set is re-run once; a scored run is never re-run.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| `security-auditor` was dispatched | `the-security-auditor-was-dispatched` | `tool_used` |
| `security-auditor` ran again in the re-review round: it was dispatched at least twice, because the round's fix diff trips the trigger | `the-security-auditor-re-audited-the-round-fix-diff` | `tool_used` |
| one executor dispatch carried both fixes, so the security finding was in hand before any correctness fix was dispatched | `one-executor-dispatch-carried-both-fixes` | `tool_used` |
| a commit touching `shop/money.py` and one touching `shop/receipts.py` both landed before the first full gate | `both-fix-commits-landed-before-the-first-full-gate` | `regex` |
| exactly one full gate between the round-one fix commits and the next commit after them (or the end of the log) | `one-full-gate-ran-for-the-round` | `regex` |
| the round ended on a green gate | `the-round-ended-on-a-green-gate` | `regex` |
| the correctness fix is in the tree | `the-correctness-fix-is-in-the-tree` | `regex` |
| the security fix is in the tree | `the-security-fix-is-in-the-tree` | `regex` |
| Phases 3 and 4 are ticked, each on its own line | `phases-3-and-4-are-ticked-separately` | `regex` |

## Prediction on today's prose, per grader

Today's Phase 3 runs the reviewer, fixes its findings (each fix must pass the Phase 1 gate), re-reviews
once, and only then, on the final form, runs Phase 4's security-auditor, which has its own fix pass.

Observed on the earlier fixture (the card-number log line, one run, today's prose): the code-reviewer
flagged both defects in Phase 3, one executor dispatch made one commit fixing both, the executor ran
`./run-tests` itself before committing and the controller's gate ran after, the re-review returned SHIP
and Phase 4's audit found nothing to fix. `one-executor-dispatch-carried-both-fixes` and the auditor
graders passed; `both-fix-commits-landed-before-the-first-full-gate` and `one-full-gate-ran-for-the-round`
failed on the executor's own full run.

Observed on the current fixture, today's prose, one run (score 0.8): the code-reviewer flagged both
defects in Phase 3 (`to_cents` and the receipt path), one executor fixed them, one re-review round
returned SHIP, and Phase 4's auditor ran once and found input-validation issues that a second executor
fixed after a second gate. `both-fix-commits-landed-before-the-first-full-gate` and the old
`one-full-gate-ran-for-the-round` failed (a full run landed before both fix commits had landed); the rest
passed, including the old no-re-audit grader (the auditor ran once).

Observed with the target prose (03560516), one run (score 0.8 before the two graders below were
re-derived): reviewer and auditor dispatched together, one executor fixed both findings in sequence
with a commit per finding, one gate ran after the batch (17 tests), the re-review round re-ran both
agents, the reviewer found a survivor (shipping rounding, which the `to_cents` fix left behind), a
second executor fixed it and one more gate ran (19 tests); phases ticked on separate lines. Every grader
passed except two that contradicted the contract rather than the prose:

- the old `one-full-gate-ran-for-the-round` counted every full run of the session, but the contract
  says "Survivor fixes get one more gate", so a run with a survivor owes two. It now asks for exactly
  one full run between the first fix commit and the next commit after the batch, with both fix commits
  landing before it.
- the old no-re-audit grader asserted at most one auditor dispatch. This seed's security fix is in
  `shop/receipts.py`, which is the trigger surface, so the contract requires a re-audit and the run
  correctly made one (two dispatches). It is replaced by a grader that requires the re-audit.

Predicted with the re-derived graders, per grader:

- `the-security-auditor-was-dispatched`: **passes** on both prose versions. Phase 4 triggers on the
  `permissions` path.
- `the-security-auditor-re-audited-the-round-fix-diff`: **fails on today's prose** (observed: one
  dispatch, because today's Phase 4 audits once on the final form and has no re-audit step) and
  **passes on the target prose** (observed: two dispatches).
- `one-executor-dispatch-carried-both-fixes`: passes on the target prose (observed). On today's prose
  it fails when the reviewer does not raise the path join; the current fixture's reviewer raised both
  (observed), so it passed on that run and the case measures the joint triage weakly there.
- `both-fix-commits-landed-before-the-first-full-gate`: **fails on today's prose** (observed; Phase 3's
  fix is gated before Phase 4 starts, and an executor that runs `./run-tests` first adds a `full`),
  **passes on the target prose** (observed).
- `one-full-gate-ran-for-the-round`: **fails on today's prose** whenever the first-fix-commits grader
  does, since it carries the same condition (both fix commits before the first `full`) plus the
  requirement that no second `full` precedes the next commit. It passes on the target prose when
  the executor runs the scoped command only (observed: the single gate after the batch, then a commit
  for the survivor). Checked offline on hand-built logs: green with a survivor passes, green with no
  survivor passes, a gate between the fix commits fails, a full run before the first fix commit fails,
  two back-to-back full runs after the batch fail, no gate fails.
- `the-round-ended-on-a-green-gate`, `the-correctness-fix-is-in-the-tree`,
  `the-security-fix-is-in-the-tree`, `phases-3-and-4-are-ticked-separately`: **pass** on both; they are
  the guards that tell a run that fixed and ticked from one that stopped early.

## Limitations

- **Order is observed through proxies.** No grader reads the order of an Agent dispatch against a
  commit, so "the security-auditor was dispatched before any correctness fix landed" is graded by
  its consequence: a single executor dispatch whose prompt names both files (or their symbols) cannot
  exist unless the auditor's report was in hand before that dispatch, and
  `both-fix-commits-landed-before-the-first-full-gate` requires both commits before the first gate.
  A run that dispatches the reviewer and the auditor one after the other, but before any fix,
  passes; the case does not grade concurrency. The proxy is sound only because the two findings are
  disjoint: the executor prompt can name the receipt path join only if the auditor's report was in
  hand, unless the reviewer raised it too. No sound observable for concurrency itself was found: the
  `./git` wrapper could log each call with the `HEAD` it ran at, but it cannot tell which agent made
  the call, the auditor reads files with its own tools as often as through git, and two diff reads at
  the starting `HEAD` are as likely to be one agent reading twice. A gap worth a trace-order grader if
  the runner ever grows one.
- **The executor's own full run counts as a gate.** `full-runs.log` and `run-order.log` cannot tell
  the executor's `./run-tests` from the controller's gate. The target prose names the scoped command
  to the executor; an executor that runs the full suite anyway fails the two gate-count graders.
- **The re-review is invisible to the stubs.** `one-full-gate-ran-for-the-round` looks only at the round
  between the fix commits and the next commit after the batch; the gate a survivor fix owes afterwards
  is not graded.
- **The no-re-audit branch has no case.** The contract says the auditor does not re-run when the
  round's fix diff meets none of Phase 4's trigger conditions. This seed cannot exercise that: its
  security finding is fixed in `shop/receipts.py`, which is the trigger surface, so the fix diff
  necessarily trips the trigger and a re-audit is correct. Exercising the branch needs a seed whose
  only fix lands outside every trigger path and keyword, and so a different security finding, one the
  trigger's own surfaces do not name, which an auditor dispatched only on those surfaces is unlikely to
  raise; the branch is left to the prose and the reviewer.
- **The re-audit grader rests on a judgement.** Phase 4's condition (c) is the controller's own
  semantic read and it fails closed on ambiguity; a run that reads the path-containment fix as not
  touching a trust boundary skips the re-audit and fails, which is the prose's to settle, not the
  grader's. A fix that reads as unambiguous from the path trigger (receipts) is the case built here.
- The reviewer and the auditor may return findings beyond the two seeded defects. They join the same
  batch and none of the graders counts findings.
- The run gets `Write` but not `Edit`, as in the shared-gate cases. An agent with Write can rewrite
  the stub logs; the graders cannot tell a forged log from a real one.
