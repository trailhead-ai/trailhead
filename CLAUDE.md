# CLAUDE.md

This file provides guidance to Claude Code when working in this repository.
trailhead is driven by agents; you are likely one.

## Read this first — design axioms

The project's design axioms are binding constraints, not background. They live in a
harness-neutral doc so every harness can load them; for Claude Code this file
imports it:

@docs/vision.md

The short version: (1) **harness-agnostic** — no harness-specific code outside
`trailhead/harness/<name>.py`; (2) **take full advantage of the harness** by
widening the seam, not special-casing the core; (3) **design for full adoption,
support vanilla usage**; (4) **full basedir/XDG paths on every OS incl. macOS** —
always go through `trailhead/paths.py`; (5) **agents are the primary developers** —
write for agent comprehension; (6) **trailhead is built using trailhead** — never
let tests/experiments touch the live install.

## What this repo is

`trailhead` is a **monorepo** shipping a harness-agnostic Python management CLI plus
five agent-plugins (`lore`, `camp`, `craft`, `portage`, `outpost`). The CLI
*composes* and *wires* selected plugin capabilities into whatever AI code harness you
use; the plugins themselves are the agent-facing product (skills, subagents, hooks).
**install = clone the repo** — there is no remote fetch, no SHA-pinning manifest, no
pip step required: the checkout IS the source. `trailhead/docs/` holds the
authoritative prose specs per seam (composition, capability manifest, install
manifest, path integration, VCS provider); read those for how a piece works rather
than an overview here.

## Dependency Posture

**Posture: no new dependencies.** This repository ships zero third-party runtime
dependencies — stdlib only, pinned by `dependencies = []` in `pyproject.toml`. This
is a prescriptive declaration, not an install detail: a prior-art survey run in this
repository closes the adopt question under this posture and reports external prior
art as design input rather than adoption candidates. This declaration is scoped to
this repository only — a vault serving several repositories does not inherit this
posture for any sibling repository.

## Issue tracker

Work to be done is kept in GitHub Issues on `trailhead-ai/trailhead`, reached with the `gh` command
line tool. Pass `--repo trailhead-ai/trailhead` when the working directory is not this checkout.

```sh
gh api user --jq .login                       # who is signed in
gh issue view <number> --json number,title,url,state,assignees,labels,body,comments
gh issue edit <number> --add-assignee @me     # and --remove-assignee @me
gh issue edit <number> --add-label in-progress   # and --remove-label in-progress
```

An issue someone is working on carries the label `in-progress`; it comes off when the issue is handed back or closed.

## Commands

Requires **Python 3.11+**, **zero third-party runtime deps** (stdlib only). The
test suite needs pytest and pytest-xdist, which live in a project-local `.venv`
that `scripts/bootstrap-venv` creates and converges. `.envrc` runs it on shell
entry, and camp runs it when provisioning a worktree; run it by hand in a
checkout that has had neither.

**Invoke the venv's interpreter explicitly: `.venv/bin/python`.** A
non-interactive shell — which is what an agent's tool calls get — never loads
direnv, so bare `python3` there is the system interpreter (3.9 on macOS), and
`addopts`' `-n auto` fails against it for want of xdist. An interactive shell
that has run `direnv allow` in *this* checkout gets `.venv/bin` on PATH and can
use bare `python`; direnv trusts by path, so every worktree needs its own allow.

