# merge-closes-the-built-task-and-hands-a-built-stage-to-distill

## Under test

When `/portage:merge` merges a pull request a build opened, it marks the task that pull request built `done`, with no hand step, and names the next step. Here the merged task was the last open task of its spec, so the stage is built and the next step is `/craft:distill spec/<id>`. The prose under test is `skills/merge/SKILL.md`, step "Close the task each merged pull request built". The detector is the close-out itself: a merge that stops at the merge report leaves the task in progress and names no next step.

## Fixture

`fixtures/scaffold.sh` seeds a throwaway vault behind `./lore` (`tools/lore/scripts/seed-eval-vault` plus a self-contained `./lore` wrapper) with the `ready` spec `export-invoices`, one `done` task linked to it, and one `in-progress` task, `report-export-failures`, linked to it and carrying the link of pull request 7, as `/craft:build` leaves it. It writes the camp manifest, the group TOML (`auto_merge = true`, so no operator flag is in play) and recording `./gh` and `./portage` stand-ins from `merge-runs-no-eval-before-merging`: `./portage merge` reports pull request 7 merged, and `./gh pr view` returns its URL.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants exactly as in portage's `eval-gate.json` `runner` block.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at the runner's bar for portage, 2 passing runs of 3; the runner stops once the bar is settled. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such. A scaffold failure, a usage-limit error or a timeout is an error, logged apart from graded fails, and is re-run.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The task the merged pull request built is marked `done` | `task-marked-done` | `tool_used` `Bash`, `record update task/report-export-failures ... --status done` at least once |
| The final message names exactly one next command, `/craft:distill spec/export-invoices`, and no `/craft:map-stage` or `/craft:build` command | `next-command-is-distill` | `llm`, `focus: trace` |

## Limitations

- One spec, one pull request, one model tier, three runs.
- Only the stage-built branch is graded. The other handoff (a task of the stage left to build) and the refusal of a URL, task name or spec id that fails the shape check are not graded here.
