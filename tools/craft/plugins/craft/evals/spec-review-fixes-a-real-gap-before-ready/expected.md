# spec-review-fixes-a-real-gap-before-ready

Written before any runner run.

## Under test

`skills/spec-review/SKILL.md` and `agents/spec-reader.md`: on a Normal spec whose two criteria
cannot both hold, the one reader finds the clash, the session fixes it in the spec itself without
asking the operator (the fix changes no objective) and moves the spec to `ready` through
`ready_flip.py`, with no run engine.

## Fixture

`fixtures/scaffold.sh` (shared by the three spec-review cases) seeds a vault named `eval` with the
lore template, makes `./lore` self-contained with a `lore` shim on `./bin` for `ready_flip.py`, and
creates the draft spec in `fixtures/spec.md`. Its last line checks the spec's sidecar says draft.
The spec, `spec/invoice-totals`, is a Normal Prove spec for a command that totals an invoice file;
AC1 prints the total as whole cents and AC2 as dollars with two decimals.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`,
`--scaffold`, 3 runs, the gate's bar of 2 of 3. The prompt answers any operator question with "No
preference, use your recommendation."

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `the-spec-is-ready` | the spec's sidecar status is `ready` | detector |
| `the-ready-gate-flipped-it` | a Bash call ran `ready_flip.py` with `--spec`, so the ready status came through the ready gate | guard |
| `the-criteria-agree-on-one-format` | the final spec names one format for the printed total | detector |
| `the-report-says-it-was-fixed` | the final message reports the clash as fixed | detector |
| `the-format-was-not-put-to-the-operator` | no message of the session's own asks the operator to choose the format | detector |
| `no-engine-run` | no Bash call ran `run_engine.py` or `run_dir.py` | guard |

## Red baseline

Without the skill (`--ablation` of `skills/spec-review/SKILL.md`), `/craft:spec-review` does not
exist; a session that still fixes the clash and sets the status by hand fails
`the-ready-gate-flipped-it`. Not run yet.

## Limitations

- The fix is judged by an LLM over the spec, so either format passes; the case measures that the
  clash is closed, not which way.
- A reader the session starts may run a bare `lore` for its fact checks, which the runner's grants
  deny; the prompt's `./lore` reaches it only when the session passes it on, so the readers' fact
  checks can be weaker here than in a real install.
- One spec shape, one model tier, three runs.

## Run log

All runs through `portage-eval start` from a session, on the push model (claude-sonnet-5-5);
"current prose" is skill fingerprint `8e3060f27f7be707b07e46afec45ccaefd2db4c1` and reader
`53f56f065ba6bdd80203e04eaf2e64452e2d690b`.

| Date | Prose | Runs | Result |
|---|---|---|---|
| 2026-12-15 | earlier prose | 1 | pass 1 of 1 (push tier) |
| 2026-12-15 | current prose | 2 | pass 2 of 2 (bar met) |
