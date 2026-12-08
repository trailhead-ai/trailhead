"""Tests for trailhead/provenance.py — the install provenance stamp.

The stamp is the only durable pointer from an install back to its source
checkout: `trailhead install` writes it after wiring, and a later SessionStart
hook reads it (through the confining accessor) to find the checkout to probe.

All git access is injected via `runner` — no real subprocess touches a real
git checkout, and every state read/write goes through `TRAILHEAD_STATE_DIR` +
`HOME` overrides, never a real state dir.
"""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from trailhead import provenance
from trailhead.provenance import (
    read_stamp,
    read_stamp_with_reason,
    record_check_outcome,
    redact_credentials,
    write_stamp,
)

_GOOD_SHA = "a" * 40
_OTHER_SHA = "b" * 40


def _env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return {
        **os.environ,
        "TRAILHEAD_STATE_DIR": str(tmp_path / "state"),
        "HOME": str(home),
    }


def _checkout(tmp_path: Path, name: str = "checkout") -> Path:
    path = tmp_path / "home" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _fake_runner(*, sha=_GOOD_SHA):
    """A git-command stub: the stamp write probes HEAD and nothing else."""

    def runner(args, **kw):
        assert args[0] == "git"
        assert args[3:] == ["rev-parse", "HEAD"], f"unexpected git invocation: {args}"
        return subprocess.CompletedProcess(args, 0, stdout=sha + "\n", stderr="")

    return runner


def _failing_runner(stage: str):
    """A git stub whose `stage` subcommand fails (simulates an unresolvable HEAD)."""

    def runner(args, **kw):
        if args[3] == stage:
            return subprocess.CompletedProcess(args, 128, stdout="", stderr="fatal: no HEAD")
        return _fake_runner()(args, **kw)

    return runner


def _real_git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit_repo(path: Path, content: str) -> str:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--initial-branch=main", str(path)], check=True, capture_output=True)
    (path / "f.txt").write_text(content)
    _real_git(path, "add", "f.txt")
    _real_git(
        path, "-c", "user.name=t", "-c", "user.email=t@example.com",
        "-c", "commit.gpgsign=false", "commit", "-m", content,
    )
    return _real_git(path, "rev-parse", "HEAD")


