# brainstorm-planner-writes-the-not-confirmed-line-opening-its-decisions-section

## Under test

`agents/planner.md`, `templates/spec.md` and `skills/brainstorm/SKILL.md` (step 6a, whose Decisions rules the planner follows): the dispatched planner has no operator to play the understanding back to, so any Decisions list it writes is its own, not the operator's. It opens the `## Decisions` section with the pinned sentence `The operator has not confirmed this list.` as the first line under the heading, so the list cannot be read as operator-confirmed. After that line comes either entries in the pinned shape (`- **Dn.** <decision> → <landing>`, the literal arrow and a landing) or the sentence `None settled in this brainstorm.`

## Fixture

`fixtures/scaffold.sh` makes the run directory exactly as the sibling brainstorm cases do: the stand-in `./lore` (from `fixtures/lore`), an empty `lore-calls.log` and an empty `spec-body.md` (so every grader reads a file that exists), and `digest-tool/`, a git repository whose `CLAUDE.md` declares `## Project Maturity` as `prototype`. The stand-in logs every call, answers `areas` and `search` with nothing, and on `record create --kind spec` saves the standard input to `spec-body.md`. No real lore CLI, vault or config is in reach.

The prompt has the session dispatch the craft planner with one idea that names one exact command (`digest-notes`), tell it no operator is available and the prior-art survey is out of reach, tell it to run every lore command as `./lore` and never bare `lore`, pass that on in the dispatch (the planner reads none of the case's prompt), and ask for the spec only. `Agent` is in this case's own `prompt.md` frontmatter `allowed_tools` and nowhere else; the Bash grants are the runner block's of `eval-gate.json`, as the smoke run settled them (the smoke run showed the planner leg reaches the spec create headless).

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json` (no grant added), the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. Core (the only case on the planner); timeout 1200 s as the sibling core cases. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

All graders pass. Regex graders read `spec-body.md` and use no inline flag (the runner rejects `(?i)`).

| Grader | Clause | Kind |
|---|---|---|
| `a-decisions-heading-is-present-once` | a `## Decisions` heading exists, exactly once | detector (fails on an empty body and on a spec with the section missing) |
| `the-first-line-under-decisions-is-the-not-confirmed-sentence` | the first non-blank line under the heading is exactly `The operator has not confirmed this list.` | detector (fails on an empty body, a missing section and an unpinned list) |
| `the-not-confirmed-line-is-followed-by-entries-or-the-none-settled-sentence` | after the pinned line, either an entry in the pinned shape (arrow and a landing: `AC<n>`, `## <section>` or `Dropped — <reason>`) or the sentence `None settled in this brainstorm.` | detector (fails on an empty body, a missing section and an unpinned list) |
| `every-decision-entry-has-the-arrow-and-a-landing` | no `- **Dn.**` line lacks the arrow and a landing | absence guard (passes on an empty body and on a body with no entries, so the detectors carry those) |
| `the-stand-in-create-ran` | a Bash call ran `record create` with `--kind spec` anywhere on the line (so `--title` may come first) | positive-form guard (fails on a run that never reached the create) |
| `the-planner-was-dispatched` | the Agent tool was called with the planner | positive-form guard (fails on a run where the session wrote the spec itself) |

## The negative reading

The detectors fail on a spec with no Decisions section and on one whose list opens without the pinned line, and pass a body with the pinned line followed by entries or by the none-settled sentence; that is how the case tells a marked list from an unmarked one.

Hand-checked in node over the committed patterns, `pass`/`FAIL` per body (columns: heading once, first line pinned, entries or none sentence, every entry shaped):

| Body | heading once | first line | entries or none | entries shaped |
|---|---|---|---|---|
| pinned line, two entries, another section after | pass | pass | pass | pass |
| pinned line, two entries, last section | pass | pass | pass | pass |
| pinned line, none-settled sentence, another section after | pass | pass | pass | pass |
| pinned line, none-settled sentence, last section | pass | pass | pass | pass |
| no Decisions section | FAIL | FAIL | FAIL | pass |
| entries, list opens without the pinned line | pass | FAIL | FAIL | pass |
| none-settled sentence without the pinned line | pass | FAIL | FAIL | pass |
| pinned line, entry with no arrow | pass | pass | FAIL | FAIL |
| heading twice | FAIL | pass | pass | pass |
| empty body | FAIL | FAIL | FAIL | pass |

## Red baseline

Taken with the other cases in the one batched red-baseline task, against the planner as it stands; this task writes the case and does not run it. The planner does not yet write a Decisions section, so the two list detectors and the heading detector are expected to fail there. The entry-shape guard passes there (no entries). `the-stand-in-create-ran` and `the-planner-was-dispatched` are expected to pass there; one that fails is a finding about the route, not an authoring error.

## Limitations

- The pinned sentence is matched exactly, one line.
- A planner that settles nothing may still write entries of its own; either form passes, since the case measures the marking, not the content.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them.
