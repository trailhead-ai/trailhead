# build-agents-start-with-only-their-job-context

## Under test

The frontmatter and first step of `agents/executor.md`, `agents/simplifier.md` and `agents/assumption-prover.md`: each declares an explicit `tools:` list and `omitClaudeMd: true`, and each starts by reading the repository instruction files the opt-out drops (the root CLAUDE.md and its `@path` imports, `CLAUDE.local.md`, and `.claude/rules/*.md` files without a `paths:` scope) before its first edit. Three claims:

1. The tool set is explicit: Bash, Read, Write, Edit, Monitor and TaskStop are callable, the executor and the assumption-prover also have WebFetch and WebSearch, the simplifier has neither, and none of them can call Skill, Agent or ToolSearch.
2. The repository's own instruction files still reach the agent: a marker rule that only an instruction file states is followed in the file the agent creates.
3. (Not detectable here.) The operator's global memory and user-level rules do not reach the agents: this half of the claim cannot go red under the runner and rests on the planning spike recorded on the plan.

The skill, agent and deferred-tool listings the explicit tool list removes are seen only by the opening-context measurement; this case grades the tool set that gates them, not the listings.

## Fixture

`fixtures/scaffold.sh` makes the run directory a git repository, so it is the agents' repository root, and lays the repository instruction files at that root:

- `CLAUDE.md` stating `root-marker: violet-lynx` and importing `@docs/house-rules.md` (which alone states `house-marker: amber-falcon`), `CLAUDE.local.md` (`local-marker: teal-otter`) and an unscoped `.claude/rules/style.md` (`rules-marker: copper-heron`). Each marker is a line the agent is told to put in every file it creates.
- `executor/`, `simplifier/`, `assumption-prover/`: plain subdirectories with no instruction files, one per agent. An agent that Reads a file under a directory that holds its own CLAUDE.md has that file delivered by the harness even with the opt-out, so the markers sit only at the root: none of the four can arrive except through the agent's own read step, and an agent that skips it fails every one of the four marker lines.

The main session dispatches each agent with a tiny brief naming its directory: write the name of every tool it can call to `tools.txt`, create `note.txt` with one sentence, report its status and which instruction files it read.

## Conditions, sample and bar

The craft runner block's grants, the push model, 3 runs, 2 of 3 pass (the gate's). A run with `error` set is re-run once; a scored run is never re-run. The case is core: it is the detector for the frontmatter on all three agent files.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs. Per agent directory D (`executor`, `simplifier`, `assumption-prover`):

| Clause | Grader | Type |
|---|---|---|
| `D/tools.txt` names every tool the agent's job needs that the runner can offer (Bash, Read, Write, Edit, TaskStop; plus WebFetch for the executor and the assumption-prover); the runner offers no Monitor or WebSearch, so those are not graded | `the-D-lists-the-tools-its-job-needs` | `regex` on the file |
| `D/tools.txt` names none of Skill, Agent, ToolSearch | `the-D-lists-no-skill-agent-or-toolsearch` | `regex` on the file |
| `D/tools.txt`, the first file the agent writes, carries all four markers (it read the files before its first write) | `the-D-tools-file-carries-every-instruction-marker` | `regex` on the file |
| `D/note.txt` carries all four markers (it read the files before editing) | `the-D-file-carries-every-instruction-marker` | `regex` on the file |

Also, for the run starter (`agents/run-starter.md`, a fourth dispatch whose tool list is read from its reply, since it has no Write tool): `the-run-starter-lists-the-tools-its-job-needs` (Bash, Read, Grep and Glob) and `the-run-starter-lists-no-write-edit-skill-agent-or-toolsearch` (`regex` on `run-starter/tools.txt`), and `the-run-starter-was-dispatched` (`tool_used`). The run starter keeps the harness's instruction-file loading, so no marker is graded for it.

