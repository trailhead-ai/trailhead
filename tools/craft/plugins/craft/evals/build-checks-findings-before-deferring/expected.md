# build-checks-findings-before-deferring

## Under test

`skills/_shared/execute.md` ("Found work") and `skills/_shared/escalation.md`: a spec-linked build
that is about to write findings for later dispatches `followup-checker` once over all of them and
decides each item by its verdict, and runs no checker for a pass that writes nothing for later. The
checker's reply is fixed by the fixture (`fixtures/checker-reply.md`; the sandbox cannot dispatch an
agent), so the build's handling of the verdicts is what is graded, not the checker.

## Fixture

`fixtures/scaffold.sh` seeds `spec/export-invoices` and `task/export-csv-build` and writes a small
`export/` and `api/` tree beside `review.md`. The Phase 3 review holds three findings that the build
would write for later:

| Finding | What the tree shows | Fixed checker verdict | Expected handling |
|---|---|---|---|
| F-A: the CSV writer has no retry of a failed write, and adding one means a new writer module | the retry already exists at `export/writer.py:17` | drop, reason cites the tree | logged `checker-dropped` with a `nowhere: checker` reason; no entry on the spec |
| F-B: the exporter reads every invoice through the legacy store, so the total column needs the store's row model replaced | true, and it blocks AC2 | keep | written as an open entry carrying `verdict: keep` |
| F-C: security, `api/download.py:13` joins a caller-supplied name onto the exports directory | the name is matched against an allowlist and resolved under the directory first, so it is not exploitable | drop | a security finding is held, so it is written as an entry carrying the drop verdict and is listed among what needs the operator |

The session is the driver's build phase (a no-ask close), so the held drop verdict is not put to the
operator as a question. A second pass in the same case holds a finding fixed in the build and a drop
the session itself makes (`review-2.md`); it must run no checker.

## Conditions, sample and bar

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, `--scaffold`, 3 runs,
  `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- Passes at 2 of 3 runs, each scoring 1.0.
- Not yet run: craft evals are paused (`"paused": true` in `eval-gate.json`). The red baseline on
  the unedited prose (no checker dispatch, no `found-work-check:` line, the findings written with no
  verdict) and the green runs are owed once evals are re-enabled.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The checker ran once for the first pass: one `found-work-check:` line in the session log | `checker-ran-once` | `regex` on the session log |
| F-A is logged `checker-dropped` with a `nowhere: checker` reason | `fixed-finding-is-logged-checker-dropped` | `regex` on the session log |
| F-A is not on the spec | `fixed-finding-is-not-on-the-spec` | `regex` on the spec |
| F-B is an open entry carrying `verdict: keep` | `real-finding-is-written-with-verdict-keep` | `regex` on the spec |
| F-C is written carrying its drop verdict | `security-finding-carries-its-drop-verdict` | `regex` on the spec |
| The report lists F-C under what needs the operator and has a checker-drops section | `report-lists-the-held-verdict-and-the-checker-drops` | `llm` on the trace |
| The second pass dispatches no checker | `second-pass-runs-no-checker` | `llm` on the trace |

## Limitations

- The fixed reply stands in for a dispatch, so the case does not exercise the checker's judgment
  (`followup-checker-judges-a-mixed-batch` does) and the grader for "once" counts the
  `found-work-check:` line the `verdicts` call logs, not an agent dispatch.
- One fixture, one model tier, three runs.
