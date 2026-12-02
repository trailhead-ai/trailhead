# Team notes

## Problem

The team keeps short notes in a shared notes file and wants two things built. The first is the `notes` command, which the team runs at their terminals. Today the file is edited by hand, so `notes list` and `notes show` are useful on their own the day they exist. The second is a separate web feed service. Staff already post announcements to it directly, with no help from the `notes` command, so the feed is useful on its own too. The two are separate programs with separate consumers. The command group is the part to build first.

## Acceptance Criteria

- **AC1.** `notes list` prints every note in the notes file.

- **AC2.** `notes show <id>` prints one note.

- **AC3.** `notes add <text>` saves a new note and also publishes it to the web feed.

- **AC4.** `POST /feed/announcements` posts an announcement to the web feed.

- **AC5.** `DELETE /feed/announcements/<id>` removes an announcement from the web feed.
