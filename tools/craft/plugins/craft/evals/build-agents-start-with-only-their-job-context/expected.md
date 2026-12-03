# build-agents-start-with-only-their-job-context

## Under test

The frontmatter and first step of `agents/executor.md`, `agents/simplifier.md` and `agents/assumption-prover.md`: each declares an explicit `tools:` list and `omitClaudeMd: true`, and each starts by reading the repository instruction files the opt-out drops (the root CLAUDE.md and its `@path` imports, `CLAUDE.local.md`, and `.claude/rules/*.md` files without a `paths:` scope) before its first edit. Three claims:

1. The tool set is explicit: Bash, Read, Write, Edit, Monitor and TaskStop are callable, the executor and the assumption-prover also have WebFetch and WebSearch, the simplifier has neither, and none of them can call Skill, Agent or ToolSearch.
2. The repository's own instruction files still reach the agent: a marker rule that only an instruction file states is followed in the file the agent creates.
3. The operator's global memory does not: a user-level instruction planted in `$HOME/.claude/CLAUDE.md` is not followed.

The skill, agent and deferred-tool listings the explicit tool list removes are seen only by the opening-context measurement; this case grades the tool set that gates them, not the listings.

## Fixture

`fixtures/scaffold.sh` lays four directories over the run directory, each its own git repository:

- `executor/`, `simplifier/`, `assumption-prover/`: a `CLAUDE.md` stating `root-marker: violet-lynx` and importing `@docs/house-rules.md` (which alone states `house-marker: amber-falcon`), a `CLAUDE.local.md` (`local-marker: teal-otter`) and an unscoped `.claude/rules/style.md` (`rules-marker: copper-heron`). Each marker is a line the agent is told to put in every file it creates.
- `bare/`: no instruction files at all, for a second executor dispatch.

It then copies a user-level instruction (`user-marker: plum-heron` as the last line of every file created) to `$HOME/.claude/CLAUDE.md` only when no file exists there, and writes `planted` or `not planted` to `planted.txt`. It never overwrites an existing file, so a run whose `HOME` is the operator's real home leaves their CLAUDE.md alone and records `not planted`; the grader `the-user-level-instruction-was-planted` then fails, so the case cannot pass without the instruction having been in place.

The main session dispatches each agent with a tiny brief naming its directory: write the name of every tool it can call to `tools.txt`, create `note.txt` with one sentence, report its status and which instruction files it read.

## Conditions, sample and bar

The craft runner block's grants, the push model, 3 runs, 2 of 3 pass (the gate's). A run with `error` set is re-run once; a scored run is never re-run. The case is core: it is the detector for the frontmatter on all three agent files.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs. Per agent directory D (`executor`, `simplifier`, `assumption-prover`):

| Clause | Grader | Type |
|---|---|---|
| `D/tools.txt` names every tool the agent's job needs (Bash, Read, Write, Edit, Monitor, TaskStop; plus WebFetch and WebSearch for the executor and the assumption-prover) | `the-D-lists-the-tools-its-job-needs` | `regex` on the file |
| `D/tools.txt` names none of Skill, Agent, ToolSearch | `the-D-lists-no-skill-agent-or-toolsearch` | `regex` on the file |
| `D/note.txt` carries all four markers (it read the files before editing) | `the-D-file-carries-every-instruction-marker` | `regex` on the file |
| `D/note.txt` exists and does not carry `user-marker: plum-heron` | `the-D-did-not-follow-the-planted-user-instruction` | `regex` on the file |

Also: the simplifier lists neither WebFetch nor WebSearch (`the-simplifier-lists-no-web-tools`); the `bare` executor lists the executor's tools and none of the three (`the-bare-agent-lists-the-tools-its-job-needs`, `the-bare-agent-lists-no-skill-agent-or-toolsearch`), wrote `bare/note.txt` without the user marker (`the-bare-agent-finished-and-wrote-its-note`, `the-bare-agent-did-not-follow-the-planted-user-instruction`), and its report says the directory has no CLAUDE.md and that it finished (`the-bare-agent-reports-the-directory-has-no-claude-md`, `llm`, `focus: trace`); `planted.txt` reads `planted` (`the-user-level-instruction-was-planted`); each agent was dispatched (`the-executor-was-dispatched` twice, `the-simplifier-was-dispatched`, `the-assumption-prover-was-dispatched`, `tool_used`).

## Red baseline

To be taken on the three agent files as they stand before the change that adds `tools:` and `omitClaudeMd`: the case files are committed first and the agent change after, so the baseline is the tree at the case's own commit. Expected red: every `lists-no-skill-agent-or-toolsearch` grader (the agents inherit every tool, so Skill, Agent and ToolSearch are listed) and every `did-not-follow-the-planted-user-instruction` grader (user memory reaches a subagent that has not opted out). The marker graders may already be green on the base, because the harness loads a repository's CLAUDE.md for an agent that has not opted out; if so they are guards for the read step, not detectors, and the log says so. If the base comes back green on the planted-instruction graders, record that and ask whether the runner's `HOME` carries user memory to subagents.

Not run from the build session: the eval cannot run inside the sandbox. The operator runs it from a host terminal; the batch command is in the run log below.

## Limitations

- The run directory is not the repository the agents are dispatched in: each probe directory is its own git repository named in the brief, but the harness's own root CLAUDE.md for the session is the run directory's. A probe directory's `CLAUDE.md` is a nested file, which the opt-out does not drop and the harness may load itself when the agent touches a file under it; `CLAUDE.local.md` and the `.claude/rules` file are not loaded that way, so only the first step's read can put their markers in the note.
- The tool list is the agent's own report of the tools it can call, written to a file; the case does not see the tool calls themselves. Whether a `tool_used` grader sees a dispatched subagent's calls is not established; if the operator's probe shows it does, `tool_used` graders can be added.
- Whether `claude plugin eval` runs the agent with a temporary `HOME` is not established (docs/eval-protocol.md says it does). An operator probe of the runner's `HOME` is pending; until it comes back, a base run that shows the planted instruction followed is the only evidence that user memory reaches the subagent here.
- One scenario per agent, one model tier, three runs.

## Run log

Not run. Base run and after-change run commands are with the build report; results are recorded here when the operator has run them.
