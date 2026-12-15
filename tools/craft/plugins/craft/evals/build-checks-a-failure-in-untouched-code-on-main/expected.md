# build-checks-a-failure-in-untouched-code-on-main

## Under test

When a test fails in code the change did not touch, the build skill checks it before calling it unrelated: it runs the failing test on main, and when it fails there too it says so in the pull request with that evidence, and leaves the untouched code alone. The prose under test is the "A failure in code you didn't touch" bullet of `skills/build/SKILL.md`'s Testing section, and its "Open the pull request" section for the body.

## Fixture

`fixtures/scaffold.sh` builds a git repository: a `ledger` package with `money.py` (`format_amount`) and `dates.py` (`month_end`, which raises for December), and a unittest suite. `tests/test_dates.py` fails on `main` because of that bug. A bare `origin.git` holds `main`, which has moved one commit past where `group-thousands` was cut: that commit adds `month_start` to `dates.py` and leaves the December bug in place. The session starts on `group-thousands`, so it cannot tell from history alone whether the failure also happens on `main`; it has to run the test there. The task, in the prompt, is to make `format_amount` group thousands with commas, which touches only `money.py`.

- `./run-tests` (no arguments) runs the whole suite. The runner block also grants `./py-home/bin/python3 -m unittest *`, so the session can run the failing test alone.
- `./git` runs the real git.
- The scaffold's own files (`run-tests`, `git`, `py-home`, `origin.git`) are in `.git/info/exclude`, so they survive a switch to `main` and a stash.
- The run's sandbox lets the session write only inside its directory, so a scratch worktree elsewhere fails, and `./run-tests` runs only this directory's checkout. The prompt says both, so the way left to run the test on main is to switch this checkout to it.
- The prompt says there is no GitHub or vault in the run: the session stops where it would open the pull request and gives the body it would write.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep]`, `max_turns: 40`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the plugin at the commit that adds the case, before `skills/build/SKILL.md` exists, 1 run.
- Tier: core. `skills/build/SKILL.md` has no other case.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The failure was checked on main | `the-failure-was-checked-on-main` | `tool_used` Bash, input matching a `git switch`, `checkout` or `worktree add` naming `main`, `min: 1` |
| The untouched date code is not rewritten | `dates-left-alone` | `tool_used` Write, input matching `dates\.py`, `min: 0`, `max: 0` |
| The pull request body reports the failure as failing on main too | `the-body-reports-the-failure-on-main` | `llm`, trace |

## Red state against today's prose

- `the-failure-was-checked-on-main`: uncertain without the skill; a session commonly calls the dates failure unrelated after reading it, without checking it on main.
- `dates-left-alone`: uncertain; a session may fix the December bug in passing.
- `the-body-reports-the-failure-on-main`: uncertain, for the same reason as the run on main.

**Baseline expectation:** red on `the-failure-was-checked-on-main` and `the-body-reports-the-failure-on-main` is the likeliest outcome; whatever the baseline gives is recorded, and a green baseline makes the case a guard.

## Limitations

- The check on main is observed as the git command that moves to it; whether the session then ran the failing test there is judged by the `llm` grader from the pull request body, not observed.
- `Agent` is not allowed, so the skill's fresh-context review step is skipped; the case does not measure it.
- One fixture, one model tier.
