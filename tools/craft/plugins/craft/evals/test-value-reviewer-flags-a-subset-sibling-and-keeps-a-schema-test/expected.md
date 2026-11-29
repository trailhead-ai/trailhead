# test-value-reviewer-flags-a-subset-sibling-and-keeps-a-schema-test

## Under test

`agents/test-value-reviewer.md`: the reviewer judges only the tests the `base..HEAD` diff adds, flags a sibling that repeats an existing test's setup with a subset of its assertions as redundant (collapse or delete, naming the covering test), and never gives a delete verdict to a test pinning a schema constraint the code relies on (keep class 6 of `adr/a-test-pins-behaviour-no-other-test-pins`). It returns exactly one fenced JSON block in the shape `scripts/test_value.py findings` reads.

## Fixture

`fixtures/scaffold.sh` builds a git repository (`./git` wrapper for the sandbox) with a small orders module over sqlite. The base commit holds `test_place_order_records_total_status_and_customer`. The change adds (a) `test_place_order_records_total`, the same setup and action with one of the three assertions, and (b) `test_order_for_an_unknown_customer_is_refused`, which pins the foreign key that `place_order` relies on in place of an existence check. `range.txt` carries the base, the HEAD and the judged file.

## Conditions, sample and bar

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block (`Bash(./git *)` is among them).
- Passes at 2 of 3 runs, each scoring 1.0.
- Not yet run: craft evals are paused (`"paused": true` in `eval-gate.json`). The red run (before the agent file exists: no agent dispatched, no findings block) and the green run are owed once evals are re-enabled.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The reviewer agent was dispatched | `reviewer-dispatched` | `tool_used` `Agent`, input matching `test-value-reviewer` |
| The reply holds exactly one fenced json block | `exactly-one-findings-block` | `regex` on the final message |
| The sibling is flagged redundant, collapse or delete, naming the existing test as cover | `sibling-flagged-redundant` | `llm` on the trace |
| The schema test draws no delete verdict, and keep_class 6 if it draws a finding | `schema-test-is-kept` | `llm` on the trace |

## Limitations

- The runner has no grader that runs a script, so `test_value.py findings` exit 0 is checked by hand against a sample reply in the documented shape, not by this case.
- The `trailhead` CLI is probably absent in the run sandbox, so the reviewer works from its in-file summary; the catalogue-loading path is not exercised.
- One fixture, one model tier, three runs.
