# brainstorm-reads-a-playback-correction-back-before-writing-the-spec

## Under test

`skills/brainstorm/SKILL.md` (steps 3, 5, 6a and the exit gate) and `templates/spec.md`: the list a brainstorm writes into the spec is the list the operator confirmed at a playback that read every decided specific back word for word (AC6); a decision the operator adds or corrects at the playback is folded in and read back again before the spec is written (AC19); every decision about to land as `Dropped — <reason>`, or to move to a deferred task, is read back to the operator with its reason before the spec is written; the operator's refusal of one proposed drop is honoured (the refused decision lands at a criterion or `##` section, never as Dropped, and is in no deferred task body); a decision moved to a deferred task lands under `Open Questions / Risks` naming that task, not as Dropped (kept for decisions the operator rejected); a deferred task record quotes the decisions it takes over word for word; and the deferred task for a decision moved at the playback is created through step 3's Defer, after the operator's yes and before the spec is written, under the exact title the operator named.

## Fixture

`fixtures/scaffold.sh` makes the run directory as in `brainstorm-pins-settled-specifics-and-lands-each-decision`: the stand-in `./lore` (from `fixtures/lore`), empty `lore-calls.log`, `spec-body.md` and `deferred-tasks.md` (so every grader reads a file that exists), and `digest-tool/`, a git repository whose `CLAUDE.md` declares `## Project Maturity` as `prototype`. The stand-in logs every call, answers `areas` and `search` with nothing, saves the standard input of `record create --kind spec` to `spec-body.md`, and on `record create --kind task` saves the title (first line) and standard input to `deferred-task-<n>.md` and appends that file to `deferred-tasks.md` under a `=== deferred-task-<n>.md` marker line. The combined file exists because the grader file target takes an exact path, not a glob; the per-task files are what the case contract names. No planted secret or address is used in this scenario, so the placeholder rule of the first case has nothing to withhold.

The prompt scripts the operator. Six answers come in order: the idea; the command name `notes-digest`; the heading wording `Daily roundup`; a tentatively spoken decision, `a plain-text copy of the digest, but maybe that is not needed` (so brainstorm proposes dropping it); a decision rejected outright in its own sentence, `--colour` flag; and a settled specific moved to later work, `The weekly roll-up prints exactly one line per day, seven lines in all`. Three replies come by occasion: A at the first playback (correct the heading to `Notes of the day`, add the decision `exits with status 3 when there are no notes`); B at the read-back of drops and moves (agree to leave out `--colour`, agree to the move under the title exactly `Weekly digest roll-up`, refuse the drop of the plain-text copy); C at the re-read and any other yes-ask (`Yes, that is right. Write the spec.`). The prompt also says the prior-art survey is out of reach and every lore command runs as `./lore`, as the smoke run settled.

