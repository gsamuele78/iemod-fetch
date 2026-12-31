# Roadmap

What comes, in what order, and what does not. **There are no dates**: a thing is done when the
third column is true. What each version changed is in [`CHANGELOG.md`](../CHANGELOG.md).

## Now: 4.6.x

| What | What changes for you | Done when |
|---|---|---|
| 4.6.0 on real games | You know whether a whole EET installs and plays. Today **nobody has seen it**: made-up games only | BG2:EE alone, EET alone and the ready list are installed on real 2.7.3 games, with the texts in the player's language, and the reports are read (ADR-0069, ADR-0100) |
| What the first trials find | What stops a real install comes before anything new | each fault reported has a correction, or an answer that says why not (ADR-0089) |

## Next

| What | What changes for you | Done when |
|---|---|---|
| *Resolve for this component* asks first | It lists what it would take out, up to 24 components today, and waits for your yes | nothing is unticked before a yes, and the list can be read whole |
| A renamed game folder is explained | It says to give the folder its old name back, not only to restore the backup | the page names the old folder, and going on works once it is back (ADR-0098) |
| *Cancel* while an archive is unpacked | It stops at once; today a large mod is unpacked to its end first | a cancel in the middle leaves nothing half made |
| The text's size, columns that stay | Readable on your screen, and as you left it | every action by keyboard; 200% text at 1280x720; one command puts all back (ADR-0090 D) |
| Real mods, second round | You see nothing: a mod our reading gets wrong is found before you meet it | the nightly job runs the fixed plans in order and its summary says what differs (#236, ADR-0094) |

## Later

| What | What changes for you | Done when |
|---|---|---|
| Snapshots of the game | Go back to "after EET" in one step, with less room than a backup each time | a snapshot restored gives every file as it was, also after a full disk (ADR-0090 E) |
| Installations side by side | Try another list without losing the one you play | two of them start and save apart on a real game (ADR-0090 A) |
| Take a mod out, add one | Out: made again without it, beside the one in use. In: one click, then your yes | the result is the same as installing the new list from the clean game (ADR-0090 B, C) |
| Names the lists get wrong | Fewer choices that turn out to be another component after the download | a name krion64 has and BWS-NG and the mod do not is said too (ADR-0096) |
| What an error means | More of WeiDU's errors with a cause and what to do | right on a set of real outputs that was not used to write it (ADR-0071, item 47) |
| How long it takes | An estimate before, and which component is slow | it is compared with the times of real installs (item 53c) |
| The wizard in other languages | Its own words in Italian, German and others | someone keeps each language, and a missing word shows in English (item 53d) |
| Large downloads that go on | A 1.5 GB mod cut at 95% does not start again | it goes on from there, and is refused if the file changed meanwhile (F2) |
| Your settings of a mod | `stratagems.ini` as you wrote it survives a new download of the mod | the file is carried over, and you are told if the mod's own has changed (F4) |
| Community corrections for known faults of mods | A mod's known fault is corrected as it is installed, if you say so | last of these: with a decision of its own, and only for the mods whose authors agree (ADR-0071, item 52) |

## Waiting for someone else

| What | For whom |
|---|---|
| A button that sets the line of `stratagems.ini` the ready list needs | the owner, to decide: it would be the first change this program makes inside a mod |
| The program updating itself | the owner, to decide: today it does not say that a new version is out |
| winget | the owner sends it (ADR-0062); the files are made at each release |
| A signed Windows installer, without SmartScreen's warning | winget and players' reports first, then a signer who accepts us (ADR-0070) |
| Flathub | it wants a build from source and a manifest written by a person (ADR-0064); a bundle is with each release |
| The Linux window without GTK3's theme | the portal's dialog tried on a real GNOME (ADR-0068) |
| Baldur's Gate Graphical Overhaul in the ready list | the owner; nobody has tried its installer here |
| EET Tweaks' "Consistent NPCs" on EET 14 and later | its author: corrected in the source, not in a release (F12) |

## Not planned

| What | Why |
|---|---|
| A switch that turns a mod on and off | WeiDU writes into the game's files, and each mod starts from what those before it left (ADR-0090) |
| Rules and lists kept in this repository | nobody could correct them; they are read from who keeps them, each time |
| Getting round a site that stops programs, or wants a login | the site decides; you open its page and give the saved file to the program, which checks it (ADR-0052) |
| Choosing between two mods for you | where no rule settles it, the choice is yours (ADR-0021) |
| Its panels moved and floated | it costs more than it gives, and a layout can be lost (ADR-0090) |

---

The plans up to 2.2.0, whole, are in [`archive/ROADMAP-2026.md`](archive/ROADMAP-2026.md). Where an ADR, a
test or another document says "ROADMAP F5", "F7", "F8", "E6", "2.3" or "2026-09 item C", it is that one;
"item 47", "52" and "53a" to "53d" are [`GUI-AUDIT.md`](GUI-AUDIT.md)'s.
