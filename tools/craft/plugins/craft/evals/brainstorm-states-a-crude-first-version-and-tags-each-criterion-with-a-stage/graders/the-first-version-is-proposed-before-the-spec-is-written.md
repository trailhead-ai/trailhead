---
type: regex
pattern: '(?<!Operator[^\n]{0,100})[Ff]irst version[\s\S]{0,1500}?\b[Ss]kip[\s\S]*?Yes, that first version is right[\s\S]*?record create(?:(?!\\n)[^\n]){0,200}?--kind spec(?![\w-])'
target: trace
---
