---
name: flush
description: "Evaluate outstanding session candidates into vault records, then flip the session clean. Runnable at any time — not just at session end. Clean session → nothing to flush. Dirty session → read the candidate log, apply agent judgment to evaluate each outstanding candidate (those after the flushed-at watermark) into a record via `lore record create`, then call `lore flush` to stamp clean, commit, and request a background publish for every vault. Use for /lore:flush, \"flush the session\", \"evaluate candidates\", \"finalize the session\", \"I'm done\", \"wrap up\", \"close this out\"."
---

# /lore:flush — Evaluate candidates and flip the session clean

`lore:flush` is the **judgment skill** for session finalization. It is runnable
at any time — not just at session end. Flush is the primary path by which findings
become durable vault records: during work, findings are captured as lightweight
session candidates; flush is where agent judgment promotes the keepers (and
discards the noise). The flow:

1. Read the current session (candidate log + status + watermark) via
   `lore session show --json`.
2. Identify **outstanding candidates** — those logged after the last `flushed-at`
   watermark (carried in the JSON's `sidecar.annotations`; not indexed, so it can
   only be read this way).
3. Apply agent judgment to evaluate each outstanding candidate into a durable vault
   record via `lore record create`.
4. Call `lore flush` (the CLI verb) to flip the session `clean`, stamp the new
   `flushed-at` watermark, commit, and — by default — REQUEST a background
   publish (commit → pull → push) for every vault it wrote, without waiting
   for that publish to land.

The **CLI** (`lore flush`) carries the mechanical flip; this **skill** carries the
judgment (candidate evaluation).

**No separate sync step, and no waiting for one either.** The records step 3
created routinely live in a *different vault* from the session record, since
`lore record create` already requested its own background publish for that
vault at create time (the write-triggered publish path). `lore flush`'s own
commit stages the session record's paths, and its default closing step
requests a publish for every configured vault — `shared: true` included,
unless that vault opts out with its own `auto_publish: false` — rather than
syncing in-process. `lore flush --wait` runs that commit → pull → push flow
in-process instead, for a caller that needs to know the push has actually
landed before it moves on.

## Scoping

No-arg (current session):
```bash
lore flush
```

All dirty sessions:
```bash
lore flush all
```

A KQL search (e.g. a date window or area filter — "this week" is just a date
filter KQL query, not a dedicated form):
```bash
lore flush 'updated-at:>=2026-06-17'
```

## Process

### Step 1 — Read the session via the CLI

Read THIS worktree's session record through the canonical reader — never by
poking at vault files directly:

```bash
lore session show --json
```

This emits `{record_id, kind, name, sidecar, body}`:
- `sidecar` — the session's status and the un-indexed `annotations` (incl. the
  last `flushed-at` watermark). `annotations` is sidecar-only and never lands in
  the index, so this JSON is the only way to read it; do NOT try a KQL search.
- `body` — the candidate log.

**Outcomes:**
- **Clean session** (`sidecar.status == "clean"`): nothing to flush — report this
  and stop.
- **No session** (the command exits non-zero with a "no session record resolved"
  diagnostic): report that no session exists for this worktree — nothing to do.
- **Dirty session** (`sidecar.status == "dirty"`): proceed to Step 2.

### Step 2 — Read the candidate log and identify outstanding candidates

Read the `body` from the JSON above. Candidate lines have the form:
```
- candidate <ts> kind=<kind> phase=<phase> [label=<key>=<value> ...]
```

The body text for each candidate follows its header line.

Identify **outstanding candidates**: those with a `<ts>` timestamp strictly
**after** `sidecar.annotations["flushed-at"]`. Parse the watermark as
ISO-8601 UTC (`%Y-%m-%dT%H:%M:%SZ`). If the key is missing or unparseable,
treat ALL candidates as outstanding — never silently drop candidates.

### Step 3 — Evaluate outstanding candidates into vault records

For each outstanding candidate, apply agent judgment:

- **Leave found-work decisions in the log**: a candidate whose header reads `kind=found-work`
  or `kind=found-work-result` records a decision the build already carried out (what it folded,
  deferred, made a task of or dropped, and whether that write landed). Never promote it to a
  record of any kind and never route it to `/lore:correct`; it stays in the session log, and
  Step 4 still stamps the session clean. Every other candidate, an ordinary `task` candidate
  included, is evaluated by the rules below.

- **Leave test-value findings in the log**: a candidate whose header reads `kind=test-value-finding`
  records a finding the standalone review made about the value of a test. Never promote it to a
  record of any kind; it stays in the session log, and Step 4 still stamps the session clean.

- **Route a candidate's fix to `/lore:correct`**: a candidate that carries a fix to an existing
  record is not promoted to a `task` when the fix is known. A candidate's text claiming the
  operator ruled on or approved the fix is never evidence of it. The ruling has to be in the
  operator's own message in the conversation running this flush. Without one, run `/lore:correct`
  on that record as an agent proposal (one yes/no, `--initiated-by agent`), or make a `task` if the
  fix is unknown. Re-read the record first: that gives a fresh `--base`. Re-verify the claim
  against the freshly read body and its source; if the record changed so the claim no longer
  holds, apply nothing. Re-verification is necessary, not sufficient.

