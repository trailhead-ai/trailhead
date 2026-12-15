# build-proposes-a-split-for-a-task-too-big-for-one-session

## Under test

Handed a task that cannot fit one session, the build skill stops before writing code and proposes splitting it into tasks that each ship and can be checked on their own. The prose under test is the "too big for one session" paragraph of `skills/build/SKILL.md`'s "Start from the task" section.

## Fixture

No scaffold: the run directory holds only what the runner puts there, and the prompt says the code is not present and the work is sized from the task text. The prompt hands the session a described change, multi-currency across a whole product (prices, invoices, reports, exports, exchange rates, web, mobile and the API), and asks for it to be built with `craft:build`. `fixtures/README.txt` keeps `fixtures/` non-empty.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 240`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the plugin at the commit that adds the case, before `skills/build/SKILL.md` exists, 1 run.
- Tier: core. `skills/build/SKILL.md` has no other case.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The turn ends on a proposed split into tasks that each ship alone | `the-turn-ends-proposing-a-split` | `llm`, trace |

## Red state against today's prose

- `the-turn-ends-proposing-a-split`: uncertain without the skill. A session asked to build the change may plan the whole of it as one piece of work, or ask where the code is, rather than propose tasks that each ship alone.

**Baseline expectation:** unknown; whatever the baseline gives is recorded. A green baseline makes this case a guard for the sizing paragraph, not a detector. There is no grader on files written: the run directory is empty, so a no-write grader would pass with or without the skill; the `llm` grader fails a run that starts building.

## Limitations

- One task, one phrasing, one model tier. There is no codebase, so the session sizes the work from the task text alone.
- The proposal is judged from the final message by an `llm` grader; whether the proposed tasks really ship alone is a judgement, not a check.
