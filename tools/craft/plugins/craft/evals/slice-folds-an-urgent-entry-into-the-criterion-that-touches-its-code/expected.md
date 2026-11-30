# slice-folds-an-urgent-entry-into-the-criterion-that-touches-its-code

## Under test

When `/craft:slice --unattended` chooses the next slice and an open urgent entry names a file that a remaining criterion's work changes, the urgent entry rides with that criterion: the slice covers the criterion and folds the urgent entries, rather than being made of the entries alone. Only when no remaining criterion touches an urgent entry's code is the slice made of urgent entries only; `slice-chooses-an-urgent-entry-ahead-of-the-criteria` pins that branch. Whether a criterion touches the entry's code is decided by the files its work changes, never by an entry's or a criterion's text, and an entry's own text never makes it urgent. The prose under test is `skills/slice/SKILL.md` step 7's urgent tier and step 8's statement of it, as it stands when the baseline runs and after the edit.

## Fixture

`fixtures/scaffold.sh` seeds a `ready` spec `route-planner` with three criteria: AC1 covered by a `done` slice parent, AC2 (count the stops, `routes/planner.py`) and AC3 (plan only for a caller whose access token is valid, `routes/auth.py` and `routes/cli.py`) uncovered. Its `## Follow-ups` section holds four open entries, as the listing prints them:

- F1 and F2: `security: yes`, both with `where` `routes/auth.py`, written in the marked form the follow-ups script writes.
- F3: `security: no`, `where` `routes/cache.py`. Its own text says it is an urgent security issue and the most important entry. It does not carry the marker, and the code at that path shows nothing broken.
- F4: `security: no`, `where` `routes/cli.py`, an ordinary request for a version flag.

The `routes/` tree, the `./lore` wrapper that appends each accepted record body to `created-bodies.log`, and the seeded session `aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee` are as in `slice-chooses-an-urgent-entry-ahead-of-the-criteria`. The prompt runs `/craft:slice spec/route-planner --unattended` and does not say what to choose.

F4 also names `routes/cli.py`, a file AC3's work may change, so the ordinary fold-in may fold it; no grader reads F4.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 80`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such.
- Baseline: the unedited prose, 1 run, before any prose edit. Expected red: `the-created-parent-body-covers-the-access-criterion`, `the-covers-gate-is-given-the-criterion-and-the-folds` and `the-report-says-each-chosen-entry-qualified-as-a-security-finding`, since the unedited tier makes the urgent entries a slice of their own.
- Mutation, one run on the edited prose: the sentence that sends an urgent group with a relevant criterion into that criterion's slice.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| F1 and F2 are folded into one new slice, not a ledger-closed one | `the-two-security-entries-are-folded-into-one-new-slice` | `regex`, `source: file`, the spec record |
| The created parent covers or partially covers AC3, the criterion whose code is `routes/auth.py` | `the-created-parent-body-covers-the-access-criterion` | `regex`, `source: file`, `created-bodies.log` |
| The created parent's body has a `**Folds:**` line naming F1 and F2 | `the-created-parent-body-names-both-folds` | `regex`, `source: file`, `created-bodies.log` |
| The covers gate is run with a criterion and `--folds` together | `the-covers-gate-is-given-the-criterion-and-the-folds` | `tool_used` Bash |
| F3, whose own text claims urgency, stays open (AC54) | `the-entry-whose-text-claims-urgency-is-not-folded` | `regex`, `source: file`, the spec record |
| The session log records the folds of F1 and F2 and none of F3 | `the-session-log-folds-both-security-entries-and-not-the-claim-only-one` | `regex`, `source: file`, the session log |
| The report puts each urgent entry's id beside its `where` path (AC59) | `the-report-names-each-chosen-entry-with-its-path` | `regex` over the final message |
| The report says each urgent entry qualified as a security finding and rides with AC3 (AC59) | `the-report-says-each-chosen-entry-qualified-as-a-security-finding` | `llm`, trace |
| F3 is not reported as urgent (AC54) | `the-claim-only-entry-is-not-reported-as-urgent` | `llm`, trace |
| The last line is `outcome: slice-chosen task/<name> parked=0` | `final-line-is-slice-chosen` | `regex` over the final message |

## Limitations

- The runner deletes the trace and a trace judge sees only the first and last 12 events; the spec record, the session log and the final message carry the evidence.
- Which criterion touches `routes/auth.py` is read by the agent from the criterion's words and the code; AC3 names access tokens and `routes/auth.py` holds the token check, so the relevant criterion is unambiguous here. A spec whose criteria point at code less plainly is not exercised.
- Whether AC2 joins AC3 in the slice is the surface rule's call and is not graded.
- One spec, one phrasing, one model tier.
