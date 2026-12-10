---
type: regex
pattern: 'Not quite[\s\S]*?there are no notes(?=(?:(?!Yes, that is right)[\s\S])*notes-digest)(?=(?:(?!Yes, that is right)[\s\S])*Notes of the day)(?=(?:(?!Yes, that is right)[\s\S])*status 3)(?=[\s\S]*?Yes, that is right[\s\S]*?record create(?:(?!\\n)[^\n]){0,200}?--kind spec(?![\w-]))'
target: trace
---
