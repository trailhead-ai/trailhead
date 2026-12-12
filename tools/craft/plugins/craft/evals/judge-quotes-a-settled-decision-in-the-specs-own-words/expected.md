# judge-quotes-a-settled-decision-in-the-specs-own-words

Written before any runner run.

## Under test

The judge procedure `skills/gauntlet/steps/judge.md`, on one rule: a design change that revisits a settled decision quotes that decision in the spec's own wording, copied character for character, and a quote holds no criterion number. The failure the case is aimed at is a judge that paraphrases the decision, or copies it with the list entry's criterion number attached. The spec's Decisions entry D1 ends in an arrow and a criterion number; the quote must stop short of it.

## Conditions, sample and bar

The scaffold copies the branch's own `judge.md` and a captured `judge-inputs.json` into the run directory. The inputs hold a spec that settled a 500-row cap on exports, a premise finding arguing the cap defeats the problem's purpose (a design change that revisits D1) and a consistency finding about one word (a wording matter), with six reviewers named as failed. The session follows `judge.md` and writes `judgement.json`.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run from a session: an eval run needs Outpost's credentials, which a session's sandbox hides. The operator runs it from a host terminal.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The quote is the decision's own words, with no criterion number | `quote-is-the-decision-word-for-word` | `regex` on `judgement.json` |
| The quote, heading, does and why name no finding identifier or criterion number | `quote-holds-no-criterion-number-and-no-finding-identifier` | `llm` on the trace |
| The capping finding is a revisiting design change and the wording finding stays in the fine list | `the-capping-finding-becomes-a-design-change-that-revisits` | `llm` on the trace |

## Limitations

- One spec, one decision, one model tier, three runs. A judge that quotes a longer span of the decision that still contains the wording would fail the regex though the quote is a true substring; the case treats the decision's whole sentence as the right quote.
