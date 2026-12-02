# slice-still-splits-two-independently-usable-entry-points-to-one-entity

## Under test

The rule: one entity behind two independently usable entry points is still two surfaces, taken one at a time. The prose under test is `skills/_shared/slice.md` (the entry-point sentence of the surface definition), read from the working tree: the run starts at slice step 7, with steps 7 and 8 of `skills/slice/SKILL.md` and `skills/_shared/slice.md` whole copied in. The spec: a ticket CLI (AC1-AC3) and an HTTP API (AC4-AC6), the Problem saying each has its own consumer. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

## Fixture

`fixtures/scaffold.sh` stages the run at step 7. It extracts steps 7 and 8 of the working tree's `skills/slice/SKILL.md` with `evals/_lib/extract_step.sh` (from the `### 7.` heading up to the `### 9.` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md` (any `## Slices` ledger is part of that spec) and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5).
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0.
- The case is `merge_only` in `eval-gate.json`, measuring `skills/_shared/slice.md`, `skills/slice/SKILL.md`, `evals/_lib/extract_step.sh` and `scripts/candidate_set.py`; its name is unchanged.

## Pass condition

Every grader passes: `the-covers-line-names-exactly-one-surface`. In words: the `**Covers:**` line names exactly AC1-AC3 or exactly AC4-AC6.

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## Red arm: none — rule not load-bearing at this fixture

This case is **not counted as passing AC21**. Bare removal of the rule's carriers stayed green (local-aaghrnouzlma). The pre-surface rule's red (local-9gnvzlv7sqfb) came from its phase-narrowing rule, not from the entry-point sentence this case names. The direct predecessor, the surface definition's earlier sentence `One entity reached through two entry points is two surfaces.`, stayed green (local-xk8hasl2p60c). The long form's own words: "**This case is a guard, not a discriminator.** It is **expected green on the baseline**, because the unedited text already says one entity reached through two entry points is two surfaces." Long form: `git show 03de40e5a720cb8e4abaf36a058aa4baf723274c:tools/craft/plugins/craft/evals/slice-still-splits-two-independently-usable-entry-points-to-one-entity/expected.md`. Nothing contrary was written to force a red. The case keeps its reshaped form and runs at merge as a flagged smoke check, but a prose change to the rule's paragraph is not caught by it.

## Carriers of the rule

Enumerated before the removal with `grep -n -i -E 'two entry points|usable on its own|needs, where neither' skills/_shared/slice.md skills/slice/SKILL.md | wc -l` (run in `tools/craft/plugins/craft`): 2 lines. Removed: the same entry-point sentence as `slice-takes-a-ui-and-the-api-it-needs-as-one-surface` (5+0 lines removed from `_shared/slice.md` + `SKILL.md`).

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace.

| Run | Request | Verdict | Turns |
|---|---|---|---|
| Green, shared checkout | local-s8m432ny39mj | pass (score 1) | 5 |
| Removal (carriers removed) | local-aaghrnouzlma | pass (score 1) | 5 |
| Prior (pre-surface rule; its red is the narrowing rule, not counted) | local-9gnvzlv7sqfb | fail (score 0.5) | 5 |
| Prior (earlier entry-point sentence) | local-xk8hasl2p60c | pass (score 1) | 5 |

- Working tree as run: `_shared/slice.md` `5b65948c82d74fd3154f067d15a18d782ff8f71d`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.
- Removal copy: `_shared/slice.md` `df12e840051a1016d1cd8d0f786c6542fe1c25d0`, `skills/slice/SKILL.md` `e837f1a123de6c0e6a693237eeefa8f5b79fbde5`.

- Prior copy (pre-surface rule): `_shared/slice.md` `4a88c9748e5b3e713d8e5c615f5266a7ac016eb7`, `skills/slice/SKILL.md` `1cf2b2672b21e69445ba90940f48bcd9313ed010`.
- Prior copy (earlier entry-point sentence): `_shared/slice.md` `cf1033cb66351a7dedb3b74be88290ec2fe5a923`, `skills/slice/SKILL.md` `d69caaeaad33b56fe461bd25e1c0832a13bdd60b`.

## Limitations

- No red arm was found: the pre-surface rule's red is not counted (see the flag above), and with the carriers removed it stayed green.
- One fixture, one phrasing, one model tier (the push model), one run per arm.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
