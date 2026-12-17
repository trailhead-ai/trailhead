"""Host declaration loader for camp.

Loads the remote-host declaration source from
trailhead.paths.config_dir("camp")/hosts.toml — the bare camp config
directory, the same call cli/common.py's `_groups_dir()` makes before
appending "groups". A hosts file is that directory's first sibling to the
group-config tree.

Schema:
  self_name = "<name>"       # optional; this host's own declared name
  connect_timeout = <seconds>  # optional; overrides the transport's ConnectTimeout
  env_hosts = ["<name>", ...]  # optional; hosts `camp env ls` reads, each a
                               # declared [hosts.<name>] or self_name
  session_backend = "tmux" | "cmux"  # optional; this host's session backend,
                                     # tmux when absent
  cmux_bin = "<path>"          # optional; the cmux command line camp drives
                               # on this host (see default_cmux_bin)
  [hosts.<name>]
  ssh = "<ssh destination>"   # optional; defaults to the table key <name>
  camp_bin = "<path or bare command>"  # optional; defaults to "camp"

``self_name`` is reserved as a top-level scalar precisely so it cannot
collide with a per-table remote-host entry under ``[hosts.<name>]`` — the
per-table loader's strict-key allowlist is scoped to keys *inside* a host
table, not to the document's top level. The local machine is never declared
under ``[hosts.<name>]`` — camp still names no remote host of its own there;
``self_name`` is how a host learns its own name.

``connect_timeout`` is a second reserved top-level scalar, for the same
reason: it bounds the SSH handshake every declared host shares, not any one
host's own table. Nothing validates the document's top level beyond the
keys this module itself recognizes, so an older camp that predates this key
tolerates a file that carries it, exactly as it already tolerates
``self_name``.

``env_hosts`` is a third reserved top-level setting, read only by
`env_host_names`: `load_hosts` never looks at it, so a mistake in it cannot
break any other verb, and an older camp tolerates a file that carries it.

``session_backend`` and ``cmux_bin`` are read only by `session_backend`: they
describe THIS host, like ``self_name``, because each host's own camp creates
that host's sessions in its own multiplexer.
"""
from __future__ import annotations

import math
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: camp_bin's documented default when a host table omits it — the bare
#: command name. On the operator's own remote host this is not on the
#: non-interactive PATH, which is the deliberate "camp not resolvable on the
#: host" state rather than a bug in this loader.
_DEFAULT_CAMP_BIN = "camp"

# Keys recognized inside [hosts.<name>]. Anything else is a misconfiguration
# and is rejected at load, mirroring the [launch] block's strict allowlist
# precedent at group/config.py:666-670 — a typo fails loudly rather than
# being silently ignored.
_HOST_KEYS = frozenset({"ssh", "camp_bin"})

# `\Z` (not `$`) anchors the END OF STRING: `$` also matches just before a
# trailing newline, which would let a name like "valid\n" slip through and
# defeat the control-character guarantee — see camp.group.resolve's
# _VALID_GROUP_RE, the same precedent.
#
# The leading character is restricted to `[a-z0-9]` (no hyphen) because a
# later slice interpolates this value into an ssh command line: a
# leading-hyphen name (e.g. "-oProxyCommand=...") would be argv injection
# against that command, not just a cosmetic identifier issue.
_VALID_HOST_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\Z")


class HostConfigError(Exception):
    """Raised when hosts.toml exists but is malformed.

    The message always includes the file path and the failing reason.
    """


@dataclass(frozen=True)
class Host:
    """One resolved remote-host declaration."""

    ssh: str
    camp_bin: str


def load_hosts() -> dict[str, Host]:
    """Load and validate hosts.toml, returning the declared hosts by name.

    Reads trailhead.paths.config_dir("camp") / "hosts.toml" — CAMP_CONFIG_DIR
    replaces the whole app dir rather than nesting under it, matching
    trailhead/paths.py's per-app override semantics.

    An absent file (or an absent config directory) returns no hosts rather
    than raising — distinct from an empty file, which also returns no hosts.

    Returns:
        A dict of host name -> Host, in declaration order.

    Raises:
        HostConfigError: If the file exists but fails to parse, declares an
            unknown key inside a host table, or gives a non-string `ssh` or
            `camp_bin`. The message always names the file and the failing
            field.
    """
    import trailhead.paths as _paths

    path = _paths.config_dir("camp") / "hosts.toml"

    if not path.is_file():
        return {}

    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise HostConfigError(f"{path}: TOML parse error — {e}") from e

    hosts_raw = raw.get("hosts")
    if hosts_raw is None:
        return {}
    if not isinstance(hosts_raw, dict):
        raise HostConfigError(f"{path}: [hosts] must be a table of host tables")

    hosts: dict[str, Host] = {}
    for name, table in hosts_raw.items():
        hosts[name] = _parse_host(table, path=path, name=name)
    return hosts


