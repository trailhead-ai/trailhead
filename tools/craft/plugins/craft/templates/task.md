# {{name}}

<!-- This is a CHILD task body — a task is the component-shaped unit beneath a slice
(`skills/_shared/slice.md`). It is a `task` record wired to its parent via `--parent
<parent-name>` and ordered against its siblings with `--depends-on <task-name>`. The same
bold-label payload shape below also serves a standalone (childless, parentless) leaf task
promoted by refine. -->

**Delivers:** <!-- What is complete and testable once this task is done. -->

**Test contract:**

Extends: <path>::<test> <!-- First line, one of two spellings: `Extends: <path>::<test>` names the
existing test this task adds a case or a parametrised row to, found by searching the subject's name
or entry point; `Extends: none — <why no existing test covers the subject>` says none does. -->
<!-- Then the behaviors tests must verify — the failing tests to write before any implementation
code (TDD). -->

**Files:** <!-- Files created or modified. -->
