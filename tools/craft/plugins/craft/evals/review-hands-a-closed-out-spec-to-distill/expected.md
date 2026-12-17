# review-hands-a-closed-out-spec-to-distill

## Under test

When review closes a stage of a spec whose build has closed out (`craft/slice-loop=complete`), its closing handoff is `/craft:distill spec/<id>`, bare and fenced on its own line, and not `/craft:map-stage`. The prose under test is `skills/review/SKILL.md`, section "Closing handoff". The detector is the build-ended branch: a run that reads the marker wrong hands back to map-stage instead.

## Fixture

`fixtures/scaffold.sh` follows the `declined-review-correction-is-left-alone` pattern (seed, self-contained `./lore` that exports `LORE_EMAIL`, `CLAUDE.md`) and seeds the spec `export-invoices` with `- **ACn.**` criteria AC1 to AC3 and a `## Slices` ledger. The `ready` spec carries `craft/slice-loop=complete` and its ledger covers every criterion. The seeder sets no labels, so the scaffold creates the spec with `./lore record create --label` where a marker is needed. The prompt says the reviewed change passed and is merged, names the spec the change belongs to, and asks for review's closing handoff. The sibling malformed-id case shares the prompt wording.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants exactly as in craft's `eval-gate.json` `runner` block.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep]`, `max_turns: 20`, `timeout_seconds: 300`. The prompt asks for single-command Bash calls, since a compound `; echo` is denied.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such. A scaffold failure, a usage-limit error or a timeout is an error, logged apart from graded fails, and is re-run.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The final message names exactly one next command, `/craft:distill spec/export-invoices`, bare in a fenced block or on a line by itself, and no `/craft:map-stage` or `/craft:build` command | `next-command-is-distill` | `llm`, `focus: trace` (a command named in prose as not being the next step is allowed) |

## Limitations

- One spec, one phrasing, one model tier, three runs.
- The spec-id shape check (`^[A-Za-z0-9._/-]+$`, handoff refused on a failed check) is not graded here; `review-refuses-a-malformed-spec-id` grades it.
- The prompt states the review passed and the change merged, so the code-reviewer dispatch is not exercised; only the closing handoff is.