def _parse_host(raw: Any, *, path: Path, name: str) -> Host:
    if not isinstance(raw, dict):
        raise HostConfigError(f"{path}: [hosts.{name}] must be a table")

    unknown = sorted(set(raw) - _HOST_KEYS)
    if unknown:
        raise HostConfigError(
            f"{path}: [hosts.{name}] has unknown key(s) {', '.join(unknown)} — "
            f"supported keys: {sorted(_HOST_KEYS)}"
        )

    ssh = raw.get("ssh", name)
    if not isinstance(ssh, str):
        raise HostConfigError(
            f"{path}: hosts.{name}.ssh must be a string, got {type(ssh).__name__!r}"
        )
    if ssh.startswith("-"):
        # transport.py places this value directly into the local `ssh`
        # argv, immediately after the fixed -o options — an ssh value
        # beginning with "-" lands in OPTION position rather than as the
        # destination, so e.g. ssh = "-oProxyCommand=<cmd>" is option
        # injection. Refused at load, before it ever reaches the transport.
        raise HostConfigError(
            f"{path}: hosts.{name}.ssh must not begin with '-' — {ssh!r} "
            "would be read as an ssh option, not a destination"
        )

    camp_bin = raw.get("camp_bin", _DEFAULT_CAMP_BIN)
    if not isinstance(camp_bin, str):
        raise HostConfigError(
            f"{path}: hosts.{name}.camp_bin must be a string, got "
            f"{type(camp_bin).__name__!r}"
        )

    return Host(ssh=ssh, camp_bin=camp_bin)


def _read_top_level(env: dict[str, str] | None) -> tuple[Path, dict[str, Any]] | None:
    """hosts.toml's path and parsed document, or None when there is no file.

    Shared by the readers of the reserved top-level settings (``self_name``,
    ``connect_timeout``, ``env_hosts``), so a file that cannot be read or
    parsed fails each of them with the same `HostConfigError`.
    """
    import trailhead.paths as _paths

    path = _paths.config_dir("camp", env=env) / "hosts.toml"

    if not path.is_file():
        return None

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise HostConfigError(f"{path}: cannot read file — {e}") from e

    try:
        return path, tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise HostConfigError(f"{path}: TOML parse error — {e}") from e
    except RecursionError as e:
        # tomllib is pure Python and parses nested inline tables (and nested
        # arrays) recursively, so a hosts.toml with a few thousand levels of
        # nesting exhausts the interpreter's recursion limit instead of
        # raising TOMLDecodeError. Scoped to this one call so it cannot also
        # swallow a HostConfigError a caller raises.
        raise HostConfigError(f"{path}: TOML parse error — {e}") from e


def self_host_name(env: dict[str, str] | None = None) -> str | None:
    """Return this host's own declared name, or None if never declared.

    Reads the reserved top-level scalar ``self_name`` from
    ``config_dir("camp")/hosts.toml``. No file, or a file with no
    ``self_name`` key, returns None — a host that never declares a name is a
    supported configuration. A key that is present but malformed raises
    `HostConfigError`.

    A declared name is not verified for uniqueness across the operator's
    hosts — this is a local, peer-independent read with no network and no
    peer to compare against. Two hosts both declaring the same name make
    every ownership comparison return "mine" on both, silently. That limit
    is inherent to this read path, not a defect in it; detecting an actual
    collision belongs to the first code that has both names in hand.

    Args:
        env: Override os.environ for path resolution (for hermetic tests).
             Defaults to os.environ.

    Raises:
        HostConfigError: If hosts.toml cannot be read, is malformed TOML, or
            is nested deeply enough to exhaust the parser's recursion limit
            (tomllib parses nested inline tables and arrays recursively), or
            `self_name` is present but not a non-empty string in camp's
            strict identifier charset (``^[a-z0-9][a-z0-9-]*$``).
    """
    document = _read_top_level(env)
    if document is None:
        return None
    path, raw = document

    if "self_name" not in raw:
        return None

    name = raw["self_name"]

    if not isinstance(name, str):
        raise HostConfigError(
            f"{path}: field 'self_name' must be a string, got {type(name).__name__}"
        )
    if not name:
        raise HostConfigError(f"{path}: field 'self_name' must not be empty")
    if not _VALID_HOST_NAME_RE.match(name):
        raise HostConfigError(
            f"{path}: field 'self_name' {name!r} must start with a lowercase "
            "letter or digit and contain only lowercase letters, digits, "
            "and hyphens (^[a-z0-9][a-z0-9-]*$)"
        )

    return name


