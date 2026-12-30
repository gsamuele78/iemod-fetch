# DRAFT - release 4.5.0 (not a release; not to be merged as it is)

Text for the CHANGELOG's `## [4.5.0]` section, to be written when the pull
requests below are in main. The release is the merge of the release pull
request, and its notes are that section (tools/release_plan.py reads the
newest one), so the section is written last, from main's [Unreleased], and
this file is deleted in the same pull request.

## The number: 4.5.0, a MINOR

The CHANGELOG's SemVer counts the CLI's flags and the JSON report schemas as
the public surface.

- No flag is removed or renamed.
- No schema field is removed or made required. #195 and
  gui/refused-components only add optional fields to
  `conflicts-v1.schema.json` and `resolution-v1.schema.json` (`rule_origin`,
  `alternatives`, a move's `where`), with no `SCHEMA_VERSION` change. The
  other pull requests touch no schema and no flag (to check again for #212
  and #213 when they land).
- New features are added (tags beyond krion64's scan, IEX, "A or B", the
  refused components said before installing, what patch 2.7 breaks), so
  this is not a PATCH.

Hence 4.5.0. Two things to name in the notes, neither breaking:

- `--resolve-conflicts` now moves a refused component instead of removing
  it: the flag and its schema are the same, but a script that counted the
  removals sees fewer.
- The source archive leaves the tests out (#201): they are in the git
  repository, as before.

## What it carries

| Pull request | State on 2026-12-30 18:10 UTC | What |
|---|---|---|
| #194, #196, #202 | in main | patch 2.6/2.7 read, answers, sources give way; graphics research; the report's numbers |
| #198 | in main (d22ea56) | tags beyond krion64's scan; a file changed on its site (ADR-0083) |
| #201 | in main (4d52c8d) | IEX recognised, never taken for EEex; credits (ADR-0088) |
| #206, #209 | in main | docs: interfaces for EET; a selection for EET 2.7 with Infinity UI++ |
| #200 | in main (48f24a8) | what patch 2.7 breaks is said before installing (ADR-0087) |
| #207 | in main (43c1cde) | a single game but BG:EE installs from the wizard |
| #195 | in main (07ab92a) | REQUIRE_PREDICATE read in full, "A or B" (ADR-0082) |
| #211 | in main (761fd6d) | what krion64 says a component may need is shown, not ticked |
| #208 | in main (ae5ac8d) | the mods page readable at the size the wizard opens at |
| #210 | in main (c00ee21) | EE Fixpack on BG2:EE as well, when asked (ADR-0091); EET with nothing for BG:EE runs |
| #212 | approved, CI running | the components WeiDU would refuse said in the wizard before installing (ADR-0092) |
| #213 | in review | the window no longer closes at once with a job in the background after a dialog closes (ADR-0097) - a defect already in 4.4.0 |

## Draft of the section

```markdown
## [4.5.0] - 2026-12-??

A single game other than BG:EE installs from the wizard again (4.4.0 stopped
at once), and an EET install with nothing for BG:EE runs. What a mod needs is
read in full, "A or B" included; the wizard says before installing which
components WeiDU would refuse, and why, and what the games' patch 2.7 breaks
in the interface mods of your plan. The EE Fixpack can go on BG2:EE as well.
Mods that krion64's scan does not cover are checked by their repository's
tags, and a file downloaded off GitHub that changed on its site is said. IEX
is recognised. The window no longer closes at once when a dialog closes with
a job still running. Nothing here has been tried on a real EET install yet:
docs/GUIDA-TEST-REALE.md says what to check.

### Added
- #198: "Newer tags, for mods krion64's scan does not cover"; "A file
  downloaded off GitHub that changed on its site is said" (ADR-0083)
- #210: "The EE Fixpack on BG2:EE as well" (ADR-0091)
- #201: "IEX is recognised" (ADR-0088); "Credits"
- #200: "What the games' patch breaks is said before installing" (ADR-0087)
- #195: "What a mod needs is read in full"; "`--resolve-conflicts` moves a
  refused component where it is accepted" - a change of behaviour, named as
  such; "'A or B' orders the plan"
- #212: the components WeiDU would refuse, said in the wizard before
  installing (ADR-0092) - its entry as the pull request writes it
- #196, #206, #209: research and a selection for EET 2.7 (docs only)

### Changed
- #194: "The games' patch, 2.6 or 2.7, is read" (ADR-0026, amendment)
- #201: the source archive leaves the tests out

### Fixed
- #207: "BG2:EE alone can be installed from the wizard" - first, the reason
  for the release
- #210: "An EET install with nothing for BG:EE runs"
- #213: the window no longer closes at once with a job in the background
  after a dialog closes (ADR-0097) - already in 4.4.0, and said so
- #211: "Choosing SCS's AI before the download no longer ticks 'Ammo Removal'"
- #208: "The mods page can be read at the size the wizard opens at"
- #201: "An install with IEX in it can be resumed"
- #195: "What happens to a refused component is said as it is"
- #194: "An answer kept for a mod's question is not given to another one";
  "A release's source code is not taken when it has a package of the mod"
- #198: "A check of a mod's tags or site never fails the mod"
- #202: "The diagnostic report says which component failed"
```

## Before the release pull request

- Write the section from main's [Unreleased], not from here, keeping every
  entry's text as its pull request wrote it; delete this file in the same
  pull request.
- Check `git merge-tree --write-tree` against the open pull requests, and
  that no entry is added at the end of a section.
- The intro must say only what is measured: "EET installs" only if someone
  tried it; patch 2.7's breakages are read in the mods' files, not tried in
  a game (#200 says so).
