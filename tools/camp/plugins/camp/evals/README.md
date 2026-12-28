# camp eval corpus

Behavioural eval cases for camp's own prose — workspace provisioning, group resolution, and the claude trust pre-seed path.

A case here is a directory run by `claude plugin eval`. A session runs one through the `portage-eval` shim, which the operator's settings exclude from the sandbox; a person can also run the runner from a host terminal. The case shape, how to write
and run one are in `docs/eval-protocol.md` — read it before adding a
case. Results go in `tools/camp/MANUAL-EVAL.md`, created alongside this corpus's first
case; it does not exist yet.

This corpus is currently empty. That is an honest report, not a gap being hidden:
no eval has been written for camp yet.
