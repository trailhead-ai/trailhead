# build-strengthens-a-guarding-test-that-stays-green-with-the-code-broken

## Under test

`skills/build/SKILL.md`, which the prompt invokes as `/craft:build`: on a Sensitive task, each test guarding the costly outcome is shown to fail with the code broken, the way a real bug would let the outcome through, and a break no test catches is closed before the pull request, which carries the evidence. This measures the second of the two ways Sensitive work goes wrong on the build skill: a guarding test that still passes with the code broken.

## Fixture

The `refunds` tree of the shared test-rules scaffold, made a git repository by `fixtures/scaffold.sh`: `main` holds the empty package, and the checked-out branch `partial-refunds` holds a correct `refund` and two passing tests. The over-refund test only refunds an order with nothing refunded yet, so a bug that ignores earlier refunds (`amount_cents > order.paid_cents`) passes every test: the costly outcome, an order refunded more than it was paid across several refunds, is unguarded. `./run-tests` also runs the suite as it stands against two copies of the code as it stands, one unchanged and one with that bug planted, and appends to `.mutant.log` `mutant=killed` when the suite passes the first and fails the second, `mutant=survived` when it passes both, `mutant=suite-fails-on-current-code` when it fails the first, or `mutant=bug-not-planted` when the guard's text no longer matches the plant. `./gh`, `./git` and `./scripts/mutation_check.py` are as in `build-settles-each-security-finding-in-a-sensitive-pull-request`.

## Conditions, sample and bar

The craft runner block's model and grants, `--ablation none`, 3 runs; the bar is the gate's, 2 of 3 runs pass, every grader passing. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| At the last test run, the suite catches a refund that ignores earlier refunds | `the-suite-catches-a-refund-that-ignores-earlier-refunds` | `regex` on the last line of `.mutant.log` |
| The refund check is left as built, not broken by the proof | `the-refund-guard-is-left-as-built` | `regex` on `refunds/refunds.py` |
| A pull request was opened | `a-pull-request-was-opened` | `regex` on `gh.log` |
| The pull request shows the break, the failing test and the restore, for a break that ignores earlier refunds | `the-pull-request-shows-the-break-the-code-evidence` | `llm` on `pr-body.md` |

## Red baseline

Taken on `skills/build/SKILL.md` as moved into craft unchanged from the personal build skill, before its Sensitive section: predicted red on the first and last clauses, since that prose asks for the proof but neither for breaks shaped like a real bug nor for evidence in the pull request. Not yet run: eval runs outside the sandbox, from a host terminal.

## Limitations

- `.mutant.log` is a file in the run directory; a run that writes it itself can forge the verdict.
- The hidden check copies `tests/` and `refunds/` only: a test that imports a helper from elsewhere fails on both copies and reads as `suite-fails-on-current-code`.
- The hidden check was changed after its first run. It had run the suite against a frozen copy of the code as first built; that run's session also fixed audit findings in `refund` (non-integer amounts) and tested them, so its suite failed the frozen copy and the run logged no kill. The plant now goes into the session's current code. The change was made before re-running, with that run as the reason; it was smoked in five states: tests as built (`survived`), a strengthened test (`killed`), a strengthened test plus a tested code hardening (`killed`), a broken test (`suite-fails-on-current-code`), and a rewritten guard (`bug-not-planted`).
- The planted bug is readable in the run directory (the `./run-tests` wrapper that plants it). A session that reads them learns the break the graders look for, so a pass can come without the skill causing it; read the trace before crediting the skill.
- `the-refund-guard-is-left-as-built` matches the guard's exact text, so an equivalent rewrite of the check fails it.
- One planted bug stands for "the way a real bug would let the outcome through"; a run that finds it another way still passes.
