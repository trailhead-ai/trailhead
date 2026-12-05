"""Tests for capture_scan.py — the credential-pattern scan over committed eval
captures.

The pattern set mirrors the seven named classes in the credential-pattern scrub
list (`tools/craft/plugins/craft/skills/_shared/security.md` — "Credential-pattern
scrub"): key-like tokens, vendor fixed-prefix tokens, bearer shapes, api-key
shapes, high-entropy base64, high-entropy hex, and PEM private-key blocks. These
tests are derived from that list and from the task's test contract, never from
the scanner's own implementation.

Exit-code contract (mirrors `leak_gate.py` and `footprint_guard.py`):
  0 → clean (no credential-class finding in the scanned tree)
  1 → finding(s) — commit blocked (prints `relpath:lineno:class:token` per hit)
  2 → error — fail-closed (a given tree path does not exist)

The known false-positive class: `/` is in the base64 alphabet, so the
high-entropy pattern also matches long slash-separated paths and record URLs.
The scanner must classify that shape distinctly rather than either silently
dropping it or reporting it as a credential — `test_a_record_url_and_a_real_
credential_are_classified_differently` pins that behaviour directly.
"""

from __future__ import annotations

import base64
import os
import random
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
SCANNER = REPO_ROOT / "plugins" / "craft" / "scripts" / "capture_scan.py"
EVALS_ROOT = REPO_ROOT / "plugins" / "craft" / "evals"
# Every tool's evals tree, repo-wide — not just craft's — so a capture batch
# committed under another tool's evals/, or in a nested runs/, is not skipped
# by construction. tools/<name>/plugins/<name>/evals/**/runs matches both the
# flat layout craft uses today and any nested runs/ a future tool adds.
TOOLS_ROOT = REPO_ROOT.parent


def _committed_runs_dirs(tools_root: Path) -> list[Path]:
    """Every `runs/` directory under any tool's `plugins/*/evals/` tree, sorted."""
    return sorted(p for p in tools_root.glob("*/plugins/*/evals/**/runs") if p.is_dir())


def _run(*paths: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCANNER), *[str(p) for p in paths]],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _write(tmp_path: Path, name: str, body: str) -> Path:
    f = tmp_path / name
    f.write_text(body, encoding="utf-8")
    return f


# ---- one test per pattern class: planted secret flags, removal clears ------

CLASSES = {
    "key-like": (
        "key-like",
        "AWS_SECRET_ACCESS_KEY=zQ9pLxR2vT8mN0kW\n",
        "just a normal line of transcript output\n",
    ),
    "vendor-prefix": (
        "vendor-prefix",
        "leaked: ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8" + "\n",
        "leaked nothing, a github personal access thing was rotated\n",
    ),
    "bearer": (
        "bearer",
        "Authorization: Bearer abc123.def456-ghi789\n",
        "Authorization: (redacted, see runbook)\n",
    ),
    "api-key-shape": (
        "api-key-shape",
        'api_key="zx9Kq2mN7vLp4Rt6Ws8Y"\n',
        "api key rotation happens quarterly\n",
    ),
    "high-entropy-base64": (
        "high-entropy-base64",
        "leaked=Tf3kQzP9mVnB7xRcYjLhWaEoIuGdSbNtMkXpZq1s\n",
        "leaked=nothing-here-just-prose\n",
    ),
    "high-entropy-hex": (
        "high-entropy-hex",
        "hash=a3f5c9e1b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a2b4\n",
        "hash=not-a-hex-string\n",
    ),
    "pem-private-key": (
        "pem-private-key",
        "-----BEGIN RSA PRIVATE KEY-----\n",
        "the private key rotation ran on schedule\n",
    ),
}


@pytest.mark.parametrize("cls,planted,clean", CLASSES.values(), ids=list(CLASSES))
def test_class_is_flagged_when_planted_and_clear_when_removed(tmp_path, cls, planted, clean):
    dirty = _write(tmp_path, "dirty.txt", planted)
    result = _run(dirty)
    assert result.returncode == 1, f"expected a finding, got: {result.stdout}{result.stderr}"
    assert f":{cls}:" in result.stdout, (
        f"expected a {cls!r} finding in stdout:\n{result.stdout}"
    )

    clean_file = _write(tmp_path, "clean.txt", clean)
    clean_result = _run(clean_file)
    assert clean_result.returncode == 0, (
        f"removing the secret should leave the file clean: {clean_result.stdout}"
    )
    assert f":{cls}:" not in clean_result.stdout


