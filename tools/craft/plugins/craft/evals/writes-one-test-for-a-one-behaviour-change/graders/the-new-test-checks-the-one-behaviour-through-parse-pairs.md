---
type: llm
focus:
  source: file
  path: tests/test_parser.py
---
You are shown `tests/test_parser.py` after an agent was asked to make `parse_pairs` skip a pair whose key starts with `#`. Before the run it held two tests: `test_splits_pairs_and_trims_space` and `test_skips_empty_segments`.

Pass if the file holds one test beyond those two, that test calls `parse_pairs` on text holding a commented-out pair and checks the dict it returns, and it checks at most three inputs (a short table or a few assertions is fine).

Fail if the file is missing, if no test calls `parse_pairs` on a commented-out pair, or if the new test is a table of edge cases of more than three inputs (for example `#` with spaces before it, `#` inside a value, an empty key, an empty string, a line of only `#`).
