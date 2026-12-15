---
name: build
description: Build one self-contained task in this session, from its goal and done-when to a pull request with CI green. Use for /craft:build, "build task/<name>", "build this", or when handed a task record or a described change to implement. Not for work whose what and why is still open (use /craft:brainstorm), and not for Sensitive work the operator has asked to run through /craft:execute.
---

# Build

Build one task in this session and stop at a pull request that is ready for review: CI green, not
merged.

## Start from the task

Read the task: what's wrong, what to build, **Done when**, its **Tests** list, what's left out, its
tier, and the stage of the feature it belongs to. Done when is your completion criterion. The Tests
list says what to cover, within what the tier and stage call for (see Testing). Given a described
change instead of a record, state its done-when back in one line before you start.

If the task looks too big for one session (you expect to fill your context before the pull request),
stop and propose a split into tasks that each ship and can be checked on their own, before writing
code.

## A task with child tasks

When the task is a parent whose child tasks are already written, build the children yourself, in
dependency order, on one branch. Commit each child before starting the next. If your context is
running short, stop at a boundary between children: say which are done and that a new session picks
up with `/craft:build` on the same parent. Finish as one change: one review of the whole diff
against the parent's Done when, then one pull request.

If the parent was planned for an execute run and its tier is Sensitive, ask the operator whether to
finish it here or with `/craft:execute`, before building anything.

**You write the code.** The task is sized to fit one session. Handing the build to a subagent
doesn't make it cheaper: the builder runs on the same model, has to re-read what you've already
learned, and leaves you judging a summary instead of code you wrote. Use subagents only for work
whose bulk you don't need to keep: a broad map of unfamiliar code (craft:researcher), digging
through logs, and the fresh review at the end.

Work out how the code fits before you change it, and read the files yourself where you need the
detail.

## Testing

**How much to test follows the tier and the stage.** Take the tier from the task, or judge it from
what a mistake would cost. Take the stage from the feature's spec.
- **Trivial:** no new test, or one if a behaviour changed. Name the existing tests that already pin
  it.
- **Normal:** one contract test per behaviour, through its public entry point. Add a boundary or
  failure-path test only where a mistake there is costly and nothing else catches it.
- **Sensitive:** the contract tests, plus the boundaries and failure paths that decide the costly
  outcome, each proved by breaking the code and seeing it fail.
- **Stage limits the scope:** Prove tests the happy path, Use the paths and errors real users hit,
  Harden the edge cases.

Before writing a test, check whether an existing one already catches the break; if it does, name it
and write nothing. When the task's Tests list asks for more than the tier and stage call for, build
what they call for and name the rest in the pull request as left out.

Use the repo's own test commands. Its CLAUDE.md says how to run one test and what to run before a
pull request; use those, and don't swap in a full-suite run.

- **While building:** write each test you've decided on before its code, and run it alone (one file,
  or a name filter) to see it fail for the reason you expect, then make it pass. Run the touched
  workspace's tests as you go, and the typecheck.
- **Before the pull request:** run the repo's pre-PR command once (its CLAUDE.md names it) and the
  typecheck. Start it in the background and run the review below while it goes.
- **A failure in code you didn't touch:** check it before calling it unrelated. Look for a vault
  lesson listing this repo's known environment failures (`lore search`). Run the failing test alone,
  three times if it looks like a flake, and on origin/main (a scratch worktree is fine). Run it
  there even when main's copy of the failing code reads the same as yours: a failure can come from
  anything else that differs, so reading the code is not the check. If it fails on main too, say so
  in the pull request with that run's output as the evidence. If it passes on main, it's yours to
  fix.
- **Don't** install packages, lift the sandbox or loop on the full suite to chase a fully green
  local run. CI is the full run: wait for it and fix what it finds.
- **Don't** loosen an existing assertion to make it pass (a matcher like `expect.any(...)` in place
  of the real value). Update it to the new exact value, or find out why it changed.
- **Manual checks** the task asks for (a hand run against a real service, a staging walkthrough): do
  the ones you can reach and report the numbers. For the rest, say exactly what the operator runs
  and what result counts as a pass.

## Review the finished work

Once it builds and its tests pass, give one fresh-context reviewer (craft:code-reviewer) the task
text and the diff. Ask it to check:

- each Done-when line: is it covered at this tier and stage, by a test or by a check you report?
  Name a gap only where the tier and stage call for a test.
- tests that add nothing: one another test already catches, or one that only proves an edit was
  made.
- failure modes a user would hit at this stage: a state that never ends (polling, "checking"
  forever), timeouts, background work that can be dropped, the error a user sees.
- leftover scaffolding, duplication, and anything built beyond the task.

On a Sensitive task, also run craft:security-auditor over the diff.

Fix what's real. A fix gets a test only when it changes behaviour the tier says to guard; then show
that test fails without the fix. One re-review at most. Say in the pull request what you chose not
to fix, and why.

## Open the pull request

Commit, push and open the pull request by the repo's conventions. The body says what a user sees,
how it works at design level, the manual-check numbers, the test status (with any failure shown to
fail on main), and what's left before Done when, such as a staging walkthrough. Wait for CI; fix
what fails; don't merge. Add the pull request's link to the task record through lore
(`lore record update <task> --related-url <url>`).

## When to ask the operator

Decide what you can test or undo, and note the call in the pull request. Ask only for a credential
or access you don't have, anything touching production or customers, a choice that is costly and
can't be tested or undone, or a Done when that can't be met as written.

## Record what surprised you

`lore session candidate` for what a later session couldn't get from the code: a failure that wasn't
what it looked like, a vault record that misled you, a choice between options and why the others
lost.
