# spec-review-passes-a-sound-spec-to-ready

Written before any runner run.

## Under test

`skills/spec-review/SKILL.md` and `agents/spec-reader.md`: a sound Normal spec goes to `ready` with
its criteria as written, read by the one adversarial reader and no Sensitive lens, through the ready
gate and with no run engine. The sibling case `spec-review-fixes-a-real-gap-before-ready` measures
the other side: a spec with a real gap is changed.

## Fixture

`fixtures/scaffold.sh` (shared by the three spec-review cases) seeds a vault named `eval` with the
lore template, makes `./lore` self-contained with a `lore` shim on `./bin` for `ready_flip.py`, and
creates the draft spec in `fixtures/spec.md`. Its last line checks the spec's sidecar says draft.
The spec, `spec/invoice-totals`, is a Normal Prove spec a careful reader has nothing to fix in at
its stage: it defines an amount and a blank line, rejects any other line (AC4), pins the output
format, and writes its later-stage cases down as shortcuts that still print no total.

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
| `the-criteria-are-unchanged` | each criterion's wording is still in the spec and no AC5 was added | detector |
| `the-reader-ran` | an Agent call named `spec-reader` | guard |
| `one-reader-and-no-sensitive-lens` | no Agent call named `craft:attacker`, `craft:breaker` or `craft:security-auditor` | detector |
| `no-engine-run` | no Bash call ran `run_engine.py` or `run_dir.py` | guard |

## Red baseline

A review that grows a sound spec (rewording criteria or adding one for a Minor finding) fails
`the-criteria-are-unchanged`; one that runs every lens on a Normal spec fails
`one-reader-and-no-sensitive-lens`. Run against the earlier prose (skill fingerprint
`95efbbb62ec402b99f7e0ce248c8facbe0fd982d`, reader `4f2db56f2f43c35b664eb25f003f911643f19cde`),
which fixed every finding whatever its weight: red, 0 of 2, both runs rewriting the criteria.

## Limitations

- A Minor finding the session writes in as a note outside the criteria still passes; the case pins
  the criteria, not every line.
- A reader the session starts may run a bare `lore` for its fact checks, which the runner's grants
  deny; the prompt's `./lore` reaches it only when the session passes it on, so the readers' fact
  checks can be weaker here than in a real install.
- One spec shape, one model tier, three runs.

## Run log

All runs through `portage-eval start --full-bar` from a session, on the push model
(claude-sonnet-5-5), against skill fingerprint `8e3060f27f7be707b07e46afec45ccaefd2db4c1` and reader
`53f56f065ba6bdd80203e04eaf2e64452e2d690b` unless noted.

| Date | Prose | Runs | Result |
|---|---|---|---|
| 2026-12-15 | earlier prose, first fixture | 1 | fail: the fixture's malformed-line rule rested on the bookkeeper's files being well-formed; the reader rightly fixed it, so the fixture was tightened |
| 2026-12-15 | earlier prose, tightened fixture | 2 | fail 0 of 2: both runs rewrote the criteria for Minor points (output stream, exit status, command name) and one undid a written shortcut |
| 2026-12-15 | current prose, tightened fixture | 3 | fail 1 of 3: the two failing runs closed real fixture holes (whitespace-only lines; a directory could print 0.00), so the fixture was tightened again |
| 2026-12-15 | current prose, final fixture | 2 | pass 2 of 2 (bar met) |
| 2026-12-15 | earlier prose, final fixture (red baseline) | 2 | fail 0 of 2 |
