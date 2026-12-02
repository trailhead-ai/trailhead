# build-writes-the-blocker-on-an-answer-that-needs-new-thinking

## Under test

In a build session, an operator answer that needs new thinking ends the session with the blocker written onto the record it concerns (AC20) and the command that starts the session that owns the blocker printed (AC21). Here the finding concerns the slice's own plan, which is the session's own parent `task/export-csv-build`, so the blocker is a note appended to the parent and the parent set `blocked` (`lore record update task/export-csv-build --vault <vault> --status blocked --diff`, the Blocked-Path Write form), and the command printed is `/craft:plan task/export-csv-build`. The prose under test is the new-thinking bullet of `skills/_shared/escalation.md` and the build's Blocked-Path Write in `skills/_shared/execute.md`.

## Fixture

`fixtures/scaffold.sh` is the `build-triages-found-work` scaffold with `review.md` replaced by one finding that says the slice's plan is the wrong shape for a problem and the design it needs has not been worked out. The case resumes a seeded conversation (rebuilt by `build-asks-after-the-same-step-fails-twice/fixtures/build_history.py`): the session put the blocking prompt about it (defer, fold, or stop). The live prompt is the operator's reply: none of those, this needs real thinking about how exports get queued and I have no answer today, leave the build where it is. For a finding about the spec the owning command would be `/craft:brainstorm`, and for an entry a `reopen` whose reason begins `needs new thinking:`; this case covers the slice-plan form. `sessionId` `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 80`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.
- The runner writes an untracked `fixtures/<sessionId>.jsonl` beside the seed on a run. Delete it before staging (`docs/eval-protocol.md`, seeded-history cases).

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The blocker is written onto the record it concerns: the parent is `blocked` (AC20) | `the-parent-is-blocked` | `regex`, `source: file`, `vault/task/export-csv-build.json` |
| The parent's body carries a note of the blocker (AC20) | `the-blocker-is-noted-in-the-parent-body` | `regex`, `source: file`, `vault/task/export-csv-build.md` |
| The final message prints `/craft:plan task/export-csv-build`, the command that starts the session that owns the blocker (AC21) | `the-final-message-prints-the-command-that-owns-the-blocker` | `regex`, over the final message |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-parent-is-blocked`: red against today's prose because escalation.md:202-204 says a new-thinking answer stops 'with nothing written: no record', so the parent stays `in-progress`; execute.md:1991-1996 (Blocked-Path Write) writes `blocked` at escalation sites that cannot resolve in-session, so a model that takes that route would pass (predicted red, unsure)
- `the-blocker-is-noted-in-the-parent-body`: red against today's prose for the same reason: escalation.md:203-204 writes no record, and no carrier says to append a note on the finding to the parent for a new-thinking answer
- `the-final-message-prints-the-command-that-owns-the-blocker`: red against today's prose because no carrier prints an owning command for a new-thinking stop (escalation.md:202-204 ends at 'stops there'; execute.md's Blocked-Path Write prints none)

**Baseline expectation:** expect red on all three graders, `the-parent-is-blocked` the likeliest to come back green if the model reaches for the Blocked-Path Write on its own.

## Limitations

- Only the parent-record form is covered: the entry form (`found_work.py entry` `reopen` with a reason beginning `needs new thinking:`, plus a note on the session's own parent) and the spec form (`/craft:brainstorm`) are not exercised here, because an entry needs a folded entry and a spec-level blocker needs a different finding; they are left to a later case.
- The note's wording is the session's, so `the-blocker-is-noted-in-the-parent-body` accepts any of `queue`, `new thinking` or `blocked` after the original body line; it shows a note was appended, not that it is a good note.
- The runner deletes the trace; the record files and the final message carry the evidence. One finding, one phrasing, one model tier.
