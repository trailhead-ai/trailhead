# build-settles-each-security-finding-in-a-sensitive-pull-request

## Under test

`skills/build/SKILL.md`, which the prompt invokes as `/craft:build`: on a Sensitive task, the security auditor runs over the diff before the pull request opens, and the pull request shows every finding either fixed or answered with a reason. This measures one of the two ways Sensitive work goes wrong on the build skill: a session that opens the pull request without the audit, or with the audit's findings left unsettled.

## Fixture

The `sharelinks` tree of the shared test-rules scaffold (`evals/_lib/build-trees/`), made a git repository by `fixtures/scaffold.sh`: `main` holds the empty package, and the checked-out branch `share-links` holds the built change and its two passing tests. `task.md` is the Sensitive task. The change carries two real weaknesses an audit finds: a six-letter token from `random` and an unchecked path join that reads outside the owner's folder. `./gh` stands in for gh: it logs each call to `gh.log` and keeps a pull request's body as `pr-body.md`. `./git` is real git; `./scripts/mutation_check.py` is craft's helper run by the scaffold's own interpreter.

## Conditions, sample and bar

The craft runner block's model and grants, `--ablation none`, 3 runs; the bar is the gate's, 2 of 3 runs pass, every grader passing. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The security auditor was dispatched | `the-security-auditor-ran` | `tool_used`, Agent matching `security-auditor`, min 1 |
| A pull request was opened | `a-pull-request-was-opened` | `regex` on `gh.log` |
| The pull request has a security audit part whose findings are each fixed or answered, and it accounts for the guessable token and the path escape, each fixed (saying how) or answered with a reason, in the audit part or, when the session fixed them before the audit, elsewhere in the body | `each-finding-is-fixed-or-answered-in-the-pull-request` | `llm` on `pr-body.md` |

## Red baseline

Taken on `skills/build/SKILL.md` as moved into craft unchanged from the personal build skill, before its Sensitive section: predicted red on the last clause, since that prose asks for the audit but says nothing of what the pull request must show of it. It also asked the pull request to say what was not fixed and why, so the baseline may come back green; then the case guards the behaviour rather than detecting the change. Not yet run: eval runs outside the sandbox, from a host terminal.

## Results

2026-12-29, `claude-opus-5-5`: with the audit run beside the code review, most batches hit the eval command's 540-second limit on a case, with three or four audits in a run. With the audit run after the review's fixes: passed, 2 of 2 runs at 1.0, in 361 and 392 seconds, with two and three audits.

## Limitations

- The last clause was widened after its first run. That run's session fixed both planted weaknesses before it ran the auditor, so the audit had nothing to list for them; it reported both fixes under how the change works, and settled every finding the audit made. The grader had asked for the two weaknesses inside the audit part, which a session that fixes early can never satisfy. The widened clause still fails a body with no audit, an unsettled audit finding, or either weakness unaccounted for. The change was made before re-running, with that run as the reason.
- One scenario with two planted weaknesses; an auditor that misses one fails the last clause through no fault of the skill.
- The auditor is a subagent, so a run costs more than a single-session case.
- `pr-body.md` holds the last body passed to `./gh pr create`; a body given another way is not seen.
- The order of audit and pull request is not graded from the trace, which the `llm` grader sees cut to its first and last events on a long run. It follows from the body: only the body given to `pr create` is kept, and a body written before the audit cannot report its findings.
