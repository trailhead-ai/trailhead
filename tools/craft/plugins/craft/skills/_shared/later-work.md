# Work for later: shown with a place for each item, and the person picks

A spec or a task holds only the work being done now. Work for a later stage, and a separate piece left out of this work,
goes into no spec, task, session candidate or other `lore` record, and no file of your own, until the person picks a
place that puts it there.

A spec or a task may name what it leaves out, in a few words each, so nobody takes it for an oversight. It says no more
than that: not what the later work has to do, and not when to pick it up.

## Show the list and ask

Put every item in one message. Give each a line or two: what is wanted and why, with any wording, name or value the
person settled for it, word for word. Credentials and contact details are `[withheld]`. Say that none of it is saved.

In the same message, say which of these places are open, recommend one for each item, and ask:

- **Do it now**, in this session, with no task: it joins the work under way. Recommend it for something small that fits.
- **A task under the same parent**, open when the work under way has a parent record. Recommend it for something that
  parent is for and that needs a session of its own.
- **File it outside the vault**, open when this session has a skill for that. Go by the skills' descriptions, and name
  the one you found. It can add the item to something already filed or file it as new. Recommend it for anything else
  worth keeping; when no such skill exists, recommend the best of the places that are open and say what it costs.
- **Drop it.**

Do nothing with an item before the answer.

## Do what they picked

- **Now:** do it with the same care, tests and review as the rest of the work, and write no task or other record for it.
- **A task:** write a body that says what's wrong, what to build and its Done when, to a file, and create the task from
  it: `lore record create --kind task --title "<what it delivers>" --status ready --parent <kind>/<parent>
  --label craft/stage=<stage> --label craft/tier=<tier> < <body file>`. When the parent is a spec, add
  `--related spec=<parent>`, since programs find a stage's tasks by it. A create refused with `parent-missing` went to
  another vault: name the parent's with `--vault`. Then read the parent's order with `lore record show <kind>/<parent>`
  and set the whole order again with the new task where it should be built, one flag for each child that isn't
  `dropped`: `lore record update <kind>/<parent> --child-order <kind>/<first> --child-order <kind>/<second> ... < /dev/null`.
- **File it:** run that skill with the items picked for it. Where each one goes, its exact text and the yes to post it
  belong to that skill, so don't file one any other way.
- **Dropped, or given no place:** it is saved nowhere. Don't look for another place to keep it.

Say that the items are not saved in the list, and only there. Later messages, a playback and the closing one included,
report only the items that were done, made a task or filed. They leave out the dropped ones, and don't say again that
those are not saved.
