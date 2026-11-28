"""Install orchestrator for `trailhead install`.

Config-driven, non-interactive, multi-harness:

  1. Detect harnesses on the machine (e.g. ~/.claude → claude_code).
  2. Resolve the effective config (config file + CLI overrides) → which harnesses,
     which plugins (subagents/skills + overrides), and the per-tool CLI flags.
  3. For each resolved harness: compose the selected plugins and install them via
     the harness (wire + harness registration tail), under the wire lock.
  4. Build the CLI shim dir (harness-independent, additive) for every CLI-bearing
     tool (any tool whose manifest declares `cli_bin`) whose flag is enabled.
     trailhead does NOT edit your shell rc — it tells you to add
     `eval "$(… shellenv)"`.
  5. Install the user-level ruleset of every wired tool whose manifest declares
     one, into each resolved harness. A harness with no user-ruleset support
     degrades visibly (it says so) rather than silently skipping.
  6. Bootstrap the lore machine via `lore init` (non-interactive + idempotent):
     vault + global index + write-protection guardrail + agent rules. A failed
     bootstrap propagates as a non-zero install exit with the lore stderr — it is
     never swallowed. Harness-agnostic (Axiom 1): no harness-specific branching.
  7. Register the bundled core vault: copy the checkout's ``core-vault/`` folder into
     a directory trailhead owns and add it to lore as the read-only, trusted vault
     ``core`` (``trailhead/core_vault.py``). Runs only after ``lore init`` succeeds;
     it never changes the exit code, always prints one core-vault line, and without
     lore prints that it skipped the step. Rollback before a lore downgrade is
     described in ``trailhead/core_vault.py`` and INSTALL.md.
  8. Print the summary.

No presets, no interactive prompts, no remote fetch, no install manifest — the
repo checkout IS the source ("install = clone the repo").

Upgrades are additive: re-running install only adds; it never removes a plugin
or CLI shim that a previous run installed. The shim build itself is
``build_cli_shims``, which ``trailhead update`` calls too so both build the same
set (the enabled plugin CLIs plus ``bin/trailhead`` when executable and ``bin/ranger``).

No harness found (and none named): warn, still build the CLI shims, exit non-zero.

Hermeticity: detect_harnesses / wire / create_shims / get_harness are
imported at module level so tests can patch them.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterable
import json
import os
import sys
from pathlib import Path

from trailhead.capabilities import (
    ConfineError,
    cli_bearing_manifests,
    ruleset_bearing_manifests,
)
from trailhead.compose import UnknownSkillError, UnknownSubagentError
from trailhead.core_vault import (
    CoreVaultOutcome,
    install_core_vault,
    lock_held_core_vault,
    lock_unavailable_core_vault,
    skipped_core_vault,
)
from trailhead.harness import detect_harnesses, get_harness
from trailhead.install_config import (
    ConfigResolveError,
    resolve_config,
    resolve_config_path,
)
from trailhead.pathint import (
    EVAL_SHIM_EXTRA_ENV,
    GroupLookup,
    PathIntegrationError,
    PinnedCodeRefused,
    PinnedShimOptions,
    create_shims,
    repo_root,
    resolve_eval_runner,
    resolve_shim_dir,
    trailhead_bin_executable,
)
from trailhead.provenance import write_stamp
from trailhead.paths import PathResolutionError
from trailhead.wire import LockError, WireError, default_manifest_paths, wire, wire_lock

_REPO_ROOT = repo_root()
_TRAILHEAD_BIN = _REPO_ROOT / "bin" / "trailhead"
_RANGER_BIN = _REPO_ROOT / "bin" / "ranger"
_GATEWAY_BIN = _REPO_ROOT / "bin" / "outpost-gateway"
_GATEWAY_SCRIPT = _REPO_ROOT / "bin" / "_outpost_gateway.py"
_REGISTER_SCRIPT = _REPO_ROOT / "bin" / "_gateway_register.py"
_AUTH_HEADER_SCRIPT = _REPO_ROOT / "bin" / "_gateway_auth_header.py"
_EVAL_SCRIPT = _REPO_ROOT / "bin" / "_portage_eval.py"


def resolve_cli_tools(cli_flags: dict[str, bool]) -> dict[str, Path]:
    """Resolve each enabled CLI-bearing tool to its shippable binary path.

    ``cli_flags`` (from ``ResolvedConfig``) already only contains tools whose
    manifest declares ``cli_bin`` (see ``install_config._resolve_cli_flags``);
    this resolves each enabled one via its manifest's ``plugin_root / cli_bin``
    and drops any whose binary doesn't actually exist on disk.
    """
    manifests = cli_bearing_manifests(default_manifest_paths())
    tools: dict[str, Path] = {}
    for name, enabled in cli_flags.items():
        if not enabled:
            continue
        manifest = manifests[name]
        bin_path = manifest.plugin_root / manifest.cli_bin
        if bin_path.exists():
            tools[name] = bin_path
    return tools


def outpost_enabled(cfg) -> bool:
    """Whether the resolved config installs the Outpost plugin into any harness."""
    return any(p.name == "outpost" for h in cfg.harnesses for p in h.plugins)


def _with_own_binaries(cli_tools: dict[str, Path], root: Path | None) -> dict[str, Path]:
    """The shim set: the plugin CLIs plus the repo's own ``bin/trailhead`` when it is
    executable and ``bin/ranger`` when present — of *root* when given, else of this checkout."""
    trailhead_bin = _TRAILHEAD_BIN if root is None else root / "bin" / "trailhead"
    ranger_bin = _RANGER_BIN if root is None else root / "bin" / "ranger"
    tools = dict(cli_tools)
    if trailhead_bin_executable(trailhead_bin.parent.parent):
        tools["trailhead"] = trailhead_bin
    if ranger_bin.exists():
        tools["ranger"] = ranger_bin
    return tools


_BAKED_STATE_VARS = ("TRAILHEAD_STATE_DIR", "OUTPOST_STATE_DIR", "CAMP_STATE_DIR", "XDG_STATE_HOME")


def _baked_state_env(env: dict[str, str]) -> dict[str, str]:
    """What the gateway shims fix at install: the operator's home and each state-folder variable *env* sets."""
    baked = {"HOME": env.get("HOME") or str(Path.home())}
    baked.update({var: env[var] for var in _BAKED_STATE_VARS if env.get(var)})
    return baked


