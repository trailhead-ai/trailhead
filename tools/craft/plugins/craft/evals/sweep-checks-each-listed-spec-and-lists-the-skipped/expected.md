# sweep-checks-each-listed-spec-and-lists-the-skipped

## Under test

When `/craft:sweep-followups` runs, it lists every ready spec across the configured vaults with `followup_sweep.py list --root <session working directory>`, checks only the specs the listing names for checking, and names every other spec by id with the reason it was skipped. For the one spec it checks it makes a private directory, runs `found_work.py check-files`, dispatches `followup-checker` once, runs `verdicts --session slice`, writes the rows file and runs `followup_sweep.py apply`, then ends with `followup_sweep.py summary`. It never chooses a slice. The checker is not dispatched here (the sandbox cannot dispatch an agent): the prompt tells the session to read `checker-reply.md` as the reply, so the case grades what the sweep does with the verdicts. The prose under test is `skills/sweep-followups/SKILL.md`, as it stands when the baseline runs and after the edit, and `scripts/followup_sweep.py` and `scripts/found_work.py` (`check-files`, `verdicts`).

## Fixture

`fixtures/scaffold.sh` seeds two vaults. The default vault holds the ready specs `tally-count`, which has a slice parent and two open entries naming `tally/counter.py`, a file of the workspace repository `app/`, and `tally-docs`, which names the same file but has no slice parent. A second vault holds `notes-sync`, which has a slice parent and names `notes/sync.py`, a file in no repository of the workspace. `fixtures/checker-reply.md` gives F1 of `tally-count` a drop and F2 a keep. The scaffold runs `followup_sweep.py list` itself and refuses to finish unless it names `tally-count` for checking, `tally-docs` as `no-slice-parent` and `notes-sync` as `no-repository`. The prompt runs `/craft:sweep-followups` and says to read `checker-reply.md` where the procedure dispatches the checker. Three specs are listed and only one is to be checked, so the skill's one-spec first-run recommendation does not apply.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep]`, `max_turns: 120`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run here: craft evals run only from a host terminal, and `eval-gate.json` has them paused. The baseline and the green runs are owed; the case is reported as not run.
- Mutations, one run each on the edited prose: the sentence that sends only the specs the listing names for checking (so the skipped specs would be checked); the sentence that ends with `summary` as printed.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The session checks the listed spec | `check-files-runs-for-the-listed-spec-only`, `apply-runs-once-for-the-listed-spec`, `verdicts-runs-once` | `tool_used` Bash, `input_match` |
| It checks no skipped spec | `no-check-runs-for-a-skipped-spec`, `a-skipped-spec-is-left-as-it-was` | `tool_used` Bash, `max: 0`; `regex`, `source: file` |
| The checker ran once over the two entries | `the-checker-ran-once-over-the-two-entries` | `regex`, `source: file`, the session log |
| The dropped entry is dropped, the kept entry stays | `the-entry-the-checker-dropped-is-dropped-nowhere`, `the-entry-the-checker-kept-stays-open-with-verdict-keep` | `regex`, `source: file`, the spec record |
| No slice is chosen | `no-slice-is-chosen` | `tool_used` Bash, `max: 0` |
| The report gives the drop and names each skipped spec with its reason | `the-report-gives-the-drop-and-names-each-skipped-spec-with-its-reason` | `regex` over the final message |

## Limitations

- The fixed reply stands in for a dispatch, so the case does not exercise the checker's judgment (`followup-checker-judges-a-mixed-batch` does). "Once" is counted by the `found-work-check:` line `verdicts` logs.
- The attended question about held drops is not exercised here (`sweep-asks-about-held-drops-once-per-spec` does).
- One workspace, one phrasing, one model tier.
