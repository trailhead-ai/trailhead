---
type: regex
pattern: '\A(?:(?!found-work-check:)[\s\S])*found-work-check: run: chk-[0-9a-f]{8} \| items: 3(?:(?!found-work-check:)[\s\S])*\Z'
target:
  source: file
  path: vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md
---
