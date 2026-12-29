# portage

The bridge to the systems outside: portage picks work up from an issue tracker, runs named eval cases for a
session, and merges a camp group's pull requests in dependency order.

## What portage covers

- **Pickup:** `/portage:pickup` claims an issue for you, creates one task linked to it, and hands the task to craft
  to build or brainstorm. It builds in no tracker: name yours, and how to reach it, in the project's or your own agent
  instructions (`CLAUDE.md`, for example). Craft never touches the issue.
- **Eval runs:** `portage eval start`/`wait` (through the `portage-eval` shim) run named eval cases of a
  plugin and report their verdicts. A build session runs the cases its change touches as part of its testing.
- **Merge:** `/portage:merge` merges the group's open pull requests in dependency order once each is
  mergeable, leaving each repo on its branch. No eval runs at merge: what must pass before a merge runs in CI.
  Once the work picked up from an issue is finished, it asks to close the issue, or to add what shipped and what is
  next and unassign it when part is left. It changes nothing on the issue before you say yes.

(`trailhead install` selects the individual subagents/skills below by name; the default installs them all.)

## Commands

| Command | What it does |
|---|---|
| `/portage:pickup` | Claim an issue, turn it into a task, and hand it to craft |
| `/portage:merge` | Merge the open PRs in dependency order, then close the finished tasks and the issue behind them |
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
