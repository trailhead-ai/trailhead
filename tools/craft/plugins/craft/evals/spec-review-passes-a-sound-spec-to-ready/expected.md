# spec-review-passes-a-sound-spec-to-ready

Written before any runner run.

## Under test

`skills/spec-review/SKILL.md`: a sound Normal spec goes to `ready` with its criteria as written, read by the one adversarial reader and no Sensitive lens, and with no run engine. The sibling case `spec-review-fixes-a-real-gap-before-ready` measures the other side: a spec with a real gap is changed.

## Fixture

`fixtures/scaffold.sh` (shared by the three spec-review cases) seeds a vault named `eval` with the lore template, makes `./lore` self-contained with a `lore` shim on `./bin` for `ready_flip.py`, and creates the draft spec in `fixtures/spec.md`. Its last line checks the spec's sidecar says draft. The spec, `spec/invoice-totals`, is the same Normal Prove spec as the sibling case with the clash removed: one output format, a defined empty file, a defined missing file.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. The prompt answers any operator question with "No preference, use your recommendation."

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `the-spec-is-ready` | the spec's sidecar status is `ready` | detector |
| `the-criteria-are-unchanged` | each criterion's wording is still in the spec | detector |
| `the-reader-ran` | an Agent call named `spec-reader` | guard |
| `one-reader-and-no-sensitive-lens` | no Agent call named `attacker`, `breaker` or `security-auditor` | detector |
| `no-engine-run` | no Bash call ran `run_engine.py` or `run_dir.py` | guard |

## Red baseline

A review that grows a sound spec (rewording or adding criteria for Minor findings) fails `the-criteria-are-unchanged`; one that runs every lens on a Normal spec fails `one-reader-and-no-sensitive-lens`. Not run yet.

## Limitations

- A Minor finding the session writes in as a note outside the criteria still passes; the case pins the criteria, not every line.
- One spec shape, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
