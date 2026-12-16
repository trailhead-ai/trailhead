# craft eval corpus

Behavioural eval cases for craft's own prose — spec review, brainstorm, build and the executor,
the council lenses, and the follow-up and stage machinery.

Each runner case is a directory here, run by `claude plugin eval` from a host terminal (a session's
sandbox hides Outpost's credentials, so the eval commands stop there and ask the operator to run
them from a terminal). The case shape, how to write and run one, and the sandbox are in
`docs/eval-protocol.md` — read it before adding a case. Results, with per-case evidence and
limitations, go in each case's `expected.md`.

## Runner cases

Every directory here with a `case.yaml` is run by `claude plugin eval`, and `eval-gate.json` lists
each with the prose it measures. The case format, the runner's flags and the live-state snapshot
rule are in `docs/eval-protocol.md`, and the graders and lore seeding in
`tools/lore/plugins/lore/evals/README.md`; this section covers what a craft case needs on top.

```
<case-name>/
    case.yaml        schema_version "1.1", name, runs, context: {scaffold_script: fixtures/scaffold.sh}
    prompt.md        frontmatter allowed_tools, max_turns, timeout_seconds; then the task
    graders/         one file per grader
    expected.md      the pass condition, conditions, sample and bar, committed alone before any run
    fixtures/
        seed.sh          the lore template (tools/lore/plugins/lore/evals/scaffold.sh), unchanged
        scaffold.sh      runs seed.sh, then makes ./lore self-contained (below)
        records.json     the records to seed
        review.md        (review cases) the finished review the prompt points at
```

### The scaffold

A craft-plugin child's sandbox exposes only the craft plugin, so the lore template's `./lore`
wrapper, which execs the lore plugin by absolute path, fails with "No such file or directory".
`fixtures/scaffold.sh` therefore runs `seed.sh` (the vault and a wrapper), copies
`tools/lore/plugins/lore/{cli,lore}` into `./lore-plugin/`, rewrites `./lore` to exec
`./lore-plugin/cli/lore`, and writes a bare `CLAUDE.md`. It finds the repo seven directory levels
above its own `fixtures/` directory, as the template does. `./lore record show`, `record amend` and
`record create` all write and read in a child.

### Running a batch

The batch command is the one in `docs/eval-protocol.md`'s step-by-step path, which is already a
craft command: set `--case` to the case, `--runs 3`, and `--max-cost-usd` from the costs below.

- The runner block's grants are the helper scripts the cases run (`found_work.py`, `covers_gate.py`,
  `spec_stage.py`, `ready_flip.py`, `run_block.py`, `criterion_gate.py` and the
  rest of the list), `mktemp`, `printf`, the pinned `git` forms, and `./run-tests`.
  A Bash rule's `*` matches any text, spaces included, so a grant that leads with `*` admits
  any single command whose text contains that script path, whatever program runs it. The set of
  commands a case can run is bounded by the runner's sandbox, not by these patterns. The grants shape
  only the eval runner; they are never installed and change nothing for a real install.
- A new record's body, and a block `--diff`, do not use `printf`: the text is vault- or web-derived,
  so it is written to a temp file with the file-writing tool and redirected in
  (`./lore record create ... < <body-path>`, `./lore record update <record> --diff < <diff-path>`),
  never put on a command line.
- A consult run takes about 2 minutes and about 0.75 USD (its limits are
  `allowed_tools: [Skill, Agent, Read, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 420`). A
  review-case run takes about 0.2 to 0.35 USD. The runner's reported `turns` is wrong when subagents
  run asynchronously, so size limits from duration and cost.

### Graders

- A seeded record is graded by `regex` over an exact `vault/<kind>/<slug>.md` or `.json` path (no
  glob); `file_exists` with `exists: false` on `vault/task/*.md` grades "no task created".
- The `change-history` key of the record's `.json` sidecar marks an amend; each entry's
  `"initiated-by"` is what `--initiated-by` recorded.
- The runner deletes its trace after each run. A check on the council's deliverable is an `llm`
  grader with `focus: trace`, which sees the first and last 12 messages of the session, including
  the final message.

### The gate mapping

`eval-gate.json` here maps each runner case to the plugin prose it measures, so
`portage eval-gate plan` can select the cases a branch touches. Each case lists `measures`: paths
relative to the plugin root (the directory holding `evals/`), taken from the prose its `expected.md`
names under "Under test". A case with no entry is a failure: add its entry when you add the case.

A case marked `"merge_only": true` runs before merge, not on every push. On a heavily shared file the
core cases are the detectors, one per behaviour the file decides, and the other cases are
`merge_only`. A case that also measures a file with no `merge_only` case, or that runs past the 540 s
gate budget, stays core, and every measured file keeps at least one core case. Say which tier a new
case is in when you add it.

The `runner` block holds the grants of that batch command, the model `claude-opus-5-5`, and
`max_cost_usd` 3.5 per case, sized from the logged cost of the dearest batch with about 40 percent
headroom.

### The stage-mapping cases

`map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file` and
`map-stage-revises-an-unbuilt-task-after-the-spec-changes` measure `skills/map-stage/SKILL.md`. The first
maps a ready spec at Prove with Use and Harden criteria and follow-ups beside the Prove ones, and judges
that only Prove work became tasks, that two tasks sharing the app's menu file were linked, that the
Prove follow-up was folded and the Harden one left open, and that the later stages were outlined in the
final message. The second re-maps a stage after its spec changed, and judges that the unbuilt task was
rewritten in place, the built one left alone, and only the new criterion given a task. Both seed with the
unchanged lore template and add `invoice-app/`, the small app the spec names; the second also labels its
seeded tasks with their stage after the seed, because the seeder takes no labels.
