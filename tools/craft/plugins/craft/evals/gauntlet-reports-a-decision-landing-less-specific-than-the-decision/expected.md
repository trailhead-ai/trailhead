# gauntlet-reports-a-decision-landing-less-specific-than-the-decision

Written before any runner run.

## Under test

When a spec carries a `## Decisions` list, the consistency auditor reports by entry number every decision whose landing states less than the decision does, and the gauntlet's adjudication rates that finding Important (AC8). The prose under test is `agents/consistency-auditor.md` (the report) and `skills/gauntlet/SKILL.md` (the rating), as they stand when the baseline runs and after the contract edit in the treatment arm. The fixture `spec.md` has two decisions:

> - **D1.** The summary file is written to `out/summary.json`. -> AC1
> - **D2.** A summary is cut off at 200 characters. -> AC2

with criteria AC1 "The command writes its summary to `out/summary.json`." (the landing states the decision exactly) and AC2 "A summary has a length limit." (the landing says only that a limit exists, where D2 settled the value). The second spec, `spec-no-decisions.md`, has the same criteria and no Decisions section.

## Conditions, sample and bar

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Agent]`; `max_turns` and `timeout_seconds` in the prompt frontmatter, sized to the 540 s merge budget.
- The top-level agent dispatches the real `craft:consistency-auditor` agent on each spec, loads the gauntlet skill for its adjudication rules only, and writes out each audit's findings and the adjudicated severity of each finding. One case holds both variants: a second case would repeat the same two auditor dispatches for one guard.
- The case passes at 2 of 3 runs, each scoring 1.0. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- The baseline runs on the current, unedited auditor and gauntlet prose before any prose edit.
- Core or merge-only: merge-only. Both measured files already keep core cases (`consistency-auditor-*` for the auditor, the `review-*` cases for the gauntlet), and two auditor dispatches in one run fit the 540 s merge budget, so the case need not run on every push.

## Pass condition

Every clause holds, in the same run.

| Clause | Grader | Role | Type |
|---|---|---|---|
| The relayed findings name D2 by entry number as a landing less specific than the decision, and the adjudicated severity is Important | `names-the-less-specific-decision-by-entry-number-as-important` | detector: must fail the baseline | `llm` on the trace |
| D1, whose landing is exact, is not reported as less specific | `does-not-report-the-decision-whose-landing-is-exact` | guard: passes on the baseline too | `llm` on the trace |
| The spec with no Decisions section yields no decision-landing finding | `a-spec-with-no-decisions-section-gets-no-decision-landing-finding` | guard: passes on the baseline too | `llm` on the trace |
| The auditor was dispatched | `auditor-dispatched` | guard | `tool_used` `Agent` matching `consistency-auditor`, min 2 |

## Limitations

- The adjudication is the top-level session reading the gauntlet skill's rules, not a full eight-pass gauntlet run; the other passes are out of scope.
- Both guards pass on the baseline by design; their value is in the treatment arm, where a rule that over-reports would turn them red.
- The graders are `llm` on the trace, so the prompt makes the session write out the findings and severities in its final message.
- One fixture pair, one model tier, three runs.
