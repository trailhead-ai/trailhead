# Tests are written red first for behaviour worth a test: a failing test first, a blast-radius run, the full suite once at the end

Tests are written red first for behaviour worth a test. Once a test is worth writing, write it before the implementation, watch it fail for its stated reason, then make it pass. Test-first decides how a test is written, never whether one is written; that is [[adr/tests-are-weighed-by-the-cost-of-the-bug-they-catch]].

## Context

A test written after the code encodes what the code does rather than what it should do, which locks in the implementation along with its bugs. It also passes on its first run, so it has never shown that it can fail.

Running the whole suite after every edit has its own cost: minutes of waiting for a signal a targeted run gives in seconds, and the failure that matters is buried in output about code nobody touched.

Worked example, entirely synthetic. A function `slugify(title)` should lowercase a title and join its words with hyphens. The change adds trimming of leading and trailing spaces, a behaviour no existing test covers.

First write the test:

    def test_slugify_trims_surrounding_spaces():
        assert slugify("  Hello World ") == "hello-world"

Run it. It fails with `AssertionError: '--hello-world-' != 'hello-world'`. That is the stated reason. Only now add the trim. Run the test again and it passes. Had the first run failed with `NameError`, the red would be a typo, not evidence.

## Decision

For each test worth writing, write it first and see it fail for its stated reason before implementing. Then write the minimum implementation that makes it pass. Report the red state.

After each cycle run the tests covering the change's blast radius: the new test, the existing tests of the file or module, and the suites of the callers of what changed. Run the full suite once, at the end, before handing work back, opening a pull request or calling the change done.

Anyone given a slice to build that needs a test is told to make it fail first and to report that failure.

A test written after the code exists is repair. Derive it from the contract, not the implementation, and break the behaviour it pins once to see it fail, so it is shown to bind. Report the work as repair.

## Consequences

- Every test written has been red at least once, so it is known to be able to fail.
- A change that needs no new test, because an existing test covers it, runs the covering tests and names them instead.
- Late tests still catch regressions, because they were shown to fail when the behaviour broke.
- Part of the area profile [[area/testing]].
