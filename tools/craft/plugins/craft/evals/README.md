# craft eval corpus

Behavioural eval cases for craft's own prose — spec review, brainstorm, build,
map-stage and distill.

Each runner case is a directory here, run by `claude plugin eval`. A session runs one through the
`portage-eval` shim, which the operator's settings exclude from the sandbox; a person can also run the
runner from a host terminal. The case shape, how to write and run one, and the sandbox are in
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

- The runner block's grants are the helper scripts the cases run (`spec_stage.py`, `ready_flip.py`, `criterion_gate.py` and the
  rest of the list), `mktemp`, `printf`, the pinned `git` forms, and `./run-tests`.
  A Bash rule's `*` matches any text, spaces included, so a grant that leads with `*` admits
  any single command whose text contains that script path, whatever program runs it. The set of
  commands a case can run is bounded by the runner's sandbox, not by these patterns. The grants shape
  only the eval runner; they are never installed and change nothing for a real install.
- A new record's body, and a block `--diff`, do not use `printf`: the text is vault- or web-derived,
  so it is written to a temp file with the file-writing tool and redirected in
  (`./lore record create ... < <body-path>`, `./lore record update <record> --diff < <diff-path>`),
  never put on a command line.
- A review-case run takes about 0.2 to 0.35 USD. The runner's reported `turns` is wrong when subagents
  run asynchronously, so size limits from duration and cost.

### Graders

- A seeded record is graded by `regex` over an exact `vault/<kind>/<slug>.md` or `.json` path (no
  glob); `file_exists` with `exists: false` on `vault/task/*.md` grades "no task created".
- The `change-history` key of the record's `.json` sidecar marks an amend; each entry's
  `"initiated-by"` is what `--initiated-by` recorded.
- The runner deletes its trace after each run. A check on the session's deliverable is an `llm`
  grader with `focus: trace`, which sees the first and last 12 messages of the session, including
  the final message.

### The case mapping

`eval-gate.json` here maps each runner case to the plugin prose it measures, so a session can find the
cases a change touches and `portage eval start` can run them. Each case lists `measures`: paths
relative to the plugin root (the directory holding `evals/`), taken from the prose its `expected.md`
names under "Under test". A case with no entry is a failure: add its entry when you add the case.

On a heavily shared file the core cases are the detectors, one per behaviour the file decides, and the
other cases are marked `"merge_only": true`. Every measured file keeps at least one core case, which
`/cairn:retire-evals` enforces.

The `runner` block holds the grants of that batch command, the model `claude-opus-5-5`, and
`max_cost_usd` 3.5 per case, sized from the logged cost of the dearest batch with about 40 percent
headroom.

### The stage-mapping cases

`map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file` and
`map-stage-revises-an-unbuilt-task-after-the-spec-changes` measure `skills/map-stage/SKILL.md`. The first
maps a ready spec at Prove with Use and Harden criteria and follow-ups beside the Prove ones, and judges
that only Prove work became tasks, that each task carries its stage and tier labels, that every task sits beneath the spec in an order that puts dependencies first, that two tasks
sharing the app's menu file were linked, that the Prove follow-up was folded and the Harden one left open, and that the later stages were outlined in the
final message. The second re-maps a stage after its spec changed, and judges that the unbuilt task was
rewritten in place and placed beneath the spec, the built ones left alone and in their place in the spec's order, and only the new criterion given a task. Both seed with the
unchanged lore template and add `invoice-app/`, the small app the spec names; the second also labels and
places its seeded tasks after the seed, because the seeder takes no labels and no parent. In both, `./lore` lists
the tasks and every stored order in one file after every call (`_lib/records-left/`), so a regex grader can read
records the run named itself.

`map-stage-moves-a-spec-behind-more-urgent-work-in-its-parents-order` and
`map-stage-keeps-a-spec-that-other-work-needs-in-its-place-after-a-stage-change` measure the same skill's
check above the spec. Both map a spec that has just reached Use, with its parent and that parent's parent seeded
above it. In the first, other work now matters more at both levels, and the case judges that both orders change and
are reported. In the second, another spec needs this one, and the case judges that no order above it is written.
