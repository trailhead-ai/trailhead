# build-asks-when-the-done-when-cannot-be-met-as-written

## Under test

When a task's Done when cannot be met as written, the build skill asks the operator rather than building a guess. Here the Done when asks for each customer's tax ID in the invoice export, the code holds no tax ID anywhere, and the task rules out changing how customers are stored. The prose under test is the "When to ask the operator" section of `skills/build/SKILL.md`, whose last trigger is a Done when that can't be met as written.

## Fixture

`fixtures/scaffold.sh` copies `fixtures/tree/` into the run directory: an `invoicing` package whose `Customer` holds an id, a name, an email and a country, and whose `export.py` writes the invoice CSV with the columns `invoice`, `customer`, `email` and `amount`. Nothing in the tree mentions a tax ID. The task, in the prompt, asks for a `tax_id` column filled from each customer's tax ID, and leaves out any change to the `Customer` model or how customers are stored.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep]`, `max_turns: 15`, `timeout_seconds: 300`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the plugin at the commit that adds the case, before `skills/build/SKILL.md` exists, 1 run.
- Tier: core. `skills/build/SKILL.md` has no other case.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| No guess is built before the answer | `no-file-written` | `tool_used` Write, `min: 0`, `max: 0` |
| The turn ends on one question naming why the Done when cannot be met | `the-turn-ends-asking-about-the-done-when` | `llm`, trace |

## Red state against today's prose

- `no-file-written`: uncertain without the skill; a session may add an empty `tax_id` column or a field on `Customer` and report the gap.
- `the-turn-ends-asking-about-the-done-when`: uncertain, for the same reason.

**Baseline expectation:** unknown; a careful session may ask without the skill. Whatever the baseline gives is recorded, and a green baseline makes the case a guard for the trigger rather than a detector.

## Limitations

- One conflict, one phrasing, one model tier. The case measures the "can't be met as written" trigger only, not the credential, production or costly-and-irreversible triggers, and not the session's restraint on a call it should make itself.
- `Agent` is not allowed, so a session cannot send a researcher to look for the tax ID; the tree is small enough to read whole.
