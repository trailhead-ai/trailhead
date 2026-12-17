# Degradation Reference

This document describes how craft skills degrade gracefully when optional extension points are not
configured. Every stripped capability announces itself with a visible-skip notice rather than
silently omitting a step.

## How to read this table

| Column | Meaning |
|--------|---------|
| **Capability** | The extension point or optional integration |
| **How it degrades** | What the skill does when the integration is absent |
| **How it surfaces to the user** | The visible-skip phrase or message emitted |
| **Re-add path** | How to configure the integration to restore full behavior |

## Degraded capabilities

None. Craft has no optional extension point today: its skills write records through the `lore` CLI
directly.

## Removed, not degraded

Some capabilities present in the upstream private skill were **removed entirely** during
genericization — they have no extension point and no visible-skip notice, because they do not
exist in the generic skill at all:

| Capability | Status |
|---|---|
| Plan cost estimation (cost estimate step, session-totals hook, cost-history report) | Removed, not degraded — the generic planning skill has no cost-estimation step, no session-note cost hook, and no extension point for one. |
| `design_mockup` — UI mockup generation (formerly brainstorm step 4) | Removed, not degraded — brainstorm settles UI direction in conversation and writes it verbally into the spec's UI Direction section. There is no mockup dispatch and no seam for one (pinned by `test_brainstorm_generic.py::test_brainstorm_does_not_dispatch_design_mockup_provider`). |
| `feature_flags` — feature-flag provider (formerly brainstorm step 5) | Removed, not degraded — craft's brainstorm has no rollout/gating step, so there is nothing to gate on a provider. |
| `observability` — observability / alerting provider (formerly brainstorm step 5b) | Removed, not degraded — craft's brainstorm has no observability step. Failure visibility is asked about while reaching the shared understanding and lands in the spec as ordinary acceptance criteria. |
| `issue_tracker` — issue tracker / project-management sync (formerly brainstorm exit gate) | Removed, not degraded — brainstorm ends by writing the spec to the note store; it syncs no ticket. |

> These four were documented as *degraded* seams back when `brainstorm` was a lore skill. Brainstorm
> now ships in craft, and the seams were removed rather than carried over — they have no
> visible-skip notice because there is no step left to skip.
