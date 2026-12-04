"""Shared pytest fixtures/helpers for trailhead's CLI test suite."""
from __future__ import annotations

from pathlib import Path

import pytest

from trailhead import doctor, provenance

from ._git_support import hermetic_git_env  # noqa: F401


@pytest.fixture(autouse=True)
def _redirect_claude_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point this suite's ambient environment at a throwaway Claude dir.

    Scope is `trailhead/tests/` only — this conftest does not reach the tool
    suites under `tools/`, which pin their own locations per test.

    Code under test falls back to `os.environ` whenever `env` is None, and any
    env dict built from `os.environ` inherits a developer's real
    `CLAUDE_CONFIG_DIR`/`HOME`. Pinning `TRAILHEAD_CLAUDE_DIR` — the override
    that wins over both — keeps everything resolving through `_claude_dir` out of
    the live `~/.claude` (Axiom 6). Tests that need their own location still pass
    an explicit `env`, which takes precedence over this.

    It protects `_claude_dir` and nothing else. `claude_config_file` ignores this
    seam deliberately, and an explicit `env` that omits `HOME` bypasses it too;
    `_forbid_real_home` below is what covers those.
    """
    monkeypatch.setenv("TRAILHEAD_CLAUDE_DIR", str(tmp_path / "ambient-claude"))


@pytest.fixture()
def composed_root(tmp_path: Path) -> Path:
    """A fresh, already-created `<tmp_path>/composed` dir — the harness compose dest."""
    root = tmp_path / "composed"
    root.mkdir(parents=True)
    return root


def capturing_runner():
    """Return `(runner, calls_seen)`: a stub runner recording every argv it's called with.

    `calls_seen` accumulates a copy of each `args` list passed to `runner`, so a
    test can inspect what invocation(s) a harness method made without shelling
    out to a real CLI.
    """
    calls_seen: list[list[str]] = []

    def runner(args, **kwargs):
        calls_seen.append(list(args))

    return runner, calls_seen


@pytest.fixture()
def claude_dir(tmp_path: Path) -> Path:
    """The Claude config dir this suite's ambient environment resolves to.

    Registration and per-tool install markers are per config dir, so a test that
    lets the harness resolve its own env finds them here — the same location
    `_redirect_claude_dir` pins `TRAILHEAD_CLAUDE_DIR` to.
    """
    d = tmp_path / "ambient-claude"
    d.mkdir(parents=True, exist_ok=True)
    return d


@pytest.fixture(autouse=True)
def _forbid_real_home(request, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any fall-through to the developer's real home a loud failure.

    `Path.home()` is the last resort of every resolver here, and the one this
    suite's other guards cannot cover: `claude_config_file` ignores the
    `TRAILHEAD_CLAUDE_DIR` seam by design, so an `env` of `None` — or one with no
    `HOME` — lands on the operator's real `~/.claude.json`, which carries OAuth
    secrets. Poisoning `Path.home` turns "the test forgot to inject `HOME`" into
    an immediate error instead of a silent write to live state (Axiom 6).

    A test that genuinely means the real home (asserting the fall-back path, or
    exercising home-path redaction) declares `@pytest.mark.real_home`.
    """
    if "real_home" in request.keywords:
        return
    real_home = Path.home()

    def _refuse() -> Path:
        raise AssertionError(
            "Path.home() reached in a test: something resolved a path from the "
            f"developer's real home ({real_home}) instead of an injected HOME. "
            "Pass env={'HOME': str(tmp_path)} (or CLAUDE_CONFIG_DIR under tmp_path) "
            "so the write lands in the sandbox. If the real home is genuinely the "
            "subject, mark the test @pytest.mark.real_home."
        )

    monkeypatch.setattr(Path, "home", staticmethod(_refuse))


@pytest.fixture(autouse=True)
def _no_real_lore(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make doctor's default lore probe behave like a host with no `lore`.

    `doctor._default_lore_runner` spawns the real `lore status --json`, which on a
    developer host can probe live vault remotes. Any test reaching it through
    `run_doctor` / `run_update_apply` without injecting a `lore_runner` gets
    `FileNotFoundError` instead — the failure an absent `lore` produces. A test that
    means to exercise lore passes its own `lore_runner`, which bypasses this.
    """

    def refuse(argv, timeout):
        raise FileNotFoundError("lore")

    monkeypatch.setattr(doctor, "_default_lore_runner", refuse)


@pytest.fixture(autouse=True)
def _no_host_credential_config(request, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the pinned git runner from reading the host's system and global config.

    `provenance.run_pinned_git` reads the `credential.*` entries of those files for
    `fetch` unless handed a `credential_reader`, so any test that drives it with a
    fake runner (the update check, the update apply, the session-start hook) would
    otherwise forward whatever the developer's machine configures. A test that
    means the real read passes `read_credential_config` as the reader itself, or
    is a `seam_real` test.
    """
    if "seam_real" in request.keywords:
        return
    monkeypatch.setattr(provenance, "read_credential_config", lambda checkout, env, *, timeout: [])


@pytest.fixture()
def trusted_checkout(tmp_path: Path) -> Path:
    """A copy of the code the pinned gateway shims run that install accepts to pin them to."""
    from ._trusted_checkout import make_trusted_checkout

    return make_trusted_checkout(tmp_path / "trusted-checkout")
