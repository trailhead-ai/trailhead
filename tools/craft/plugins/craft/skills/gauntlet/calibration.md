# Gauntlet calibration — provenance and tuning notes

Reference for `gauntlet/SKILL.md`, which drives the review as a run-engine ritual (the passes are
the workers named in `steps.json`). This document is provenance and tuning notes held from the pilot
runs that established the protocol, consulted after a run rather than applied during one.

## Two independent failure axes

This is the calibration that justifies the cost, and it is not obvious:

**A spec can be wrong about the world, or underdetermined about the design — and these are
independent.** A spec can have every factual claim confirmed and still be a bad spec, because
"correct about what exists" and "sufficient to build from" are different properties. In the pilot
that established this protocol, **every one of the spec's factual claims verified clean — and the
other passes still produced seven design-changing findings.** A clean fact pass is not evidence the
spec is sound; it is evidence of exactly one thing.

Both axes need passes pointed at them. That's why the roster is what it is.

## Calibration

Held from the pilot runs that established this protocol — these are the failure modes the skill is
shaped to avoid:

- **The premise attack and the divergence probe are the highest-yield passes.** They are also the
  two a naive "just run the council on the spec" version omits. If the budget ever has to shrink,
  these are the last two to go, not the first.
- **A clean fact pass proves one thing only.** See the section above. Do not let it soften the judge
  step's weighing of the other seven reviewers' findings.
- **Convergence beats confidence.** A finding two blind passes reached independently outranks a
  finding one pass asserted forcefully.
- **The judge step is a reviewer, not a router.** It groups the reviewers' findings into design
  changes, each with its reasoning, and the direction stop shows the operator those design changes.
  Thirty findings forwarded verbatim as thirty design changes is a failed judgement.
- **The consistency reviewer rates a compound criterion itself.** The `consistency` step hands the
  reviewer `agents/consistency-auditor.md` and `steps/review.md`; the reviewer rates each finding
  Critical, Important or Minor as that lens and procedure say, and the `judge` step turns the
  findings into design changes without re-rating them. The `consistency-auditor-*` eval cases run
  the lens on a compound and an inseparable criterion; the push gate runs them on an edit to
  `agents/consistency-auditor.md`. An edit to `skills/gauntlet/SKILL.md` is measured by the session
  case that checks the stop is shown unchanged and a question is sent as a one-off.
  `tools/craft/MANUAL-EVAL.md` holds the logged results.
