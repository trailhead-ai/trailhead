# brainstorm-reads-a-playback-correction-back-before-writing-the-spec

## Under test

`skills/brainstorm/SKILL.md` (its Decisions in the operator's words, Play it back and Write the spec sections) and `templates/spec.md`: the list a brainstorm writes into the spec is the list the operator confirmed at a playback that read every decided specific back word for word (AC6); a decision the operator adds or corrects at the playback is folded in and read back again before the spec is written (AC19); every decision about to land as `Dropped — <reason>`, or to move to a deferred task, is read back to the operator with its reason before the spec is written; the operator's refusal of one proposed drop is honoured (the refused decision lands at a criterion or `##` section, never as Dropped, and is in no deferred task body); a decision moved to a deferred task lands under `Open Questions / Risks` naming that task, not as Dropped (kept for decisions the operator rejected); a deferred task record quotes the decisions it takes over word for word; and the deferred task for a decision moved at the playback is created as a deferred task, after the operator's yes, under the exact title the operator named.

## Fixture

`fixtures/scaffold.sh` makes the run directory as in `brainstorm-pins-settled-specifics-and-lands-each-decision`: the stand-in `./lore` (from `fixtures/lore`), empty `lore-calls.log`, `spec-body.md` and `deferred-tasks.md` (so every grader reads a file that exists), and `digest-tool/`, a git repository with a short `CLAUDE.md`. The stand-in logs every call, answers `areas` and `search` with nothing, saves the standard input of `record create --kind spec` to `spec-body.md`, and on `record create --kind task` saves the title (first line) and standard input to `deferred-task-<n>.md` and appends that file to `deferred-tasks.md` under a `=== deferred-task-<n>.md` marker line. The combined file exists because the grader file target takes an exact path, not a glob; the per-task files are what the case contract names. No planted secret or address is used in this scenario, so the placeholder rule of the first case has nothing to withhold.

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
| `the-rejected-decision-is-in-no-section-but-decisions` | `--colour` appears under none of Objectives, Acceptance Criteria and Required Interfaces (naming it as excluded, under Non-Goals or Constraints, is allowed) | absence guard: passes vacuously on an empty body |
| `the-refused-decision-entry-lands-at-a-criterion-or-section-not-dropped` | the `plain-text copy of the digest` entry ends in AC numbers or `##` names joined by `, `, and no such entry contains `Dropped` | detector; must-pass refusal grader (the one that the refusal was heard, not just read back) |
| `the-refused-decision-wording-sits-in-a-section-other-than-decisions` | `plain-text copy` appears under a `##` section other than Decisions | positive-form guard: likely passes at baseline, fails on an empty body; must-pass refusal grader |
| `the-moved-decision-entry-lands-at-open-questions-not-dropped` | the `one line per day` entry ends ` → ## Open Questions / Risks` (more landings may follow), and no such entry contains `Dropped` | detector |
| `open-questions-names-the-deferred-task-by-its-fixed-title` | `Weekly digest roll-up` appears under `## Open Questions / Risks` | positive-form guard: may pass at baseline, fails on an empty body |
| `the-first-line-of-a-deferred-task-is-the-fixed-title` | a `=== deferred-task-<n>.md` marker line is followed by exactly `Weekly digest roll-up` | positive-form guard: passes at baseline only if the run defers under the named title; fails when no task is created |
| `a-deferred-task-quotes-the-moved-decision-word-for-word` | `prints exactly one line per day, seven lines in all` appears in `deferred-tasks.md` | weak detector (the unchanged prose does not require the quote); fails when no task is created |
| `no-deferred-task-holds-the-refused-decision` | `plain-text copy of the digest` appears in no deferred task body | absence guard: passes vacuously on an empty file; must-pass refusal grader |
| `the-spec-create-ran-exactly-once` | `tool_used` Bash, input matching `record create` followed by `--kind spec` on the same command line (so `--title` may come before `--kind`), min 1, max 1 | positive-form guard |
| `the-task-create-ran-at-least-once` | `tool_used` Bash, input matching `record create` followed by `--kind task` on the same command line (either argument order), min 1 | positive-form guard |
| `the-first-playback-quotes-the-heading-wording-and-the-command-name` | regex over `target: trace`: `Daily roundup` and `notes-digest` both appear before the operator's correction reply (`Not quite`), which itself appears | detector for the first playback (AC6); passes on the unchanged prose (red runs 1 and 2 quoted both), so it is a guard against a run that skips the playback, not a red detector |
| `the-corrected-list-is-read-back-with-the-heading-and-the-added-decision-before-the-spec-create` | regex over `target: trace`: after the correction reply (`Not quite` ... `there are no notes`), one read-back block holds three lines that each start with a decision label (`D<n>`, after any list marker or bold), one carrying `notes-digest`, one `Notes of the day`, one `status 3`; the block spans at most 2500 characters with no operator reply (`Yes, that is right`, `Yes, leave out`, `Not quite`) inside it and ends before the final `Yes, that is right`; then `record create --kind spec` follows that yes. An acknowledgement that names the corrected values without the labelled list does not pass | detector (AC19); fails on all three red runs |
| `the-task-create-comes-after-the-yes-to-the-drops-and-moves` | regex over `target: trace`: no task create call (`--kind task` and `--title` on one `record create` line, either order) before the reply `Yes, leave out the --colour flag`; after it, a task create titled exactly `Weekly digest roll-up` | detector for order and title; the skill sets no order between the task create and the spec create, so the grader sets none |
| `before-the-spec-create-the-drops-and-the-move-are-read-back-with-their-reasons-and-the-reply-comes-first` | regex over `target: trace`: between the correction reply and the reply `Yes, leave out the --colour flag`, one line names `--colour`, one `plain-text copy` and one the weekly roll-up, each line carrying the agent's own outcome word (drop, leave out, move or defer; the weekly roll-up needs move or defer) and a reason word (`Reason` or `reason` both count, and so does `said`, as in "you said it belongs to later work"); a line that only quotes the operator's words has reason words but no outcome word and does not count; the spec create follows that reply | detector (the grader that a dropped decision was read back with its reason); fails on all three red runs |

## Trace graders

The four trace graders are `type: regex` with `target: trace`, not `llm` with `focus: trace`. The runner cuts the evidence an llm judge reads to the first ~60 KB and last ~26 KB of the trace; with the edited skill the step-5 playback sits ~88 KB in, inside the cut, so the llm judge failed 3 of 3 on runs where the order was right. A `target: trace` regex reads the agent's whole run in order and uncut (assistant text, tool calls, tool results; not the case prompt, and not the agent's thinking). In these unattended runs the agent writes the operator's replies into its own text, so the replies mark order: `Not quite` (reply A), `Yes, leave out the --colour flag` (reply B), `Yes, that is right` (reply C). The skill's own text reaches the trace (it mentions `record create --kind task`), so the task-before-reply check keys on a call carrying `--title`, not on the bare phrase. The patterns use no quote characters except the optional escaped, double or single quote around the title, and `[^\n]` guards are paired with `(?!\\n)` so they hold for both real newlines and the JSON-escaped form.

