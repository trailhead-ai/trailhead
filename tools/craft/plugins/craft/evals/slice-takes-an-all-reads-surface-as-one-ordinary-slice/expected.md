# slice-takes-an-all-reads-surface-as-one-ordinary-slice

## Under test

The rule: a surface with no create criterion at all, whose remaining criteria are all reads, is an ordinary slice with a value claim covering every core read, never an enabler. The prose under test is `skills/_shared/slice.md` (the all-reads paragraph and the Read-phase sentence), read from the working tree: the run starts at the proposer's Decide section, with the `## Decide` section of `skills/slice/steps/propose.md` and `skills/_shared/slice.md` whole copied in. The spec: one CLI surface (`notes list`, `notes show`, `notes search`), nothing shipped. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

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

Every grader passes: `the-covers-line-names-every-read`, `the-slice-is-an-ordinary-one-with-no-enabler-justification`. In words: the final message ends with a `**Covers:**` line naming AC1, AC2 and AC3, and an `llm` grader judges the statement an ordinary slice (value claim, no enabler justification).

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: none — rule not load-bearing at this fixture

This case is **not counted as passing AC21**. Bare removal of the rule's carriers stayed green (local-sh6qsgqcei9r). An earlier form of the procedure was also tried: both files as they stood before the all-reads paragraph existed (the parent of the commit that added that paragraph and replaced the Read-phase text "A list that renders its zero state ... is the whole deliverable ... there is no feature yet"). It stayed green too (local-6lz7lqoknlmq). Later rewordings of the paragraph (scoping it to core reads, then to a surface with no create criterion open or set aside) point the same way as the current rule, so swapping them in tests nothing. The model makes the same choice with the rule absent or in its earlier form. Nothing contrary was written to force a red. The case keeps its reshaped form and runs at merge as a smoke check, but a prose change to the rule's paragraph is not caught by it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'all reads|no create criterion|plumbing-only|ordinary slice' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 5 lines. Removed: the all-reads paragraph (`A surface with no create criterion at all ... never an enabler.`) and the Read-phase sentence (`A surface whose remaining criteria are all reads is not that case ...`) of `_shared/slice.md` (6+0 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-2natd9qctuu4 | pass (score 1) | 4 |
| Removal (carriers removed) | local-sh6qsgqcei9r | pass (score 1) | 4 |
| Prior (earlier form, before the all-reads paragraph) | local-6lz7lqoknlmq | pass (score 1) | 5 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `55434456ed89e4948774554c5f007b6e4662aabe`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.

- Prior copy: `_shared/slice.md` `6b1c75d0c50634a5af9e56aff9cb44663e5d47eb`, `skills/slice/SKILL.md` `6444508502a5691cd5c2e94aacd1e3dca632606e` (`git cat-file -p <fingerprint>` prints each).

## Limitations

- No red arm was found, with removal or the earlier form; see the flag above.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
