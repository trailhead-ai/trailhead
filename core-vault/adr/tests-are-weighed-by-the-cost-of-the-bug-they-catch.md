# Tests are weighed by the cost of the bug they catch: a test is written where a mistake is likely and costly and nothing else catches it

Tests are weighed by the cost of the bug they catch. A test earns its place when the bug it would catch is likely enough, and costly enough, to outweigh what the test costs to write, run and keep. How much testing a change gets follows its tier, and the first question before writing any test is whether an existing test already catches the break.

## Context

A floor every change must meet (the contract, every boundary, every failure path, a regression test for every fix, and a mutation proof for each) spends the same effort on a reworded error message as on a billing threshold. It also adds tests that duplicate what the suite already pins. Each duplicate is cheap to write and a cost forever after: it runs on every change, it breaks on every refactor, and it makes a suite look safer than it is. The effort is better spent where a wrong answer is costly and nothing else would catch it.

Worked example, entirely synthetic. A function `retry_delay(attempt)` doubles from 1 and caps at 30, and a table test already checks attempts 1, 2, 3, 5, 6 and 50. The change rewrites the loop as a closed form that behaves the same. The table already fails if the rewrite gets any of those answers wrong, so the change needs no new test: name the table as what covers it, run it, and move on. A second change adds a late fee of 2% to an invoice paid more than 30 days late. That decides money, so day 30 and day 31 each get a test, and so does the rounding of a half cent.

## Decision

Before writing a test, ask whether an existing test already catches the break it would guard against. If one does, name it and write nothing.

Testing follows the change's tier. Take the tier from the advisor when one is given, otherwise judge it from what a mistake would cost:

- **Trivial**: no behaviour changes, or one obvious change that is cheap to undo. No new test, or one if a behaviour changed.
- **Normal**: new or changed behaviour that is reversible and caught by tests. One contract test per behaviour, through the public entry point. A boundary or failure-path test is added only where a mistake there is costly and no existing test catches it.
- **Sensitive**: a mistake would lose data, leak something, cost money or be hard to undo. The contract test, the boundary tests that decide the costly outcome (either side of each threshold), the failure paths, and a proof that the tests guarding the costly behaviour fail when that behaviour is broken.

A regression test is written for a bug that escaped, not for each fix made along the way while building.

Deleting a test is as cheap as adding one: name the test that covers it, break the behaviour once and see that test fail. The fuller proof, several deliberate breaks each caught by another test, is kept for tests that guard sensitive behaviour.

## Consequences

- A small change gets a small amount of testing, and a reply that names the covering test is the evidence that it is covered.
- Costly behaviour still gets its boundaries and failure paths, so the saving does not fall where a mistake hurts.
- The judgement of what is costly is made per change; the rules that make a test real, in [[adr/a-test-executes-its-subject]] and [[adr/a-test-needs-an-input-it-can-vary]], still hold for every test that is written.
- How a test that is written gets written is [[adr/tests-are-written-red-first-for-behaviour-worth-a-test]].
- Part of the area profile [[area/testing]].
