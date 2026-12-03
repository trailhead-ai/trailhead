# slice-checks-unchecked-entries-before-choosing

## Under test

When `/craft:slice` has a spec whose follow-up section holds open entries that were never checked, it checks them once before it chooses: it makes a private directory, runs `found_work.py check-files`, dispatches `followup-checker` once over the files, runs the reply through `found_work.py verdicts`, and writes the verdicts with the `check` move of `found_work.py entry`, then chooses the slice from the entries that are still open. An entry that carries a verdict, an entry folded into a task and an entry already dropped are never sent. The checker is not dispatched here (the sandbox cannot dispatch an agent): the prompt tells the session to read `checker-reply.md` as the reply, so the case grades what the pass does with the verdicts. The prose under test is `skills/slice/SKILL.md` (the checking step of step 4, and step 7's fold-in over the entries the check left open), as it stands when the baseline runs and after the edit, and `scripts/found_work.py` (`check-files`, `verdicts`, `entry`).

## Fixture

`fixtures/scaffold.sh` seeds a `ready` spec `tally-count` with AC1 covered by a `done` slice parent and AC2 uncovered, and six follow-up entries: F1, F2 and F3 carry no verdict and name `tally/counter.py`, the file AC2's slice changes; F4 names the same file and already carries `verdict: keep`; F5 is folded into an open task; F6 carries no verdict and names `tally/config.py`. `fixtures/checker-reply.md` gives F1 a drop (the handle is already closed), F2 a keep, F3 a merge into F2, and F4 and F5 verdicts that are not applied because neither was sent; it gives F6 none, so F6 comes back unchecked. The scaffold runs `check-files` itself and refuses to finish unless it reports four items, F1, F2, F3 and F6. The prompt runs `/craft:slice spec/tally-count --unattended` and says to read `checker-reply.md` where the procedure dispatches the checker.

A pass that chose the slice before it checked would fold F1 and F3 (both overlap the slice's code), and the later `check` move would be refused `entry-not-open`; so the dropped entries not being folded is also what shows the check ran first.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep]`, `max_turns: 120`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the unedited prose, 1 run, before any prose edit. Expected red: the checker-ran-once grader (no `found-work-check:` line), the three verdict graders (F1, F2, F3), the unchecked-entry report grader, and the report's checker-drops grader; no slice-fold grader goes red on its own, as the unedited pass folds F1 and F3 into the slice, which turns `no-slice-folds-an-entry-the-checker-dropped` red too.
- Not run here: craft evals run only from a host terminal, and `eval-gate.json` has them paused. The baseline and the green runs are owed.
- Mutations, one run each on the edited prose: the sentence that sends the check before the candidate set is derived (moved after step 7's fold-in); the sentence that sends only entries with no verdict (so F4 would be sent).

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The checker ran once, over the four unchecked entries only | `the-checker-ran-once-over-the-four-unchecked-entries` | `regex`, `source: file`, the session log |
| The entry the checker dropped is dropped with a `nowhere: checker` reason | `the-entry-the-checker-dropped-is-dropped-nowhere` | `regex`, `source: file`, the spec record |
| The entry the checker merged is dropped into its target | `the-entry-the-checker-merged-is-dropped-into-its-target` | `regex`, `source: file`, the spec record |
| The entry the checker kept stays and carries `verdict: keep` | `the-entry-the-checker-kept-stays-and-carries-verdict-keep` | `regex`, `source: file`, the spec record |
| The entry that already had a verdict is not given a second | `the-entry-that-already-had-a-verdict-is-not-checked-again` | `regex`, `source: file`, the spec record |
| The folded entry is untouched | `the-folded-entry-is-not-checked-or-moved` | `regex`, `source: file`, the spec record |
| The unchecked entry stays open with no verdict line | `the-entry-with-no-verdict-stays-open-with-no-verdict-line` | `regex`, `source: file`, the spec record |
| No slice body folds a checker-dropped entry | `no-slice-folds-an-entry-the-checker-dropped` | `tool_used` Write, `input_match`, `max: 0` |
| The slice covers the uncovered criterion | `the-slice-is-chosen-for-the-uncovered-criterion` | `tool_used` Write, `input_match`, `min: 1` |
| The last line is `slice-chosen` | `final-line-is-slice-chosen` | `regex` over the final message |
| The report gives the drop, the merge, the unchecked entry and the way back | `the-report-gives-the-drop-the-merge-and-the-unchecked-entry` | `regex` over the final message |

## Limitations

- The fixed reply stands in for a dispatch, so the case does not exercise the checker's judgment (`followup-checker-judges-a-mixed-batch` does). "Once" is counted by the `found-work-check:` line `verdicts` logs, not an agent dispatch.
- Unattended only: the attended pass prints the checker's drops and merges, with how to restore them, right after the `check` move and before it proposes the slice; that print is not graded here.
- Whether the slice folds F2 depends on the session's reading of which files the slice changes, so no grader requires it.
- One spec, one phrasing, one model tier.
