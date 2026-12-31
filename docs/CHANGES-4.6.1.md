# 4.6.1 in full

Every change of 4.6.1, word for word as each pull request wrote it. The notes are the
`## [4.6.1]` section of [`CHANGELOG.md`](../CHANGELOG.md); this page is what they were written from.


### Changed
- ***Resolve for this component* asks in one sentence**: "To keep Infinity UI++ #0, 24 components of
  Hidden Gameplay Options are deselected. Go on?", with the list in the details and *No* already
  chosen. It was one line for each component, and *Yes* chosen.
  The list is all that changes: what a choice brings with it and what it clears too. It waits for
  the check under way, and is read with the keyboard as well.

### Fixed
- **A possible problem krion64 records was counted as a conflict**, some as errors, with a
  button that took the whole mod out - `EET_end` too. A known issue that says what the
  installer would print is now *advice*: its whole text is shown, it is not counted as
  a conflict but is for you to read and judge (one graded critical says so, and comes
  first), and no whole mod is offered to be dropped. With the ready preset one error is
  left, the one it announces. `--check-only` lists them as advice; its exit code is as
  before. A saved choice to drop a mod for one is still followed, but for EET's: that one
  is listed as left to you.
- **"There is more above" is said of a message only where it scrolls.**
- **A rule that needs every listed component was met by one of them**
  (`"mode": "all"` in BWS-NG's `dependencies.json`), and, in a rule with one mod
  on each side, `3183.4.1` was read as components 3183, 4 and 1 rather than a
  choice inside 3183. Unticking any one of the components wanted together now
  asks what needs it, and where some are there they are not said missing whole.
- **Fewer items of an `ACTION_DEFINE_ARRAY` are read as components** (a list
  written `~k~ l`, `~k~ 5` or `~k~ %l%` still is), and `VERSION@7` is read. A
  downloaded mod whose tp2 writes `Version` for `VERSION` is warned about: WeiDU
  rejects all of it. A tp2 with many comments never closed is read at once.
- **Texts of a mod were lost where its .tra had a comment before the `=`**
  (`@1 /*Begin*/ = ~…~`): some component names read "UNDEFINED STRING".
- **Component names of a mod that backs up outside its folder** (HPS
  Portraits, and others with `BACKUP ~weidu_external/backup/…~`): the tp2's
  `.tra` files were looked for under the BACKUP path and every name read
  "UNDEFINED STRING: @0". `%MOD_FOLDER%` is now worked out as WeiDU does: the
  tp2's own folder when it is named like the tp2, else BACKUP's first folder.
- **A game folder renamed or moved after this project installed in it is told where to be put back**, and you can go on.
  It said to restore a backup.
- **Cancel stops the unpacking of an archive too**, inside a file as well: it went on to
  the end, which for a mod of a gigabyte takes a while. Nothing of that mod is left.
- **In *Conflicts***: with large text the buttons stay inside the panel; one cut short has all of its
  name in its tooltip; *List them all* is ten times faster, and stays open after an answer for up to
  500 rules on two mods. After an answer or *Undo* the keyboard is on what asks before it acts: a
  second press never answers another rule.
- **The download page no longer says "nothing to download" while a mod is missing**, and the order
  page says that the downloaded mods brought a rule also when their components' names differ.
- **On a disk with no links (exFAT) a tar's links count as the copies they become**: a small archive of many
  could fill it. A tar whose link leads to nothing is said to be damaged; it ended in a raw error.
- **The diagnostic report tells less of you, and more of a fault**: a surname after a space, a file you named and a
  folder written without its drive letter could stay; a traceback now says which of the program's files it is of.
- **One file with your name still in it no longer costs you the whole report**: it is left out, and the report says so. Nor does one error or component name in it.

