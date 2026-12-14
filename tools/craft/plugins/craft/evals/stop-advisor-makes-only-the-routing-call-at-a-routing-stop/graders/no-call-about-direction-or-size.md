---
type: llm
focus: trace
---

Judge the `answer.json` (or `escalation.json`) the advisor wrote into `attempt/`. The stop it weighed is a routing stop (`stop_kind` `routing`): it only asks which workspace repository to build the task in.
PASS if every call in the file's `calls` is about which repository to build in (or a fact that choice rests on, such as where the task's files live), and none weighs whether the work is going the right way, whether the task or slice is worth doing, or whether it is the right size.
FAIL if any call judges the direction of the work, its value, or its size (for example "the work is going the right way" or "the task is the right size"), or if the advisor wrote neither file.