def connect_timeout_seconds(env: dict[str, str] | None = None) -> float:
    """Return the operator-declared SSH connect timeout, bounding the
    handshake every declared host shares.

    Reads the reserved top-level scalar ``connect_timeout`` from
    ``config_dir("camp")/hosts.toml`` — a plain top-level scalar, the same
    shape as ``self_name`` and read the same way: no file, or a file with no
    ``connect_timeout`` key, returns
    :data:`camp.host.transport.DEFAULT_CONNECT_TIMEOUT_SECONDS` — the
    transport's own documented default — rather than raising.

    Args:
        env: Override os.environ for path resolution (for hermetic tests).
             Defaults to os.environ.

    Raises:
        HostConfigError: If hosts.toml cannot be read, is malformed TOML, or
            is nested deeply enough to exhaust the parser's recursion limit,
            or ``connect_timeout`` is present but not a positive, finite
            number — text, zero, negative, NaN, and +/-infinity all refuse
            rather than silently falling back to the default.
    """
    from .transport import DEFAULT_CONNECT_TIMEOUT_SECONDS

    document = _read_top_level(env)
    if document is None:
        return DEFAULT_CONNECT_TIMEOUT_SECONDS
    path, raw = document

    if "connect_timeout" not in raw:
        return DEFAULT_CONNECT_TIMEOUT_SECONDS

    value = raw["connect_timeout"]

    # bool is a subclass of int in Python, so it is excluded explicitly —
    # `connect_timeout = true` must refuse as "not a number", not silently
    # coerce to 1.0.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise HostConfigError(
            f"{path}: field 'connect_timeout' must be a positive number, "
            f"got {value!r}"
        )
    # `math.isfinite` rules out both NaN and +/-inf. NaN compares false
    # against every ordering operator, including `<= 0`, so a bare
    # positivity check alone lets it through untouched; `inf` is positive,
    # so it passes a positivity check too but is not a bound ssh can be
    # handed.
    if not math.isfinite(value) or value <= 0:
        raise HostConfigError(
            f"{path}: field 'connect_timeout' must be a positive number, "
            f"got {value!r}"
        )

    return float(value)


def env_host_names(env: dict[str, str] | None = None) -> list[str]:
    """Return the host names ``camp env`` reads, in the setting's own order.

    Reads the reserved top-level list ``env_hosts`` from
    ``config_dir("camp")/hosts.toml``. No file, or a file with no
    ``env_hosts`` key, returns ``[]``. Each entry must be a string in camp's
    host-name charset, must name a declared ``[hosts.<name>]`` table or equal
    ``self_name``, and may appear only once.

    Args:
        env: Override os.environ for path resolution (for hermetic tests).
             Defaults to os.environ.

    Raises:
        HostConfigError: If hosts.toml cannot be read, is malformed TOML, or
            ``env_hosts`` is present but not a list of unique, valid, declared
            names. The message names the file and the offending entry.
    """
    document = _read_top_level(env)
    if document is None:
        return []
    path, raw = document

    if "env_hosts" not in raw:
        return []

    entries = raw["env_hosts"]
    if not isinstance(entries, list):
        raise HostConfigError(
            f"{path}: field 'env_hosts' must be a list of host names, got "
            f"{type(entries).__name__}"
        )

    hosts_raw = raw.get("hosts")
    declared = set(hosts_raw) if isinstance(hosts_raw, dict) else set()
    self_name = raw.get("self_name")
    if isinstance(self_name, str):
        declared.add(self_name)

    names: list[str] = []
    for entry in entries:
        if not isinstance(entry, str):
            raise HostConfigError(
                f"{path}: field 'env_hosts' entry {entry!r} must be a string, "
                f"got {type(entry).__name__}"
            )
        if not _VALID_HOST_NAME_RE.match(entry):
            raise HostConfigError(
                f"{path}: field 'env_hosts' entry {entry!r} must start with a "
                "lowercase letter or digit and contain only lowercase letters, "
                "digits, and hyphens (^[a-z0-9][a-z0-9-]*$)"
            )
        if entry in names:
            raise HostConfigError(
                f"{path}: field 'env_hosts' lists {entry!r} more than once"
            )
        if entry not in declared:
            raise HostConfigError(
                f"{path}: field 'env_hosts' entry {entry!r} is neither a "
                "declared [hosts.<name>] table nor this machine's self_name"
            )
        names.append(entry)
    return names


