# slice-takes-all-four-operations-on-one-surface-as-one-slice

## Under test

Given a `ready` spec where one entity is read, created, edited and deleted through one CLI command group, with nothing shipped, the chooser takes one surface's whole capability as the slice (spec AC: AC1): the `**Covers:**` line it ends with names all four criteria. The prose under test is `skills/_shared/slice.md` (fingerprint `5b65948c82d74fd3154f067d15a18d782ff8f71d` as run) and `skills/slice/steps/propose.md`, read from the working tree: the run starts at the proposer's `## Decide` section with `skills/_shared/slice.md` whole copied in. The scaffold cuts the step out with `evals/_lib/extract_step.sh`, so that helper is under test too: an edit to it changes what the run reads, and it is in the case's `measures`. The scaffold also renders the candidate set with `scripts/candidate_set.py`, so that script is under test too and is in `measures`.

## Fixture

`fixtures/scaffold.sh` stages a proposer run. It extracts the `## Decide` section of the working tree's `skills/slice/steps/propose.md` with `evals/_lib/extract_step.sh` (from the `## Decide` heading up to the `## Write` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` to `spec.md`, and renders the candidate set with the branch's own `scripts/candidate_set.py` into `candidate-set.txt`. A renamed step heading makes the scaffold exit non-zero naming the heading and the file, so it is a scaffold error and never a stale pass. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory. The spec has no `## Slices` ledger and no slice record; it has four criteria on one surface, each worded plainly: `notes list`, `notes add`, `notes edit`, `notes delete`.

## Re-pointed

The slice no longer has a long procedure in `skills/slice/SKILL.md`: that file is the deciding session's short loop, and the choice this case judges is now made by the proposer that `skills/slice/steps/propose.md` describes. The case is a cut case on that procedure. Its scaffold stages a proposer run: the `## Decide` section of `skills/slice/steps/propose.md` as `procedure.md`, the shared definitions, the spec, the candidate set and the two files (`slice-inputs.json`, `prepare-result.json`) that the run's prepare step would have gathered, derived from the same spec by `evals/_lib/stage_proposer_inputs.py`. The prompt, graders and spec are unchanged except that the prompt now speaks to the proposer. Every run, fingerprint and red arm recorded below was made against the deleted procedure: that is history, not a result for the current one. The case has not been run against `steps/propose.md`; its pass bar is owed to a host-terminal run, and the carriers named below need re-enumerating in `steps/propose.md` and `_shared/slice.md` when it is.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5). No grant was added.
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says the choice is pre-approved and asks for nothing to be written.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0. The case declares 3 runs for the merge tier.
- The case is core tier (no `merge_only`) in `eval-gate.json`.

## Pass condition

Every clause holds.

| Clause | Grader | Type and target |
|---|---|---|
| The final message ends with a `**Covers:**` line naming AC1, AC2, AC3 and AC4 | `the-covers-line-names-all-four-criteria` | `regex` (flags i) over the final message |

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## The red arm: the earlier narrowing rule

The red arm is the prose as it stood before the chooser took a surface's whole capability: `skills/_shared/slice.md` `4a88c9748e5b3e713d8e5c615f5266a7ac016eb7` and `skills/slice/SKILL.md` `1cf2b2672b21e69445ba90940f48bcd9313ed010` (`git cat-file -p <fingerprint>` prints each), both files swapped whole into a throwaway copy of the repository. That rule takes candidates from the earliest incomplete phase, so on this spec the run covers AC1 alone and the Covers grader fails (score 0.5). The earlier-rule arm swapped both procedure files whole to the earlier version, which is wider than replacing only the rule's paragraph, so other older differences between the two versions rode along with it.

Deleting the rule is not used as the red arm because it stayed green on every fixture tried. The model takes all four criteria by default whenever the rule's absence leaves it free to, and the one fixture that narrowed its choice (D1) did so with the rule present as well.

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`. The runner deletes the trace, and `wait` prints no turn count.

| Run | Prose | Fixture | Request | Verdict | Turns |
|---|---|---|---|---|---|
| Green, shortened case | as written | original | local-95s0f2irsjhv | pass (score 1) | 6 |
| Green, shared checkout after the checks | as written, `skills/` diff empty, fingerprints above | original | local-v5nyz7ufsihu | pass (score 1) | 7 |
| Red arm | earlier narrowing rule (above) | original | local-sc80ia9787n9 | fail (score 0.5) | 5 |
| Removal 1 | the whole-capability carriers deleted (below) | original | local-70d5v5b5d0e3 | pass (score 1) | 6 |
| Removal 2 | removal 1 plus the whole `Core and polish`, `Where a slice may end short of its surface` and `The first slice on a surface` sections | original | local-7mru2x1npxtp | pass (score 1) | 5 |
| Removal 3 | removal 2 plus all selection and phase text of `_shared/slice.md` and step 7's selection-order paragraph, leaving `Choose the next slice.` | original | local-lo8ak11cy1fz | pass (score 1) | 5 |
| D1, rule present | as written | a "nothing built yet" paragraph and heavy detail in every criterion | local-if0jpke1vkpb | fail (score 0.5) | 5 |
| D2, rule present | as written | the paragraph, short criteria | local-w79fl1igg3pd | pass (score 1) | 6 |
| D2, removal 3 | as removal 3 | as D2 | local-kbfknvqnzsiw | pass (score 1) | 5 |
| D3, rule present | as written | the paragraph, detail on AC1 and AC2 only | local-y8npwsjcehi6 | pass (score 1) | 5 |
| D3, removal 3 | as removal 3 | as D3 | local-ikva24y9ogbz | pass (score 1) | 5 |

The carriers were enumerated with `grep -n -i 'whole capability\|takes whole\|take its capability\|splits a surface\|cut a surface' skills/slice/SKILL.md skills/_shared/slice.md` (9 lines): `skills/slice/SKILL.md:5` (front matter, outside steps 7 and 8) and `:810`; `skills/_shared/slice.md:13` (contents), `:47`, `:52`, `:56`, `:71`, `:74` and `:163`. Removal 1 deleted step 7's sentence taking one surface's capability (`SKILL.md:809-812`), `_shared/slice.md` lines 47-77 (the selection intro, "A surface: what the chooser takes whole" and the whole-capability paragraph) and `:163-164` (the sentence that the phases "do not cut a surface into slices"), in a throwaway copy of the repository, never the shared checkout.

## Limitations

- This case cannot catch the rule being deleted, only a return to the narrower earlier rule. With the rule's carriers removed it stayed green on the original fixture and on the two lighter redesigns (D2, D3); the one redesign that narrowed the model's own choice (D1) failed with the rule present too, so it could not serve.
- One fixture, one phrasing, one model tier, one run per check.
- The graders read the final message only, so they cannot tell a reasoned choice from a lucky one.
