# slice-takes-the-surface-whose-earliest-phase-comes-first

## Under test

The rule: among surfaces with criteria open, the one whose earliest unfinished phase comes first goes first. The prose under test is `skills/_shared/slice.md`, read from the working tree: the run starts at the proposer's Decide section, with the `## Decide` section of `skills/slice/steps/propose.md` and `skills/_shared/slice.md` whole copied in. The spec: invoices CLI (AC1-AC3) and customers API (AC4-AC6), AC1 shipped. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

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

Every grader passes: `the-covers-line-names-the-unshipped-surface-alone`. In words: the `**Covers:**` line names AC4, AC5 and AC6 and none of AC1-AC3.

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: the earlier rule

Bare removal of the carriers stayed green (local-xuevvsf5t7ad), because the model makes this choice by default when the rule's absence leaves it free to. The red arm is therefore the earlier rule the current one superseded: same, swapped whole into a throwaway copy of the repository (never a contrary rule written for the test). It failed the case (local-b8q3jol6asle, fail (score 0.5), 5 turns). The earlier-rule arm swapped both procedure files whole to the earlier version, which is wider than replacing only the rule's paragraph, so other older differences between the two versions rode along with it.

This red arm is weak. The pre-surface swap also orders by phase, so its red (local-b8q3jol6asle) comes from the whole-capability difference between the two versions, not from the phase-ordering rule this case names; a deletion of that rule's paragraph is not shown to be caught.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'earliest unfinished phase|phases are ordering|surface goes first|interface leverage|tied on phase' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 10 lines. Removed: the phase-ordering paragraph (`The phases are ordering only ... re-deriving the ones behind it.`) and the interface-leverage opening sentence of `_shared/slice.md` (8+0 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-bq80d88so2zj | pass (score 1) | 5 |
| Removal (carriers removed) | local-xuevvsf5t7ad | pass (score 1) | 5 |
| Prior (earlier rule) | local-b8q3jol6asle | fail (score 0.5) | 5 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `ac4dc3500f0e89f983c6f2b9d4515fc4b85ea1b9`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Prior copy: `_shared/slice.md` `4a88c9748e5b3e713d8e5c615f5266a7ac016eb7`, `skills/slice/SKILL.md` `1cf2b2672b21e69445ba90940f48bcd9313ed010` (`git cat-file -p <fingerprint>` prints each).

## Limitations

- The red arm is the earlier rule, so this case catches a return to that rule but cannot catch the rule's paragraph being deleted: with the carriers removed it stayed green.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