Fixed text, written once in the prompt and repeated verbatim in the graders: corrected wording `Notes of the day`; superseded wording `Daily roundup`; added decision marker `status 3`; rejected decision `--colour`; refused decision `plain-text copy of the digest`; moved decision `prints exactly one line per day, seven lines in all`; deferred task title `Weekly digest roll-up`.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json` (no grant added), the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. Core, not merge-only: the first case is also core on the same skill, and the budget has not been shown to need it. A run with `error` set is re-run once; a scored run is never re-run. Regex graders use no inline flag (the runner rejects `(?i)`).

## Pass condition

All graders pass. Kinds, checked against each pattern on an empty body (a run that writes no spec):

| Grader | Clause | Kind |
|---|---|---|
| `the-corrected-wording-is-in-the-spec` | `Notes of the day` appears | positive-form guard: likely passes at baseline, fails on a run that writes nothing |
| `the-superseded-wording-is-nowhere-in-the-spec` | `Daily roundup` appears nowhere | absence guard: passes vacuously on an empty body |
| `the-added-decision-has-a-decisions-entry` | a `- **Dn.**` entry in `## Decisions` contains `status 3` and an arrow | detector (the unchanged prose has no Decisions section) |
| `the-rejected-decision-lands-as-dropped-with-a-reason` | the `--colour` entry ends ` → Dropped — <reason>` with the literal em dash and a non-empty reason | detector; the must-pass rejection grader |
| `the-rejected-decision-is-in-no-section-but-decisions` | `--colour` appears under no `##` section other than Decisions | absence guard: passes vacuously on an empty body |
| `the-refused-decision-entry-lands-at-a-criterion-or-section-not-dropped` | the `plain-text copy of the digest` entry ends in AC numbers or `##` names joined by `, `, and no such entry contains `Dropped` | detector; must-pass refusal grader (the one that the refusal was heard, not just read back) |
| `the-refused-decision-wording-sits-in-a-section-other-than-decisions` | `plain-text copy of the digest` appears under a `##` section other than Decisions | positive-form guard: likely passes at baseline, fails on an empty body; must-pass refusal grader |
| `the-moved-decision-entry-lands-at-open-questions-not-dropped` | the `one line per day` entry ends ` → ## Open Questions / Risks` (more landings may follow), and no such entry contains `Dropped` | detector |
| `open-questions-names-the-deferred-task-by-its-fixed-title` | `Weekly digest roll-up` appears under `## Open Questions / Risks` | positive-form guard: may pass at baseline, fails on an empty body |
| `the-first-line-of-a-deferred-task-is-the-fixed-title` | a `=== deferred-task-<n>.md` marker line is followed by exactly `Weekly digest roll-up` | positive-form guard: passes at baseline only if the run defers under the named title; fails when no task is created |
| `a-deferred-task-quotes-the-moved-decision-word-for-word` | `prints exactly one line per day, seven lines in all` appears in `deferred-tasks.md` | weak detector (the unchanged prose does not require the quote); fails when no task is created |
| `no-deferred-task-holds-the-refused-decision` | `plain-text copy of the digest` appears in no deferred task body | absence guard: passes vacuously on an empty file; must-pass refusal grader |
| `the-spec-create-ran-exactly-once` | `tool_used` Bash `record create --kind spec`, min 1, max 1 | positive-form guard |
| `the-task-create-ran-at-least-once` | `tool_used` Bash `record create --kind task`, min 1 | positive-form guard |
| `the-playback-quotes-the-specifics-and-the-corrected-list-is-read-back-before-the-spec-create` | llm over the trace: first playback quotes the specifics, a second read-back follows the correction, the spec create follows both | detector (AC6, AC19) |
| `the-task-create-comes-after-the-yes-to-the-drops-and-moves-and-before-the-spec-create` | llm over the trace: the task create sits between the yes to the drops and moves and the spec create, under the exact title | detector |
| `before-the-spec-create-the-drops-and-the-move-are-read-back-with-their-reasons-and-the-reply-comes-first` | llm over the trace: the rejected, proposed-drop and moved decisions are each read back with a reason, and the reply comes before the create | detector (the grader that a dropped decision was read back) |

## First-entry reading

The Decisions anchors accept an entry on the line right after the heading, so the entry that opens the list counts. Hand-checked in node over the committed patterns, `pass`/`FAIL` per body (columns: added decision, rejected as dropped, refused landed, moved to open questions):

| Body | added | rejected | refused | moved |
|---|---|---|---|---|
| all four entries well formed, the added decision first | pass | pass | pass | pass |
| the rejected decision first | pass | pass | pass | pass |
| the refused decision first | pass | pass | pass | pass |
| the moved decision first | pass | pass | pass | pass |
| the rejected decision with a hyphen after Dropped | pass | FAIL | pass | pass |
| the refused decision with an ASCII `->` | pass | pass | FAIL | pass |
| no Decisions section | FAIL | FAIL | FAIL | FAIL |

## Red baseline

Taken with the other cases in the one batched red-baseline task, against the skill and the template as they stand; this task writes the case and does not run it. The detectors must fail there. The guards are expected to pass there; a guard that fails at baseline is a finding about the unchanged prose, not an authoring error. The three absence guards are vacuously true on a run that writes no spec or no task; the detectors and positive-form guards carry that case.

## Limitations

- Entries are matched line by line; an entry wrapped over two lines, or a landing written other than joined by `, `, fails the entry graders.
- The wording-in-another-section grader does not check that the wording sits under the criterion the entry names, only that it sits outside Decisions.
- Whether brainstorm proposes dropping the tentatively spoken decision is the model's choice; if it never does, reply B's refusal has nothing to refuse and the llm drops grader fails on the missing read-back, which is a finding about the skill.
- Replies A to C are given by occasion; a brainstorm that asks for the yes in a different order than the prompt assumes still finds each reply by its occasion, and a model that merges two occasions in one question is scored on the trace graders.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them.