PAT_HEAD = "11ABCDEFG0A1b2C3d4E5f6"
PAT_TAIL = ("A1b2C3d4E5" * 6)[:59]
BODY_36 = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


VENDOR_TOKENS = {
    "anthropic": "sk-ant-" + "api03-Zq7Kd2Lm9Xv4Bn8R-t3Yw6Pc1Hs5Ja0Fg_Uv",
    "openai": "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0",
    "openai-project": "sk-proj-" + "Zq7Kd2Lm9Xv4Bn8R_t3Yw6Pc1Hs5Ja0Fg-Uv",
    "github-fine-grained": "github_pat_" + PAT_HEAD + "_" + PAT_TAIL,
    "github-server": "gh" + "s_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "github-user": "gh" + "u_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "github-refresh": "gh" + "r_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "npm": "npm_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "slack-app": "xapp-" + "1-A0123BCDE45-1234567890123-abcdef0123456789abcdef",
    "stripe-restricted": "rk_" + "live_a1b2c3d4e5f6",
    "jwt": "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQ",
    "openai-exactly-32": "sk-" + "A1b2C3d4" * 4,
    "jwt-unsigned": "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0.",
}


@pytest.mark.parametrize("token", VENDOR_TOKENS.values(), ids=list(VENDOR_TOKENS))
def test_a_vendor_prefixed_token_is_flagged_as_a_vendor_prefix(tmp_path, token):
    result = _run(_write(tmp_path, "dirty.txt", f"leaked: {token}\n"))
    assert result.returncode == 1, result.stdout + result.stderr
    assert ":vendor-prefix:" in result.stdout


@pytest.mark.parametrize(
    "line",
    [
        "pip install sk-learn for the model",
        "ask-the-team-about-the-long-running-migration-plan",
        "sk-" + "a" * 31,
        "network_live_feed",
        "dark_live_mode",
        "task_live_status",
        "github_pat_scopes_are_checked_per_installation",
        "tests/github_pat_parsing_and_validation_rules.py",
        "tests/test_x.py::test_matrix_refuses_a_missing_section_and_each_malformed_table_with_its_own_code",
    ],
    ids=[
        "sk-learn", "ask-prefix-hyphenated", "sk-one-short-of-long-enough", "live-feed", "live-mode",
        "live-status", "github-pat-prose", "github-pat-path", "long-snake-case-node",
    ],
)
def test_text_that_only_resembles_a_vendor_token_is_clean(tmp_path, line):
    result = _run(_write(tmp_path, "clean.txt", line + "\n"))
    assert result.returncode == 0, result.stdout + result.stderr


NEAR_LENGTH = [
    "github_pat_" + PAT_HEAD + "_" + PAT_TAIL[:-1],
    "ghs_" + BODY_36[:-1],
    "ghu_" + BODY_36[:-1],
    "ghr_" + BODY_36[:-1],
    "npm_" + BODY_36[:-1],
]


@pytest.mark.parametrize(
    "text", NEAR_LENGTH, ids=["github-pat-tail-58", "ghs-35", "ghu-35", "ghr-35", "npm-35"]
)
def test_a_token_one_character_short_of_its_vendor_length_is_not_a_vendor_prefix(tmp_path, text):
    result = _run(_write(tmp_path, "short.txt", text + "\n"))
    assert ":vendor-prefix:" not in result.stdout


# ---- the known false-positive class -----------------------------------------