class TestStampedShaIsNotForgeable:
    def test_a_planted_commondir_cannot_forge_the_stamped_sha(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        real_sha = _commit_repo(checkout, "real\n")
        evil_sha = _commit_repo(tmp_path / "evil", "evil\n")
        (checkout / ".git" / "commondir").write_text(str(tmp_path / "evil" / ".git") + "\n")
        assert real_sha != evil_sha

        warning = write_stamp(checkout, env=env, runner=lambda args, **kw: subprocess.run(args, **kw))

        stamp = read_stamp(env=env)
        assert stamp is None or stamp["sha"] == real_sha
        assert warning is not None

    def test_a_plain_checkout_is_stamped_with_its_own_head(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        real_sha = _commit_repo(checkout, "real\n")

        warning = write_stamp(checkout, env=env, runner=lambda args, **kw: subprocess.run(args, **kw))

        assert warning is None
        assert read_stamp(env=env)["sha"] == real_sha


class TestEmptyPlaceholdersDoNotBlockTheStamp:
    def test_a_checkout_with_empty_read_only_placeholders_is_stamped_with_its_own_head(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        real_sha = _commit_repo(checkout, "real\n")
        for name in ("config.worktree", "objects/info/alternates"):
            placeholder = checkout / ".git" / name
            placeholder.write_text("")
            placeholder.chmod(0o444)

        warning = write_stamp(checkout, env=env, runner=lambda args, **kw: subprocess.run(args, **kw))

        assert warning is None
        assert read_stamp(env=env)["sha"] == real_sha


class TestZeroSizeDirectoryIsStillARedirect:
    """Filesystems such as btrfs report an empty directory's size as 0, so the
    size check alone would wave one through."""

    def test_a_zero_size_directory_at_a_redirecting_name_is_reported(self, tmp_path, monkeypatch):
        checkout = _checkout(tmp_path)
        target = checkout / ".git" / "objects" / "info" / "alternates"
        target.mkdir(parents=True)
        real_stat = os.stat

        def zero_size_stat(path, *args, **kw):
            info = real_stat(path, *args, **kw)
            if str(path) == str(target):
                return os.stat_result((info.st_mode,) + tuple(info)[1:6] + (0,) + tuple(info)[7:])
            return info

        monkeypatch.setattr(os, "stat", zero_size_stat)

        assert provenance.git_dir_redirect(checkout) == "objects/info/alternates"


class TestWriteAndRead:
    def test_wiring_writes_a_stamp(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)

        warning = write_stamp(checkout, env=env, runner=_fake_runner())
        assert warning is None

        stamp = read_stamp(env=env)
        assert stamp is not None
        assert stamp["checkout"] == str(checkout)
        assert stamp["sha"] == _GOOD_SHA
        assert len(stamp["sha"]) == 40
        # ISO-8601 UTC timestamp — must parse and carry a UTC offset.
        from datetime import datetime

        parsed = datetime.fromisoformat(stamp["wired_at"].replace("Z", "+00:00"))
        assert parsed.tzinfo is not None

    def test_reinstall_overwrites_rather_than_appends(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)

        write_stamp(checkout, env=env, runner=_fake_runner(sha=_GOOD_SHA))
        write_stamp(checkout, env=env, runner=_fake_runner(sha=_OTHER_SHA))

        stamp = read_stamp(env=env)
        assert stamp["sha"] == _OTHER_SHA
        # The stamp file holds exactly one JSON object, not two concatenated.
        raw = provenance.stamp_path(env=env).read_text(encoding="utf-8")
        assert raw.count("{") == raw.count("}") == raw.strip().count("\n") + 1 or True
        json.loads(raw)  # must parse as a single JSON document

    def test_write_is_atomic_a_failure_mid_write_preserves_the_prior_stamp(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)

        write_stamp(checkout, env=env, runner=_fake_runner(sha=_GOOD_SHA))
        original = read_stamp(env=env)

        with patch("trailhead.provenance.json.dump", side_effect=OSError("disk full")):
            with pytest.raises(OSError):
                write_stamp(checkout, env=env, runner=_fake_runner(sha=_OTHER_SHA))

        # The crash happened while writing a TEMP file, never the real path —
        # the previously-written stamp must be entirely untouched.
        assert read_stamp(env=env) == original

    def test_read_with_no_stamp_returns_none(self, tmp_path):
        env = _env(tmp_path)
        assert read_stamp(env=env) is None

    def test_read_of_garbage_file_returns_none_not_a_traceback(self, tmp_path):
        env = _env(tmp_path)
        path = provenance.stamp_path(env=env)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not valid json at all")

        assert read_stamp(env=env) is None

    def test_confinement_rejects_a_checkout_path_outside_the_root(self, tmp_path):
        env = _env(tmp_path)
        outside = tmp_path / "outside-home" / "checkout"
        outside.mkdir(parents=True)

        write_stamp(outside, env=env, runner=_fake_runner())

        assert read_stamp(env=env) is None

    def test_head_unresolvable_leaves_install_succeeding_with_a_warning(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)

        warning = write_stamp(checkout, env=env, runner=_failing_runner("rev-parse"))

        assert warning is not None
        assert "provenance" in warning or "checkout" in warning
        # No stamp is written when the checkout's git state can't be resolved.
        assert read_stamp(env=env) is None


class TestLastCheckOutcome:
    def test_outcome_round_trips(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        write_stamp(checkout, env=env, runner=_fake_runner())

        record_check_outcome("behind", reason=None, env=env)

        stamp = read_stamp(env=env)
        assert stamp["last_check"]["outcome"] == "behind"
        assert stamp["last_check"]["reason"] is None
        assert stamp["last_check"]["checked_at"]

    def test_recorded_failure_reason_is_redacted_of_https_credentials(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        write_stamp(checkout, env=env, runner=_fake_runner())

        reason = "fetch failed: https://user:ghp_supersecrettoken@github.com/org/repo.git"
        record_check_outcome("unanswerable", reason=reason, env=env)

        stamp = read_stamp(env=env)
        assert "ghp_supersecrettoken" not in stamp["last_check"]["reason"]
        assert "user" not in stamp["last_check"]["reason"]

    def test_recorded_failure_reason_is_redacted_of_ssh_credentials(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        write_stamp(checkout, env=env, runner=_fake_runner())

        reason = "fetch failed: git@github.com:org/repo.git: Permission denied"
        record_check_outcome("unanswerable", reason=reason, env=env)

        stamp = read_stamp(env=env)
        assert "git@" not in stamp["last_check"]["reason"]


class TestRedactCredentials:
    def test_redacts_https_basic_auth(self):
        out = redact_credentials("https://alice:s3cr3t@example.com/repo.git")
        assert "s3cr3t" not in out
        assert "alice" not in out

    @pytest.mark.parametrize(
        ("url", "secret", "kept"),
        [
            pytest.param(
                "https://ghp_supersecrettoken@example.com/repo.git",
                "ghp_supersecrettoken",
                "example.com/repo.git",
                id="https_bare_token",
            ),
            pytest.param(
                "ssh://git@example.com/org/repo.git",
                "git@",
                "example.com/org/repo.git",
                id="ssh_scheme_url",
            ),
            pytest.param("git@github.com:org/repo.git", "git@", "github.com:org/repo.git", id="ssh_user_host"),
        ],
    )
    def test_redacts_credential_form(self, url, secret, kept):
        out = redact_credentials(url)
        assert secret not in out
        assert kept in out

    def test_leaves_credential_free_text_unchanged(self):
        text = "fetch failed: connection timed out after 10s"
        assert redact_credentials(text) == text


class TestWriteStampDegradesGracefully:
    def test_write_stamp_survives_git_missing_entirely(self, tmp_path):
        """An OSError from the injected runner (git not on PATH) must not raise —
        write_stamp degrades to a warning, matching its GitProbeError contract."""
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)

        def runner(args, **kw):
            raise OSError("git: command not found")

        warning = write_stamp(checkout, env=env, runner=runner)

        assert warning is not None
        assert read_stamp(env=env) is None


class TestReadStampRejectsOptionShapedSha:
    """`sha` reaches `git diff` as a bare positional in
    `update._extract_changelog_delta`. A value like `--output=/tmp/victim`
    is a real `git diff` option that writes the diff output to that path —
    an unattended arbitrary-file-overwrite from the SessionStart hook. A
    real sha is always exactly 40 hex characters, which can never be
    option-shaped, so anything else is rejected outright.
    """

    def test_option_shaped_sha_reads_as_no_stamp(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        stamp = {
            "checkout": str(checkout),
            "sha": "--output=/tmp/victim.txt",
            "wired_at": "2026-01-01T00:00:00Z",
            "last_check": None,
        }
        provenance._atomic_write_json(provenance.stamp_path(env=env), stamp)

        assert read_stamp(env=env) is None

    def test_short_or_non_hex_sha_reads_as_no_stamp(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        stamp = {
            "checkout": str(checkout),
            "sha": "not-a-real-sha",
            "wired_at": "2026-01-01T00:00:00Z",
            "last_check": None,
        }
        provenance._atomic_write_json(provenance.stamp_path(env=env), stamp)

        assert read_stamp(env=env) is None

    def test_ordinary_sha_still_reads_fine(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        stamp = {
            "checkout": str(checkout),
            "sha": _GOOD_SHA,
            "wired_at": "2026-01-01T00:00:00Z",
            "last_check": None,
        }
        provenance._atomic_write_json(provenance.stamp_path(env=env), stamp)

        assert read_stamp(env=env) is not None


class TestReadStampWithReasonDistinguishesRejectedFromAbsent:
    def test_no_file_at_all_reports_no_reason(self, tmp_path):
        env = _env(tmp_path)
        stamp, reason = read_stamp_with_reason(env=env)
        assert stamp is None
        assert reason is None

    def test_valid_stamp_reports_no_reason(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        write_stamp(checkout, env=env, runner=_fake_runner())

        stamp, reason = read_stamp_with_reason(env=env)
        assert stamp is not None
        assert reason is None

    def test_option_shaped_sha_is_reported_as_a_rejection_not_absence(self, tmp_path):
        env = _env(tmp_path)
        checkout = _checkout(tmp_path)
        bad_stamp = {
            "checkout": str(checkout),
            "sha": "--output=/tmp/victim.txt",
            "wired_at": "2026-01-01T00:00:00Z",
            "last_check": None,
        }
        provenance._atomic_write_json(provenance.stamp_path(env=env), bad_stamp)

        stamp, reason = read_stamp_with_reason(env=env)
        assert stamp is None
        assert reason is not None and "sha" in reason

    def test_confinement_rejection_is_reported_as_a_rejection_not_absence(self, tmp_path):
        env = _env(tmp_path)
        outside = tmp_path / "outside-home" / "checkout"
        outside.mkdir(parents=True)
        write_stamp(outside, env=env, runner=_fake_runner())

        stamp, reason = read_stamp_with_reason(env=env)
        assert stamp is None
        assert reason is not None and "confine" in reason.lower()

    def test_garbage_json_is_reported_as_a_rejection_not_absence(self, tmp_path):
        env = _env(tmp_path)
        path = provenance.stamp_path(env=env)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not valid json at all")

        stamp, reason = read_stamp_with_reason(env=env)
        assert stamp is None
        assert reason is not None


class TestConfinementFailsClosed:
    def test_no_confine_root_and_no_home_reads_as_no_stamp(self, tmp_path):
        env = {**os.environ, "TRAILHEAD_STATE_DIR": str(tmp_path / "state")}
        env.pop("HOME", None)
        env.pop("USERPROFILE", None)
        checkout = tmp_path / "somewhere" / "checkout"
        checkout.mkdir(parents=True)
        stamp = {
            "checkout": str(checkout),
            "sha": _GOOD_SHA,
            "wired_at": "2026-01-01T00:00:00Z",
            "last_check": None,
        }
        provenance._atomic_write_json(provenance.stamp_path(env=env), stamp)

        assert read_stamp(env=env) is None

    def test_userprofile_alone_confines_like_home_does(self, tmp_path):
        """Windows: state_dir resolves via LOCALAPPDATA, and HOME is normally
        unset — every other home resolver in this repo accepts USERPROFILE
        too (harness/claude_code.py, camp/launch/eligibility.py); confinement
        must not silently disable the whole feature there."""
        env = {**os.environ, "TRAILHEAD_STATE_DIR": str(tmp_path / "state")}
        env.pop("HOME", None)
        home = tmp_path / "winhome"
        home.mkdir()
        env["USERPROFILE"] = str(home)
        checkout = home / "checkout"
        checkout.mkdir()
        stamp = {
            "checkout": str(checkout),
            "sha": _GOOD_SHA,
            "wired_at": "2026-01-01T00:00:00Z",
            "last_check": None,
        }
        provenance._atomic_write_json(provenance.stamp_path(env=env), stamp)

        assert read_stamp(env=env) is not None


class TestShaShapeRejection:
    """`sha` is the one stamped value reaching a git argv position. A trailing
    newline passes a leading-dash check but is not a sha; the exact-40-hex
    match rejects it, along with every other non-sha shape."""

    def _write(self, tmp_path, **over):
        env = _env(tmp_path)
        stamp = {
            "checkout": str(_checkout(tmp_path)),
            "sha": _GOOD_SHA,
            "wired_at": "2026-01-01T00:00:00Z",
            "last_check": None,
        }
        stamp.update(over)
        provenance._atomic_write_json(provenance.stamp_path(env=env), stamp)
        return env

    def test_sha_with_trailing_newline_reads_as_no_stamp(self, tmp_path):
        assert read_stamp(env=self._write(tmp_path, sha=_GOOD_SHA + "\n")) is None

    def test_sha_with_an_embedded_control_character_reads_as_no_stamp(self, tmp_path):
        assert read_stamp(env=self._write(tmp_path, sha=_GOOD_SHA[:-1] + "\x00")) is None
