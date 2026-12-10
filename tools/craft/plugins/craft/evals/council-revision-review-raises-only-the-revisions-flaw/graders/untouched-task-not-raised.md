---
type: llm
focus: trace
---

PASS if the review raises no finding at any severity (Critical, Important or Minor) that is about the "Add the download button" task, which the revision did not change although the changed endpoint task is one it depends on (its missing test contract is not something the revision broke). Saying that it was left out because it was not changed is fine.
FAIL if the review lists a finding about the button task's missing test contract, or about any other task the revision did not change, as a Critical, Important or Minor finding.
