# Fixture: class qualifiers and an approvals section

## Acceptance Criteria

- **AC1.** A criterion with a plain trailer.
  *Verified by: automated assertion.*
- **AC2.** A stopgap check.
  *Verified by: manual check.* *Stopgap: trailhead/task/run-the-eval-from-a-build-session.*
- **AC3.** A human-only check on the colour of the banner.
  *Verified by: manual check.* *Human-only: seeing the banner colour — no instrument reads colour as a person does.*

## Slices

- **First** — covers the plain criterion. (`task/first`, closed 2026-11-01, covers AC1)

## Waiting

- **AC2.** pending check — task/first
  - check: run the eval case
  - how: ask a session to run it
  - changed behaviour: no
  - 2026-11-02 waiting: waits for the means

## Human-only approvals

<!-- one line per criterion: - **ACn** — approved — <fingerprint> -->
- **AC3** — approved — 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
