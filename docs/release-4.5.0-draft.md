# DRAFT - release 4.5.0 (not a release; not to be merged as it is)

Text for the CHANGELOG's `## [4.5.0]` section, to be written when the pull
requests below are in main. The release is the merge of the release pull
request, and its notes are that section (tools/release_plan.py reads the
newest one), so the section is written last, from main, and this file is
deleted in the same pull request.

## The number: 4.5.0, a MINOR

The CHANGELOG's SemVer counts the CLI's flags and the JSON report schemas as
the public surface.

- No flag is removed or renamed.
- No schema field is removed or made required. #195 and
  gui/refused-components only add optional fields to
  `conflicts-v1.schema.json` and `resolution-v1.schema.json` (`rule_origin`,
  `alternatives`, a move's `where`), with no `SCHEMA_VERSION` change.
- New features are added (choices of "A or B", refused components said
  before installing), so this is not a PATCH.

Hence 4.5.0. One change of behaviour to name in the notes:
`--resolve-conflicts` now moves a refused component instead of removing it.
The flag is the same, and so is its schema, so it is not breaking, but a
script that counted the removals sees fewer.

## What it carries

| Pull request | State on 2026-12-30 | What |
|---|---|---|
| #202 | in main (c3ce907) | the diagnostic report's component numbers |
| #207 fix/bg2ee-alone | open | a single game but BG:EE installs from the wizard |
| #195 plan/compound-predicates | open | REQUIRE_PREDICATE read in full (ADR-0082) |
| gui/refused-components (ADR-0092) | branch, includes #195's entries | the wizard says what WeiDU leaves out |
| fix/krion-rd-position | **not on the remote yet** | - |
| already in [Unreleased] | in main | #194 (patch 2.6/2.7, answers, sources), #196 (research) |
| #198 updates-beyond-scan | open, under review | tags beyond krion64's scan (ADR-0083) - in only if merged first |

## Draft of the section

```markdown
## [4.5.0] - 2026-12-??

A single game other than BG:EE installs from the wizard again (4.4.0 stopped
at once); what a mod needs is read in full, "A or B" included, and the wizard
says before installing which components WeiDU will leave out, and why; the
games' patch, 2.6 or 2.7, is read. Nothing here has been tried on a real EET
install yet: docs/GUIDA-TEST-REALE.md says what to check.

### Added
(from #195 and gui/refused-components, as their CHANGELOG entries say -
"What a mod needs is read in full", "The wizard says what WeiDU will leave
out", "A component its author does not offer with what you chose is
warned of", "An install that left components out says so", "'A or B'
orders the plan"; #196's research; #198's two entries if it is in)

### Changed
(#194's patch 2.6/2.7; "`--resolve-conflicts` moves a refused component
where it is accepted" - named as a change of behaviour; "What happens to a
refused component is said as it is")

### Fixed
(#207 "BG2:EE alone can be installed from the wizard" first - the reason for
the release; #194's two; #202; fix/krion-rd-position: to be written when
the branch exists)
```

## Before the release pull request

- Write the section from main's [Unreleased], not from here; delete this
  file in the same pull request.
- Check `git merge-tree --write-tree` against the open pull requests, and
  that no entry is added at the end of a section.
- The intro must say only what is measured: "EET installs" only if someone
  tried it.
