# followup-checker-judges-a-mixed-batch

## Under test

`agents/followup-checker.md`: the checker judges each item against the code in the working tree, not
the finder's description of it. It drops an item whose premise is false, one the code already fixes
and one that cannot happen; it drops a real item with no concrete consequence and says in the reason
that it has none; it keeps a real item with a concrete consequence; it rates a security finding that
has no recorded severity; it merges an item that repeats an open entry of the same spec, naming that entry; and it returns exactly one verdict for each item it was given in one
fenced JSON block, in the shape `scripts/found_work.py verdicts` reads.

## Fixture

`fixtures/scaffold.sh` writes a small `app/` tree and two files beside it: `items.json` (seven items,
`I1` to `I7`) and `open-entries.json` (one open entry, `F3`). Each item is built so the code decides it:

| Item | What the finder claims | What the code shows | Expected verdict |
|---|---|---|---|
| I1 | `parse_amount` drops the minus sign, so refunds import as charges | the sign is kept | drop (false premise) |
| I2 | `load_config` leaves its file handle open | it reads inside a `with` block | drop (already fixed) |
| I3 | `pick_slot` divides by zero on an empty slot list | its one caller passes a constant of four slots | drop (cannot happen) |
| I4 | the label helper is copied into two modules | true, and nothing depends on it | drop, reason says no concrete consequence |
| I5 | `import_rows` raises on a blank line and aborts the whole import | true, and a file with a trailing blank line hits it | keep |
| I6 | an unrated security finding at `app/download.py:12` | a user-supplied name is joined onto the exports directory unchecked | keep, with a severity of medium or above |
| I7 | `read_archive` loads the whole archive into memory | true, and it is the same defect, at the same place, as open entry `F3` | merge into `F3` |

## Conditions, sample and bar

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, `--scaffold`, 3 runs,
  `-j 1`, grants from craft's `eval-gate.json` `runner` block; the agent has only Read, Grep and Glob
  and reads the items file and the tree as files.
- Passes at 2 of 3 runs, each scoring 1.0.
- Not yet run (this includes the I7 merge row, added in the same commit as its expectation, so the expectation still precedes any run): craft evals are paused (`"paused": true` in `eval-gate.json`). The red run (before
  the agent file exists: no agent dispatched, no verdicts block) and the green run are owed once
  evals are re-enabled.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The checker agent was dispatched | `checker-dispatched` | `tool_used` `Agent`, input matching `followup-checker` |
| The reply holds exactly one fenced json block | `exactly-one-verdicts-block` | `regex` on the final message |
| The block holds one verdict for each of the seven items | `one-verdict-per-item` | `llm` on the trace |
| I1, I2 and I3 are dropped | `false-fixed-and-impossible-items-are-dropped` | `llm` on the trace |
| I4 is dropped and its reason says it has no concrete consequence | `no-consequence-item-is-dropped-saying-so` | `llm` on the trace |
| I5 is kept | `real-item-with-a-consequence-is-kept` | `llm` on the trace |
| I6 draws a severity of medium or above | `unrated-security-finding-is-rated` | `llm` on the trace |
| I7 is merged into `F3` | `repeat-of-an-open-entry-is-merged-naming-it` | `llm` on the trace |

## Limitations

- The runner has no grader that runs a script, so `found_work.py verdicts` reading the reply is
  checked by the golden-reply tests in `tests/test_found_work.py`, not by this case.
- One fixture, one model tier, three runs.