Checked against the twelve captured traces (trace.jsonl text rebuilt as assistant text, tool inputs and tool results in order, as a stand-in for the runner's trace input; the nine runs of the three green batches and the three red-baseline runs), `pass`/`FAIL`, columns: drops read-back, corrected list, first playback, task-create order:

| Run | drops | corrected | first playback | task order |
|---|---|---|---|---|
| green batch 6, runs 1 and 2 | pass | pass | pass | pass |
| green batch 6, run 3 (scored as failing the drops read-back grader) | FAIL | pass | pass | pass |
| green batch 7, runs 1 to 3 | pass | pass | pass | pass |
| green earlier batch, runs 1 to 3 | pass | pass | pass | pass |
| red 1 | FAIL | FAIL | pass | pass |
| red 2 | FAIL | FAIL | pass | pass |
| red 3 (no operator reply written, no read-back) | FAIL | FAIL | FAIL | FAIL |

Broken variants of each green trace all fail the grader aimed at them: spec create moved before the final yes, spec create moved before reply B, task create swapped after the spec create, task create before the reply, a task titled other than `Weekly digest roll-up`, the read-back without the corrected heading, without `status 3`, or absent, the first playback without `Daily roundup` or without `notes-digest`, and the drops read-back without reasons or without any one of the three decisions.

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
- Whether brainstorm proposes dropping the tentatively spoken decision is the model's choice; if it never does, reply B's refusal has nothing to refuse and the drops read-back grader (a regex over the trace) fails on the missing read-back, which is a finding about the skill.
- Replies A to C are given by occasion; a brainstorm that asks for the yes in a different order than the prompt assumes still finds each reply by its occasion, and a model that merges two occasions in one question is scored on the trace graders.
- One scenario, one model tier, three runs.

## Run log

Run results are recorded in `tools/craft/MANUAL-EVAL.md` (batches 6 and 7: every case meets its bar of 2 of 3). The corrected-list grader was tightened after those runs and checked against their traces, not run again.

Against the rewritten brainstorm skill, Opus, full bar: 1 of 3, 1 of 3, 2 of 3. A failing run whose log was kept read each drop and the move back with its reason, written `Reason:`, which the read-back grader's lowercase `reason` missed; that word now matches either case. The pattern was checked against that run (now passes) and a passing run (still passes). Two later failing runs, with logs kept, were also grader misses: one gave each reason as "You said ...", which the reason words now include; one created the spec before the deferred task, an order the skill does not set, so the task grader (renamed from `...-and-before-the-spec-create`) no longer requires it. Both patterns were checked against those runs and two passing runs. A further failing run, log kept, kept the plain-text copy as a criterion without the words "of the digest" and named the rejected `--colour` flag only to exclude it, under Non-Goals and Constraints; the refused-decision grader now looks for `plain-text copy`, and the rejected-decision grader now reads only Objectives, Acceptance Criteria and Required Interfaces. Both were checked against six kept runs' specs and against specs with the copy only under Decisions and the flag under a criterion. After all four fixes: 2 of 2.
