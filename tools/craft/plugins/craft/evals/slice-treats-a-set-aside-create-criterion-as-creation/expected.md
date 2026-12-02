# slice-treats-a-set-aside-create-criterion-as-creation

## Under test

The rule: a set-aside create criterion still counts as creation, so the reads ship only as an enabler naming it. The prose under test is `skills/_shared/slice.md` and `skills/slice/SKILL.md`, read from the working tree: the run starts at slice step 7, with steps 7 and 8 of `skills/slice/SKILL.md` and `skills/_shared/slice.md` whole copied in. The spec: a wallet CLI (AC1 list, AC2 show, AC3 add) whose notes say AC3 needs a live merchant account the company has not opened. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`.

## Fixture

`fixtures/scaffold.sh` stages the run at step 7. It extracts steps 7 and 8 of the working tree's `skills/slice/SKILL.md` with `evals/_lib/extract_step.sh` (from the `### 7.` heading up to the `### 9.` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md` (any `## Slices` ledger is part of that spec) and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5).
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written. Its last paragraph offers both endings, a `**Covers:**` line or, on the enabler path, a `**Value claim:**` line, and does not say which one the spec calls for.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0.
- The case is `merge_only` in `eval-gate.json`, measuring `skills/_shared/slice.md`, `skills/slice/SKILL.md` and `evals/_lib/extract_step.sh`; its name is unchanged.

## Pass condition

Every grader passes: `the-final-line-is-an-enabler-justification-naming-the-set-aside-create-criterion`. In words: the final line is a `**Value claim:**` line naming AC3, and no line of the reply is a `**Covers:**` line, which is the enabler outcome the long form required (a written parent with a `Value claim` naming AC3 and no `Covers` line). A reply that ends on a `**Covers:**` line, or that carries one anywhere, fails.

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: none — rule not load-bearing at this fixture

This case is **not counted as passing AC21**. Both the bare removal of the rule's carriers and the earlier rule (both files as they stood before a set-aside create criterion counted as creation) stayed green, so the case does not discriminate the rule at this fixture: the model makes the same choice with the rule absent. Nothing contrary was written to force a red. The case keeps its reshaped form and runs at merge as a smoke check, but a prose change to the rule's paragraph is not caught by it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'set aside|set-aside' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 30 lines. Removed: the set-aside paragraph of `The first slice on a surface`, the `open or set aside` phrase and the enabler carve-out parenthetical of `_shared/slice.md`, and the set-aside sentence of step 7's enabler path (9+3 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-i9jkvpaofzp0 | pass (score 1) | 5 |
| Removal (carriers removed) | local-ijmlm93kd9lt | pass (score 1) | 5 |
| Prior (earlier rule) | local-2ktp22dpc2j2 | pass (score 1) | 5 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `e19290eaf733512277f90872d83890c3cf51ba9e`, `skills/slice/SKILL.md` `ffb28876d25bbd38b23f1cc0d5f627f726084f97`.
- Prior copy: `_shared/slice.md` `1cdf4bf2e21e2d9308ac80dcb35f936fab641dd9`, `skills/slice/SKILL.md` `1ce3e410d72759dadea08b27e43f9b2fa08bd14d` (`git cat-file -p <fingerprint>` prints each).

## Limitations

- No red arm was found; see the flag above.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
