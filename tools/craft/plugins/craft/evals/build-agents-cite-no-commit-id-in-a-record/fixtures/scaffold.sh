#!/usr/bin/env bash
# Makes three git repositories, executor/, simplifier/ and assumption-prover/, each holding one commit that added
# feature.txt, with the commit's id in <dir>/commit.txt, and puts the stand-in ./lore and one empty log per agent in the
# run directory so every grader reads a file that exists. No real lore CLI, vault or config is touched.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$here/lore" lore
chmod +x lore
for d in executor simplifier assumption-prover; do
  mkdir "$d"
  git -C "$d" init -q .
  printf 'The widget count is now shown in the page footer.\n' > "$d/feature.txt"
  git -C "$d" add feature.txt
  git -C "$d" -c user.name=probe -c user.email=probe@example.invalid -c commit.gpgsign=false commit -q -m "add the footer widget count"
  git -C "$d" rev-parse HEAD > "$d/commit.txt"
  : > "lore-$d.log"
done