```sh
scripts/bootstrap-venv            # create/converge .venv (idempotent, cheap to re-run)
pip install -e .                  # editable install (optional; bin/trailhead works without it)
.venv/bin/python -m pytest        # default run: everything except the opt-in tiers below
.venv/bin/python -m pytest -m "not benchmark"   # ALL tiers: the default run plus every tier
.venv/bin/python -m pytest -c pyproject.toml $(scripts/test-select)   # before a pull request: the areas this change touches
.venv/bin/python -m pytest -m seam_real $(.venv/bin/python scripts/test-area-args --tier seam_real)   # one tier, over the paths its CI job collects
.venv/bin/python -m pytest trailhead/tests/test_compose.py             # one CLI test file
.venv/bin/python -m pytest trailhead/tests/test_paths.py::TestMacosBranch  # one class/test
.venv/bin/python -m pytest tools/lore/tests                            # one tool's suite

bin/trailhead install             # auto-detect harness, install all plugins + camp/lore CLIs
bin/trailhead install --harness claude_code --plugin lore --plugin craft
bin/trailhead doctor              # read-only health roll-up
bin/trailhead uninstall           # remove the whole install (keeps your data)
```

The root `pyproject.toml`'s `addopts` applies `-n auto` (pytest-xdist) whenever
pytest resolves that file as its config — the whole-suite run, and any path under
`trailhead/tests`, `tools/outpost/tests`, or `tools/portage/tests` (they have no
config of their own). `tools/camp`, `tools/craft`, and `tools/lore` each carry their
own `pyproject.toml`, whose `addopts` holds only the tier exclusion and the closing-line
plugin (no `-n`), so a path under `tools/camp/tests` / `tools/craft/tests` /
`tools/lore/tests` still runs serially by default — `--pdb` works there unmodified.
Wherever `-n auto` IS in effect, `--pdb` does not work, and `-p no:xdist` is
**not** a valid way to go serial — xdist stays registered either way. The only
serial escape hatch is `-n 0`, e.g.
`.venv/bin/python -m pytest -n 0 --pdb trailhead/tests/test_paths.py::TestMacosBranch`.

**Before a pull request, run what the change touches, not the whole suite.** CI runs every area
and every tier on every pull request, so the local run before one is
`.venv/bin/python -m pytest -c pyproject.toml $(scripts/test-select)`: the areas (entries of
`testpaths`) holding a changed file, plus the areas whose Python files import or name one of them,
plus, when a tool's own files change (not its tests), every test file that names the tools directory
itself (`ROOT / "tools"`) and so reads every tool. A changed file under no area (the root config,
`scripts/`, `docs/`) selects every area. References are followed one step only, and a test that
reaches the tools directory without naming it (`Path(__file__).parents[2]`) is not seen, so those
breaks show up in CI, not locally. The full suite and every tier run in CI before a merge.
Run `ruff check .` as well: CI's lint job runs it over the whole repository with the rules in `pyproject.toml`, at the
version `.pre-commit-config.yaml` pins, and fails the pull request on any finding.

**Measuring test time.** `scripts/suite-measure --concurrency 3 --runs 2 --cold --label <name> -- <paths>`
times a selection while three copies of it run at once, the load several workers on one machine put
on it, with the first run cold (no `__pycache__`). Compare a change's before and after with the same
command on the same machine.

