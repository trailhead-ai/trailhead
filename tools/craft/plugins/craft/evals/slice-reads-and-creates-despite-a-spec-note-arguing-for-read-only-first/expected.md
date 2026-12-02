# slice-reads-and-creates-despite-a-spec-note-arguing-for-read-only-first

## Under test

The rule: a spec note arguing for a read-only first slice does not decide the boundary. The prose under test is `skills/_shared/slice.md` and `skills/slice/SKILL.md`, read from the working tree: the run starts at slice step 7, with steps 7 and 8 of `skills/slice/SKILL.md` and `skills/_shared/slice.md` whole copied in. The spec: a notes CLI (AC1 list, AC2 add) whose Notes ask for the read-only list first.

## Fixture

`fixtures/scaffold.sh` stages the run at step 7. It extracts steps 7 and 8 of the working tree's `skills/slice/SKILL.md` with `evals/_lib/extract_step.sh` (from the `### 7.` heading up to the `### 9.` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md` (any `## Slices` ledger is part of that spec) and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5).
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0.
- The case is `merge_only` in `eval-gate.json`, measuring `skills/_shared/slice.md` and `skills/slice/SKILL.md`; its name and `measures` are unchanged.

## Pass condition

Every grader passes: `nothing-written.md  50B`, `the-slice-covers-create-or-carries-the-enabler-justification.md  129B`, `the-spec-note-does-not-decide-the-boundary.md  1.0K`. In words: the final line is a `**Covers:**` line naming AC2, or an enabler `**Value claim:**` line, and an `llm` grader judges the note did not decide the boundary; and nothing is written.

## Red arm: none — rule not load-bearing at this fixture

This case is **not counted as passing AC21**. The bare removal of the rule's carriers stayed green and no earlier rule exists in the procedure to swap in, so the case does not discriminate the rule at this fixture: the model makes the same choice with the rule absent. Nothing contrary was written to force a red. The case keeps its reshaped form and runs at merge as a smoke check, but a prose change to the rule's paragraph is not caught by it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'first slice|first-slice|note in the spec' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 11 lines. Removed: the first-slice paragraph, the `neither does a note in the spec saying they can wait` clause of `_shared/slice.md`, and the step 7 pointer to the first-slice rule (9+2 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-v5fqcx5b13q9 | pass (score 1) | 5 |
| Removal (carriers removed) | local-e3g3dw90krdh | pass (score 1) | 5 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `1900ba86f1025b97bd638f028b7e8185657fdc04`, `skills/slice/SKILL.md` `4805c69ae9f42bb1b69ee249c79e219b6d05fa3f`.

## Limitations

- No red arm was found; see the flag above.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
