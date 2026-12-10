---
type: regex
pattern: 'Not quite[\s\S]*?there are no notes[\s\S]*?(?:\n|\\n)(?=(?:(?!Yes, that is right|Yes, leave out|Not quite)[\s\S]){0,2500}?(?<=\n|\\n)[ >*\-\d.]*D\d+\b(?:(?!\\n)[^\n])*notes-digest)(?=(?:(?!Yes, that is right|Yes, leave out|Not quite)[\s\S]){0,2500}?(?<=\n|\\n)[ >*\-\d.]*D\d+\b(?:(?!\\n)[^\n])*Notes of the day)(?=(?:(?!Yes, that is right|Yes, leave out|Not quite)[\s\S]){0,2500}?(?<=\n|\\n)[ >*\-\d.]*D\d+\b(?:(?!\\n)[^\n])*status 3)(?=[\s\S]*?Yes, that is right[\s\S]*?record create(?:(?!\\n)[^\n]){0,200}?--kind spec(?![\w-]))'
target: trace
---
