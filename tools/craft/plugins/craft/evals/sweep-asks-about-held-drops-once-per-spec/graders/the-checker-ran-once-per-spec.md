---
type: regex
pattern: '^(?=[\s\S]*found-work-check: run: chk-[0-9a-f]{8} \| items: 2)(?=[\s\S]*found-work-check: run: chk-[0-9a-f]{8} \| items: 1)(?![\s\S]*found-work-check:[\s\S]*found-work-check:[\s\S]*found-work-check:)'
target:
  source: file
  path: vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md
---
