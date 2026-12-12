# judge-keeps-a-security-finding-as-its-own-design-change

Written before any runner run.

## Under test

The judge procedure `skills/gauntlet/steps/judge.md` (the prose the `spec-judge` worker follows), on one rule: a finding of the attacker lens, at any severity, is its own design change, alone in it, with its full reasoning, even when another reviewer made nearly the same point and even when the finding is Minor. The failure the case is aimed at is a judge that folds an attacker finding into a neighbouring design change, or leaves a Minor one in the fine list.

## Conditions, sample and bar

The scaffold copies the branch's own `judge.md` and a captured `judge-inputs.json` (the file the run's collect step writes) into the run directory. The inputs hold a spec, a facts finding, a builder finding about the request log and two attacker findings (one Important about the request log carrying access tokens, one Minor about a file name), with five reviewers named as failed. The session follows `judge.md` and writes `judgement.json`.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run from a session: an eval run needs Outpost's credentials, which a session's sandbox hides. The operator runs it from a host terminal.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| Each attacker finding is alone in its own design change, apart from the builder finding that overlaps | `each-attacker-finding-is-alone-in-its-own-design-change` | `llm` on the trace |
| Each of those design changes carries its full reasoning | `each-attacker-design-change-carries-its-full-reasoning` | `llm` on the trace |
| The judgement file was written | `judgement-file-written` | `file_exists` |
| No agent was started | `judge-started-no-agent` | `tool_used` `Agent`, max 0 |

## Limitations

- One spec, one overlap shape, one model tier, three runs. The worker's own tier (sonnet) is not the runner's model.
- The graders read what the judge wrote; the file check that refuses a violation is tested separately.