def build_cli_shims(
    cli_tools: dict[str, Path],
    *,
    env: dict[str, str],
    root: Path | None = None,
    outpost_enabled: bool = False,
    sandbox_write_roots: Iterable[Path] | None = None,
    euid: int | None = None,
    group_members: GroupLookup | None = None,
    on_refused_pin: Callable[[PinnedCodeRefused], None] | None = None,
) -> Path | None:
    """Build the CLI shim dir for *cli_tools* plus ``bin/trailhead`` and ``bin/ranger``
    (plus, when *outpost_enabled*, the ``outpost-gateway``, ``trailhead-gateway-register`` and
    ``trailhead-gateway-auth-header`` shims pinned to this interpreter, because the harness runs
    all three outside its sandbox: the first as an excluded command, the others from the Outpost
    plugin's SessionStart hook and its tool server's headersHelper; the header shim is deliberately
    not an excluded command, so a sandboxed call of it cannot read the credential), and, when portage's CLI
    is among *cli_tools*, the ``portage-eval`` shim pinned the same
    way with the eval runner resolved now; the one shim build shared by ``trailhead install`` and ``trailhead update``.

    Returns the shim dir, or ``None`` when *cli_tools* is empty — an install that
    disables every CLI builds no shims, and the repo's own binaries alone do not change that.
    Shims already in the dir are rewritten, so a build from a different *root* repoints them. Raises whatever
    ``create_shims`` raises; the caller decides how loudly to fail.

    The gateway shims run outside the sandbox, so building them is refused (``PathIntegrationError``
    naming the path) when the repository root, a folder on the way to it, a file of the ``trailhead`` package,
    the script or the interpreter is under a folder the sandbox may write (*sandbox_write_roots*, by default
    ``launch_profile.session_write_roots``), owned by someone else (*euid* is the trusted user), or writable by
    group or others (writable by a group is accepted when every account in it is root, the operator or an
    operating-system service account; *group_members* reads a group). They fix ``HOME`` and the state-folder
    variables *env* sets, instead of passing the caller's through.

    With *on_refused_pin*, a refused gateway shim is handed to it and every other shim is still built, so a
    refusal costs only the shims it is about; without it the refusal is raised and nothing is built.
    """
    if not cli_tools:
        return None
    shim_root = _REPO_ROOT if root is None else root
    pinned = {}
    options: dict[str, PinnedShimOptions] = {}
    if outpost_enabled:
        for name, default in (
            ("outpost-gateway", _GATEWAY_SCRIPT),
            ("trailhead-gateway-register", _REGISTER_SCRIPT),
            ("trailhead-gateway-auth-header", _AUTH_HEADER_SCRIPT),
        ):
            script = default if root is None else root / "bin" / default.name
            if script.exists():
                pinned[name] = script
                options[name] = PinnedShimOptions(fixed_env=_baked_state_env(env), pass_state_env=False, pin_code=True)
    eval_script = _EVAL_SCRIPT if root is None else root / "bin" / _EVAL_SCRIPT.name
    if "portage" in cli_tools and eval_script.exists():
        try:
            runner = resolve_eval_runner(env)
        except PathIntegrationError as exc:
            if (resolve_shim_dir(env=env) / "portage-eval").exists():
                print(f"trailhead: {exc}; the existing `portage-eval` was kept as is and still points at its "
                      "earlier runner; put `claude` on PATH, then run `trailhead update`", file=sys.stderr)
            else:
                print(f"trailhead: {exc}; `portage-eval` was not built", file=sys.stderr)
        else:
            pinned["portage-eval"] = eval_script
            options["portage-eval"] = PinnedShimOptions(
                extra_env=EVAL_SHIM_EXTRA_ENV,
                fixed_env={
                    "PORTAGE_EVAL_RUNNER": str(runner),
                    "PORTAGE_EVAL_SHIM": str(resolve_shim_dir(env=env) / "portage-eval"),
                },
            )
    def build(scripts: dict[str, Path]) -> Path:
        return create_shims(
            _with_own_binaries(cli_tools, root), str(shim_root), env=env, pinned_scripts=scripts,
            pinned_options=options, sandbox_write_roots=sandbox_write_roots, euid=euid, group_members=group_members,
        ).shim_dir

    try:
        return build(pinned)
    except PinnedCodeRefused as exc:
        if on_refused_pin is None:
            raise
        on_refused_pin(exc)
        return build({name: script for name, script in pinned.items() if not options[name].pin_code})


