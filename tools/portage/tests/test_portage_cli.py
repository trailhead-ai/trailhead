"""CLI dispatch contract tests for the `portage` merge and summarize commands.

Each subcommand parses its args and invokes the matching ``trailhead.vcs``
provider method; the router owns the JSON output shape and exit codes (0 / 1 / 2).

A fake provider is injected (monkeypatching ``get_provider`` in the command
module) so no network / gh / git is touched. The tests drive the real
``dispatch.main(argv)`` entry point so argparse routing and the handler's
exit code are proven together.
"""

from __future__ import annotations

import json
from pathlib import Path

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)

from portage.cli import dispatch
from portage.cli import pr as pr_cli


class _FakePR:
    def __init__(self):
        self.calls = []
        self.merge_result = {"merged": ["a:1"], "failed": {}, "skipped": {}}
        self.summary_result = {
            "number": 1,
            "title": '<untrusted-content source="pr-metadata">t</untrusted-content>',
            "body": '<untrusted-content source="pr-metadata">b</untrusted-content>',
            "state": "OPEN",
            "mergeable": "MERGEABLE",
            "statusCheckRollup": [],
            "diff": '<untrusted-content source="pr-diff">d</untrusted-content>',
            "comments": [],
        }

    def merge(self, pr_pairs, manifest_path, *, toml_path=None, operator_directed=False):
        self.calls.append(("merge", list(pr_pairs), manifest_path, toml_path))
        return self.merge_result

    def summary_inputs(self, repo_path, pr_number):
        self.calls.append(("summary_inputs", repo_path, pr_number))
        return self.summary_result


class _FakeProvider:
    def __init__(self):
        self.pr = _FakePR()


def _install(monkeypatch, provider):
    """Point the command module's get_provider at the injected fake."""
    monkeypatch.setattr(pr_cli, "get_provider", lambda *a, **k: provider)


def _make_manifest(tmp_path: Path) -> Path:
    p = tmp_path / "manifest.json"
    p.write_text(json.dumps({"schema_version": 1, "members": []}))
    return p


# ---------------------------------------------------------------------------
# summarize
# ---------------------------------------------------------------------------


class TestSummarize:
    def test_delegates_to_pr_summary_inputs_and_prints_wrapped_json(
        self, tmp_path, monkeypatch, capsys
    ):
        provider = _FakeProvider()
        _install(monkeypatch, provider)

        rc = dispatch.main(["summarize", str(tmp_path), "42"])
        assert rc == 0
        assert provider.pr.calls[0] == ("summary_inputs", str(tmp_path), "42")
        out = json.loads(capsys.readouterr().out)
        assert out["title"].startswith("<untrusted-content")
        assert out["diff"].startswith("<untrusted-content")

    def test_not_a_directory_exits_1(self, tmp_path, monkeypatch, capsys):
        provider = _FakeProvider()
        _install(monkeypatch, provider)
        rc = dispatch.main(["summarize", str(tmp_path / "nope"), "42"])
        assert rc == 1
        assert "not a directory" in capsys.readouterr().out
# ---------------------------------------------------------------------------
# merge — preserve merge_order gate + BLOCKED message
# ---------------------------------------------------------------------------


class TestMerge:
    def test_delegates_to_pr_merge_and_prints_json(self, tmp_path, monkeypatch, capsys):
        provider = _FakeProvider()
        _install(monkeypatch, provider)
        manifest = _make_manifest(tmp_path)

        rc = dispatch.main(["merge", "--manifest", str(manifest), f"{tmp_path}:1:api"])
        assert rc == 0
        merge_calls = [c for c in provider.pr.calls if c[0] == "merge"]
        assert merge_calls, "merge must delegate to provider.pr.merge"
        out = json.loads(capsys.readouterr().out)
        assert out["merged"] == ["a:1"]

    def test_merge_order_gate_message_preserved(self, tmp_path, monkeypatch, capsys):
        from trailhead.vcs.github import MergeOrderRequiredError

        provider = _FakeProvider()

        def raising_merge(pr_pairs, manifest_path, *, toml_path=None, operator_directed=False):
            raise MergeOrderRequiredError(
                "refusing to merge 2 PRs with no merge_order declared — "
                "add merge_order = [...] to the [release] block of your group TOML"
            )

        provider.pr.merge = raising_merge
        _install(monkeypatch, provider)
        manifest = _make_manifest(tmp_path)

        rc = dispatch.main(
            ["merge", "--manifest", str(manifest), f"{tmp_path}:1:api", f"{tmp_path}:2:web"]
        )
        assert rc == 2
        assert "merge_order" in capsys.readouterr().err

    def test_bad_pair_format_exits_2(self, tmp_path, monkeypatch, capsys):
        provider = _FakeProvider()
        _install(monkeypatch, provider)
        manifest = _make_manifest(tmp_path)
        rc = dispatch.main(["merge", "--manifest", str(manifest), "no-colon-here"])
        assert rc == 2
        assert not [c for c in provider.pr.calls if c[0] == "merge"]

    def test_two_field_pair_is_loud_refusal_not_basename_backfill(
        self, tmp_path, monkeypatch, capsys
    ):
        provider = _FakeProvider()
        _install(monkeypatch, provider)
        manifest = _make_manifest(tmp_path)

        rc = dispatch.main(["merge", "--manifest", str(manifest), f"{tmp_path}:1"])
        assert rc == 2
        assert not [c for c in provider.pr.calls if c[0] == "merge"]
        assert "member_name" in capsys.readouterr().err