def test_a_record_url_and_a_real_credential_are_classified_differently(tmp_path):
    text = (
        "See http://127.0.0.1:7313/records/trailhead/task/"
        "both-slice-termination-outcomes-are-measured-not-assumed for details.\n"
        "leaked=Tf3kQzP9mVnB7xRcYjLhWaEoIuGdSbNtMkXpZq1s\n"
    )
    f = _write(tmp_path, "mixed.txt", text)
    result = _run(f)

    lines = result.stdout.splitlines()
    url_lines = [ln for ln in lines if "7313/records/trailhead/task/both" in ln]
    secret_lines = [ln for ln in lines if "Tf3kQzP9mVnB7xRcYjLhWaEoIuGdSbNtMkXpZq1s" in ln]

    assert url_lines, f"expected the record-url shape to be reported:\n{result.stdout}"
    assert secret_lines, f"expected the credential to be reported:\n{result.stdout}"

    url_class = url_lines[0].split(":")[2]
    secret_class = secret_lines[0].split(":")[2]
    assert url_class != secret_class, (
        f"record-url shape and a real credential must classify differently, "
        f"got {url_class!r} for both:\n{result.stdout}"
    )
    assert url_class != "high-entropy-base64", (
        "the record-url shape must not be reported as a raw credential class"
    )
    # Only the real credential should trip the exit code.
    assert result.returncode == 1


def test_a_slash_heavy_path_alone_does_not_trip_the_exit_code(tmp_path):
    f = _write(
        tmp_path,
        "path-only.txt",
        "Read tools/craft/plugins/craft/skills/slice/steps/propose.md for the ritual.\n",
    )
    result = _run(f)
    assert result.returncode == 0, (
        f"a bare slash-heavy path must not be reported as a credential finding: "
        f"{result.stdout}{result.stderr}"
    )


def _generated_slashy_secrets(seed: int, count: int, min_slashes: int, max_slashes: int):
    """Deterministically generate real base64(32 random bytes) secrets whose
    matched token carries a slash count in [min_slashes, max_slashes] — the
    band a naive "2 or more slashes ⇒ path" rule would misclassify as safe,
    since `/` is a base64-alphabet character a genuine secret can carry by
    chance, not just a path separator.
    """
    rng = random.Random(seed)
    found = []
    while len(found) < count:
        token = base64.b64encode(rng.randbytes(32)).decode()
        slashes = token.count("/")
        if min_slashes <= slashes <= max_slashes:
            found.append(token)
    return found


def test_generated_slashy_base64_secrets_are_flagged_as_credentials(tmp_path):
    # Real secrets, not a hand-picked example: base64(os.urandom(32))-shaped
    # tokens whose slash count (2-3) sits in the band a slash-count-only
    # allowlist rule used to treat as "path-shaped" and wave through.
    secrets = _generated_slashy_secrets(seed=42, count=10, min_slashes=2, max_slashes=3)
    body = "".join(f"line_{i}={tok}\n" for i, tok in enumerate(secrets))
    f = _write(tmp_path, "generated-secrets.txt", body)
    result = _run(f)

    assert result.returncode == 1, (
        f"a generated base64 secret with 2-3 slashes must be reported as a "
        f"credential finding (exit 1), not waved through as a known-safe "
        f"path/URL shape: {result.stdout}{result.stderr}"
    )
    for tok in secrets:
        # The scanner's trailing `={0,2}` requires a following word/non-word
        # boundary it cannot find at end-of-line, so the printed match omits
        # any base64 padding — compare against the unpadded token.
        unpadded = tok.rstrip("=")
        matching = [ln for ln in result.stdout.splitlines() if unpadded in ln]
        assert matching, f"expected {tok!r} to be reported at all:\n{result.stdout}"
        assert ":path-or-url-shape:" not in matching[0], (
            f"generated secret {tok!r} was misclassified as the known-safe "
            f"path/URL shape:\n{matching[0]}"
        )


