"""The ledger gate's two exit levels: an integrity violation exits 1 and an input it cannot check exits 2, each
with the reason code the slice prepare step passes on to the operator.
"""

from __future__ import annotations

import subprocess
import sys

from test_ledger_gate import (
    CLEAN_MULTI_ENTRY,
    COVERAGE_CLAIMED_TWICE,
    DUPLICATE_TASK_ID,
    INVISIBLE_TASK_ID,
    ORPHANED_ENTRY,
    TORN_INTERLEAVED_NO_MARKER,
    UNTERMINATED_FENCE,
    WIDENED_CONTRADICTS_PARENT,
    GATE as LEDGER_GATE,
    _run as _run_gate,
    _write_parent_coverage,
)


def test_each_integrity_violation_the_ledger_gate_names_exits_1(tmp_path):
    cases = [
        (DUPLICATE_TASK_ID, None, "duplicate-ledger-task-id"),
        (COVERAGE_CLAIMED_TWICE, None, "coverage-claimed-twice"),
        (INVISIBLE_TASK_ID, None, "invisible-ledger-task-id"),
        (TORN_INTERLEAVED_NO_MARKER, None, "unclaimed-ledger-line"),
    ]
    for body, extra, code in cases:
        r = _run_gate(body, extra)
        assert r.returncode == 1, f"{code}: {r.stderr}"
        assert code in r.stderr, r.stderr

    orphaned_parents = _write_parent_coverage(tmp_path, {"someone-else": {"covers": "AC1"}})
    r = _run_gate(ORPHANED_ENTRY, ["--parent-coverage", orphaned_parents])
    assert r.returncode == 1
    assert "orphaned-ledger-entry" in r.stderr

    widened_parents = _write_parent_coverage(tmp_path, {"alpha": {"covers": "AC2"}})
    r = _run_gate(WIDENED_CONTRADICTS_PARENT, ["--parent-coverage", widened_parents])
    assert r.returncode == 1
    assert "coverage-contradicts-parent" in r.stderr


def test_each_input_the_ledger_gate_cannot_check_exits_2(tmp_path):
    r = _run_gate("")
    assert r.returncode == 2 and "empty-stdin" in r.stderr

    r = subprocess.run([sys.executable, str(LEDGER_GATE)], input=b"\xff\xfe", capture_output=True)
    assert r.returncode == 2 and b"non-utf8-stdin" in r.stderr

    huge = CLEAN_MULTI_ENTRY + ("x" * (256 * 1024 + 1))
    r = _run_gate(huge)
    assert r.returncode == 2 and "stdin-too-large" in r.stderr

    dup_heading = CLEAN_MULTI_ENTRY + "\n## Slices\n\nmore\n"
    r = _run_gate(dup_heading)
    assert r.returncode == 2 and "duplicate-slices-heading" in r.stderr

    r = _run_gate(UNTERMINATED_FENCE)
    assert r.returncode == 2 and "unterminated-masked-region" in r.stderr

    malformed_token_body = (
        "## Acceptance Criteria\n\n- **AC1.** A fixture criterion.\n\n"
        "## Slices\n\n- **First slice** — a fixture value claim. "
        "(`task/alpha`, closed 2026-01-01, covers AC1, AC1)\n"
    )
    r = _run_gate(malformed_token_body)
    assert r.returncode == 2 and "malformed-coverage-token" in r.stderr

    r = _run_gate(CLEAN_MULTI_ENTRY, ["--parent-coverage", "/no/such/file.json"])
    assert r.returncode == 2 and "malformed-parent-coverage" in r.stderr
