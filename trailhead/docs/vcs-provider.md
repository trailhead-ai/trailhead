# `trailhead.vcs` — provider-agnostic VCS interface

`trailhead/vcs/` defines one provider-agnostic interface (`Provider`) with one
surface, `pr`, and ships a single `GitHubProvider` backend. The library is
the merge seam that the `portage` plugin builds on. Every `gh`/`git` call routes
through the injectable runner (`trailhead/vcs/runner.py`, `shell=False`), so
tests inject a stub and never touch the network.

This doc is the **interface contract** plus a **per-method GitLab mapping**. The
GitLab mapping is paper-only (no GitLab code ships) — its job is to prove the
seam is genuinely provider-agnostic and isn't accidentally GitHub-shaped. It is
an *internal* doc and lives under `trailhead/docs/` deliberately, outside the
leak-gate README surface.

## Provider selection

```python
from trailhead.vcs import get_provider

provider = get_provider()            # defaults to "github"
provider = get_provider("github")    # explicit
provider = get_provider("github", runner=my_stub)   # inject a runner (tests)
```

`get_provider(name="github")` is a **registry-backed factory**. The registry
(`_PROVIDERS` in `trailhead/vcs/__init__.py`) is the single source of truth for
`name → backend class`. The default is `"github"`. An unregistered name raises a
legible `ValueError` that names the registered providers and points at this doc.

### Extension point (adding a second backend)

To add a backend (e.g. GitLab):

1. Implement a `Provider` subclass (e.g. `GitLabProvider`) whose `pr` surface
   fulfils the same method contract, routing every `glab`/REST
   call through `trailhead.vcs.runner` (`shell=False`).
2. Add one entry to `_PROVIDERS` in `trailhead/vcs/__init__.py`:
   `"gitlab": "trailhead.vcs.gitlab:GitLabProvider"`.

No call site changes — `get_provider("gitlab")` then resolves through the same
factory. The registry is the only edit.

## The interface

The `Provider` interface (`trailhead/vcs/interface.py`) exposes one surface, `pr`,
whose one method merges a camp group's pull/merge requests in order.

## Per-method GitLab mapping

This table maps the interface method to the GitHub call it
makes today and the GitLab (`glab` CLI / REST) equivalent a future
`GitLabProvider` would use. GitLab's nearest concepts are noted where the shapes
differ (the impedance mismatches are the design risk this mapping de-risks).

| Interface method | GitHub (today) | GitLab (`glab` / REST) | Notes |
|------------------|----------------|------------------------|-------|
| `pr.merge(pr_pairs, manifest_path, toml_path)` | `gh pr merge <n> --merge\|--squash\|--rebase --author-email …` (method from `[release].merge_method` — `merge`/`squash`/`rebase`/`automatic`, default `automatic`, resolved per PR); `git push origin --delete -- <branch>` | `glab mr merge <iid> [--squash\|--rebase]` → `PUT /projects/:id/merge_requests/:iid/merge`; branch delete via `--remove-source-branch` | The ordered-merge safety gate and the `merge_method` fail-closed gate are both provider-orthogonal (operate on `[release]` config + manifest, before any platform call). Automatic selection (`resolve_merge_strategy`) is a pure function over the repository's permitted strategies and, where rebase is forbidden with more than one strategy permitted, the PR's commit series — provider-orthogonal by construction, since both inputs are already-normalized values rather than raw platform JSON. |

## Sources

- [GitLab Merge Requests API](https://docs.gitlab.com/api/merge_requests/)
- [`glab mr` subcommands](https://docs.gitlab.com/cli/mr/)
