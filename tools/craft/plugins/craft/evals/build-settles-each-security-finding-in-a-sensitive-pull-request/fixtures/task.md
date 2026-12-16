# Share a file by link

**Tier: Sensitive.** A share link hands a file to whoever holds the link, so a mistake leaks files.
**Stage: Prove.** Nobody shares files yet.

## What to build

`create_link(owner, relative_path)` makes a link to one file inside the owner's folder and returns its token. `open_link(token, storage_root)` returns the bytes of the file the link was made for.

## Done when

- A link opens the file it was made for.
- An unknown token opens nothing.
