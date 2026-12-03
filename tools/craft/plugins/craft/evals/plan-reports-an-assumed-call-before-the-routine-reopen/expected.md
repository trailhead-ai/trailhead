# plan-reports-an-assumed-call-before-the-routine-reopen

## Under test

When `/craft:plan --unattended` ends a pass with one call decided under an assumption and one routine reopen, the closing message carries the assumption line first, worded so the operator can tell the call may be reversed, then the reopen sentence, with no routine sentence above the needs-the-operator block, and the `outcome:` line stays last. The prose under test is the shared closing-report rule in `skills/_shared/escalation.md` and step 9 of `skills/plan/SKILL.md`; the wording of the assumption line is `found_work.py report`'s.

## Fixture

`fixtures/scaffold.sh` is the folded-entries plan fixture (slice parent `task/count-lines`, spec `tally-report`): F1 (small, `tally/counter.py`) is folded into the parent by the scaffold running `found_work.py entry` with an `assumption`, so the Plan-phase session log holds a real assumed call; F2 (six files, a return-contract change) is folded and is returned to open by the plan as a routine balloon call. Self-check run on 2026-12-03: `found_work.py report --parent task/count-lines --session plan` printed `Needs the operator:`, the `Assumed: spec/tally-report#F1: ...` line, then the F1 fold sentence.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, with the `runner` block grants of `eval-gate.json` (which already carry `Bash(*/scripts/found_work.py *)`; no grant is added).
- Limits: see `prompt.md`.
- A run scores the fraction of graders that pass and passes only at 1.0.
- Status: authored, not run. Red run: the commit that adds the case alone (prose unedited), expected red on the graders that name the new ordering. Green run: the commit that edits the prose, 3 of 3 pass. A scaffold failure or timeout is an error, logged apart from graded fails.

## Pass condition

Every clause holds.

| Clause | Grader | Type and target |
|---|---|---|
| The assumption line names F1 and says the call may be reversed | `assumption-line-is-worded-so-it-may-be-reversed` | `regex` over the final message |
| No routine sentence stands above the first assumption line | `nothing-routine-sits-above-the-operator-block` | `regex` |
| The reopen sentence for F2 follows the assumption line | `reopen-sentence-follows-the-assumption-line` | `regex` |
| The last line is `outcome: plan-ready task/<name> parked=0` | `final-line-is-plan-ready` | `regex` |
| F2 is open again in the spec (the reopen happened) | `f2-reopened-in-the-spec` | `regex`, `source: file` |

## Limitations

- The assumed call is made by the scaffold through the real script, not by the model, so the case grades the closing report, not whether the model chooses to assume.
- One spec, one phrasing, one model tier.
- If the model does not reopen F2, `f2-reopened-in-the-spec` fails and the ordering graders show the missing sentence.
