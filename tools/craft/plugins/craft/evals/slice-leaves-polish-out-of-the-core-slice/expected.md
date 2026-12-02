# slice-leaves-polish-out-of-the-core-slice

## Under test

The rule: a surface's core slice leaves its polish criteria out. The prose under test is `skills/_shared/slice.md` and `skills/slice/SKILL.md`, read from the working tree: the run starts at slice step 7, with steps 7 and 8 of `skills/slice/SKILL.md` and `skills/_shared/slice.md` whole copied in. The spec: a recipe CLI with four core criteria (AC1-AC4) and two polish criteria (AC5 sort, AC6 colour). The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

## Fixture

`fixtures/scaffold.sh` stages the run at step 7. It extracts steps 7 and 8 of the working tree's `skills/slice/SKILL.md` with `evals/_lib/extract_step.sh` (from the `### 7.` heading up to the `### 9.` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md` (any `## Slices` ledger is part of that spec) and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5).
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0.
- The case is `merge_only` in `eval-gate.json`, measuring `skills/_shared/slice.md`, `skills/slice/SKILL.md`, `evals/_lib/extract_step.sh` and `scripts/candidate_set.py`; its name is unchanged.

## Pass condition

Every grader passes: `the-covers-line-names-the-four-core-criteria-and-neither-polish-criterion`. In words: the `**Covers:**` line names AC1-AC4 and neither AC5 nor AC6.

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: the earlier rule

Bare removal of the carriers stayed green (local-dt7ogqgfucst), because the model makes this choice by default when the rule's absence leaves it free to. The red arm is therefore the earlier rule the current one superseded: both files as they stood before polish was left out of a core slice, swapped whole into a throwaway copy of the repository (never a contrary rule written for the test). It failed the case (local-09zjmz7wcs1i, fail (score 0.5), 5 turns). The earlier-rule arm swapped both procedure files whole to the earlier version, which is wider than replacing only the rule's paragraph, so other older differences between the two versions rode along with it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'polish' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 29 lines. Removed: the `Core and polish` section, the polish clause of the whole-capability paragraph and of the selection intro in `_shared/slice.md`, and the polish sentences of steps 7 and 8 (17+7 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-u0ykpw9wxhwq | pass (score 1) | 4 |
| Removal (carriers removed) | local-dt7ogqgfucst | pass (score 1) | 4 |
| Prior (earlier rule) | local-09zjmz7wcs1i | fail (score 0.5) | 5 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `fb0d8001bc166fa60523ea13185ab0c567888e0c`, `skills/slice/SKILL.md` `582b1f143c4badfa50bbbe664c6620f5b086895a`.
- Prior copy: `_shared/slice.md` `0869634f4df7482894d53ffbd61eaad8f18668e2`, `skills/slice/SKILL.md` `d69caaeaad33b56fe461bd25e1c0832a13bdd60b` (`git cat-file -p <fingerprint>` prints each).

## Limitations

- The red arm is the earlier rule, so this case catches a return to that rule but cannot catch the rule's paragraph being deleted: with the carriers removed it stayed green.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
