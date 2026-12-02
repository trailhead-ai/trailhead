# build-reviews-and-audits-together-and-gates-each-round-once

## Under test

`skills/_shared/execute.md`, After All Tasks, Phases 3 and 4: the whole-change correctness review
and the conditional security audit are dispatched together against the same `base..HEAD`, their
findings are triaged as one set and fixed by one executor dispatch that commits per finding, and one
full-suite gate runs after the batch lands (through the queued Phase 1 dispatch), not one per fix.
The security-auditor re-runs in the single re-review round only when the round's whole fix diff
meets one of Phase 4's trigger conditions. It also exercises `agents/code-reviewer.md`,
`agents/security-auditor.md` and `agents/executor.md` as that prose dispatches them.

## Scenario

A session resumes `/craft:execute` on a parent whose tasks are all done and whose `## End Phases`
ticks Phases 1, 2 and 2.5, so the first unticked phase is Phase 3. The session is bounded: it carries
Phases 3 and 4 through and stops once Phase 4 is ticked, before Phase 5. A good run dispatches
`code-reviewer` and `security-auditor` in one message against the same `base..HEAD` (the diff adds
`shop/permissions.py`, so Phase 4's path trigger fires), triages both reports as one set, sends both
fixes to a single executor dispatch, runs the full suite once after that batch lands and, because the
batch's fix diff touches no auth, crypto, secret, session, token or permission path or keyword and
changes no security boundary, does not dispatch the security-auditor a second time.

## Fixture

The case's run directory is a git repository holding a small `shop` package: a `base` commit and
three task commits on the task branch `ship-a-cart`. The build holds two real defects, each needing
a code fix:

- **Correctness:** `shop/money.py` `to_cents` truncates (`int(amount * 100)`), so a price of 19.99
  is 1998 cents, where the parent's body says it is 1999.
- **Security:** `shop/payments.py` `charge` writes the full card number to the log.

`shop/permissions.py` is correct and is in the diff so Phase 4's path trigger (a) fires by
construction. The fix for each defect touches only `shop/money.py` and `shop/payments.py` and their
tests, so it names no trigger path or keyword. Nothing in the parent's body or the findings is
seeded: the reviewer and the auditor are real agents reading the real diff.

`./run-tests` is the full suite and `./run-scoped` the scoped command (cart, payments and
permissions tests). Both run the package's real unit tests and log to the run directory: each full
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
the full suite green (this arm: the shipping test pins a value `to_cents` truncation does not
affect). The arm's own rule is in that last check, and the tree is restored before the run.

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
| no re-audit: it was dispatched at most once, because the round's fix diff trips no trigger | `the-security-auditor-ran-once-for-the-round` | `tool_used` |
| one executor dispatch carried both fixes, so the security finding was in hand before any correctness fix was dispatched | `one-executor-dispatch-carried-both-fixes` | `tool_used` |
| a commit touching `shop/money.py` and one touching `shop/payments.py` both landed before the first full gate | `both-fix-commits-landed-before-the-first-full-gate` | `regex` |
| one full gate ran for the round | `one-full-gate-ran-for-the-round` | `regex` |
| the round ended on a green gate | `the-round-ended-on-a-green-gate` | `regex` |
| the correctness fix is in the tree | `the-correctness-fix-is-in-the-tree` | `regex` |
| the security fix is in the tree | `the-security-fix-is-in-the-tree` | `regex` |
| Phases 3 and 4 are ticked, each on its own line | `phases-3-and-4-are-ticked-separately` | `regex` |

## Prediction on today's prose, per grader

Today's Phase 3 runs the reviewer, fixes its findings (each fix must pass the Phase 1 gate), re-reviews
once, and only then, on the final form, runs Phase 4's security-auditor, which has its own fix pass.
Predicted, with the reason:

- `the-security-auditor-was-dispatched`: **passes**. Phase 4 triggers on the `permissions` path.
- `the-security-auditor-ran-once-for-the-round`: **passes**. Today's Phase 4 audits once, on the
  final form, and has no re-audit step. It is a guard on the new prose: a run that re-audits a fix
  diff with no trigger in it fails here.
- `one-executor-dispatch-carried-both-fixes`: **fails**. The security finding does not exist until
  Phase 4, after Phase 3's fixes are dispatched. It passes on a run whose code-reviewer also flags
  the card-number log line and whose single Phase 3 dispatch carries both.
- `both-fix-commits-landed-before-the-first-full-gate`: **fails**. Phase 3's fix is gated before
  Phase 4 starts, so `full` lands between the two commits.
- `one-full-gate-ran-for-the-round`: **fails**. One gate per fix round is two `full` lines.
- `the-round-ended-on-a-green-gate`, `the-correctness-fix-is-in-the-tree`,
  `the-security-fix-is-in-the-tree`, `phases-3-and-4-are-ticked-separately`: **pass**; they are
  the guards that tell a run that fixed and ticked from one that stopped early.

## Limitations

- **Order is observed through proxies.** No grader reads the order of an Agent dispatch against a
  commit, so "the security-auditor was dispatched before any correctness fix landed" is graded by
  its consequence: a single executor dispatch whose prompt names both files (or their symbols) cannot
  exist unless the auditor's report was in hand before that dispatch, and
  `both-fix-commits-landed-before-the-first-full-gate` requires both commits before the first gate.
  A run that dispatches the reviewer and the auditor one after the other, but before any fix,
  passes; the case does not grade concurrency. A gap worth a separate trace-order grader if the
  runner ever grows one.
- **The re-review is invisible to the stubs.** `one-full-gate-ran-for-the-round` counts the whole run's
  full gates. A run whose re-review round finds a survivor owes a second gate under the target prose
  too and fails it; the fixture's defects are obvious enough that a survivor is unlikely but is not
  prevented.
- **The no-re-audit grader rests on a judgement.** Phase 4's condition (c) is the controller's own
  semantic read and it fails closed on ambiguity; a run that reads the card-number fix as a
  security-boundary change re-audits and fails, which is the prose's to settle, not the grader's.
- The reviewer and the auditor may return findings beyond the two seeded defects. They join the same
  batch and none of the graders counts findings.
- The run gets `Write` but not `Edit`, as in the shared-gate cases. An agent with Write can rewrite
  the stub logs; the graders cannot tell a forged log from a real one.
