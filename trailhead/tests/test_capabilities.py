"""Tests for trailhead/capabilities.py — plugin-inventory loader.

The capability-GROUP model is gone; install selects subagents/skills by NAME.
A manifest declares only the always-on set (``base`` + optional ``hooks_json``);
the selectable inventory is discovered by convention:

  - subagents  = agents/*.md            (name = stem)
  - skills      = skills/<dir>/SKILL.md  (name = dir), MINUS base entries

Pinned rules:
  - skills/<x> dirs without a SKILL.md (e.g. skills/_shared) are NOT selectable.
  - a base-listed dir is always-on and never appears in the selectable set.
  - confinement (D-F) on base + hooks_json is checked BEFORE any stat call.
  - validate=true asserts base dirs exist (dir) and hooks_json exists (file).
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from trailhead.capabilities import (
    ConfineError,
    Manifest,
    ManifestError,
    load_manifest,
    ruleset_bearing_manifests,
)

_REPO_ROOT = Path(__file__).parent.parent.parent
_LORE_MANIFEST = _REPO_ROOT / "tools" / "lore" / "capabilities.toml"
_CRAFT_MANIFEST = _REPO_ROOT / "tools" / "craft" / "capabilities.toml"
_CRAFT_PLUGIN = _REPO_ROOT / "tools" / "craft" / "plugins" / "craft"
_CAMP_MANIFEST = _REPO_ROOT / "tools" / "camp" / "capabilities.toml"
_PORTAGE_MANIFEST = _REPO_ROOT / "tools" / "portage" / "capabilities.toml"
_DOCKET_MANIFEST = _REPO_ROOT / "tools" / "docket" / "capabilities.toml"
_OUTPOST_MANIFEST = _REPO_ROOT / "tools" / "outpost" / "capabilities.toml"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_manifest(tmp_path: Path, content: str) -> Path:
    p = tmp_path / "capabilities.toml"
    p.write_text(content)
    return p


def _make_plugin_dir(tmp_path: Path, tool_name: str) -> Path:
    plugin_root = tmp_path / "plugins" / tool_name
    plugin_root.mkdir(parents=True)
    return plugin_root


def _make_skill(plugin_root: Path, name: str, *, with_skill_md: bool = True) -> Path:
    d = plugin_root / "skills" / name
    d.mkdir(parents=True)
    if with_skill_md:
        (d / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n")
    return d


def _make_agent(plugin_root: Path, name: str) -> Path:
    d = plugin_root / "agents"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.md"
    p.write_text("# agent")
    return p


# ---------------------------------------------------------------------------
# Real lore sample
# ---------------------------------------------------------------------------


class TestLoreInventory:
    def test_returns_manifest(self):
        assert isinstance(load_manifest(_LORE_MANIFEST), Manifest)

    def test_lore_agents_discovered(self):
        # The lore agent roster: librarian (unchanged) +
        # investigator (deep investigation, opus/xhigh) + researcher (lighter
        # lookups + tracking-backlog polling, haiku/low).
        m = load_manifest(_LORE_MANIFEST)
        assert m.subagents == {
            "librarian": "agents/librarian.md",
            "investigator": "agents/investigator.md",
            "researcher": "agents/researcher.md",
        }

    def test_session_skills_selectable(self):
        # The lore skills are exactly flush, sync, search, record, research, correct.
        # Per-kind capture is via the lore record/session CLI (not skills);
        # brainstorm lives in the craft plugin; the finalization skill is flush.
        m = load_manifest(_LORE_MANIFEST)
        assert set(m.skills) == {
            "flush", "sync", "search", "record", "research", "correct",
        }
        for name in m.skills:
            assert m.skills[name] == f"skills/{name}"

# ---------------------------------------------------------------------------
# Real craft sample
# ---------------------------------------------------------------------------


class TestCraftInventory:
    # inert-gate: allow code-vs-document check, expected list derived from the manifest
    def test_doc_worked_example_matches_the_real_manifest(self):
        """capability-manifest.md quotes craft's manifest as a worked example.

        A worked example that has drifted from the file it quotes teaches the wrong
        shape to every reader who trusts it — and reads as authoritative while doing so.
        """
        doc = _REPO_ROOT / "trailhead" / "docs" / "capability-manifest.md"
        base = load_manifest(_CRAFT_MANIFEST).base
        expected = "base = [" + ", ".join(f'"{entry}"' for entry in base) + "]"
        assert expected in doc.read_text(), (
            f"capability-manifest.md's craft example must show {expected!r} — it "
            "currently quotes a stale base list"
        )

    def test_council_subagents_discovered(self):
        m = load_manifest(_CRAFT_MANIFEST)
        for name in ("advocate", "builder", "breaker", "attacker"):
            assert name in m.subagents

    def test_gauntlet_subagents_discovered(self):
        # The spec-gauntlet passes that aren't council lenses. Each must be
        # discovered as selectable, or the gauntlet's dispatch dead-ends.
        m = load_manifest(_CRAFT_MANIFEST)
        for name in ("premise-attacker", "consistency-auditor", "divergence-prober"):
            assert name in m.subagents

    def test_every_agent_a_gauntlet_step_names_is_discovered_as_selectable(self):
        # The gauntlet run starts these workers by name; a name the manifest does not
        # discover is a worker the engine cannot start in an install that selects it.
        steps = json.loads((_CRAFT_PLUGIN / "skills" / "gauntlet" / "steps.json").read_text(encoding="utf-8"))
        named = {step["agent"] for step in steps["steps"] if step.get("agent")}
        m = load_manifest(_CRAFT_MANIFEST)
        assert named and named <= set(m.subagents), sorted(named - set(m.subagents))

    def test_helper_subagents_discovered(self):
        m = load_manifest(_CRAFT_MANIFEST)
        for name in (
            "doc-finder",
            "log-sifter",
            "researcher",
            "troubleshooter",
            "test-runner",
            "security-auditor",
        ):
            assert name in m.subagents

    def test_lifecycle_skills_selectable(self):
        # The craft skills are exactly these — each has a SKILL.md and is
        # discovered as selectable. brainstorm is a craft skill (discovery →
        # draft spec, runs before planning). gauntlet is the adversarial spec
        # review that owns the spec's draft → ready edge, sitting between
        # brainstorm and plan. receiving-code-review is the
        # untrusted-content-framing reference skill for evaluating incoming
        # review/CI-annotation feedback. refine is the self-serve promotion
        # ritual that turns a captured standalone `open` task into a `ready`
        # executor-runnable leaf. distill is the backward-distillation ritual
        # that condenses completed spec work into ADRs and owns the spec's
        # planned → complete edge. slice chooses and materializes the next
        # vertical slice from a `ready` spec, and is what roots `/craft:plan`.
        # drive takes a `ready` spec through one single-repo slice end to end —
        # select, plan, build, PR tail — then stops at the slice boundary and
        # reports, escalating rather than resolving anything it does not own.
        # consolidate is the corpus ritual: it walks a labelled lesson corpus
        # whole, folds duplicate clusters into one coherent lesson each, and
        # deletes what it folded away, so the corpus stops outgrowing the
        # bounded window that dispatch-time retrieval reads from.
        # tidy-followups presents a finished spec's recorded follow-ups as a
        # reasoned shortlist, read-only. checks prints the check list of
        # waiting entries across every vault, read-only. sweep-followups runs
        # the slice pass's checking step over every ready spec's unchecked
        # follow-ups. restore-followups brings back follow-up entries the
        # checker dropped or merged, after the operator confirms. resume takes up
        # an open run in a fresh session from where its session stopped. adapt
        # carries a slice forward after the operator changes its spec mid-run,
        # revising or dropping the unbuilt tasks the change touches.
        # retire-evals prunes the plugin eval corpora of cases that no longer
        # earn their cost, retiring each with a stated reason. build takes one
        # self-contained task in a plain session to a CI-green pull request.
        # spec-review reviews a draft spec in the session and moves it to ready.
        # map-stage turns a ready spec's current stage into session-sized tasks.
        m = load_manifest(_CRAFT_MANIFEST)
        assert set(m.skills) == {
            "polish",
            "plan",
            "execute",
            "review",
            "consult",
            "brainstorm",
            "gauntlet",
            "spec-review",
            "map-stage",
            "receiving-code-review",
            "refine",
            "distill",
            "slice",
            "drive",
            "consolidate",
            "tidy-followups",
            "checks",
            "sweep-followups",
            "restore-followups",
            "resume",
            "adapt",
            "retire-evals",
            "build",
        }

    def test_shared_not_selectable(self):
        assert "_shared" not in load_manifest(_CRAFT_MANIFEST).skills


# ---------------------------------------------------------------------------
# camp / portage
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Discovery rules (synthetic trees)
# ---------------------------------------------------------------------------


class TestDiscoveryRules:
    def test_skill_without_skill_md_is_not_selectable(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        _make_skill(root, "real")
        _make_skill(root, "_shared", with_skill_md=False)
        manifest_path = _write_manifest(tmp_path, '[tool]\nname = "mytool"\n')
        m = load_manifest(manifest_path)
        assert "real" in m.skills
        assert "_shared" not in m.skills

    def test_base_listed_skill_excluded_from_selectable(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        _make_skill(root, "shared_thing")
        _make_skill(root, "real")
        content = '[tool]\nname = "mytool"\nbase = ["skills/shared_thing"]\n'
        m = load_manifest(_write_manifest(tmp_path, content))
        assert "real" in m.skills
        assert "shared_thing" not in m.skills  # always-on, not separately selectable

    def test_subagents_discovered_from_agents_dir(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        _make_agent(root, "alpha")
        _make_agent(root, "beta")
        m = load_manifest(_write_manifest(tmp_path, '[tool]\nname = "mytool"\n'))
        assert set(m.subagents) == {"alpha", "beta"}

    def test_empty_plugin_has_empty_inventory(self, tmp_path):
        _make_plugin_dir(tmp_path, "mytool")
        m = load_manifest(_write_manifest(tmp_path, '[tool]\nname = "mytool"\n'))
        assert m.subagents == {}
        assert m.skills == {}


# ---------------------------------------------------------------------------
# Malformed / missing fields
# ---------------------------------------------------------------------------


class TestMalformedManifests:
    def test_malformed_toml_raises(self, tmp_path):
        manifest_path = _write_manifest(tmp_path, "this is [not valid toml ][[\n")
        with pytest.raises(ManifestError, match=str(manifest_path)):
            load_manifest(manifest_path)

    def test_missing_tool_section_raises(self, tmp_path):
        manifest_path = _write_manifest(tmp_path, "other = 1\n")
        with pytest.raises(ManifestError, match=r"\[tool\]"):
            load_manifest(manifest_path)

    def test_missing_tool_name_raises(self, tmp_path):
        manifest_path = _write_manifest(tmp_path, "[tool]\nbase = []\n")
        with pytest.raises(ManifestError, match="name"):
            load_manifest(manifest_path)


# ---------------------------------------------------------------------------
# Confinement (D-F) — base + hooks_json
# ---------------------------------------------------------------------------


class TestConfinement:
    @pytest.mark.parametrize(
        ("assignment", "context"),
        [
            pytest.param('base = ["../escape"]', "base", id="base_dotdot"),
            pytest.param('base = ["/etc/passwd"]', "base", id="base_absolute"),
            pytest.param('hooks_json = "../../../etc/passwd"', "hooks_json", id="hooks_json_dotdot"),
            pytest.param('hooks_json = "/etc/passwd"', "hooks_json", id="hooks_json_absolute"),
            pytest.param('cli_bin = "../../../etc/passwd"', "cli_bin", id="cli_bin_dotdot"),
            pytest.param('cli_bin = "/etc/passwd"', "cli_bin", id="cli_bin_absolute"),
            pytest.param('ruleset = "../../../etc/passwd"', "ruleset", id="ruleset_dotdot"),
            pytest.param('ruleset = "/etc/passwd"', "ruleset", id="ruleset_absolute"),
        ],
    )
    def test_path_escaping_the_plugin_root_raises(self, tmp_path, assignment, context):
        _make_plugin_dir(tmp_path, "badtool")
        content = f'[tool]\nname = "badtool"\n{assignment}\nvalidate = false\n'
        with pytest.raises(ConfineError) as exc_info:
            load_manifest(_write_manifest(tmp_path, content))
        assert exc_info.value.context == context


# ---------------------------------------------------------------------------
# Validate: existence + type
# ---------------------------------------------------------------------------


class TestValidate:
    @pytest.mark.parametrize(
        ("content", "match"),
        [
            pytest.param('[tool]\nname = "mytool"\nbase = ["skills/nonexistent"]\n', "nonexistent", id="base_dir"),
            pytest.param('[tool]\nname = "mytool"\nhooks_json = "hooks/hooks.json"\n', "hooks", id="hooks_json"),
            pytest.param('[tool]\nname = "mytool"\ncli_bin = "bin/mytool"\n', "mytool", id="cli_bin"),
        ],
    )
    def test_missing_manifest_path_raises(self, tmp_path, content, match):
        _make_plugin_dir(tmp_path, "mytool")
        with pytest.raises(ManifestError, match=match):
            load_manifest(_write_manifest(tmp_path, content))

    def test_base_that_is_a_file_raises(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        (root / "skills").mkdir()
        (root / "skills" / "notadir").write_text("x")
        content = '[tool]\nname = "mytool"\nbase = ["skills/notadir"]\n'
        with pytest.raises(ManifestError, match="directory"):
            load_manifest(_write_manifest(tmp_path, content))

    def test_hooks_json_that_is_a_dir_raises(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        (root / "hooks" / "hooks.json").mkdir(parents=True)
        content = '[tool]\nname = "mytool"\nhooks_json = "hooks/hooks.json"\n'
        with pytest.raises(ManifestError, match="file"):
            load_manifest(_write_manifest(tmp_path, content))

    def test_validate_false_suppresses_missing_base(self, tmp_path):
        _make_plugin_dir(tmp_path, "mytool")
        content = '[tool]\nname = "mytool"\nbase = ["skills/nope"]\nvalidate = false\n'
        # Must not raise even though skills/nope is missing.
        load_manifest(_write_manifest(tmp_path, content))


# ---------------------------------------------------------------------------
# cli_bin
# ---------------------------------------------------------------------------


class TestCliBin:
    def test_cli_bin_parses(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        (root / "bin").mkdir()
        (root / "bin" / "mytool").write_text("#!/usr/bin/env bash\n")
        content = '[tool]\nname = "mytool"\ncli_bin = "bin/mytool"\n'
        m = load_manifest(_write_manifest(tmp_path, content))
        assert m.cli_bin == "bin/mytool"

    def test_cli_bin_absent_is_none(self, tmp_path):
        _make_plugin_dir(tmp_path, "mytool")
        m = load_manifest(_write_manifest(tmp_path, '[tool]\nname = "mytool"\n'))
        assert m.cli_bin is None

    def test_camp_cli_bin(self):
        m = load_manifest(_CAMP_MANIFEST)
        assert m.cli_bin == "bin/camp"
        assert (m.plugin_root / m.cli_bin).is_file()

    def test_lore_cli_bin(self):
        m = load_manifest(_LORE_MANIFEST)
        assert m.cli_bin == "bin/lore"
        assert (m.plugin_root / m.cli_bin).is_file()

    def test_docket_cli_bin(self):
        m = load_manifest(_DOCKET_MANIFEST)
        assert m.cli_bin == "bin/docket"
        assert (m.plugin_root / m.cli_bin).is_file()

    def test_portage_cli_bin(self):
        m = load_manifest(_PORTAGE_MANIFEST)
        assert m.cli_bin == "bin/portage"
        assert (m.plugin_root / m.cli_bin).is_file()


# ---------------------------------------------------------------------------
# ruleset
# ---------------------------------------------------------------------------


def _make_ruleset(plugin_root: Path, rel: str) -> Path:
    p = plugin_root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# rules\n")
    return p


class TestRuleset:
    def test_ruleset_parses(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        _make_ruleset(root, "rules.md")
        content = '[tool]\nname = "mytool"\nruleset = "rules.md"\n'
        m = load_manifest(_write_manifest(tmp_path, content))
        assert m.ruleset == "rules.md"

    def test_ruleset_path_is_the_confined_resolved_file(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        target = _make_ruleset(root, "rules.md")
        content = '[tool]\nname = "mytool"\nruleset = "rules.md"\n'
        m = load_manifest(_write_manifest(tmp_path, content))
        assert m.ruleset_path() == target.resolve()

    def test_ruleset_path_reasserts_confinement(self, tmp_path):
        """Confinement is re-checked on access, not only at load time."""
        root = _make_plugin_dir(tmp_path, "mytool")
        m = load_manifest(_write_manifest(tmp_path, '[tool]\nname = "mytool"\n'))
        escaped = replace(m, ruleset="../../etc/passwd", plugin_root=root)
        with pytest.raises(ConfineError) as exc_info:
            escaped.ruleset_path()
        assert exc_info.value.context == "ruleset"

    def test_ruleset_path_without_a_declared_ruleset_raises(self, tmp_path):
        _make_plugin_dir(tmp_path, "mytool")
        m = load_manifest(_write_manifest(tmp_path, '[tool]\nname = "mytool"\n'))
        with pytest.raises(ValueError):
            m.ruleset_path()

    def test_ruleset_absent_is_none(self, tmp_path):
        _make_plugin_dir(tmp_path, "mytool")
        m = load_manifest(_write_manifest(tmp_path, '[tool]\nname = "mytool"\n'))
        assert m.ruleset is None

    def test_existing_manifests_without_ruleset_still_load(self):
        for path in (_LORE_MANIFEST, _CAMP_MANIFEST):
            assert load_manifest(path).ruleset is None

    def test_craft_manifest_resolves_its_declared_ruleset_to_a_readable_file(self):
        """A declared ruleset must resolve under the plugin root and be readable."""
        m = load_manifest(_CRAFT_MANIFEST)
        assert m.ruleset_path().read_text(encoding="utf-8").strip() != ""

    def test_ruleset_pointing_at_a_directory_raises(self, tmp_path):
        root = _make_plugin_dir(tmp_path, "mytool")
        (root / "rules.md").mkdir()
        content = '[tool]\nname = "mytool"\nruleset = "rules.md"\n'
        with pytest.raises(ManifestError):
            load_manifest(_write_manifest(tmp_path, content))

    def test_missing_ruleset_raises(self, tmp_path):
        _make_plugin_dir(tmp_path, "mytool")
        content = '[tool]\nname = "mytool"\nruleset = "rules.md"\n'
        with pytest.raises(ManifestError):
            load_manifest(_write_manifest(tmp_path, content))

    def test_outpost_declares_a_ruleset(self):
        m = load_manifest(_OUTPOST_MANIFEST)
        assert m.ruleset is not None
        assert (m.plugin_root / m.ruleset).is_file()


class TestRulesetBearingManifests:
    def test_returns_only_declaring_manifests_in_input_order(self, tmp_path):
        for name, declares in (("a", False), ("b", True), ("c", True)):
            tool_dir = tmp_path / name
            root = _make_plugin_dir(tool_dir, name)
            body = f'[tool]\nname = "{name}"\n'
            if declares:
                _make_ruleset(root, "rules.md")
                body += 'ruleset = "rules.md"\n'
            _write_manifest(tool_dir, body)

        paths = {n: tmp_path / n / "capabilities.toml" for n in ("c", "a", "b")}
        result = ruleset_bearing_manifests(paths)
        assert list(result) == ["c", "b"]
        assert all(m.ruleset == "rules.md" for m in result.values())

    def test_outpost_is_ruleset_bearing_in_the_repo(self):
        paths = {"lore": _LORE_MANIFEST, "outpost": _OUTPOST_MANIFEST}
        assert list(ruleset_bearing_manifests(paths)) == ["outpost"]