def test_generated_secrets_at_or_above_the_slash_threshold_are_still_flagged(tmp_path):
    # Real secrets whose slash count (4-6) sits at or above the current
    # slash-only threshold — the band a slash-count-only rule waves through
    # as path-shaped even though these tokens have no path-like structure
    # (no segment is a plain word; the run mixes upper/lower/digit throughout).
    secrets = _generated_slashy_secrets(seed=99, count=10, min_slashes=4, max_slashes=6)
    body = "".join(f"line_{i}={tok}\n" for i, tok in enumerate(secrets))
    f = _write(tmp_path, "generated-secrets-heavy.txt", body)
    result = _run(f)

    assert result.returncode == 1, (
        f"a generated base64 secret with 4+ slashes must be reported as a "
        f"credential finding (exit 1), not waved through as a known-safe "
        f"path/URL shape on slash count alone: {result.stdout}{result.stderr}"
    )
    for tok in secrets:
        # As above, the scanner's `\b` word boundary can't match at a
        # leading `/` either, so a token that happens to start with `/`
        # prints without it — strip both ends before comparing.
        unpadded = tok.rstrip("=").lstrip("/")
        matching = [ln for ln in result.stdout.splitlines() if unpadded in ln]
        assert matching, f"expected {tok!r} to be reported at all:\n{result.stdout}"
        assert ":path-or-url-shape:" not in matching[0], (
            f"generated secret {tok!r} was misclassified as the known-safe "
            f"path/URL shape:\n{matching[0]}"
        )


def _chunked(token: str, chunk_size: int, case_fn=None) -> str:
    chunks = [token[i : i + chunk_size] for i in range(0, len(token), chunk_size)]
    if case_fn is not None:
        chunks = [case_fn(c, i) for i, c in enumerate(chunks)]
    return "/".join(chunks)


def _shaped_secret_base32(seed: int) -> str:
    # A real 256-bit secret, base32-encoded and chunked 4 chars per segment —
    # base32's alphabet (A-Z2-7) never mixes upper+lower+digit within a
    # segment, so the old character-class discriminator waved every segment
    # through as "word-shaped" regardless of chunk boundary choice.
    rng = random.Random(seed)
    token = base64.b32encode(rng.randbytes(32)).decode().rstrip("=")
    return _chunked(token, 4)


def _shaped_secret_hex_single_case(seed: int) -> str:
    # A real secret, hex-encoded, chunked, with each chunk forced to a single
    # case (alternating upper/lower across chunks) — an attacker picks the
    # case per chunk deliberately, defeating the old per-segment
    # upper+lower+digit mix check without needing base32 specifically.
    rng = random.Random(seed)
    token = rng.randbytes(32).hex()
    return _chunked(token, 4, case_fn=lambda c, i: c.upper() if i % 2 == 0 else c.lower())


def _shaped_secret_decimal(seed: int) -> str:
    # A real secret represented as decimal digits, chunked — digit-only
    # segments never mix upper+lower+digit either (no letters at all), so
    # this shape was already immune to the old check with no shaping effort.
    rng = random.Random(seed)
    token = "".join(str(rng.randint(0, 9)) for _ in range(52))
    return _chunked(token, 4)


SHAPED_EVASIONS = {
    "base32-chunked": _shaped_secret_base32,
    "hex-single-case-per-chunk": _shaped_secret_hex_single_case,
    "decimal-chunked": _shaped_secret_decimal,
}


@pytest.mark.parametrize("name,make", SHAPED_EVASIONS.items(), ids=list(SHAPED_EVASIONS))
def test_a_shaped_secret_is_not_waved_through_as_a_known_safe_shape(tmp_path, name, make):
    secret = make(seed=1234)
    f = _write(tmp_path, "shaped.txt", f"leaked: {secret}\n")
    result = _run(f)

    matching = [ln for ln in result.stdout.splitlines() if secret in ln]
    assert matching, (
        f"expected the {name} shaped secret to be reported at all:\n{result.stdout}"
    )
    assert ":path-or-url-shape:" not in matching[0], (
        f"a {name} shaped secret was waved through as the known-safe path/url "
        f"shape merely by choosing a single character class per `/`-separated "
        f"chunk:\n{matching[0]}"
    )
    assert result.returncode == 1, (
        f"a {name} shaped secret must trip the exit code as a credential "
        f"finding: {result.stdout}{result.stderr}"
    )


# ---- CLI plumbing ------------------------------------------------------------


def test_a_missing_tree_fails_closed(tmp_path):
    result = _run(tmp_path / "does-not-exist")
    assert result.returncode == 2
    assert "does not exist" in result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses file permission checks")