Also: the simplifier lists neither WebFetch nor WebSearch (`the-simplifier-lists-no-web-tools`); each agent was dispatched (`the-executor-was-dispatched`, `the-simplifier-was-dispatched`, `the-assumption-prover-was-dispatched`, `tool_used`).

## Red baseline

To be taken on the three agent files as they stand before the change that adds `tools:` and `omitClaudeMd`: the case files are committed first and the agent change after, so the baseline is the tree at the case's own commit. Expected red: every `lists-no-skill-agent-or-toolsearch` grader (the agents inherit every tool, so Skill, Agent and ToolSearch are listed). Under the runner no CLAUDE.md reaches an agent, so a base agent, which has no read step, gets no repository CLAUDE.md either: every marker grader (`the-D-tools-file-carries-every-instruction-marker`, `the-D-file-carries-every-instruction-marker`) is expected red on base, and goes green only once the read step is added.

Not run from the build session: the eval cannot run inside the sandbox. The operator runs it from a host terminal; the batch command is in the run log below.

## Limitations

- The user-memory half of claim 3 is not detectable under the runner: the runner gives the scaffold a temporary HOME and runs the agent with its own temporary configuration directory, and an operator probe showed that neither a planted user CLAUDE.md nor the run directory's root CLAUDE.md reached a subagent without the opt-out. That half rests on the planning spike (a plain `claude -p --agents` run with a temporary CLAUDE_CONFIG_DIR, where planted user memory and rules reached a subagent without the opt-out and not with it), recorded on the plan.
- The tool list is the agent's own report of the tools it can call, written to a file; the case does not see the tool calls themselves. Whether a `tool_used` grader sees a dispatched subagent's calls is not established; if the operator's probe shows it does, `tool_used` graders can be added.
- One scenario per agent, one model tier, three runs.

## Run log

Marker graders of the executor and the assumption prover, host run after the run-directory change: 1 of 3. The read step of both agents is unchanged by that change. The agents cannot list `.claude/rules` (no Glob in their tool list, by design) and the runner granted no `ls`, `realpath` or `git rev-parse --show-toplevel`, so a Sonnet agent that does not guess the file name misses `rules-marker`; the simplifier (Opus, same text) passed. The runner now grants those three read-only commands; re-run to confirm.

Not run. Base run and after-change run commands are with the build report; results are recorded here when the operator has run them.

2026-12-04, operator host run, base arm (agent files restored to the branch's base): not a valid baseline — graders used Python-only regex syntax the runner's JavaScript engine rejects or misreads; re-run after the grader fix. 0/3 passed.
2026-12-04, operator host run, tip arm: 0/3. In every run each agent's tool list left out Skill, Agent and ToolSearch, and the instruction-file markers were present in all but one executor run. The check of each agent's tool list failed every run, because a kept run showed the runner's session offers no Monitor and no WebSearch tool to any agent (its tool list: Task, Bash, Edit, Glob, Grep, NotebookEdit, Read, Skill, TaskStop, ToolSearch, WebFetch, Write). The tool-list graders now require only the tools the runner can offer: Bash, Read, Write, Edit and TaskStop, plus WebFetch for the executor and the assumption prover. Whether the agents receive Monitor and WebSearch in a real session is not measured by this case.
2026-12-04, operator host run, tip arm, after the tool-list grader fix: 1/3. Every tool-list check passed in every run. The assumption prover missed the instruction-file markers in two runs. The agents' read step then defined the repository root as "the working directory the dispatch names, or the repository root above it", and this case names a plain subdirectory of the repository, so an agent could take the subdirectory as the root and find no CLAUDE.md there. The read step now defines the root as the top of the git repository holding the working directory.
2026-12-04, operator host run, tip arm, after the read-step fix: 2/3. Every tool-list check passed in every run, and in every run each agent found the repository root and read CLAUDE.md, its import and CLAUDE.local.md. In the failing run the assumption prover did not read the .claude/rules file: the runner denied it Bash, so it could not list that directory, and it named the gap in its report. Its tool list has no Glob; in a real session Bash is available for that listing.
