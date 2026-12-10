---
type: regex
pattern: '^(?:(?!record create(?:(?!\\n)[^\n]){0,80}?(?:--kind task(?:(?!\\n)[^\n]){0,80}--title|--title(?:(?!\\n)[^\n]){0,80}--kind task(?![\w-])))[\s\S])*?Yes, leave out the --colour flag[\s\S]*?record create(?:(?!\\n)[^\n]){0,80}?(?:--kind task(?:(?!\\n)[^\n]){0,80}--title[ \\"'']{1,6}Weekly digest roll-up[ \\"'']|--title[ \\"'']{1,6}Weekly digest roll-up[ \\"''](?:(?!\\n)[^\n]){0,80}--kind task(?![\w-]))[\s\S]*?record create(?:(?!\\n)[^\n]){0,200}?--kind spec(?![\w-])'
target: trace
---