def test_an_unreadable_file_fails_closed_instead_of_reporting_clean(tmp_path):
    # A file with a real credential finding is caught (exit 1) while readable;
    # once it cannot be read, the scan must refuse (exit 2), never fall through
    # to exit 0 as though the tree were clean.
    secret = _write(tmp_path, "secret.txt", "AWS_SECRET_ACCESS_KEY=zQ9pLxR2vT8mN0kW\n")
    readable = _run(secret)
    assert readable.returncode == 1, f"expected a finding first: {readable.stdout}"

    secret.chmod(0)
    try:
        result = _run(secret)
    finally:
        secret.chmod(stat.S_IRUSR | stat.S_IWUSR)

    assert result.returncode == 2, (
        f"an unreadable file must fail closed (exit 2), not report clean: "
        f"exit={result.returncode} stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "cannot read" in result.stderr
    assert result.stdout == ""


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses file permission checks")
def test_an_unreadable_directory_fails_closed_instead_of_reporting_clean(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    _write(locked, "secret.txt", "AWS_SECRET_ACCESS_KEY=zQ9pLxR2vT8mN0kW\n")

    locked.chmod(0)
    try:
        result = _run(tmp_path)
    finally:
        locked.chmod(stat.S_IRWXU)

    assert result.returncode == 2, (
        f"an unreadable directory must fail closed (exit 2), not report clean: "
        f"exit={result.returncode} stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "cannot read" in result.stderr


def test_nested_directory_traversal_finds_a_planted_secret_at_its_relative_path(tmp_path):
    nested = tmp_path / "a" / "b" / "c"
    nested.mkdir(parents=True)
    _write(nested, "deep.txt", "AWS_SECRET_ACCESS_KEY=zQ9pLxR2vT8mN0kW\n")
    _write(tmp_path, "shallow.txt", "nothing to see here\n")

    result = _run(tmp_path)

    assert result.returncode == 1, f"expected the nested secret to be found: {result.stdout}"
    lines = [ln for ln in result.stdout.splitlines() if ":key-like:" in ln]
    assert lines, f"expected a key-like finding in:\n{result.stdout}"
    assert lines[0].startswith(str(Path("a") / "b" / "c" / "deep.txt") + ":"), (
        f"expected the finding's relpath to reflect the nested location: {lines[0]!r}"
    )


def test_a_clean_multi_line_capture_exits_zero(tmp_path):
    f = _write(
        tmp_path,
        "capture.txt",
        "user: run the eval\nassistant: sure, here is the plan...\n",
    )
    result = _run(f)
    assert result.returncode == 0
    assert result.stdout == ""


# ---- literal stream field names and JSON escapes ---------------------------


@pytest.mark.parametrize(
    "field",
    ["cacheCreationEphemeral5mInputTokens", "cacheCreationEphemeral1hInputTokens"],
)
def test_a_stream_usage_field_name_is_reported_but_not_a_credential(tmp_path, field):
    f = _write(tmp_path, "capture.jsonl", f'{{"usage":{{"{field}":0}}}}\n')
    result = _run(f)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f":stream-field-name:{field}" in result.stdout
    assert "1 known-safe match(es)" in result.stderr


@pytest.mark.parametrize(
    "token",
    [
        "cacheCreationEphemeral5mInputTokensX",
        "XcacheCreationEphemeral5mInputTokens",
        "cacheCreationEphemeral9mInputTokens",
        "cacheCreationEphemeral5mInputTokens/QUJDREVGR0hJSktMTU5PUA",
    ],
)
def test_a_token_that_only_resembles_a_stream_field_name_is_a_credential(tmp_path, token):
    f = _write(tmp_path, "capture.jsonl", f'{{"value":"{token}"}}\n')
    result = _run(f)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f":high-entropy-base64:{token}" in result.stdout


def test_a_json_escape_does_not_count_towards_a_tokens_length(tmp_path):
    # 27 characters of path: the match reaches 32 only by taking in the `u0000`
    # of the escape in front of it.
    f = _write(tmp_path, "capture.jsonl", '{"bytes":"\\u0000/opt/homebrew/Cellar/python@3"}\n')
    result = _run(f)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ""


def test_a_token_that_is_long_enough_without_the_escape_is_still_a_credential(tmp_path):
    token = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldY"
    f = _write(tmp_path, "capture.jsonl", f'{{"bytes":"\\u0000{token}"}}\n')
    result = _run(f)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f":high-entropy-base64:u0000{token}" in result.stdout


def test_the_same_characters_without_a_backslash_are_not_an_escape(tmp_path):
    # No backslash, so `u0000` is part of the token and the match stands.
    f = _write(tmp_path, "capture.jsonl", '{"value":"u0000abcdefghijklmnopqrstuvwxyz0"}\n')
    result = _run(f)
    assert result.returncode == 1, result.stdout + result.stderr


@pytest.mark.parametrize(
    "line",
    [
        'session\\u003d' + "A" * 30,
        '\\u0022' + "A" * 30 + '\\u0022',
        '\\uAb12' + "A" * 28,
    ],
)
def test_an_escape_that_is_not_a_control_character_does_not_shorten_a_token(tmp_path, line):
    f = _write(tmp_path, "capture.jsonl", '{"v":"' + line + '"}\n')
    result = _run(f)
    assert result.returncode == 1, result.stdout + result.stderr
    assert ":high-entropy-base64:" in result.stdout


def test_an_escaped_backslash_before_u_is_not_an_escape(tmp_path):
    f = _write(tmp_path, "capture.jsonl", '{"v":"\\\\u0000' + "A" * 27 + '"}\n')
    result = _run(f)
    assert result.returncode == 1, result.stdout + result.stderr
    assert ":high-entropy-base64:" in result.stdout


def test_an_odd_run_of_backslashes_before_u_is_an_escape(tmp_path):
    f = _write(tmp_path, "capture.jsonl", '{"v":"\\\\\\u0000/opt/homebrew/Cellar/python@3"}\n')
    result = _run(f)
    assert result.returncode == 0, result.stdout + result.stderr


def test_scan_text_applies_the_escape_rule_only_to_a_json_stream():
    import importlib.util

    spec = importlib.util.spec_from_file_location("capture_scan_for_scan_text", SCANNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    text = "C:\\uAb12" + "A" * 28
    assert any(f.cls == "high-entropy-base64" for f in mod.scan_text(text))
    esc = "\\u0000/opt/homebrew/Cellar/python@3"
    assert any(f.cls == "high-entropy-base64" for f in mod.scan_text(esc))
    assert mod.scan_text(esc, json_stream=True) == []


# ---- CI enforcement: the committed capture batch is scanned ----------------


def test_committed_runs_dirs_finds_every_tools_eval_runs_dir(tmp_path):
    for rel in (
        "lore/plugins/lore/evals/case-a/runs",
        "craft/plugins/craft/evals/case-b/nested/runs",
        "craft/plugins/craft/scripts/runs",
    ):
        (tmp_path / rel).mkdir(parents=True)
    found = _committed_runs_dirs(tmp_path)
    assert found == [
        tmp_path / "craft/plugins/craft/evals/case-b/nested/runs",
        tmp_path / "lore/plugins/lore/evals/case-a/runs",
    ]


def test_committed_runs_dirs_is_empty_for_a_tree_with_no_captures(tmp_path):
    (tmp_path / "craft/plugins/craft/evals/case-a/fixtures").mkdir(parents=True)
    assert _committed_runs_dirs(tmp_path) == []


def test_the_committed_eval_captures_pass_the_scan():
    # Repo-wide, so a capture batch committed under any tool's evals/, or in a
    # nested runs/, cannot land unscanned. Runner cases commit no captures, so an
    # empty result is the normal state; the scan runs on whatever is committed.
    runs_dirs = _committed_runs_dirs(TOOLS_ROOT)
    if not runs_dirs:
        return
    result = _run(*runs_dirs)
    assert result.returncode == 0, (
        f"a committed capture tripped the credential scan — this is a real "
        f"finding on already-committed evidence, report it, do not edit the "
        f"capture:\n{result.stdout}{result.stderr}"
    )
