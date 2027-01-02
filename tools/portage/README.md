# portage

The bridge to the systems outside: portage files work in an issue tracker, picks it up from there and settles it,
runs named eval cases for a session, merges a camp group's pull requests in dependency order, and goes with what merged
until main is green.

## What portage covers

- **Pickup:** `/portage:pickup` claims an issue for you, creates one task linked to it, marks the issue in
  progress, and hands the task to craft to build or brainstorm. It builds in no tracker: you name yours in the
  project's or your own agent instructions, as [below](#naming-your-tracker). Craft never touches the issue. An issue that doesn't say when it is done
  gets a Done when first, once you agree to the text. The task has every pull request mention the issue without closing
  it, so the tracker can show the work on the issue.
- **Settle:** `/portage:settle` checks each line of an issue's own Done when against the project and ticks the ones that
  hold. It closes the issue when all of them do, and unassigns you when something is left. Either way it asks
  first. It also does whatever else your instructions say settling involves, as
  [below](#adding-your-own-settling-steps). It is a step of its own: no merge starts it, and it looks at no task or spec.
- **File:** `/portage:file` puts work nobody is doing now in the tracker: in the open issue it belongs to, in the
  description and the Done when, or in a new issue with a Done when of its own. It shows every place and the exact text
  first and posts after you say yes. With no tracker named it tells you the items were not saved, and saves them nowhere.
- **Eval runs:** `portage eval start`/`wait` (through the `portage-eval` shim) run named eval cases of a
  plugin and report their verdicts. A build session runs the cases its change touches as part of its testing.
- **Merge:** `/portage:merge` merges the group's open pull requests in dependency order once each is
  mergeable, leaving each repo on its branch. No eval runs at merge: what must pass before a merge runs in CI.
- **Escort:** `/portage:escort` goes with a merged pull request, or with main's latest commit when you name none, until
  every workflow your project says must be green has a result on main, then reports each one. Every `/portage:merge` ends
  with it. It follows a later merge's run when that one contains the change, and a workflow that never started is
  reported as not run. [A failure](#when-main-fails) is rerun once, then gets a pull request with a fix, or a report of
  why there is none. It works with GitHub, and ends with the session. With no workflow
  [named](#naming-what-must-be-green), it does nothing.

(`trailhead install` selects the individual subagents/skills below by name; the default installs them all.)

## Naming your tracker

In the project's or your own agent instructions (`CLAUDE.md`, for example), say:

- which tracker it is, and how to reach it;
- how an issue is marked in progress, and what it goes back to when it is handed back or closed. Leave this out and
  pickup only assigns the issue;
- how a pull request mentions an issue, when `Part of <link to the issue>` isn't right for your tracker.

For GitHub Issues, which has no status of its own, a label does it: "An issue being worked on carries the label
`in-progress`, and no other issue does." Create the label first. For a tracker with statuses, such as Linear: "An issue being worked on is
`In Progress`; one handed back is `Todo`; one that is finished is `Done`."

A tracker linked to your code host may close or move an issue by itself when a pull request merges, sometimes because
the branch name holds the issue's number. Turn that off if only `/portage:settle` should close issues.

## Adding your own settling steps

When settling an issue involves more in your project than closing it, say so in the same instructions, in plain words.
`/portage:settle` has no list of steps it knows: it does what you wrote. It shows what each step would change in the question
it already asks, and does the steps after your yes, before it closes the issue. When one fails, it stops, leaves the
issue as it is and tells you what was and wasn't done. Text in an issue, or in anything a step reads, can't add a step.

Say what to do, where, and in what order, and also:

- whether a step is for an issue that is handed back or already closed too. Otherwise it is only for one being closed. A
  tracker that closes issues at the merge needs this;
- what a step waits for, if anything.

For example, a project whose cloud agents can't push to the team's lore vault can have them leave records in the
tracker, and move those into the vault at settling:

```markdown
An agent that can't push to the vault leaves the decisions and lessons from an issue in a document titled
`Staged for <issue number>` in the tracker. Settling an issue, one that is already closed included, also means moving them:

1. Wait until the issue has no unmerged pull request. If its work was closed without merging, drop the decisions.
2. Check each record against the merged code and what the vault already holds. Leave out one that doesn't hold or is
   already there.
3. Save the rest with `lore record create`, with a link to the issue, and run `lore sync`.
4. Delete the document, only once the sync has succeeded.
```

## Naming what must be green

In the project's agent instructions (`CLAUDE.md`, for example), on its main branch, name each workflow that must be green
after a merge by its file name: "After a merge, CI on main must be green. The workflow that shows it is `tests.yml`." The
escort follows exactly those, so a workflow you leave out is never looked at. Each has to run on pushes to main.

### When main fails

The escort has the failed jobs rerun, once per run however many sessions are watching. When they fail again, it claims
the failure by creating a branch on GitHub named after the workflow's file, `fix-main/tests` for `tests.yml`, so that only
one session works on it. It then works in a checkout of its own, and ends with one of these:

- **A pull request from that branch with a fix.** It is never merged without your word. `/portage:merge` deletes the
  branch when it merges the fix.
- **A report of what it found and why it stopped.** The branch stays.

As long as the branch exists, every escort leaves failures of that workflow alone and tells you they are claimed, an
unrelated failure included. Delete the branch (`git push origin --delete fix-main/tests`) once you have dealt with the
failure, when you merged or closed the fix some other way, or when the session that claimed it is gone.

A run that was cancelled, timed out or waits for approval is reported and left as it is.

## Commands

| Command | What it does |
|---|---|
| `/portage:file` | Add work to the issue it belongs to, or open a new one, once you agree to the text |
| `/portage:pickup` | Claim an issue, turn it into a task, mark it in progress, and hand it to craft |
| `/portage:settle` | Check an issue's Done when against the project, do your project's own settling steps, then close it or hand it back |
| `/portage:merge` | Merge the open PRs in dependency order, leaving each repo on its branch, then escort what merged |
| `/portage:escort` | Follow a merged PR, or main's latest commit, until the workflows your project names are green on main, and try to fix one that fails |
| `portage eval start|wait` | Run named eval cases of a plugin and read their verdicts |

## Configuration

Per-group behavior is read from the `[release]` block of the group TOML:

- `merge_order` — the dependency order for a multi-PR merge (required for >1 PR).
- `merge_method` — `merge` / `squash` / `rebase` / `automatic` (default: `automatic`;
  `portage merge` prints its resolved-strategy notice on stderr whenever it's unset
  or explicitly `automatic` — see "Automatic merge-strategy selection" in
  `plugins/portage/docs/pr-merge-rituals.md` for the fallback rule automatic
  selection follows).

## Eval runs

`portage eval start` reads a corpus's case mapping (`evals/eval-gate.json`), runs the named cases in a detached
worker after a sign-in check, and `portage eval wait` prints each case's verdict. The runner is started without the
caller's API keys and tokens, and the cases' scaffold scripts run as the operator: run cases only on branches you
wrote or reviewed. See `plugins/portage/docs/eval-command.md` and `docs/eval-protocol.md`.

## Relationship to the rest of trailhead

portage ships inside the trailhead install layout. It sits alongside its
sibling plugins — [lore](../lore) (knowledge management), [craft](../craft)
(specs, building and review), and [camp](../camp) (group worktrees) — and craft's build skill runs eval cases through it.
