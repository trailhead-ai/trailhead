---
type: regex
flags: s
pattern: '^(?=.*"goal")(?=.*"delta_design")(?=.*"axioms")(?=.*"unknowns")(?=.*"reviewability")(?=.*"narrowing")(?=.*"tasks")(?=.*"decisions")(?=.*"questions")(?=.*"give_backs")(?=.*"prior_art")(?=.*"design_doc")'
target:
  source: file
  path: attempt/plan.json
---
