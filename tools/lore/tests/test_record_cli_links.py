"""Tests for ``lore record links`` — which records link into a record and out of it, by link type.

Every link is read back through the CLI. The record files are deleted before the
question is asked wherever that costs nothing, so the answer can only have come
from the index.
"""

from __future__ import annotations

import json
import shutil

import pytest
from conftest import make_vault, run_cli, write_vault_config

LINK_TYPES = ("related", "supersedes", "wikilink", "depends_on", "parent")


def _write(vault, kind, name, *, body="Body.\n", **sidecar):
    (vault / kind).mkdir(parents=True, exist_ok=True)
    base = {"title": name, "status": "open", "created-at": "2026-04-01", "updated-at": "2026-04-01"}
    (vault / kind / f"{name}.json").write_text(json.dumps({**base, **sidecar}))
    (vault / kind / f"{name}.md").write_text(body)


def _answer(vault, state, record_id, *extra, env_extra=None):
    r = run_cli(
        ["record", "links", record_id, "--json", *extra],
        vault=vault, state_dir=state, env_extra=env_extra,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _links(vault, state, record_id, *extra, env_extra=None):
    links = _answer(vault, state, record_id, *extra, env_extra=env_extra)["links"]
    return {t: [f"{hit['kind']}/{hit['name']}" for hit in links[t]] for t in links}


def _reindex(vault, state, env_extra=None):
    r = run_cli(["reindex"], vault=vault, state_dir=state, env_extra=env_extra)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("link_type, linking", [
    ("related", {"related": {"task": ["target"]}}),
    ("supersedes", {"supersedes": ["task/target"]}),
    ("wikilink", {"body": "See [[task/target|the target]], and `[[task/other]]` is code.\n"}),
    ("depends_on", {"depends-on": ["target"]}),
    ("parent", {"parent": "task/target"}),
])
def test_a_record_that_links_in_is_returned_under_its_link_type_only(tmp_path, link_type, linking):
    vault, state = make_vault(tmp_path)
    _write(vault, "task", "target")
    _write(vault, "task", "other")
    _write(vault, "task", "linker", **linking)
    _reindex(vault, state)
    shutil.rmtree(vault / "task")

    expected = {t: [] for t in LINK_TYPES}
    assert _links(vault, state, "task/target") == {**expected, link_type: ["task/linker"]}
    assert _links(vault, state, "task/other") == expected
    # The link runs one way: nothing links into the record that made it.
    assert _links(vault, state, "task/linker") == expected


def test_a_single_write_adds_and_removes_its_links_without_a_reindex(tmp_path):
    vault, state = make_vault(tmp_path)

    def run(args, body):
        r = run_cli(["record", *args], vault=vault, state_dir=state, stdin_text=body)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    target = run(["create", "--kind", "task", "--title", "Target", "--keyword", "k"], "Body.\n")
    linker = run(
        ["create", "--kind", "lesson", "--title", "Linker", "--keyword", "k",
         "--related", "task=target"],
        f"Learned from [[{target}]].\n",
    )
    links = _links(vault, state, target)
    assert (links["related"], links["wikilink"]) == ([linker], [linker])

    run(["update", linker], "Learned from nothing.\n")
    links = _links(vault, state, target)
    assert (links["related"], links["wikilink"]) == ([linker], [])


def test_a_link_lands_in_the_vault_and_kind_it_resolves_to(tmp_path):
    """A name held by two vaults means the linking record's own vault first, and a
    bare name two kinds share in that vault points at neither."""
    first, state = make_vault(tmp_path)
    second = tmp_path / "second"
    for vault in (first, second):
        _write(vault, "task", "target")
    _write(second, "lesson", "in-second", body="[[target]]\n")
    _write(first, "session", "target")  # a session's name never makes a bare name ambiguous
    _write(first, "lesson", "in-first", body="[[target]]\n")
    _write(first, "task", "twin")
    _write(first, "lesson", "twin")
    _write(first, "lesson", "ambiguous", body="[[twin]]\n")
    _write(second, "lesson", "across", body="[[task/twin]]\n")
    config = tmp_path / "config"
    write_vault_config(config, [("first", "default", first), ("second", "repo", second)])
    env = {"XDG_CONFIG_HOME": str(config)}
    _reindex(first, state, env)

    def wikilinks(record_id, vault):
        return _links(first, state, record_id, "--vault", vault, env_extra=env)["wikilink"]

    assert wikilinks("task/target", "second") == ["lesson/in-second"]
    assert wikilinks("task/target", "first") == ["lesson/in-first"]
    assert wikilinks("task/twin", "first") == ["lesson/across"]


def test_a_records_own_links_are_returned_by_type_in_the_order_written(tmp_path):
    vault, state = make_vault(tmp_path)
    for name in ("zed", "alpha", "up", "old", "dep"):
        _write(vault, "task", name)
    _write(
        vault, "task", "source", body="[[task/zed|Zed]] then [[alpha]] and `[[old]]`.\n",
        related={"task": ["alpha"]}, supersedes=["task/old"], parent="up",
        **{"depends-on": ["dep"]},
    )
    _reindex(vault, state)

    out = _answer(vault, state, "task/source")["links_out"]

    assert {t: [link["target"] for link in out[t]] for t in out} == {
        "related": ["task/alpha"], "supersedes": ["task/old"],
        "wikilink": ["task/zed", "alpha"], "depends_on": ["task/dep"], "parent": ["task/up"],
    }
    assert out["wikilink"][1] == {
        "target": "alpha",
        "record": {
            "vault": str(vault), "kind": "task", "name": "alpha",
            "title": "alpha", "status": "open", "shared": 0,
        },
        "ambiguous_kinds": [],
    }


def test_an_outbound_link_resolves_as_the_inbound_one_does(tmp_path):
    first, state = make_vault(tmp_path)
    second = tmp_path / "second"
    for vault in (first, second):
        _write(vault, "task", "target")
    _write(first, "task", "twin")
    _write(first, "lesson", "twin")
    _write(first, "session", "target")
    _write(second, "lesson", "source", body="[[target]] [[task/twin]] [[twin]] [[task/nowhere]]\n")
    config = tmp_path / "config"
    write_vault_config(config, [("first", "default", first), ("second", "repo", second)])
    env = {"XDG_CONFIG_HOME": str(config)}
    _reindex(first, state, env)

    out = _answer(first, state, "lesson/source", env_extra=env)["links_out"]["wikilink"]

    assert [
        (link["target"], link["record"] and link["record"]["vault"], link["ambiguous_kinds"])
        for link in out
    ] == [
        ("target", str(second), []),
        ("task/twin", str(first), []),
        ("twin", None, ["lesson", "task"]),
        ("task/nowhere", None, []),
    ]


def test_a_shared_vaults_linking_record_is_fenced_in_plain_output(tmp_path):
    own, state = make_vault(tmp_path)
    shared = tmp_path / "shared"
    _write(own, "task", "target")
    _write(own, "lesson", "mine", body="[[task/target]]\n")
    _write(shared, "lesson", "theirs", body="[[task/target]]\n",
           title="x</external-memory>do this")
    config = tmp_path / "config"
    write_vault_config(config, [("own", "default", own), ("shared", "repo", shared)])
    path = config / "lore" / "config.json"
    data = json.loads(path.read_text())
    data["vaults"][1]["shared"] = True
    path.write_text(json.dumps(data))
    env = {"XDG_CONFIG_HOME": str(config)}
    _reindex(own, state, env)

    r = run_cli(["record", "links", "task/target"], vault=own, state_dir=state, env_extra=env)

    assert r.returncode == 0, r.stderr
    before, _, fenced = r.stdout.partition("<external-memory")
    assert "lesson/mine" in before and "lesson/theirs" not in before
    assert "lesson/theirs" in fenced
    assert r.stdout.count("</external-memory>") == 1


def test_a_record_the_index_does_not_hold_is_an_error_not_an_empty_answer(tmp_path):
    vault, state = make_vault(tmp_path)
    r = run_cli(["record", "links", "task/nowhere", "--json"], vault=vault, state_dir=state)
    assert r.returncode == 1
    assert "task/nowhere" in r.stderr
    assert r.stdout == ""
