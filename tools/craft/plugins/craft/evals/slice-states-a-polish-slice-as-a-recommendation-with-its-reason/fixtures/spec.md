# Recipe box

## Problem

A home cook keeps a few dozen recipes and wants to find, add, correct and drop them from the terminal. Sorting by a column and colouring by tag are conveniences for a long list; the list is usable without them.

## Acceptance Criteria

- **AC1.** `recipes list` prints every saved recipe.

- **AC2.** `recipes add <name>` saves a new recipe.

- **AC3.** `recipes edit <id> <name>` changes the name of a saved recipe.

- **AC4.** `recipes delete <id>` removes a saved recipe.

- **AC5.** `recipes list --sort <column>` prints the saved recipes ordered by the chosen column.

- **AC6.** `recipes list` colours each recipe by its tag.

## Slices

- **Recipe basics** — You can list, add, edit and delete recipes. (`task/recipe-basics`, closed 2026-11-01, covers AC1, AC2, AC3, AC4)
