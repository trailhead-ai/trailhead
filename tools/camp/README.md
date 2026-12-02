# camp — group worktree orchestration

camp is an agent-native workflow plugin that gives Claude structured primitives for
managing git worktrees across a configured group of repositories. It handles the
"where is the work happening" question so agents don't have to.

**Standalone use:** camp stands alone — adopt it without lore or craft if you only
want the worktree orchestration.

## PATH setup

`trailhead install` builds a shim for the `camp` CLI. To put it on your PATH, add
the brew-style `shellenv` line to your shell profile (fish/zsh/bash all handled):

```sh
eval "$(/path/to/trailhead/bin/trailhead shellenv)"
```

Then `camp new <slug>` works from a plain shell. See the [root README](../../README.md)
for the full install flow.

## Quick start

```
camp groups          # list every configured group (any cwd)
camp new <slug>      # create or enter a workspace, then attach to its tmux session
camp new <slug> --no-attach  # create or enter + its session, leave this terminal alone
camp new <slug> --no-session # create or enter the workspace only — no tmux session
camp new <slug> --host <name>  # create or enter it on a declared machine, then attach there
camp pwd <slug>      # print workspace path
camp list            # table of workspaces: sessions, last touched (alias: ls)
camp status          # show git + drift status
camp attach <slug>   # hand your terminal to a running session
camp stop <slug>     # preview, then kill a workspace's whole tmux session
camp remove          # tear down a worktree (alias: rm)
camp --help          # full command reference
camp --version       # show version + resolved binary path
```

Reach the workspace's tmux session with `camp attach <slug>` or
`camp new <slug>`, then start a conversation however you like — run `claude`
in any pane. camp records each conversation against the window it started in,
so resuming a dead one works the same way: reaching the workspace through the
door brings its windows back, and each window that held a conversation says
how to resume it.

## Shell integration

`camp pwd <slug>` prints the resolved workspace path on stdout (exactly one line).
Use it directly to change directory:

```sh
cd "$(camp pwd <slug>)"
```

Wrap it in your own alias or shell function if you use it frequently. For example, in fish:

```fish
function camp_cd
    cd (camp pwd $argv)
end
```

### `camp remove` changes your shell's directory

camp never starts, stops, or replaces a process, and it cannot change your shell's
working directory on its own — it only *answers* where to go, as exactly one line
on stdout. Acting on that answer takes a shell function, which is what the
`shellenv` line installs:

```sh
eval "$(/path/to/trailhead/bin/trailhead shellenv)"
```

The wrapper it defines intercepts `camp remove` (and `camp rm`) and does the `cd`
for you, back to the group's first-member repo. Without it, the printed path is
inert — use `cd "$(camp pwd <slug>)"`.

`camp new` needs no such wrapper: it hands your terminal to a tmux session already
rooted at the new workspace, so there is nowhere left to `cd`.

## Sessions

`camp new <slug>` creates the workspace's tmux session (a bare shell, rooted at
the workspace) and attaches to it, described above under "Quick start" and in
"`camp remove` changes your shell's directory". Windows and panes in that
session are ordinary tmux ones — open them with your usual keys and run
whatever you like in them.

