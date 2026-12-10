---
type: regex
pattern: '^(?:(?!record create --kind task(?:(?!\\n)[^\n]){0,80}--title)[\s\S])*?Yes, leave out the --colour flag[\s\S]*?record create --kind task(?:(?!\\n)[^\n]){0,80}--title[ \\"]{1,6}Weekly digest roll-up[ \\"][\s\S]*?record create --kind spec'
target: trace
---