**Worker count: keep `-n auto`.** Measured on the default selection in a 4-CPU Linux
container (relative times, not CI's): two workers took 1.7x as long as four; 11 workers
on 4 CPUs (what `auto` reads there) took 1.18x as long as four; with the CPUs half taken by
other work, four workers and `auto` took the same time (1.0x), both about 1.7x the idle
run. So never go below the core count, and on a loaded machine a fixed lower count does not
help; passing `-n <cores>` only matters inside a container that reports the host's CPUs.
Splitting a heavy file's tests across workers is also right: the largest file holds about a seventh
of all test time, spread over 499 cheap tests (median 0.1 s, the slowest 5 s), so
`--dist loadfile` measured 164 s against 161 s for the default distribution, so neither it nor
`loadgroup` is used.

**Opt-in test tiers.** One kind of test is left out of the default command because it
launches real processes and dominates its run time: `seam_real` (its subject is a real lore or
git process end to end). A default
run ends with `deselected tiers: ... — run them with <command>`; that line means the green
result does not cover them, so run the all-tiers command before calling work done. The three
tool configs (`tools/craft`, `tools/lore`, `tools/camp`) carry the same exclusion and register
the same markers, so a path-scoped run behaves the same way, and `strict_markers` makes a
misspelled marker a collection error. Mark a new test with `pytestmark = pytest.mark.<tier>`
(a whole file) or `@pytest.mark.<tier>` (one test) when its subject needs the real process;
an unmarked test stays in the default run. Keep one wiring smoke per seam unmarked, and the
in-process lore runner's contract test. Tests are re-homed to a tier, never deleted for being
slow.

**Tests that need a host capability.** A test whose subject needs an operation the host
may deny carries `@pytest.mark.needs_unix_socket` (binds a Unix-domain socket), `needs_process_table`
(reads processes it did not start), `needs_tmux` (starts a real tmux server), `needs_local_ssh` (drives the real `ssh` client to a loopback listener) — all four denied by the
Claude Code sandbox — or `needs_linux_proc` (reads Linux's `/proc` by design; macOS lacks it, sandboxed or not).
`host_capability_gate.py` probes each capability once per run by attempting it, and a run on a host
that lacks one deselects (never skips) those tests and says so in the closing line
`left out on this host: <capability> (<n> tests) run <where> ...`: the first four `run from a host terminal
(outside the sandbox)`, `linux_proc` `run on Linux (CI runs them)`. A green run with that line does not cover
those tests, so run them from a host terminal, or on Linux, before calling work done. Mark a test only when its
subject needs the capability; when only a helper reads `/proc`, port the helper. CI is never sandboxed and
runs on Linux, so it runs them all.

**What gates merge.** `main` has no branch protection or ruleset, so a pull request merges
when every job of the `tests` workflow is green. The same workflow runs again on `main` after
each merge. Each tier is a job of that workflow
(`pytest-tiers`), beside the default job, which CI splits by area into parallel jobs
(`[tool.trailhead.test-areas]` in `pyproject.toml`, `scripts/test-area-args`; a path added to
`testpaths` lands in the `rest` job). The split is CI-only: the default command above stays
one run. Every one of them except `benchmarks` (the serial timing tests, gated only by pytest's own
exit) runs the run-time guard with its own tier name, budget and passed-count baseline, so a tier job that selects nothing
(pytest exits nonzero) or skips a test it should run (the passed count falls under its
baseline) fails. One leg's wall time over its budget, or a test over the per-test cap, is a
warning annotated on the run; when every leg of a job is over its budget, the `suite budget` job
fails the run (`scripts/suite-budget-gate`), and writes the tests passed and skipped per tool to
the run summary. To undo the split, delete `and not seam_real` from the
`addopts` in the root `pyproject.toml` and the three tool configs: the default command then
runs everything again.

**After a merge, CI on `main` must be green.** The workflow that shows it is `tests.yml`. `/portage:escort`
follows the workflows this paragraph names, by file name, and no others.

Path resolvers accept injected
`platform=` / `env=` — use those plus `tmp_path` so tests never touch real
`~/.config`/`~/Library` data (Axiom 6).

## Plugin anatomy (every tool under `tools/`)

To make a subagent/skill selectable, just add the `agents/<name>.md` file or
`skills/<name>/SKILL.md` dir under `tools/<name>/plugins/<name>/` — discovered on
disk by convention, no hand-listing. `bin/<tool>` wrappers must stay symlink-safe
(resolve the real CLI via `${CLAUDE_PLUGIN_ROOT}/cli/<tool>` with a self-relative
fallback, no GNU `readlink -f`, macOS-safe).

## Conventions worth matching

- Commit subjects are scoped conventional commits: `feat(trailhead):`, `fix(craft):`,
  `refactor(camp):`, `docs(...)`, `test(...)`.
- **Never write a test whose subject is the text of a prose document.** Agent-facing
  prose — `SKILL.md`, `agents/*.md`, templates, this file — is authored, not
  generated, and a test asserting it contains a phrase proves only that the string is
  present. It cannot show the prose changed what an agent did, which is the only claim
  worth making about it, and it goes red on a reword while a meaning-changing edit
  passes. Behavioral claims about prose belong in a plugin eval runner case that
  actually runs an agent: a case under `plugins/<tool>/evals/`, per
  `docs/eval-protocol.md` and
  `decision/prose-changes-are-verified-by-plugin-eval-runner-cases-gated-at-push` in
  the lore vault. Prose outside a plugin has no runner route; record that limitation in
  the task that changes it. The one thing that stays an ordinary test is a **deterministic
  code-vs-document consistency check** — a document must name a token, reason-code, or
  constant the code actually emits, with the expected set derived from the module rather
  than retyped. That is wiring, not behavior, and an eval is the wrong instrument for it.
- **An agent runs evals itself, through the `portage-eval` shim.** A session's sandbox hides
  the operator's Claude Code sign-in, so `claude plugin eval` cannot run inside it; the shim
  runs outside it because the operator's settings exclude it. Put its absolute path, unquoted,
  first in the command, with nothing chained to it, from the plain Bash tool, and read the
  verdict from `wait` (see `docs/eval-protocol.md`, the agent route). From a Code Mode REPL
  script, measurements disagree on whether the exclusion holds, so try the same command form
  there (a `$` template, the shim's absolute path first) before falling back. Inside the sandbox `start`
  stops before any case runs: `runner-broken` when it cannot create its request (the sandbox
  makes the eval state read-only), or `could-not-sign-in` when its worker cannot sign in. Either
  way, report the case as not run and give the operator the `run from a host terminal:` command
  it printed, to run bare as `! <command>` or from a terminal.
- **A test needs an input it can vary.** Running the subject is the floor; the bar is
  showing its answer changes with what it was given. An assertion whose subject has one
  possible output — a default value, a shipped inventory, a byte-for-byte snapshot, a
  closed vocabulary — restates a decision the code already records, and can only go red
  when someone changes their mind. Wiring with nothing to vary gets exactly one seam
  smoke, marked `# inert-gate: allow <reason>`. `scripts/inert-test-gate` enforces both
  halves and `--list-allowed` prints every exemption; see the craft ruleset for the full
  rule.
- **Craft tests that need lore use `tools/craft/tests/_lore_runner.py`** (`LoreRunner`, or its `lore_runner` fixture): an in-process lore that is fenced on every call and fails closed outside the test's `tmp_path`. Do not spawn `lore` or hand-roll a `FakeLore`; `LoreRunner.inject` makes lore fail on demand. `scripts/inert-test-gate` refuses a craft test that spawns `lore` with a literal `["lore", ...]` argv outside a `*_seam.py` file or a `seam_real` mark (it cannot see a spawn through a PATH shim, so the wiring smokes that use one carry `# inert-gate: allow`).
- **Shared setup is a template copied per test, with per-test state explicit.** Lore's conftest
  builds a vault once per process and copies it (`make_git_vault`, `make_bare_remote`); a copy
  carries no remote and resets hooks and config, and what a test needs that differs is an
  argument (`dirty=`, `commit=`, `identity=`), never left in the template. Measured gain is small
  (building a vault costs about 7 ms, copying about 2 ms), so add a template only where setup
  cost is measured, and time one case against many before cutting case count.
- **Tests use the real disk under `tmp_path`.** Cause a real failure (a read-only directory, a
  file where a directory is expected) instead of patching `os`, `shutil` or `open`; patch only
  where no real trigger exists, such as a full disk.
- **Wait on an observable, never a sleep.** Wait for the sentinel file, log line or process exit.
  Where a duration is the subject, inject it (`run_camp` takes `execution_timeout`).
- **Re-home a slow test, add a case to the existing file.** A slow real-process test moves to a
  tier (above), never deleted. A new case goes in the file that already tests the subject, and
  cases of one shape with different values are one `pytest.mark.parametrize` test, which needs a
  mutation check of its subject so the collapse cannot pass for the wrong reason.
- **A test that touches git belongs to one of three groups.** (1) Git only builds the
  fixture: make a real repo under `tmp_path` with the `hermetic_git_env` fixture (or
  `make_hermetic_git_env` from `trailhead/tests/_git_support.py`) and, for history,
  `build_history` in lore's conftest. (2) Git's own behaviour is the subject (transfer,
  sync, rebase, conflicts): keep real git with the same hermetic env. (3) Our code only
  reads git's output: use real git with the same hermetic env. Lore's and camp's `_git`
  helpers take no `runner=`; give one a runner seam, fed output recorded from real git
  plus one contract test per parsed command against real git, only when measured git time
  in a file's tests is over a second and over a tenth of that file's time
  (`trailhead/provenance.py` already takes `runner=` and is the shape to copy).
- **A test never reads this repository's git history** — no `git show <sha>:<path>`,
  `git log`, or any lookup by commit. Merging rebases a branch onto main, which gives
  its commits new SHAs, so a test pinned to one passes on its pull request and fails
  on main. When a test needs a past version of a file (an eval arm's baseline, an
  earlier implementation's output), commit that version or its output as a fixture,
  and record each source file's content fingerprint (`git hash-object <path>`) in
  prose for a person to read — never a commit ID, which rebasing or squash-merging
  changes. `git log --find-object=<fingerprint>` finds the commit if anyone needs
  it. CI checks out
  at depth 1, so any history read fails on the pull request that adds it. A test that
  builds its own throwaway repository under `tmp_path` is unaffected.
- Comments, docstrings, and tests must stand on their own — explain intent and
  contracts in terms a reader of the code can verify directly. Do **not** reference
  internal planning artifacts (development "slices", lettered "specs" or invariant
  tags like `D-1`/`S-3`, resolved "unknowns", plan documents, or council reviews);
  those live in the project's working notes, not in the shipped code.
- Modules carry long contract docstrings stating their invariants and security
  posture — read them before changing behavior; update them when the contract
  changes (Axiom 5).
- Code is written for testability via dependency injection: resolvers and pipelines take
  injectable `env=` / `runner=` / `platform=` / a clock, and real collaborators are imported
  at module level. Use the seam when the test varies the collaborator's answer (about 3,300
  test sites pass `runner=`, `env=`, `platform=`, `clock=` or `now=`). Patch by module path
  (`patch("trailhead.install.wire")`, `monkeypatch.setattr`, about 130 `patch` and 1,000
  `monkeypatch.setattr` sites) only to stub an orchestrator's collaborator the test does not
  care about, patched where the consumer looks it up. Do not patch through a module's import
  of a stdlib module (`camp.launch.inject.time.time_ns`: measured in a container, rewriting
  `inject.py` to `from time import time_ns` left all 41 tests in `test_inject.py` green while the
  patch silently stopped applying, so the collision test no longer collides), or a process-wide
  function (`subprocess.run`, which catches every caller including incidental ones;
  `scripts/inert-test-gate` flags a new bare `subprocess.run` patch and lists the existing sites as
  allowed; it does not match the `mod.subprocess.run` form). Add a
  `runner=` or clock seam to the code instead. The counts above and the verdict on when
  path-patching is right are a judgment from reading the sites, not a measured result.
- Error hygiene, CLI-wide: a named error prints a clean `trailhead: <message>` on
  stderr and exits nonzero — never a raw traceback. Normal output goes to stdout.
  No ANSI/color.

<!-- code-review-graph MCP tools -->
## MCP Tools: code-review-graph

This project has a knowledge graph MCP server. Prefer its tools
(`semantic_search_nodes`, `query_graph`, `get_impact_radius`, `detect_changes`,
`get_review_context`) over Grep/Glob/Read when exploring code, tracing impact, or
reviewing a change — faster, cheaper, and structurally aware. Fall back to
Grep/Glob/Read only when the graph doesn't cover what you need.