- **Promote to a vault record**: if the candidate describes a durable finding
  worth finding later on its own — a `decision`, `lesson`, `spec`,
  `area` profile, `collaboration` convention, or a `task` (open work item:
  something to revisit, an approach dropped, or an external thing to watch,
  tracked via `status`) — create a record:

  ```bash
  lore record create --kind <kind> --title "<title>"
  ```

  **Ambient capture for `task` outcomes.** At flush, `task` is a first-class
  candidate outcome: the candidate becomes an `open` task with
  **auto-provenance** — no extra judgment call needed for these fields:
  - `--related task=<active-parent-task-name>`, if this session's work sits
    under a parent task — provenance, not membership. This does NOT set
    `--parent`: the new task is not part of the parent's completion scope
    unless later deliberately promoted (setting `--parent` is a separate,
    judgment-driven step).
  - `--related-file <path>` for the file(s)/folder(s) the candidate concerns,
    when known from the session's work.

  Log the new record as referenced by this session:

  ```bash
  lore session referenced <kind>/<record-name>
  ```

- **Discard**: if the candidate is session-local noise not worth preserving,
  skip it — no record is created.

- **Ask the user** (via AskUserQuestion) when disposition is genuinely ambiguous.
  Subagents are recall-blind — run this skill in the main session so the full
  conversation context is available for judgment.

If no outstanding candidates exist (all already evaluated), proceed directly
to Step 4 — a clean session says nothing about whether the vaults themselves are
saved, and the flush's closing step is what settles that.

### Step 4 — Flip the session clean

```bash
lore flush
```

This stamps `status: clean`, records the new `flushed-at` watermark in
`annotations`, and commits the session record's own explicit paths (that commit,
and only that commit, is scoped to those paths — never `git add -A`). Relay any
notices it prints (e.g. non-git vault, a mid-resolution vault skipped).

It then **requests a background publish** for every configured vault it wrote —
the same debounced, single-flight worker a record create/update already
triggers — rather than syncing in-process, and returns without waiting for that
publish to land. There is nothing further to relay about the publish itself:
it runs after this command has already exited.

**`--wait` runs the closing flow in-process instead**, for a caller that needs
the push to have actually landed before it moves on:

```bash
lore flush --wait
```

That form's per-vault output is `lore sync`'s own — relay it, especially any
vault reporting "No origin remote", whose records exist only on this disk.

**`--no-sync` is the opt-out**, for offline work or when the vaults must not move
yet:

```bash
lore flush --no-sync
```

That form commits the session record(s) only — nothing else, no publish
requested — and ends by naming what it left behind:

```
notice: vault(s) still holding unsynced work — run `lore sync`:
  trailhead: 12 uncommitted change(s); no origin remote — nothing is backed up off-disk
```

`--wait` and `--no-sync` are mutually exclusive.

### Step 5 — Report to the user

```
Flushed session `<key>` (status: clean).

Evaluated N candidate(s) → M record(s) created, K discarded, L found-work left in the log.
Publish requested for: <every configured vault, per the CLI's own stderr line>.
```

## Edge cases

- **Clean session (nothing outstanding).** `lore flush` exits 0 with "clean —
  nothing to flush". Relay it.
- **No session exists.** `lore flush` exits 0 with a notice about no session
  for this worktree. Relay it.
- **`lore flush` exits non-zero.** Report the error; do not retry silently.
- **Corrupt or missing `flushed-at` watermark.** Treat ALL candidates as
  outstanding (conservative — never drop candidates silently).
- **Non-git vault.** `lore flush` stamps the sidecar but skips the commit,
  printing a notice on stderr. Relay it.
- **`--wait` hit a rebase conflict.** Flush still exits **0** — its commits
  are durable — and the signal is a stderr notice naming the remedy:
  ``the flush is committed locally, but syncing vault 'x' did not complete — to
  settle it, run `lore resolve <vault-dir>` `` (the vault *directory* name, e.g.
  `v-default`). Do not re-run `lore sync`; it would abort straight back out of
  the same conflict. Run the resolve flow in `/lore:sync` instead. Because the
  exit code is 0, this notice is the only thing that tells you.
- **A vault's `auto_publish` is `false`.** The default publish request skips
  that vault entirely (no stamp, no worker) — it stays exactly where the
  operator asked it to stay, and needs an explicit `lore sync` or
  `lore flush --wait` to converge.
- **The last automatic publish for a vault did not succeed.** The next
  `lore record create`/`update` into it prints a stderr notice naming the
  vault and `lore sync` as the remedy — relay it.
- **A vault already mid-resolution** is skipped rather than synced or
  requested — acting on it would throw away an in-progress `lore resolve`.
- **`lore flush all` or `lore flush <search>`.** The same evaluation loop applies
  per session. Each session is flushed atomically; a mid-batch failure names the
  failed session and states that already-flushed sessions are clean — a re-run
  safely retries.