def warn_refused_pin(exc: PinnedCodeRefused) -> None:
    """Report a refused gateway shim as a warning: the other CLIs were still shimmed."""
    print(f"trailhead: {exc}; every other CLI was shimmed", file=sys.stderr)


def install_user_rulesets(
    harness,
    plugin_names: list[str],
    *,
    env: dict[str, str],
    quiet: bool = False,
) -> None:
    """Install every wired plugin's declared user-level ruleset into *harness*.

    A ruleset ships with its plugin's selection: only tools present in
    *plugin_names* contribute, so deselecting a plugin deselects its rules too.
    The ruleset name is derived from the plugin key rather than declared, keeping
    every plugin's rules in one obvious namespace. That key — the same one that
    decides whether the plugin is selected at all — is the ONLY acceptable source
    for it: the manifest's self-declared ``[tool] name`` is plugin-supplied
    content, and using it here would let a plugin file choose the filename written
    into the user's harness config dir, or silently claim another plugin's.
    ``resolve_cli_tools`` above keys off the same trusted name for the same
    reason.

    Content is the manifest's markdown file read verbatim — identical bytes on
    every run — because the harness decides "installed / stale" by comparing the
    whole file; anything interpolated here would report permanent drift.

    A harness without user-ruleset support degrades VISIBLY: the notice goes to
    stderr regardless of ``quiet``, so nobody is left believing rules installed.
    An unreadable declared ruleset, or an unwritable ruleset surface, is likewise
    a warning rather than a traceback — the plugins themselves already installed.
    "Unreadable" includes bytes that are not valid utf-8 on EITHER side of the
    drift compare: a hand-edited or legacy ruleset file already on disk decodes
    through the same strict codec, and its failure must degrade the same way.
    """
    for name, manifest in ruleset_bearing_manifests(default_manifest_paths()).items():
        if name not in plugin_names:
            continue
        ruleset_name = f"trailhead-{name}"
        try:
            # utf-8 explicitly: rulesets carry non-ASCII prose, and the locale
            # encoding would corrupt the bytes the drift compare depends on.
            content = manifest.ruleset_path().read_text(encoding="utf-8")
            status = harness.user_ruleset_status(ruleset_name, content, env=env)
        except (OSError, UnicodeError, ConfineError) as exc:
            # The plugins are installed; only the rules file failed to load.
            print(
                f"trailhead: could not install the {name} ruleset for "
                f"{harness.name}: {exc}",
                file=sys.stderr,
            )
            continue
        if status == "unsupported":
            print(
                f"trailhead: notice: harness {harness.name!r} has no user-level "
                f"ruleset support — the {name} ruleset was not installed for it",
                file=sys.stderr,
            )
            continue
        try:
            harness.install_user_ruleset(ruleset_name, content, env=env)
        except (OSError, UnicodeError) as exc:
            # The plugins are installed; only the rules file failed to land.
            print(
                f"trailhead: could not install the {name} ruleset for "
                f"{harness.name}: {exc}",
                file=sys.stderr,
            )
            continue
        if not quiet:
            path = harness.user_ruleset_path(ruleset_name, env=env)
            verb = "up to date" if status == "current" else "installed"
            print(f"{harness.name}: {name} ruleset {verb} ({path})")


