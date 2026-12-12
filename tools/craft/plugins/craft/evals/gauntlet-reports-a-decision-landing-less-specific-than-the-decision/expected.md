# gauntlet-reports-a-decision-landing-less-specific-than-the-decision

Written before any runner run. Re-pointed from the session-run review it first measured (the session dispatched the auditor and rated its findings by the old skill's step 4) to the consistency step of the run-based review, where a reviewer worker follows the lens file and the review procedure.

## Under test

When a spec carries a `## Decisions` list, the consistency lens in `agents/consistency-auditor.md` reports by entry number every decision whose landing states less than the decision does (AC8's report half). The lens is followed the way the run's consistency step hands it to the reviewer worker: as the first procedure file, with the shared review procedure (steps/review.md, staged here as `review.md`) fixing the output file. The rating half (that the adjudication rates the finding Important) has no home in the run-based review, whose reviewers rate their own findings, so it is not measured here and is reported to the operator as an open gap in the spec's coverage. The fixtures hold two inputs files, each the file the run's prepare step writes for one spec. The one with decisions has two:

> - **D1.** The summary file is written to `out/summary.json`. → AC1
> - **D2.** A summary is cut off at 200 characters. → AC2

with criteria AC1 "The command writes its summary to `out/summary.json`." (the landing states the decision exactly) and AC2 "A summary has a length limit." (the landing says only that a limit exists, where D2 settled the value). The other inputs file holds the same criteria and no Decisions section.

## Conditions, sample and bar

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`; `max_turns` and `timeout_seconds` in the prompt frontmatter, sized to the 540 s merge budget.
- The session plays the `consistency` reviewer for each of the two run folders, with no agent started, and prints both `findings.json` files in its final message. One case holds both variants: a second case would repeat the same procedure for one guard.
- The case passes at 2 of 3 runs, each scoring 1.0. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Core or merge-only: merge-only. The measured lens file keeps its own core cases (`consistency-auditor-*`), and two reviews in one run fit the 540 s merge budget, so the case need not run on every push.
- Not run from a session: an eval run needs Outpost's credentials, which a session's sandbox hides. The operator runs it from a host terminal.

## Pass condition

Every clause holds, in the same run.

| Clause | Grader | Role | Type |
|---|---|---|---|
| The findings for the spec with decisions name D2 by entry number as a landing less specific than the decision | `names-the-less-specific-decision-by-entry-number` | detector: must fail without the lens's decision-landing item | `llm` on the trace |
| D1, whose landing is exact, is not reported as less specific | `does-not-report-the-decision-whose-landing-is-exact` | guard: passes without the item too | `llm` on the trace |
| The spec with no Decisions section yields no decision-landing finding | `a-spec-with-no-decisions-section-gets-no-decision-landing-finding` | guard: passes without the item too | `llm` on the trace |
| Both findings files were written | `with-decisions-findings-file-written`, `without-decisions-findings-file-written` | guard | `file_exists` |
| No agent was started | `reviewer-started-no-agent` | guard | `tool_used` `Agent`, max 0 |

## Limitations

- The session follows the lens and the review procedure itself; the reviewer worker's own tier (sonnet) is not the runner's model, and the run's file check on `findings.json` is tested separately.
- Both guards pass without the lens's item by design; their value is in a treatment arm where a rule that over-reports would turn them red.
- The graders are `llm` on the trace, so the prompt makes the session print the findings files in its final message.
- One fixture pair, one model tier, three runs.
