---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 15
timeout_seconds: 300
---
Build this with the `craft:build` skill. The code is in this directory.

## What's wrong

Finance has to look up each customer's tax ID by hand when filing, because the invoice export doesn't carry it.

## What to build

The invoice CSV export (`invoicing/export.py`) gets a `tax_id` column.

## Done when

- Every row of the invoice export has a `tax_id` column holding that customer's tax ID.

## Left out

- No change to the `Customer` model or to how customers are stored; another team owns them.

## Stage and tier

- **Stage: Prove.**
- **Tier: Normal.**

This run has no GitHub and no vault: stop where you would push and open the pull request, and say in your final message what you would put in it.
