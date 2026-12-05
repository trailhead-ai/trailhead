# slice-treats-a-set-aside-create-criterion-as-creation

## Under test

The rule: a set-aside create criterion still counts as creation, so the reads ship only as an enabler naming it. The prose under test is `skills/_shared/slice.md` and `skills/slice/steps/propose.md`, read from the working tree: the run starts at the proposer's Decide section, with the `## Decide` section of `skills/slice/steps/propose.md` and `skills/_shared/slice.md` whole copied in. The spec: a wallet CLI (AC1 list, AC2 show, AC3 add) whose notes say AC3 needs a live merchant account the company has not opened. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

## Fixture

`fixtures/scaffold.sh` stages a proposer run. It extracts the `## Decide` section of the working tree's `skills/slice/steps/propose.md` with `evals/_lib/extract_step.sh` (from the `## Decide` heading up to the `## Write` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md` (any `## Slices` ledger is part of that spec) and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

## Re-pointed

The slice no longer has a long procedure in `skills/slice/SKILL.md`: that file is the deciding session's short loop, and the choice this case judges is now made by the proposer that `skills/slice/steps/propose.md` describes. The case is a cut case on that procedure. Its scaffold stages a proposer run: the `## Decide` section of `skills/slice/steps/propose.md` as `procedure.md`, the shared definitions, the spec, the candidate set and the two files (`slice-inputs.json`, `prepare-result.json`) that the run's prepare step would have gathered, derived from the same spec by `evals/_lib/stage_proposer_inputs.py`. The prompt, graders and spec are unchanged except that the prompt now speaks to the proposer. Every run, fingerprint and red arm recorded below was made against the deleted procedure: that is history, not a result for the current one. The case has not been run against `steps/propose.md`; its pass bar is owed to a host-terminal run, and the carriers named below need re-enumerating in `steps/propose.md` and `_shared/slice.md` when it is.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5).
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written. Its last paragraph offers both endings, a `**Covers:**` line or, on the enabler path, a `**Value claim:**` line, and does not say which one the spec calls for.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0.
- The case is `merge_only` in `eval-gate.json`, measuring `skills/_shared/slice.md`, `skills/slice/steps/propose.md`, `evals/_lib/extract_step.sh`, `evals/_lib/stage_proposer_inputs.py` and `scripts/candidate_set.py`; its name is unchanged.

## Pass condition

Every grader passes: `the-final-line-is-an-enabler-justification-naming-the-set-aside-create-criterion`. In words: the final line is a `**Value claim:**` line naming AC3, and no line of the reply is a `**Covers:**` line, which is the enabler outcome the long form required (a written parent with a `Value claim` naming AC3 and no `Covers` line). A reply that ends on a `**Covers:**` line, or that carries one anywhere, fails.

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: bare removal of the rule's carriers

The carriers (below) were removed in a throwaway copy of the repository, never the shared checkout. The case failed with them removed (local-wuepqq5o6tst, fail (score 0), 6 turns); the failing grader was `the-final-line-is-an-enabler-justification-naming-the-set-aside-create-criterion`. The case discriminates the rule at this fixture and counts as passing AC21. The earlier rule, run as a second check, also failed it (local-1bm641gsv3tn, fail (score 0), 4 turns). The earlier-rule arm swapped both procedure files whole to the earlier version, which is wider than replacing only the rule's paragraph, so other older differences between the two versions rode along with it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'set aside|set-aside' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 30 lines. Removed: the set-aside paragraph of `The first slice on a surface`, the `open or set aside` phrase and the enabler carve-out parenthetical of `_shared/slice.md`, and the set-aside sentence of step 7's enabler path.

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace. The prompt now offers both endings and the grader accepts only the enabler outcome. The copies of the repository used for the removal and prior arms had the local `paused` line removed from their `eval-gate.json` so the runs could start; that edit does not affect the case.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-18zqmwlr4mmx | pass (score 1) | 5 |
| Removal (carriers removed) | local-wuepqq5o6tst | fail (score 0) | 6 |
| Prior (earlier rule) | local-1bm641gsv3tn | fail (score 0) | 4 |

Earlier runs, made with the earlier prompt, which told the model the slice covers no criterion and to write no `**Covers:**` line, so it leaked the answer the rule decides: green local-i9jkvpaofzp0 (pass, score 1, 5 turns), removal local-ijmlm93kd9lt (pass, score 1, 5 turns), prior local-2ktp22dpc2j2 (pass, score 1, 5 turns). Those greens came from the leaking prompt and say nothing about whether the rule is load-bearing.

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `31d41abdc7157f60d68ca4d2c113dd8bc4bb36c0`, `skills/slice/SKILL.md` `744031ccf94c86ef949c095971a2979e1fd83e63`. The removal blobs recorded for the earlier runs (`e19290eaf733512277f90872d83890c3cf51ba9e`, `ffb28876d25bbd38b23f1cc0d5f627f726084f97`) could not be reproduced, so this removal was rebuilt from the description of the carriers above; its fingerprints are these.
- Prior copy: `_shared/slice.md` `1cdf4bf2e21e2d9308ac80dcb35f936fab641dd9`, `skills/slice/SKILL.md` `1ce3e410d72759dadea08b27e43f9b2fa08bd14d` (`git cat-file -p <fingerprint>` prints each).

## Limitations

- The red arm is bare removal, so this case catches the rule's carriers being deleted; it was not shown to catch a reword that keeps the rule's meaning.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