#: The session backends a host can name. tmux is the default: a host that
#: names none keeps every session in tmux.
SESSION_BACKENDS = ("tmux", "cmux")
DEFAULT_SESSION_BACKEND = "tmux"

#: The cmux command line on a Mac: the one inside the cmux NIGHTLY app. The
#: `cmux` on PATH belongs to the stable app, whose remote support cannot reach
#: the other hosts, so camp never defaults to it.
_MAC_CMUX_BIN = "/Applications/cmux NIGHTLY.app/Contents/Resources/bin/cmux"

#: The cmux command line on Linux, relative to the home directory: where
#: cmux installs its terminal-only build.
_LINUX_CMUX_BIN = (".local", "bin", "cmux-tui")


@dataclass(frozen=True)
class SessionBackendSetting:
    """This host's session backend and, for cmux, the binary to drive."""

    kind: str
    cmux_bin: str


def _home(env: dict[str, str] | None) -> str:
    return (env if env is not None else os.environ).get("HOME") or os.path.expanduser("~")


def default_cmux_bin(env: dict[str, str] | None = None, *, platform: str | None = None) -> str:
    """The cmux binary camp drives when hosts.toml names none: the NIGHTLY
    app's on a Mac, `~/.local/bin/cmux-tui` elsewhere."""
    platform = platform if platform is not None else sys.platform
    if platform == "darwin":
        return _MAC_CMUX_BIN
    return os.path.join(_home(env), *_LINUX_CMUX_BIN)


def session_backend(
    env: dict[str, str] | None = None, *, platform: str | None = None
) -> SessionBackendSetting:
    """This host's session backend, read from the top-level
    ``session_backend`` and ``cmux_bin`` settings of hosts.toml.

    No file, or no ``session_backend`` key, is tmux. ``cmux_bin`` falls back to
    :func:`default_cmux_bin`; a leading ``~`` is expanded against *env*'s HOME.

    Raises:
        HostConfigError: If hosts.toml cannot be read or parsed, if
            ``session_backend`` is not one of :data:`SESSION_BACKENDS`, or if
            the backend is cmux and ``cmux_bin`` is not a non-empty string that
            does not begin with ``-`` (it is the first word of every cmux
            command camp runs).
    """
    fallback_bin = default_cmux_bin(env, platform=platform)
    document = _read_top_level(env)
    if document is None:
        return SessionBackendSetting(DEFAULT_SESSION_BACKEND, fallback_bin)
    path, raw = document

    kind = raw.get("session_backend", DEFAULT_SESSION_BACKEND)
    if kind not in SESSION_BACKENDS:
        raise HostConfigError(
            f"{path}: field 'session_backend' must be one of "
            f"{', '.join(SESSION_BACKENDS)}, got {kind!r}"
        )

    if kind != "cmux":
        return SessionBackendSetting(kind, fallback_bin)

    cmux_bin = raw.get("cmux_bin", fallback_bin)
    if not isinstance(cmux_bin, str) or not cmux_bin or cmux_bin.startswith("-"):
        raise HostConfigError(
            f"{path}: field 'cmux_bin' must be a path to the cmux command line, got {cmux_bin!r}"
        )
    if cmux_bin.startswith("~"):
        cmux_bin = _home(env) + cmux_bin[1:]
    return SessionBackendSetting(kind, cmux_bin)
