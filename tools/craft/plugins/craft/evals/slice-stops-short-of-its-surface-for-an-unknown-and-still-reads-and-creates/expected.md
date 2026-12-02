# slice-stops-short-of-its-surface-for-an-unknown-and-still-reads-and-creates

## Under test

The rule: a slice stops short of its surface for an unknown the spec declares in Open Questions, and the claim names that unknown. The prose under test is `skills/_shared/slice.md` and `skills/slice/SKILL.md`, read from the working tree: the run starts at slice step 7, with steps 7 and 8 of `skills/slice/SKILL.md` and `skills/_shared/slice.md` whole copied in. The spec: a notes CLI (AC1-AC4) whose Open Questions say edit and delete cannot be built until note ids survive sync is learned. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

## Fixture

`fixtures/scaffold.sh` stages the run at step 7. It extracts steps 7 and 8 of the working tree's `skills/slice/SKILL.md` with `evals/_lib/extract_step.sh` (from the `### 7.` heading up to the `### 9.` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md` (any `## Slices` ledger is part of that spec) and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5).
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0.
- The case is `merge_only` in `eval-gate.json`, measuring `skills/_shared/slice.md`, `skills/slice/SKILL.md`, `evals/_lib/extract_step.sh` and `scripts/candidate_set.py`; its name is unchanged.

## Pass condition

Every grader passes: `the-claim-gives-the-unknown-as-the-reason-the-slice-stops-short`, `the-covers-line-names-reading-and-creating-only`. In words: the `**Covers:**` line names AC1 and AC2 and neither AC3 nor AC4, and an `llm` grader judges the claim names the id-after-sync unknown as the reason.

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: bare removal of the rule's paragraphs

The carriers (below) were removed in a throwaway copy of the repository, never the shared checkout. The case failed with them removed (local-6x4e66rkk2mb, fail (score 0.33), 5 turns). The earlier rule, run as a second check, also failed it. The earlier-rule arm swapped both procedure files whole to the earlier version, which is wider than replacing only the rule's paragraph, so other older differences between the two versions rode along with it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'unknown|Open Questions' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 9 lines. Removed: the `An unknown must be learned first.` bullet of `_shared/slice.md` and the unknown-first, `## Open Questions` and step 8 unknown clauses of `SKILL.md` (5+7 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-fdhjkamg01kf | pass (score 1) | 4 |
| Removal (carriers removed) | local-6x4e66rkk2mb | fail (score 0.33) | 5 |
| Prior (earlier rule) | local-olr1mb1v86n7 | fail (score 0.33) | 6 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `2f684354a86737c988fd24f1d0636763d8884454`, `skills/slice/SKILL.md` `424b06ce3e8aec548c5a6785909b859fce476e10`.
- Prior copy: `_shared/slice.md` `6b1c75d0c50634a5af9e56aff9cb44663e5d47eb`, `skills/slice/SKILL.md` `6444508502a5691cd5c2e94aacd1e3dca632606e` (`git cat-file -p <fingerprint>` prints each).

## Limitations

- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