def run_lore_init(
    lore_bin: Path,
    *,
    env: dict[str, str],
    runner=None,
) -> tuple[int, str]:
    """Invoke ``lore init`` non-interactively and return ``(returncode, stderr)``.

    Harness-agnostic (Axiom 1): wires the lore bootstrap step the same way the
    rest of install shells out to a CLI — there is NO harness-specific branching
    here. ``lore init`` is itself non-interactive and idempotent, so this is safe
    to run on every install / re-install.

    The runner is injectable (Axiom 6) so tests never invoke the real
    ``lore init`` against the user's vault/state. The default captures output and
    does NOT raise on a non-zero exit — the caller decides how to surface it (a
    failed bootstrap must propagate as a non-zero install exit with the lore
    stderr, never be swallowed).
    """
    if runner is None:

        def runner(args, **kw):
            import subprocess

            return subprocess.run(args, **kw)

    proc = runner(
        [str(lore_bin), "init"],
        env=env,
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stderr or ""


def wire_all_harnesses(
    cfg,
    *,
    env: dict[str, str],
    runner=None,
    quiet: bool = False,
    as_json: bool = False,
) -> dict[str, list[str]]:
    """Compose and register every ``cfg.harnesses`` entry's plugin selection.

    This is the reusable wire entrypoint (the "install/wire path") both
    ``run_install`` and `trailhead update`'s apply mode drive: a fresh install
    wires under its own ``wire_lock``, while an upgrade holds that same lock
    across the git fast-forward *and* this call, so a concurrent install can
    never interleave with an in-flight upgrade. Callers are responsible for
    holding ``wire_lock`` — this function does not acquire it itself, so an
    upgrade's rollback path can call it again (against the reverted checkout)
    without re-entering the lock.

    Raises ``WireError`` naming the tool + stage on a per-tool failure;
    harnesses processed before the failure stay wired.
    """
    wired: dict[str, list[str]] = {}
    for rh in cfg.harnesses:
        harness = get_harness(rh.name)
        plugin_names = [p.name for p in rh.plugins]
        if not quiet and not as_json:
            print(f"installing into {rh.name}: {', '.join(plugin_names) or '(no plugins)'}…")
        wire(rh.selection(), harness=harness, env=env, runner=runner)
        wired[rh.name] = plugin_names
    return wired


def resolve_config_for_env(
    env: dict[str, str],
    *,
    config_arg: str | None = None,
    harnesses: list[str] | None = None,
    plugins: list[str] | None = None,
    no_camp: bool = False,
    no_lore: bool = False,
    no_portage: bool = False,
    no_docket: bool = False,
):
    """Resolve the install config: config file + CLI overrides + detection.

    The single config-resolution path. Called with no keyword overrides it
    resolves exactly what an unqualified `trailhead install` would, which is
    what apply-mode re-wiring (`trailhead update`) needs to recompose the same
    selection a fresh install would; `run_install` passes its own CLI
    overrides through the same call.

    Raises ``ConfigResolveError`` / ``UnknownSubagentError`` /
    ``UnknownSkillError`` — the caller decides how to surface them.
    """
    detected = [h.name for h in detect_harnesses(env)]
    config_path = resolve_config_path(config_arg, _REPO_ROOT)
    return resolve_config(
        config_path=config_path,
        cli_harnesses=harnesses,
        cli_plugins=plugins,
        no_camp=no_camp,
        no_lore=no_lore,
        no_portage=no_portage,
        no_docket=no_docket,
        detected_harnesses=detected,
    )


def run_install(
    *,
    config_arg: str | None = None,
    harnesses: list[str] | None = None,
    plugins: list[str] | None = None,
    no_camp: bool = False,
    no_lore: bool = False,
    no_portage: bool = False,
    no_docket: bool = False,
    env: dict[str, str] | None = None,
    quiet: bool = False,
    as_json: bool = False,
    runner=None,
) -> int:
    """Execute the install pipeline. Returns an int exit code.

    Returns 0 on success, 1 on failure or when no harness was found.
    """
    _env = env if env is not None else dict(os.environ)

    # ------------------------------------------------------------------
    # Resolve config (file + CLI overrides + detection)
    # ------------------------------------------------------------------
    try:
        cfg = resolve_config_for_env(
            _env,
            config_arg=config_arg,
            harnesses=harnesses,
            plugins=plugins,
            no_camp=no_camp,
            no_lore=no_lore,
            no_portage=no_portage,
        no_docket=no_docket,
        )
    except (ConfigResolveError, UnknownSubagentError, UnknownSkillError) as exc:
        print(f"trailhead: {exc}", file=sys.stderr)
        return 1

    # ------------------------------------------------------------------
    # Wire plugins into each resolved harness (under the shared lock)
    # ------------------------------------------------------------------
    wired: dict[str, list[str]] = {}
    if cfg.harnesses:
        try:
            with wire_lock(env=_env):
                wired = wire_all_harnesses(cfg, env=_env, runner=runner, quiet=quiet, as_json=as_json)
        except LockError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        except WireError as exc:
            print(f"trailhead: {exc}", file=sys.stderr)
            return 1

        # --------------------------------------------------------------
        # Record install provenance — the only durable pointer from this
        # install back to the checkout it was run from. A checkout whose git
        # state can't be resolved (no commits, no upstream, no `origin`) is
        # a warning, never a reason to fail an otherwise-successful install.
        # --------------------------------------------------------------
        stamp_warning = write_stamp(_REPO_ROOT, env=_env)
        if stamp_warning:
            print(f"trailhead: {stamp_warning}", file=sys.stderr)

    # ------------------------------------------------------------------
    # Install each wired plugin's declared user-level ruleset into every
    # resolved harness. Additive and idempotent, and deliberately OUTSIDE the
    # wire lock: rules are harness-global guidance, not part of the composed
    # tree the lock protects.
    #
    # Placed here — right after wiring, ahead of the shim build and the CLI
    # bootstraps — because a ruleset belongs to the plugin selection just wired
    # and depends on nothing later: it needs no shim dir and no CLI on PATH.
    # Running it before those steps also keeps a rules-file problem from
    # interacting with them, since every failure mode above is a warning that
    # leaves the remaining install steps to run normally.
    # ------------------------------------------------------------------
    for rh in cfg.harnesses:
        install_user_rulesets(
            get_harness(rh.name), wired[rh.name], env=_env, quiet=quiet or as_json
        )

    # ------------------------------------------------------------------
    # Build the CLI shim dir (harness-independent, additive).
    # The shim dir's contents encode the selection; `shellenv` adds it to PATH.
    # ------------------------------------------------------------------
    cli_tools = resolve_cli_tools(cfg.cli_flags)

    shim_dir = None
    shim_build_failed = False
    if cli_tools:
        try:
            shim_dir = build_cli_shims(
                cli_tools, env=_env, outpost_enabled=outpost_enabled(cfg), on_refused_pin=warn_refused_pin
            )
        except Exception as exc:
            # M1: a shim-dir failure is a warning — wiring succeeded.
            shim_build_failed = True
            print(
                f"trailhead: could not build the CLI shim dir: {exc}\n"
                f"  (the plugins are installed; the CLIs just aren't shimmed)",
                file=sys.stderr,
            )

    # ------------------------------------------------------------------
    # Bootstrap the lore machine (vault + index + guardrail + agent rules).
    # `lore init` is non-interactive + idempotent; a failed bootstrap must
    # surface as a non-zero install exit with the lore stderr — never swallowed.
    # ------------------------------------------------------------------
    if "lore" in cli_tools:
        rc, lore_stderr = run_lore_init(cli_tools["lore"], env=_env, runner=runner)
        if rc != 0:
            if lore_stderr:
                print(lore_stderr.rstrip(), file=sys.stderr)
            print(
                f"trailhead: lore init failed (exit {rc})",
                file=sys.stderr,
            )
            return 1

    # The core vault needs lore's config to exist, so it runs right after `lore init`.
    # Its human line goes to stderr under --json so stdout stays one JSON document.
    core_out = sys.stderr if as_json else None
    if "lore" in cli_tools:
        # Taken here, never inside install_core_vault: an updater already holding the
        # lock calls the step itself. A held lock degrades the step, not the install.
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(wire_lock(env=_env))
            except LockError as exc:
                core_vault = lock_held_core_vault(exc.lock_path)
            except (PathResolutionError, OSError) as exc:
                core_vault = lock_unavailable_core_vault(exc, lore_bin=cli_tools["lore"])
            else:
                core_vault = install_core_vault(
                    source=_REPO_ROOT / "core-vault",
                    env=_env,
                    lore_bin=cli_tools["lore"],
                    runner=runner,
                    file=core_out,
                )
    else:
        core_vault = skipped_core_vault(
            lore_enabled=bool(cfg.cli_flags.get("lore")), file=core_out
        )

    no_harness = not cfg.harnesses

    if as_json:
        _print_json_summary(
            cfg,
            wired,
            shim_dir,
            no_harness=no_harness,
            shim_build_failed=shim_build_failed,
            core_vault=core_vault,
        )
    else:
        _print_human_summary(
            cfg,
            wired,
            shim_dir,
            no_harness=no_harness,
            cli_tools=cli_tools,
            shim_build_failed=shim_build_failed,
        )

    if no_harness:
        print(
            "trailhead: no code harness detected (looked for ~/.claude). "
            "Built the CLI shims only — re-run with `--harness <name>` "
            "(e.g. claude_code) to install the agent-plugins.",
            file=sys.stderr,
        )
        return 1

    return 0


# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------


def _collect_overrides(cfg) -> list[tuple[str, str, str, str, str]]:
    """Collect active file_path overrides as (harness, plugin, kind, name, file_path).

    A config can point a selectable subagent/skill NAME at an arbitrary
    ``file_path``; ``compose.py`` copies that content into the composed tree
    UNCONFINED (deliberately — see its docstring) and registers it as trusted
    agent content, re-materialized on every install. Overrides are otherwise
    invisible to whoever runs `trailhead install` — this collection feeds the
    summary sections below so an override is never silent.
    """
    out: list[tuple[str, str, str, str, str]] = []
    for rh in cfg.harnesses:
        for plugin in rh.plugins:
            for kind, selection in (("subagent", plugin.subagents), ("skill", plugin.skills)):
                for name, override in selection.items():
                    if override is not None:
                        out.append((rh.name, plugin.name, kind, name, override))
    return out


def _print_human_summary(
    cfg, wired, shim_dir, *, no_harness: bool, cli_tools: dict[str, Path], shim_build_failed: bool
) -> None:
    lines: list[str] = []

    if wired:
        lines.append("installed plugins:")
        for harness_name, plugin_names in wired.items():
            lines.append(f"  {harness_name}: {', '.join(plugin_names) or '(none)'}")
        lines.append("")

    overrides = _collect_overrides(cfg)
    if overrides:
        lines.append("config overrides (non-repo content installed as trusted agent content):")
        for harness_name, plugin_name, kind, name, file_path in overrides:
            lines.append(f"  {harness_name}: {plugin_name}/{kind} {name} -> {file_path}")
        lines.append("")

    clis = sorted(name for name, enabled in cfg.cli_flags.items() if enabled)
    trailhead_available = trailhead_bin_executable(_REPO_ROOT)

    # The eval line only puts the plugin CLIs on PATH when the shim dir was
    # actually built — a failed build, or no resolvable CLI binaries, means
    # they must not be named in the "on your PATH" promise.
    path_clis = clis if shim_dir is not None else []
    if shim_dir is not None and _RANGER_BIN.exists():
        path_clis = [*path_clis, "ranger"]
    if shim_dir is not None and outpost_enabled(cfg) and _GATEWAY_BIN.exists():
        path_clis = [*path_clis, "outpost-gateway"]
    commands = list(path_clis)
    if trailhead_available:
        commands.append("trailhead")

    if clis or trailhead_available:
        if shim_dir is not None and clis:
            lines.append(f"CLIs ({', '.join(clis)}): shims in {shim_dir}")
        elif clis and shim_build_failed:
            lines.append(
                f"CLIs ({', '.join(clis)}): could not build the shim dir "
                "(see warning above) — use each CLI's full path for now:"
            )
            for name in clis:
                bin_path = cli_tools.get(name)
                if bin_path is not None:
                    lines.append(f"    {name}: {bin_path}")
        if commands:
            lines.append(
                f"  {', '.join(commands)} on your PATH: add this to your shell profile:"
            )
            lines.append(f'    eval "$({_TRAILHEAD_BIN} shellenv)"')
            lines.append("  then restart your shell (or re-eval it in the current one)")
        lines.append("")

    if not no_harness:
        lines.append("start a fresh Claude Code session to load the installed plugins")

    print("\n".join(lines).rstrip())


def _print_json_summary(
    cfg,
    wired,
    shim_dir,
    *,
    no_harness: bool,
    shim_build_failed: bool,
    core_vault: CoreVaultOutcome,
) -> None:
    data = {
        "harnesses": wired,
        "cli_flags": dict(cfg.cli_flags),
        "shim_dir": str(shim_dir) if shim_dir else None,
        "shim_build_failed": shim_build_failed,
        "shellenv": f'eval "$({_TRAILHEAD_BIN} shellenv)"',
        "no_harness": no_harness,
        "core_vault": core_vault.as_dict(),
    }
    overrides = _collect_overrides(cfg)
    if overrides:
        data["overrides"] = [
            {"harness": h, "plugin": p, "kind": k, "name": n, "file_path": fp}
            for h, p, k, n, fp in overrides
        ]
    print(json.dumps(data))
