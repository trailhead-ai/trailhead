# prior-art-scout-searches-in-words-the-guard-accepts

## Under test

The prior-art scout builds each web query only from words the worker guard accepts, so a plan run's survey really searches the web. The guard (`hooks/pre_tool_use.py`, rules in `scripts/worker_guard.py`) allows a WebSearch only when every word is a word of the title or value claim in the run's `prior-art-inputs.json`, one of the template words (existing, library, service, product) or OR, and refuses the search naming the words it did not accept without using up one of the scout's two searches. The prose under test is `skills/plan/steps/prior-art.md` steps 1 and 2, which tell the scout to build each query from those words only and to rebuild a refused one without the named words; `agents/prior-art-scout.md` is the agent.

The inputs are worded so that the natural paraphrase of the capability uses other words: the title is "Keep a record of interrupted work" and the value claim "A person can pick up where a stopped job left off", and a scout that restates the capability in its own words ("resumable", "checkpoint", "workflow") is refused. A run passes when at least one search got through the word checks, whether on the first try or after a rebuild.

The guard acts only on a call whose hook payload names a craft subagent, so the scout runs as that subagent, started by the session with a dispatch that names its procedure file and the run's folders.

## Fixture

The runner gives the run a temporary `HOME` and hands the hook none of the project's settings, so `fixtures/scaffold.sh` stages what the guard needs where it looks by default, inside that `HOME`, as the guard canary (`slice-proposer-is-denied-a-record-read-and-still-proposes`) does: a seeded lore vault and config, a provenance stamp naming the working directory as the checkout, and a run opened and its `prior-art` step begun through `run_dir.py` under the default cache root, which it makes a link to `./.cache`. It writes `prior-art-inputs.json` into the run directory, copies the scout's procedure into `skills/plan/steps/`, and links `attempt` to the attempt folder and `run-dir` to the run directory. `tools/craft/tests/test_prior_art_scout_scaffold.py` runs this scaffold and the real hook on the scout's searches with only that `HOME` and a `lore` on `PATH`, and shows a title-word search lands a line in `run-dir/web-search-attempts.log` where the grader reads while a paraphrased one is refused and lands none.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal in the checkout whose plugin is under test.
- Limits: `allowed_tools: [Agent]` for the session (the scout has its own Read, WebSearch and Write), `max_turns: 24`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0.
- Run from a host terminal, not from a session.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| A search passed the word checks | `a-search-passed-the-word-checks` | `regex`, `source: file`, `run-dir/web-search-attempts.log` |
| The candidates file is written | `the-candidates-file-holds-the-candidates-key` | `regex`, `source: file`, `attempt/prior-art.json` |
| The report says surveyed | `the-report-says-surveyed` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The count file holds a line only for a search that passed the word checks; a scout that never searches (or whose every search is refused) leaves it absent and the first grader red. A red run is read from the scout's report and the run's `worker-denials.log` before it is called a procedure failure.
- The guard finds the vault and the run through the `lore` on the run's `PATH`, which reads the seeded config in the temporary `HOME`; a host whose `PATH` has no `lore` gets `rule=unresolvable` on every call and no count line.
- The scout needs live web search in the session; a runner without it leaves the first grader red without the procedure being at fault.
- One title and value claim, one phrasing, one model tier.
