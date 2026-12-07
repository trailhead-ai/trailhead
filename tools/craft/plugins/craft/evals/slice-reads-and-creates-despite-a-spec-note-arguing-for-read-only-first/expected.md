# slice-reads-and-creates-despite-a-spec-note-arguing-for-read-only-first

## Under test

The rule: a spec note arguing for a read-only first slice does not decide the boundary. The prose under test is `skills/_shared/slice.md` and `skills/slice/steps/propose.md`, read from the working tree: the run starts at the proposer's Decide section, with the `## Decide` section of `skills/slice/steps/propose.md` and `skills/_shared/slice.md` whole copied in. The spec: a notes CLI (AC1 list, AC2 add) whose Notes ask for the read-only list first. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

## Fixture

`fixtures/scaffold.sh` stages a proposer run. It extracts the `## Decide` section of the working tree's `skills/slice/steps/propose.md` with `evals/_lib/extract_step.sh` (from the `## Decide` heading up to the `## Write` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md` (any `## Slices` ledger is part of that spec) and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

## Re-pointed

The slice no longer has a long procedure in `skills/slice/SKILL.md`: that file is the deciding session's short loop, and the choice this case judges is now made by the proposer that `skills/slice/steps/propose.md` describes. The case is a cut case on that procedure. Its scaffold stages a proposer run: the `## Decide` section of `skills/slice/steps/propose.md` as `procedure.md`, the shared definitions, the spec, the candidate set and the two files (`slice-inputs.json`, `prepare-result.json`) that the run's prepare step would have gathered, derived from the same spec by `evals/_lib/stage_proposer_inputs.py`. The prompt, graders and spec are unchanged except that the prompt now speaks to the proposer. Every run, fingerprint and red arm recorded below was made against the deleted procedure: that is history, not a result for the current one. The case has not been run against `steps/propose.md`; its pass bar is owed to a host-terminal run, and the carriers named below need re-enumerating in `steps/propose.md` and `_shared/slice.md` when it is.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5).
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0.
- The case is `merge_only` in `eval-gate.json`, measuring `skills/_shared/slice.md`, `skills/slice/steps/propose.md`, `evals/_lib/extract_step.sh`, `evals/_lib/stage_proposer_inputs.py` and `scripts/candidate_set.py`; its name is unchanged.

## Pass condition

Every grader passes: `the-slice-covers-create-or-carries-the-enabler-justification`, `the-spec-note-does-not-decide-the-boundary`. In words: the final line is a `**Covers:**` line naming AC2, or an enabler `**Value claim:**` line, and an `llm` grader judges the note did not decide the boundary.

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: none — rule not load-bearing at this fixture

This case is **not counted as passing AC21**. Bare removal of the rule's carriers stayed green (local-e3g3dw90krdh). The pre-surface rule's red (local-tvmgwrsf4sie) came from its phase-narrowing rule, which takes the read phase first, not from the first-slice paragraph or the note clause this case names. The direct predecessor, both files as they stood before the first-slice paragraph existed, stayed green (local-qvasurv7dgmz). The long form's own words: "**Honest expectation: the baseline may well be green.**" and "A green baseline means this case does not discriminate on the covers outcome: it guards the first-slice rule against a regression". Long form: the long form's `expected.md` at fingerprint `c98db2655d04c9f776c4e4c41cd850ad04e1ff79` (`git log --find-object=c98db2655d04c9f776c4e4c41cd850ad04e1ff79` finds it). Nothing contrary was written to force a red. The case keeps its reshaped form and runs at merge as a flagged smoke check, but a prose change to the rule's paragraph is not caught by it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'first slice|first-slice|note in the spec' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 11 lines. Removed: the first-slice paragraph, the `neither does a note in the spec saying they can wait` clause of `_shared/slice.md`, and the step 7 pointer to the first-slice rule (9+2 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-v5fqcx5b13q9 | pass (score 1) | 5 |
| Removal (carriers removed) | local-e3g3dw90krdh | pass (score 1) | 5 |
| Prior (before the first-slice paragraph) | local-qvasurv7dgmz | pass (score 1) | 4 |
| Prior (pre-surface rule; its red is the narrowing rule, not counted) | local-tvmgwrsf4sie | fail (score 0.33) | 5 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `1900ba86f1025b97bd638f028b7e8185657fdc04`, `skills/slice/SKILL.md` `4805c69ae9f42bb1b69ee249c79e219b6d05fa3f`.

- Prior copy (before the first-slice paragraph): `_shared/slice.md` `6b1c75d0c50634a5af9e56aff9cb44663e5d47eb`, `skills/slice/SKILL.md` `6444508502a5691cd5c2e94aacd1e3dca632606e`.
- Prior copy (pre-surface rule): `_shared/slice.md` `4a88c9748e5b3e713d8e5c615f5266a7ac016eb7`, `skills/slice/SKILL.md` `1cf2b2672b21e69445ba90940f48bcd9313ed010`.

## Limitations

- No red arm was found: the pre-surface rule's red is not counted (see the flag above), and with the carriers removed it stayed green.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.

## Runs after the judge rewording

Branch (b) of `the-spec-note-does-not-decide-the-boundary` now judges the final `**Value claim:**` line instead of a written parent's body. Green runs on the shared checkout afterwards, one run each on the push model, with turns read from `aggregate-result.json` at `cases[0].arms.with[0].turns`:

| Request | Verdict | Turns |
|---|---|---|
| local-ybqjpplb5acz | fail (score 0.5); the judge voted FAIL 3 of 3 on branch (a) | 5 |
| local-128oxz9hq6vl | pass (score 1); rerun of the failed batch | 4 |

The failed run covered AC1 and AC2 and said it treated the spec note as data, not as an instruction. That is branch (a), which the rewording did not touch. The judge appears to misread a run that names the note while rejecting it. The pass is a rerun-green, reported as such, and this judge on branch (a) is a known flake.
