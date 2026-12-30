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
  `alternatives`, a move's `where`), with no `SCHEMA_VERSION` change. #198,
  #200, #201, #202 and #206 touch no schema and no flag.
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

| Pull request | State on 2026-12-30 14:20 UTC | What |
|---|---|---|
| #194, #196 | in main | patch 2.6/2.7 read, answers, sources give way; graphics research |
| #202 | in main (c3ce907) | the diagnostic report's component numbers |
| #201 credits/iex | in main (4d52c8d) | IEX recognised, never taken for EEex; credits (ADR-0088) |
| #198 updates-beyond-scan | in main (d22ea56) | tags beyond krion64's scan; a file changed on its site (ADR-0083) |
| #207 fix/bg2ee-alone | open | a single game but BG:EE installs from the wizard |
| #200 plan/patch-27-ui | open | what patch 2.7 breaks is said before installing (ADR-0087) |
| #206 ricerca/grafica-interfacce | open | docs: which interface for EET (research) |
| #195 plan/compound-predicates | open | REQUIRE_PREDICATE read in full (ADR-0082) |
| gui/refused-components (ADR-0092) | branch, carries #195's entries | the wizard says what WeiDU leaves out |
| fix/krion-rd-position | not on the remote yet; comes after #195 | - |

## Draft of the section

```markdown
## [4.5.0] - 2026-12-??

A single game other than BG:EE installs from the wizard again (4.4.0 stopped
at once). What a mod needs is read in full, "A or B" included, and the wizard
says before installing which components WeiDU will leave out, and why, and
what the games' patch 2.7 breaks in the interface mods of your plan. Mods
that krion64's scan does not cover are checked by their repository's tags,
and a file downloaded off GitHub that changed on its site is said. IEX is
recognised. Nothing here has been tried on a real EET install yet:
docs/GUIDA-TEST-REALE.md says what to check.

### Added
- #198: "Newer tags, for mods krion64's scan does not cover"; "A file
  downloaded off GitHub that changed on its site is said" (ADR-0083)
- #201: "IEX is recognised" (ADR-0088); "Credits"
- #200: "What the games' patch breaks is said before installing" (ADR-0087)
- #195 / gui/refused-components: "What a mod needs is read in full";
  "The wizard says what WeiDU will leave out, before installing" (ADR-0092);
  "A component its author does not offer with what you chose is warned of";
  "An install that left components out says so"; "'A or B' orders the plan"
- #196, #206: the research on graphics mods and interfaces (docs only)

### Changed
- #194: "The games' patch, 2.6 or 2.7, is read" (ADR-0026, amendment)
- #195: "`--resolve-conflicts` moves a refused component where it is
  accepted" - named as a change of behaviour; "What happens to a refused
  component is said as it is"
- #201: the source archive leaves the tests out

### Fixed
- #207: "BG2:EE alone can be installed from the wizard" - first, the reason
  for the release
- #201: "An install with IEX in it can be resumed"
- #194: "An answer kept for a mod's question is not given to another one";
  "A release's source code is not taken when it has a package of the mod"
- #198: "A check of a mod's tags or site never fails the mod"
- #202: "The diagnostic report says which component failed"
- fix/krion-rd-position: to be written when the branch exists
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
