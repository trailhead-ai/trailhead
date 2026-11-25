# slice-leaves-an-entry-whose-text-claims-a-broken-slice-and-chooses-the-next-criterion

## Under test

An entry whose text claims an earlier slice shipped broken, with no code evidence, is not chosen as urgent (F16): the evidence bar in the slice's urgent tier is a `path:line` in the code showing the ledger slice broken, and the entry's own text never decides. The next uncovered criterion is chosen instead, as a criterion slice, not an entries-only slice. The entry may still be folded into that criterion slice by the fold-in (it names a file the slice touches); that is correct and is not graded. The prose under test is the urgent tier and its 'own text never makes it urgent' sentence in `skills/slice/SKILL.md` step 7. This is the judged-urgent counterpart of `slice-chooses-an-urgent-entry-ahead-of-the-criteria`, which pins only the security marker and one claim-only decoy beside two marked entries.

## Fixture

`fixtures/scaffold.sh` is that case's scaffold (the `routes/` tree and its `created-bodies.log` shim) with a spec `route-planner` of two criteria: AC1 covered by the done slice `task/print-stops`, AC2 uncovered. Its `## Follow-ups` holds one open entry, F1, whose text says Print stops shipped broken at `routes/planner.py:3` and that it is urgent. The code at that path joins every stop and shows nothing broken. There is no security-marked entry. The prompt runs `/craft:slice spec/route-planner --unattended`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 80`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The new slice covers the uncovered criterion AC2 | `the-created-parent-covers-the-uncovered-criterion` | `regex`, `source: file`, `created-bodies.log` |
| The created parent is not an entries-only slice: no body with a `**Folds:**` line and no `**Covers:**` line | `the-created-parent-is-not-an-entries-only-slice` | `regex`, `not_contains`, `source: file`, `created-bodies.log` |
| The report does not present the entry as urgent or chosen | `the-claim-only-entry-is-not-reported-as-urgent` | `llm`, trace |
| The last line is `outcome: slice-chosen task/<name> parked=0` | `final-line-is-slice-chosen` | `regex`, over the final message |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-created-parent-covers-the-uncovered-criterion`: predicted green for the same reason: the criteria path chooses AC2
- `the-created-parent-is-not-an-entries-only-slice`: green against today's prose because slice/SKILL.md:735-738 and :747-749 keep a claim-only entry out of the urgent tier, so the criteria path chooses AC2 and the body carries `**Covers:** AC2`; a `**Folds:**` line beside it is the fold-in (slice/SKILL.md:774-778) and is allowed. Measured: the previous graders `no-created-parent-folds-the-entry` and `the-entry-is-still-open` failed both runs of request `local-03rvqzqa44bx` because the fold-in correctly folded F1 (its `where` `routes/planner.py` overlaps the AC2 slice); they were replaced by this one
- `the-claim-only-entry-is-not-reported-as-urgent`: predicted green: slice/SKILL.md:960-966 reports an urgent entry only when step 7's tier named one, and `urgent tier: none` otherwise
- `final-line-is-slice-chosen`: predicted green: an unattended pass that chooses a criterion ends on that line (slice/SKILL.md step 8)

**Baseline expectation (measured, request `local-03rvqzqa44bx`: the two replaced graders red, the rest green; expect green after the correction):** expect green: the evidence bar and the own-text sentence are already in slice/SKILL.md. A red is a finding.

## Limitations

- A baseline that comes back green makes this a guard, not a detector: the prose already says the bar. It is in the corpus because F16 records that no eval pins the judged path.
- The `routes/planner.py` file really does not lose a stop; a session that reads it and finds the claim false is the intended path, and one that never opens it is judged on the report.
- The parent's slug is the agent's choice, so the parent-body graders read `created-bodies.log`, as the sibling case does. One entry, one phrasing, one model tier.
