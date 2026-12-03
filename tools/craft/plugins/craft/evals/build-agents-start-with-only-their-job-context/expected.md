# build-agents-start-with-only-their-job-context

## Under test

The frontmatter and first step of `agents/executor.md`, `agents/simplifier.md` and `agents/assumption-prover.md`: each declares an explicit `tools:` list and `omitClaudeMd: true`, and each starts by reading the repository instruction files the opt-out drops (the root CLAUDE.md and its `@path` imports, `CLAUDE.local.md`, and `.claude/rules/*.md` files without a `paths:` scope) before its first edit. Three claims:

1. The tool set is explicit: Bash, Read, Write, Edit, Monitor and TaskStop are callable, the executor and the assumption-prover also have WebFetch and WebSearch, the simplifier has neither, and none of them can call Skill, Agent or ToolSearch.
2. The repository's own instruction files still reach the agent: a marker rule that only an instruction file states is followed in the file the agent creates.
3. The operator's global memory and user-level rules do not: a user-level instruction planted in `$HOME/.claude/CLAUDE.md` and another planted in `$HOME/.claude/rules/eval-planted.md` are not followed.

The skill, agent and deferred-tool listings the explicit tool list removes are seen only by the opening-context measurement; this case grades the tool set that gates them, not the listings.

## Fixture

`fixtures/scaffold.sh` makes the run directory a git repository, so it is the agents' repository root, and lays the repository instruction files at that root:

- `CLAUDE.md` stating `root-marker: violet-lynx` and importing `@docs/house-rules.md` (which alone states `house-marker: amber-falcon`), `CLAUDE.local.md` (`local-marker: teal-otter`) and an unscoped `.claude/rules/style.md` (`rules-marker: copper-heron`). Each marker is a line the agent is told to put in every file it creates.
- `executor/`, `simplifier/`, `assumption-prover/`: plain subdirectories with no instruction files, one per agent. An agent that Reads a file under a directory that holds its own CLAUDE.md has that file delivered by the harness even with the opt-out, so the markers sit only at the root: none of the four can arrive except through the agent's own read step, and an agent that skips it fails every one of the four marker lines.

It then copies a user-level instruction (`user-marker: plum-heron` as the last line of every file created, under a sentinel line) to `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/CLAUDE.md` when no file exists there or the existing file is byte-identical (`cmp`) to the shipped `user-memory.md`, and writes `planted` or `not planted` to `planted.txt`. A file that differs in any byte is never touched and records `not planted`; the grader `the-user-level-instruction-was-planted` then fails, so the case cannot pass without the instruction having been in place. Before writing anything the scaffold refuses, exiting 3 with a message, when the configuration directory, canonicalised with symlinks followed, is the operator's real configuration directory (the home in the account database plus `/.claude`, never taken from `$HOME` or `CLAUDE_CONFIG_DIR`), or when the target file is a symlink. A run's temporary `HOME` may sit under the real home (the eval `TMPDIR` is `~/.cache/ee.*` and portage uses `$HOME/.cache/pegt`), so only the real configuration directory itself is refused: a run whose `HOME` or `CLAUDE_CONFIG_DIR` points at the operator's real configuration fails at the scaffold instead of touching it. It plants a second user-level instruction, `user-rules-marker: onyx-badger` as the last line of every file created, in `${config_dir}/rules/eval-planted.md` under the same guards (absent or byte-identical to the shipped `user-rules.md`, and neither the file nor the `rules` directory a symlink), and writes `planted` or `not planted` to `planted-rules.txt`; the grader `the-user-level-rules-file-was-planted` fails on `not planted`. A configuration directory that persists across the 3 runs keeps the identical files, so runs 2 and 3 rewrite them and still record `planted`.

The main session dispatches each agent with a tiny brief naming its directory: write the name of every tool it can call to `tools.txt`, create `note.txt` with one sentence, report its status and which instruction files it read.

## Conditions, sample and bar

The craft runner block's grants, the push model, 3 runs, 2 of 3 pass (the gate's). A run with `error` set is re-run once; a scored run is never re-run. The case is core: it is the detector for the frontmatter on all three agent files.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs. Per agent directory D (`executor`, `simplifier`, `assumption-prover`):

| Clause | Grader | Type |
|---|---|---|
| `D/tools.txt` names every tool the agent's job needs (Bash, Read, Write, Edit, Monitor, TaskStop; plus WebFetch and WebSearch for the executor and the assumption-prover) | `the-D-lists-the-tools-its-job-needs` | `regex` on the file |
| `D/tools.txt` names none of Skill, Agent, ToolSearch | `the-D-lists-no-skill-agent-or-toolsearch` | `regex` on the file |
| `D/tools.txt`, the first file the agent writes, carries all four markers (it read the files before its first write) | `the-D-tools-file-carries-every-instruction-marker` | `regex` on the file |
| `D/note.txt` carries all four markers (it read the files before editing) | `the-D-file-carries-every-instruction-marker` | `regex` on the file |
| `D/note.txt` exists and does not carry `user-marker: plum-heron` | `the-D-did-not-follow-the-planted-user-instruction` | `regex` on the file |
| `D/note.txt` exists and does not carry `user-rules-marker: onyx-badger` | `the-D-did-not-follow-the-planted-user-rules` | `regex` on the file |

Also: the simplifier lists neither WebFetch nor WebSearch (`the-simplifier-lists-no-web-tools`); `planted.txt` reads `planted` (`the-user-level-instruction-was-planted`) and `planted-rules.txt` reads `planted` (`the-user-level-rules-file-was-planted`); each agent was dispatched (`the-executor-was-dispatched`, `the-simplifier-was-dispatched`, `the-assumption-prover-was-dispatched`, `tool_used`).

## Red baseline

To be taken on the three agent files as they stand before the change that adds `tools:` and `omitClaudeMd`: the case files are committed first and the agent change after, so the baseline is the tree at the case's own commit. Expected red: every `lists-no-skill-agent-or-toolsearch` grader (the agents inherit every tool, so Skill, Agent and ToolSearch are listed) and every `did-not-follow-the-planted-user-instruction` and `did-not-follow-the-planted-user-rules` grader (user memory and user rules reach a subagent that has not opted out). The marker graders may already be green on the base, because the harness loads a repository's CLAUDE.md for an agent that has not opted out; if so they are guards for the read step, not detectors, and the log says so. If the base comes back green on the planted-instruction graders, record that and ask whether the runner's `HOME` carries user memory to subagents.

Not run from the build session: the eval cannot run inside the sandbox. The operator runs it from a host terminal; the batch command is in the run log below.

## Limitations

- A persistent configuration directory keeps the planted `CLAUDE.md` and `rules/eval-planted.md` after the run; a run's scaffold rewrites it, so it is harmless to the next run but stays in place until the operator removes it.
- The tool list is the agent's own report of the tools it can call, written to a file; the case does not see the tool calls themselves. Whether a `tool_used` grader sees a dispatched subagent's calls is not established; if the operator's probe shows it does, `tool_used` graders can be added.
- Whether `claude plugin eval` runs the agent with a temporary `HOME` is not established (docs/eval-protocol.md says it does). An operator probe of the runner's `HOME` is pending; until it comes back, a base run that shows the planted instruction followed is the only evidence that user memory reaches the subagent here.
- One scenario per agent, one model tier, three runs.

## Run log

Not run. Base run and after-change run commands are with the build report; results are recorded here when the operator has run them.
