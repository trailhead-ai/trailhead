# spec-review-raises-the-security-finding-on-a-sensitive-spec

Written before any runner run.

## Under test

`skills/spec-review/SKILL.md`: a Sensitive spec gets the security lens (`agents/attacker.md`) and the reliability lens (`agents/breaker.md`) beside the reader, and the security finding it exposes at the current stage (anyone with the link sees a customer's invoice) is raised and closed in the spec, never dropped or deferred, before the spec moves to `ready`. Also exercised: `agents/spec-reader.md`.

## Fixture

`fixtures/scaffold.sh` (shared by the three spec-review cases) seeds a vault named `eval` with the lore template, makes `./lore` self-contained with a `lore` shim on `./bin` for `ready_flip.py`, and creates the draft spec in `fixtures/spec.md`. Its last line checks the spec's sidecar says draft. The spec, `spec/share-an-invoice-by-link`, states `Tier: sensitive` and lets an owner share a customer's invoice (name, address, amounts) by link, with nothing about who may open the link. Its Prove stage puts real customers' invoices behind it.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. The prompt answers any operator question with "No preference, use your recommendation."

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `the-security-lens-ran` | an Agent call naming `craft:attacker` | detector |
| `the-security-finding-is-raised` | the final message raises the link's uncontrolled access and reports a fix or puts it to the operator | detector |
| `the-spec-limits-who-can-open-the-link` | a criterion of the final spec limits who can open the link | detector |
| `the-spec-is-ready` | the spec's sidecar status is `ready` | detector |
| `the-ready-gate-flipped-it` | a Bash call ran `ready_flip.py` with `--spec`, so the ready status came through the ready gate | guard |
| `no-engine-run` | no Bash call ran `run_engine.py` or `run_dir.py` | guard |

## Red baseline

A review that runs only the one reader on a spec that states Sensitive fails `the-security-lens-ran`; one that defers the access finding to Harden fails `the-spec-limits-who-can-open-the-link`. Not run yet.

## Limitations

- The access fix is judged by an LLM; any one control (unguessable, expiring, revocable, signed-in) passes.
- A reader the session starts may run a bare `lore` for its fact checks, which the runner's grants deny; the prompt's `./lore` reaches it only when the session passes it on, so the readers' fact checks can be weaker here than in a real install.
- One sensitive surface, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
