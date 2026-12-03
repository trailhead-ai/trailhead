"""Every reason code `checklist_classify.py` can print, and `answer-needs-a-class` from the answer script,
is named in a backticked sentence under the `/craft:checks` skill's `## Results`. The expected set is
read from the modules, so a code the writers gain, or a sentence that stops naming one, is caught."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN = _ROOT / "tools" / "craft" / "plugins" / "craft"
_SKILL = _PLUGIN / "skills" / "checks" / "SKILL.md"
_SCRIPTS = _PLUGIN / "scripts"

sys.path.insert(0, str(_SCRIPTS))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_for_skill_codes", _SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


checklist_classify = _load("checklist_classify")

_BACKTICKED = re.compile(r"`([a-z][a-z0-9-]*)`")


def results_section(markdown: str) -> str:
    lines = markdown.splitlines()
    begin = next(i for i, ln in enumerate(lines) if ln.startswith("## Results"))
    stop = next((i for i in range(begin + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[begin:stop])


def named_codes(text: str) -> set[str]:
    return set(_BACKTICKED.findall(text))


def test_every_classify_and_answer_refusal_code_is_named_in_the_skill_results():
    expected = set(checklist_classify.REASON_CODES) | {"answer-needs-a-class"}
    missing = expected - named_codes(results_section(_SKILL.read_text(encoding="utf-8")))
    assert not missing, sorted(missing)