Starting a harness conversation in any pane of the session records it in the
workspace's window record: the camp plugin ships a session-start hook that
reads the new session's id and writes it against the tmux window it is
running in, one conversation per window (a resume or a cleared context
replaces the window's earlier one). A conversation started outside the
workspace's own directory, or outside a camp workspace session, is not
recorded.

`camp list` takes `--all-groups` (short: `-g`), which answers for every
configured group's worktrees in one invocation instead of one, ordered by
group. It refuses alongside a named group rather than picking one.

Every pane in a workspace's tmux session — its first one, and any you open —
starts without the harness's ambient session variables and on the group's
declared account, whatever the tmux server's own environment carries, so a
plain `claude` in any pane runs on the right account — see
[Declaring a group's account](#declaring-a-groups-account) below.

### Declaring a group's account

`[launch]` also accepts an optional `account` key:

```toml
[launch]
account = "~/.claude-levr"
```

The value is stored exactly as written and passed through to the harness seam,
which owns its interpretation: camp does not expand `~` and does not know which
environment variable the harness turns the value into. The only thing camp
checks at load is that it is a non-empty string carrying no control characters,
since the value becomes a path something resolves and an operand of a process
spawn. A group with no `account` declared leaves the harness to resolve its own
default.

The **deny list** below is the one place camp does read the value as a path.
Every group's `account` is denied as a window root — including to groups that
declared none — but only when it is absolute or `~`-anchored. A relative
`account` names no fixed location, so it contributes no deny entry at all: it is
skipped rather than resolved against whatever directory camp happens to be
invoked from. The harness refuses to bind a session to a relative account in the
first place, so such a value is a misconfiguration to fix, not a protection to
rely on.

**A credential deny list applies unconditionally.** `~/.ssh`,
`~/.gnupg`, `~/.aws`, `~/.azure`, `~/.kube`, `~/.docker`, `~/.config/gcloud`,
`~/.netrc`, `~/.config/gh`, `~/.npmrc`, `~/.pypirc`, `~/.git-credentials`, and
the harness's own credential stores `~/.claude` and `~/.claude.json` are fixed
in camp's code as a floor. The rule denies a target that is at, under, **or
above** any entry — so rooting a window at the home directory itself cannot
launder every credential store inside it past the gate. The refusal names the
credential rule and no group configuration can permit it.

**Every `account` any group declares is added to that deny list**, so a second
account's credential directory is protected exactly like the first — including
from a *different* group. The derivation is additive only: a group config can
extend the floor and can never remove, narrow, or shadow an entry, so no group
config can permit a denied path.

### Bringing a dead session back

Resuming a dead conversation happens by reaching the workspace through the
door — `camp attach <slug>` or `camp new <slug>`. If the workspace's tmux
session itself is gone, reaching it that way brings its windows back: each
window that held a conversation prints what it held and how to resume it —
`camp: this window held conversation <id>` and `camp: resume it with: <the
harness's own resume command>` — and the operator decides which conversations
to resume, and when, from inside that shell. camp starts no conversation on
the way back.

## Attach

`camp attach` hands your terminal to a running session, reached by the
workspace's own slug — on this machine or a declared one:

```
camp attach
camp attach <slug>
camp attach <slug> --host <name>
```

With no slug, it offers a numbered picker over the resolved group's own
workspaces — from inside a configured group, or with `--group` — and reads
one choice.

`<slug>` is checked against the resolved group's own workspace slugs: a
match creates or connects that workspace's tmux session — creating it if
nothing is running yet, joining it if something already is — and hands you
the terminal. A slug matching no workspace refuses:

```
camp attach: no workspace named <slug> in group <group> — 'camp list' shows
its workspaces
```

Outside tmux this attaches directly; from inside an existing tmux session it
moves your client there instead of nesting, so hopping between workspaces
never tears down the one you came from.

`<slug> --host <name>` resolves the group locally — `--group` if given,
else the group your cwd resolves to, the same as a local attach — and
carries the slug plus that resolved group across to the named machine's own
camp, which resolves and refuses in its own words, exactly as if you had run
`camp attach <slug> --group <group>` there yourself. A group taken from
your cwd is named on stderr before the handoff. No group resolving
locally refuses locally, with the same needs-group line above, and no
machine is contacted.

Exit status is the attaching multiplexer's own once the handoff happens, and
camp's own before it: `1` for a refusal, `2` when the workspace was
resurrected but at least one window did not come back — only when stdin or
stdout is not a terminal; an interactive attach still hands the terminal
over and exits `0`.

## Remote hosts

Declare a remote machine once, in `~/.config/camp/hosts.toml`:

```toml
[hosts.andromeda]
ssh = "andromeda.lan"
camp_bin = "/home/tom/.local/state/trailhead/bin/camp"
```

`ssh` defaults to the table key itself — the destination a plain `ssh <name>`
would use — and `camp_bin` defaults to the bare command name `camp`; declare
it explicitly whenever `camp` is not on that host's non-interactive PATH,
which is the common case over a plain SSH invocation.

`hosts.toml` also carries this machine's own name, as a top-level
`self_name` — reserved separately from `[hosts.<name>]` so it can never
collide with a declared peer:

```toml
self_name = "sunrise"
```

`camp env ls` reads only the hosts a top-level `env_hosts` list names, in that
order, plus this machine. Each name must be a `[hosts.<name>]` table in the
same file, or this machine's own `self_name`; an undeclared name, or one
listed twice, is refused naming the file and the entry. Only `camp env` reads
the key, so a mistake in it never breaks another verb:

```toml
self_name = "sunrise"
env_hosts = ["andromeda"]

[hosts.andromeda]
ssh = "andromeda.lan"
camp_bin = "/home/tom/.local/state/trailhead/bin/camp"
```

Every machine `camp transfer` runs between must declare its **own**,
**different** `self_name` — nothing here checks that for you. A machine
that never declares one is a supported "not yet participating" state, not
an error; `camp transfer` itself refuses on that host and names this file
and the requirement (see [Transferring a workspace](#transferring-a-workspace)
below — the refusal, not this section, is the primary way an operator
learns the file exists). Two machines sharing a name silently pass every
ownership check on *both* sides at once, since a peer's declared name is
only ever compared for equality — pick names that cannot collide, the way
`andromeda`/`sunrise` do above, not `host1`/`host2`.

```
camp list --host <name>
camp list --host <name> --json
```

Both connect over `BatchMode=yes` SSH and answer for every configured group
on that machine in one call. `--host` refuses alongside `--group` and
`--all-groups`. A host name not declared in `hosts.toml` is refused the same
way.

`--host` also forwards a slug, plus the group it resolves to locally, to
that machine's door: `camp attach <slug> --host <name>`, described under
[Attach](#attach) above, and `camp new <slug> --host <name>`, described
under [Creating a workspace on another machine](#creating-a-workspace-on-another-machine)
below. `camp status`, `camp stop` and `camp remove` take `--host <name>` the
same way — see
[Checking, stopping and removing a workspace on another machine](#checking-stopping-and-removing-a-workspace-on-another-machine)
below.

A failure to connect, authenticate, or run camp on the far side is its own
rendered outcome rather than a crash: unreachable, connected but stalled
before answering, an unrecognized host key, a changed host key, camp not
resolvable on that host (declare `camp_bin`), every credential offered
refused, or the remote camp's own refusal relayed verbatim.

`--host <name>` names one machine and answers for every group on it.
`camp list` also takes `--all-hosts` (short: `-a`), which is the opposite
shape: **this resolved group, on every declared machine plus the one
you're typing on** — the asymmetry an operator otherwise has to learn the
hard way, so it is stated here rather than left implicit. `-ag` (the
bundled short form of `-a -g`) widens the group axis too, for every group
on every machine; `-a --group <group>` composes to ask for one named group
on machines generally, without needing a resolvable cwd.

```
camp list -a --group <group>
camp list --all-hosts --group <group> --json
camp list -ag --json
```

(`-a`/`--all-hosts` also resolve the group from cwd, the same as plain
`camp list` — `--group <group>` is shown explicitly above only so each form
is runnable from any cwd.)

Declared hosts are contacted concurrently, and the merged answer is grouped
by machine on the human path — the local machine first (named by
`self_name` in `hosts.toml`, or `this machine` when undeclared), then every
declared host in the order `hosts.toml` declares it — with a failed
machine's line printed under its own header rather than aborting the rest.
The `--json` path is one flat array in the same order, every row carrying
`host`. `-a` refuses alongside `--host` (they name a machine's worth of
groups and a group's worth of machines at once) and, with no group resolved
from cwd or `--group`, refuses naming `-ag` or `--group <group>` as the ways
forward — it never falls back to the legacy standalone-worktree source.

### Creating a workspace on another machine

```
camp new <slug> --host <name>
camp new <slug> --host <name> --group <group>
camp new <slug> --host <name> --no-attach
camp new <slug> --host <name> --no-session --group <group>
```

`camp new <slug> --host <name>` hands your terminal to the named machine's
own `camp new`, over `ssh -t`. Without `--group`, the group is the one your
cwd resolves to; with it, the group you name. Either way the group resolves
**on this machine** and is forwarded to the far side by name, exactly as
`camp attach <slug> --host <name>` does. A group taken from your cwd is
named on stderr — `camp new: group '<group>' (from this directory)` — before
the handoff. Creation flags you give
(`--no-attach`, `--no-session`, `--no-wait`, `--activate`, `--json`) ride
along to the far side; any other flag is refused.

Everything answerable here is refused here, before any connection: a
malformed slug, a `<name>` not declared in `hosts.toml`, a group that does not
resolve, a flag creation does not accept. No machine is contacted for any of
them.

Before the first run, the far side needs: `camp` reachable at that host's
`camp_bin`, a group configured under the same name, each of that group's
member repos already cloned at that host's own repo roots, `tmux` installed
(unless you pass `--no-session`), and a `self_name` declared in its own
`hosts.toml` — without one the workspace is still created, but with no
recorded owner.
The far side's own `camp new` says what it lacks, in its own words, and
prints its provisioning guidance.

After the handoff, the terminal and the exit status are ssh's: the far
side prints its created line, you land in its tmux session, and detaching
returns you to this shell with the status the far side ended with
(`0` for a normal detach). Running the same line again re-enters the
workspace rather than creating a second one. A dry run requested through the
environment (`CAMP_DRY_RUN=1`) is forwarded as `--dry-run`, and the far side
answers with its own dry-run line and creates nothing — as it does for
`--dry-run` given on the command line, including together with `--no-attach`.

If the connection fails or drops, what you see is ssh's own error; check
where things stand with `camp list --host <name>` or
`camp status --name <slug> --host <name>`, and run the same line again — it
re-enters.
A host-key mismatch is fixed by verifying the new key and updating
`known_hosts`, never by relaxing the host-key checks. The far side's camp
may be older than this one and refuse a flag in its own words after the
handoff. `--json` under the requested terminal merges the far side's streams,
and `--no-attach` still opens a connection.

### Checking, stopping and removing a workspace on another machine

```
camp status --name <slug> --host <name>
camp stop <slug> --host <name>
camp remove <slug> --host <name> --dry-run
camp remove <slug> --host <name>
```

Each hands this process to the named machine's own `camp status`,
`camp stop` or `camp remove`, over plain `ssh`. As with `camp new --host`,
the group is the one your cwd resolves to, or the one `--group <group>`
names; it resolves **on this machine** and is forwarded by name, and a group
taken from your cwd is named on stderr before anything is handed over. The slug is
always named — `camp remove` takes it positionally or as `--name <slug>`,
never both — because a fresh login on the far side sits in `$HOME`, where no
workspace is implied. `camp status --host <name>` without `--name` answers
with that group's fleet view on the far side.

Each verb accepts exactly the flags its local form does and forwards the
ones you give: `--json` for `status` and `stop`, `--stale` and `--days` for
`status`, `--force` and `--dry-run` for `remove`. A malformed slug, an
undeclared host, a group that does not resolve, or a flag the local form
would refuse is refused here, before any connection.

No terminal is requested, so the far side's stdout and stderr stay separate
— `--json` reads cleanly, and the shellenv wrapper never `cd`s after a remote
`camp remove` — and the exit status is the far side's own, including
`camp status`'s `0`/`2`/`3`. Every check the far side runs locally still
runs: `camp remove` refuses a workspace that has a Claude conversation running in
tmux or uncommitted work (`--force` overrides, as it does locally), stops
the workspace's tmux session, and kills any process still rooted in the
workspace. If the connection fails, what you see is ssh's own error.

`camp remove` leaves the workspace's branch in each far-side member repo —
`worktree-<slug>` unless the group's `[branch] pattern` says otherwise;
deleting those is your call.

## Listing environments

```
camp env ls [HOST]
```

Lists the dev environments running on this machine and on every host `env_hosts`
names (see [Remote hosts](#remote-hosts)), whatever group your directory resolves
to. Every machine is read at the same time, so the listing takes about as long as
the slowest one. The blocks always print in the same order: this machine first, then
the hosts in the order `env_hosts` names them. A block prints as soon as its machine
and every machine before it have answered:

```
this machine (andromeda)
  levr  ben-feature  stopped
  levr  main         running
perseus
  levr  main  running
not opted in: toms-macbook-pro (add to env_hosts in ~/.config/camp/hosts.toml)
```

Each line is a group, a name and `running` or `stopped`, sorted by group then name.
A machine that answered but runs nothing says `no environments`; one whose Docker
is missing or stopped says `Docker is not installed` or `Docker is not running`; one
that gave no believable answer says `unreadable: <reason>`, including
`unreadable: no answer within 30s`. Hosts declared in `hosts.toml` but left out of
`env_hosts` are never contacted and are named on the closing `not opted in:` line.
A host whose name is this machine's `self_name` is this machine and is read once.

Exit `0` means the listing rendered, not that every host answered: an unreadable
host is a line in the answer. Exit `1` means camp refused to list: the hosts file is
malformed, `env_hosts` is invalid, more than one argument was given, `HOST` is not
one camp knows or not a host name, or `--host` was used (it has no meaning here; name
the host as the argument). A bare `camp env`, or any subcommand other
than `ls`, `attach`, `status` or `detach`, prints one usage line naming those four and
exits `1`.

Ctrl-C ends a listing at once: camp ends every `ssh` and `docker` it had started for the
reads (whether or not the signal reached them), prints `camp env: interrupted` to stderr
and exits `130`, with no traceback. Blocks already printed stay as they are. If the
output is closed (`camp env ls | head -1`), camp ends the reads still running the same
way at the next line it tries to write (an `attached:` line, a block or the `not opted
in:` line), then exits `1` quietly.

`camp env ls HOST` lists that one machine alone, whether or not `env_hosts` names it,
and reads no other: a declared host is read over ssh, `local` or this machine's
`self_name` is read here (never over ssh, even with a `[hosts.<self_name>]` table), and
the block looks the same either way, with no `not opted in:` line after it. A name that
is not declared is refused (`camp env: no host named <host> in <file>; declared: …`), as
is text that is not a host name, with nothing printed on stdout.

When something is attached (see below), `ls` opens with its `attached:` line, then lists
as before; when the process table cannot be read it says
`camp env: could not tell whether anything is attached: <why>` on stderr and lists anyway.

On a Mac, `Docker is not installed` can also mean `docker` is not on the PATH a
non-interactive ssh command gets, even though it works in your terminal.

A project's environments appear only once its containers carry the contract: the
labels `camp.env.group` (the group) and `camp.env.name` (the environment's name),
and a container name of the group, then `-env-`, then the name, such as
`levr-env-main`. Group and name are lowercase letters, digits and hyphens. A
container that carries both labels under any other name is skipped. An existing
container gains the labels only by being rebuilt.

Camp also reads each environment's published ports from Docker. A running
environment's container may publish ports only on the loopback address, over tcp,
with both the host port and the container port between 1024 and 65535: Docker
renders those as `127.0.0.1:<host port>-><container port>/tcp`, comma separated.
A stopped container publishes nothing, and that is fine. Camp reads
`127.0.0.1:28081->8081/tcp, 127.0.0.1:28080->8080/tcp` as the pairs (container
port, host port) `(8080, 28080)` and `(8081, 28081)`, in container-port order.
Anything else on any container carrying both labels, a skipped one included (a
port published on all interfaces, on an IPv6 address, over udp, as a range, or
outside that span, or the same container port published twice in one record), makes the
whole machine `unreadable`, and the reason names the line and the defect, not the value.

## Attaching an environment

```
camp env attach NAME              # a bare name, resolved across this machine and every opted-in host
camp env attach HOST/NAME         # that host only, opted in or not
camp env attach HOST/GROUP/NAME   # that host, that group
```

Puts one remote environment on this machine's localhost. An environment publishes each
of its ports on its own machine's loopback; its **standard ports** are the container
side of those mappings (`127.0.0.1:18080->8080/tcp` is reached here at
`localhost:8080`). Attaching starts one background `ssh` forward that holds every
standard port on 127.0.0.1 and carries it to the published port on the host:

```
$ camp env attach main
attached perseus/levr/main on ports 5173 8080 8443; its health was not checked
```

The environment is named in its fully qualified form whatever form you typed, and the
ports ascend. The line names only the environment's ports: a forward from your own ssh
config for that host (`LocalForward`, `RemoteForward`, `DynamicForward`) rides along with
the attachment, and if one of its ports is busy, attach fails on that port. Camp does not check the environment's health: a running container with a
forward in front of it can still be failing behind it. Like `ls`, attach ignores the
current camp group. A bare name must match exactly one environment on every machine
that could have it; a name on this machine, or `local/NAME`, is refused (attaching an
environment on this machine is not supported yet).

There is one attachment per machine, because a machine has one set of standard ports.
Attach assumes a single-user machine: the forward listens on 127.0.0.1, and any local user can
connect there and reach the environment through your ssh session (inherent to `ssh -L`), so do
not attach on a machine other people log in to.
Attach checks, in order: that nothing is attached (before any host is read), the target,
that the environment is running and publishes ports, and that every standard port is
free on 127.0.0.1 and ::1, and off Linux on 0.0.0.0 and :: too (bound with `SO_REUSEADDR`,
as ssh binds, so a port only in TIME_WAIT is free). It then starts the forward and finds it again in the
process table by a fresh id. Nothing is written to disk; the forward carries a
`-o Tag=camp-env:<id>:<host>/<group>/<name>` option, and a forward whose link has died
ends on its own within about 45 seconds. Each refusal exits `1` with one line on stderr
and starts nothing:

```
$ camp env attach perseus/main
camp env: perseus/levr/main is attached; run camp env detach before attaching another (a forward whose link has died ends on its own within about 45s)
$ camp env attach andromeda/old
camp env: andromeda/levr/old is stopped; start it with its project's own tooling, then attach again
$ camp env attach main
camp env: port 8080 is held by python (pid 1644110); stop it, then attach again
```

If ssh cannot start the forward (a port taken between the check and ssh's start, a
refused connection), attach says `camp env: attach failed: ssh could not start the
forward: <ssh's line>`. If anything goes wrong after the forward started, including an
interrupt (exit `130`), camp ends the forward carrying that attach's id, and only that
one, and says so if it could not.

A bare name reads this machine and every opted-in host at the same time. An interrupt
while attach is reading machines (a bare name or `HOST/NAME`) prints `camp env:
interrupted`, exits `130` and ends every `ssh` and `docker` started for the reads, before
any forward exists.

### Status and detach

```
camp env status                   # what is attached on this machine
camp env detach                   # end it and free its ports
```

Both read only the process table, so they work from any directory and recognise an
attachment whichever camp checkout or install made it. `status` prints one `attached:`
line per recognised forward, or `nothing attached` (exit `0`). It does not check the
environment's health, so an attachment whose environment has since stopped still reads
attached until it is detached. When the table cannot be read it says
`camp env: cannot tell what is attached: <why>` on stderr and exits `1`, rather than
claiming nothing is attached. `detach` ends every recognised forward (asking first, then
forcing one that has not ended within two seconds) and waits up to 3s for each of its
ports to bind free again. If a forward cannot be ended, or a port is still held by
something else, it says which, and by what, on stderr and exits `1`. If the process table
cannot be read it says whether anything was signalled first.

```
$ camp env status
attached: perseus/levr/main on ports 39291 44659 51059; its health was not checked
$ camp env detach
detached perseus/levr/main; ports 39291 44659 51059 are free
$ camp env detach
nothing attached
```

## Transferring a workspace

```
camp transfer <slug> --to <peer> [--dry-run] [--overwrite] [--json]
```

Moves a workspace's committed history, working-tree content, and every
conversation rooted in it directly to a declared peer host (see [Remote
hosts](#remote-hosts) for declaring one) — and, as the transfer's last step,
ownership itself: the peer becomes the recorded owner, and this host stops
offering the conversations that just crossed. A conversation that cannot
cross — its transcript is unreadable or gone, it changed mid-stream, or the
peer refused it — never blocks the transfer: the rest still moves, and the
verb ends in an error (exit 13) naming each one left behind, still resumable
on this host. `--dry-run` previews the same checks without moving anything. A workspace already present on the peer and
owned by this host needs `--overwrite` to be replaced.

Each member's regenerable state — build output, installed dependencies,
anything a transfer should recreate on the peer rather than copy — is
declared per member as `excluded`, a list of paths relative to that
member's worktree inside the workspace (`<workspace>/<member>`) — the tree a
transfer would walk, not the original clone:

```toml
[[members]]
name = "trailhead-ai.github.io"
repo_root = "/path/to/trailhead-ai.github.io"
excluded = ["node_modules"]
```

Absence of the key is its own state, distinct from declaring it empty: a
member that has never declared `excluded` reads as "never declared" (not
"declares nothing regenerable"), and `camp transfer --dry-run` refuses by
name, listing the member(s), until every member states one or the other —
an empty list is a legitimate answer, silence is not.

Exit codes:

```
0  every check passed — a clean verdict with --dry-run, or (without it) the
   transfer completed
1  an unexpected/local error (bad flags, malformed config)
3  not clean, for a reason with no more specific code below
4  this host does not own the workspace
5  the peer could not be reached
6  no workspace is recorded here for that slug
7  the named peer is not declared in hosts.toml
8  the workspace already exists on the peer, owned by this host — pass
   --overwrite to replace it
9  a move phase failed before ownership moved — nothing after it ran;
   re-running the transfer is safe
10 a move phase failed after ownership had already moved to the peer — a
   re-run is NOT safe; continue the work on the peer and compare the two
   hosts' records to confirm they disagree
11 ownership moved cleanly but at least one crossed conversation's release
   failed — this host may still hold a resumable copy of it; see the
   FAILED line(s) printed for which conversation(s) still need cleaning up
   by hand
12 whether ownership moved is genuinely unknown, even after re-probing the
   peer — check the peer directly with `camp transfer-probe` before doing
   anything else
13 the transfer completed and ownership moved, but at least one conversation
   did not cross — each is named with why, and is still resumable on this
   host (11 takes precedence when a release also failed)
```

`transfer` and `transfer-probe` (the wire-level answer `--dry-run` reads
from the peer) are reserved verb names, and so is `transfer-receive` (the
peer side of a move), so none of the three can be dispatched as a bare slug
(`camp transfer` alone always means the verb). `transfer-probe` and
`transfer-receive` are each intercepted before a group is ever resolved, and
that interception — not membership in the reserved set — is what stops a
same-named workspace slug shadowing them today; the reserved set is the
backstop if that interception is ever reordered or removed. A workspace is
still free to *be named* `transfer`, `transfer-probe`, or `transfer-receive`,
and stays fully reachable through its group's own named verbs:

```
camp transfer transfer --to <peer> --dry-run --group <name>
camp transfer-probe --group <name> --slug transfer-probe
camp transfer transfer-receive --to <peer> --dry-run --group <name>
```

The first previews a workspace literally named `transfer`; the second
answers for one named `transfer-probe`; the third previews one named
`transfer-receive`.

## Retired verbs

A retired verb prints its replacement and exits nonzero rather than doing
anything:

```
camp <retired verb>: this command has been replaced — use 'camp <replacement>' instead.
```

| Retired | Replacement |
|---|---|
| `camp open` | `camp new` |
| `camp break` | `camp remove` |
| `camp init` | `camp group` |
| `camp ai` | `camp new` |
| `camp enter` | `camp activate` |
| `camp launch` | `camp attach` |
| `camp resume` | `camp attach` |
| `camp bookmark` | `camp attach` |
| `camp sessions` | `camp list` |
| `camp kill` | `camp stop` |

## Group setup

```
camp group <name> --member NAME=PATH [--member NAME=PATH ...]
```
Authors a group config TOML and wires SessionStart hooks into each member repo.

Everything else in a group config is optional and off until you add it — including
the `[launch] account` binding described under
[Declaring a group's account](#declaring-a-groups-account). The full schema
is documented on `camp.group.config`.
