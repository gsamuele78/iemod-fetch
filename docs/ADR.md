# Architecture Decision Records

Format: context → decision → consequences. One record per decision that a future
maintainer would otherwise be tempted to reverse. From ADR-0099 on, two more:

- **Existing solutions looked at**: name, licence, why it is or is not used.
- **How it was verified**: the command and what it answered, and what was not tried.

"ROADMAP F5", "E6" or "2.3" in a record is the one of its day: `docs/archive/ROADMAP-2026.md`.

---

## ADR-0001 — Keep it stdlib-only, but stop being a single file

**Context.** The original is one 683-line script with no dependencies. The
portability is genuinely valuable: it runs on a fresh Windows box next to the
game install with nothing but CPython. But it is untestable as written — network,
filesystem and policy are interleaved in every function.

**Decision.** Keep the zero-runtime-dependency constraint. Split into a package
of small modules with injectable seams (`HttpClient`, `sleep`, `client`) so every
policy decision is unit-testable offline. `pytest` is a *test-time* dependency
only.

**Consequences.** Deployment is a directory instead of a file (or `python -m
zipapp` for a single `.pyz`). In exchange, 170 tests run in ~1 s with no network.
Anyone who insists on one file can `zipapp` it; nobody has to fork it to test it.

---

## ADR-0002 — One name, three jobs: split them

**Context.** The manifest's `tp2` field was used simultaneously as catalogue id,
install directory name, and identity check. Your real data proves those are
different strings: 30 differ by case, 10 differ outright. Fuzzy matching was
introduced to bridge the gap and then leaked into verification, where it made
every check pass (`find_tp2_in_dir` ends in `return True`).

**Decision.** Three separate concepts:

| Job | Source of truth | Matching |
|---|---|---|
| Install directory | the WeiDU log folder, verbatim | none — it *is* the name |
| Catalogue lookup | manifest `tp2` key | exact → explicit alias file → suggestion |
| Identity check | `.tp2` inside the artefact | strict: `<f>.tp2` or `setup-<f>.tp2` |

Fuzzy matching may **propose**; it may never **decide**. Suggestions are printed
and written to the JSON report; applying them requires `--accept-suggestions` or
an `aliases.json` under version control.

**Consequences.** 10 mods need a one-time human decision instead of being
silently mis-installed. `aliases.json` (shipped, 9 entries) reduces that to 1 —
`HPS_PORTRAITS_PROJECT`, which genuinely has no source. Strictness is free: it
identifies 148/148 real mods correctly.

---

## ADR-0003 — Credentials are scoped to an exact host allowlist

**Context.** The token was attached to every request, reaching 9 third-party
hosts (3 over cleartext). Redirect stripping used a substring test that a
lookalike host defeats.

**Decision.** `headers_for(url)` attaches the credential only when the host is
exactly `api.github.com` or `github.com`. Not a suffix test, not a substring
test. On redirect, the credential is dropped for any host outside that set —
including GitHub's own `objects.githubusercontent.com`, which rejects it anyway.
Non-https is refused unless `--allow-http`, and a redirect may never downgrade.

**Amendment (ADR-0005a) — restoring automatic acquisition without the impersonation.**
Removing the device flow removed the convenience along with the problem. Two
providers put it back using credentials the machine already has, minted by
tools the user already trusts: `gh auth token`, and `git credential fill`
against git's configured helper (Git Credential Manager on Windows holds a
GitHub token after any HTTPS push). The credential-helper probe is forced
non-interactive on every channel — `credential.interactive=false`,
`credential.guiPrompt=false`, `GIT_TERMINAL_PROMPT=0`, `GCM_INTERACTIVE=never`
— because a mod download must never trigger an auth prompt, and the value is
accepted only if it matches a GitHub token shape, so a stored username/password
is never sent as a bearer.

*Note (2026-10-23).* GitHub App installation tokens (`ghs_`) became stateless
in 2026: a JWT after the prefix, about 520 characters, with two dots and `-`.
The shape refused them, so such a token in the credential helper was dropped
in silence and the run went anonymous. The shape now takes `ghs_` followed by
three non-empty base64url segments (at least 36 characters after `ghs_`); the classic
shapes are unchanged. Tokens from the environment, `--token-file` and `gh` were
never shape-checked and were not affected - the workflows' `GITHUB_TOKEN`
kept working.

**Consequences.** The three `http://` entries in your manifest now need an
explicit `--allow-http`. That is the correct friction: you should know you are
fetching mods over cleartext.

---

## ADR-0004 — Integrity is the manifest's job; the tool makes it possible and records it

**Context.** Your manifest has no `sha256`, no `release_tag`, no version. Your
WeiDU logs record no versions either. Nothing downstream can verify that today's
download is what was installed last time, and "latest" drifts.

**Decision.** The tool cannot invent trust it doesn't have, so it does three
things instead of pretending:

1. **Honours** optional `sha256`, `release_tag` and `asset` fields when present —
   a pinned download is verified before extraction and rejected on mismatch.
2. **Records** what it actually fetched — sha256, resolved URL, release tag, tp2
   filename — into `Mods/.iemod-fetch-state.json` on every run.
3. **Reports** the same in `--json-report`.

**Consequences.** Run once, commit the state file, and you have a lockfile you
can promote into the manifest as `sha256`/`release_tag`. This is the only path
from "it worked on my machine in September" to a reproducible install. Until you
do that, every run is best-effort and the tool says so rather than implying
otherwise.

---

## ADR-0005 — Resolution never guesses

**Context.** On failure the script mutated repo names and finally installed the
top hit of a GitHub code search — a name anyone can register.

**Decision.** Exact repository, or an honest `MANUAL` with the reason and the
URL. No name mutation, no search fallback, no "first plausible link on the page"
across hosts. Landing-page links must be same-site to be auto-selected.

**Consequences.** More mods land in the manual bucket than before. That number
was always the truth; the old script hid it behind guesses. The manual list is
actionable: reason, URL, target directory, and suggested catalogue entry.

---

## ADR-0006 — Extraction is contained, and never executes anything

**Context.** `extractall()` on both zip and tar with no validation; `.exe`
handled as an archive.

**Decision.** Validate every member before writing (traversal, absolute paths,
symlinks, special files), enforce entry-count / total-size / compression-ratio
ceilings, use `filter="data"` for tar, and re-audit the extracted tree for
escaping symlinks. A `.exe` is never run — it is only *read* by `7z`/`unar`, and
only when `--allow-exe` is given. A missing unpacker is an explicit error naming
the package to install, never a silent skip.

**Consequences.** Some exotic archives will be refused rather than extracted. A
refusal you can read beats a traversal you cannot see.

---

## ADR-0007 — The destination directory is never deleted

**Context.** `shutil.rmtree(mod_dest_dir, ignore_errors=True)` ran on every error
path, including for directories the script had not created.

**Decision.** Extract to `Mods/.staging/<folder>-<uuid>/`, verify the strict
`.tp2` is present, and only then move into place. An existing destination is a
`CONFLICT` unless `--force`; `--force` *moves* it to
`Mods/.backup/<folder>.<timestamp>`. Failure at any stage leaves the destination
byte-for-byte unchanged.

**Consequences.** `.backup/` accumulates and is yours to prune. Disk cost is
bounded and recoverable; deleted hand-edits are not.

---

## ADR-0008 — Release discovery scoped to trusted owners

**Status.** Accepted; amends ADR-0005 ("resolution never guesses").

**Context.** 38 of the 148 catalogue entries have no `github` field, and the
supplied manifest contains stale pointers — five entries name
`SpellholdStudios`, the account Spellhold Studios abandoned in 2022 when its
owner disappeared, whose mods now live in `Spellhold-Studios`. Every one of
these lands in the manual bucket, which is correct but not helpful.

ADR-0005 removed the legacy global search
(`api.github.com/search/repositories?q=<name>+in:name` → install `items[0]`).
The objection to it was never "searching"; it was the **trust boundary**: the
search space was the whole of GitHub, a namespace anyone can register in, and
the top hit was installed with nothing standing between it and the game
directory.

**Decision.** Add discovery with a different boundary and a gate.

* **Bounded search space.** An explicit owner allowlist, defaulting to the
  shipped modding houses plus every owner the manifest already depends on. An
  owner your catalogue already trusts is one you have already accepted;
  `--trusted-owners` replaces the list, `--trusted-owner` extends it.
* **A hit is a candidate, not a decision.** The artefact still has to contain
  `<folder>.tp2` or `setup-<folder>.tp2` to be installed. A wrong repository
  inside a right owner fails verification and is reported — asserted by
  `test_a_discovered_repo_with_the_wrong_tp2_is_not_installed`.
* **Catalogue always wins.** Discovery runs only after the manifest entry fails
  to resolve; a working entry never triggers an index build.
* **A guess becomes a fact.** Every discovered source is printed under
  "DISCOVERED SOURCES" as a ready-to-paste `"github"` value and recorded in the
  JSON report, so the next run is deterministic.
* **Bounded cost.** Owner listings are paginated and cached to disk for 24 h —
  roughly one API call per owner, against 148 per-mod calls.

**Consequences.** Mods whose catalogue entry rotted become installable again
without hand-editing, and the SHS migration resolves itself. The residual risk
is a compromised trusted owner, or a fork inside a trusted owner carrying a
matching `.tp2` — forks and archived repos are ranked down, and the answer to
both is pinning (ADR-0004): once discovered, pin the sha256 and the question
stops being reopened. `--no-discovery` restores strict ADR-0005 behaviour.

This is the one place where the tool searches rather than looks up, so the
default is loud: it says what it found, why, and what to write down.

---

## ADR-0009 — Supplementary catalogues

**Status.** Accepted; extends ADR-0008.

**Context.** `mod_downloads.json` gives one URL per mod and no integrity or
health metadata. 41 of the 148 entries had no resolvable repository, and one
WeiDU folder had no catalogue entry at all.

The community maintains far richer databases. The La Couronne de Cuivre list
(<https://github.com/RiwsPy/lcc-docs>, MIT, descended from FreddyGwendo's and
JohnBob's lists) publishes `db/mods.json`: ~2,100 WeiDU mods with tp2 name,
every known download URL, a maintenance status and a 0/1/2 quality rating, all
CI-validated against a pydantic schema. Measured against the supplied data it
covers **142 of the 148** installed mods.

**Decision.** Accept a supplementary catalogue as a *second* source of
resolution and as a source of advisories — never as an authority.

* **Order.** Manifest entry → supplementary catalogue → trusted-owner discovery
  → manual. Curated data outranks name similarity; the manifest outranks both.
* **Same gate.** A catalogue hit is a candidate. The archive still has to
  contain `<folder>.tp2`. `Vampire_World` resolves to
  `Spellhold-Studios/Miscellaneous`, a collection repository — exactly the case
  the gate exists for.
* **Advisories, not vetoes.** `safe` and `status` become warnings in the run
  report. The catalogue's opinion that a mod is beta or obsolete is worth
  surfacing; it is not grounds for refusing to fetch something you asked for.
* **Never bundled, never auto-fetched.** It is third-party data with its own
  licence and cadence. You pass `--catalogue PATH`. Only a 16-entry sample is
  vendored, as a test fixture, with attribution.
* **Prefer baking it in.** `tools/enrich_from_lcc.py` writes the resolved
  repositories into the manifest with provenance in `notes`, so the lookup
  happens once and ends up in a reviewable diff.

**Correction (measured after the fact).** An earlier reading of this data
concluded the catalogue held no direct download URLs. That was wrong: it holds
**269 across 262 mods** (~12%), which its own model flags as `is_direct_archive`
and its page renders with a padlock. The zero was an artefact of looking only at
the 142 mods in one install, none of which happened to have one but `vampire_world`.
Resolution order inside a catalogue entry is therefore: **direct archive URL →
repository → landing page**. A direct URL needs no API call and leaves no doubt
about which asset is meant. `vampire_world` is the case that proves it: its
repository is `Spellhold-Studios/Miscellaneous`, a collection whose release
assets are other mods, while the catalogue's direct link points straight at
`Vampire_world_mod_v.0.56_EET.zip`.

**Consequences.** Entries needing a landing-page scrape drop from 41 to 26 on
the supplied data, and a mod absent from the manifest entirely becomes
resolvable. The 21 WeaselMods entries stay — WeaselMods self-hosts and is not
on GitHub, which no catalogue can change. A stale catalogue can point at a dead
repository; that fails resolution and falls through to discovery, which is the
same path as any other rotted URL.

---

## ADR-0010 — Health advisories are printed, and judged per game

**Status.** Accepted; extends ADR-0009.

**Context.** Two questions about the catalogue metadata: should a mod's
obsolete/problem status be shown even when the download succeeds, and can the
`games` tags catch mods that do not belong in an EET build?

Measuring first. Across the 148 installed mods the catalogue lists 322 URLs:
116 GitHub repository or release pages, 206 forum and landing pages, and
**zero direct archive links**. That settles what a catalogue is good for — see
the consequences below.

**Decision.**

* **Advisories are printed, not filed.** A health warning appears indented
  under the mod as it is installed, and again in a `MOD HEALTH WARNINGS` block
  at the end. Previously they were warnings in the JSON report, which is where
  you look after something has gone wrong rather than before.
* **They never block.** The catalogue's opinion that a mod is beta or
  "may cause problems" is information; it is not grounds for refusing to fetch
  something you asked for. Only verification failures stop an install.
* **Compatibility is judged per log, never globally.** Each WeiDU log gets its
  own game. EET is inferred from the log itself (a log that installs the `eet`
  mod is an EET install); anything else stays unknown unless you write
  `-w WeiDUBGEE.log:BGEE`. An unknown game produces **no** warnings.

That last point is the whole reason this is per-log. `bg1ub` is tagged
BG/Tutu/BGT/BGEE/SoD and not EET — but it lives in the BGEE log, where it is
entirely correct. A global EET check would have flagged it, and one confident
false positive on a 148-mod install teaches you to ignore the other twelve.
Judged per log, the supplied data yields exactly two real flags:
`BloodiedStingsOfBarovia` (BG2EE only) and `impasylum` (BG2/BGT only).

**Consequences.** Thirteen of the 148 mods now carry a visible warning. The
catalogue's `games` list can lag reality — a mod may work under EET before the
list says so — so these are advisories, not verdicts, and they say which
catalogue said it. `conflicts` data exists in the schema but is sparse (zero
records touch this install), so it is captured and exposed but not yet
surfaced as a warning; promoting it would mean promising a completeness the
data does not have.

---

## ADR-0011 — A navigation link is not a download

**Status.** Accepted. Written after the first real run.

**Context.** Twenty mods — every WeaselMods entry in the install — downloaded the
same file. `SotSC`, `TotDG`, `Innershade`, `ISNF`, `Ooze`, `Yvette`, `VerrBG2`,
`Foundling`, `GAHESH`, `WhinHill`, `Bristlelick` and the rest all resolved to
`downloads.weaselmods.net/download/alabaster-sands/`.

The cause was arithmetic. A link matching `/download/…/` scored 20 for looking
download-ish. On a site whose sidebar lists every mod it hosts, twenty links
scored 20, no link scored more, and the sort is stable — so the alphabetically
first entry won, for every mod on the site. This is legacy defect L12 wearing a
different hat: the tool guessed, and guessed consistently wrong.

**Decision.**

* **A minimum score to be used unattended.** `_MIN_LINK_SCORE = 40`, deliberately
  above the 20 that "looks download-ish" earns. A `wpdmdl=` link scores 90, a
  `do=download` link 80, a direct archive 100. A bare nav entry cannot clear the
  bar on its own.
* **Sibling pages are rejected outright.** `/download/alabaster-sands/` reached
  from `/download/shades-of-the-sword-coast/` shares a parent and differs in the
  last segment: it is another entry in the same listing, so it is another mod.
  This holds even when the sibling is a real `.zip` — another mod's archive is
  still another mod's archive.
* **A link carrying this page's own slug is preferred** (+30).
* **Forum interstitials are unwrapped.** `…/leaving?target=<url>` yields its
  target rather than the wrapper page.
* **Nothing is better than something wrong.** When no link clears the bar the
  mod is reported, with an explanation and an instruction to pin the URL.

**Consequences.** Some pages that previously "resolved" now report instead. That
number was always the truth. The alternative is twenty copies of the wrong mod
installed under twenty right names — the failure mode this whole rewrite exists
to prevent.

---

## ADR-0012 — The mod's own .tp2 is the authority

**Status.** Accepted; supersedes part of AUDIT.md and amends ADR-0004 and ADR-0010.

**Context.** `AUDIT.md` states that this install "cannot be reproduced from these
files", because no WeiDU log line carries a version and the manifest pins
nothing. That was true of the two input files and wrong as a conclusion: a
WeiDU mod declares its own version, and after installing we are holding it.

```
VERSION ~v9.2.1~
REQUIRE_PREDICATE GAME_IS ~bgee sod bg2ee eet~ @2
```

**Decision.** After a successful install, read the mod's `.tp2` (`iemod_fetch/tp2.py`)
and use what it says over what anything else guessed:

* **Version.** Recorded in the state file and shown in the report, preferred over
  the GitHub release tag. Mods fetched from a forum page — which have no tag at
  all — now have a recorded version for the first time.
* **Compatibility.** `GAME_IS` / `GAME_INCLUDES` / `ENGINE_IS` is what the mod
  itself requires, so it settles disagreements with the catalogue: it withdraws a
  false alarm (the catalogue's `games` list lags reality) or raises a
  better-founded one. A tp2 that declares nothing has no opinion — silence means
  "installs anywhere", never "incompatible".
* **Names.** The catalogue's `tp2` field is the mod's real tp2 name, which is how
  `Reflections` (WeiDU log) is matched to `Reflections_of_Destiny.tp2` (archive)
  with no manual configuration. Values that are plainly display names — "NSC
  Portraits" — are rejected: a tp2 has no spaces.

When a mod is accepted under a name other than the WeiDU folder, it is installed
under the name the **archive** uses, because that is what WeiDU requires, and the
rename is reported.

**Consequences.** `expect_tp2` remains in the manifest as an explicit override for
cases no catalogue knows, but is rarely needed. The parsing follows
`scripts/manager/tp2.py` in lcc-docs (MIT); its `GAME_IS` exclusion is anchored
with `.*` under DOTALL, so a single `? 1 : 0` anywhere in a file suppresses every
match in it — re-implemented here with the exclusion restricted to the adjacent
idiom, and a test pinning that.

---

## ADR-0013 — Checking the install, not just fetching it

**Status.** Accepted.

**Context.** The tool answered "can I obtain these mods?" but not "is this
install sound?" — and `WeiDU.log` already contains everything needed to answer
the second question offline: every component, in install order.

Two data sources exist for the rules:

* **The mods themselves.** A Project Infinity `[Metadata]` ini carries
  `Before=` / `After=` lists of tp2 names (`modmeta.py`). A mod shipping one
  needs no external data at all.
* **Community rule sets** in the BigWorldSetup-Next-Generation shape —
  `order.json`, `incompatibilities.json`, `dependencies.json`, ~850 rules,
  themselves largely harvested from those ini files. Syntax:
  `modA(-):modB(100)|modC(1,2)` with a direction and a severity, where `(-)`
  means any component.

**Decision.** Add a checker (`rules.py`) that reports and changes nothing.

* **One log is one game install.** Two logs — an EET game and a BGEE game — are
  never merged before checking. Merging them compared positions across separate
  installs and invented order violations that cannot exist; the first run
  against the real data produced two such false alarms.
* **Errors and warnings stay distinct.** A missing dependency or a known
  conflict is an error and sets a non-zero exit; an ordering rule is a warning,
  because ordering advice is heuristic and a knowingly unusual order is a
  legitimate choice.
* **An unparseable component list widens the rule** rather than dropping it. One
  real entry reads `(3183.4.1)`; a rule that is hard to read is not a rule that
  should be ignored.
* **`--check-only` touches no network at all** — logs plus rules, nothing else.
  It is the fast pre-flight before a long fetch, and it works on a machine with
  no connectivity.

**Consequences.** Against the supplied logs this finds 6 errors and 12 warnings,
including two the manifest could never have surfaced: `eet` is installed without
`EET_end` (EET installs in two parts), and `TDDz` is installed without `TDD`.
The rule sets are third-party data with their own cadence and are neither
bundled nor fetched — you pass `--rules`. Nothing is reordered or uninstalled:
WeiDU order is the user's to change, and a tool that silently rewrote an install
order would be far more dangerous than one that points at it.

---

## ADR-0014 — Rules go stale; say so rather than pretending otherwise

**Status.** Accepted; amends ADR-0013.

**Context.** A community rule set is a snapshot. If a mod author fixes a conflict
and ships a new version, the rule stays and the checker starts crying wolf. The
rule files carry no version qualifier — their keys are `rule`, `direction`,
`severity`, `description`, `translations` and occasionally `source_url` — so a
rule cannot say "fixed in v5.1". Left alone this decays into noise, and a
checker people learn to ignore is worse than no checker.

**Decision.** Four mechanisms, in descending order of reliability.

1. **A mod's own `[Metadata]` ini wins on ordering.** It travels inside the
   version you downloaded, so it cannot be stale about itself: a developer who
   fixes an ordering problem and updates the ini ships the correction with the
   next release. Community *ordering* rules for a mod that carries its own ini
   are dropped. This is the only genuinely self-updating channel — and it covers
   ordering only, because the PI ini format expresses `Before`/`After` and
   nothing about conflicts.

2. **Version-baseline staleness.** The rules' companion mod database records the
   version each mod was at when the rules were written; the installed mod
   declares its own version in its `.tp2` (ADR-0012). When the installed version
   is **newer** than the baseline, the finding is reported but **not counted** —
   it cannot gate an exit code — and is labelled with both versions and told to
   check the changelog. On the supplied install this correctly withholds two
   findings about `HiddenGameplayOptions` (v5.2 installed, rules written against
   5.0).

3. **Recorded verifications.** `--suppress` takes a JSON file of rules you have
   checked, each with a reason, a date, and optionally a `verified_version` that
   only takes effect once you are actually on the fixed release. Reviewable in a
   diff, like `aliases.json` and `corrections.json`.

4. **Visible age.** The rule set's own date is printed, and past 180 days it says
   so.

**Consequences.** Some real problems will be withheld because the mod moved on
without the rule being wrong. That is the correct trade: a false "not counted"
costs a line of output, a false error costs the user's trust in every other
finding. Version comparison refuses to rank pairs it cannot (`vEAOB.9` against
`Alpha 3`), and an unrankable pair never claims staleness.

**Deliberately not done.** Parsing a mod's readme or changelog for "fixed the
conflict with X". That is free prose; extracting a compatibility claim from it
would be exactly the guessing this project exists to remove. The tool points at
the mod and the two versions and lets a human read one changelog.

---

## ADR-0015 — Two rule sources, and where an unreleased build sits

**Status.** Accepted; extends ADR-0013 and ADR-0014.

**Context.** A second community data set exists (krion64.github.io): 814 per-mod
JSON files carrying `conflicts` and `dependencies` inline, ~1,020 conflict and
135 dependency entries, plus an `ord` install-order category and a version per
mod. It overlaps BigWorldSetup-Next-Generation but is not a duplicate of it.

Run against the supplied install the two disagree instructively. BWS-NG raises
18 findings; krion64 raises **none** by default. Neither is broken: BWS-NG rules
mostly say `(-)` — *any* component of mod A conflicts with *any* of mod B —
while krion64 names exact components (`#1500 #1510`). The precise rules correctly
decline to fire because those particular components are not installed. Coarse
rules catch more and cry wolf more; precise rules do the opposite.

**Decision.**

* **Load both, auto-detecting the shape.** `--rules` accepts either a rule-list
  file or a directory of per-mod records; the format is detected per file.
* **Optional integrations are off by default.** krion64 marks 96 dependencies
  `soft` — "Alternate portraits for X" is an enhancement, not a prerequisite.
  Eleven of those buried the one real missing prerequisite in the first run, so
  they need `--include-optional`.
* **An order-sensitive pair with no direction is counted, not guessed.** 375
  entries say two mods are order-sensitive without recording which way round.
  The count is reported; a direction is never invented.
* **`evidenceLevel` is carried into the message** so `mechanism-verified` reads
  differently from an unsourced claim.

**Version ordering for unreleased builds.** A repository that publishes no
release is fetched as a snapshot of its default branch, and the branch name is
recorded as the version (ADR-0011). The ordering is

    branch snapshot  <  alpha  <  beta  <  rc  <  a numbered release

This is a *stability* order, not a chronological one — `master` is usually newer
code than the last tag. Ranking it lowest is deliberate and conservative: under
ADR-0014 a newer installed version withholds a finding as possibly stale, so
treating a snapshot as "newer" would silently suppress real conflicts. A
snapshot never suppresses anything.

**Consequences.** Running both sources gives coarse coverage plus precise
detail, and their disagreements are visible rather than averaged away. Neither
is bundled; you pass the paths.

---

## ADR-0016 — Keeping conflict and install-order data current: BWS-NG rules, krion64 evidence

**Status**: accepted
**Date**: 2026-09-09

### Context

Two community databases describe the same problem space and neither is a superset
of the other.

**BWS-NG** (`Selphira/BigWorldSetup-Next-Generation`, `data/rules/*.json`) is a
*curated rule set*: 851 pairwise statements in one grammar —
`order.json` (`direction: before|after`), `incompatibilities.json`,
`dependencies.json`. Its strength is that a rule is a decision somebody made and
can be argued with. Its weakness is that a rule carries no version qualifier, so
it cannot say "true before v5.1, fixed since", and nothing in the file records
when it was last looked at.

**krion64** (`krion64/krion64.github.io`, `data/mods/*.json`) is an *evidence
database*: 814 mod records, 1,020 conflicts, 135 dependencies, each conflict
carrying `severity`, `reason`, `source`, `evidenceLevel`
(`mechanism-verified` / `speculative`), the affected component numbers
(`myComps` / `theirComps`), and often a date. It also carries the install-order
skeleton the rules do not: 26 ordered categories in `data/categories.json` plus a
per-mod `c` (category) and `ord` (position within it).

Its README states how it is built: six sources merged — the `install-EET-4`
guide (~3,400 component entries), the EET Mod Install Order Guide sheet,
real `WeiDU.log` files, k4thos's EET compatibility list, Endarire's Infinity
Insanity guide, and `EE-Mod-Setup`'s 168 component conflict rules and 105
dependency rules lifted from the EET `Game.ini`. On top of that sit its
`scripts/`: `tp2_to_modjson.py` and `scan_subcomponents.py` derive components
from the tp2 itself, `scan_versions.py` tracks versions, and
`audit_tp2_drift.py` / `drift_scan_all.py` re-read each mod's extracted tp2 and
flag every component whose name has moved since the record was written.

That last mechanism is the important one, and it is the honest answer to "how
does anyone keep this current?". Nobody re-reads 1,020 conflicts by hand. What
you *can* automate is detecting that a rule's subject has changed underneath it.

### Decision

Use both, in the roles each is actually good at, and never merge them into one
undifferentiated blob.

1. **BWS-NG is the constraint source.** Its `direction`ed order rules are what
   the planner turns into edges. They are terse, unambiguous, and already in a
   grammar the solver can consume.
2. **krion64 is the ordering skeleton and the second opinion.** Its
   `categories.json` + `c`/`ord` supply the *global* reference order that BWS-NG
   has no equivalent for — pairwise rules can only say "A before B", never
   "engine mods before tweaks before tactical". Its conflicts load through the
   same `RuleSet` as a second rule source (ADR-0015), with `evidenceLevel:
   speculative` and soft dependencies demoted so they advise rather than block.
3. **Drift, not age, decides whether a rule is still true.** `--mod-db` already
   records the version each rule was written against; `tp2.py` already reads the
   version and component list out of the installed mod. A rule whose subject has
   moved on gets `stale_risk` and stops blocking. This is the same idea as
   krion's `audit_tp2_drift.py`, applied at check time to the mods the operator
   actually has rather than at build time to a maintainer's extraction tree.
4. **A developer's own metadata outranks both.** `.iemod` / `.ini` `Before` and
   `After` come from the person who fixed the incompatibility, so
   `add_metadata_order()` folds them into the same `RuleSet`. When a mod ships
   ordering metadata, third-party rules about it are the older claim.
5. **Suppressions are the escape hatch of last resort**, and they are a file the
   operator writes and dates, not a flag.

### Consequences

* No single upstream has to be right. A rule that only BWS-NG knows still
  constrains the plan; a conflict that only krion knows still warns.
* The refresh procedure is "git pull both repositories" — neither is vendored,
  both are passed by path. Rules are data, never code.
* What this does **not** give you: a guarantee that a rule is current. A conflict
  quietly fixed in a mod that changed neither its version nor its component names
  is undetectable by any of the above, and will keep warning until somebody
  updates the upstream or writes a suppression. Saying otherwise would be a lie
  about what automated drift detection can see.

### Amendment (2026-12-31): a record's version is not the rule's

Point 3 took the version in a BWS-NG record for the one its rules were written
against. It is the one BWS-NG knows today. Between 4af413f (24 December) and
e96985e (30 December) the record of Infinity UI++ went from 1.4 to 1.42, and its
rule against Hidden Gameplay Options stayed the same to the letter: what was
"may be out of date" on one day counted in full on the next, with nothing
learned about the rule. A copy newer than the record is still one BWS-NG has
not seen, so `stale_risk` stays as it is; its absence says nothing of the rule.

### Amendment (2026-12-22): the rules moved into the mod records

**Context.** BWS-NG 1.0.0-beta (d9771e5, 2026-12-13) keeps `data/rules/*.json`
for hand-written rules only (at 473044d: 3 order, 210 incompatibility, 138
dependency) and states the rest in each mod's record, `data/mods/<id>.json`
under `rules.{order,incompatibilities,dependencies}`, generated from the mod's
tp2 and ini (1,625 entries). BWS-NG loads both. We loaded only the files, so
the nightly community-data run failed on the rule count (351, floor 400).

**Decision.** A directory named `rules` with a `mods` directory beside it is
read with those records' `rules`, which is BWS-NG's own definition of its rule
set; `--rules`, the data cache and the guard need no new path. The notation is
read as BWS-NG's `core/RuleExpression.py` reads it: `|` any, `&` all, `mode:
all` every listed component, `optional`, a conflict of N sides as each pair, a
component never against itself. The rule files' rules are kept as written (a
finding's id hashes its two sides, and a saved decision names it); a record's
equal statement of a conflict is dropped, and every record conflict is turned
by its two sides alone (or as a rule file states the same mods), so that two
statements are one finding. The id of a finding from a record (conflict, order
or dependency) takes no file name: a decision saved on it survives a renamed
record or a new one stating the same conflict. A record order finding's id is
the same for `A before B` and `B after A`. Within one mod the sides' key cannot
say who goes first, so the id takes the first side's components, the remedy
names them, and each broken order is a violation of its own (10 such rules at
473044d). An id can still move when upstream states a pair over other
components. Warnings: an unknown section; an unreadable record; a record with
no known section and no `tp2`; a `severity` that is not a text; an order rule's
`direction` that is neither `before` nor `after`. A digit run after a dot
(`3183.4.1`) is a choice inside a component, not a component. The floor of the
workflow is unchanged.

**Consequences.**
* The ids of 4.2.0's findings within one mod change, and with them their option
  ids; the violation's text changes too, and `ignored_order` holds it. A saved
  `accept`, `choose` or ignored row on one is made again, once. No match on the
  old text: "X should be installed before X" would ignore every broken order of
  the mod.
* 2,308 rules at 473044d (515 order, 458 incompatibility, 1,335 dependency,
  654 of them optional), 0 unparsed. On the operator's WeiDU.log in
  `tests/data` findings go from 19 to 28: 6 missing dependencies and 3 order
  warnings more. The six come from ArtisansKitpack's records
  (version 4.8); the log installed those components without the prerequisite,
  so it is most likely an older copy - not verified.
* `rules_checked` counts expanded rules, not upstream entries.
* BWS-NG's `implicit_order` of a dependency is still not used by the planner.

---

## ADR-0017 — Rewriting the WeiDU logs as an install plan

**Status**: accepted
**Date**: 2026-09-09

### Context

Checking reports 19 order violations across an install of 796 components. A
report is not an answer to "so what order *should* I use?", and hand-sorting 146
mods against 851 rules is not work a person should do.

### Decision

`--plan-order DIR` re-sorts the components already in the logs and writes a fresh
`WeiDU.log` + `WeiDU-BGEE.log` pair, with these boundaries:

* **Rules are constraints, the catalogue is a preference.** Kahn's algorithm over
  the order-rule edges, ties broken by krion's `(category rank, ord)`. The result
  is the closest thing to the reference order that satisfies every rule — not the
  reference order with rules applied afterwards.
* **A dependency is not an ordering constraint.** BWS-NG records both
  `EET: EET_end` and `EET_end: EET`; read as ordering that is a cycle, and the
  first implementation duly pushed the EET core to the end of the install. Only
  `order` rules become edges. Dependencies are checked, never sorted on.
* **The tp2, not the folder, is a mod's identity.** `eet\EET.TP2` and
  `eet\EET_end\EET_end.tp2` share a folder and sit at opposite ends of the
  install. Keying by folder made every `EET_end` rule silently match nothing.
* **Nothing is invented, dropped, or reworded.** Output lines are input lines,
  reordered. A test asserts the multiset of 796 lines is identical.
* **An unknown mod keeps its place**, inheriting the priority of the last ranked
  mod before it, instead of being swept to the end.
* **The phase is not changed silently.** Moving a mod between the two logs
  changes which game it installs onto. It is reported; `--reassign-phase` acts.
* **An incompatibility is not resolved.** Reordering does not change which mods
  are present. Which one to lose is the operator's decision.
* **The output is checked against the rules it claims to satisfy**, and reports
  `NOT COMPLIANT` with the surviving findings when the rules contradict
  themselves, rather than shipping a file with a compliance claim on it.

### Consequences

* On the real install: 6 mods out of place, 0 cycles, plan verified against 132
  constraints; 4 incompatibilities and 1 missing prerequisite reported as things
  reordering cannot fix.
* **A rewritten log is an install plan for a FRESH install**, consumable by
  mod_installer or Project Infinity. WeiDU installs in file order, so an already
  installed game has to be reinstalled for the new order to mean anything.
  The tool says this in its own output; it is the single most important caveat.
* Ordering is at mod granularity, as Project Infinity's sorting order is. A rule
  that constrains one component of a mod against another component of the same
  mod cannot be expressed by reordering and is reported instead.

---

## ADR-0018 — Component-level conflict reporting

**Status**: accepted
**Date**: 2026-09-09

### Context

Ordering answers "in what sequence". It does not answer the question that
follows: *which component of which mod fights which component of which other mod
— or of itself — and what is the smallest thing I can change?*

The raw material is there. BWS-NG writes `cdtweaks(1251,1252):cdtweaks(1257)`.
krion64 records `myComps` / `theirComps` per conflict, grades each claim
`mechanism-verified` or `speculative`, names its `source`, and carries 58 per-mod
known issues (`ki`) that no pairwise rule can express — a 256-entry `SPLSTATE.IDS`
limit, an EEex build tied to an engine version, two `cdtweaks` components that
cost frame rate under EEex. None of that was reaching the operator: the checker
flattened `evidenceLevel` into a prose string, ignored `advisories` and `ki`
entirely, and reported findings as "mod A and mod B are incompatible".

### Decision

A separate `conflicts.py` builds a component-level report from the same
violations, with four rules of its own.

1. **Report the component intersection, not the rule.** A rule's component list
   is a claim about a version of the mod; what matters is which of those
   components you installed. On the real install, 84 (mod-pair, install) pairs
   carry a conflict rule and 79 are clear once intersected. A report that fired
   on all of them would be worse than none.
2. **Name the components, using the operator's own log.** WeiDU already writes
   `// Allow Thieving in Heavy Armor` next to `#2100`. That is a better source
   than any catalogue: it describes *their* install, not some version of the mod.
   Catalogue names are the fallback for components a rule names but nobody has.
3. **Keep provenance structured.** `evidence`, `source`, `workaround` and the
   upstream's own severity word are fields on `Rule`, not text folded into a
   message. A `speculative` finding renders as `SPECULATIVE: not verified, judge
   it yourself`. krion's `advisories` channel loads at `note` severity and is
   withheld unless `--show-advisories` is passed: reading it at conflict weight
   would bury the verified findings, and not reading it discards thousands of
   real component-level observations.
4. **Give the narrowest remedy.** "infinity_ui and stratagems are incompatible"
   is not actionable; "deselect stratagems #4115 (alternative: drop infinity_ui)"
   is. Where a rule pins one side to components and condemns the other
   wholesale, the pinned side is always the cheaper fix. Where it pins neither,
   the report says the rules do not narrow it — rather than inventing a
   preference.

Findings the ordering plan already resolves are marked `FIXED by --plan-order`
instead of being listed as outstanding work; on the real install that turns all
46 order findings from complaints into confirmations.

The report also prints how much was examined — rules evaluated, pairs where both
mods are installed, pairs cleared by the component intersection, order-sensitive
pairs upstream never gave a direction for (439 of them). Without those numbers
"no conflicts found" is unfalsifiable: it reads identically whether the install
is clean or the rule set matched nothing.

### Consequences

* On the real 796-component install: 4 incompatibilities, 1 missing prerequisite,
  13 known issues, 46 order findings all fixed by the plan. Every one names the
  exact components and, where upstream recorded it, the forum thread it came from.
* `--conflict-report PATH` writes the whole thing as JSON, including the findings
  the terminal truncates.
* **What it still cannot do**: `translations.en_US` is preferred over
  `description`, but many BWS-NG rules carry only a French `description`. Those
  reasons print in French. Translating them would be inventing content; the
  alternative is showing nothing. Upstream is the place to fix it.
* A rule whose severity upstream never graded defaults to `warning`, never to
  `error`. Blocking an install on an ungraded claim is not a decision this tool
  gets to make.

---

## ADR-0019 — Testing beyond TDD: properties, mutation, and static analysis

**Status**: accepted
**Date**: 2026-09-10

### Context

561 example-based tests, written test-first, and every defect that actually hurt
this project was a case nobody thought to write: a `? 1 : 0` anywhere in a tp2
suppressing every `GAME_IS` match; twenty mods resolving to the same URL because
a nav link scored just high enough; `EET_END.json` sorting before `eet.json` in
ASCII and claiming the EET core's ordering slot.

TDD gives a test for every case you imagined. It cannot give you the one you did
not, and "write more tests" does not change the shape of that limitation.

### Decision

Four techniques added, each aimed at a class of defect examples cannot reach.
`docs/TESTING.md` is the full account; the decisions are:

1. **Property-based testing (Hypothesis) where a law exists.** Not everywhere —
   most functions have no law worth stating. But the safety predicates are
   total, `normalize_key` is idempotent, version comparison is a strict weak
   ordering, and every parser is total over arbitrary text. Those are laws, and
   Hypothesis searches for counterexamples and shrinks them.

   It skips rather than fails when Hypothesis is absent, because ADR-0002
   promises `python3 -m pytest` works with nothing installed.

2. **Architecture contracts (import-linter) as a CI gate.** A layering diagram
   in a document drifts from the code within two refactors. Four contracts
   instead: the core imports nothing from the shell, the runtime imports no
   third-party package, nothing imports the CLI, and the stack holds.

3. **Static analysis as a gate, not a suggestion.** `mypy` (a subset that
   catches bugs rather than missing annotations), `ruff` with an explicitly
   chosen rule set, `bandit` with every skip carrying its reason in-file, and
   `-W error` in pytest so a stdlib `DeprecationWarning` is the earliest
   possible notice that a future Python breaks this.

4. **Mutation testing, nightly, reporting and never gating.** Coverage says a
   line ran; mutation testing says the tests would have noticed if it were
   wrong, which is what coverage is routinely mistaken for. It reports because a
   surviving mutant is a question, not a defect, and sometimes "it does not
   matter" is the right answer.

### Consequences

Turning them on found four defects the same day:

| Found by | Defect |
|---|---|
| Hypothesis, first run | `compare("master","main")` and `compare("main","master")` both returned 1 — `is_newer` true in both directions, so a default-branch rename could mark a rule stale |
| bandit (B202, high) | `extractall` was handed a member list after validation: the names validated and the paths the library resolves were two separate facts |
| bandit (B101) | a manifest invariant was an `assert`, which `python -O` strips |
| import-linter | `catalogues → resolvers` via a function-local import to dodge a cycle — a pure function trapped in an impure module, now `urls.py` |

Plus 16 typing defects, one of which was a live `NameError` in the extraction
path, and two tests leaking file handles.

**The cost, stated honestly:** four more tools in the developer toolchain, a
slower nightly, and a set of ignore-lists that must carry their reasons or they
rot. The properties took longer to write than the equivalent examples would
have. The first one paid for all of it.

**What is still not covered:** the live GitHub API has never been exercised from
CI. Everything about it is tested against a hand-written double encoding what I
believe the API does. That is the largest untested surface and it is item A on
the roadmap.

---

## ADR-0020 — Functional core, imperative shell — and no pattern apparatus

**Status**: accepted
**Date**: 2026-09-10

### Context

Making the project repository-ready invited the question of whether it should
adopt a recognised architecture — clean architecture, hexagonal, a service
layer, dependency injection, repository interfaces.

### Decision

No. The structure is **functional core / imperative shell**, plus "parse, don't
validate" at the boundaries, typed errors, and dataclasses as values. That is
the entire paradigm budget, and each item is there because a specific failure
argued for it.

The argument against the alternatives is not that they are bad ideas; it is that
this codebase does not have the problems they solve. There is no database to
abstract, one delivery mechanism, and no plausible second implementation of
anything. A `ManifestRepository` with exactly one implementation, an abstract
resolver factory, or a service layer wrapping a pure function would each add a
file, an indirection and a test double, and would prevent no defect that has
ever occurred here. Indirection you cannot point at a failure for is cost
without benefit.

What HAS caused defects is a decision that cannot be tested without a mock, and
a pure function trapped inside an impure module. The core/shell split addresses
both, and `import-linter` makes it a gate rather than an intention.

### Consequences

- Every parser, comparator, rule check, order solve and report render is a
  function of its inputs, testable with no network, no temporary directory and
  no clock. 582 tests run offline in about thirteen seconds.
- Dependency injection happens by passing an argument. `Runner` takes a client;
  `OrderIndex.load` takes a path. There is no container, and the "interfaces"
  are two `Protocol`s introduced only where the checker needed one.
- The contract is falsifiable: `lint-imports` says which import broke it.
- **The honest cost:** the shell is thin but not tested as thoroughly as the
  core, because testing it well needs a network. That is the trade — the
  interesting logic is where the tests are strongest, and the untested part is
  the part with the least logic in it.

---

## ADR-0021 — Conflict resolution: only what the rules decide, only in the plan

**Status**: accepted (amends ADR-0017's "an incompatibility is not resolved")
**Date**: 2026-10-20

### Context

ADR-0018 made every finding name its narrowest remedy — "deselect stratagems
#4115 (alternative: drop infinity_ui)". Operators then did by hand, for every
finding, exactly what the report told them. Where the rule itself decides which
side goes, that manual step adds nothing but typos. Where it does not, an
automatic choice would be a guess with a delete key.

The Infinity Orchestrator draws the same line: kinds such as `included`,
`mismatch` and `not_compatible` disable a component automatically; `conflict` is
only flagged. BWS-NG's own UI does the same.

### Decision

`--resolve-conflicts` (opt-in, requires `--plan-order`) removes components from
the **plan** — never from the operator's logs — for a finding that is:

1. an incompatibility,
2. graded `error` by its rule set,
3. not graded `speculative`,
4. between two different mods,
5. pinned to components on at least one side.

The side removed is the one the report already names as cheaper (a pinned side
is always cheaper than a wholesale one; between two pinned sides, the fewer
components). Exactly the components the rule named and the plan contains are
removed; a mod left with none leaves the plan.

Everything else — whole mod vs whole mod, same-mod option groups, missing
dependencies, warnings, speculative claims — is listed under "left for you to
decide" with the reason, and the plan is re-verified afterwards. The decision
record is written beside the plan as `RESOLUTION.json`.

### Consequences

- The input check still reports the conflict and still exits non-zero: the
  operator's install has not changed. The plan has.
- A mod key that names two tp2s in one folder (`eet`: EET and EET_end) is
  refused rather than resolved, because which one the rule meant is ambiguous.
- Tested both ways: each class of refusal has a test that it removes nothing.

---

## ADR-0022 — Installing the plan: generate scripts for mod_installer, never run them

**Status**: accepted
**Date**: 2026-10-20

### Context

The tool stopped at a planned `WeiDU.log` pair. Turning that into an installed
EET game means running WeiDU against two game directories in order, batching
consecutive components, answering prompts, and handing EET's core the BGEE
path — then doing the same on Windows and Linux.

That is solved. dark0dave's
[mod_installer](https://github.com/dark0dave/mod_installer) (GPL-3.0) takes
exactly such a log pair: `mod_installer eet -1 <BGEE> -y <bgee log> -2 <BG2EE>
-z <eet log>`. Born2BSalty's Infinity Orchestrator builds no WeiDU command line
of its own; it writes the logs and runs mod_installer. Reading mod_installer's
source showed one hard requirement: it recognises the EET core by the log
comment `EET core (resource importation)`, and only then passes the BGEE path.

### Decision

`--emit-installer` writes `install-eet.sh` + `install-eet.cmd` (or `install.sh`
+ `install.cmd` for a single game) next to the plan. Each script:

- refuses a directory without `chitin.key`, and a game that already has mods
  (`ALLOW_EXISTING=1` overrides) — a plan is for a fresh install (ADR-0017);
- resolves mod_installer and WeiDU, or says which one is missing;
- makes one mod_installer call, with `DRY_RUN=1` to print it instead.

At generation time the plan is checked for what would otherwise fail forty
minutes in: the EET core's comment, EET_end last, and every mod folder present
in the staging directory.

**iemod-fetch never executes the scripts, WeiDU or mod_installer.** ADR-0006
("nothing downloaded is executed") stays literally true; the operator reads and
runs a 40-line script. mod_installer is invoked, never vendored, so its GPL
does not reach this MIT repository.

### Consequences

- The full path is: fetch → `--plan-order --resolve-conflicts --emit-installer`
  → run one script → play. Same artefacts on Windows and Linux.
- The shell script is executed in the test suite against a stand-in
  mod_installer; the `.cmd` script is executed on the Windows CI runners.
- Verified against the real thing: the generated `install-eet.sh` was run with
  the mod_installer 16.0.0 binary built from source and a stand-in WeiDU that
  records its calls. mod_installer installed the BGEE log in the BGEE folder,
  then the EET core, the EET mods and EET_end in BG2EE — and passed WeiDU
  lower-cased paths (`eet/eet.tp2`). That last fact is why the Linux script
  refuses mixed-case mods before anything runs, unless `--casefold` is passed.
- **What is not verified here:** a real WeiDU install against real game data.
  That needs the games, which no CI runner has.
- mod_installer marks its EET mode BETA. That is its maturity, inherited
  honestly, and the guide says so.

**Amendment (2026-10-21) — ties, same-mod conflicts, WeiDU subcomponents.**
A tie (both sides pin the same number of components) is no longer resolved by
taking the left side: that was a guess, and it is now left to the operator. A
same-mod conflict with an unequal split is resolved like a cross-mod one (the
group with fewer components goes). Two options of one WeiDU SUBCOMPONENT group
(`// Group -> Option` in the log) are detected without any rule set and resolved
by keeping the last one — what WeiDU itself ends with, since installing the
second uninstalls the first. On the real install: 3 resolved, 1 tie left.

**Amendment (2026-12-22) — the mods lower-cased by the wizard, on the player's
word.** mod_installer hands WeiDU lower-cased paths (`eet/eet.tp2`), and the
install refused a mods folder with an upper-case name on Linux; the only way
round was GUIDE 10.1's `find ... mv` command. A real test of the AppImage
built for 4.2.0 found the wizard downloading EET as `EET`, `EET_end`, `EET_gui` and
the install then refused (`DlcMerger`): EET from the wizard never installed
on Linux without a terminal.
- `casing.lowercase_tree(mods_dir)` lower-cases every name below the mods
  folder, at any depth, the deepest first. Hidden entries are left, at any
  depth, with all below them: the folder's own (`.staging`, `.backup`, the
  state file) are this program's, a mod's own (`.git/HEAD`) its tools', and
  `.git/HEAD` lower-cased broke a mod's checkout (review of #144); the check
  before the install skips them too. Links are renamed, never followed; two
  names that would become one (`EET.tp2` and `eet.tp2`) stop it before
  anything is renamed, both named. A folder its owner cannot write (0555
  from an unpacker) is made writable by its owner first; a rename that still
  fails stops it and says how many were made: it can run again, and a
  second run changes nothing. `api.mods_not_lowercase` (Linux only, []
  elsewhere) and `api.lowercase_mods` expose it.
- **Only A-Z is lower-cased.** mod_installer lower-cases the mod's name and
  tp2 with Rust's Unicode `to_lowercase` (`src/weidu/component.rs`); every
  other file a tp2 names is opened by WeiDU, by the name the tp2 gives. A
  tp2 that names `Écran.bmp` would not find `écran.bmp`, so a non-ASCII
  capital is left, in the check and the rename alike. Not measured with the
  real WeiDU: WeiDU mod and tp2 names are ASCII in every log this project
  has read, so the two rules give the same names there.
- **The install page asks** before the install, on Linux, when a name is not
  lower-case: the names, and "Lower-case every name in the mods folder
  now?". No renames without the player's yes (as ADR-0045 asks before it
  changes the games); a no stops the install and points to GUIDE 10.1. It
  is not done at extraction by itself: the mods folder is the player's, and
  a name they gave a folder by hand is theirs too. An option to do it at
  extraction can follow.
- **The check before the install looks at every name**, not only the mods
  folder's own entries: mod_installer lower-cases the whole path, so
  `ub/SETUP-UB.TP2` failed partway through as `UB` did.
- **A lower-cased mod is still found by the download**: `DlcMerger` from the
  log is looked for in `dlcmerger` too, verified there, and not fetched
  again beside it; a mod that renamed itself (`expect_tp2`) is looked for
  lower-cased the same way.
- **A new copy replaces the lower-cased one** (review of #144): `--refresh`,
  `--force`, `--take-newer` and a file the player supplied all install
  through `install_from_archive`, which finds the copy on disk under its
  lower-cased name, moves it to `.backup/` and puts the new one there; it was
  left beside it, and the next lower-casing refused on the two names. Two
  replacements in one second keep two backups (`<folder>.<second>-2`); the
  second failed on the first's name.
- **A new copy comes lower-cased only where the player said yes.** The install
  page's lower-casing keeps the yes in the mods folder
  (`.iemod-fetch-lowercase`, hidden: never renamed, never listed; deleting it
  stops this). On Linux, in such a folder, a new copy - a fresh mod or one
  replaced - is lower-cased in staging, name and contents, before the copy on
  disk is touched: a rename that fails there stops the install with the copy
  on disk as it was, and says so; two names that would become one leave its
  contents as the archive made it (its folder's name lower-cased), said in the
  record, and the check before the install names them. The copy on disk is
  found whatever the case of its name, as WeiDU finds a mod: one installed
  before the yes, by hand or from Windows as `DlcMerger` is the one moved to
  `.backup/`, not left beside `dlcmerger` (review of #149). Two copies that
  differ only in case are refused, both named, unless one has the exact name
  and the new copy is not lower-cased: which one is the mod is not this
  program's to guess. A first try
  lower-cased a new copy whenever the copy it replaced was all lower-case,
  which a mod shipped that way also is: that was a choice nobody made (review
  of #144). Lower-cased by hand (GUIDE 10.1) leaves no yes: a new copy comes
  as it is, and the install page asks.
- **The wizard does the check and the renames off the window's thread**:
  the check with the plan's reading of the mods, the renames at the start of
  the install's own thread (three walks of an EET mods folder, review of
  #107).
- **The game folders are not checked here.** The check before the install
  looks only for `chitin.key`; GUIDE 10.1's "the usual WeiDU-on-Linux
  preparation" (lower-case game files) is not measured or enforced, and is
  not changed by this amendment. The GOG and Steam Linux releases of the
  Enhanced Editions ship lower-case file names; a game copied from Windows may
  not.
- **The command line** writes scripts that refuse mixed-case mods
  (`--emit-installer`); it has no lower-casing step, and GUIDE 10.1's command
  stays the way there.

---

## ADR-0023 — Component-level install order

**Status**: accepted (closes ROADMAP 2026-09 item C)
**Date**: 2026-10-21

### Context

A mod is not one thing. krion64 files stratagems #1500 under SPELL MODS and
#4100 under POST EET (`co[].cat`); BWS-NG's curated EET order splits stratagems
into four separate runs; rules name components
(`stratagems(5900):cdtweaks`). The planner sorted whole mods, so none of that
could be honoured. And the checker judged "A before B" on the *first* component
of each — and numbered components by the parser's per-mod grouping rather than
by log line, so a mod's components always looked adjacent.

### Decision

- **The checker** judges every named component: "A before B" means the last of
  A's named components precedes the first of B's, by real log line.
- **The planner** splits a mod into contiguous parts where the catalogue
  (`co[].cat`) or a component-naming order rule distinguishes its components.
  A mod nothing distinguishes stays one unit, exactly as before. Parts share the
  mod's catalogue position and are tie-broken by log line, so they keep their
  original order unless a rule says otherwise. A rule between two components of
  the same mod is honoured when they fall in different parts.
- Like krion64's own export, a moved component takes its new category and the
  MOD's `ord`; the component `ord` field, which krion64 does not read, is not
  read here either.

### Consequences

- On the real install the old checker's 46 order findings included **34 false
  positives** ("X should be installed before EET_end", with EET_end logged
  last); the fixed checker reports 14, two of them new and real. The plan
  splits 6 mods and verifies against 158 constraints.
- The plan still contains exactly the input lines (tested).
- mod_installer installs whatever order the log gives, batching consecutive
  components of one mod, so a split plan needs nothing new downstream.

---

## ADR-0024 — Preferred installation language, with fallback

**Status**: accepted
**Date**: 2026-10-21

### Context

A log line's `#lang` is an index into that mod's own LANGUAGE declarations:
1 is Italian in one mod and French in the next. mod_installer passes it
through unchanged. The community tools differ: krion64 uses one language then
English; BIO one locale then English, probing `--list-languages`; BWS-NG keeps
an ordered preference list, takes the first a mod offers, and reads the tp2's
LANGUAGE declarations through an alias table.

### Decision

BWS-NG's model. `--language-preference it_IT,en_US` (names work too) rewrites
each planned line's `#lang` to the first preferred language the staged mod's tp2
declares, matched on the declaration's language directory and then the first
word of its display name, through an alias table — without BWS-NG's
"dutch → German" slip. The index is the declaration's position, duplicates
included. The game language passed to mod_installer defaults to the first
preference.

### Consequences

- A mod offering none of the preferences keeps its logged index and is listed
  with what it does offer; a mod not staged yet is listed too. Nothing guessed.
- It needs the mods fetched first (it reads their tp2), so it belongs to the
  planning step after the fetch, as the guide's chapter 10 orders it.


**Amendment (2026-12-27) - the mods page offers the project's languages.**
The player's request: with only Italian and English chosen, do not propose
mods that have neither. On the mods page a mod is hidden when a language it
offers is known and none is in the project's `language_preference`; the page
says which preference is applied, how many mods it hides, and a toggle shows
them. What a mod offers comes from, in this order:
- its own tp2 once it is staged: exact, and it wins (each LANGUAGE by its
  directory, else its name). A tp2 with no LANGUAGE has no text: "no text",
  never hidden;
- else lcc-docs' `languages` (known for 1,847 of its 2,273 records),
  krion64's `langs` keys and BWS-NG's `languages` keys (1,319 records),
  together. BWS-NG's `all` (181 records) is every language: never hidden.

Rules: unknown is not "does not have it" - a mod no source gives a language
for, or only in a code no alias knows (`hr`, `fo`), stays, marked
"languages unknown"; a mod with a component chosen (saved selection, preset,
or ticked) is never hidden, and the page names five of them and counts the
rest; a row once chosen stays when unticked, unnamed; a list for the same
game is loaded again when the preference changed; EET, EET_end, DLC Merger
and EE Fixpack are never hidden for their language. lcc-docs writes a country
for some languages - `cn`, `kr`, `cz`, `br`, `jp`, `se`, `ua`, in 466 of its
records - and canonical() did not know them: 92 records came out with no
language at all. The same mods in krion64 say `zh-cn`, `ko`, `cs`, `pt`,
`ja`, `sv` (Ascension, bg2fixpack, cdtweaks), so they are aliases now, with
`uk`, `pt_PT` and a dash read as an underscore (`it-IT`, `zh-cn`). A tp2 with
no component is not "no text": it says nothing. Measured on lcc-docs, BWS-NG
and krion64 together (2,027 mods once merged): Italian and English show
1,712, hide 195 and leave 120 unknown; Italian alone hides 1,486. On
lcc-docs alone (1,939): 1,537, 197 and 205. `--list-mods` gains `languages`, `languages_from` and
`any_language` (optional in mods-v1). The codes and the verdict are `langcodes.py`, pure, below the
mod list in the layers.
---

## ADR-0025 — The mods' own tp2 constraints, and an install simulation

**Status**: accepted
**Date**: 2026-10-21

### Context

A plan that passes every community rule can still stop mod_installer halfway:
WeiDU itself refuses a component whose own tp2 says no. A mock EET install
built from verbatim upstream tp2 excerpts (`tests/data/eetmock`) shows the
traps: DlcMerger aborts on anything but BGEE; EEFixPack declares
`!GAME_IS ~eet~`; a Tweaks component installed on BGEE makes EET refuse the
merge (`tbl/compatibility.tbl` is an allow-list of 27 BG:EE mods, and EET.tp2
also fails on two wrong options); Tweaks #4010 is BG2EE-only and stops holding
the moment the EET core turns BG2EE into EET; Ascension FORBIDs SCS #5900.

The community handles this metadata in two ways. BWS-NG copies it by hand into
`order.json` / `incompatibilities.json` (SCS's `FORBID_COMPONENT` against
Tweaks #2370 becomes `stratagems(4100):cdtweaks(2370,2372,4020)`), which lags
behind the mod version actually downloaded. The Infinity Orchestrator parses
`REQUIRE_COMPONENT`/`FORBID_COMPONENT` from the tp2 and puts a required
component first. Neither simulates the install.

### Decision

1. **Read the staged tp2s** (`constraints.py`): per component, REQUIRE_COMPONENT,
   FORBID_COMPONENT and the simple REQUIRE_PREDICATE forms (GAME_IS, ENGINE_IS,
   GAME_INCLUDES, MOD_IS_INSTALLED, negated), plus a body-level
   `ACTION_IF NOT GAME_IS … ABORT`. Compound predicates are counted as unread,
   never guessed.
2. **Turn them into rules**, origin `mod tp2`:
   * REQUIRE → the required component first (the Orchestrator's reading), plus
     a dependency; both error.
   * one-sided FORBID → the declaring component first (WeiDU checks a FORBID
     only against what is already installed), error; plus a *warning*
     incompatibility, because the tp2 does not say whether the two coexist
     (EET's means "install me first", SCS's against Tweaks means "never
     together" per BWS-NG). A warning is never auto-resolved; a community rule
     graded error decides.
   * mutual FORBID → an incompatibility, error: no order installs both.
3. **Read EET's merge check from the staged EET** (`compatibility.tbl` and the
   `COUNT_REGEXP_INSTANCES … PATCH_FAIL` blocks).
4. **Simulate** (`simulate.py`, `--simulate`): walk the plan in order; the BGEE
   log on BGEE (+SoD), the EET log on BG2EE that becomes EET after `eet #0`.
   BGEE-phase mods do not count for MOD_IS_INSTALLED on EET: EET.tp2 copies the
   BG:EE log to `WeiDU-BGEE.log`, not into `WeiDU.log`.
5. **`--resolve-conflicts` drops what WeiDU would refuse**, with WeiDU's reason,
   re-simulating until nothing is refused (8 rounds at most). For a refused EET
   merge it drops the BG:EE mods outside the table, or the wrong option. The EET
   core is never dropped: any other refusal of it is left for the operator.

### Consequences

- The mock EET install goes from "EET refuses the merge" to "0 would be
  refused", each removal explained; the generated installer is then run
  against a stand-in mod_installer.
- Only what WeiDU's flags express is checked. A mod that fails inside its own
  body for a reason no flag states is not caught; compound predicates are
  counted, not evaluated (they are since ADR-0082). Mods not staged are reported as unchecked.
- EET's M flag (merge anyway) is not modelled as an option: the plan never
  depends on overriding the author's check.

**Amendment (2026-12-30): `REQUIRE_FILE` is read.** `REQUIRE_FILE` and
`FORBID_FILE` are a test of a file, which a plan cannot answer: "not known",
never a silent yes. A group's first component is asked of them as of its other
requirements (#228). Left: an `ABORT` inside `ACTION_IF 0` is read as one that
runs, a false refusal (older than this, in how a body's `ABORT` is read).
The directive is looked for in the component's whole text, so `PRINT ~see
REQUIRE_FILE "x"~` or one inside `ACTION_IF 0` gives a needless "not known";
and a name without quotes (`x.itm`), with `%x%` or `"a~b"` is not read, and
passes in silence where WeiDU skips the component if the file is missing.

**Amendment (2026-12-30): a FORBID of what closes the install is only an
order.** A one-sided FORBID stays ambiguous in general - an order rule plus a
coexistence warning - but one naming `EET_end` or `BP-BGT Worldmap` says
"install me before it": no warning, as BWS-NG classes them
(`util/mod_sync/order_forbids.json`). Consequence: such a pair is reported only
when the order breaks it. BWS-NG's other order-only pairs (Ascension's, SCS's)
are not taken over.

---

## ADR-0026 — Verified game folders, reorder before removing, and the real WeiDU as the test oracle

**Status**: accepted
**Date**: 2026-10-21

### Context

ADR-0025's simulator was checked only against itself. Four questions remained:
are the game folders the plan installs onto really BG:EE and a clean BG2:EE;
when WeiDU would refuse a component, is removing it the right fix or is there
an order that keeps it; can the result be tested against the real WeiDU without
copyrighted game data; and which tool and mod versions does the plan assume.

Primary sources: WeiDU's `src/tppe.ml` (PE_GameIs) identifies a game by marker
resources — `oh1000.are` BG:EE, `oh6000.are` BG2:EE, `eet.flag` EET — looked up
in override/ and chitin.key. EET's readme: the core needs "a clean BG2:EE
installation with latest patch (currently v2.6.6.0) and (optionally) the
Enhanced Edition Fixpack", and BG:EE with SoD (checked through
`movies/sodcin05.wbm`); GOG/Steam ship SoD as a DLC archive DlcMerger must merge
first. EET.tp2:2797 writes `override/EET.flag`. BWS-NG's `games/eet.json`
orders `eefixpack:0-2` before `eet:0` in its bg2ee sequence, and lists the mods
allowed on the BG:EE side.

### Decision

1. **Game folders** (`gamedir.py`, `--bgee-dir` / `--bg2ee-dir`): identify each
   folder with WeiDU's own rule, reading chitin.key; refuse a swapped pair, the
   same folder twice, an already-EET game, a modded BG2:EE, and a BG:EE without
   SoD; require DlcMerger in the plan when SoD is still a `sod-dlc` archive.
   Read only, never written. The patch level and the integrity of the game data
   are reported as not checked.
2. **Reorder before removing.** A refusal that a documented order fixes is fixed
   by that order: EEFixPack refused on EET moves before the EET core, where the
   game is still BG2:EE. The list of what may precede the core is EET's own
   (EEFixPack), confirmed by BWS-NG; nothing is moved on inference. Everything
   else WeiDU would refuse is still removed with its reason.
3. **The real WeiDU is the oracle** (`tests/test_real_weidu.py`): two synthetic
   game folders — an empty chitin.key, an empty dialog.tlk, the marker file —
   are enough for WeiDU to evaluate GAME_IS, REQUIRE and FORBID. The mock mods
   run from their verbatim excerpts (complete one-line flags only). Asserted:
   real WeiDU refuses exactly what the simulator says on the raw logs; it
   installs the resolved plan to the last component; and the generated
   `install-eet.sh` runs through the real mod_installer into both games, the EET
   core writing `EET.flag` between them. A CI job runs it on every push.
4. **Pinned toolchain.** WeiDU v251.00 (official Linux release, sha256
   recorded); mod_installer at commit `3b6827a` (Cargo 16.0.0 — its tags stop
   at v12.1.1, so a commit, not a tag, is the pin). Mods: a release tag plus
   sha256 through `--emit-pinned-manifest`; a mod without releases is pinned by
   the archive's sha256. "Latest" or a branch head is never a pin. The games:
   v2.6.6.0, as EET requires; not verifiable from the folder, so stated.

### Considered and not adopted

- **GemRB** (an open-source reimplementation of the Infinity Engine). Its
  KEY/BIFF readers and its free demo data are the community's answer to "tests
  without game data". But WeiDU, not the engine, decides what installs; booting
  the result in GemRB would test GemRB's engine, not the install, and needs the
  same game data. The synthetic-folder approach tests the real installer instead.
- **BWS-NG's per-game order lists** as the source of truth: hand-maintained,
  they lag behind the downloaded mods. Read as rules (ADR-0017), cross-checked
  against each mod's own tp2 (ADR-0025).

### Consequences

- Two fixture bugs and one parser bug were found by real WeiDU on the first run:
  a `BEGIN` inside an inlined file (`<<<<<<<< … >>>>>>>>`) counted as a
  component, which hid EET_end's requirement on the EET core; and EET_end
  staged where WeiDU 251 does not look for it.
- Still not covered: real game data (patch level, the merge itself, mods whose
  bodies fail on content). That needs a self-hosted runner with owned copies
  (ROADMAP F5).

### Amendment (2026-12-30): the patch level is read, and two different ones are warned of

`gamedir.patch_level`: the highest `nn` of the `data/PATCHnn.bif` chitin.key lists, 26
for 2.6 and 27 for 2.7; anything else is unknown, not guessed. The rule is Infinity
Orchestrator's (the idea; no code of it was taken).

- The two games of an EET at different levels are **warned of, not refused**. The rule is
  **confirmed on the file names** of two real 2.7 games, on Linux: 27 is the highest in
  both `data` folders, which also hold 20, 25, 26 (BG:EE) and 2, 13, 24, 25, 26 (BG2:EE),
  in mixed case. **Not confirmed yet: that their `chitin.key` lists them** - the folder was
  looked at, not the file this reads. A wrong refusal would stop a good install.
- It does not tell 2.7.0 from 2.7.3, which EET v15 asks for: that stays "not checked",
  and is said with what is known.
- A level is said of BG:EE or BG2:EE only when the folder is that game: with the two
  folders swapped, the swap is what is said.
- A name longer than 260 characters in `chitin.key` is not read: a key made badly, 16 MB
  with 20,000 entries on the same 64 KB, took 1.3 GB.
- `check_game_folders` gains `patches` and `warnings`.

---

## ADR-0027 — Releases are tagged and published by the merge, not by a person

**Status**: accepted
**Date**: 2026-10-21

### Context

The release process (RELEASING.md) ended with "tag and push", a step done by
hand on a machine with push rights. It was never done for 2.1.0 or 2.2.0, so the
releases existed only in the changelog. The workflow behind it had never run:
it called `ci.yml`, which was not reusable.

Two approaches in the maintainer's own repositories: R-studioConf (ADR-0006)
tags and releases from the newest CHANGELOG.md section on every push to main;
Proxmox_biome_log_collector releases on a pushed tag, plus a manual trigger for
tags made before the workflow existed. Elsewhere, release-please and
semantic-release derive the version from commit messages. This project already
writes its changelog by hand and reviews it in the pull request.

### Decision

R-studioConf's model, plus Proxmox_biome_log_collector's manual trigger:

- the newest `## [X.Y.Z]` section of CHANGELOG.md is the release; an existing
  tag means it is done;
- the commit released is the first main-line commit where `__version__` says
  X.Y.Z, which is the merge of the release pull request (`tools/release_plan.py`,
  tested on a scratch repository);
- the release workflow creates the tag together with the release. A tag pushed
  with GITHUB_TOKEN would start no workflow, so it cannot be a separate step;
- releases are published, not left as drafts: the notes were reviewed in the
  pull request. PyPI stays opt-in (`PYPI_PUBLISH`) and keeps its environment
  gate.

release-please and semantic-release are not adopted. They would replace a
hand-written, reviewed changelog with one generated from commit messages.

### Consequences

- Merging a version bump is the release; there is no step left to forget.
- A changelog section whose `__version__` never reached main makes the workflow
  fail and say so, instead of tagging the wrong commit.
- The CI gate a release re-runs is main's current code. A back-filled older
  version, such as 2.1.0, relies on the CI its own pull request passed.
- GITHUB_TOKEN cannot create a tag on a commit whose workflow files differ from
  main's; it can never hold the `workflows` permission. Seen on the first runs:
  403 at the release step for both 2.2.0 and 2.1.0. So when nothing shipped
  (`iemod_fetch/`, `pyproject.toml`, `build.py`, README, LICENSE) changed since
  the version commit, main's head is tagged, which gives the same artifacts. A
  true back-fill stops at planning with the two ways out: a tag pushed by hand
  and then released by a manual run naming that version (a tag push alone runs
  the tagged commit's own, older workflow), or an optional `RELEASE_TOKEN`
  secret.
- No step needs a person except creating that secret. Corrected notes reach
  their release on the next push to main; editing a release creates no ref.
  Listed back-fills are released by the automatic run once the secret exists.
  The session that maintains this repository can merge but cannot start a
  workflow or push a tag, so everything after a merge has to happen inside the
  workflow.
- For the same reason a change to the pipeline is rehearsed on its own pull
  request (gate, build, attestation; never notes, tag or publish): a manual dry
  run is not available to that session, and an action bump used only at
  release time would otherwise first run on a real release.

**Amendment (2026-10-31): `RELEASE_TOKEN` is checked, not trusted.** 4.0.0's
run passed its gate, built and attested, then its publish step met "Bad
credentials": the secret had expired, and `secrets.RELEASE_TOKEN ||
github.token` takes any non-empty secret. Now only a release that needs the
secret (workflow files differ from `main`'s) uses it, and the first job asks
GitHub for the repository with it; only an HTTP 200 makes it the publishing
token. A rejected one stops that release in the first job, in seconds; every
other release uses the run's own token, whatever the secret. The check proves
the token is live, not that it may write here (the repository is public).
"Latest" is judged against `main`'s changelog, also on a tag pushed by hand,
so a back-fill never displaces a newer release. How to renew the token, and
why an old failed run must not be re-run: docs/RELEASING.md, "RELEASE_TOKEN".

---

## ADR-0028 — Dependencies: Dependabot for what it sees, an issue for what it cannot

**Status**: accepted
**Date**: 2026-10-21

### Context

Dependabot was configured for the developer tools (pip) and the pinned actions,
but had never opened a pull request. On a fork its version updates stay off
until they are switched on in the repository's settings. The CI logs warn that
the pinned actions still run on Node 20. The test toolchain added in ADR-0026
(a WeiDU release zip with a sha256, a mod_installer commit) is invisible to
Dependabot in any case. The tool itself ships with no dependencies (ADR-0002).

### Decision

- Dependabot keeps the pip and github-actions ecosystems. Action updates are
  grouped into one weekly pull request, the same way the developer tools are.
  It is switched on in the repository settings; that is a setting, not code.
- `upstream-versions.yml` (`tools/upstream_versions.py`) compares the pinned
  WeiDU and mod_installer with upstream every week. For WeiDU that is the newest
  release tag, excluding nightlies and release candidates. For mod_installer it
  is the Cargo.toml version, because its tags stop at v12.1.1. One issue opens
  per tool behind, and the run stays red until the pin moves. This is the
  method of Proxmox_biome_log_collector.
- No automatic pull request for those two, and no auto-merge. A new digest is
  only as trustworthy as whoever verified it. Auto-merge without required
  status checks on main would merge before CI finished.
- The supported Python versions are a product decision, not a dependency:
  Dependabot does not move them. CI keeps testing the floor and the newest
  release. Raising the floor from 3.9 is roadmap item E6, a major version.

### Consequences

- Updates arrive as reviewable pull requests or issues. None of them is a
  release on its own: a release still needs a changelog section (ADR-0027).
- A person switches Dependabot on once, and verifies each new WeiDU digest.

**Amendment (2026-12-23) - the weekly run says why it is red.** All nine of its
runs since 2026-10-26 ended in a traceback at `gh issue list`, without gh's own
words: the repository is a fork and its Issues were off, which is almost
certainly the cause; the owner turned them on the same day as this amendment. The notice it had to give, that Python 3.15 is out, was
given nowhere. Now what is behind is read first, whatever happens to the issues;
Issues off is said with where to turn them on; and any other failure of gh is
said in its words. With Issues on the run opens the issue and stays red until
the pin moves, as decided above. The move to Python 3.15 is not decided here
(ADR-0043).

---

## ADR-0029 — A UI on top of the CLI: a phased wizard that ends by installing

**Status**: accepted
**Date**: 2026-10-21

### Context

ROADMAP 2.3 ruled out a GUI ("Project Infinity is the GUI") and running WeiDU
(ADR-0003). The owner now wants a complete tool in the style of
BigWorldSetup-NG, Infinity Mod Forge/Runner and BIO: pick mods and components,
see updates, get the order and conflicts resolved, then install. The audit in
[GUI-AUDIT.md](GUI-AUDIT.md) found the core strong (verified downloads, a
computed order, automatic resolution) and the CLI not yet usable as a backend.

### Decision

- A UI is in scope. It is a client of a public API (`iemod_fetch.api`) and has
  no logic of its own. The CLI is the other client, and everything the UI can
  do the CLI can do too.
- The UI is a wizard in phases, the order BWS-NG uses: **game and folders →
  backup → mod selection → install order → download → extraction →
  installation**. Each phase can be left and resumed, and each one writes a
  file the CLI also accepts (`selection.json`, the order, the staged folder).
- **Installing is in scope, as the last phase.** It replaces ADR-0003's "never
  runs WeiDU". It comes last in delivery (M4), after selection, order,
  conflicts and download are complete and tested, and it starts only on an
  explicit action, after a backup of the game folder has been offered.
- The CLI is made complete first (M1 and M2), and the UI starts only when
  their acceptance tests pass.
- No code or bundled data from GPL projects (BIO, BWS-NG, mod_installer).
  Their formats are read and written for interoperability.

### Consequences

- ADR-0003 is superseded on one point: the tool may run WeiDU or
  mod_installer, in the install phase only.
- `cli.py` loses its private orchestration to `api`. That refactor touches
  every entry point and needs the full test suite green throughout.
- Installing brings new failure modes (a half-installed game, WeiDU prompts,
  Windows paths). M4 has its own acceptance tests and real-WeiDU CI.

---

## ADR-0030 — A versioned JSON contract: selection in, reports and events out

**Status**: accepted
**Date**: 2026-10-21

### Context

The only selection format is WeiDU.log, the JSON reports carry no schema
version, and progress is printed text. A UI, or any other front end, needs a
contract it can depend on.

### Decision

- `selection.json` (`schema_version: 1`): game, mods, components, language and
  subcomponent choices. It turns into the same internal objects as a WeiDU.log.
- Every JSON output gets `schema_version`, and every finding a stable id.
  JSON Schema files are published in the repository, and tests validate the
  outputs against them.
- `--events jsonl` streams progress events (one JSON object per line). It is
  the same stream the API delivers to an `on_event` callback.
- Error records carry a stable `code`.
- A breaking change to any schema is a major version (the CLI's public surface
  already includes the JSON report, as CHANGELOG says).

### Consequences

- Front ends in any language can drive the tool through the CLI alone.
- Schemas become something to maintain and to version with care.

### Amendment (2026-12-31): every rule of a pair

The report kept one rule for each pair of mods ("A and B are incompatible"), the
first in the rule data, of any severity: a warning hid errors, from the player
and from `--resolve-conflicts`, in 4.5.0 too. With BWS-NG e96985e and every
component of five portrait packs, 516 distinct incompatibilities became 13 lines.

**Decision.** A finding for each rule broken, with its own components, options
and id: decisions and resolution stay about one rule. On screen and in the text
report, the incompatibilities (and the order rules) of one severity between two
mods are one entry holding them all, the first three and then the rest on
request. The id shown before for a pair is mostly still a finding's id, and an
answer to it is about that rule alone. Not where the same components are said
from both ends, which the first statement's id names; nor where 4.5.0 showed a
warning over an error of the same components under one id: the error takes an id
of its own, and the old answer is said to be stale.

**Components `--resolve-conflicts` takes out**, on real plans (simulated), with
BWS-NG e96985e, krion64 932d204, lcc-docs 6a6748f and main c53f646 merged
("before": one rule for each pair, on the same code and data):

| selection | before | rule by rule (taken) | one union for each pair | fewest that end every clash |
|---|---|---|---|---|
| the 780-component log | 16 | 17 | 17 | 19 |
| native preset, C1, C2 | 24 | 24 | 24 | 24 |
| two portrait packs, every component | 0 | 10 | 14 | 20 |
| five portrait packs, every component | 8 | 55 | 70 | 77 |

The five packs here: `bmpp`, `paintbg`, `daportraits`, `amaureasbg1portraits`,
`thepicturestandard`; the two, the first two. "Every component" is every one the
mods page lists for them (169 and 383 chosen), not only those a rule names.

**Rejected.** One finding holding the union of a pair's components: its removal
takes out more than any rule asks (15 more on the five packs), and one decision
would accept every rule. The fewest components that end every clash: it settles
what the rules leave as a tie, which is the player's to settle.

**Consequences.** The JSON report lists more findings for the same selection.
What the resolution cannot settle stays listed as an error. A tie that a
later removal ended is not listed.

**Known limits** (the review's, on random plans): the order of the rules can
still change what is removed (63 cases in 1,500); a removal that nothing needed
happens (435 plans in 6,000); a whole mod and a component said with one message
read alike.

### Amendment (2026-12-31): portraits are "choose one"

BWS-NG states "choose a portrait for X" as an error. With its data of e96985e the
error rules about portraits went from 42 to 577: five packs gave 11 pairs of
errors where there were 2, the one real clash of the trial was 14th of 22, and
`--resolve-conflicts` took components out of four mods for one character.

**Read, not run**: the tp2s of three pairs (`da_portraits` v8 #31, PaintBG v2.0
#26, `bmpp` 0.14.2 #117, all one character) have no `FORBID`, `ABORT` or `FAIL`,
and write portrait files into `override`. A later one replaces the earlier only
**where they write the same file**: PaintBG writes `nimoen*` alone on BG2, so the
result can be one pack's picture in BG1 and another's in BG2.

**Decision.** An error incompatibility whose two sides are both mods of the kind
"portraits and sound" (`kinds.py`, from lcc-docs and BWS-NG), and which no mod's
own tp2 states, is shown as "choose one: a later one replaces the earlier where
they write the same files": after the other errors, with no recommended
removal, left to the player by `--resolve-conflicts`, which says how many. With a
kind not known on either side it is an error as before. The rule's words are not
read. "The tp2 states" is read from the tp2 on disk or from a record's entry with
`"origin": "tp2"` (`hps_portraits_project` #501-621 against #6-9); where it says
so of components a community rule also names, no order installs both and the
finding stays an error. The kind covers sound packs too, hence "files".

**Consequences.** This grades down BWS-NG's judgement for these pairs. A pack
tagged otherwise keeps the old behaviour.

### Amendment (2026-12-31): two ways not to trust a rule, tried and dropped

BWS-NG's rule on Infinity UI++ and Hidden Gameplay Options takes out 24 of the
26 options in the native preset, C1 and C2, though the options' own readme says
"fully compatible". Two criteria were tried so that such a rule would neither
advise nor remove. Neither is in the program.

- **The version**: no advice where the mod is newer than BWS-NG's record of it.
  With 4af413f (24 December) the 24 became 0, and 17 became 2 on the
  780-component log. With e96985e (30 December) they were 24 and 17 again: the
  record had moved from 1.4 to 1.42, the rule had not changed. A record's version
  says nothing of when a rule was written.
- **The author's word**: no advice on the components a mod's own tp2 does not
  forbid with the other mod, when it forbids some. With BWS-NG e96985e and
  krion64 932d204 it touches 34 of the 405 error rules between two mods, 16
  pairs, and by their text is wrong for most: "choose one of these two" rules of Tweaks
  Anthology with Item Revisions, Tweaks and Tricks and Stratagems, and
  krion64's `mechanism-verified` ones. An author forbids for one reason, a rule
  is there for another: silence is not leave. Kept to rules that name a whole
  mod and that nobody verified, it touches 2 pairs.

A rule that is too wide is put right where it is kept. Until then the player
accepts the conflict, with a reason, and the preset's notes say so.

---

## ADR-0031 — The UI is a PySide6 desktop app, packaged apart from the CLI

**Status**: accepted
**Date**: 2026-10-21

### Context

ADR-0002 keeps the shipped tool to the standard library in one `.pyz`. The
options compared in the audit were Tkinter, PySide6/Qt, a local web page,
Textual, and a separate Tauri/egui front end. The owner chose the BWS-NG model:
a desktop wizard in PySide6, the UI the community already knows.

### Decision

- The GUI is a separate package, `iemod_fetch_gui`, in this repository. It
  depends on PySide6 (LGPL-3.0, used unmodified and dynamically linked, which
  an MIT application may do) and imports only `iemod_fetch.api`.
- The CLI is unchanged: still standard library only, still one `.pyz`.
  ADR-0002 holds for the CLI. `iemod_fetch` may never import the GUI, and
  import-linter enforces it.
- The GUI ships as its own download per OS, built with PyInstaller in the
  release workflow, attested like the `.pyz`, together with Qt's LGPL notice.
  `pip install iemod-fetch[gui]` also works.
- Screens follow BWS-NG's patterns as ideas, not code: a category column; a
  mod → component → choice tree with tri-state checkboxes, radio buttons for
  exclusive groups and drop-downs for prompts; search and "selected only /
  conflicts only / updates" filters; a details pane; a conflicts panel with
  one-click options; EET order as one tab per phase with drag to reorder.
- Long work (download, extraction, install) runs in a worker thread and reaches
  the UI through the ADR-0030 event stream, so the window never blocks and
  every phase can be cancelled.

### Consequences

- The GUI download is large (roughly 100-200 MB per OS). The `.pyz` stays small
  for those who want only the CLI.
- CI grows: GUI tests under pytest-qt with `QT_QPA_PLATFORM=offscreen`, and a
  PyInstaller build per OS at release time.
- Dependabot watches PySide6 and PyInstaller like the other dev tools; a Qt
  security update means a GUI release.

---

## ADR-0032 — The community data is refreshed automatically when a run starts

**Status**: accepted
**Date**: 2026-10-21
**Amends**: ADR-0009 (catalogues were read from a path and "never fetched
automatically")

### Context

Install order and conflicts are decided from three community databases:
lcc-docs (the mod list, status, rating), BigWorldSetup-NG (rules, per-mod
records) and krion64 (order categories, per-mod conflicts, release scan). Until
now each was a `git clone` the user had to make, pass by path and remember to
`git pull`. A clone nobody pulls goes stale silently, and every order and
conflict decision goes stale with it. The owner asked for this problem to be
solved for good: the data refreshed by itself when the program starts.

Measured: the files the tool reads are about 25 MB in total (lcc-docs
`db/mods.json` 2.4 MB; BWS-NG `data/` 3.4 MB; krion64 `data/` 14 MB, in a
487 MB repository that is mostly images).

### Decision

- A per-user cache (`$IEMOD_DATA_DIR`, else `%LOCALAPPDATA%\iemod-fetch\data`,
  `~/Library/Caches/iemod-fetch/data` or `~/.cache/iemod-fetch/data`) holds the
  three sources, each pinned to the commit it came from (`sources.json`).
- Every run refreshes it first, at most once per `--data-max-age` hours
  (default 24): one API call for the current commit; if it moved, one for its
  file list; then only the `.json` files under the paths the tool reads, and
  only those whose git blob hash changed, from raw.githubusercontent.com at
  that commit. Each file is checked against the hash GitHub listed before it is
  kept; the new copy is assembled beside the old one and swapped in whole.
- Offline, rate-limited or refused, a source keeps its last good copy and the
  run says how old it is. A refresh never stops a run.
- The cache stands in for `--catalogue`, `--rules`, `--mod-db` and
  `--order-catalogue` whenever those are not given. An explicit flag always
  wins. `--no-default-data` turns the stand-in off, `--no-update-data` (or
  `IEMOD_NO_UPDATE_DATA=1`) the network, and `--update-data` refreshes now and
  stops.
- Cached files carry the upstream commit date as their modification time, so
  the rule-staleness warnings judge upstream's age, not the download's.
- Still never bundled. The data keeps its licence (lcc-docs and krion64 MIT,
  BWS-NG GPL-3.0); the user's own run fetches it and the tool reads it as data.

### Consequences

- `--plan-order` no longer needs `--order-catalogue`, and a check uses the
  community rules without any setup. A run that passed with no rules given may
  now report findings: that is the point, and `--no-default-data` restores the
  old behaviour.
- A run makes up to six GitHub API calls a day; anonymous use allows 60 an hour.
  The first refresh downloads about 1,200 small files; later ones download what
  changed.
- The refresh trusts GitHub for the listing: the hash proves the file is the
  one GitHub listed at that commit, not who wrote it. The files are data read
  by size-limited parsers, never executed; paths that would leave the cache
  are refused.
- `.github/workflows/community-data.yml` runs the real refresh against GitHub
  on every pull request that changes it and every night.
- Every update is guarded before it is swapped in: valid JSON, readable by the
  tool's own parsers, and no count (mods, rules, order entries) at zero or
  below half of the last good copy's. A refused commit is remembered and not
  fetched again until upstream moves. An accepted update records what changed
  (counts, mods added and removed, versions and statuses), so an update that
  changes the advice the tool gives is never silent.

**Amendment (2026-12-30): lcc-docs' `conflicts` are warnings.** Context: the
catalogue names whole mods, by record id, with no reason (98 pairs). Decision:
a listed pair of installed mods is a warning with lcc-docs as its source, unless
another rule already calls the two incompatible; two records sharing a tp2 are
one mod. Never an error, so nothing resolves it on its own. Its `requires` is
still not read: on a 146-mod EET log both of the two mods it would call missing
were wrong (TobEx on an Enhanced Edition; a mod needing its own original).

---

## ADR-0033 — Conflicts are answered with options; the player's answer wins

**Status**: accepted
**Date**: 2026-10-21

### Context

`--resolve-conflicts` applies the rules' own remedy only where they decide
(ADR-0021). Everything else - a tie, a warning, a whole mod against a whole
mod - is "left for you to decide", and until now deciding meant editing the
plan's WeiDU.log by hand and re-running without the flag. A GUI cannot do
that, and neither can a player who wants the same choice next time.

### Decision

- Every finding carries **options**: deselect one side (its cost is the
  number of chosen components lost), reorder (what the plan already does), or
  install a missing prerequisite (not applicable to a plan: it needs a fetch).
  Each has a stable id derived from the finding's id. `recommended` marks what
  `--resolve-conflicts` would do, and only where the rules decide.
- A **decisions.json** (schema v1) records the player's answers: `choose` an
  option, or `accept` a finding with a reason.
- `--decisions` applies them to the plan **before** `--resolve-conflicts`, which
  skips every decided finding. The plan is re-checked afterwards; the report
  marks a chosen finding fixed by the plan and an accepted one suppressed,
  with the reason.
- A decision whose finding is no longer in the report is **stale**: reported,
  never re-targeted. An option id that belongs to another finding is an error.

### Consequences

- The "left for you to decide" list becomes a set of buttons for the GUI and a
  file the CLI can replay; the WeiDU logs are still never edited.
- Ids are stable for the same selection. Changing the selection can make a
  decision stale; that is reported, and the player decides again.
- A player can accept a conflict the rules grade `error`. The report keeps it
  visible as accepted, with the reason they gave, rather than hiding it.

**Amended 2026-10-22 (M3 phase 2, the wizard's conflicts panel).**
`api.selection_conflicts` judges a selection before anything is downloaded,
with the rules, the staged tp2s and the planned order a run uses, and returns
the run's findings with their ids; the panel turns each option into a button
(deselect a side, choose a missing prerequisite the list knows, or write an
install-order choice or an acceptance to `decisions.json`). Building it found
that the run's own `--conflict-report` named each install by its log's file
name while `--decisions` names it by the plan's role, so any log not already
named `WeiDU.log` (EET) or `WeiDU-BGEE.log` - every `--selection` run - got
report ids no decision could match. The report now uses the plan's names when
there is a plan, and shows each log's own file name. Ids of a plain
`-w WeiDU.log:EET` run are unchanged. The panel always names installs by role,
so a decision saved before the order data arrives still matches a planned
run. A reorder is not offered as a decision on a finding the plan could not
settle: `--decisions` applies a reorder only by sorting, which already failed
for it, so recording it would mark the finding settled and change nothing.

**Amended 2026-10-23 (GUI-AUDIT item 28, the owner's decision): keep both,
one installed last.** Two components that touch the same thing, where no rule
says they must not coexist, had only "deselect one side". An incompatibility
graded below `error` - krion64's partial and soft conflicts, its overlap
advisories, BWS-NG's warnings - now also offers, each way round, "keep both,
X installed last (its changes win)" (`conflicts.KEEP_BOTH`; the schema's
action enum gains `keep-both`). Never for an `error`: a hard incompatibility
is not an overwrite an order can settle. Never between components of one mod.

Context: `--decisions` applied a choice only by removing components; an
order chosen by the player had nowhere to go, because a run plans before it
reads the decisions. Decision: a chosen "keep both" becomes an order rule
(`resolution.keep_both_rules`, origin `decisions.json`): the winner after the
loser, component for component as the finding names them. The run plans,
builds the conflict report, turns the chosen options into rules, plans again
with them on top of the rule set (`api._plan_with_decided_order`), and only
then applies the rest of the decisions; finding ids do not depend on the
order, so they still match. The finding is then recorded as accepted, with
the option's own words as the reason, and is no longer outstanding. The
wizard does the same: `selection_plan` and `selection_conflicts` read the
project's `decisions.json`.

Not offered both ways where a rule already says which way (review of #72):
a tp2's one-sided FORBID_COMPONENT makes an error order rule and a warning
incompatibility, so only the forbidden side may go last; and a pair an error
incompatibility also covers (BWS-NG hard where krion64 is soft) is not an
overwrite to order, so it offers none. A decision for a way round that is
not offered goes back to the player with the reason.

Consequences: a "keep both" that contradicts another rule is not hidden -
the plan reports the contradiction (a cycle, or a rule it could not keep),
and a kept order the plan could not keep is left to the player, never
recorded as accepted. The decided rules are the player's, like the Sorting
Order: a mod's own ini does not set them aside. Not every incompatibility
below error is an overwrite (stacked experience, a script bug); "its changes
win" is then only the order, which is the player's to judge - and two
decisions are not checked against each other. A command-line run applies
them with `--decisions`; the project's ini does not name the file. The rule is re-made every run from the
current findings; a decision whose finding is gone makes no rule and is
reported stale, as before. What "its changes win" means is WeiDU's own
semantics - the later install's copy of a shared file stays - not a merge;
whether that is what the player wants is theirs to judge, which is why it is
an option and never a recommendation.

**Amendment (2026-10-23, GUI-AUDIT M5b item 33) — ignoring a broken order
rule on a row of the install order.** `decisions.json` gains an optional
top-level `ignored_order`: one entry per row of the wizard's install order,
`{"unit": the planner's node (log|key|part), "after": the row just above it
("" for the first), "rules": the broken rules ignored, as the plan words them,
"why": the player's reason}`.

Context: the order page marks a row red when an order rule the plan could
not keep names it, and the player may know better (a pair tested together, a
rule that is stale). Recording that as an `accept` was the obvious way, and
does not work: a finding is judged on the selection's own order, and a rule
broken only by the order the player set by hand (`install-order.txt`) has no
finding at all - it exists only as the plan's residual violation, which has
no stable id.

Decision: the ignore names the row, its place and the rules, and holds only
while all three still match (`IgnoredOrder.holds`): the row just after the
same row, breaking no rule beyond those ignored, and breaking at least one.
Dragging the row also forgets the ignore at once (the page removes it), so a
row moved and planned back to the same place is shown again too. The wizard
shows an ignored row grey, with the reason, instead of red; "Stop ignoring"
removes the entry. `save_decisions` keeps the entries it is not given, so the
conflicts page, which never shows them, does not drop them.

Consequences: the command line reads and checks `ignored_order` and does
nothing else with it - a run's plan still reports the rule as it is; the
ignore is the wizard's display, not a decision the run applies. A file with
the key is refused by an iemod-fetch older than this change (the reader
refuses unknown keys, as it should); `schema_version` stays 1 because a file
without the key reads as before. The place is "the row just above it": a row
dragged in between, or the row above moved away, shows it again too - on the
side of showing a broken rule rather than hiding one. Nodes carry the part
number of a split mod, so splitting or joining it shows the row again.

---

## ADR-0034 — Engine limits are checked against primary sources, and warned on, never blocked

**Status**: accepted
**Date**: 2026-10-21

### Context

Big EE installs run out of three engine tables: kits, spell states and spell
ids per level. Infinity Mod Forge warns on them with constants (320 kits, 37
taken; 256 spell states, 128 taken; 50 spells per level) and per-component
counts from krion64's records. The owner asked to verify those values in the
original projects and forums, and not to tie anything to one game patch
(players are on 2.6.x and 2.7.x).

What the sources say (checked 2026-10-21):

- **Kits: 256.** WeiDU's ADD_KIT fails above kit number 256 on every EE game
  ("The game requires ToBEx or GemRB to support more than 256 kits",
  `src/tpaction.ml`; `check_enhanced_engine ... allow_bgee=false`). No source
  for 320 was found. BG2:EE's KITLIST.2DA has 40 kits (IESDP), not 37.
- **Spell states: ids 0-255** without EEex (EEex `EEex_Stats_Patch.lua`);
  about 133 are the game's (IESDP's BG:EE list). The limit is on id values,
  not on a count.
- **Spells: 50 per type and level** is WeiDU ADD_SPELL's allocation
  (`add_spell.tpa`, `tb#max_spell = 50`); 99 for innate and class spells.
- **No source says patch 2.5, 2.6 or 2.7 changed any of them**, and WeiDU
  treats every EE game alike.
- krion64's spell-state counts include ids a mod only reads: EE Fixpack is
  counted 19 and only looks existing states up (`IDS_OF_SYMBOL`). Summed over
  a real 148-mod EET install that plays, they reach 257/256.

Forum statements (a crash past kit row 256, a Beamdog developer on 256
spell states) could only be seen through search summaries here; they are
cited as reported, not verified.

krion64's method, audited before adopting it (its scripts, and its records
against 103 mod repositories):

- **Spells per level** come from `scripts/scan_spell_ids.js`, which reads only
  literal `APPEND spell.ids` lines. ADD_SPELL - WeiDU's own way, which picks
  a free slot - is not seen: NWNForBG adds 6 wizard spells with it and
  Region of Terror 4; krion64 records 0 for both. Entries with variables are
  left for "manual review", and the scan is per mod folder.
- **Spell states** (`ss`) count references, as above.
- **Kits** (`k`) are "the number of ADD_KIT calls", entered by hand; most
  mods add kits through function libraries (fl#add_kit_ee, Argent77's
  ADD_KIT_EX), which no scanner of theirs follows. Argent77's library has the
  same 256 limit, and exempts multiclass kits on EE 2.0+.
- Its records also join a mod folder's tp2s: EET and EET_end share `eet/`
  and component #0.

None of the three is exact, and a static scan of our own would not be either:
ADD_SPELL reuses an identifier SPELL.IDS already has, and conditions decide
which calls run. What is exact is the game folder itself.

### Decision

- `limits.py` counts, per install: kits against 256 with the game's 40;
  spell states against 256 with the game's 133; spells per type and level
  against 50 with the game's own count. Each table names its source, and
  where Infinity Mod Forge uses another number, that number too.
- Warnings only, never a refusal: a warning at 90% of a table, an error past
  its end. Nothing depends on the game's patch version.
- The spell-state table is shown and never warned on: its counts are an
  upper bound. With EEex installed its range is lifted.
- A mod krion64 has no counts for is named, and the totals read "at least".
- **Measured, not estimated, wherever the game folder is known**: a WeiDU.log
  beside a chitin.key is a game. Its tables are read by WeiDU's own rules,
  from override/ first, then from the BIFF chitin.key names: the last kit
  number in KITLIST.2DA (`get_next_kit_number`); a spell slot as taken when
  ADD_SPELL would skip it - an id in SPELL.IDS or ADD_SPELL.IDS, or an
  SPWI/SPPR file already there (`TB#ADD_SPELL_FIND_SLOT`); the ids 0-255 in
  SPLSTATE.IDS. krion64's counts then only add the chosen components the
  game's WeiDU.log does not list. A measured spell-state table is warned on.
- The measurement is tested against the real WeiDU (CI,
  `tests/test_real_weidu_limits.py`): on a synthetic BG2:EE with a real KEY
  and BIFF, ADD_KIT gives kit N+1 after N measured and refuses past 256, and
  ADD_SPELL takes exactly the slots measured as free.

### Consequences

- The conflict report (text and JSON, `engine_limits`) shows the three tables
  with who fills them, for the GUI's selection screen.
- A player told "kits 231/256" by this tool may see a different number in
  Infinity Mod Forge; the report says why.
- For an installed game the tables are exact; for a selection not installed
  yet they are krion64's estimates, labelled so: spell levels can be fuller
  than shown (ADD_SPELL is missed), spell states are an upper bound.
- A game whose BIFFs are compressed (BIFC, classic games), whose tables are
  XOR-encrypted (classic games) or damaged, falls back to the estimate, and says so by not being
  marked measured. Reading the game is read-only, size-capped, and a BIFF
  path from chitin.key that would leave the game folder is not followed.

---

## ADR-0035 — Components are chosen from the mod's own tp2, else from krion64's records

**Status**: accepted
**Date**: 2026-10-21

### Context

The wizard's mod selection (GUI-AUDIT item 16) offers components before
anything is downloaded, as BWS-NG does. The only exact list of a mod's
components is its tp2, read the way WeiDU reads it (`tra.describe`: 9,889 of
9,889 names identical to WeiDU's). A mod not yet downloaded has no tp2 here.
The catalogues the tool already reads differ: lcc-docs lists mods, not
components; krion64's per-mod records list components with WeiDU numbers
(`wc`), SUBCOMPONENT groups (`g`, named by `scn`), same-mod requirements
(`rd`) and removed components (`gone`).

Measured against WeiDU 251's own `--list-components` on 105 real mods
(`tools/krion_components_benchmark.py`): of 1,529 components WeiDU lists,
krion64 has 1,471 under the same number; 58 are missing from it (7 of them it
marks as removed though the tp2 still offers them), 13 it lists are not in the
tp2, and 85 mods are identical. 14 of the mods have no krion64 record.

### Decision

- `choices.py` gives each mod's components per tp2 and says where they came
  from: `tp2` - the staged mod's own tp2, which alone decides once the mod is
  staged - else `krion64`. A component removed (`gone`) or hidden
  (DEPRECATED) is not offered.
- `api.mod_choices(game, ...)` is list_mods' entry plus `tp2s`, filtered to
  the game (a mod whose games are unknown is kept), from the same community
  data cache a run uses.
- A mod with no known components cannot be chosen yet: a selection names
  components, and they are not guessed. Its row says so.
- The choice is `selection.json` (ADR-0030), written by `api.save_selection`
  through selection.json's own checks; the CLI reads it with `--selection`.

### Consequences

- About 4% of components are not offered before download, and a few offered
  ones no longer exist. A choice made from krion64's records is checked again
  against the tp2 once the mod is staged (the plan's own checks).
- The selection screen works offline from the last good data, and needs no
  download to start.

### Amendment (2026-12-30): `rd` is said, never ticked

`rd` is a position in the record's `co[]`, and positions move. In krion64
932d204, 67 components of stratagems (the AI ones) have `rd = 67`; `co[67]` is
now #4217 "Ammo Removal", and #5900, which they need, sits at 75: choosing the
AI ticked the ammunition removal. Nothing in the data shows it.

Measured against the mods' own tp2s, 175 `rd`: 45 confirmed, 67 contradicted
(stratagems), 16 with no such declaration in the tp2, 47 whose tp2 was not
read. So what comes from `rd` is **shown** ("may need") and never ticked. What
a staged tp2 declares is ticked: `REQUIRE_COMPONENT`, a single
`MOD_IS_INSTALLED`, or SCS's "installed, or its flag is set". `x`, the other
list of positions, is read nowhere in this tool.


---

## ADR-0036 — Each community source is used for what it measures best

**Status**: accepted
**Date**: 2026-10-22

### Context

Three community projects describe the same mods, and the tool already reads
all three (ADR-0032): lcc-docs (the mod list, every known URL, a status and a
rating), krion64 (components, conflicts, install order, a scan of each
repository's latest release) and BigWorldSetup-NG (rules, and per mod an exact
file with size, platform and often a sha256, components, and the answers to
some WeiDU prompts). The question was whether downloads, and the wizard's
choices, should come from more than one of them, and from which for what.

Measured on 2026-10-22 over the mods for BGEE, SoD, BG2EE or EET (hidden and
absorbed ones left out), with `tools/download_sources_benchmark.py --bws ...
--probe` and `tools/krion_components_benchmark.py ORACLE KRION BWS`. Data:
lcc-docs 6d73f777df (last commit 2026-10-17), krion64 a8d17c4d5e
(2026-10-19), BWS-NG f7befca607 (2026-02-24, eight months old).

| | lcc-docs | krion64 | BWS-NG |
|---|---:|---:|---:|
| mods | 1,148 | 813 | 412 |
| with a GitHub repository | 852 | 651 | - |
| an exact file, and its sha256 | 11 direct archives without a repository | - | 409, 335 |

**Repositories** (lcc-docs and krion64, 665 mods both know): 428 name the
same one, 113 differ. Of those, krion64's is gone in 27 and lcc-docs' in
none; 23 are one repository under two names (a rename GitHub redirects); of
the 63 different live ones lcc-docs' has the newer last commit in 51,
krion64's in 11, one ties. The usual pattern is SHS's move from
`SpellholdStudios` to `Spellhold-Studios`. 148 mods only krion64 knows, 95 of
them with a repository. One krion64 record names a repository that cannot exist
(`...Lanthornhttps:`) while its URLs name the live one, so a record's `gh` is
read through the same URL check as any other URL.

**Exact files** (BWS-NG; tools with no tp2, such as WeiDU itself, left out):
279 of the 280 GitHub release tags it pins still exist (one repository is
gone). Against krion64's latest scanned release, the version it pins is the
same for 177 mods, older for 48 and newer for 3; 7 are spelled so they cannot
be compared ("8" against "v8_EE"), 35 are branch archives (always the newest)
and 142 have no scanned release.

**Components**, against WeiDU 251's own `--list-components` (ADR-0035): on
the 67 mods all three know (1,089 components), krion64 has 1,047 and BWS-NG
1,023; their union has 1,057 and brings 8 the tp2 does not have. Over every mod
it has a record for, krion64 has 1,471 of 1,529 (105 mods).

**Prompts**: only BWS-NG describes WeiDU prompts as data (`sub` components with
options and a default), for 4 components across its Enhanced Edition mods
(printed by the download tool).

### Decision

- **Where a mod is found** (repository, landing page): the manifest, then
  lcc-docs, as today. krion64's URLs are not added: on disagreement they are
  dead or older far more often.
- **Which file, and its checksum**: BWS-NG's exact file and sha256 verify the
  version they pin (as today). In the wizard's download phase BWS-NG's file
  becomes a candidate only when its version is the newest known; otherwise
  the repository's newest release wins and the BWS-NG checksum does not apply.
- **Components before download**: krion64, as ADR-0035. BWS-NG is not merged
  in: the union would add 10 of 1,089 components (0.9%) and 8 the mod does not
  offer.
- **Prompts**: BWS-NG is the only structured source, and covers 4 components.
  Drop-downs for prompts are built with M4, where recorded answers are used
  to install; a selection does not carry answers yet.
- **Rules and order**: BWS-NG's rules, krion64's records and order, as today.
- The 148 mods only krion64 knows are the case for using its repository as a
  third download candidate later, checked as any other (the archive must
  contain the right tp2).

### Consequences

- No behaviour change now. The measurements are reproducible with the two
  tools and go stale with the data; they are re-run before the download phase
  relies on them.
- 27 mods would resolve to a dead repository if krion64's URL were preferred,
  and 48 of the 228 comparable BWS-NG pins (one in five) would install an
  older release than the newest; both are avoided.
- BWS-NG's age (eight months at the time of writing) is reported by the data
  cache like any source's; it is a reason to prefer it for checksums of what it
  pins, not for what is newest.

---

## ADR-0037 — The authors' own install order is read before download

**Status**: accepted
**Date**: 2026-10-22

### Context

Project Infinity (PI, github.com/ALIENQuake/ProjectInfinity, 0.10.7; its wiki
pages "Adding metadata for mod", "Sorting Order feature", "Install Order
Groups") brings three ideas to install order:

1. A **metadata ini** beside the tp2 (`<tp2 name>.ini`, `[Metadata]`): identity
   and links, `LabelType`, and the author's own `Before`/`After` - other mods'
   tp2 names. It has no field for component conflicts.
2. A **Sorting Order** file the player writes: `Ascension *`, `Ascension 101
   102` - it sorts only what is chosen, and a component named on its own line
   leaves its mod's `*` line.
3. **Install Order Groups** the player arranges by hand: krion64's categories
   already play that part.

The tool read the metadata ini only from a staged mod (modmeta.py, ADR-0016).
But the order is planned, and the wizard judges conflicts, before anything is
downloaded; then only the community rule sets speak. LABELs are already read
(pi.py), so `LabelType` adds nothing.

Measured with `tools/pi_metadata_benchmark.py` on the 103 mods of the real
install (krion64 a8d17c4, BWS-NG f7befca): 85 ship a metadata ini; they state
314 order pairs. krion64's order agrees with 239; a rule (BWS-NG or krion64)
already covers 34 of the others; 22 span the two EET game phases; **19 are
known only to the author**: 7 contradict krion64's order (Region of Terror
after IWD1_EET and IWD2_EET; Kivan before Adrian; Deities of Faerun before
Tome and Blood; Homeward Bound before Crossmod BG2; JA#BGT AdvPack and
Transitions before Baldur's Seatower) and 12 name mods krion64 does not place.
Two of those name a mod by its display name ("Coran in BG2") and order nothing.

### Decision

- `premeta.py` fetches a planned mod's metadata ini before download: from the
  repository lcc-docs names (ADR-0036), else krion64's, at its default
  branch: beside the tp2, named after it with or without `setup-`, ignoring
  case. PI runs where case does not matter and GitHub does not: Region of
  Terror ships `RoT/rot.ini` beside `setup-RoT.tp2`, Deities of Faerun
  `Deitiesoffaerun.ini` beside `DeitiesOffaerun.tp2`, and a WeiDU log may spell
  `ASCENSION/ASCENSION.TP2`. The likely spellings are tried on
  raw.githubusercontent.com (no API quota); on a miss the folder is listed
  once (GitHub's contents API) and matched ignoring case, and only a listing
  records "no ini". At most 1 MiB, read as text with the same parser as a
  staged ini, never executed. Found and not-found are cached in the data
  cache, by mod and repository, for a week; an ini cached from another
  repository than the catalogue names today is not used.
- A network error is the network's, not the file's: nothing more is asked in
  that run, every mod still to ask backs off for an hour, and what was found
  before is kept. Requests are tried once with a short timeout, so the
  wizard's check, which asks after every change, costs seconds offline.
- `--fetch-metadata` asks for it in a run; the wizard's conflicts check asks
  for what is chosen. A fetched ini is used by every run once cached - its
  `Before`/`After` become order rules keyed by the tp2 name, with the
  author's file named as their origin - for the mods not staged; a staged
  mod's own ini wins. With `--no-default-data` the cache is used only when
  the run asked for it.
- `--sorting-order FILE` reads a PI Sorting Order file as order rules between
  consecutive lines of what is chosen; what is not chosen is skipped, nothing
  is added, and a component already placed by an earlier line stays there.
  It is the player's own: a staged mod's ini replaces the community's order
  rules about that mod, never these. A contradiction with another rule is
  reported as any order conflict is, not silently won.
- Install Order Groups and `LabelType` add nothing here and are not adopted.

### Consequences

- 19 order pairs per 314 (6%) reach the plan and the conflicts check before
  download; the 7 that contradict krion64 move mods where their authors put
  them.
- Per planned tp2, once a week: up to 8 small requests to
  raw.githubusercontent.com (the likely spellings; usually the first hits),
  and when none hits - an ini spelled otherwise, or no ini at all, the common
  case - a listing on GitHub's API of the root and of each level of the tp2's
  folder (two or three for the usual paths). That
  API allows 60 requests an hour without a credential (the tool's GitHub
  credential is used when it has one), so a large selection without one fills
  in over several hours: the quota is treated as the network being down, and
  what is left backs off for an hour. Offline, the cache is used; without it,
  the plan is what it was.
- One folder can hold several tp2s (EET's holds EET.tp2 and
  EET_end/EET_end.tp2); each has its own ini, wanted, cached and keyed by its
  own tp2 name. An error of one repository (a 451, a file over the cap) backs
  that tp2 off for an hour and keeps what it found before; it never stops the
  others. A 401 (a credential GitHub refuses) and a 403 or 429 (GitHub's
  quotas, the secondary one included) stop the run like a network failure.
  *Amendment (2026-10-23, GUI-AUDIT item 45):* a secondary limit is first
  waited out in `net.py`, as GitHub's docs prescribe (Retry-After, else one
  minute and then longer, over the run's retries - three by default); only
  one that outlasts them reaches here and stops the run. A Retry-After over
  five minutes is not waited out but stops at once (retrying sooner than
  GitHub asks prolongs the limit), and every wait ends when the run is
  cancelled.
- An author's ini can be wrong or old, like any rule source; its order rules
  carry the file as their origin, so a finding says whose claim it is.
- Component conflicts get nothing from PI: its format has no such field.
- *Amendment (2026-10-22).* The case-insensitive listing is checked against
  the real GitHub by `mod-metadata.yml` (`tools/premeta_live_check.py`), on
  pull requests that touch the fetch and weekly; until then it had been tested
  only with fake clients.

---

## ADR-0038 — The wizard's install order is the run's plan, and the player's order is a Sorting Order file

**Status**: accepted
**Date**: 2026-10-22

### Context

Phase 3 of the wizard (GUI-AUDIT item 17) shows the install order and lets
the player change it. Two things had to hold: what the page shows is what the
run will install, and a change the player makes reaches the command line too.

An EET build is two installs: mods for BG1 go on BG:EE before the conversion,
the rest on the EET game. The wizard saved one EET install, so the plan could
only report the BG1 mods as "in the wrong log", and splitting them later
would have renamed every finding's install - and with it every id a
decisions.json holds (ADR-0033).

### Decision

- **The selection is split where it is made.** For EET, `save_selection`,
  the conflicts check and the plan all build two installs - BGEE with the
  components krion64 files under a pre-EET category (per component where it
  places one apart), EET with the rest. Without krion64's data, one install,
  as before. The same selection is judged the same way everywhere.
- **The page is the plan.** `api.selection_plan` runs the planner a run with
  `--selection --plan-order` runs, on the same data, and returns each
  install's units in order: rule-placed ones marked (`constrained`), those an
  order rule still objects to marked (`flagged`), cycles and violations as
  text. A cycle names every unit left when it was broken, so it is reported,
  not marked.
- **The player's order is a Sorting Order file.** Dragging writes the whole
  order shown as `install-order.txt` in Project Infinity's format (ADR-0037)
  - `tp2 *`, or `tp2 N N` for a mod split across the order - and names it in
  the project's ini as `sorting_order` (read relative to the ini), so a run
  with that ini, `--selection selection.json` and `--plan-order` plans the
  same order. A test checks the page's order against the run's written logs.
  The ini is written first, so a project whose ini cannot be written keeps
  no order the command line would not see. The conflicts check of phase 2
  judges the same order. A rule-placed unit is one an order rule other than
  the player's own places: the hand order ties every unit to the next. It goes on top of the rules; a contradiction is shown as a
  violation or a cycle. "Use the computed order" deletes the file and the
  ini entry.
- Moving a mod between installs is not offered: which game it goes on is
  krion64's category, not a preference.

### Consequences

- The order the player sees, the order the CLI writes and the order PI would
  apply from the same file are one order.
- A hand order fixes every unit's place relative to its neighbours, so later
  rule changes show up as contradictions rather than silent moves; using the
  computed order again is one click.
- An EET selection.json now holds two installs; the selection page reads both
  back (a BGEE install alone is a BG:EE build, not EET's first phase).
- A finding's id names its install, so decisions saved by the unreleased
  phase-2 panel for mods of the BG:EE phase are reported stale once and must
  be made again. The panel offers to forget stale decisions (asked first;
  amendment, 2026-10-22), so they do not stay in the file for ever - only
  those the current, finished check calls stale, and none when no rule was
  checked (with no community data every decision would look stale).

---

## ADR-0039 — The wizard downloads through the command line's run, and with no manifest the community catalogue is the source

**Status**: accepted
**Date**: 2026-10-22

### Context

Phases 4 and 5 of the wizard (GUI-AUDIT item 18) are BWS-NG's Download and
Extraction. Two facts shaped them.

1. In the engine they are **one step per mod**. `Runner._attempt` downloads
   one archive, checks its sha256, unpacks it to a staging folder, checks it
   holds the tp2 it must, and only then moves it into the target. Extraction
   cannot start before its download ends and is not done for a mod apart from
   its download.
2. **A run needed a manifest** (`mod_downloads.json`). A wizard user has none:
   they chose mods from the catalogue, not from a file. Every mod the manifest
   lacks went to `unresolved`. With a catalogue the runner did try those mods
   through it (ADR-0009), but the run still refused to start without a
   manifest file.

A measurement found a third fact. lcc-docs records a mod that ships several
tp2s in one field, `EET;EET_end;EET_gui`, and the catalogue reader took that
as one name. **EET itself was never found in the catalogue**, by the
command line either.

### Decision

- **One page, "Download and extraction".** Each mod's row says which step it
  is at: downloading (bytes of total), extracting, done, already there,
  failed, no download found, cancelled. Splitting it into two pages would
  show a sequence the engine does not have. The phase list becomes Game and
  folders, Mod selection, Install order, Download and extraction,
  Installation (M4).
- **A new progress event**, `mod_extracting`, is emitted when a download is
  complete and verified and its archive is being unpacked. It is additive to
  events schema v1: a consumer that ignores unknown events is unaffected.
- **`api.download_selection(folder, on_event, cancel, only)`** is the run
  `iemod-fetch --config FOLDER/iemod-fetch.ini --selection
  FOLDER/selection.json` makes in FOLDER. `api.project_settings(folder)`
  builds those settings. The project ini's values go over the defaults, and
  its paths (target, manifest, catalogue, rules, ...) are read relative to the
  project. The selection is what is wanted: a WeiDU log or a list named in
  the ini is ignored. It is always a real download, never `check_only` or
  `dry_run`.
- **With no manifest, the community catalogue is the download source.**
  `Settings.manifest = None` (a project ini without `manifest`) gives an
  empty manifest, and every mod is found through lcc-docs from the data
  cache, then trusted-owner discovery. A candidate must still contain the
  right tp2. With neither a manifest nor a catalogue, the run stops with
  "no download source". The command line's default `mod_downloads.json`
  becomes optional in the same way: when that file is absent and a
  catalogue is present, the catalogue is the source, so the wizard and the
  command line agree in the same project. A manifest named on purpose
  (`-m FILE`) must exist; a typo is an error, never a silent switch. (Typing
  `-m mod_downloads.json` is the default itself, and is read the same way.)
- **What only a plan uses** (`language_preference`, `bgee_dir`,
  `bg2ee_dir`, `decisions`, ...) is refused without `--plan-order` only when
  given on the command line with a value the config file does not hold. An
  EET plan given one game folder warns that the folders were not checked.
  The wizard's project ini holds the game folders
  and languages for every run in the project, and a BG:EE or BG2:EE project
  names one folder. Before this, every command-line run in a wizard project,
  and the wizard's own download, stopped on them. The download clears them,
  and the ini's `all_manifest_entries` and `only`: the selection is what is
  fetched.
- **A multi-tp2 catalogue record is found by each of its tp2s.** When several
  records share a tp2, the one whose repository is named after the mod wins
  (EET over EET_Android).
- **Nothing starts until the player clicks Download**, because it uses the
  network and the disk.
  - **Cancel** stops the downloads at their next chunk; what finished stays.
  - **Running again resumes**: a mod already there and verified is skipped.
  - **"Retry the failed"** runs `only` those mods.
  - **Next** is enabled once every mod is done or already there.
  - **Back** is locked while a download runs.
  - A **new selection** starts the phase again; a mod added since was never
    downloaded.
- **The run's events** come from its worker threads. They reach the page
  through a queued Qt signal, and each mod's byte count at most ten times a
  second, so a fast network cannot flood the window. Quitting cancels a
  running download before the application waits for its threads.

### Consequences

- The wizard and the command line fetch the same mods from the same sources
  into the same folder. Stopping in one and carrying on in the other works,
  because the state is the target folder.
- Measured on the supplied 145-mod EET WeiDU.log against lcc-docs alone
  (2026-10-22):
  - 138 mods have a candidate: 114 a GitHub repository, 1 a direct archive
    link, 23 only a landing page.
  - 7 have none. Their WeiDU folder is named otherwise in lcc-docs
    (`questpack` / `d0questpack`, `Reflections` / `Reflections_of_Destiny`,
    a typo `Brislelick`), or their record carries no URL.
  - Before the multi-tp2 fix, EET was among the misses.
  - The supplied manifest covers 135.
  - How many candidates hold the right mod can only be measured by
    downloading them. That needs the GitHub API and the mod sites, which a
    session sandbox cannot reach: its proxy refuses every repository the
    session was not given, and the forum hosts. `download-sources.yml` makes
    the measurement on GitHub's runners. Its first run (2026-10-22):
    - **catalogue only**: 135 of 145 mods resolved to a candidate (86 a
      release asset, 28 a branch snapshot, 20 a landing-page link, 1 a
      direct archive); 10 not: 5 that lcc-docs names otherwise, 2 records
      with no URL, 3 landing pages that answer 403 to a script
      (gibberlings3.net, shsforums.net, nexusmods.com);
    - **with the manifest**: 139 of 145;
    - **20 real downloads** of the catalogue's candidates: 14 installed, each
      archive holding the tp2 it must; 4 were over the run's 300 MB cap
      (BGGO, Autumn's Twilight, Classic Movies, Aura: big, not wrong); 2
      failed because downloads.weaselmods.net answered its download link with
      an HTML page, not the archive. About 20 of the log's mods are
      WeaselMods'; that is the next defect to fix, with the manifest too.
  - *Amendment (2026-10-23).* `tools/landing_probe.py`, run by the workflow
    on the real pages, showed why: WeaselMods runs WordPress Download
    Manager, which draws the button by script, and the page's own link to
    itself was taken for the file. `?wpdmdl=<post id>` on the package page
    answers the zip (Alabaster Sands: `AlabasterSands-v2.0.zip`, 16 MB); the
    resolver now gives that, and never a link to the page itself. Measured
    after the fix: 135 of 145 resolve through lcc-docs alone, the 20
    landing-page candidates now WeaselMods' real files; of 20 real downloads
    16 installed - Alabaster Sands and The Bloodied Stings of Barovia among
    them, each holding its tp2 - and 4 were over the run's size cap.
  - Measuring in the sandbox anyway found three defects, fixed here: a mod
    the catalogue could not resolve said only "entry has no url and no
    github repository"; a link typed with accents crashed the mod; a bare
    403 was called a rate limit.
  - *Amendment (2026-10-23, the owner's decision) - a forum's file comes
    last.* Real downloads of all 145 mods, with 7-Zip and unar installed,
    with GitHub out of reach, found the Beamdog threads lcc-docs lists to be
    the weakest source of all: the files scraped from them were not the mod
    for 8 mods (a save game, `.debug` logs, a sound file, a patch, another
    mod), and the two that were came years behind their authors - Ascension v1.5 BETA for 2.1.0, Finch v4.0
    for v6.0 - with nothing to say so; the tp2 check cannot tell an old
    copy from a new one. A forum thread or a file attached to one
    (`urls.is_forum_post`: a `forums.` host, a `topic`, `discussion` or
    `threads` path segment, `viewtopic.php`, XenForo's `index.php?threads/`)
    is now tried after the entry's own direct links, its
    repository and its other pages, and a mod installed from one carries an
    advisory naming the post and the version the mod declares. It is not
    refused: for some mods a forum post is the only copy left, and the same
    tp2 check still gates it. When a downloaded archive is not the mod, each
    of the entry's other sources gets its turn (GUI-AUDIT M7 items 54, 58).
    And a copy from anywhere but GitHub is compared with the latest release
    krion64's weekly scan names for the repository called like the mod (a
    repository named otherwise is never offered); when that release is plainly
    newer by `versions.newer_release` - never on versions it cannot rank, a
    release candidate over a release, or a date over a version - the
    record carries it as `newer` and the run tells the player to re-run
    with `--take-newer FOLDER` (or `all`). Offered, not taken: the player
    decides, as ADR-0005 wants, and a front end can make it a button. Taken,
    it is that release or nothing: the catalogue's other sources would only
    bring back the copy being replaced (item 59).
- Landing pages are the weakest source: a scrape can find no archive. Those
  mods come back as "No download found", which the player can retry or fix
  with a manifest entry.
- `--list-mods` now lists EET, EET_end and EET_gui separately. Before, they
  appeared as one key that no tp2 had.

## ADR-0040 — The wizard ships as a PyInstaller folder per OS, zipped, attested, with Qt's LGPL notice

**Status**: accepted
**Date**: 2026-10-23

### Context

GUI-AUDIT item 20: a player should run the wizard without installing Python
or PySide6. Three constraints shaped it.

1. **Qt and PySide6 are LGPL-3.0-only.** Distributing them is allowed when
   they stay dynamically linked, the user can replace them with their own
   build (LGPL-3.0 section 4), the licence text travels with them, and their
   source is offered.
2. **The command line stays standard-library only** (ADR-0001, the `.pyz`).
   The wizard bundle must not change what the `.pyz` holds or needs.
3. **Runners.** GitHub's macOS runners started no job from 2026-10-21 to
   2026-10-23; the owner made macOS informational in CI. A release must not
   wait on them.

### Decision

- `packaging/gui_bundle.py` builds with PyInstaller **one folder**
  (`--onedir --windowed`), never one file: Qt's libraries stay separate files
  under `_internal/PySide6`, which a user can replace. A one-file build
  unpacks to a temporary folder on every start, which makes replacing them
  impractical.
- The folder carries `LICENSE` (MIT), `licenses/LGPL-3.0-only.txt` and
  `licenses/GPL-3.0-only.txt` (the SPDX texts), and `NOTICE-Qt.txt`, written
  at build time with the Qt, PySide6, PyInstaller and Python versions really
  bundled and where their source is.
- The zip is unpacked again, as a player would, and the program in it is
  started once with `--check`, offscreen: it opens the main window, quits
  through the normal shutdown path and prints `ok`. A build or a zip that
  cannot start fails the release, not a player's machine.
- The zip, `iemod-fetch-gui-<os>-<arch>.zip`, is deterministic (sorted
  entries, fixed timestamps): the same folder gives the same bytes. Symbolic
  links stay links (a `.app`'s frameworks, Linux's names for Qt's libraries):
  as copies they made the Linux zip 89 MB instead of 60 MB and left two files
  to replace for one library. `unzip` and desktop archive tools restore them;
  Python's `zipfile.extractall` does not, and the program then fails to load
  Qt. Windows builds hold no links.
- The release workflow builds it, PyInstaller pinned, in a `gui` job on
  **ubuntu-latest and windows-latest**. **macOS is a workflow of its own**,
  `release-macos.yml`: a runner that never starts leaves a job queued, not
  failed, and a queued job in `release.yml` kept its run - and with it the
  `release` concurrency group, so the next release too - waiting;
  `continue-on-error` does not help. Every six hours it looks at the latest
  release and, when that has no macOS bundle and its tag has the packaging
  script, builds it from the tag, attests it and attaches it with its own
  `.sha256`; `workflow_dispatch` does it for a named release. A schedule, not
  `workflow_run`: nothing from another run is trusted. The zips are attested with the other
  assets (build provenance), listed in `SHA256SUMS` and attached to the
  GitHub release. They are not uploaded to PyPI.
- On macOS the build is a `.app`; its Qt frameworks hold symbolic links
  (`Versions/Current`), which the zip keeps as links, not copies. The licence
  files go into `Contents/Resources` after PyInstaller signed the app, so it
  is signed again, ad hoc, and the signature verified. The M3
  criterion "the PyInstaller build starts on all three OSes" is met where
  the runners run; a release with no macOS bundle says so by its absence,
  and macOS players can always `pip install "iemod-fetch[gui]"`.

### Consequences

- The Linux zip measured 60 MB locally and 83 MB in the 3.0.0 release (the
  runner's PySide6 wheel is bigger); the Windows one 48 MB. Qt modules the
  wizard does not use are excluded to keep them there.
- A macOS bundle reaches a release up to six hours after it, or never while
  the runners do not start; the release says so in its notes.
  - *Amendment (2026-10-23).* `release.yml` now starts `release-macos.yml`
    for the new tag (`macos-bundle`, `workflow_dispatch` with the run's own
    token, `actions: write` on that job only), so the bundle normally arrives
    minutes after the release. The dispatch only queues the run - nothing
    waits for a macOS runner - and the six-hourly check remains for a run
    that fails or never starts. A dispatch from this session's GitHub
    integration was refused (403), which is why the release does it itself.
    The dispatched, scheduled and hand-started runs share one concurrency
    group and never run at once, and the upload asks again for a macOS
    bundle first: a published one is never replaced (review of #46: two
    runs could each build and upload, leaving a zip and a `.sha256` from
    different builds). Only a zip counts as attached, and it is uploaded
    before its `.sha256`; a zip whose `.sha256` failed to upload gets it back
    at the next check from the digest GitHub records for the asset, without
    a rebuild or a download.
- The bundles carry no publisher signature and the macOS app is not
  notarized: Windows SmartScreen warns, and macOS refuses the downloaded app
  until the player allows it (System Settings, Privacy & Security, Open
  Anyway). Signing needs certificates the project does not have.
- The Linux bundle needs the system's X11/Wayland and font libraries that
  any desktop has; it is built on the runner's Ubuntu, so a much older
  distribution may lack a newer glibc.
- `--check` is a supported flag of `iemod-fetch-gui`, tested in CI
  (`tests/gui/test_check.py`); the bundle helpers are tested without
  PyInstaller (`tests/test_gui_bundle.py`).

**Amendment (2026-12-22) - a bundle finds the distribution's CA certificates.**

*Context.* Driving the packages in CI (#145, run 51137240383) showed that every
https download failed with `CERTIFICATE_VERIFY_FAILED` on Fedora 45 and Arch
(AppImage) and in the Flatpak. PyInstaller carries the build system's OpenSSL,
and Ubuntu's looks for certificates in `/usr/lib/ssl`, which those systems do
not have. The published 4.1.0 command-line zip does the same on Fedora, Arch
and openSUSE. `--check`, `--version` and `--help` open no connection, so no
release check saw it.

*Decision.*
1. `net.https_context`, the one context every connection of the tool uses
   (`HttpClient._opener` is its only opener), loads the distribution's own
   certificates when OpenSSL's folder is not there or holds none it opens. In
   order:
   `/etc/ssl/certs/ca-certificates.crt` (Debian, Ubuntu, Arch, Fedora 45),
   `/etc/ssl/ca-bundle.pem` (openSUSE), `/etc/ssl/cert.pem`,
   `/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem`,
   `/etc/pki/tls/certs/ca-bundle.crt` (gone from Fedora 45: older ones and
   RHEL), then the folder `/etc/ssl/certs`.
2. SSL_CERT_FILE and SSL_CERT_DIR come first: the user's word is not added to.
3. Verification is never turned off. With no certificate at all, the error says
   so and names SSL_CERT_FILE.
4. `--check-https`, on the command line and the wizard, makes one verified
   request; any HTTP answer proves it, a proxy's 403 or a 503 too. The release
   makes it from both Linux bundles in Debian trixie, Ubuntu 24.04, Fedora, Arch and openSUSE Tumbleweed
   (`tools/https_in_distros.sh`), and from the Flatpak in its sandbox. A network
   that fails is tried up to three times there; a TLS error is final.

*Weighed.* certifi, a copy of Mozilla's certificates in the bundle: a new
dependency, stale between releases, and blind to a certificate the user's
organisation added. truststore: on Linux it makes this same search of known
paths, for one more dependency.

*Consequences.* Each distribution's certificates and its updates are used. A
distribution with another path needs SSL_CERT_FILE, or a line here. On 4.1.0,
`SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt` (openSUSE:
`/etc/ssl/ca-bundle.pem`; Fedora before 45 and RHEL:
`/etc/pki/tls/certs/ca-bundle.crt`) works round it: tried on Fedora
45, Arch and openSUSE.

## ADR-0041 — A mod's install place by its kind: measured, and only where the sources agree

**Status**: accepted
**Date**: 2026-10-23

### Context

GUI-AUDIT M5 asks for the kind of a mod (interface, graphics, quests, NPCs,
kits, AI, portraits, after EET_end...) in the selection and in the order.
`tools/order_sources_benchmark.py` measured every source on its real files
on 2026-10-23 (krion64 at its HEAD, BWS-NG at its HEAD, lcc-docs' db):

- **krion64 is the Infinity Mod Forge** (its README), so the Forge and
  Infinity Mod Runner add no source. Its 813 mod records (846 tp2 names) sit
  in 26 install categories, in install order, with a position inside each; 240 components
  are filed in a category of their own (`cat`, already used to split a mod).
  Its free tags (npc 250, story 217, tweak 124, ...) are descriptive only.
- **BWS-NG** classifies 426 mods (430 files; WeiDU and three helpers have
  no tp2) in 15 categories (quest, gameplay, kit, npc, npcx, smith, spell,
  portrait, ui, ...) - lcc-docs' taxonomy - and, more useful, keeps a
  **complete install sequence per component** for EET's BG2 phase: 3,232
  components of 364 mods. iemod-fetch has used only its 34-entry BG1 (SoD)
  phase, for what goes before the EET core (M2).
- **lcc-docs** classifies 1,290 mods for the EE games in 16 categories; 546 of
  them krion64 does not place. **Project Infinity**'s metadata ini carries a
  `Type`, which lcc-docs reads into its categories; PI adds nothing of its own.
- Overlap by tp2: krion64 and BWS-NG 381 mods, krion64 and lcc-docs 744.
  BWS-NG's sequence places only **26** mods krion64 does not (its files name
  45, 19 of them outside the sequence); 7 of the 26 are portrait packs.
- **The two orders disagree on 21% of pairs**: of the 3,082 components both
  BWS-NG's sequence and krion64 place, 992,309 of 4,747,821 pairs go the other
  way round - 21.5% leaving out the 129,148 pairs krion64 ties (it gives every
  component of a mod one place, so order within a mod is not compared). Two
  curated orders, both installed by many players.
- **The supplied log (146 mods, 780 components) is the Forge's own output** (its header: "Infinity
  Mod Forge v4.1.0"): krion64 disagrees with it on 47 of 298,378 pairs
  (0.02%), BWS-NG on 7.6%. It is not an independent player's order, and M5's
  criterion "inversions against the player's order" measured nothing.
- How decisively a category maps onto krion64's install categories, over the
  mods both classify (lcc-docs / BWS-NG):

  | Kind | Share to the top krion64 category |
  |---|---|
  | interface / ui | 92% / 100% INTERFACE |
  | cosmetic | 90% / 92% GRAPHICS |
  | kit | 87% / 87% KIT & CLASS MODS |
  | recruitable NPC, one-day NPC | 85-97% NEW NPC MODS |
  | smith and merchant | 85% / 89% ITEM ADDITION MODS |
  | quest | 56% / 59% QUEST MODS BG2 (the rest BG1, ToB) |
  | portrait and sound | 58% / 64% PORTRAITS (the rest MUSIC & AUDIO) |
  | spells and items | 52% / 48% ITEM ADDITION (the rest SPELL MODS) |
  | NPC (other), NPC expansion | 66% / 55% NPC EXPANSIONS |
  | gameplay | 34% / 30% POST-TACTICAL TWEAKS (24 / 11 PRE-TACTICAL) |
  | conversion | 50% / 50% POST-TACTICAL QUESTS |
  | tactics, patch, utility | under 50% |

### Decision

1. **Precedence unchanged**: the player's Sorting Order, then the authors'
   inis, then BWS-NG's rules, then krion64's place. Nothing below overrides
   them.
2. **A mod krion64 does not place** takes, in this order:
   - its place in **BWS-NG's sequence**, carried onto krion64's order: right
     after the nearest component before it that krion64 also places
     (26 mods today);
   - else its **kind**, only where the mapping is decisive - interface,
     cosmetic, kit, recruitable and one-day NPCs, smith - and quests split by
     the games the source lists (a BG1-only quest to QUEST MODS BG1); the
     share of the measured mapping is shown with it;
   - else no place: it stays where the selection has it, and is marked "no
     place: its kind does not decide one" (gameplay, tactics, patches,
     utilities, conversions, mixed spell-and-item mods). Never a guess.
   Each placed mod names its source in the order page, the plan summary and
   the JSON plan.
   *Done for the kind (GUI-AUDIT item 27):* `kinds.PLACES`, the table
   above re-measured on the 2026-10-23 data; a quest split by its games is
   right for 97 of 132 (73%). Of 1,071 classified mods krion64 does not
   place, 445 are placed and 626 are not; on the 397 krion64 places, the
   kind names krion64's own category for 351 (88%). *BWS-NG's sequence,
   first, done too:* krion64 places a whole mod, not its components, so
   "the nearest component before it" is read as the nearest one in its
   mod's first run of the sequence, and the one after is asked too - where
   the two are in different categories, or there is none after, the
   sequence decides nothing. Of the 26 mods after the EET core krion64
   does not place (30 in the bg2ee sequence, 4 before the core), 16 are
   placed by the sequence, 3 by kind, 7 say why not; where a kind would
   also place one of the 16 (9), the two agree on 8. Measured on BWS-NG's
   ids, not on logs.
3. **The 21% disagreement is shown, not settled**: where the plan orders two
   chosen components the other way round from BWS-NG's sequence, and no rule
   decides, the order page marks the pair "BWS-NG installs these the other
   way round" - information for the player, no reorder.
4. **The selection** gets a kind filter: lcc-docs' and BWS-NG's categories,
   with krion64's install category and tags beside them; a disagreement
   between sources is shown.
   *Done (GUI-AUDIT item 26):* `iemod_fetch/kinds.py` maps both spellings
   onto one vocabulary (all 15 BWS-NG codes on 430 records, lcc-docs' 17
   labels - the 16 above for the EE games, and GemRB), looked up ignoring
   case and Unicode composition; a label it does not know is shown as it
   is and makes no disagreement. On the 2026-10-23 data, 1,843 mods have a
   kind and one disagrees (turnabout: lcc-docs quest, BWS-NG gameplay).
5. **M5's validation** is restated: the plan's places are compared with
   BWS-NG's sequence (independent of krion64), not with a Forge-written log;
   and a plan placed by kind installs with the real WeiDU in the mock EET job.
   *Done (GUI-AUDIT item 29):* `tools/places_check.py`, nightly in the
   community-data workflow, fails on a category the tables do not map or a
   sequence that lost its shape, and measures the 146-mod log against
   BWS-NG's sequence (9,380 of 123,753 pairs the other way round, 7.6%, with
   and without the places - the log is the Forge's own); the mock EET job
   installs a plan reordered by kind with the real WeiDU.

### Consequences

- Measuring found a bug: a tp2 name with dots of its own
  (`www.urstuff2athkatla.tp2`) was keyed `www`, because the catalogue stripped
  an extension from a name that had none left, so such a mod was never
  placed. Names without `.tp2` (catalogue titles, folders, Sorting Order
  lines) now go through `ordering.name_key`.
- The mapping table is data in the repository (`iemod_fetch/kinds.py`,
  item 26). It is checked every night against the live sources
  (`tools/places_check.py` in the community-data workflow, item 29): an
  unmapped category, a krion64 category a kind places into gone, a
  `games/eet.json` without its bg2ee sequence, or a count under its floor
  fails that workflow, not a run. In a run a new label shows as it is and
  makes no disagreement.
- BWS-NG's data is GPL-3.0 and is read at run time from the user's data cache,
  as the rest of it already is (ADR-0036); nothing of it is bundled, and test
  fixtures are written by hand to its schema.
- Measured figures go stale; the workflow's summary keeps them current, and
  this ADR records the day they were taken.

## ADR-0042 — A game folder's backup before installing, and a restore that deletes nothing

**Status**: accepted
**Date**: 2026-10-23

### Context

GUI-AUDIT M4 item 21: before mods are installed, the game folder is backed up,
and the backup can be restored. Until now the tool never wrote into a game
folder: it plans, fetches into `Mods/` and writes installer scripts for
mod_installer (ADR-0006, ADR-0022). A restore is the first operation that
changes a game folder, so it is held to ADR-0007's rule: nothing is deleted.

Infinity Mod Runner (MIT, a shipped Tauri installer) was read first. Its
selective backup copies `override/`, the root's `.ids`/`.bcs` and `chitin.key`
and the WeiDU logs; it records the top-level entries that existed, so a
restore can remove the side folders a mod creates; its restore deletes what
was added; its verification compares the file count and the total size, not
the contents. The EE games' `lang/*/dialog*.tlk`, which WeiDU changes, are
handled apart.

### Decision

- **What is copied** is what WeiDU changes: `override/`, every
  `lang/*/dialog*.tlk`, and every file at the folder's root (`chitin.key`, an
  older game's `dialog.tlk`, `WeiDU.log`, `weidu.conf`, the executable). Each
  copy's size and **sha256** are in the backup's manifest.
- **Everything else is listed** - every file's path and size, every folder
  (empty ones too) and every link - so a restore knows what an install ADDED
  anywhere (a mod folder, a new BIFF in `data/`) and what it CHANGED that was
  not copied.
- **Links are never followed, and nothing leading elsewhere is entered**: a
  symbolic link, a Windows junction or mount (a reparse point), a mount point
  - also a bind mount of the same disk, read from Linux's mount table - or
  another drive. Where a copied file or folder should be (`override/`, `lang/`,
  a root file) one stops the backup: it would be silently incomplete. Others
  are listed, left alone and reported; a restore that would have to move or
  write through one - on, above or below a path to put back - stops before
  changing anything (exit 1, also when only the plan is shown). Files mounted
  over a file count too.
- **Moves never use `shutil.move`**: across drives, or onto a mount, it copies
  a folder and then deletes the source tree - which emptied a mounted folder
  outside the game in the third review. A restore moves only files and links;
  across drives a file is copied, its size checked, and only then removed, and
  a copy whose source cannot be removed, or that fails part-way, is taken
  back. A folder where the backup has a file is emptied by the moves above
  it; its subfolders, empty by then, are moved aside as empty folders, and
  it goes.
- **Reparse points count as "elsewhere" only when they name another place**
  (the name-surrogate tag: junctions, mounts, links); a OneDrive placeholder
  or a deduplicated file holds its own content and is backed up.
- **Folders are compared by identity, not spelling** (device and inode of each
  parent): on macOS `~/games/bg2ee` is `~/Games/BG2EE`, and an alias or a
  mount of the game folder - or of any folder in it - is that folder, so a
  backup cannot be put inside it under another name.
- **A name is what the disk says.** Files found on disk are moved by their own
  path, whatever letters they hold (`\` and `:` are ordinary on Linux and
  macOS: a mod unpacked from a Windows-made zip, a save named "Chapter 2:
  ..."); only the manifest's names are checked, and on Windows those letters
  are refused there. A backup is checked as readable, and as holding one file
  per copy (a case-insensitive backups drive merges `X.ITM` and `x.itm`),
  before it is renamed into place.
- A backup is written as `<name>.partial` and renamed when complete: a backup
  that exists is whole. It may not be inside the game folder.
- **A restore deletes nothing.** It verifies the backup first (every sha256,
  and the manifest's shape and paths: relative, no `..`, no drive, no
  backslash - a damaged backup restores nothing), then MOVES what is in the
  way - files and links added since, and the current version of each file it
  puts back - into a `<backup>/displaced-<time>/` folder that restore made for
  itself (never shared, nothing in it replaced), then copies the backup's
  files back and checks each against its sha256. A folder is removed only
  when the moves - this run's, or those of a run cut short, recorded one path
  per line, before each move, in a journal of its own for each game folder
  (`restore-in-progress-<hash of the folder's path>.jsonl` in the backup: by
  path, since a drive plugged in again may change its device number), and
  counted only if the file is in one of the backup's `displaced-` folders now
  - left it empty and the backup did not have it: an empty folder made since,
  or the target's own, stays.
- **Names match exactly**: on a case-sensitive system a mod's `x.itm` beside a
  backed-up `X.ITM` is moved aside. A listed, uncopied file whose name only
  changed case counts as present, so it is never moved away for want of a copy.
- **It writes only into a game folder** (one with `chitin.key`), and only into
  the one backed up unless the caller names another (`--restore-to`).
- **What cannot be restored is said**: a listed, not copied, file that is
  missing or of another size is named, and the command line exits 1, both when
  it shows the plan and when it restores.
- **A restore cut short is finished by running it again**: the plan is made
  from what is on disk, and the empty folders the cut run left are removed.
- On the command line, `--restore-backup` shows the plan and changes nothing
  without `--apply`. `--backup`, `--verify-backup` and `--restore-backup` run
  one at a time (two together, or `--apply` without `--restore-backup`, is a
  configuration error), before anything else, and never reach the network.
  `--apply`, `--restore-to` or `--backup-to` without their action is a
  configuration error (exit 2) before anything runs. A damaged or unreadable
  backup - found before the plan is even shown - a full disk, a stop or
  Ctrl-C exits 1 with a message.

An independent review of #48 found, before merging, a restore losing a
displaced file (two restores in one second shared a folder), a hand-edited
manifest writing outside the game folder, a restore emptying a folder that was
not a game, a case-only name never moved aside, and empty folders the backup
had being removed. A second review found a restore that could never finish (a
`\` in a mod's file name), a backup written inside its game under another
spelling of the folder, a bind mount entered, empty folders made since being
removed, and exit codes that disagreed with this record. Each has a test in
`tests/test_backup.py`. Not testable here, and left as limits: a backup made
on Linux holding `A.ITM` and `a.itm` restored onto a case-insensitive drive,
and a name stored in one Unicode form returned in another by macOS's HFS+.
A third review found a mount on a path to put back emptied through
`shutil.move`, a backups folder mounted from a game folder, file mounts, a
non-UTF-8 mount table, and a journal trusted too far; each has a test or was
re-run against real bind mounts. Left as a limit, failing loudly: a mount
shadowed by a later mount over its parent can make a real folder look like a
mount, and the backup is then refused. A fourth review found a folder with
subfolders where the backup has a file never restored, a journal of one game
folder used in another, a part copy left behind, and the overlap refused only
by `--apply`; each has a test. Flagged, not testable here: on btrfs
subvolumes mounted with `subvol=` the mount table's device may differ from
`st_dev`, so a same-disk bind mount there may go unseen. A fifth review found
one journal per backup overwritten when two folders were cut, a journal lost
when a drive came back with another device number, and a listed file's case
twin kept inside a folder that had to become a file again; none lost data,
each kept a rerun from finishing, and each has a test. Accepted, and left as a
limit: a journal follows the folder's path, so after a restore is cut and
the game is reinstalled at the same path, the rerun may remove empty folders
the reinstall made under paths the cut run had emptied - only empty folders,
never a file. Journals whose folder moved stay in the backup, small and
unread, for the player to prune with it.

### Consequences

- `displaced-*` folders grow inside the backup folder and are the player's to
  prune, as `Mods/.backup/` is (ADR-0007).
- A backup made after EET's conversion holds its large `override/`; the
  guide recommends backing up the BG2:EE folder before the conversion.
- A changed file outside the copied set (a mod writing into `data/` or
  `movies/`) is detected by its size, not its content: a same-size change is
  not seen. The copied set is where WeiDU writes; widening it is a measured
  change, not a guess.
- The wizard's Backup phase (item 21's page) uses `api.backup_game`,
  `api.plan_restore` and `api.restore_backup`; that page is the next step.

**Amendment (2026-12-22) - a backup must outlive the program; in a Flatpak it
goes in the app's data.**

*Context.* Measured with the real Flatpak on org.freedesktop.Platform 26.08
(flatpak 1.14.6, xdg-desktop-portal 1.18.4), driven through a mock EET install
(#145), with backups beside the game as everywhere else:

| What the Flatpak was given | Backup | Install |
|---|---|---|
| `flatpak override` of the folder that holds the games | on the disk | done |
| `flatpak override` of each game's folder alone - the command the first page gave | "Backed up", in the sandbox's memory (tmpfs): **gone when the Flatpak closed** | done: the game changed, no way back |
| each game's folder, through the file dialog's portal | refused: `Operation not permitted` | blocked: a backup is required |
| the folder that holds them, through the portal | on the disk | done |

With a real game the second row would also put gigabytes in memory.

*Decision.*
1. In a Flatpak `api.backups_dir` is `$XDG_DATA_HOME/backups/<game folder>-<hash
   of its path>`, `~/.var/app/<id>/data/backups/...`: on the disk and writable in
   every row, and two games called alike (Steam's and GOG's) kept apart. The
   backup step names the folder and says that
   `flatpak uninstall --delete-data` deletes the backups too.
2. **Everywhere on Linux, `backup.create` refuses a backup kept in memory**
   (tmpfs, ramfs, by `/proc/self/mountinfo`) of a game that is not, and one on a
   place that file does not describe. It fails before a byte is written, and
   nothing installs without a backup. A game itself in memory may keep its
   backup there: both go together.
3. It also refuses a backup there is no room for (its size, 5% and 64 MiB
   more), before starting: in a Flatpak the disk is now the home's, not the game's.
4. `gamedir.portal_note` gives the override of the folder that **holds** the
   game, and why; the game's own when what holds it is the home or wider
   (flatpak refuses `--filesystem=/`), which the backups no longer depend on.

*Weighed:* only changing the note (a player who gives the game's folder alone
still loses the backup); a backups folder chosen by the player (new interface,
and the same mistake is possible). Reading a file back after fsync proves
nothing: a tmpfs gives it back too.

*Consequences.* With all of it, the four rows end with the install done and the
backup on the disk after the Flatpak is closed. The home's disk needs the room.
Deleting the app with its data deletes the backups. Giving the folder that
holds the games shows the sandbox everything in it, a whole Steam library if
that is where they are. A backup made beside a game by the Flatpak before this
is not looked for. macOS and Windows have no such check: no sandbox is shipped
there.

## ADR-0043 — One Python version, chosen like a distribution's kernel, and the libraries that earn their place

**Status**: accepted (the owner's decision, 2026-10-23); carried out in 4.0.0
**Supersedes**: ADR-0001's zero-runtime-dependency constraint (cited
elsewhere as ADR-0002), ADR-0028's Python-version bullet, ADR-0029's "still
standard library only" for the CLI, the M3 validation row's "the `.pyz` stays
standard-library only", and ROADMAP E6
**Date**: 2026-10-23

### Context

3.0.0 supports Python 3.9 to 3.14; the tools run on 3.12, written out in 20
places across all 10 workflows, plus two test matrices and four settings in
`pyproject.toml`. 3.9 has been out of support since October 2025,
3.10 since 2026-10-01 (PEP 619); 3.15.0 shipped on 2026-10-09 (PEP 790).
Two audits of the code against the libraries the community uses (PyPI
metadata, and the candidates run, 2026-10-23) found:

- what kept them out, besides the standard-library-only rule, was mostly
  Python 3.9: the current releases of urllib3,
  filelock, platformdirs, tenacity, rapidfuzz and jsonschema need 3.10 or
  3.11;
- the defects found (M7: the sort's cycle handling, tp2 strings, `.tra`
  code pages, GitHub's limits, the offsite check) are fixed in the standard
  library - except the offsite check, which needs the Public Suffix List;
- one candidate is worse than the code it would replace: charset-normalizer
  reads short Cyrillic `.tra` text as cp1125.

PySide6 6.12 announces "initial support" for 3.15, PyInstaller 6.21 supports
it; a wizard build on 3.15 has not been run.

### Decision

- **One Python version for everything** - development, CI, tools, release
  builds and `requires-python` - chosen as Debian chooses a kernel: the
  newest stable that the whole toolchain already supports, not the newest
  released. **3.14** now; 3.15 when a full build of both bundles and every
  test passes on it.
- **One place names it**: `.python-version`, read by every workflow
  (`python-version-file`). The weekly upstream check (ADR-0028) compares it
  with actions/python-versions' manifest and with every other place that names
  a version, and proposes the move as a reviewed change, like WeiDU's.
  Dependabot does not update `python-version` (verified in dependabot-core);
  no second bot is added.
- **The CLI ships as a bundle too**, beside the wizard, so a player does not
  need that Python; installing with pip needs it. (Done: `packaging/cli_bundle.py`,
  `iemod-fetch-cli-<os>-<arch>.zip`, one PyInstaller folder - not one file,
  which unpacks itself on every start and is what Windows antivirus software
  flags most - run with `--version` and `--help` once unzipped. Its Linux zip
  is built on the oldest supported runner, ubuntu-22.04, because a Python
  built on a newer system needs that system's glibc: the build OS decides
  which systems the bundle reaches, and a check refuses anything above 2.35.)
- **A library is adopted when it fixes a measured defect or a measured cost**:
  a test fails before it, it is pinned by hash, pip-audit scans it, its licence
  is permissive or file-level copyleft kept unmodified. First: filelock (a
  lock on the shared data folder) and publicsuffixlist (MPL-2.0; distinct
  `*.github.io` sites). urllib3 waits for keep-alive to be measured worth it.

### Consequences

- 4.0.0 is breaking: Python 3.14 or the bundle. Ubuntu 24.04 (3.12), Debian
  12 and 13, and macOS's `/usr/bin/python3` (3.9.6) users take the bundle.
- One version tested, on Linux and Windows: a defect that only an older
  Python would show is no longer looked for, on purpose.
- The code can drop its 3.9 forms (about 890 `Optional`/`List` annotations,
  tarfile's filter fallback) in one mechanical change.
- Moving to 3.15 is a measured step: it makes UTF-8 the default encoding on
  Windows (PEP 686), which a green build has to show is harmless here.
- Bundled libraries make their security fixes ours to ship.

### Amendment (2026-10-23): filelock adopted, at 3.x

The defect, measured first (`tests/test_datalock.py`, fails on main): two
refreshes of one data folder - the wizard at start and `--update-data` - shared
the `<source>.new` staging folder. The second wiped the first's download (the
first failed with `No such file or directory`), and the first, saving its
manifest last, erased the entry the second had just written: the folder held
a copy the manifest no longer named.

**Decision**: a refresh that has something to do holds
`filelock.FileLock(<data dir>/.lock)` from reading the manifest to saving it.
When every source is fresh it writes nothing and takes no lock. When another
program holds it, `--update-data` waits up to 300 s; the automatic refresh at
the start of a run does not wait (review of #66: it stalled an ordinary run
for five minutes behind `--update-data`) - the other program is updating the
data already, and the last good copy is used. Either way the sources not
refreshed report `failed` with the reason. filelock is imported only then:
it brings asyncio and sqlite3, about 0.2 s on each start. Readers take no
lock: a source is swapped in by two renames, so a run reading at that instant
can miss that source for this run, or meet half of krion64's per-mod files;
measured as possible, not seen, and left as it was before.
**filelock 3.32.7**, the last 3.x (2026-09-16), not 4.x: 4.0.0 came out the
next day and had eighteen releases in its first thirty days, so Dependabot
holds the major version until it settles. MIT, pure Python, standard library
imports only.

**Alternatives**: `fcntl.flock` and `msvcrt.locking` by hand - twenty lines,
but two code paths to test where only one runs in CI's Linux job, and the
Windows half (byte-range locks; `LK_LOCK` retries ten times a second apart, no timeout of one's choosing) is the part
filelock exists to get right. Rejected for the reason this ADR adopts
libraries at all.

**Consequences**: one more library in the .pyz and the bundles (its MIT
licence file shipped; no source offer needed, unlike MPL's). `--update-data`
can wait for another one, at most five minutes. Not covered: the metadata
cache (`mod-metadata.json`), saved outside the lock - two runs at once can
lose one side's new entries, which costs only fetching them again. On a file
system without `flock`, filelock falls back to a marker file that a crash on
another machine leaves behind.

### Amendment (2026-10-23, later): filelock 4.2.4, for CVE-2026-112940

**Context**: CVE-2026-112940 (CVSS 3.1 7.1, fixed in 4.2.1; first seen here
when pip-audit failed on 2026-10-23) is in filelock 3.20.4-4.2.0: `ReadWriteLock` and
`AsyncReadWriteLock`, the SQLite reader/writer locks, let another local user
who can create or rename entries in the lock's directory make SQLite write into, create
or unlink the lock user's files. iemod-fetch uses only `FileLock`, so the path
is not reached; but the .pyz and the bundles carry the vulnerable module, and
pip-audit failed every pull request that still pinned 3.32.7 (#77). No release carried 3.32.7: it came
in after 3.0.0.

**Decision**: filelock 4.2.4 (the latest, 2026-10-19), `>=4.2.1,<5` in
pyproject, not `--ignore-vuln`: a known-vulnerable module in what players
download is reported by every scanner they may run, and an exception would
have to be re-argued at each new advisory. The hold on 4.x is lifted earlier
than planned. It was there because 4.x was changing fast, not because of a
known defect. The one incompatible change in 4.0.0 is `SoftReadWriteLock`'s
on-disk protocol, also unused here. Measured on 3.14: the suite and
`tests/test_datalock.py` (two refreshes on one folder; a second process
holding the lock) pass unchanged; `import filelock` takes 37 ms instead of
79 ms, since 4.2 loads the lock types other than `FileLock` on first use.
Dependabot's version updates hold the next major version for a move by
hand, in both of its pip entries: the root one reads pyproject's
dependencies too, and had no hold - it opened #68 (3 -> 4.2.4) two minutes
after #66 changed dependabot.yml. #76 (3 -> 4.2.1, the first fixed version,
outside the weekly schedule and the runtime group) came from the
`/requirements` entry despite its hold: evidently a security update, which
that hold does not stop.

**Consequences**: Python 3.11 or newer for filelock, below the 3.14 the
project requires. A later 4.x is a Dependabot pull request like any other
runtime library.

### Amendment (2026-12-22): filelock 4.3.0, the minimum raised with it

**Context**: pip-audit failed the 4.2.0 release pull request (#140): it
lists 30 advisories in filelock 4.2.4, all fixed in 4.3.0 (one already in
4.2.12). One of them, CVE-2026-144339, is in `FileLock` on Windows, the lock
datasync.py takes around the community-data folder: a local account that can
read the lock file can delay a nonblocking or short-timeout acquisition.
#138 moved the pins (requirements/runtime.txt, uv.lock) to 4.3.0.

**Decision**: 4.3.0 in every pin, and `>=4.3.0,<5` in pyproject, as
`>=4.2.1` was raised for CVE-2026-112940: an install from the sdist or the
wheel's metadata must not resolve to a version with a known advisory. No
`--ignore-vuln`.

**Consequences**: none for the program's use of filelock (`FileLock` only);
`tests/test_datalock.py` and the suite pass unchanged on 4.3.0.

### Amendment (2026-12-23): Python 3.15 deferred

**Context**: the move to 3.15 was built and measured in #164 (`f8145fb`, on
3.15.3), then closed unmerged. setup-python has 3.15.0 to 3.15.3; PySide6
6.12.1 and PyInstaller 6.22.3 support it; no wheel is missing. The suite
passed unchanged (2471 passed, 60 skipped) and after the changes (2479, 60);
mypy, ruff, lint-imports, bandit and pip-audit were clean. CI was green on
Linux and Windows: suites, both bundles, AppImage on six systems, Flatpak,
installer and the release rehearsal. On macOS (informational) the tests
passed; the wizard's tests and bundle did not run.

**Decision** (the owner's): stay on **3.14**, which the owner considers more
stable. 3.15 is deferred until **2027-06-30**, then decided again. The weekly
check is quiet about 3.15 up to that day
(`PYTHON_DEFERRED` in `tools/upstream_versions.py`); it reports it from the
next, and reports 3.16 or later as soon as setup-python has it.

**Consequences**: the move is ready, on the branch `python-3.15`, but that
branch ages with main and has to be measured again before it is used. This
replaces "3.15 when a full build of both bundles and every test passes on it"
for as long as the deferral lasts.

### Amendment (2026-10-31): Debian trixie is the minimum platform

The maintainer set Debian trixie (13) as the minimum platform: "not older
versions". The Python stays 3.14 - trixie's own is 3.13, so there the bundles
(which carry their Python) are the way in, and the `.pyz` or pip need a 3.14
the player installs (uv, python.org). What changes is what the Linux bundles
are held to and tested on:

- **glibc ceiling 2.41, trixie's** (`cli_bundle.MAX_GLIBC`, was 2.35 for
  Ubuntu 22.04 and Debian 12). A bundle needing more stops the build.
- **Both Linux bundles are built on `ubuntu-24.04`**, pinned: the command
  line's leaves `ubuntu-22.04`, a runner GitHub is retiring (GUI-AUDIT row
  61); the wizard's leaves `ubuntu-latest`, which would move to a newer
  glibc on its own.
- **Both are started inside `debian:trixie`** before release: the command
  line with `--version` and `--help`, as before on `debian:12`; the wizard -
  never started on an older system until now - with `--check` offscreen,
  after installing the Qt system libraries a player installs.
- Debian 12, Ubuntu 22.04 and older are no longer what a release is checked
  against. A bundle may still start there; nothing says so.

### Amendment (2026-12-30): the archive's own licence

The `.pyz` carried the licences of filelock and publicsuffixlist, and not the program's: the
MIT License asks for its text in every copy. `build.py` now puts the repository's `LICENSE`
and `NOTICE` at the top of the archive, byte for byte. A build without either stops.

---

## ADR-0044 — lcc-docs' dates as a second update signal, never as a version

**Status**: accepted
**Date**: 2026-10-23

### Context

Updates are found from krion64's `version_cache.json`: a GitHub release tag
per repository. lcc-docs (`db/mods.json`, 2,151 mods, kept by hand every two
or three days) has no version numbers; it has `last_update` (2,142 mods),
`status` (stable, beta, obsolete 75, archived 66, missing 60...), `safe` and
`compatibilities` ("EE version >= 2.5"). Measured on the supplied logs (149
mods), with the data of 2026-10-23, matching each tp2 to krion64's mod
records (`t` -> `gh`) and to lcc-docs' `tp2`: 90 have both, **52 only an
lcc-docs date** - no tagged GitHub release krion64 can see: mods hosted
elsewhere (Weasel Mods, Gibberlings3's site, baldurs-gate.de) and GitHub
repositories without releases (gibberlings3/ee_fixpack, gitjas/toa...) - 4
only a krion64 release, 3 neither; for 9, the lcc-docs date is newer than
krion64's latest release. The numbers move with the matching: through the
manifest's `github` field, 87 / 55 / 4 / 3 and 7 newer; through krion64's
mods index, 112 / 30 / 3 / 4. Between 30 and 55 mods, then.

### Decision

- The version stays krion64's: a tag compared with the installed one.
- lcc-docs adds a **date**: when it is newer than the copy the player has, the
  mod is marked "maybe updated", with the page's link - never "update
  available", since a date cannot tell a release from an edited page.
- lcc-docs' `status` and `compatibilities` are shown with it.
- When the two disagree, both are shown.

### Consequences

The 30 to 55 mods with no GitHub release get a signal they lack today. Some marks will be
pages edited without a new release; the wording says so. A test pins that a
date is never presented as a version.

### Amendment (2026-11-01, GUI-AUDIT item 50): which date is "the player's copy"

- **Measured: the tp2's mtime cannot be used.** Through `archives.safe_extract`,
  a tp2 dated 2019-05-04 in a zip came out dated the day it was unpacked
  (2026-11-01), while the same tp2 in a tar.gz kept 2019-05-04. Python's
  zipfile does not restore the time; tar and 7-Zip do. The same mod would
  be marked or not depending on its archive format.
- **The date used is the day this tool fetched the copy**: `installed_at`
  in the mods folder's `.iemod-fetch-state.json` (install.State, UTC),
  written when a download or a supplied file is placed. A copy fetched on
  day D holds whatever was published by D, so an lcc-docs date after D
  means the page changed since.
- **Compared by day.** lcc-docs gives a day with no time or zone, so both
  dates are cut to the day. The same day is not newer, which leans toward
  not marking. A missing or unreadable date marks nothing.
- **A copy with no record says nothing.** That covers a folder put there
  by hand, or a mod only named by a WeiDU.log. Nothing is guessed.
- **A record counts only while its copy is still there** (review of #122).
  The folder must exist, and where the record keeps the tp2's VERSION, the
  tp2 must still say it. A release unpacked by hand over a fetched folder,
  or a deleted folder, keeps its old record, because the runner skips a
  folder it finds verified. A stale record can still mark a copy replaced
  by hand with the same VERSION, or one whose tp2 has no VERSION.
- **The day boundary is UTC.** `installed_at` is UTC, and lcc-docs' day
  has no zone. Near midnight, the fetch day can be a day off from the
  player's local date. Equal days do not mark, so the error is one day
  of silence, never a false mark.
- **The page** is lcc-docs' first link that is not a direct archive (114
  of 2,134 entries list an archive first). An address that is not https
  (69 entries) is shown as text, not followed.
- **compatibilities**: its `requires` and `conflicts` are already read as
  rules (catalogues.py, the conflict check). They are not shown again
  beside the date.
- **Shown in the wizard only.** Mod selection gets "(maybe updated)" in
  the version column, a "Maybe updated" filter, and in the details
  lcc-docs' date, the fetch day and the page. The CLI's mods-v1 document
  is unchanged, since no fetch day is known there. lcc-docs' status was
  already shown.

---

## ADR-0045 — The wizard runs mod_installer, on the player's word (amends ADR-0022)

**Status**: accepted (the owner's decision, 2026-10-24)
**Date**: 2026-10-24

### Context

ADR-0022 made the command line write two scripts for mod_installer and run
none of them: the operator reads and runs them. GUI-AUDIT M4 item 22 asks the
wizard's Installation phase to drive the install itself - its output in the
window, WeiDU's questions answered from a recorded answer, otherwise asked.
Asked whether to run it, keep generating scripts, or drive WeiDU directly,
the owner chose to run mod_installer; mod_installer and WeiDU come from paths
the player gives, else from a pinned download the player confirms (item 22b).

Read on mod_installer 16.0.0's source (GPL-3.0, invoked, never vendored):

- it installs a WeiDU.log in batches of consecutive components of one mod,
  logging `Installing mod WeiduBatchedComponents([WeiduComponent { tp_file,
  name, lang, component, ... }])` before each;
- when WeiDU waits for input it logs `User Input required`, `Question is` and
  the question, then reads **one line from its own standard input** and
  gives it to WeiDU - so whoever starts it can answer;
- it answers EET's question for the BG:EE folder itself, on Linux only.

Answers recorded for later live on the component's own WeiDU.log line in
Born2BSalty's Infinity Orchestrator's format (GPL-3.0, read at 33800cc, no
code copied): `// @wlb-inputs: a,b,c`, left to right, `,,` an empty answer.
The logs this tool writes already carry them through (`weidu.py` reads a
version up to the tag).

### Decision

- The command line is unchanged: `--emit-installer` writes scripts and runs
  nothing.
- The wizard's Installation phase runs `mod_installer` - the command the
  scripts run, after the checks they make (a game folder, a game with no mods
  yet, lower-case mod folders on Linux, both programs there) - as a child
  process, **only after the player confirms**, and only after the game's
  backup (ADR-0042). It starts nothing else: no WeiDU of its own, no mod's
  `setup-*.exe`.
- Its output is read line by line (`iemod_fetch/prompts.py`, pure: the batch
  started, a question once the output goes quiet) and shown. A question is
  answered, in this order: EET's BG:EE folder question with that folder;
  the next answer the planned log records for the batch being installed;
  else the player is asked. Every answer is shown with where it came from.
- Cancel terminates mod_installer, and kills it after a grace period - it
  and everything it started: its own process group on Linux and macOS
  (killpg), a Job Object on Windows (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`,
  terminated whole). The job, not `taskkill /T`, because a tree walk starts
  from a living parent and finds nothing once mod_installer is gone, and a
  pid may meanwhile be someone else's. The game's WeiDU.log says what went
  in; resuming from it is item 23.
- When mod_installer ends, whatever it started and left holding its output
  is given two seconds, then stopped the same way, and the player is told:
  left alone it would go on writing into the game folder, and the run would
  wait on it.

### Consequences

- **ADR-0006's "nothing downloaded is executed" is now narrower, and said
  so**: this program still never starts anything it downloaded. It starts
  mod_installer and, through it, WeiDU - which run the mods' tp2 scripts:
  that is what installing a mod is. Downloading, extracting, planning and
  the command line stay as before.
- A question no recorded answer covers stops the install until the player
  answers it; one answered wrongly is WeiDU's to judge, as in a terminal.
- A recorded answer cannot hold a comma (the format's limit). Answers are
  matched to a batch, not a single question: a mod that asks a different
  number of questions than the log recorded gets the wrong answers from the
  next one on - the same as BIO.
- What is verified: the run against a stand-in mod_installer that prints and
  asks as the real one does (every test run), and against the real
  mod_installer 16.0.0 driving the real WeiDU v251 on synthetic game folders,
  a test mod asking two questions (opt-in, `IEMOD_MOD_INSTALLER`). Not
  verified: a real install on real game data - no runner has the games.
- **Answers are written as UTF-8, and on Windows an accented BG:EE folder
  is refused** (until measured - item 22b measured it and lifted the
  refusal; ADR-0046, "the folder answer on Windows"). mod_installer reads its input with Rust's `read_line` into a
  `String` (`utils::get_user_input`, 16.0.0): anything but UTF-8 is an error
  there, so no other encoding can be chosen. It passes the line to WeiDU's
  input as those bytes (`runner.rs`, `write_all`). How WeiDU v251 on Windows
  opens a path it is given so is not measured (no Windows runner here has
  the real chain), and an ANSI reading would name another, missing folder.
  So the one answer known to carry a path - EET's BG:EE folder - must be
  plain ASCII on Windows; preflight says so before anything starts. Linux
  needs no answer (mod_installer fills it itself), macOS is UTF-8 throughout.
  A recorded answer with accents is written as it is, unmeasured likewise.
  The game folders on the command line are not affected: they reach WeiDU
  through its arguments, as with the generated scripts (ADR-0022).
- On Windows, mod_installer runs a moment before it is put in its job; a
  process it started in that moment would be outside it. mod_installer
  starts WeiDU only after reading its logs, well after that moment, so this
  is accepted rather than started suspended (which needs the Win32 process
  API, not subprocess). The Windows tests run the stop against a child that
  ignores a polite stop, so only the job's kill passes them.

### Item 22c: the wizard's page

- **The plan the install runs is written to `PROJECT/install-plan/`.**
  `api.write_install_plan` makes the same plan the order page shows (its
  install-order.txt, decisions.json), applies the project's language
  preference, and writes it as `--plan-order` writes it. Until now the
  wizard only planned in a temporary folder. Each install writes it again,
  so what runs is what the order page showed at that moment.
- **The order of steps is fixed:** the programs, then a backup of each game
  folder the project names, then the plan is written, then a confirmation
  that names the folders, the backups and what the order still breaks.
  Without a backup, *Install* is not offered.
- **A backup counts only if it is of that folder as it is now** (review of
  #87). It must be of that very folder (the manifest's `game_dir`), and
  restoring it must change nothing: `plan_restore` against the game finds
  no file to put back, displace or lose. That check hashes the game, so it
  runs in a thread of its own when the page is entered. Otherwise the page
  says so ("the game changed after the backup, N files differ"), and
  *Back up now* makes a backup that counts.
- **What the order breaks is named before anything runs.** The written
  plan carries the order rules it breaks and its cycles, as the order page
  shows them in red. The confirmation lists them (ten, then a count) and
  becomes *Install anyway*. Saying no installs nothing; the plan stays
  written.
- **A question no recorded answer covers is asked in a dialog** on the
  page's thread, while the install's thread waits. Cancelling the dialog,
  or *Cancel* at any time, stops the install and everything it started.
- **Nothing is undone by itself.** A failed or cancelled install leaves the
  game as WeiDU left it, and the page names the backup to restore. Restoring
  is the player's call, not an automatic step.

### Item 23: resuming a stopped install

- **The state is each game's own WeiDU.log.** WeiDU writes a component's
  line there once the component is in. An install resumes when that log is
  its planned log's beginning: the same components in the same order, each
  the same tp2 (its path compared without case and with `\` as `/`, since
  WeiDU writes `EET\EET.TP2` on Windows), the same language number and the
  same component number (`iemod_fetch/resume.py`, pure). A component in
  another language is another install. Anything else is not resumed - a
  component the plan lacks, another order, one missing in the middle - and
  each diverging line is named ("line 2: the game has X where the plan has
  Y", five at most and a count of the rest); the backup is how to start
  again.
- **A component stopped inside is not resumed (measured).** With the real
  mod_installer 16.0.0 and WeiDU 251 on Linux, a Cancel inside a component
  that had copied two files - one new, one over a file of the game's - left
  both in the game. WeiDU.log did not list the component, while
  `<mod>/backup/<n>/` held `UNINSTALL.<n>` listing both files, and the game's
  original of the replaced one. Installing that component again, WeiDU
  backed up the files it had left as if they were the game's:
  `MAPPINGS.<n>` then pointed at the mod's copy, so uninstalling it would
  have put the mod's file back and kept the new one, and the game's
  original would no longer be restored. So `install_run` looks for the next
  component's uninstall record (the tp2's `BACKUP` folder, case aside) and,
  when it is there, refuses to resume: the page says the component stopped
  half-way and that restoring the backup is the way. The tp2's `BACKUP`
  folder is read with `%MOD_FOLDER%` as the mod's folder, else
  `<mod>/backup`. As a net under that check, a resume after a Cancel names
  the components the cancelled run was in, and says that restoring the
  backup is the safe way if they left files. `weidu --uninstall`
  cannot help, since it works from WeiDU.log lines and the component has
  none. A failure WeiDU reports itself is not this case: WeiDU undoes the
  component it was installing, and leaves no record behind.
- **Only the rest is handed to mod_installer** (`install-plan/resume/`),
  with the game's existing mods allowed and `--skip-installed=false`.
  mod_installer's own skip is not relied on: 16.0.0 reads `game/weidu.log`
  in lower case (`weidu/batched_components.rs`). Measured with the real
  programs on Linux: one component installed, then a plan of two, gave
  "Number of mods to be installed: 2", the first one again. On Windows,
  whose names ignore case, it would skip. Turning it off makes every system
  run the same, worked-out rest. Reinstalling is slow for most mods and
  harmful for some, such as EET's core import. The scripts the tool writes
  for the player's terminal keep mod_installer's defaults.
- **EET resumes in the mode its state needs.** Its two logs go in order: an
  EET game holding components while BG:EE's part is unfinished is not this
  plan's install, and is refused before anything runs. If BG:EE's part is
  unfinished, the eet run takes BG:EE's rest and the whole EET log. If it is
  finished (its log is the whole pre-EET plan), the EET game is installed
  alone with its rest, as a normal install. EET's core may still be in
  that rest (a failure WeiDU undid), so its BG:EE folder question is still
  answered from the BG:EE game as given, not asked of the player (review of
  #89).
- **The backup made before the stopped install keeps counting** while
  resuming. The game changed since, but those changes are the components
  the log lists, and restoring that backup goes back to before them.
- **A wrong state is never repaired by guessing.** The resume refuses
  whatever does not prove itself a prefix of the plan, and the backup stays
  the way back.
- **Upstream.** The lower-case `weidu.log` in mod_installer (its skip, and
  `get_last_installed`, fatal before 14.5.0) is worth reporting to
  dark0dave/mod_installer. Whether to report it is the maintainer's call;
  nothing has been opened.

### GUI-AUDIT M8 item 63: no answer is held back on its question's text; what was answered is recorded

- **Context.** The log's `// @wlb-inputs:` answers are sent in order, one per
  question, whatever the question. A mod whose prompts changed between the
  version a log was recorded on and the one installed shifts them silently.
  Chriz Easy BG (MIT, read at 508256a) sends each answer only after its
  expected question text appears (`engine/src/weidu/runner.rs`,
  `PromptMatcher`); its recipe authors that text. Our logs come from players
  and BIO, and hold answers only.
- **What mod_installer sends (measured; reviews of #98).** When a line looks
  like a question (its choice words and phrases,
  `src/config/parser_config.rs`), mod_installer copies in WeiDU's last
  `lookback` lines, 10 by default (`src/parser.rs`), then collects until the
  output goes quiet. With the real 16.0.0 and WeiDU 251: WeiDU's version
  line, "Installing [First] [v30]", "Copying 1 file ...", the question; an
  earlier question stays in the window when it is near, and a menu printed
  after the question follows it - the parser may fire on an option line.
  With 16.0.0's batches, several components share one window's history.
- **What was tried, and dropped - four rounds, each independently reviewed.**
  (1) Identity: the question an answer was given for, kept per component and
  place, a changed one refused, the player's answers kept and given again.
  With several components in a batch the answers were kept under the wrong
  one; a conditional question skipped made the next one's right answer
  refused; short prompts dragged game paths into the identity; kept answers
  never expired. (2) A rule on the text alone - an answer not among the
  choices a plain question names is held back. Real mods refute it: Tweaks
  Anthology #3210 asks "Select a minimum STRENGTH value, between 6 and 15, or
  0 for no minimum:" and takes 0 (its tp2's `(s < 6) AND (s != 0)` decides,
  not its text); "Choose 1-3, or 0 to cancel", "Choose 1 or 2, or 3 for
  both", "Overwrite? (Y/N/A)", "[Y]es or [N]o or [C]ancel", "press Return
  for the default" were all refused wrongly. A rule that refuses what it
  does not recognise fails closed, the opposite of what is safe here.
  Which answers a question takes is in the mod's tp2, not in the window's
  text.
- **Decision.** No answer is held back on its question's text. Recorded
  answers go in order, exactly as before; a question with no recorded
  answer is asked of the player, who sees mod_installer's whole window.
  `install-plan/answers.json` records what each install answered - each
  question's last line, the answer, recorded/player/EET, under `"v": 1` -
  written on every run (empty too, so an earlier run's record is not left),
  for the player and for a bug report. Nothing reads it back to decide.
  On a resume the record holds the resumed part only: the run before it
  wrote its own, which the resume replaces. Which question it is, and which component's - and with them answers by
  question rather than by place - come with item 48's expected texts (each
  component's READLNs resolved from its .tra, `readln.py`, ADR-0049), not
  from the window.
- **Consequences.** A log whose answers shifted against a mod's changed
  prompts still installs with them shifted, as before; the record says what
  went where. The stand-in mod_installer now sends WeiDU's last 10 lines with
  each question, as the real one does, and tests with the real mod_installer
  and WeiDU show a yes/no then "select 1 or 2" installed from a recorded
  "y,2", and a menu printed after "Which portraits?" taking its recorded "1".

### GUI-AUDIT M8 item 65: a known upstream fault is said before installing

Kept in ADR-0045 on purpose: it is part of what the wizard says before it
runs mod_installer.

- **Context.** EET's core finds the Documents folder with a batch file
  (`EET/lib/macros.tph`, `GET_USER_DIRECTORY`, upstream since 38db44c): `for
  /f "tokens=3,*"` over `reg query ... User Shell Folders /v Personal`, then
  `set DOC_DIR=` the first variable - the third token only. A registered
  value with a space is cut at it. What follows, read in EET's source at
  c26a11a (2026-10-29) and not run on Windows (reviews of #100): the core
  builds a settings folder from the cut path (`<cut>\Baldur's Gate -
  Enhanced Edition Trilogy`), WeiDU's MKDIR makes the missing folders, and
  `Baldur.lua` - language, active campaign, EET's installation state - is
  copied or written there, with an empty `save` folder (EET.tp2
  L1091-1157). The game finds its own Documents folder through
  `engine.lua`'s `engine_name` and never reads that one. So the core most
  likely finishes; the saves stay where they belong; EET's settings, and
  the `Baldur.lua` carried over from BG2:EE with its language, never reach
  the real folder - a player not playing in English may start in the
  default language and settings - and a stray folder is left at the cut
  path. Chriz Easy BG met it ("the community EET failure",
  `docs/handover.md` L138-142) and patches EET's copy (MIT, 508256a). The
  value is read before `%VARIABLES%` are expanded, so the usual
  `%USERPROFILE%\Documents` has no space even when the user name has one;
  a folder moved by OneDrive ("OneDrive - Company\Documents") or chosen by
  hand ("D:\My Documents") has.
- **Decision.** `install_run.known_issues` (api `install_known_issues`)
  says it before installing, on Windows, when the plan has EET, EET's core
  is not yet in the EET game (a resume past it is not warned), the raw
  `Personal` value (`winreg`, unexpanded) has a space, and the EET copy in
  the mods folder still has that shape of line at a line's start - any
  variable letter, "tokens=3*", "do (set ...)" - unless it opens a block
  that sets the whole path before closing - the one way a later line fixes
  it; comments do not count, a block nested in it (`if (` over lines,
  `) else (`, a `)` in quotes or after `^`) does not close it, and a set
  inside a nested block depends on its condition and does not count
  (matched, not copied - EET is GPL-3.0). The
  message names the registered value and the folder EET will write its
  settings to (a `%VARIABLE%` in it shown expanded). The wizard puts it in
  the confirmation, "Install despite a known issue"; it is not a refusal:
  the player decides, knowing. EET's file is not patched: changing a mod's
  content needs item 52's ADR.
- **Consequences.** A player whose EET settings and language would have
  gone to a folder the game never reads - or whose core would have failed -
  with no word of why is told before, with the registered value and where
  EET will write. An EET release that keeps the whole path no longer
  matches, and the warning goes by itself. The claim about the outcome is
  read in the source; no Windows run confirms it. Reporting the bug to EET
  is the maintainer's call; nothing has been opened.

---

## ADR-0046 — mod_installer 16.0.0, built from source into the wizard's bundle, until upstream releases it

**Context.** The wizard runs mod_installer (ADR-0045), so the player needs
one (GUI-AUDIT M4 item 22b). The maintainer first chose dark0dave's latest
stable tag, v12.1.1. Measuring it changed the choice:

- **It stops after the first component on Linux.** After every component it
  opens `weidu.log` in the game folder (`utils::get_last_installed`,
  unconditionally), and WeiDU writes `WeiDU.log`. Measured with the real
  WeiDU v251 on a synthetic game: v12.1.1 exits 1 after the first component;
  16.0.0, same input, exits 0. Windows and macOS file systems ignore case,
  so those systems are not affected.
- **Its published binaries are not what their names say.** The
  "x86_64-apple-darwin" one is arm64; the "x86_64-unknown-linux-musl" one
  links glibc.
- **It works differently.** It logs its batches in another form
  (`Component { ... }`, one at a time) and never fills EET's BG:EE folder by
  itself.
- **16.0.0 has none of these problems, and upstream has nothing newer.**
  16.0.0 is upstream's main branch: commit 3b6827a, which CI's real-weidu
  job tests. It has no release, and there is no newer commit or tag (checked
  2026-10-24).

**Decision.** The maintainer's choice: 16.0.0 on every system, compiled as
part of this project's build, until an upstream stable release includes it.

- **`packaging/mod_installer.py` builds it.** It:
  - fetches the commit by its id with git (the id names the content);
  - installs the pinned Rust (1.98.0) and the system's target with rustup;
  - builds with the commit's own Cargo.lock;
  - checks that the program says `mod_installer 16.0.0`.

  The targets are:
  - Linux: static (musl), so it runs on any distribution;
  - Windows: x86_64, with the C runtime linked in (`+crt-static`). By
    default Rust's MSVC programs load VCRUNTIME140.dll (measured: upstream's
    v12.1.1 .exe names it). A clean Windows lacks that DLL, and the bundle
    keeps its own copy under `_internal`, where mod_installer does not look.
    The build fails if the program still names it.
  - macOS: Apple silicon, the runner's architecture. This is the wizard's
    own bundle's architecture too (README): no Intel Mac either way.

  It installs what rustup can. It names what it cannot install: git, rustup,
  and on Linux musl-gcc (Debian/Ubuntu: `musl-tools`, which the workflows
  install).
- **The wizard's bundle carries it.** `gui_bundle.py --mod-installer` puts
  it beside the wizard's own program, with its GPL-3.0 text and a NOTICE
  giving the source at that commit. The unzipped copy runs it once. The
  release workflows (Linux, Windows, macOS) build it for every new tag; a
  tag made before the script existed is built as it was.
- **Its source is published from the same place as the program.** The
  script also writes `mod_installer-16.0.0-source.tar.gz` (`git archive` of
  the commit; the same bytes on every run). release.yml attaches it to each
  release whose bundles carry the program, lists it in SHA256SUMS and covers
  it with the attestation. This is the GPL-3.0 section 6(d) way, served by
  this repository rather than by a third party's server: upstream may
  rewrite or delete its history, and our release still holds the source.
  The bundle's NOTICE names that file first and upstream second.
- **Which version: the newest, measured against its neighbours** (asked
  again by the maintainer). Upstream tags stop at v12.1.1. After it, main
  holds 129 commits and "prep" commits for 13.2.1, 14.1 to 14.5.2, 15.0.0,
  15.0.1 and 16.0.0, none of them tagged or released. The weidu.log bug
  (`get_last_installed(...)?`) became harmless in 14.5.0, where a log that
  cannot be read no longer stops the install; 16.0.0 still opens
  `weidu.log` but carries on. 14.5.2, 15.0.1 and 16.0.0 were built here and
  each passed the real-install tests on Linux (8 tests, the real WeiDU v251).
  14.5.2 reports "config 1.2.0" to `--version`, so it cannot be recognised.
  16.0.0 adds, over 15.0.1, closing its input properly (#325), passing
  WeiDU's OCaml memory settings down against crashes on large installs
  (#324) and better batching (#326). It stays the pin, and is the version
  CI tests on Linux and Windows.
- **Its Rust libraries are not vendored.** They are named, with their
  checksums, in the commit's Cargo.lock, and served by crates.io. They are
  MIT and Apache-2.0, not GPL. A `cargo vendor` archive would be the
  strictest reading of "Corresponding Source", at tens of megabytes per
  release; it is left for the maintainer to decide, and this is where the
  choice is recorded.
- **CI tests the same binary.** ci.yml's real-weidu job builds mod_installer
  with the same script, so the program tested is the program shipped. Its
  `mod-installer-windows` job builds the Windows .exe on every change, with
  the guard against VCRUNTIME140.dll, because the release builds the bundles
  only for a release. macOS is built by release-macos.yml on every change
  to packaging. A
  test keeps the commit and version in the script and in ci.yml equal.
- **The command line is unchanged.** The generated scripts run the player's
  own mod_installer, at their terminal.

**Consequences.**

- **This project now ships a third party's program.** It ships as a
  separate executable (aggregation, not linking), with its licence and its
  exact source named in the bundle. The bundle's build provenance covers it.
  A wrong build is ours to answer for.
- **Builds are slower, and need what Rust needs.** The bundle builds take
  about two minutes longer. Building locally needs git, rustup and, on
  Linux, musl-tools; the script says which is missing.
- **Players without the bundle get no mod_installer from us.** For the
  zipapp, pip, or a system the bundle does not exist for, the player gives
  the path of their own (item 22b checks its version).
- **Retirement.** When upstream releases a version with the fix, the pin
  moves to that release and this build may go. The weekly upstream check
  opens that issue.

### Item 22b: finding the programs, and WeiDU's download

**Decision.**

- **mod_installer** is found where the player says, else beside the
  wizard's own program (the bundle's), else on PATH. It is never downloaded,
  because no upstream release is fit for it.
  - One older than 16 is refused on Linux, where it stops after the first
    component.
  - Any version not tested here is used, with a note.
- **WeiDU** is found where the player says, else on PATH, else as its
  official v251 release. That release is downloaded only on the player's
  word: `api.tool_download` names what would be fetched and its licence
  (GPL-2.0) for the confirmation.
  - The download goes through `net.HttpClient` (https, size cap), and the
    zip's sha256 is checked before anything is unpacked.
  - `archives.safe_extract` unpacks it.
  - The program is checked against its own sha256 and made executable for
    the user only.
  - It lives in a per-user tools folder beside the data cache.
  - Each later lookup checks that sha256 again, so a program swapped there
    is not run.

  The pins were measured from WeiDUorg's zips: the Linux binary is static,
  the Mac binary is x86_64 (Rosetta on Apple silicon). A test keeps them
  equal to the digests CI verifies.
- **PATH means PATH's folders.** `shutil.which` on Windows tries the
  current folder first, even when given `path=` (read in Python 3.14's
  shutil), so a stray weidu.exe in the folder the wizard was started from
  would be run. `toolchain.on_path` looks only in PATH's folders.
- **On Apple silicon, a WeiDU that does not answer** is told apart from a
  wrong program: the Mac build is x86_64 and needs Rosetta 2
  (`softwareupdate --install-rosetta`), and the message says so.
- **None of mod_installer's options comes from the environment.** Its clap
  arguments each read an environment variable too: 29 of them in 16.0.0's
  `config/args.rs` and `options.rs`, such as NEW_EET_DIR, OVERWRITE and
  DOWNLOAD. Any the command line does not set would be the player's, so
  `install_run.mod_installer_env` drops them all (case-insensitively, for
  Windows). What mod_installer still reads from the player: its per-user
  parser configuration (confy, in the system's config folder, used when its
  version matches). That holds the strings it recognises questions by. It
  is the player's mod_installer configuration, as for the generated
  scripts, and is left alone.
- **The wizard runs mod_installer with `--download=false`.** Otherwise, for
  a mod not found, 16.0.0 and 12.1.1 both log "Please provide mod url" and
  download what the next line of their input names. That bypasses the
  project's download path (ADR-0003, ADR-0006) and its question parser.
  Measured: with the flag, a missing mod is "Failed to find mod".

**The folder answer on Windows.** #83 refused an accented BG:EE folder on
Windows until the path could be measured. `tests/test_real_mod_installer.py`
now measures it: a test mod asks for a folder, the planned log answers with
a folder name, and the answer travels through mod_installer to WeiDU, which
checks `FILE_EXISTS` on a file inside it. Three names:
- an ASCII name, the control (a missing file makes the test fail);
- `città – über`, which fits Windows' ANSI code page (cp1252);
- `Игры ゲーム`, which does not.

A program that opened paths through the ANSI API would pass the second name
and fail the third (review of #86), so the third is the one that says
something. On CI's Windows runner (run 40079746900), the official WeiDU v251
for Windows and the bundle's own mod_installer 16.0.0 build found the file
under all three names: 4 real tests passed, none skipped
(`IEMOD_REQUIRE_REAL=1`). WeiDU opens paths through the wide API.

The refusal is lifted. What stays unmeasured: real game data, and EET's own
tp2 rather than a test mod that reads a path the same way.

---

## ADR-0047 — RAR and 7z archives: the system's libarchive, then unar, then the player's own 7-Zip or WinRAR; none shipped

**Context.** About half of lcc-docs' direct download links (150 of 290) are
.rar, .7z or .exe. GUI-AUDIT item 40 planned "7-Zip in the bundles, after a
licence review of the unRAR clause". The review: 7-Zip's RAR code carries
the unRAR licence, which forbids using it to recreate the RAR compressor and
is not an open-source licence; Debian removes it (its `7zip` package is the
"dfsg" build). The maintainer asked for open-source tools that can be
included, and set Debian trixie as the minimum platform.

So the candidates were measured before anything was chosen
(`tools/rar_measure.py`, the `RAR extractors` workflow, docs/TESTING.md):
every distinct .rar link of lcc-docs, extracted by each tool and compared
file by file (SHA-256) with the official 7-Zip 26.00. Of 130 downloads, 105
are RAR (98 RAR4, 7 RAR5, 7 solid); the other 25 are not archives at all.

| Platform | libarchive (bsdtar) | unar | Debian's 7zip (dfsg) | Any |
|---|---|---|---|---|
| Debian trixie | 95 | 94 (RAR5: 0 of 7) | 1 | 100 |
| Windows (`tar.exe`) | 95 | - | - | 95 |
| macOS (system bsdtar, Homebrew unar) | 95 | 103 | - | 103 |

Every tool that did not extract an archive identically also exited non-zero
on it (the measurement records both), so the exit code tells success.

The measurement also found a defect in what shipped. 7-Zip was tried
first, and on Debian and Ubuntu `7z` is the dfsg build: it writes every file
of a RAR with the wrong contents and exits 2. unar then extracted into the
same folder - without `-f`, renaming its files beside the wrong ones - and
the result was reported as extracted. Run on real archives in this
repository's sandbox (Ubuntu's 7zip, bsdtar 3.7.2, unar 1.10.1), the old
order gave a tree different from 7-Zip's for every archive tried, with no
error.

**Decision.**

- **Nothing is bundled.** libarchive is part of Windows 10 and 11
  (`System32\tar.exe`) and of macOS, and one `apt install libarchive-tools
  unar` on Debian and Ubuntu; it opens 95 of the 105 on every system.
- **The order for .rar: bsdtar, unar, 7z, 7za, unrar.** unar (LGPL-2.1+)
  opens most of what libarchive cannot - solid RAR4 - and, from 1.10.8
  (Homebrew's), RAR5. Then a 7-Zip or WinRAR the player installed: used
  when there, never shipped, so their licences are the player's. Their
  standard Windows install folders are searched, as before.
  For .7z: 7z, 7za, bsdtar, unar (7-Zip's own format, and Debian's 7zip
  reads it). For a self-extracting .exe (`--allow-exe`): 7z, 7za, unar.
- **On Windows, bsdtar is `%SystemRoot%\System32\tar.exe`**, not `tar` from
  PATH, which may be Git's GNU tar (it reads no RAR).
- **unar runs with `-D` and `-f`**: the archive's own layout, as the
  measurement compared it, with no folder of unar's own around it.
- **Each tool extracts into a folder of its own** beside the destination,
  deleted when the tool fails, read-only folders included; only a tool that
  exits 0 has its files moved into place, then audited as before (ADR-0003).
  A move that fails (on Windows, an antivirus holding a file) counts as that
  tool's failure: what it moved is taken back and the next tool is tried. The 7z listing, when
  7-Zip can read the archive, still holds it to the zip/tar rules first.
- **When no tool is installed, the message says what to install per
  system** - and that Debian's 7zip cannot read RAR. It no longer suggests
  `p7zip-full`.

**Consequences.**

- On Debian and Ubuntu a RAR is extracted right or not at all: the silent
  wrong extraction is gone. `tests/test_archive_tools.py` pins the order,
  the fresh folder per tool (a tool that writes then fails leaves nothing),
  Windows' tar.exe, unar's flags, a failed move, a read-only leftover and
  the message; each failed before.
- Two solid RAR4 archives (027 and 030 in the measurement) no open-source
  tool opens; on trixie a solid RAR5 (023) too - bsdtar refuses its
  dictionary size and trixie's unar reads no RAR5, Homebrew's does. Those
  need the official 7-Zip or WinRAR, and the error names every tool tried.
- Windows without 7-Zip opens 95 of the 105: unar has no maintained Windows
  build. With 7-Zip installed - common there - the rest open.
- The bundles stay as they are; this is no new dependency. The measurement
  workflow can be re-run when libarchive or unar change.

**Amendment (2026-12-31): the zip rules without 7-Zip.** An audit found that only
7-Zip's list held a .7z or .rar to them. Without it - most Linux desktops, Windows
as installed - a 4.5 KB .7z of 30 MB of zeros, with the limit at 10 MB, was unpacked
whole, where the same .zip was refused.

- **What an unpacker writes is watched while it runs**, whichever it is: its folder is
  measured every quarter of a second, a file that is still growing too, and once more at its
  end. A large tree takes longer to look at, so the looks are spaced out to a tenth of the
  time, but never by more than a second; a folder reached by a link or by a Windows junction
  is not looked into. Over the ceiling, 2 GiB or 100,000 entries, it is
  stopped, what it wrote is deleted and no other tool is tried. It is the one limit that
  no list can get round. Measured (Linux, 3 GiB of zeros in 450 KB): bsdtar stopped after
  5.0 s and 2,101 MiB, unar after 9.7 s and 2,050 MiB; a 300 MB archive takes as long as
  before, one of 40,000 files 1.3 s instead of 0.6 with bsdtar. Without that second a bomb
  could buy itself time: 99,000 files of one byte, then 9 GiB of zeros, were stopped at
  2,598 MiB here and at 3,104 in the review, and are now at 2,220 and 2,387 (two runs). So
  a bomb can take the disk 2 GiB and what is written in the second or so after, for some
  seconds - more on a disk where a look is slow.
- **bsdtar lists the names and how many they are**, `bsdtar -tf`, where 7-Zip does not:
  read as it comes and stopped at the limit. A .7z has them in its headers; a solid .rar is
  unpacked to get at them, though nothing is written (in the review, one of 1.77 GB: 13.6 s
  in all instead of 7.5). Absolute names and
  `../` are refused before anything is written. It is asked in a UTF-8 locale, then in
  the player's own: libarchive reads a .7z's names in no other. A list that fails is no
  refusal; one that does not end in 120 s is.
  Windows' own `tar.exe` cannot be told: with a name outside the system's code page
  (Japanese, on windows-latest) both its list and its extraction end with status 1, so
  such a .7z needs 7-Zip there, as before.
- **It is not asked for the sizes.** Its mtree list unpacks everything to make them (7 s
  for 4 GB) and gives a name used twice once; the long list's columns move with the date
  and the owner's name. With the folder watched neither is needed.
- **Links, and an archive nothing lists, are left to the check after the unpacking**, now
  made before anything is moved into place: a symbolic link out of the root, and what is
  neither file, folder nor link. bsdtar writes nothing through a link (its default).
  Hard links are not told from files.

## ADR-0048 — One TLS context per process, built by the wizard before its window is drawn

**Context.** The release gate of 4.0.0 failed on the M3 test's limit: the
wizard's window waited 240 ms during a download on windows-latest. The
`GUI latency` workflow (docs/TESTING.md) measured it: 30 runs per OS,
ubuntu-latest worst 13.8 ms, windows-latest worst 64 ms. Every Windows gap
over 50 ms came before the download had sent its first event, with no
garbage collection in it. A faulthandler watchdog, which needs no GIL and
dumps every thread's stack when the loop has been held 40 ms, caught the
download's thread each time in `ssl._load_windows_store_certs`, called from
`HttpClient.__init__` → `urllib.request.build_opener` →
`ssl.create_default_context`. urllib builds a new TLS context for every
opener, and on Windows building one reads every certificate of the system
store and parses it while the GIL is held, so no other thread runs, the
window's included. Every `HttpClient` paid it: every download, catalogue
update and conflict check started from the wizard.

**Decision.** `net.https_context()` builds the default verifying context
once per process, under a lock, as http.client builds its own (through
`ssl._create_default_https_context`, so the PEP 476 hook a site may set is
honoured; ALPN http/1.1; post-handshake auth on), and every `HttpClient` passes it to its opener's
`HTTPSHandler`. An `SSLContext` may serve connections from several threads.
`api.prepare_https()` builds it ahead of time; `MainWindow` calls it in its
constructor, before anything is drawn. If building fails there (an
`SSLKEYLOGFILE` that cannot be opened, a broken trust store), the wizard
still opens and nothing is kept: the first HTTPS client builds it again and
reports the error as that run's failure, as before. The 100 ms limit of the M3 test
stays.

**Consequences.**
- The trust store is read once per process, not once per client. The
  wizard pays it at start-up, before its window appears; the command line
  pays it once at its first HTTPS client.
- What is accepted does not change: the same default context, certificate
  and hostname verification required, the system's trust store (the HTTP
  layer's policy in docs/SECURITY-MODEL.md).
  A trust store changed while the process runs is seen at the next start,
  not the next download.
- Measured after the change: windows-latest median 10.9 ms, worst 11.8 ms
  over 30 runs of the M3 test (before: 15.5 and 63.9 ms).
- Tests: `tests/test_https_context.py` (one build, shared, still
  verifying, the PEP 476 hook honoured, built by `prepare_https`, a failed
  early build left to the first run) and the wizard's test that the
  constructor builds it. The `GUI latency` workflow re-measures it.

## ADR-0049 — Every question a mod asks is known before the install starts; never answered by a timer

**Status**: accepted (the owner's decisions, 2026-10-31)
**Date**: 2026-10-31

### Context

A large EET install meets WeiDU questions (`ACTION_READLN`): a menu, a
yes/no, a number, a path. ADR-0045 answers them from the planned log's
recorded answers (`@wlb-inputs`), else asks the player, and never guesses.
That is safe but not deterministic: a question no answer covers stops the
install until someone answers it, possibly hours in. The owner asked for
deterministic installs, using what the other projects learned, without
reinventing the wheel. What they do, read on their code (GUI-AUDIT M8):

- Infinity Orchestrator/BIO: answers per component, in order, on the log line
  (`@wlb-inputs`, adopted by ADR-0045). The order shifts when a mod's
  questions change.
- Chriz Easy BG: an answer is sent only when its question appears
  (`PromptMatcher`; item 63, PR #98).
- Infinity Mod Runner: default answers as configuration, and "1" sent after
  30 s of silence. Rejected: a timer answers questions nobody read
  (ADR-0005), and a wrong menu choice installs quietly.
- BWS-NG describes questions as data for 4 components; the Forge has
  free-text notes of manual steps.

Measured (`tools/readln_census.py`, 2026-10-31) on the WeiDU files of 105 of
the reference build's 108 GitHub mods (3 did not clone): 8 mods hold a
READLN, 51 READLNs in all. Read lexically, 45 (88%) are reached from a
component - in its body, a function or macro it launches, a file it
includes, its ALWAYS block, with `%COMPONENT_NUMBER%`, the preamble's
constants and inlined files followed. The question is known for 42 of those
(93%): 25 are a .tra string, shown in the player's language, and 17 a fixed
text in the code (English whatever the language); 3 are printed from a
variable set elsewhere (LCA's `%xa_prompt%`), unknown. Of the 6 not reached,
5 are SCS's, behind paths its SFO library builds while installing
(`%sfo_loc%`), and 1 follows a `FAIL` (TDDz) and is never asked.

### Decision

1. **Before installing, the questions are known** (item 48,
   `iemod_fetch/readln.py`, pure): for each chosen component, every READLN
   it may reach, with its question's text in the project's language,
   whether it sits under a condition (may not be asked) or in a loop (asked
   until valid), and what could not be followed (`unread`). A question is
   keyed by its .tra reference (`@n`) - not by its text, which changes with
   the language and arrives inside mod_installer's ten-line window
   (ADR-0045, item 63) - else by its text.
2. **The player answers them in one place, before Install** (the coverage
   is `api.install_questions`: per component, its questions and the answers
   the log records, and an unattended forecast; the wizard's planned logs
   carry no answers until the questionnaire in phase 5, next, writes them):
   the answers are kept with their key,
   the mod's version and the component, and a preflight says whether the
   install can run unattended, listing what is still uncovered.
3. **Never a timed answer.** A question with no answer stops and asks, as
   ADR-0045 says; a timer never answers (owner, 2026-10-31).
4. **A watchdog that only warns** (owner, 2026-10-31): it tells "waiting for
   an answer" (mod_installer's `User Input required`), "slow but alive"
   (output still coming) and "silent for longer than the threshold" apart,
   and on the last one warns, with the last window of output. It never
   stops the install: a component working silently would be killed half
   done, an error this tool would cause. The threshold is measured first on
   real components' longest silences.
5. **What was asked and answered is written back** - the log's
   `@wlb-inputs` and the project's answers - so the same project installs
   again without a question.

### Consequences

- An unknown question (printed from a variable) is keyed by where it is asked
  and by which component - file, line, variable, component - never by an
  empty key. One component calling one asking function twice (LCA's
  `xa_determine_quantity` asks what its caller passes) still shares it, so an
  unknown question is never answered from a stored answer: it is asked.
- WeiDU's keywords are read case-sensitively (`SET end = 5` is a variable);
  a READLN after FAIL or ABORT in its block is never asked, except in a TRY's
  handlers, which run because the body failed.
- The component cuts are tp2.py's: a line `BEGIN` followed by a line opening
  with a string (`ACTION_DEFINE_ARRAY x` / `BEGIN` / `~a~`) would be taken
  for a component; no tp2 of the corpus has one. A question printed inside a
  function and read in its caller is found without its text.
- A lexical reading misses what runs at install time: a path built from a
  variable set while installing (SCS's SFO library), a question inside a
  program the mod starts, a condition on an earlier component. A first
  install of a mod never seen may still stop once; the second does not
  (point 5). The census says how much is missed, per mod.
- Whether WeiDU really asks a reached READLN takes a real install, which no
  runner has the game data for: `conditional` says it may not be. The real
  prompts credited in item 64 (Bardic Wonders 1008, Item Randomiser 510 and
  1100, Warlock 0) are the external check still to make - their repositories
  were not found under the names tried.
- Item 63 (PR #98) can recognise the question being asked from the texts
  read here instead of from the window's last line.

### Amendment (2026-10-31): the questionnaire, points 2 and 5

Built in phase 5. The planned log's answers are handed out in order, one per
question, batch by batch (ADR-0045), so an answer written ahead lands on the
right question only while every question before it is surely asked once.
`api.install_questions` marks a question `beforehand` while that holds,
from the component's first question:

- the run stops **before** a question under a condition: if it were not
  asked, its answer would go to the next question;
- it stops **before** a question whose key came already in the component:
  two questions that read alike would share one answer;
- it ends **after** a question asked until valid: an answer it refused would
  go to the next question, while with nothing left WeiDU's next try is
  asked of the player;
- a component whose reading could not follow a path, or with a question
  whose text is unknown (status `unknown`), has none at all;
- **in a batch** - mod_installer 16.0.0 runs consecutive components of one
  mod together and `prompts.Answers` hands their answers out from one
  queue - a component has none unless every component before it in the
  batch can be answered in full (every question beforehand, none asked
  until valid): else a question of an earlier one, left to the player,
  would take this one's answer (independent review of #107, reproduced).
  A batch is taken to be consecutive components of one tp2 file; whether
  mod_installer groups by tp2 or by mod folder was not confirmed - two
  installable tp2s in one folder, back to back, would be one real batch but
  two here (no such mod is known).

Before *Install*, the questions marked `beforehand` that have no kept answer
are put to the player in one window, under their component, with the kept
answers filled in. The answers are kept in `PROJECT/install-answers.json` as
{"tp2#number": {question key: answer}} and written into the planned logs as
`// @wlb-inputs:`, up to each component's first question with no answer
(`api.write_install_answers`). The confirmation then names the components
that may still stop to ask. Cancel in the window installs nothing. An answer
cannot hold a comma, the format's separator, nor anything Python's
`str.splitlines()` breaks a line at (`prompts.writable`); the window
refuses both, and a kept answer holding one (a file edited by hand) is not
loaded, so it is asked again instead of failing every install. The mods'
files are read for the questions on the worker thread that writes the plan,
not on the window's.

Not done here, and still to come:
- the mod's version beside the answers (point 2): a mod whose questions
  change between versions keeps the old answers under the same key;
- the questions after a condition, which are still asked during the install
  until item 63 can recognise a question by its expected text;
- the watchdog (point 4).

**Measured** (the 105-mod corpus of point 1, the same scan, 2026-10-31): 159
components reach a question, 1,187 questions counted per component (one
question reached by several components counts for each). Only **3** are
answerable beforehand under this rule, counted per component (the batch rule
can only lower it: the corpus has no install order) (DLC Merger, EET's mod converter, EEUI
Tweaks: 1 each), and 1 component has all its questions answerable. Without
SCS, whose 1,144 are its SFO library's, reached by every component and
unread or conditional: 3 of 43. What stops the first question of each
asking component (SCS left out, 16 components): a path that could not be
followed, 8 (EET's core: `%MOD_FOLDER%/lib/bgee_dir.tph`; TDDz); a
condition, 4 (Tweaks Anthology 3176, BP-BGT Worldmap's travel times - both
skip the question when a preset answers it); asked until valid, 3 (answered,
but nothing after it); unknown text, 1 (LCA). So the order of the log alone
answers little: most questions sit under a condition that is usually true on
a fresh install. Answering those safely needs the question recognised when
it comes - by its expected text, which point 1 knows - and answered by its
key, not by its place: the next step (item 48), after which the window can
offer the questions under a condition too.

### Amendment (2026-10-31): answered by question during the install

`api.start_install` now takes the questions (`install_questions`) and the
player's answers (`load_install_answers`). When mod_installer puts a question
to this program, `prompts.match_question` looks for the batch's expected
question texts - read from the mods' files in the log's language - at the
**end** of mod_installer's window, starting a word: white space read
loosely, a `%variable%` as anything on its line (WeiDU fills it in); never a
text with fewer than 12 characters besides its variables, nor one ending in
a variable (anything after its words would match); the longest matching text
winning (a shorter one may be its tail), and two different questions
matching equally meaning no match. A stored answer is given **once per
question per batch**: asked again - a loop refusing it, or a question asked
on purpose several times - the player answers (independent review of #111,
reproduced with the real binaries: a refused answer had been given again
16 times in 40 s). A recorded answer knows its question only on a row this
program wrote (`write_install_answers`); another tool's row - answers as
asked, skipped ones left out - is handed out in order, as before. Recognised, the question is answered by its key: the player's
answer, else the log's recorded answer for that very question (taken out
of the queue wherever it is, so the others stay in step); with neither, it
is asked - a recorded answer meant for another question is never given to
it. Not recognised, it takes the next recorded answer, as before: nothing
changes for a question the texts do not cover.

So the questionnaire now offers every question answerable by question
(`install_questions`' `by_question`): its text known and recognisable as
above, one mod_installer puts to anyone at all (its choice words, below),
and no other component of its batch asking the same - also those under a
condition, after one asked until valid, or after a component that may still
ask. A component whose every question has an answer, by its place or by
question, counts as answered; no other question counts. A field left empty
is asked during the install (kept as such, so it is not offered again) -
so an answer that is just Enter (a default) cannot be given beforehand any
more; one kept as "" from before still is, until the window saves that field
again. The log's `@wlb-inputs` still carries only the answers
whose place is sure (the rules above), for other tools that read it.

**Measured with the real mod_installer 16.0.0 and WeiDU v251**
(`tests/test_real_mod_installer.py`): a question under a condition is
recognised in the real window and answered by question; when the condition
skips it, the next question gets its own answer.

**Measured, a limit of mod_installer that this does not lift**: it puts a
question to this program only when its window holds one of its choice words
or phrases (`src/config/parser_config.rs`: "choose", "select", "enter", "do
you want", "[y]es or [n]o", "is this correct?"...) or a bell character. A
question with none is never put to anyone: WeiDU waits until mod_installer's
timeout per mod, 3 hours by default, and the install then fails. Of the 42
distinct READLNs of the corpus whose text is known, **11** have none: 8 are
SCS's SFO library pausing ("press a key to continue", in its debugging
paths), 2 EET's mod converter (a developer tool), 1 DLC Merger's "Try again
(y/n)?" after a DLC it could not find. mod_installer reads its words from a
parser config (`confy`, `parser.toml` in its own configuration folder);
adding the expected texts there would make it ask them - on Linux and macOS
through the child's configuration folder, on Windows only in the player's own
folder (the known-folder API ignores the environment). That is a decision
still to take (the warn-only watchdog, point 4, will at least say it).

### Amendment (2026-10-31): the watchdog, point 4

Built in `InstallRun._pump`. It tells apart a question being put to the
player (the loop waits on the answer: nothing is said), output still coming
(alive), and **no output for longer than `SILENT_S`** with no question: then
it says so once - an `Event("watchdog")`, shown on the install page with
`!!` and in the status line - with the last five lines of output, and goes on
waiting. It never stops the install. When the last lines end with a question
the batch's mods ask (`match_question`) that has none of mod_installer's
choice words, it says that WeiDU seems to wait for an answer mod_installer
does not put to anyone, and that it will wait until mod_installer's timeout
(the limit measured above). mod_installer 12.1.1's rows of dots, which come
exactly while WeiDU is silent, are not output; an answered question's window
is no longer the last output (independent review of #115, both reproduced).

**The threshold is provisional: 10 minutes.** No real install's silences
could be measured here (no runner has the game data, and the corpus is files,
not runs). So each run measures them: the longest stretch without output in
each batch goes into `install-plan/results.json` (`"silences"`), and the
threshold is to be set from the longest ones real installs record, with a
margin. Until then a component that works silently for more than 10 minutes
(SCS's big components, EET's core on a slow disk) is said, not harmed.

### Amendment (2026-12-22, item 64): what led to a question asked in a loop

Bardic Wonders 1008 and Warlock 0 print the question (`Make Garrick a
Troubadour? [1] Yes [2] No`) before a `WHILE`, and only `Please select 1 or 2
and press Enter.` at the READLN. The reading kept the second alone, so the
questionnaire asked the player to answer without saying what. `readln.Prompt`
now carries `context`: what was printed before the loop, since the last
question or block end. It is shown, never matched, and not part of the key,
so stored answers and the recognition of a question are unchanged.

When one component asks the same line after different lead-ins (two loops, or
Warlock 0's two game-specific ones), one stored answer would serve both: such
a key is neither offered nor answered from stored answers, and the question is
asked during the install.

### Amendment (2026-12-30): an answer belongs to the question as it read

A question's key, its .tra reference, is the same in every language and version of a
mod; what may be answered is not. Measured: `s`, given to an Italian `[s]ì o [n]o`, was
written into the log of the same component installed in English, `[y]es or [n]o`, and
was not asked again. This also closes "the mod's version beside the answers" above.

- `install-answers.json` keeps, beside each answer, the question as it read (with what
  led to it): `questions`, {component: {key: text}}. Not the language or the version:
  a mod updated with the same question keeps its answer.
- Only the questions the window shows get today's text with their answer. Two components
  may ask the same, and then only one's can be offered: the other's answer was given to
  whatever it read then.
- When it reads otherwise now, the answer is not used and the question is asked again,
  with the old answer and the old text shown. If it cannot be offered before the install,
  the answer is still not used and stays in the file, to be shown when it can.
- An answer kept by an earlier version has no text: it is filled in and shown once, to
  confirm. A question keyed by its own text is outdated only by the line that led to it.
- A corrected typo in a mod's question asks it again too: the safe side.

---

## ADR-0050 — A rename waits out a file Windows holds for a moment

**Status:** accepted (2026-10-31). GUI-AUDIT M8 item 66.

**Context.** On Windows a file another program holds open - an antivirus
scanning what was just written or extracted, the search indexer - cannot be
renamed or replaced until it lets go: `os.replace` fails with
ERROR_SHARING_VIOLATION (32), ERROR_LOCK_VIOLATION (33) or ERROR_ACCESS_DENIED
(5), and the download, the extraction or the backup stops with it. Chriz Easy
BG met it and retries such renames (`engine/src/fs_retry.rs`, MIT, read at
508256a: 12 attempts, 10 ms doubling to 1 s, about 5.3 s). Here 11 places
renamed: 8 `os.replace`/`os.rename` (`atomic.py`, `archives.py`, `backup.py`
x2, `datasync.py` x2, `net.py`, `toolchain.py`) and 3 `shutil.move` in
`install.py`: a tp2 folded into its folder, the old copy moved to
`.backup/`, and the mod's entries moved into the mods folder one by one.
Those were worse than a refusal: when Windows refuses the rename,
`shutil.move` copies and then deletes, and a held file split the mod.

**Decision.**
- `atomic.retried(operation, budget_s=...)`: on Windows, a `PermissionError`
  whose `winerror` is 5, 32 or 33 is tried again, waiting 10 ms doubling to
  1 s, up to 12 attempts and at most `budget_s` in all; any other error, and
  every error on other systems, is raised at once. CEBG's measure, its idea;
  no code taken.
- Two budgets (review of #102). `PATIENT_S`, 5.3 s, for what runs off the
  GUI's thread: downloads, extraction, backups, data refreshes. `BRIEF_S`,
  0.15 s, for `atomic.write_text`: it also runs on the GUI's thread (the
  order page's drag, Save, the decisions), where a held file must not freeze
  the window for seconds; small files are let go quickly.
- An ERROR_ACCESS_DENIED no wait ends is raised at once: the target is a
  folder that is already there (a leftover `.old`, a backup name taken
  within one second) or a read-only file (review of #102).
- `atomic.replace`, `atomic.rename` and `atomic.move` use it, and every
  rename in the tool and the wizard goes through them. `atomic.move` renames;
  it falls back to `shutil.move` only across file systems (EXDEV), never
  because a file is held.
- A mod's folder moves from the staging folder in **one** rename (the
  staging folder is under the mods folder: one file system), never entry by
  entry. If that rename fails, the copy it replaced (moved to `.backup/`) is
  put back; if that fails too, one error says the install failed and where
  the old copy is kept. `install.py` now has 4 `atomic.move`s: the tp2
  fold, the old copy aside, the mod in, the old copy back.
- The folder keeps the mode the unpacker gave it; one its owner cannot
  write (some unpackers restore 0555) is made writable by its owner while
  it is still in staging, before the move: on POSIX a folder its owner
  cannot write cannot be renamed into another folder (the rename rewrites
  its `..`), and WeiDU must create `<mod>/backup/` in it (second and third
  reviews of #102; the test runs as a non-root user to show it).
- A test walks the tool and the wizard and fails on any `os.replace`,
  `os.rename`, `os.renames` or `shutil.move` - called, or imported by name -
  outside `atomic.py`.

**Consequences.**
- A file held for under about 5 s no longer stops a download, an
  extraction, a backup or a data refresh on Windows; one held longer still
  does, with Windows' own error. A project file written from the window
  waits at most 0.15 s, then fails as before.
- A mod is installed whole or not at all: the old copy stays or comes back.
- Measured on the test suite only: the hold is simulated (a fake operation
  raising the Windows errors); no antivirus was run.

---

## ADR-0051 — The game is closed before an install starts; a game started meanwhile is said, not stopped

**Status:** accepted (2026-10-31, GUI-AUDIT M8 item 67)

### Context

When a game, a launcher or another WeiDU is running from the game folder
while a mod is installed into it, the install can fail. The game opens
`dialog.tlk`, and WeiDU writes that file at the end of a component. On
Windows a program holding `dialog.tlk` open makes that write fail. Another
WeiDU can also write the same files at the same time.

Chriz Easy BG makes two checks (`engine/src/preflight.rs` L399, L735, MIT;
the idea only, nothing is copied):

- no running executable under the target folder;
- the talk tables open exclusively.

It makes them before the install and again before each batch. It can do so
because it starts WeiDU itself, one batch at a time.

This program does not start WeiDU: mod_installer does. Read in its 16.0.0
source, mod_installer logs `Installing mod ...` and starts that batch's WeiDU
right after it (`installers.rs` L144, `runner.rs` L198). This program learns
of a batch only from that log line, when WeiDU is already starting. There is
no point between two batches at which it could hold mod_installer back.

### Decision

1. **Before the install and before a resume**, `gamelock.problems` refuses
   to start in two cases:
   - a running program's executable is under one of the games' folders. The
     listing comes from `/proc/*/exe` on Linux, `ps -o comm=` on macOS, and
     `K32EnumProcesses` + `QueryFullProcessImageNameW` on Windows.
   - on Windows, a `dialog*.tlk` (at the root, or in `lang/*/`) cannot be
     opened for reading and writing with no sharing.

   The two refusals are told apart. "The game is running" names the
   program and its pid; "is open in another program" names the talk table.
   Each says to close it and try again, and the ConfigError carries it,
   like the other preflight refusals. There is no "install anyway": what
   stops the install is closed by the player (review of #105).
   - **Wine and Proton (Linux)**: for a Windows program, `/proc/<pid>/exe`
     is Wine's loader (`wine64-preloader`), not the game. When the loader
     is a wine binary or the command line names an `.exe`, the command
     line's first two words are read as well. A `Z:\...` path is `/...`;
     another drive is resolved through the process's `WINEPREFIX` (else
     `~/.wine`) `dosdevices` link. The working folder is not used: Wine's
     own helpers (services.exe, explorer.exe) may inherit the game's
     folder and outlive the game.
   - **A talk table held for a moment** (an antivirus, the indexer) is
     tried again, 5 times about 30 ms apart, before it is refused.
2. **At each batch during the run**, only the programs are listed again. A
   program found there is said once, as a warning in the install's output,
   and the install goes on. The warning names the program and says why
   WeiDU may fail. It cannot stop the batch, which has already started.
   Stopping would cut a component in half, which is worse than the failure
   it would prevent. The talk tables are not checked during the run: WeiDU
   itself holds them then.
3. This install's own mod_installer and WeiDU are ignored when they sit in
   the game folder. So is this program itself, by its pid and
   `sys.executable`: the Windows zip or the GUI unpacked beside Baldur.exe
   would otherwise refuse every install, naming a program the player cannot
   close because it is the one asking (review of #105).

### Consequences

- What is not seen:
  - a process this user may not inspect: another account's, which `/proc`
    refuses with EACCES and which is skipped without an error, or an
    elevated one on Windows;
  - a Wine game started through a launcher whose command line names
    neither the game's `.exe` nor a path under its folder;
  - on macOS, a game whose executable is outside the folder given, when the
    folder is an .app's `Contents/Resources` and its executable is in
    `Contents/MacOS`.
- A listing that fails refuses nothing. It is treated as nothing found,
  because refusing on a listing error would block an install with no way
  round it.
- Elsewhere than Windows nothing locks a file against WeiDU, so the
  talk-table check is Windows only.
- Item 67 as proposed asked for a check *before* each batch. That is not
  possible while mod_installer drives WeiDU, and would need this program to
  start WeiDU batch by batch itself. That is outside this item; until then,
  what item 67 still lacks is that check.

---

## ADR-0052 — A mod this tool cannot download is supplied by hand, held to a download's checks

**Status:** accepted (2026-10-31, GUI-AUDIT M8 item 68)

### Context

Some mods are published only on pages this tool cannot download from:
- Gibberlings3, Spellhold Studios and Nexus answer a datacenter with a
  Cloudflare challenge (item 57);
- weaselmods and others put the file behind a JavaScript button or a login.

The download phase marks these mods "No download found" or "Failed". The
player then had to unpack the file into the mods folder by hand, which
skipped every check made on a download.

Chriz Easy BG (`engine/src/acquire/manual.rs`, MIT; the idea only) opens
the page, lets the player pick the saved file, and takes it only if its
size and sha256 match pinned values. It neither scans nor watches a folder.

### Decision

1. **In the wizard**, a row not yet there gets two buttons:
   - *Open the mod's page* opens the URL the run's record names (http/https
     only) in the browser;
   - *Choose the saved file...* opens a file dialog.

   Nothing else is read: no Downloads folder is scanned or watched.
2. **`api.supply_download(project, mod, path)`** runs
   `download_selection(only=[mod], supplied={mod: path})`. This is the same
   run as a download (`api.run(..., supplied=)` and `Options.supplied`), so
   the mod gets the same plan entry, the same tp2 expectation (manifest
   override, then the catalogue's), the same advisories, the same state
   file and the same report. A mod no source names (an unresolved item) is
   moved into the run's items for it.
3. **The runner's `_supply` checks the file as a download is checked**
   (`_local_file`):
   - a regular file;
   - under the byte ceiling (`--max-bytes`);
   - an archive by its first bytes, so a saved Cloudflare page is refused
     as `not_an_archive`;
   - the manifest's pinned `sha256` when there is one (`checksum_mismatch`).

   `install_from_archive` then requires this mod's tp2 where WeiDU looks.
   The file is read where it is, never moved or changed. A copy already
   there is replaced and kept in `.backup/`, because the player asked for
   this mod.
4. **The state records** `origin: supplied`, the sha256 and the file's name
   (`supplied_file`). The record keeps the page as its `url`. A later run
   counts the mod as installed and verified.

### Consequences

- **The size-and-sha256 match as proposed needs a pin.** Pins exist for
  GitHub release assets (`--emit-pinned-manifest`) and for a manifest's own
  `sha256`. A Gibberlings3, SHS or Nexus mod usually has neither, so for it
  the tp2 check is what holds the file, as it holds every download. The
  sha256 it had is recorded, so a pinned manifest made after it holds the
  next install to it.
- **The recorded sha256 is trust on first use**, and is never a pin. A
  pin lives in the manifest, and a supplied file never changes it: a file
  that differs is refused with "this file is not the one pinned for this
  mod" and both hashes. The state's sha256 is a record. It becomes a pin
  only when the player writes a pinned manifest (`--emit-pinned-manifest`),
  which takes it for an entry with none and keeps an existing one: a
  supplied file that reached the state matched that pin. Until then, a
  later supply of another file for the same mod is checked by its tp2
  again, not against the first file.
- **An installer `.exe`** (some SHS and Nexus mods) is refused by
  `safe_extract`, unless the project allows self-extracting archives
  (`allow_exe`). It is never run. The GUI opens a page only for an
  `http`/`https` URL: never `file:`, `javascript:` or another scheme.
- **The hashing and the unpacking run in the page's worker thread**, as a
  download does, never on the window's thread (ADR-0048).
- **The command line has no flag for it.** It is the wizard's.
- **Not run against the gated sites**: no runner reaches them. The tests use
  a stub transport and real archives, checking that nothing is fetched and
  that the chosen file is left as it was.

---

## ADR-0053 — What each component came to: WeiDU's verdicts, held to WeiDU.log

**Status:** accepted (2026-10-31, GUI-AUDIT M8 item 69)

### Context

An install ended with mod_installer's exit code: 0, or not. That code does
not say which component failed, which went in with warnings, or which were
never reached. Items 47 (the known-issue classifier) and 53 (the
post-install report) both need that per component.

Chriz Easy BG (`engine/src/weidu/verify.rs`, `log.rs` L136-140, MIT; the
idea only) reads WeiDU's own verdicts and WeiDU.log before and after.

Measured with the real mod_installer 16.0.0 and WeiDU v251:
- mod_installer's default `--weidu-log-mode` is `autolog,logapp,log-extern`
  (`config/log_options.rs`), so it starts WeiDU with `--logapp --autolog
  --log-extern`;
- WeiDU therefore appends every run of an install to one `WSETUP.DEBUG` in
  the game folder;
- each WeiDU run is a block that opens with `WeiDU v NNNNN Log` and the
  command line (`... mod/mod.tp2 --force-install-list 0 1 ...`);
- in each block, every component has `Installing [Name]` and, when it ends,
  one of `SUCCESSFULLY INSTALLED`, `INSTALLED WITH WARNINGS` or `NOT
  INSTALLED DUE TO ERRORS` followed by the name.

### Decision

1. **`results.py` (pure, core layer) parses the debug text.** In each
   block, the command line's component numbers are taken in order by its
   `Installing [Name]` and `SKIPPING: [Name]` lines. Measured with the real
   WeiDU: a component whose REQUIRE_PREDICATE fails gets `SKIPPING: [Name]`
   and no verdict, so it does not shift the others (review of #109). Each
   verdict goes to the component it names.
   - The `Installed ~Name~` lines WeiDU saves give the exact number of each
     component it installed.
   - Where the order contradicts them (a component passed over without a
     word), only those exact numbers are kept, and a failure is left to the
     log.
   - A run cut short leaves its last component with no verdict.
2. **WeiDU.log is the authority on what is in the game.** A planned
   component added to the log during the run is installed; the debug file
   only adds "with warnings". Where the two disagree, the log wins and a
   note says so:
   - the log lists a component the debug file says failed;
   - the debug file says a component went in, but the log does not list it.

   A component in the log before the run is "already installed". One in
   neither is "not reached", or "not installed (errors)" when the debug file
   says so.
3. **`InstallRun` reads the files, never `results.py`.** Before the run, for
   each game mod_installer installs into (`phases()`, as `command()` gives
   them), it records the planned keys, the game's WeiDU.log and the debug
   file's size. After the run it reads only what was appended past that
   size, so an earlier install's debug file is never taken for this one. A
   debug file that shrank was replaced, and is read whole.
4. **The results go in `Outcome.results`** and in
   `install-plan/results.json` (`{"v": 1, "components": [...]}`), written on
   every run, empty when mod_installer cannot start. `Outcome.ok` stays the
   exit code.

### Consequences

- A component that failed, one that went in with warnings, and the ones the
  run never reached are now told apart; items 47 and 53 can build on them.
- The debug file name depends on the log mode, so it is mod_installer's
  default that this relies on. A player's own `--weidu-log-mode log X`
  cannot reach it, because this program clears mod_installer's options from
  the environment (ADR-0045). With another file, no verdicts are found and
  the log alone decides, which the note says.
- Measured with the real binaries on Linux; the WeiDU verdict strings are
  the same on every system.
- The install page lists the components that need a look (with warnings,
  errors, not reached, the two sources disagreeing) and counts them all; a
  note that says nothing went wrong ("no word on it in the debug file",
  "already installed before this run") is not listed.

**Amendment (2026-12-22) - mod_installer's own check of the last component is
turned off; this one covers it.**

*Context.* The wizard installed on Windows from its own installer, driven
through a mock EET install (#145, run 51142716271), stopped after the first
component: `Last installed WeiduComponent { tp_file: "BG1UB.TP2" ... } does not
match component installed: ... { tp_file: "bg1ub.tp2" ... }`. After each
component mod_installer 16.0.0 compares the last line of `weidu.log` with the
plan (`installers.rs`, `get_last_installed`). Its equality (`component.rs`,
`impl PartialEq`) ignores case in the folder, the language and the number, not
in the tp2's file name. WeiDU writes that name in capitals; the plan has it as
the mod's author wrote it. So on Windows an install went past its first
component only when that mod's tp2 was in capitals already.
- On a case-sensitive file system the file is `WeiDU.log` and mod_installer
  opens `weidu.log`: there, on most Linux systems, the check did not run. Where
  case does not count (ext4 with casefold, NTFS or vfat mounted on Linux) it did,
  and stopped the install the same way.
- CI's Windows install missed it: every log in `test_real_mod_installer.py`
  was written in capitals. They are now as the wizard writes them.
- 4.1.0 gives mod_installer the same command (read in its source; not run).

*Decision.* `install_run.command` and the generated scripts pass
`--check-last-installed=false` (in 16.0.0's `--help`).

What the check gave, and what gives it now:

| Case | mod_installer's check | Here |
|---|---|---|
| WeiDU fails | not its job: WeiDU's exit status stops the run | the same |
| WeiDU ends well, the component is not in WeiDU.log | stops | listed as "not reached" at the end; what depends on it, WeiDU itself refuses (REQUIRE_COMPONENT) |
| WeiDU.log gains a component nobody planned | stops | new: listed, "installed, though the plan does not name it" |
| The same component in other capitals | stops, wrongly | the same component: names are compared in lower case |

*Weighed:* writing the plan's tp2 names in capitals, as WeiDU does. It keeps
the check, on Windows only: the two systems would go on behaving differently, a
component that skips itself (a false REQUIRE_PREDICATE) would stop an install
on Windows and not on Linux, and the plan the player reads would no longer name
the files as they are.

*Batch mode.* mod_installer refuses this option together with `--batch-mode`, and
with BATCH_MODE set to anything, "false" included. The scripts leave it out when
MOD_INSTALLER_ARGS or BATCH_MODE asks for batch mode, and say so at their top;
a BATCH_MODE mod_installer reads as no (0, f, n, no, off, false, in any case:
measured) is cleared. The wizard clears BATCH_MODE and never asks for it. At the pinned commit batch mode then stops by
itself after a batch of several components, whatever the case (measured):
the check compares the log's last line with the batch's first. Upstream's
5e309d9 fixes that; it is not in the build this project pins.

*Consequences.* An install behaves the same on every file system. What is lost
is the stop at the very component that did not go in: it is said at the end.
ADR-0053's comparison is by tp2 file name and number: unlike mod_installer's, it
does not notice a component installed in another language, nor a tp2 of the same
name in another folder.
The generated scripts do not run ADR-0053's comparison: WeiDU's output and
WeiDU.log are what the operator has, as on Linux until now. The fault is
upstream's; a report is drafted in the pull request for the owner to send.

**Amendment (2026-12-23) - the report to mod_installer (the owner's decision).**
The owner opens it, with the draft in pull request #150 brought to upstream
HEAD 5e7c5ba, where the case-sensitive comparison of `tp_file` is still there.
Nothing has been sent.

---

## ADR-0054 — A mod that changes how the game starts is told, with the program to start

**Status:** accepted (2026-10-31, GUI-AUDIT M8 item 71)

### Context

Once EEex is installed, the game must be started through its loader. The
game's own program crashes. A player who starts the game as before blames
the install. The wizard does not say so today.

Read in Bubb13/EEex at a6d21ab (v1.3.1; no licence file: facts only):
- the main component, `BEGIN @1 LABEL ~B3-EEex-Main~` (number 1), copies
  the loader into the game folder (`COPY ~EEex/loader~ ~.~`);
- the quick-menu core, #0, copies no loader;
- the README: "The game must be started using InfinityLoader.exe / EEex.exe
  after installation; any attempt to start the game using the vanilla
  executable will result in a crash";
- InfinityLoader replaces EEex.exe from v0.9.0;
- the support table: Windows native, Linux "via Proton / Wine", macOS
  "via CrossOver".

Chriz Easy BG's `docs/curation/components/EEEX.md` L28-29 says the same.

### Decision

1. **`launch.py` (pure, core layer) keeps a table of loaders**, keyed by
   tp2 file name and the components that install one. Today it has one
   entry: `eeex.tp2` component 1 → InfinityLoader.exe.
2. **`launch_advice({log: text}, platform)` reads the planned logs.** For
   each log that installs such a component it gives, once:
   - the program to start;
   - why;
   - off Windows, what EEex needs there: the Windows game through Proton
     or Wine on Linux, or through CrossOver on macOS, because the native
     Linux and macOS games cannot start it.
3. **`api.install_launch_advice(plan_dir, platform=None)`** reads
   `plan_dir`'s planned logs and returns those entries. It writes nothing.
   The install page says them after a successful install, for the game that
   is played (in EET the EET game's log), and only when this run did not
   report the loader's component as not installed or not reached.

### Consequences

- A player who installs EEex is told, after the install, which
  program starts the game, and on Linux or macOS what that requires.
- Only EEex is listed, because only it was read. Mods that need EEex and do
  nothing without it (BGEE Graphics Enhanced, BG2 HD; G3 thread 40143) are
  not flagged: their tp2 names were not checked. They are left for item 53's
  report.
- The table follows EEex's numbering; if upstream renumbers its main
  component, the entry must follow.

---

## ADR-0055 — Room and the right WeiDU are checked before installing, as warnings

**Status:** accepted (2026-10-31, GUI-AUDIT M8 item 49)

### Context

An install can stop half-way for reasons that could have been seen
beforehand:
- the disk fills up;
- the backup does not fit;
- the WeiDU in use is older than a mod requires.

Infinity Mod Runner and BWS-NG check room before they start. Nothing here
did: `install_run.preflight` refuses a wrong game folder or a missing
program, but says nothing of space or WeiDU's version.

### Decision

`readiness.findings` (shell layer, under the runner) and
`api.install_readiness(games, mods_dir, weidu, backups_dir=None)` return
warnings in words. They never refuse: the player decides.

1. **The backup's room is exact.** `backup.size(game_dir)` is what
   `create()` copies: the files at the root, `override/` and the talk
   tables. A test holds the two equal. If the free space where backups go
   (`shutil.disk_usage`, on the nearest folder that exists) is less, the
   warning names both sizes.
2. **The install's room is an upper estimate, said as one.** On each game's
   drive the estimate is the staged mods' bytes (what WeiDU may copy into
   the game) plus what a backup copies (what WeiDU may back up before it
   overwrites, into each mod's backup folder in the game).
2b. **What lands on one drive is added up** (review of #114). In EET,
   BG:EE, EET and the backups folder are often on one drive. The needs
   (each game's install estimate, the backup) are grouped by device
   (`os.stat(...).st_dev` of the nearest existing folder) and their sum is
   compared with that drive's free space. The staged mods are counted once
   per drive, because each mod goes into one game. The warning lists what
   lands there. The backup part is exact. The game part counts only what a
   backup copies: the root files, `override/` and the talk tables, never
   `data/` or `movies/`. It therefore overestimates by at most the size of
   `override/` and the talk tables, not by the size of the game.
3. **WeiDU's version.** `--version` (toolchain.version_of) is compared with
   the version this program is tested with (`toolchain.VERIFIED`, 25100),
   and with the highest `WEIDU_VER >= N` (or `> N`, as N + 1) found in a
   staged tp2, tpa or tph. The warning names the file. A WeiDU that does
   not answer gets no warning, since `toolchain.find` reports it already.
4. **`install_run.preflight` is not changed**, so it stays clear of the
   other session's watchdog work. The install page shows these warnings
   next to `install_known_issues`.

### Consequences

- A full disk or an old WeiDU is said before the install, not discovered
  half-way through.
- It walks each game folder and the mods folder: measured at 0.9 s for
  40,000 files in `override/` (Linux, folder cached); a cold disk or
  Windows is slower. A window calls it off its own thread (ADR-0048).
- A drive whose free space cannot be read is not measured. That covers a
  network path, a drive letter that is not there (the walk up to the
  nearest existing folder ends at its root), and an `OSError` from
  `disk_usage`. Nothing is said about such a drive, and it is never an
  error.
- The install's room is only an estimate. WeiDU can need more (a mod that
  unpacks archives into the game) or much less (most copy a few files).
  The warning says it is an estimate.
- "The newest WeiDU" is the one this program is tested with, not the
  latest release: no network call is made here.
- How many mods test `WEIDU_VER` was not measured (no unpacked corpus in
  this session). The check reads WeiDU's own variable, as mods use it.

---

## ADR-0056 — The Linux bundles are measured on the distributions players run, after each release

**Status:** accepted (2026-11-01)

### Context

The wizard's and the command line's Linux zips are built on ubuntu-24.04,
held to Debian trixie's glibc, and started once inside debian:trixie
(ADR-0043 amendment). Players also run Fedora Atomic (Bazzite), Arch
(CachyOS) and newer Ubuntus.

The CI and release workflows install five system libraries for Qt
(`libgl1 libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3`) on an
ubuntu-24.04 runner, which has the rest already; the README named none.
Those cover the offscreen start that CI checks. Read with `ldd` on the 4.0 bundle on an Ubuntu 24.04 host,
Qt's xcb plugin (the one an X11 or XWayland desktop uses) needed eight
libraries that list leaves out: `libxcb-cursor`, `-icccm`, `-util`,
`-image`, `-keysyms`, `-render-util`, `-xkb` and `libxkbcommon-x11`. No
check had measured what a desktop start needs, or what each distribution
calls it.

### Decision

1. **`tools/distro_libs.sh`** runs as root in a fresh container of a
   distribution:
   - it reads with `ldd` the libraries the bundle's Qt links to and the
     system lacks, for a headless start (offscreen), an X11/XWayland
     desktop (xcb) and a native Wayland session;
   - it asks the distribution's own package index which package ships each
     one (`apt-file`, `dnf repoquery --whatprovides`, `pacman -F`), and
     installs them;
   - it starts the wizard offscreen (`--check`), before and after;
   - it runs the command line's `--version` and `--help`.

   Nothing comes from a hand-written list: the output names each missing
   soname and the package that filled it.
2. **`.github/workflows/bundles-distros.yml`** runs the script on a
   published release's Linux zips. release.yml dispatches it for each tag
   it publishes (its publish uses `github.token`, whose `release` event
   starts no workflow); it also runs on a release published by hand, on a
   pull request that changes it or the script (measuring the latest
   release), and by hand for any tag. It runs in fedora:latest, archlinux:latest, ubuntu:24.04,
   ubuntu:latest and debian:trixie. A job fails if the wizard does not
   start offscreen once its packages are in, or if the command line does
   not answer. A desktop (xcb) library still missing after its package is
   a warning.
3. **It is a workflow of its own, not a job of release.yml.** It measures
   five systems whose images change under it, and a library one of them
   renames must not hold a release back. release.yml keeps gating the
   floor, Debian trixie, as before.

### Consequences

- The per-distribution package list in the README and docs/GUIDA-TEST-REALE.md
  comes from a measurement of the published bundles, and is measured again
  for every tag release.yml publishes.
- What runs in a container is not a desktop. The xcb and Wayland sets are
  measured by `ldd` (every library resolves) but not started: the first
  real window on each distribution is the real-test guide's to confirm.
- Images on Docker Hub and the ECR mirror limit anonymous pulls. A job that
  cannot pull fails, named, and runs again by hand.

---

## ADR-0057 — mod_installer is told the plan's questions through its parser config

**Status:** Accepted (2026-11-01). Amends ADR-0049's measured limit.

### Context

mod_installer 16.0.0 puts a line of WeiDU's output to this program only when
the line looks like a question to it (`src/config/parser_config.rs`,
`string_looks_like_question`, read from the release's source). It checks
**each line on its own**, ASCII-lowercased and trimmed:

- a bell character makes it a question;
- otherwise a progress word ("installing", "creating") makes it not one;
- otherwise one of its choice phrases or words does.

WeiDU waits on a question with none of these until mod_installer's
timeout, 3 hours per mod, and then the install fails. Lines that are not
UTF-8 are dropped before this check (`src/raw_reciever.rs`).

mod_installer reads these words from a parser config. confy 2.0.0 loads it
as `parser.toml` from an app folder resolved by etcetera 0.10. It uses the
file only when `metadata.mod_installer_version` equals its own version;
otherwise it writes its defaults over the file.

ADR-0049 said that on Windows the folder could only be the player's own,
because the known-folder API ignores the environment. That was wrong. Read
from etcetera's source: its Windows strategy reads `APPDATA` from the
environment first, and asks the known-folder API only when it is unset.

### Decision

1. **One config per install, never the player's.** `install_run.start`
   writes the file under `PROJECT/install-plan/mod_installer-config/`
   (`mi_parser.write`). Only mod_installer's environment points at it:
   - Linux and macOS: `XDG_CONFIG_HOME` (etcetera uses its Xdg strategy on
     macOS too), so the file is `<dir>/mod_installer/parser.toml`;
   - Windows: `APPDATA`, so the file is
     `<dir>/mod_installer/config/parser.toml`.

   `HOME` is left alone. The player's own `parser.toml`, if they have one,
   is neither read nor changed.
2. **Contents.** The file holds mod_installer 16.0.0's defaults, copied from
   its source and compared in a test with the file the real binary writes.
   To them it adds one choice phrase for each expected question
   (ADR-0049's texts) that mod_installer would not ask. The phrase
   (`mi_parser.phrase`) comes from the question **as WeiDU prints it**
   (`readln.Prompt.raw`: its lines and spaces as written; the `text` the
   questionnaire shows has its spaces collapsed, and a phrase taken from it
   matched no printed line when the question had two lines or two spaces -
   review of #120, reproduced with the real binaries). Any line starts
   mod_installer collecting the question (`src/parser.rs`: the lines after
   it are appended until the output is quiet), so the phrase is the longest
   piece of the **last** line that has a piece of at least `MIN_TEXT` (12)
   letters. A rule or heading line ("*****", "=====") is never chosen while
   a later line says more: a phrase that mod_installer meets in other output
   makes that output a question too (second review of #120). A piece lies
   between the line's `%variables%` and any non-ASCII character (an NBSP
   before "?" in a UTF-8 text is left out), ASCII-lowercased as Rust's
   `to_ascii_lowercase` does. A line holding a progress word gives no
   phrase.
3. **Version.** The file carries `mod_installer_version = "16.0.0"`, the
   version the bundle carries. A different mod_installer would write its own
   defaults over it (measured), so `install_run.version_of` asks the
   program first (`--version`) and writes nothing for another version: the
   install then counts no phrase as added. mod_installer loads, and on a
   mismatch rewrites, its parser config **before** it reads its arguments
   (`src/main.rs`, measured): `--version` itself is run against the
   install's folder (`install_run.version_of`) or a scratch folder
   (`toolchain.version_of`, which `toolchain.find` and readiness use and
   which, before this, touched the player's own file).
4. **What counts as asked.** `mi_parser.asked` replaces the whole-text
   check in two places, the questionnaire's `by_question` (api) and the
   watchdog's "a question mod_installer does not put to anyone". A question
   counts as asked when one of its lines looks like a question to
   mod_installer, with variables left out, or when its phrase is in the
   install's config.

### Measured

- **The real binary.** mod_installer 16.0.0 was built from the release's
  source tarball:
  - it loads the generated file and leaves it unchanged;
  - with `15.0.0` in the file, it replaces the file with its defaults.
- **A real install** with WeiDU v251 (`tests/test_real_mod_installer.py`).
  A mod asks "How many extra kits should be installed?", which has no
  choice word:
  - with the config, the question reaches this program and is answered by
    its key;
  - with the phrase removed, the install waits until the test cancels it
    after 120 s.
- **A real install, three forms** of that question: one line, a heading line
  before it, two spaces inside it. Each is answered by its key; before the
  review's fix the last two waited.
- **The corpus** (105 mods, `tools/readln_census.py`, which now records the
  raw text). It has 37 distinct known question texts, 19 of them on more
  than one line. 11 have none of mod_installer's words on any line:
  - 8 "press a key to continue" lines from SCS's SFO library;
  - 2 questions from EET's converter (menus: the phrase is the last option
    line with 12 letters, not the bare "2. Yes");
  - DLC Merger's "Try again (y/n)?" (the phrase is the piece before
    `%dlc_name%`).

  Each of the 11 gets a phrase from one of its printed lines: the 8 SFO
  lines ("... press a key to continue") whole; for EET's two
  menus, the last option line with enough letters ("1. no (skips usually
  unneeded changes)", "2. yes (add evaluate_buffer everywhere ...)"); for
  DLC Merger, `could not find dlc "`. That each one then stops the real mod
  (SCS, EET, DLC Merger) is **not** measured: the real test runs synthetic
  mods. ADR-0049 counted 42 distinct texts; this
  count dedups differently.

### Consequences

- A known question no longer waits 3 hours just because of its wording.
  Unknown texts (a `%variable%` printed whole, text not resolved) are still
  not covered; the watchdog still reports them.
- **False positives.** A line printed elsewhere that holds a phrase is sent
  to this program as a question when the output goes quiet. If no expected
  text ends that window, it is put to the player - or, where the log still
  holds unused recorded answers, given the next one, which WeiDU (not
  reading) keeps for its next READLN: a wrong answer to a later question.
  Phrases hold at least 12 letters and come from the last line that says
  enough, never a rule or heading before it; the config holds the whole
  plan's phrases for every batch. Not measured on a real install.
- **Inherited variable.** WeiDU, and whatever a mod runs, inherits
  `XDG_CONFIG_HOME` or `APPDATA`. No mod in the corpus was checked for
  reading it. A tool started by a mod that keeps settings there would find
  an empty folder. This is not measured.
- **Version lock.** The defaults are pinned to 16.0.0. A new mod_installer
  needs its defaults compared again; the test against the real binary's
  file is what catches a change. The questionnaire (`by_question`) assumes
  the phrases will be in place, as they are with the mod_installer the
  bundle carries: with another, or when the file cannot be written, the
  install writes none and the watchdog says so, but the questionnaire has
  already offered those questions.
- **Charset.** mod_installer drops a whole output line that is not UTF-8
  (`src/raw_reciever.rs`). When WeiDU prints a mod's text in another
  charset (a cp1252 .tra and no HANDLE_CHARSETS: mostly the original games,
  not the Enhanced Editions), a line with an accented letter never reaches
  the check, whatever its phrase: such a question still waits, and the
  questionnaire still counts it. Not covered. For UTF-8 text the ASCII
  piece is matched; a question with no ASCII piece of 12 letters gets
  none.

---

## ADR-0058 — A bundle's children do not see its libraries, and its libraries ship with their licences

**Status:** accepted (2026-11-01)

### Context

GUI-AUDIT item 61 left two gaps in the bundles (reviews of #70).

1. **The DLL folder on Windows.** PyInstaller's bootloader calls
   `SetDllDirectoryW` with the bundle's `_internal`. A process the bundle
   creates (git, gh, 7-Zip, unrar, mod_installer, the browser) inherits
   that DLL directory and can load the bundle's OpenSSL or libffi instead of
   its own. `childenv` already did the same job on Linux and macOS, where
   the bootloader's change is in the environment (`LD_LIBRARY_PATH`). On
   Windows it is not in the environment, and it belongs to the whole
   process, not one thread.
2. **Licence texts.** The texts of the libraries the bundles carry were
   missing. They were read from the published 4.1.0 zips:
   - the Linux command line carries 11 libraries from the Ubuntu 24.04
     build system: libssl and libcrypto (Apache-2.0), libffi, libbz2,
     liblzma, libsqlite3, libz, libzstd, libuuid, libtinfo, and
     **libreadline (GPL-3.0)**;
   - the Linux wizard carries about 90, among them GTK 3 and its stack
     (pulled in by Qt's gtk3 platform theme), krb5, libgcrypt (LGPL),
     libsystemd and readline;
   - neither Linux zip had a text for any of them. The wizard did not even
     have Python's licence;
   - on Windows, python.org's LICENSE.txt (676 lines) already carries the
     third-party texts (bzip2, libffi, the Apache License, zstd...), and
     the command line shipped it; the wizard did not.

### Decision

1. **`childenv.popen` and `childenv.run`** create every child under one
   process-wide lock:
   - on Windows, in a bundle, the DLL directory is cleared just while the
     child is created, then put back at once;
   - the wizard's own loading (Qt's plugins, Python's extension modules)
     sees the DLL directory as before. Clearing it for good would have
     changed that loading, which was not measured;
   - outside a Windows bundle, `run` is `subprocess.run` itself;
   - every call site uses them: auth, archives, toolchain, and
     mod_installer's start in install_run. The wizard's "open the page"
     runs under `api.starting_program()`.
2. **Measured in the real bundle.** On Windows, cli_bundle.py builds a
   probe with PyInstaller and runs it. A child started through childenv
   must see no DLL directory, and the bundle must keep its own; otherwise
   the build stops. This runs in release.yml's bundle jobs, which also run
   (publishing nothing) on every pull request that touches `packaging/**`,
   as #121 did. On that run (job 124812676391) the measurement was:
   - the parent's DLL directory: `...\probe\_internal`;
   - a plain child: the same `_internal`, so the child inherits it;
   - a child started through childenv: an empty DLL directory;
   - the parent afterwards: its own `_internal` again.

   A unit test on Windows CI measures the inheritance itself, both ways.
3. **readline is excluded from both bundles.** It is GPL-3.0 and serves an
   interactive prompt neither program has; without the module, the library
   is not collected. Each bundle's check stops a build that still carries
   `libreadline*` or `libgdbm*`.
4. **Every library taken from the build system ships with its licence.**
   `add_system_licences`, used by both bundles:
   - lists the shared libraries outside Python's own and outside the
     wheels' folders. PySide6's Qt and ICU are covered by NOTICE-Qt.txt,
     including the links to them;
   - asks dpkg which package installed each one, and copies that package's
     `/usr/share/doc/<package>/copyright` into `licenses/system/`;
   - writes NOTICE-system-libraries.txt with each library, its package's
     exact version, and where that version's source is (Launchpad for
     Ubuntu, sources.debian.org for Debian). That source address is what
     the GPL and LGPL ask for;
   - copies the common licences those copyright files name
     (`/usr/share/common-licenses/<X>`) into
     `licenses/system/common-licenses/`. Debian's copyright files point at
     them without their text (review of #121): Apache-2.0, GPL-2,
     LGPL-2.1, MPL-1.1 and 9 more in the wizard's local build;
   - stops the build when a library has no owning package, no copyright
     file or a named licence with no text, and when a Linux build finds
     libraries but has no dpkg to ask. It does not ship without a
     licence;
   - finds each library's package through the path the loader resolves it
     to (`ldconfig -p`, where PyInstaller took it), then by name.
5. **Both bundles carry Python's LICENSE.txt**, the wizard's too.

### Consequences

- The libraries, versions and copyright files are the **build system's**:
  ubuntu-24.04, the release runner. They are not the player's
  distribution's. What a player's system must add for the bundle to
  start is ADR-0056's measurement; this record is what the zip itself
  carries.
- Measured locally (Ubuntu 24.04, a standalone Python 3.14): the wizard's
  bundle carries copyright files for 70 packages and no readline. The
  dpkg strictness caught Qt's and ICU's links on its first run; they are
  now recognised as the wheel's.
- The macOS zip has no dpkg. Python's LICENSE.txt is its record, as
  before; what that build carries from macOS itself was not measured.
- GTK 3 still ships in the Linux wizard, now with its licences. Leaving
  Qt's gtk3 platform theme out would drop it (tens of MB), but that
  changes how the wizard looks on GNOME, so it is the owner's call and not
  done here.
- The lock is held only while a child is created. For a program started
  with Popen that is milliseconds. For the browser it is as long as
  `QDesktopServices.openUrl` takes, which goes through ShellExecute:
  hundreds of milliseconds, possibly seconds. During that time another
  thread waits to start its child. A Qt plugin the main thread loads in
  that window would see no DLL directory; this has not been observed.
- The LGPL and GPL source is offered as an address: Launchpad or
  sources.debian.org, at the exact version shipped. It is not attached to
  the release as mod_installer's is, because for about 70 packages that
  would add hundreds of MB to every release. Attaching it is the owner's
  call if a distribution host is not enough.

### Amendment (2026-12-22): Qt's modules that are not LGPL stay out

**Context.** NOTICE-Qt.txt says Qt is used under the LGPL-3.0. The published
4.1.0 wizard zips, on all three systems, also carry Qt Virtual Keyboard: its
input-method plugin and its libraries. Qt offers that module under a
commercial licence or the GPL-3.0, not the LGPL
(<https://doc.qt.io/qt-6/qtvirtualkeyboard-index.html>). The wizard does not
use it; PyInstaller collects it with Qt's other plugins. The notice also gave
Qt's source as the folder of every version.

**Decision.**
- `gui_bundle.drop_unused_qt` removes from the built folder the plugin, its
  libraries, and Qml and Quick, with every link to them. Read from the import
  tables of the 4.1.0 bundles, only the keyboard uses Qml and Quick, on
  Linux, Windows and macOS.
- `check_unwanted` stops a build that carries any Qt module outside the LGPL:
  the closed list `QT_NOT_LGPL`, from <https://doc.qt.io/qt-6/licensing.html>
  for Qt 6.12, plus Charts and Data Visualization (GPL-3.0 on their own
  pages) and the two commercial-only modules of
  <https://doc.qt.io/qt-6/qtmodules.html>. Qt's Wayland client plugin is
  LGPL-3.0 and stays. The keyboard's and the compositor's plugins and QML
  files, whose names do not all start with Qt's, are known by their path
  (review of #147).
- NOTICE-Qt.txt gives the source of the exact Qt and PySide6 versions, and
  says no GPL-only module is in the folder.

**Consequences.** Measured by applying it to the published 4.1.0 zips, each
packed again before and after with this project's own `pack`:

| | Folder | Zip |
|---|---|---|
| Linux | 236.5 -> 219.0 MB | 93.3 -> 86.8 MB |
| Windows | 132.9 -> 119.0 MB | 54.6 -> 48.6 MB |
| macOS | 118.3 -> 105.4 MB | 44.6 -> 39.8 MB |

- No on-screen keyboard of Qt's in the wizard; the desktop's own is another
  program. Typing on a touch screen (Steam Deck) was not tried, before or
  after.
- The list is by name and for Qt 6.12: a module Qt adds under the GPL later
  is not caught until the list is read again, when PySide6 moves.
- 3.0.0, 4.0.0, 4.0.1 and 4.1.0, every release with the wizard's zips, carry
  the keyboard on all three systems, and stay as published.

### Amendment (2026-12-30): what Qt itself starts, on Linux

The player's trial of 4.5.0: *Open the log folder* did nothing. Reproduced with the
published AppImage and an `xdg-open` that writes down its environment: Qt starts it
with this process's own, so with `LD_LIBRARY_PATH` and `QT_PLUGIN_PATH` inside the
bundle. A file manager made with Qt then loads the bundle's Qt in place of its own.
`childenv` was never asked: only the DLL folder of Windows was cleared around
`QDesktopServices.openUrl`. A mod's page opened from the download page went the same way.

- **In the Linux bundle the wizard starts `xdg-open` itself** (`iemod_fetch_gui/opening.py`),
  with `childenv.child_env`. Putting the environment right only around `openUrl` was
  not chosen: Qt may start the program after it has answered. An opener that ends with an
  error is said, with the path. In a Flatpak Qt goes on asking the desktop's portal.
- **`child_env` also leaves out what `QT_PLUGIN_PATH`, `QML2_IMPORT_PATH` and
  `QML_IMPORT_PATH` have inside the bundle**: PyInstaller's Qt hook sets the first. A
  password window of KDE's that git opens is a Qt program too.
- The folder's path is written at the bottom of the window whatever happens.
- Not tried on a KDE desktop: the trial with the player's own is what will say it.

---

## ADR-0059 — What krion64 saw of a mod is shown as its words, with its source and its day

**Status:** accepted (2026-11-01)

### Context

GUI-AUDIT item 51. krion64's data carries two kinds of text that the
wizard did not show.

- **Its weekly repository scan**, `version_cache.json`, gives every
  repository a few fields. Measured live on 2026-11-01, it covers 690
  repositories:
  - `body`: the release notes, the release author's markdown;
  - `pushed`: the day of the last push;
  - `archived`;
  - `release_name`.
- **Its per-mod records** carry notes. Measured on 814 records (local copy
  of 2026-10-22):
  - `no` (notes) in 813;
  - `rq` (requirements) in 21;
  - `ic` (incompatibilities, in words) in 46;
  - `eet_compat` ({ver, place}) in 84;
  - `in` in 17 and `rec` in 10.

All of it is third-party text, typed by hand. The scan is also a snapshot:
"archived" is true as of the day krion64 scanned, not necessarily today.

### Decision

1. **Text, never markup.** Release notes and krion64's notes are read as
   strings:
   - control characters other than newlines and tabs are removed, as
     are the bidirectional marks and overrides (U+200E/F, U+202A-202E,
     U+2066-2069); a lone CR becomes a newline;
   - the tag and the release date go through the same filter, with a
     length cap;
   - release notes are cut at 1,500 characters, notes at 1,000, with " ...";
   - in the mod's details they are HTML-escaped whole, newlines kept;
   - no link and no image is ever made from them. The details panel opens
     no links either (`setOpenLinks(False)`, as before).

   A test passes `<a href>`, `<img src>` and `javascript:` through both,
   and they come out as literal text.
2. **Every line names its source and its day.**
   - For what the scan saw of a repository (archived, last push, release
     notes), the day is that entry's own `checked`: "Archived on GitHub,
     according to krion64's scan of 2026-03-14". It can be months before
     the cache's commit. In the live data, 52 of 690 entries were last
     checked in March 2026 and 1 in May, against a commit of October
     (review of #123).
   - For krion64's notes (no, rq, ic, EET), the day is the commit the
     community-data cache fetched (`sources.json`).
   - When the data is not the cache's, or the cache has no record, the line
     says the day is not known.
   - The "krion64" label is about where the data comes from. A caller that
     passes its own `mod_db` or releases to `mod_choices` gets the label
     with no day; the wizard never does this.
3. **Shown:** notes, requirements, incompatibilities, EET (version and
   place), and of the repository the last push, "archived", and the release
   notes with their release's name and date.
4. **Not shown:** `in` and `rec` are left out. They appear in only 17 and
   10 of 814 records, too rare to rely on.
5. **The wizard only.** These go into `mod_choices`' entries. The CLI's
   mods-v1 document is unchanged.

### Consequences

- On the local data (1,045 mods, the EET list), 502 mods show what the
  scan saw of their repository: 456 with release notes, 7 archived. 689
  show krion64's notes.
- The notes are krion64's and the release authors' words. The wizard
  shows them; it neither checks nor follows them.
- A long changelog is cut. The full text is on the release's page, which
  the wizard does not link from that text.
- The same rule covers the rest of the wizard (follow-up of #123). The
  helpers are in `iemod_fetch_gui/text.py`:
  - `plain_tip` for tooltips, spaces kept;
  - `critical`, `question` and `information` for message boxes, in plain
    text;
  - QLabels that show names or messages are set to `PlainText`.

  A test fails on a tooltip that is neither a fixed string nor
  `plain_tip`, in every page. pages/install.py follows the same rule:
  - WeiDU's question to the player, the mod's own text, goes through
    `get_text`, a QInputDialog whose prompt is plain text (review of #124);
  - the confirmation (known issues, readiness, mods' names, paths) and the
    prerequisites tooltip go through `question` and `plain_tip`;
  - its labels were already plain text, except two that show only our own
    names.

---

## ADR-0060 — On Linux the wizard is also an AppImage, and Qt's X11 libraries travel inside it

**Status:** accepted (2026-11-16)

### Context

The owner chose AppImage now, and Flatpak later, for Linux. On Windows, a
per-user installer will sit beside the zip. A GUI rewrite (Electron,
Tauri) was weighed and dropped:
- it would rewrite the wizard and its 181 GUI tests, and put a second
  runtime beside the Python core;
- on Linux it still needs GTK (Electron) or WebKitGTK (Tauri) from the
  system;
- its default is HTML, the class of problem #124 closed.

Apptainer was dropped too: it runs on no gamer's Windows, and is rarely
installed on a gaming desktop.

Measured while building one, 2026-11-16:
- **PyInstaller copies a library only if the build machine has it.** The
  release runner lacked libxcb-cursor and the rest of the xcb set, so the
  zip went without them and players had to install them. On the build
  machine here, installing them first put all eight in the bundle, with
  their copyright files (ADR-0058), for about 200 KB more.
- **tools/distro_libs.sh ran `ldd` without the bundle's own folder.** The
  bootloader puts that folder first on LD_LIBRARY_PATH, so the
  per-distribution lists (ADR-0056) may name libraries the bundle already
  carries.
- **AppImage's excludelist** leaves to the host the GL driver (libGL,
  libEGL, libdrm, libgbm), libX11/libxcb, libwayland-client, fontconfig,
  freetype, harfbuzz, expat and zlib. They must match the host's driver
  and X server.

### Decision

1. **The release installs Qt's X11 libraries before building.** These are
   libxcb-cursor0, -icccm4, -image0, -keysyms1, -render-util0, -util1,
   -xkb1 and libxkbcommon-x11-0. The zip and the AppImage then carry them,
   with their copyright files.
2. **`packaging/appimage.py`** builds the AppImage:
   - it unpacks the checked zip unchanged into an AppDir under `usr/lib/`;
   - it adds AppRun, a desktop entry checked by desktop-file-validate, and
     an SVG icon;
   - it packs the AppDir with appimagetool 1.9.0 and the type2-runtime
     tagged 20251108, both downloaded at pinned URLs and refused unless
     their sha256 matches;
   - it starts the result once, offscreen, with `--check`.
3. **The release checks the AppImage on five distributions.** It starts it
   in fedora:latest, archlinux:latest, ubuntu:24.04, ubuntu:latest and
   debian:trixie, every time the release workflow builds, pull requests
   included. Each container has only the excludelist's libraries installed:
   GL/EGL, X11, xcb, fontconfig and freetype, under each distribution's
   names. The AppImage runs extracted (`APPIMAGE_EXTRACT_AND_RUN=1`) because
   a container has no FUSE; this is also the documented fallback for a
   player.
   - The runtime (type2-runtime) is static and does not need libfuse2. To
     mount, it needs `fusermount3`, which a desktop with FUSE has.
4. **The AppImage is a release asset** like the zips: in SHA256SUMS,
   attested, and named in the notes. The zip stays. The release's SBOM
   describes the Python package's environment; neither the zips nor the
   AppImage are in it, and that is unchanged here. Their folder's own
   records stay: NOTICE-system-libraries.txt, licenses/system/, and readline
   left out.
5. **No integration into the desktop by itself.** The desktop entry and the
   icon are inside the AppImage, for the player's AppImage manager (Gear
   Lever, AppImageLauncher) if they use one. Nothing is written into the
   home folder unasked.
6. **The runtime's licences are stated.** It is MIT, built with musl
   (MIT), with libfuse (LGPL-2.1), squashfuse (BSD-2-Clause), zstd
   (BSD-3-Clause) and zlib linked in statically.
   NOTICE-AppImage-runtime.txt names them and the tagged source. The
   LGPL-2.1 text is copied from the build system to
   `licenses/appimage-runtime/LGPL-2.1`; without it, the build stops.
7. **distro_libs.sh counts what the bundle's own folder holds as present**,
   as the bootloader does. It does this by taking those names out of
   `ldd`'s "not found" list, not by setting LD_LIBRARY_PATH. With that
   variable set, Arch's ldd listed nothing: ldd is a bash script, and bash
   loaded the bundle's libreadline and libtinfo from Ubuntu and could not
   start; `2>/dev/null` hid the error. When the bundle does not start but
   the measurement names nothing, the job fails with "EMPTY". It also
   starts a release's AppImage, when one is attached, before and after the
   offscreen packages ("APPIMAGE before|after").

### Consequences

- A player starts one file, with no `apt install` for Qt's own libraries.
  The desktop must still provide its GL driver, X11 and fonts, as for any
  AppImage, plus FUSE to mount it, or `--appimage-extract-and-run`.
- It is 70 MB locally against the zip's 75 MB, from the same folder; 85.9 MB
  in CI, where the zip is about 93 MB.
- **libfuse is LGPL-2.1 and linked statically** into the runtime. Its
  source is the runtime's tagged source. Whether that covers relinking for
  every distributor is not argued here; it is how AppImages are
  distributed. The offer of source rests on the upstream tag staying. It
  could be attached to the release, as mod_installer's is, if the owner
  wants it independent of upstream.
- **Not measured yet:**
  - a real desktop, mounted with FUSE rather than extracted: the guide's to
    confirm, Bazzite and Steam Deck first;
  - a real window. Every start in CI is offscreen (QT_QPA_PLATFORM), so
    the xcb and Wayland plugins and the xcb libraries now in the bundle
    are measured with ldd but never loaded. The real-test guide's
    checklist has a row for each;
  - bundles-distros' full package measurement of an AppImage: it starts
    with the first release that carries one.
- **Re-measured on 4.1.0 with the corrected count** (this PR's
  bundles-distros run, all five distributions):
  - to start offscreen, the zip needs only the graphics driver: libegl1
    and libgl1, libglvnd-egl/-glx, or libglvnd. The old list's libX11,
    fontconfig, freetype, glib, dbus and xkbcommon were already in the
    bundle;
  - the window needs the xcb set, which this PR puts in the bundle, and
    libwayland-cursor for native Wayland;
  - the README's lists are the new measurement.
- **The AppImage built in this PR's CI** (85.9 MB) started with `--check`
  on fedora, archlinux, ubuntu:24.04, ubuntu:latest and debian:trixie.
  Each had only the excludelist's libraries installed, and none of Qt's
  own.
- **Next, in separate PRs:** a Windows per-user installer (Inno Setup),
  winget, then Flatpak. Signing (SignPath Foundation) is the owner's
  application to make.

**Amendment (2026-12-22) - the window's libraries, checked; Wayland's two too.**

*Context.* The first real windows (#145) did not open: on Debian trixie with
only the excludelist's libraries, `Could not load the Qt platform plugin "xcb"`
for want of libxcb-shape; on Wayland without XWayland, the same for `wayland`
for want of libwayland-cursor. Qt then aborts (exit 134). A desktop usually has
all three through its own programs, which is why nobody had met it.
- libxcb-shape0 was not in the release's apt list.
- libwayland-cursor and -egl were on the runner: PyInstaller leaves out every
  libwayland by name (`depend/dylib.py`), to keep them with the system's
  libwayland-client and GL driver.
- AppImage's excludelist names libwayland-client only.

*Decision.*
1. The release installs libxcb-shape0; `gui_bundle.py` adds libwayland-cursor
   and libwayland-egl by name, with their copyright files (libwayland is
   MIT-style, "X11" in Debian's words). libwayland-client stays the system's.
2. `packaging/appimage_libs.py` stops the build when a program in the AppImage
   names a library that is neither in it nor in the excludelist, vendored at
   commit c6b215f; and when it carries one the list leaves to the system,
   unless named there with why.
3. libgbm and libdrm go from the bundle, if there: they are Mesa's, half of the
   graphics driver, and must be the system's. X11's client libraries, fontconfig, freetype and the
   small ones PyInstaller always took stay, as in the zip since 3.0.

*Consequences.* About 50 KB more. The two come from Ubuntu 24.04 (1.22) and
call the system's libwayland-client; #145 opens the window on Wayland alone on
each distribution of its matrix, and is what says so if a newer one breaks.
When Wayland's plugin cannot load, Qt already falls back to xcb by itself; only
where neither can does it abort.

*Known risk, for after 4.2.0.* The bundle carries Ubuntu 24.04's libstdc++ and
libgcc_s, and libexpat and libz. Where the system's Mesa and LLVM need newer ones
(Fedora, Arch), the graphics driver may fail to load in this process. Not
measured: the offscreen checks and ADR-0066's bench have no graphics card
and do not load a GL driver. To try on a real one; then either leave them to the
system or use the bundle's only when they are the newer.

## ADR-0061 — On Windows the wizard is also a per-user installer, built with Inno Setup

**Status:** accepted (2026-11-16)

### Context

The owner asked for a Windows exe that installs itself, as the community
does it (ADR-0060's context). The zip works, but a player must choose where
to unpack it, finds no Start-menu entry, and has nothing in "Installed apps"
to remove it with.

Options weighed:
- **PyInstaller `--onefile`:** one exe that unpacks itself into %TEMP% on
  every start. That is slower, antivirus programs flag it more often, and it
  hides Qt's DLLs, which the LGPL wants replaceable (ADR-0043). Dropped.
- **MSI (WiX):** what administrators deploy. Per-user MSIs are awkward, and
  WiX adds a .NET toolchain to the release. Dropped for now.
- **NSIS:** capable, but its scripting language is harder to review.
- **Inno Setup:** free for any use, widely used by open-source Windows
  programs, a declarative script, and per-user installs without UAC
  (`PrivilegesRequired=lowest`). Chosen.

### Decision

1. **`packaging/windows/iemod-fetch-gui.iss`** installs the zip's folder
   with two additions: the program, Qt as separate DLLs, mod_installer,
   LICENSE, NOTICE-*.txt and licenses\, plus Inno Setup's licence
   (`licenses\inno-setup\license.txt`) and `NOTICE-installer.txt`.
   - It installs per user, without an administrator: `PrivilegesRequired=lowest`
     with no override, `{autopf}` = %LOCALAPPDATA%\Programs\iemod-fetch-gui.
   - It shows LICENSE on the licence page.
   - It adds a Start-menu entry; a desktop icon only if the player ticks it.
   - Its AppId is fixed, so a newer version upgrades the installed one.
   - It is x64 only, like the zip.
   - It has no [UninstallDelete]. The uninstaller removes what it installed
     and nothing else: the community-data cache
     (%LOCALAPPDATA%\iemod-fetch\data), the projects and anything the
     player made stay.
   - Its one [InstallDelete] empties `{app}\_internal` before installing.
     That folder is PyInstaller's, all of it, so nothing a player made is
     there; without this, a library or plugin a newer version no longer
     carries would stay beside the new ones after an upgrade (review of
     #132). The program, mod_installer and the licence files beside it are
     replaced file by file.
   - **A downgrade is not refused.** An older installer replaces a newer
     version, as an upgrade does, with the same emptying of `_internal`.
     A player going back to an older release on purpose is served by it;
     refusing would need Pascal code in the script for a case nobody has
     reported. The README says so.
2. **`packaging/windows_installer.py`** builds it on Windows:
   - it downloads Inno Setup 6.7.3 and refuses it unless its sha256
     matches, before running it. The binary comes from the release assets
     of jrsoftware/issrc, Inno Setup's own repository, where its authors
     publish each version: a release asset does not change once published,
     so its digest is stable. jrsoftware.org serves the same version but
     refuses this build environment (HTTP 403), so the digest could not be
     measured there;
   - it installs it silently, portable, into the build's work folder;
   - it puts Inno Setup's licence into the folder it installs, from the
     copy that compiles it: `licenses\inno-setup\license.txt`, with
     `NOTICE-installer.txt` naming it, the version and its tagged source.
     The setup program and `unins000.exe` are Inno Setup's code, under its
     licence (BSD-style: keep the copyright notice, do not misrepresent the
     origin). Without the text, the build stops;
   - it compiles the script, with the version read from `iemod_fetch`.
3. **Every release build tries it as a player would** on windows-latest:
   - installs a build of the same folder as version 0.0.0, with one file
     more in `_internal`, then this one over it. "Installed apps" must then
     list this version, in the same folder, with one uninstaller (no
     `unins001.exe`), and the extra file must be gone: an upgrade replaces,
     it does not install a second copy or keep the old one's libraries;
   - checks the installed folder holds the program, LICENSE, licenses\,
     Inno Setup's licence and its notice;
   - starts the installed program once, offscreen, with `--check`;
   - puts a file in the data cache and in a project;
   - uninstalls it silently, then waits, up to 3 minutes, for the program
     and then the "Installed apps" entry to be gone (the uninstaller returns
     at once and removes the entry last); fails if either stays, or if
     either file went with it;
   - prints one line per step, so the release log shows each.
4. **It is a release asset** like the zips: `iemod-fetch-gui-windows-x86_64-setup.exe`,
   in SHA256SUMS, attested (its name matches `dist/iemod-fetch-*`), named
   in the notes. The zip stays.

### Consequences

- A player double-clicks one file, with no administrator and no UAC
  prompt, gets a Start-menu entry, and removes it from "Installed apps".
- **It is not signed.** SmartScreen warns about the installer as it does
  about the zip's exe, perhaps more, since installers are watched closely.
  Signing (SignPath Foundation) is the owner's application to make; until
  then the notes say so.
- **The wizard does not read the installer's folder for data.** It reads
  mod_installer beside its own exe, as from the zip, and keeps its data in
  %LOCALAPPDATA%\iemod-fetch; projects stay where the player put them.
- **What the uninstaller leaves**, and how to remove it by hand (the
  README says the same):
  - the projects, in the folders the player chose;
  - the community-data cache, `%LOCALAPPDATA%\iemod-fetch\data`: delete
    `%LOCALAPPDATA%\iemod-fetch`;
  - `%APPDATA%\iemod-fetch.ini`, only if the player wrote one: the program
    reads it, never creates it;
  - what was installed into the games, which WeiDU's own uninstall or a
    clean game copy undoes.
  The wizard writes nothing else under %APPDATA% or the registry; the only
  registry entry is Inno Setup's "Installed apps" one, which the
  uninstaller removes (checked).
- Inno Setup's licence is permissive (free, including commercially); its
  text and a notice ship in the installed folder. Nothing of it is linked
  into the wizard.
- **Measured in CI, not on a desktop:** the upgrade from a previous
  version, between two builds of the same folder, one carrying a file the
  other does not. A real upgrade, from one
  release to the next, starts with the second release that carries the
  installer.
- **Not measured yet:** a real desktop, with a window and SmartScreen; a
  real upgrade between releases. The real-test guide's checklist has a row
  for each.
- **Next, in separate PRs:** winget (its manifest points at this
  installer), then Flatpak.

## ADR-0062 — winget manifests are written for each release; sending them is the owner's

**Status:** accepted (2026-11-17)

### Context

winget is the package manager in Windows 10 and 11. A package there is a
set of YAML manifests in microsoft/winget-pkgs, added by a pull request to
that repository and checked by its pipeline (schema, installation, malware
scan). ADR-0061's installer is what such a manifest points at: per user,
silent switches known to winget for Inno Setup, and a fixed AppId.

Two things are not this repository's to do:
- sending the pull request to microsoft/winget-pkgs, which speaks for the
  owner and fixes the package's identifier for good;
- running `winget validate` in CI: winget is not guaranteed on GitHub's
  Windows runners.

### Decision

1. **`packaging/winget.py`** writes the three manifests of schema 1.10.0
   (version, installer, defaultLocale en-US) for a release tag, in
   winget-pkgs' layout (`manifests/g/gsamuele78/iemod-fetch/<version>/`):
   - identifier `gsamuele78.iemod-fetch`;
   - one x64 installer, `InstallerType: inno`, `Scope: user`, the
     release's URL, and the sha256 read from the release's SHA256SUMS, not
     from a new download: the bytes the release published and attested;
   - `ProductCode` `{AppId}_is1` and an `AppsAndFeaturesEntries` entry with
     the installer's DisplayName and Publisher, read from the same
     constants the installer script holds, so winget recognises what it
     installed;
   - the publisher, name, licence (MIT, with the URL of LICENSE at the
     tag), the project's URLs and the release's notes; a short description
     taken from the README's banner;
   - nothing that is not confirmed here: no Moniker, no Tags, no
     MinimumOSVersion. They are optional, and each would be a claim
     (a moniker free in winget-pkgs, a measured minimum Windows) that this
     repository cannot check. The owner can add them at submission;
   - a release without the installer has no manifests; the script stops.
2. **The installer's "Installed apps" name has no version**
   (`UninstallDisplayName=iemod-fetch`); the version is DisplayVersion.
   With the version in the name, the entry's name changes on every
   upgrade, and winget's matching of installed apps relies on it.
   ADR-0061's installer is in no release yet, so no player has an entry
   under the old name; the upgrade check in CI builds both versions from
   this script and keeps passing.
3. **The release's publish job writes them** from the final
   `dist/SHA256SUMS`, the file published with the release, and leaves them
   as the `winget-manifests` artifact. Not from the installer the Windows
   job built: a release run again for the same tag builds an installer with
   new timestamps inside, whose sha256 differs from the asset already
   published, and winget-pkgs would refuse it (review of #133). The step is
   optional: a failure warns and the release goes on, and the manifests can
   be made again from the published release (`python packaging/winget.py
   vX.Y.Z`). Not a release asset: they are input for winget-pkgs, not
   something a player downloads. It runs only where the release is
   published, so a pull request's run does not write them; the unit tests
   cover the script.
4. **The tests validate them against winget's own schemas**, copied
   unchanged from microsoft/winget-cli at tag v1.12.470 (MIT) into
   `tests/data/winget`, with their commit and sha256. The YAML is written
   by a small emitter in which every string is double-quoted (JSON's string
   syntax, which YAML's double-quoted scalars share), so a ':', '#' or
   quote in a description or URL is read back unchanged. The tests read the
   files back with a strict reader of that subset and validate what they
   read against the schemas; that reader shares the emitter's JSON syntax,
   so the independent check is PyYAML's `safe_load`, added to the `test`
   extra (review of #133). Nothing is added at runtime. Strings are written
   as UTF-8, not ASCII escapes: JSON would write a character beyond the BMP
   (an emoji) as a surrogate pair, which YAML does not join back.
5. **docs/RELEASING.md** says how the owner sends a version: by hand the
   first time (fork, copy, `winget validate`, `winget install --manifest`,
   pull request), then by hand or with `wingetcreate update`.

### Consequences

- Once accepted, `winget install gsamuele78.iemod-fetch` installs the
  wizard, and `winget upgrade` the next release.
- **Not measured:** `winget validate` and `winget install --manifest` on a
  real Windows, and winget-pkgs' pipeline. Only the schema is checked here.
  The unsigned installer may be held for manual review there.
- **The identifier is the owner's to confirm** before the first
  submission: once accepted, it stays.
- The vendored schemas are a snapshot: a newer manifest version (1.12)
  means copying its schemas and raising MANIFEST_VERSION together.
- **Next:** Flatpak (separate PR). Signing (SignPath) is the owner's
  application to make.

## ADR-0063 — In a sandbox the running game cannot be seen; the player confirms it is closed

**Status:** accepted (2026-11-17)

### Context

ADR-0051 refuses an install while a program runs from a game folder. On
Linux it lists /proc. In a Flatpak sandbox (ADR-0064) the process
namespace is the sandbox's own: /proc holds this program and its children,
never the game. The list came back without the game, which reads as
"nothing running", and the install went on with the game open: the case
ADR-0051 exists to stop, made silent by the sandbox.

Ways to see the host's processes from a Flatpak (`flatpak-spawn --host`,
`--talk-name=org.freedesktop.Flatpak`) give the program the run of the
host and undo the sandbox. They are not used.

### Decision

1. **"Cannot be verified" is a state of its own.** `gamelock.running_executables()`
   returns `Unverifiable(reason)` when the program runs in a sandbox
   (`/.flatpak-info` exists), not a list. An empty list keeps meaning
   "nothing running"; None keeps meaning "could not be listed", which
   ADR-0051 already lets pass.
2. **It refuses the install until the player confirms.** `gamelock.problems()`
   gives one problem for it - the reason, then "close the game, then
   confirm it is closed before installing" - unless `confirmed_closed`.
   `install_run.preflight()`, `install_run.start()` and
   `api.start_install()` carry `confirmed_closed` (default False), so a
   caller that does not ask is refused, never let through.
   `api.games_unseen()` says why, or None.
3. **The install page asks in words.** Its confirmation, already shown
   before every install, gets "Make sure the game is closed: <reason>.
   Going on confirms it is." when `games_unseen()` gives a reason; going
   on passes `confirmed_closed=True`. No second dialog.
4. **A game that is seen is never hidden by a confirmation.** Outside a
   sandbox `confirmed_closed` changes nothing: a game found running still
   refuses.
5. **During the run** the check at each batch says nothing it cannot see:
   no warning in a sandbox. The confirmation was asked before.
6. **The command line has no install command.** It writes scripts that
   run mod_installer directly (`--emit-installer`); those never went
   through this check, in a sandbox or not, so there is nothing to confirm
   there.

### The program's other reads of /proc in a sandbox

- **gamelock** (this ADR): /proc/<pid>/exe, cmdline and environ - only the
  sandbox's processes; handled above.
- **backup.py, `/proc/self/mountinfo`**: the backup skips what lies on
  another mount inside a game folder. In a sandbox the table is the
  sandbox's: a folder chosen through the document portal is one FUSE mount
  (/run/user/<uid>/doc/...), and a mount inside it on the host is not seen
  as one, so the backup would walk into it as plain folders. A game folder
  with a mount inside it is rare; with `flatpak override --filesystem=...`
  the folder is bind-mounted with what is mounted inside it, and the table
  lists those. Not changed here; written down for ADR-0064.
- **childenv**: does not read /proc. It restores the environment the
  bundle's bootloader changed (LD_LIBRARY_PATH) for the programs it starts;
  unchanged in a sandbox.

### Consequences

- In a Flatpak the player cannot install without saying the game is
  closed; a game left open is the player's word against WeiDU's error, as
  it was before ADR-0051.
- Outside a sandbox: one more parameter, nothing else.
- **Not covered:** other sandboxes that hide processes (Snap with strict
  confinement, bubblewrap started by hand, a container) are not detected;
  only Flatpak is targeted. `sandbox()` is the one place to add them, and
  must before any Snap package. Cheap signals, from the review of #134:
  `/proc/1/comm` is `bwrap`; `$SNAP` is set; `/.dockerenv` exists; more
  generally, every process /proc lets this program read is itself or one
  of its children. Not `/run/.containerenv`: toolbox and distrobox set it
  while sharing the host's processes, so the game is seen there.

## ADR-0064 — On Linux the wizard is also a Flatpak bundle, experimental, with no folder of the player's

**Status:** accepted (2026-11-17), experimental

### Context

The owner chose AppImage now and Flatpak later for Linux (ADR-0060). A
Flatpak is sandboxed: what it may reach is declared (finish-args), and
folders outside it are given one at a time through the file portal.

Two ways to build it were weighed:
- **From source on the KDE runtime with io.qt.PySide.BaseApp:** the project
  needs Python 3.14 (requires-python); the freedesktop runtimes 25.08 and
  26.08 carry an older one, so Python itself would be built as a module.
  Dropped for now.
- **The checked PyInstaller folder, unchanged, on org.freedesktop.Platform:**
  what the zip and the AppImage already carry and test, Python 3.14 and Qt
  included. The runtime gives the graphics driver, X11 and Wayland, fonts,
  and libarchive 3.8.9 (bsdtar, for RAR and 7z mods; freedesktop-sdk
  release/26.08, elements/platform.bst). Chosen.

Measured from the code, before writing it:
- the wizard never looks for game folders by itself: the player chooses
  each in a dialog, so the portal can give exactly those;
- PySide6's wheel carries Qt's xdgdesktopportal platform theme, so the
  file dialog goes through the portal in a sandbox;
- the running game cannot be seen from the sandbox: ADR-0063.

### Decision

1. **`packaging/flatpak.py`** builds the bundle from the checked Linux zip:
   - the zip's folder, unpacked as the player would (links kept), goes to
     `/app/lib/iemod-fetch-gui`, with `/app/bin/iemod-fetch-gui` linking to
     it, the desktop entry, the AppStream metainfo (this version's release
     added) and the icon;
   - runtime `org.freedesktop.Platform`, branch 26.08, SDK the same;
   - `flatpak-builder` builds it, `flatpak build-bundle` makes one file
     whose runtime comes from Flathub (`--runtime-repo`);
   - the bundle is built in the work folder, installed for the user,
     started once in its sandbox (`/.flatpak-info` there, bsdtar found,
     `--check` offscreen with no `--project`, then the project found in the
     app's own data), its permissions printed, and removed with its data;
     only then is it moved into the output folder, and the workflow uploads
     it only when that step succeeded - a bundle that failed its check, or
     was left half-written, is never released (review of #135).
2. **finish-args, all of them:** `--share=network` (mods, community data,
   the tools' downloads), `--socket=wayland` and `--socket=fallback-x11`
   with `--share=ipc` (the window), `--device=dri` (OpenGL for Qt). **No
   `--filesystem`:** no home, no game library. Game folders come through the
   FileChooser portal; the data cache lives in the sandbox's own
   `~/.var/app/<id>/cache`. No `--talk-name=org.freedesktop.Flatpak`, no
   `flatpak-spawn --host`: either would undo the sandbox (ADR-0063).
   - **The project folder** (its file, the plan, `mods/` with the downloads)
     is not chosen in a dialog: the wizard takes `--project`, by default the
     folder it was started from. In the sandbox that folder, and the home,
     are not kept, and gigabytes of downloads would vanish with it (review
     of #135). So in a Flatpak the default is
     `$XDG_DATA_HOME/project` = `~/.var/app/<id>/data/project`, which the
     sandbox keeps (`app.default_project`; without `$XDG_DATA_HOME`,
     `~/.var/app/$FLATPAK_ID/data/project`). It goes when the app is
     uninstalled with `--delete-data`. A project elsewhere takes the same
     `flatpak override --filesystem=<folder>` and `--project <folder>`.
3. **A game folder seen through the document portal is said in the first
   phase** (`gamedir.portal_note`): a path under `/run/user/<uid>/doc/` gets
   a note that WeiDU there is not tested, with
   `flatpak override --user --filesystem=<folder> <app id>` ready to copy -
   the folder from the portal's `user.document-portal.host-path` attribute
   when the portal gives it (newer xdg-desktop-portal), else a placeholder;
   the app ID from `$FLATPAK_ID`, which Flatpak sets. The first phase's text
   can be selected and copied.
4. **The app ID is provisional:** `io.github.gsamuele78.iemod_fetch`, one
   constant (`flatpak.APP_ID`) and the names of the three files carrying
   it. Flathub keeps an ID for good: the owner confirms it before any
   submission (docs/RELEASING.md).
5. **The release builds it in a job of its own** (`flatpak`, ubuntu-24.04,
   after the wizard's Linux zip), pull requests included. It installs
   flatpak and flatpak-builder and lets unprivileged user namespaces be
   made (Ubuntu 24.04's AppArmor restricts them; bubblewrap needs one). The
   module is not stripped (`strip: false`, `no-debuginfo: true`):
   flatpak-builder strips ELF files by default, 56 of PyInstaller's, and the
   folder would no longer be the zip's. The metainfo is validated
   (appstreamcli) and so is the desktop entry, both enforced.
   - **Experimental, so it never holds a release back** (review of #135):
     the job and its two steps are `continue-on-error`; the steps carry the
     timeouts (10 and 30 minutes), so a hang ends as a failure that is let
     through, with a 45-minute backstop on the job; `provenance` and
     `publish-github` still wait for it but run when it was cancelled,
     looking at the other jobs' results (`!cancelled()` and each
     `needs.<job>.result`). The release then goes out without the bundle,
     and the publish step warns when a commit that builds one has none.
6. **It is a release asset** like the others: in SHA256SUMS, attested
   (`dist/iemod-fetch-*`), named in the notes as experimental, with the
   flathub remote needed for the runtime.
7. **Flathub is the owner's.** Publishing there is a pull request to
   flathub/flathub; nothing here sends it. (Corrected 2026-12-23: see the
   amendment below on the manifest's source.)

### Consequences

- A player on a Flatpak-first system (Bazzite, Steam Deck, Fedora Silverblue)
  installs one file, sandboxed, with nothing of theirs open to it but the
  folders they choose.
- **Experimental, and said so** in the README, the metainfo, the release
  notes and the first phase, until a real test measures WeiDU and
  mod_installer writing thousands of files through the portal's FUSE mount
  (renames, modes, speed). Until then the `flatpak override` above is the
  documented way round.
- **It may not be slow but broken:** xdg-desktop-portal issue #1812 reports
  getcwd() failing with ENOENT inside a document-portal mount, and WeiDU and
  mod_installer run with the game folder as their working folder. If so, an
  install through the portal fails at once; the real-test guide's row looks
  for exactly that error.
- **Measured in this PR's CI** (run 43993140693): flatpak-builder built the
  bundle on runtime org.freedesktop.Platform//26.08 at commit
  df26daaf9d07610b4a72cc4585566194051275ac68396597b06474396f66427c,
  appstreamcli compose accepted the metainfo, the bundle installed, started
  with `--check` in its sandbox (`/.flatpak-info` there, bsdtar found), and
  its permissions were exactly the finish-args (`shared=network;ipc;`,
  `sockets=x11;wayland;fallback-x11;` - Flatpak lists fallback-x11's x11 -
  `devices=dri;`). The bundle was 54.3 MB there, with flatpak-builder
  stripping the folder's ELF files; unstripped, as merged (`strip: false`),
  it is 66.0 MB (66,036,088 bytes, run of 7756892).
- **The runtime is pinned by branch, not by commit.** flatpak-builder takes
  the branch's current commit; the build prints it ("runtime
  org.freedesktop.Platform//26.08 at commit ...") in the job's log - the
  first one above. A manifest property to pin it was not found to be
  supported, so it is not claimed.
- **In the sandbox, not measured in CI:** the portal itself (CI has no
  desktop session), a real window, the backup's mount detection through
  the portal (ADR-0063), a folder given with `--filesystem`.
- The bundle repeats the AppImage's folder: about the same size, the same
  libraries and licence files; the runtime's own licences are Flathub's.
  The metainfo's `project_license` names the main licences (MIT, Qt's
  LGPL-3.0-only, mod_installer's GPL-3.0-only); Python's and the system
  libraries' are in the folder's `licenses/` and NOTICE files.
- **Not done:** a Flathub manifest, Flatpak for arm64. (Corrected 2026-12-23:
  this said "from the release zip by URL"; see the amendment below.)

**Amendment (2026-12-22) - the portal, measured.** In the sandbox (flatpak
1.14.6, xdg-desktop-portal 1.18.4) the first page's *Browse* opens the desktop's
own dialog through the portal, and an install through the portal's mount works:
mock EET, 13 components, the real mod_installer and WeiDU. `getcwd()` answers
there (`/run/flatpak/doc/...`): xdg-desktop-portal #1812 is met outside the
sandbox, on `/run/user/<uid>/doc`, not in it. What did stop or endanger an
install was the backup (ADR-0042, amendment). Real games, thousands of files
and the time they take stay the real test's to measure.

**Amendment (2026-12-23) - the app ID is `io.github.gsamuele78.iemod-fetch`.** The
owner's decision; point 4 above, "provisional", is over.

*Context.* 4.2.0's bundle was `io.github.gsamuele78.iemod_fetch`. Flathub builds the
repository's address from an `io.github` ID "by taking the last component of the ID
as-is" (its requirements): that one named github.com/gsamuele78/iemod_fetch, which
does not exist, and its linter said so (`appid-url-not-reachable`). A dash "is only
allowed in the last component", where it is here. An ID already published is not
renamed: the application is submitted anew. D-Bus advises against hyphens in names;
the wizard takes no name of its own on the bus.

*Decision.* The constant, the three files' names and what they hold. The old ID is
not listed as `provides` or `replaces` in the metainfo: those are for software
centres that had it from a repository, and it was never in one.

*Consequences.*
- For Flatpak it is another application. Whoever installed 4.2.0's keeps it beside
  the new one, with project, mods and backups in the old one's
  `~/.var/app/` folder. Moving them is by hand: the CHANGELOG and the README have
  the commands, tried from the published 4.2.0 after a full mock install: the new one
  opens the project, and the backups are under the names it looks for. The wizard
  cannot do it: its sandbox does not show it the other's
  folder.
- What was granted to the old ID, by the file dialog or by `flatpak override`, is
  not the new one's: the game folders are chosen again.
- The files a release attaches keep their names.
- `packages.yml` on a tag may meet either ID: the bench runs the app by the ID its
  bundle has.

**Amendment (2026-12-23) - Flathub builds from source.** This ADR took a
Flathub manifest to be possible with the release zip as its source. Flathub's
requirements (<https://docs.flathub.org/docs/for-app-authors/requirements>,
read 2026-12-22) ask an open-source application to be built from source, with
no network during the build (exceptions are granted case by case), and take no
manifest written or assisted by AI. The manifest here is therefore not the one Flathub would take:
that one is written by hand by the owner, building Python 3.14, PySide6 and
mod_installer. The owner's decision: **not Flathub for now**; the bundle stays
a release asset.

---

## ADR-0065 — A release with nothing to install, whose tag lacks the mod, falls back to the default branch

**Status:** accepted
**Date:** 2026-12-22

### Context

A release with no archive asset is taken as a source snapshot of its tag
(a repository with no release at all already gets its default branch, warned).
Two mods of the supplied log then had no tp2 (GUI-AUDIT item 60). Measured
on 2026-12-22 with a temporary step in the download-sources workflow and
`git ls-tree`:

- Spellhold-Studios/Improved-Asylum: release v1.0.1 has one asset, an NSIS
  installer (`ImpAsylumV101.exe`, 5,388,373 bytes, 213 files with
  `impasylum/setup-impasylum.tp2`). `.exe` is ignored unless `--allow-exe`.
  Tags v1.0.0 and v1.0.1 point at the "Initial commit", which holds a README;
  the mod is on the default branch.
- Otherwisely/BG2-Romance-Expanded: releases v1.0.0 to v1.0.7 have no asset.
  Only tag v1.0.1 holds the mod; the author deleted its folder from the
  default branch on 2024-02-13. In v1.0.1 component #2 is "Unlock Other
  Romances", in the supplied log #2 is "Phaere Expanded": that tag is not the
  copy the log was made with.

### Decision

When a release has nothing to install, its tag's snapshot holds no tp2 of the
mod and the entry pins nothing (`sha256`, `release_tag`, `asset`), try the
same repository's default branch once, with the same tp2 check, and warn that
it is what is committed today. No other repository, no older tag, no search
(ADR-0006).

### Consequences

- Improved-Asylum installs without `--allow-exe`.
- Romance_Expanded still fails; the message names the release, the tag and the
  branch. The player supplies the file (ADR-0052). Not pinned to v1.0.1.
- The branch is unreleased content, as for a repository with no releases.
  A dry run plans the tag's snapshot: the fallback is only known after the
  download.
- The branch is fetched by its commit's sha, and pinned as `url` = that
  commit's zipball plus its sha256, beside `github` (trusted owners and the
  mod's link keep it; a page that is not the repository's is noted). If
  GitHub does not give the commit (quota, 403), the moving branch is used and
  **not pinned**: its sha256 would refuse it at the next push. A release
  tag's snapshot is pinned as before (`github`, `release_tag`, sha256), the
  tag read from its URL rather than the tp2's VERSION. GitHub does not promise
  that a zipball's bytes never change; if they do, the sha256 refuses it.
- Alternative not taken: unpacking the NSIS installer by default. It would
  need 7-Zip for every such mod and weakens the `.exe` default.

---

## ADR-0066 — The packages are tested by using them: a real display, a hand from outside, the real WeiDU

**Status:** accepted (2026-12-22)

### Context

4.2.0 adds an AppImage (ADR-0060), a Windows installer (ADR-0061) and a
Flatpak (ADR-0064). Their release checks start the program offscreen with
`--check` and close it. None opened a window, pressed a button, downloaded a
file or installed a mod from a package; that was left to a person with a
desktop (docs/GUIDA-TEST-REALE.md).

Ways weighed:
- **More `--check`.** Cheap, and blind to what follows: every fault below
  got past it.
- **A hidden "install without a window" switch in the wizard.** Tests a path
  no player takes, and ships test code in the product.
- **Driving the packaged program from outside, by the names it gives a screen
  reader.** AT-SPI on Linux and UI Automation on Windows are what the
  desktop's own test tools use (dogtail, pywinauto). Nothing is injected, the
  same steps serve every package, and a control without a name fails. Chosen.

### Decision

1. **`tests/packages/`** holds the bench:
   - `world.py` makes a player's machine: two synthetic games, the mock EET
     mods of `tests/data/eetmock` on a local mirror, one mod that asks a
     question, a project. It also gives the verdict, from the games' own
     WeiDU.log against the plan and the choice, `EET.flag`, and the answer
     typed in the wizard as WeiDU received it.
   - `drive.py` goes through the wizard's five pages: mods downloaded, WeiDU
     downloaded from its pinned release, both games backed up, the question
     answered, the plan installed, the window closed.
   - `appimage.sh`, `flatpak.sh` and `windows.py` start each package.
2. **The AppImage runs in a container that has only what an AppImage leaves to
   the system** (`player_system.sh`), its window on this machine's Xvfb or
   weston. The hand that drives it stays outside, so its own packages never
   lend the AppImage a library. Six systems: Debian trixie, Ubuntu 24.04 and
   latest, Fedora, Arch, openSUSE Tumbleweed; X11 mounted with FUSE, X11
   extracted without it, Wayland with no XWayland.
3. **The AppImage's libraries are held to the excludelist**
   (`packaging/appimage_libs.py`, ADR-0060). appimagelint was weighed: its only
   build is a moving "continuous" one, which cannot be pinned by digest.
4. **The Windows installer** is looked at, not only run: the files against the
   zip's, byte for byte; the registry entry; the shortcuts; what is left after
   an uninstall. It is also installed by a user who is no administrator, and by
   winget from manifests on the runner's disk. Nothing is sent to winget.
5. **The Flatpak's game folders are given each way a player can give them**:
   `flatpak override` of the folder holding both games and of each game alone,
   each game through the document portal, the folder holding both through it.
   The backups must still be on this machine once it is closed.
   flatpak-builder-lint is said, not enforced.
6. **A fault of the product is not hidden by the bench.** Where one stops
   everything behind it, the workaround is an environment variable named in
   the workflow with the reason, removed when the fault is fixed.
7. **A workflow of its own** (`packages.yml`), and by hand on a release's tag.
   It needs Docker Hub, five distributions' mirrors and Flathub: one of them
   down must not hold a release back, so it is not in `release.yml`.
8. **One check to require: `Packages gate`** (`tools/packages_gate.py`). It
   wants three jobs to have ended well: the libraries check, the AppImage on
   Debian trixie, the Windows installer. They found the worst faults, and need
   the least of what is not ours. The other distributions and the Flatpak are
   informational, and so is winget's step in the Windows job: it depends on
   SmartScreen, the Store's source and the runner's winget.
   - The workflow starts on every pull request and its first job decides
     whether the packages are touched. With a `paths:` filter it would not
     start, and a required check that never starts is waited for, for ever.
   - What counts as touched: what the packages are made with (`packaging/`, the
     dependencies, `release.yml`'s apt list), what the bench reads (the
     wizard's pages, the mock mods) and the two modules that failed in them.
     **Not the rest of `iemod_fetch`**, for its cost: nearly every pull request,
     some 25 minutes of runners each. A fault there that only a package shows
     is met by the next pull request that touches one, or by the run on a tag.
     A file moved counts where it was too.
   - Not the three jobs by name: a matrix that is skipped is listed under its
     name as written, `AppImage on ${{ matrix.image }}`, so "AppImage on
     debian:trixie" would be waited for too.
   - Requiring it is a setting of the repository, the owner's to make. Whether a
     release should wait for it is to be weighed again after some weeks: two
     complete runs, both green, say little of how often it fails for others.

### What it found

Seven faults no earlier check could see, each now fixed in a change of its own:

| Fault | Where | Fixed in |
|---|---|---|
| every https download fails: the bundle's OpenSSL looks for certificates where only Debian and Ubuntu have them | AppImage on Fedora and Arch, Flatpak; the 4.1.0 zip too | ADR-0040 |
| the window does not open: libxcb-shape, libwayland-cursor missing | AppImage on Debian trixie (X11), on Wayland alone | ADR-0060 |
| libgbm, half of the graphics driver, travels in the bundle | Linux bundles (found by the library check, no failure seen) | ADR-0060 |
| EET refused: its folders are not lower-case | the wizard on Linux | ADR-0022 |
| the install stops after its first component | the wizard on Windows | ADR-0053 |
| the backup is made in the sandbox's memory and lost | Flatpak, game folder given alone | ADR-0042 |
| no backup can be made, so nothing installs | Flatpak, folder chosen in the dialog | ADR-0042 |

One is not the program's: **SmartScreen stops the unsigned installer** when it
comes from the Internet, and `winget install --silent` from a local manifest
then waits for a click without saying so (ZoneId 3 on the file,
`CHXSmartScreen.exe` running). The bench leaves SmartScreen on and makes its own
address a trusted site. The installer is unsigned by ADR-0061; how winget
behaves with a package of its own catalogue is not measured.

### Consequences

- What a person must still do is shorter and named (docs/GUIDA-TEST-REALE.md,
  section 9): real games, a real desktop's double click and file dialog,
  SmartScreen, speed.
- **The games are synthetic.** WeiDU checks their marker files and runs the
  mods' own conditions; no real mod's body, no merge of real game data.
  ROADMAP F5 stays open.
- A container is not a distribution's desktop: same libraries, but the
  runner's kernel, and no GNOME or KDE. SELinux, Fedora's default, is not
  exercised.
- The driver reads the window's words: a button renamed breaks it, named.

**Amendment (2026-12-23) - what `main` requires (the owner's decision).** The
one required check is `Packages gate`. A Code Owners review is **not**
required: there is a single maintainer, and GitHub does not let the author
approve their own pull request. On 2026-12-23 `main` has no branch protection
and no ruleset; setting it is the owner's.

**Amendment (2026-12-23) - the published files are tested without being asked.**
The owner's request, after the run started by hand on 4.2.0's tag
([51354766906](https://github.com/gsamuele78/iemod-fetch/actions/runs/51354766906):
every job green, 8 minutes, the five files checked against SHA256SUMS).

*Decision.*
- **After each release** `release.yml` starts `packages.yml` on the tag, with
  `gh workflow run`, as it does for the macOS bundle and the distributions
  (ADR-0040, ADR-0056): GitHub starts no workflow for an event its own token
  made, `workflow_dispatch` excepted. Calling it as a reusable workflow was
  weighed: its jobs would be the release's own, and a job that calls one cannot
  `continue-on-error`, so an informational distribution that is down would turn
  red a release that is already out, and the next release would wait for it.
- **Every week** it tests the newest release, for a distribution that changed
  under it. A schedule is late here, and a frequent one starts far less than asked
  (ADR-0067), but the two weekly ones of this repository started every week,
  9 of 9 and 11 of 11, some hours late: once a week is enough.
- **A release is tested with its own bench**, the one at its tag: the driver
  reads the window's words, and a button renamed on `main` since would look like
  a package that broke. 4.2.0 is from before the bench: `main`'s tests it.
- The weekly run has a concurrency group of its own, so it and a release's do
  not stop each other.
- **A failure opens an issue** (`tools/packages_issue.py`; the owner's choice), one
  for each release, then comments on it, and closes none: nobody is looking at a run that starts by
  itself. Informational jobs count too. The job is apart, the only one with
  `issues: write`, and only for these two starts. It needs the repository's Issues
  on (Settings, General, Features), off in a fork until someone turns them on: here
  the owner did on 2026-12-23. With them off the job is red and says so.

*Consequences.*
- A red run takes nothing back: the release stays, and what to do is decided
  from the issue.
- A mirror, Docker Hub or Flathub down opens an issue as well; its text says to
  read the cause first.
- The workflow is `main`'s and the bench is the tag's. A bench changed on `main`
  with the lines that call it can make an older release red for nothing, until the
  next one; and a mistake in a bench is mended for the releases after it, not for
  one already out.
- Started by a release, by the schedule, and the issue: none of the three can be
  tried from a pull request. Their parts are tested
  (`tests/test_packages_release.py`, `tests/test_packages_issue.py`); the first
  run of each from `main` is the proof.
- Started by hand with no tag it still builds from the branch.

---

## ADR-0067 — The macOS tests on main: no commit cancels another, and the newest has what got no runner run again

**Status:** accepted (2026-12-23)

### Context

`macos.yml` is informational since 2026-10-23: a runner that never starts must
not hold a pull request or a release. Of the last 14 pushes to main, on 22 and 23
December, none had both jobs run and 3 had one. Measured with GitHub's API on the last 400 runs, 800 jobs,
2026-10-23 to 2026-12-23, each cancelled job by its annotation:

| 800 jobs | |
|---|---|
| ran | 531: 514 green, 17 red |
| cancelled while running | 35 |
| cancelled with no runner: by our own `concurrency` | 152, 24 of them on main |
| cancelled with no runner: "not acquired by Runner of type hosted" | 82, 12 of them on main |

- A job that gets a runner gets it at once: half within 0.1 minutes, nine in ten
  within 0.6. The others are given up by GitHub after 15 to 30 minutes, with a
  notice of limited arm64 capacity, and never tried again.
- No hour is better: on 22 and 23 December jobs that ran and jobs that did not
  alternate within the same hour.
- Of main's 85 pushes 65 had both jobs run, 4 one of them, 16 none. The next
  merge cancelled the run of the one before.
- **A run's own conclusion does not say whether it ran**: 31 of the 400 are
  "failure" with no runner for either job, and 30 had one job of the two.

### Decision

1. **On main a commit is its own concurrency group**, and is not cancelled by
   the next. On a pull request a new push still takes the old one's place: 128 of
   the 152 are that, and are right.
2. **On a schedule** (below) a short Linux job asks
   which of the two jobs no runner has taken to its end on main's newest commit
   (`tools/macos_ran.py`), and only those run. Decided job by job, from the
   jobs: see the table's last point. A red result is an answer, not run again;
   so is a job stopped by its own time limit, which GitHub calls "cancelled" too,
   and a step before the tests that failed, pip without the network say: from
   outside it looks the same, and the job's page tells.
   If GitHub does not say, the run fails: it is not taken for "nothing left".
   **Every two hours is asked for, not had.** GitHub starts scheduled runs late and
   drops some. In this repository, read on 2026-12-23:
   - `release-macos.yml` asks for 4 a day: over 50 days it had 1.96 on average, 2 on
     30 of them, never 4; 11.8 hours between one and the next (median), 28.7 at
     most.
   - `nightly.yml` starts 7.5 hours after its time (median).

   This one first asked for 4 a day, and its first, at 07:23 UTC on 2026-12-23, had
   not started by 08:11. 
   **Measured from 24 to 29 December 2026** (it was to be, after a week):
   - `macos.yml`, 12 a day asked: 20 runs, **3.3 a day** (3 or 4 each day), 7.2 hours
     between one and the next (median), 12.2 at most. In the same days
     `release-macos.yml`, 4 asked, had 15: 2.5 a day. Three times the asking gave a
     third more.
   - How late one is cannot be told: GitHub does not say which time a run is for.
   - Of the 20, 9 had nothing left to do; 4 brought at least one job to its end; 7
     found no arm64 runner.
   - Of main's 8 commits, 4 were left without at least one of the jobs asked for: 3
     with no macOS test at all, from before Intel, and 1 without arm64's two. The
     next commit took the place of each within 75 minutes, and the schedule looks at
     the newest alone. Intel's job, asked for on the last 4, answered on all 4.

   **It stays at 12**: the test set for going back to 4 was "still about 2". The
   bottleneck is the arm64 runners, not the times asked for: one commit waited 44
   hours for its last arm64 job, through 7 runs. These are six days of holidays, too
   few to say it of other weeks. A run with nothing left to do
   costs one Linux job of some seconds.
3. **Reading the runs needs `actions: read`**, given to that job alone. No re-run
   through the API: it needs `actions: write`.
4. **Still informational.** Nothing waits for it. `release-macos.yml`, which has
   its own six-hourly check, is not touched.

### Weighed

- **A second source, `macos-15-intel`.** Not now (see the amendment). What is shipped is arm64, and
  whether Intel runners are easier to get is not measured. To weigh again if
  main's newest commit is still often untested a day later: count it with the
  same query, after a month.
- **A Mac of the owner's as a self-hosted runner.** Possible, and the one answer
  that does not depend on GitHub's capacity. Not for a public repository's pull
  requests as they are: anybody's code would run on it. On main and the
  schedule only, if ever.
- **macOS in QEMU on Linux runners.** Rejected: its licence allows it on Apple's
  own computers only, and arm64 macOS is not usefully emulated on Linux runners.
- **Waiting longer for a runner.** Not ours to set: GitHub gives up by itself.

### Consequences

- Only main's newest commit is made up for. One in between that got no runner
  stays untested: a fault is then found a few commits late.
- Some chances a day are no promise: on 23 December most jobs that asked for a
  runner got none. When all fail the workflow is red with no job run; the job's own
  page says which it was.
- Merges close together each hold up to two macOS jobs, where the last alone did.
- The schedule stops by itself after 60 days without activity in the repository
  (GitHub's rule), and starts late when GitHub is busy.

**Amendment (2026-12-24) - the tests run on Intel; arm64 is asked for on main.**
The owner's choice, from a measurement.

*Context.* On main's pushes from 22 December 4 jobs of 66 had a runner; the
schedule's first four runs chose rightly what was left, and 1 job of 8 had one. It
is `macos-latest` that is short: macOS 26 on arm64. A pull request made for it (#166,
closed) asked for GitHub's four standard labels eleven times, from 2026-12-23 16:19 to
2026-12-24 15:26 UTC, with both jobs' steps:

| Label | Had a runner | Wait | The suite; the wizard's tests |
|---|---|---|---|
| `macos-26-intel` | 8 of 11 | 36 s at most in six, 20 and 23 minutes in two | 6 of 8 green; 8 of 8 |
| `macos-latest` (arm64) | 2 of 11 | 10 and 32 minutes | 2 of 2; 2 of 2 |
| `macos-15` (arm64) | 1 of 11 | 6 minutes | 1 of 1; 1 of 1 |
| `macos-15-intel` | 0 of 11 | | |

Both reds were one test that cancelled after a fixed half second, mended before this
(#173). The first two rounds ran at once, over the plan's five macOS jobs at a time.
**One day, just before Christmas**: GitHub's capacity may be another in January.
`macos-13` and `macos-14` no longer exist.

*Decision.*
- The suite and the wizard's tests run on `macos-26-intel`, one after the other in one
  job: pull requests, main, the schedule. Still informational.
- On main and the schedule they are asked for on `macos-latest` too, as two jobs, for
  when there is a runner. Not on pull requests, whose jobs would mostly wait for nothing.
- `tools/macos_ran.py` counts each job by itself: Intel's answer does not stand for
  arm64's, and the schedule asks only for what is left.
- `release-macos.yml` stays on `macos-latest`: what is shipped is arm64, and it is
  built and started there.

*Not chosen.* Larger runners: for organizations on the Team or Enterprise Cloud plan
only, and paid for public repositories too. A self-hosted Mac: GitHub recommends them
for private repositories only, since a fork's pull request can run its code there, and
"on main only" in our workflow does not hold, because the fork may change it.

*Consequences.*
- It costs nothing: standard runners are free for public repositories. Five macOS jobs
  run at a time, and a commit of main now asks for three.
- **When arm64 has no runner, what players have is not tested**: the suite and the
  wizard's tests on Apple silicon, the libraries compiled for it, its timing. It was
  hardly ever tested before either. Its bundle is still built and started at each
  release.
- Intel is slower: 365 to 533 seconds for both, against 218 to 237.
- **A bridge, with an end.** GitHub said it drops Intel on macOS when it retires the
  macOS 15 image, "in Fall 2027"
  (<https://github.blog/changelog/2025-09-19-github-actions-macos-13-runner-image-is-closing-down/>).
  That image is deprecated from 2 August 2027 and gone on 29 November 2027
  (<https://github.com/actions/runner-images/issues/15456>). That `macos-26-intel` ends
  with it is **inferred from the two, not announced**: neither names it. **To be looked
  at again by the middle of 2027.**
- **An Intel runner may stop for good.** Three of the first fourteen jobs that had one
  did, on 2026-12-24 between 18:38 and 20:28 UTC: the wizard's tests, the suite, and a
  `pip install` before any test. None closed its step when GitHub ended the job at its
  timeout, nor left a log; none of the 321 jobs on arm64 ever did that.
  **Hypothesis, not proven: two at once.** In this change's first three rounds, two
  Intel jobs ran side by side and one of each two stopped; #166's eight ran alone, and
  none did. The hours differ too. So Intel has one job, the suite and then the wizard's
  tests. Jobs of two pull requests, or of one and main, may still run side by side.
  *Since then (to 22:59 UTC of the same day):* five of the 36 jobs that had an Intel
  runner, #166's eight among them, stopped for good. One of them ran into GitHub's own
  check: "The hosted runner lost communication with the server". None of the nine that
  ran alone, five of the 27 that overlapped another: that may be chance. The single job
  stays for what it saves.
- A test held too long (two minutes in the wizard's tests, five in the suite) ends its
  run as a failure, with every thread's stack. A job that is stopped all the same is the
  runner's, and `tools/macos_ran.py` no longer takes it for an answer: the schedule asks
  again, until three runners have stopped on that job of that commit. One that got no
  runner costs nothing and is not counted.
- When the schedule's look at what is left fails, no macOS job is asked for: the next
  look, two hours later, asks again.
- **The wizard's limit of 100 ms on its event loop (GUI-AUDIT M3) is tried up to three
  times on macOS in CI**, and is red if all are over (the owner's choice, 2026-12-27).
  That runner goes over it with nothing to do too: 18 runs of 210 (docs/TESTING.md).
  The limit is the same everywhere and Linux and Windows, the gate, have one attempt.
  *Not chosen:* leaving it, about one red run in ten with no known cause; printing the
  figure without a limit; a higher limit there, which 389 ms with nothing to do would
  make meaningless; taking away what a sleeping process was held for, which explains 7
  gaps of 32. *The price:* a rare stall that only Macs have may pass; it is then a
  warning on the run's page, with every attempt's figure.

*To be checked a week after the merge:* at least 80% of main's commits have run on
Intel within 24 hours. Measured so: for each push to main, the first Intel job that had
a runner and an answer (success or failure), in any run of `macos.yml` for that commit
but a pull request's; its `completed_at` against the `created_at` of the push's own run.
The schedule takes only the newest commit, so one that another follows at once has its
own push's try alone. If it is less, this is weighed again.

---

## ADR-0068 — The Linux wizard drops Qt's GTK3 theme, once the portal dialog is tried on GNOME

**Status:** accepted (the owner's decision), awaiting the check A6 on a real GNOME
**Date:** 2026-12-23

### Context

`libqgtk3.so` brings 34 system libraries nothing else in the bundle uses, each
with a licence to ship and advisories to follow. Measured on the 4.1.0 bundle:
without it the folder is 19.5 MB smaller and the zip 7.4 MB. GNOME and XFCE
load it for their native file dialog; KDE does not. The bundle already carries
Qt's portal theme (`QT_QPA_PLATFORMTHEME=xdgdesktopportal`), which asks the
desktop's own dialog through xdg-desktop-portal; on a real GNOME it has not
been tried (docs/DECISIONI-APERTE.md, sections 2 and 7).

### Decision

Remove the GTK3 theme from the bundle, and on GNOME and XFCE choose the portal
theme when the player set none. Only after A6 - the wizard on a real GNOME
with the portal theme opens GNOME's dialog and takes the chosen folder - which
is the owner's to run. Until then the bundle is unchanged.

### Consequences

- With A6 passed: 34 fewer system libraries, and on GNOME or XFCE without a
  portal the player sees Qt's dialog.
- With A6 failed, this decision is taken again (keep GTK, or drop it and
  accept Qt's dialog).
- Undone by removing one exclusion from `gui_bundle.py`.

---

## ADR-0069 — F5 is a local script on the owner's machine; no GOG credential in CI

**Status:** accepted (the owner's decision); machine and cadence still to choose
**Date:** 2026-12-23

### Context

F5 asks for an install on the real BG:EE+SoD and BG2:EE 2.6.6.0. The
repository is public: GitHub advises against self-hosted runners on public
repositories, since a pull request can reach the machine. GOG accounts and
their contents are personal. Mods are third-party code that can run commands
during an install. A private repository with a runner, or GOG credentials as a
CI secret, were weighed too (docs/DECISIONI-APERTE.md, section 3).

### Decision

A script the owner runs on their own machine, in a throwaway VM or container,
on the published releases; the games read-only, each run on a copy; the
results attached by hand. No self-hosted runner on this repository and no GOG
credential in CI. Which machine, and how often, the owner still chooses.

### Consequences

- ROADMAP F5 is met by the script's attached results, not by a nightly job.
- It is no gate: a regression is seen after a release, not on the pull
  request.
- Its outputs (`results.json`, `WSETUP.DEBUG`, the two `WeiDU.log`) are the
  corpus item 47 lacks; no game file is attached.

---

## ADR-0070 — Code signing is put off

**Status:** accepted (the owner's decision)
**Date:** 2026-12-23

### Context

SignPath Foundation signs Windows executables of open-source projects free of
charge but asks for a verifiable reputation, which a young fork with one
maintainer may not show, and a manual approval of every release. Apple's
Developer ID costs 99 USD a year. A signature does not by itself remove
SmartScreen's warning at once (docs/DECISIONI-APERTE.md, section 4).

### Decision

Sign nothing yet, on either system. Reopen when all three hold: the installer
is published (it is, since 4.2.0), winget has accepted the package, and users
outside the project report the warnings.

### Consequences

- SmartScreen and Gatekeeper go on warning; the README says how to answer.
- The Windows executables carry a version resource (product name and version,
  #158), which signing would ask for anyway.
- No long-lived signing secret enters the release workflow.

---

## ADR-0071 — The next M8 items: the diagnostic bundle first, then the classifier

**Status:** accepted (the owner's decision)
**Date:** 2026-12-23

### Context

Item 53 holds four unrelated things. Item 47, the known-issue classifier,
needs real, labelled output to be measured, and the repository has none; a
wrong diagnosis is worse than none. A diagnostic bundle makes such output
arrive with the reports.

### Decision

The order is 53a (post-install report and diagnostic bundle, paths removed),
47, the rest of 53 (53b `AT_EXIT` scripts, 53c duration estimate, 53d
translation), then 52 (community patches, which change mod content and need
their own ADR). ROADMAP carries the table.

### Consequences

- 47 starts later, on data 53a, the real test and F5's script provide.
- A translated wizard (53d) waits; if the players turn out to read little
  English, the owner may move it up.

---

## ADR-0072 — What the releases carry of LGPL and GPL source

**Status:** accepted (the owner's decision: option B), carried out (#147 and #161)
**Date:** 2026-12-23

### Context

The bundles ship Qt and PySide6 (LGPL-3.0), system libraries, and in the
AppImage a runtime with libfuse (LGPL-2.1) linked in statically. Four ways
were weighed (docs/DECISIONI-APERTE.md, section 1): leave as is; drop what is
GPL and unused, link the exact sources and attach only the runtime's; also
attach Qt's and PySide6's; attach every source. This is not legal advice.

### Decision

Option B. Qt Virtual Keyboard stays out, with the build stopping on a Qt
module outside the LGPL, and NOTICE-Qt.txt links the exact Qt and PySide6
sources (both done, #147, ADR-0058). Releases attach the exact sources of the
AppImage runtime (type2-runtime and what it links statically) in the versions
the runtime was built from, and a periodic check says when a third party's
source link no longer answers.

### Consequences

- Still to do, in a pull request of its own: attach the runtime's sources
  (about 10 MB, as measured for that work), name mimalloc in
  NOTICE-AppImage-runtime.txt, and add the link check. Until then a release
  attaches only mod_installer's source.
- Qt's, PySide6's and the system libraries' sources stay on third parties'
  hosts: a link that dies leaves the obligation, and that source is then
  attached.
- Releases already published stay as they were.

**Amendment (2026-12-23) - the runtime's source is attached, the links are
asked every day.**

*Context.* Measured on the pinned runtime (20251108): its program says its
commit, libfuse 3.15.0, zlib 1.3.1, zstd 1.5.6 and that mimalloc is in it; its
build script names libfuse and squashfuse 0.5.2 with their digests. The rest is
Alpine 3.21's, from an image named without a digest: musl 1.2.5 and mimalloc
2.1.7 are what Alpine had then - its recipes for these four packages did not
change from 2025-10-02, or before, to 2026-04-09, and the runtime was committed and
released on 2025-11-08 - not what the program says.

*Decision.*
- `packaging/appimage_sources.py` makes `appimage-runtime-20251108-source.tar.gz`:
  the runtime at its commit with its build scripts and its patch to libfuse, the
  six archives by pinned digest, Alpine's recipes and patches, and a README that
  says what each is and how its version is known. The release attaches it, in
  SHA256SUMS and attested. NOTICE-AppImage-runtime.txt names the file, and
  mimalloc.
- The runtime is read first. If it is not the one these sources are for, the
  build stops: a new runtime needs its own list. It stops too if the build
  script and the recipes attached do not name the archives attached.
- `source-links.yml` asks every day for each address in the notices of the
  newest release's bundles, and in those its AppImage and Windows installer
  add, written by the code at its tag: what people have, not what the next build
  would write. Its own workflow and not a job of nightly.yml: a red run there would
  say "Nightly", and this one also runs on a pull request that changes it.

*Consequences.*
- About 10 MB more in each release.
- The Linux job of a release now needs those archives' hosts and GitHub. It tries three
  times, and Alpine's copy for four of them; if one cannot be had, the release
  stops, since the AppImage must not go out without its source.
- A dead link turns that workflow red and nothing else: no release waits for it.
  A host that is only down does the same: the run says 404 and 410 apart.
- Older releases' links are asked for by hand (`tag`).

---

## ADR-0073 — The diagnostic bundle: what goes in, what is removed, nothing sent

**Status:** accepted (the owner's decision; design approved before the code)
**Date:** 2026-12-23
**Carries out:** ADR-0071's first item (ROADMAP 53a)

### Context

Reporting a failure took a shell script from the real-test guide, which copies
files as they are: the player's home folder and user name are in them. The
output of mod_installer was shown in the wizard and kept nowhere, and no
duration was recorded. The command line runs no install (ADR-0022).

### Decision

- **Core, not GUI**: `redact.py` (pure: text in, text out, the identity given)
  and `diagnostics.py` (collects, writes the zip), through
  `api.write_diagnostics`. The wizard (*Save diagnostic report...*) and
  `iemod-fetch --diagnostics OUT.zip --project DIR` only call it.
- **A record of each run**, in `install-plan/`: `run.json` (start, end, each
  batch's time, exit code, versions, where this run's part of WSETUP.DEBUG
  begins) and `output.log`, written line by line so that a crash leaves it.
  Bounded: 16 MiB each, this run's output and the one before.
- **A list of what goes in**, never a list of what stays out: the selection,
  decisions, order, answers, planned logs, results, run record and output;
  each game's WeiDU.log and this run's part of WSETUP.DEBUG; `report.md` and
  `manifest.json`. No game or mod file, environment, settings file, download
  state, JSON report or cache.
- **Versions are cleaned too** (a kernel may carry the user's name); only a
  computer or user called like the system ("fedora") keeps it there.
- **Limits**: a WSETUP.DEBUG keeps its first 64 KiB and last 8 MiB, an output
  its last 8 MiB, other files 2 MiB; 40 MiB in all. Cuts are at line ends and
  said in the file and the manifest.
- **What is removed**: the project, mods, game, program and home folders become
  placeholders; anyone's `/home`, `Users` or `/run/media` folder `<USER>`; the
  user, full and computer names, as whole words and whatever their case; URL
  credentials and queries; GitHub tokens. In the forms logs write them: either
  slash, doubled, %-encoded, Wine's `Z:`, 8.3 names, UTF-16 and code pages.
  File names too.
  Added 2026-12-31, for the game's folder was told by what is beside it: each game's
  backups (`<BACKUPS_BGEE>`), the folders WeiDU and mod_installer are in (`run.json` keeps them, so
  that a report made another day knows them), and `XDG_CACHE_HOME`, `XDG_STATE_HOME` and
  `XDG_DATA_HOME` where they are set. A backup's own name still begins with the game folder's.
  **Any other absolute path is `<ELSEWHERE>`** (added the same day). The folders above are what somebody thought of, and
  each look found one more: 7-Zip's `-o/mnt/...`, the game's folder of before the project had another, the
  command line's files, a temporary folder. So what is left at the end is hidden whatever it is: `/a/b`,
  `D:\a`, `\\server\a`, after an option's letter or `=`, to the closing quote where there is one. Not `/usr`,
  `/etc`, `C:\Windows`, `C:\Program Files` and the like, nor a URL, nor what is relative, as the paths in a mod are;
  nor one word after a slash. In somebody else's home the rest goes too: `/home/<USER>/<ELSEWHERE>`. Its last name is told only when it is a file of a game, mod or program (`.tp2`,
  `.log`, `.exe`...): any other may name somebody. It hides too much at times - of "/mnt/x y/z", with no quotes, it
  cannot tell where the name ends - and that is the side to be wrong on. Without quotes a last folder of two
  words leaves its second. Measured on 66 logs and tp2 of the tests and the trials, 25,096 lines: in the logs only
  absolute paths changed. A line of 100,000 slashes took minutes, before this too; each of 15 such lines takes under 5 s.
  The games a run was in are in `run.json`: they are `<GAME>` when the project has others now.
- **Fail closed**: the result is looked through again by plain comparison, not
  by the patterns that removed. If anything is left, no zip is written, and the
  message names the file and the rule, never the value. Windows' own short names (`PROGRA~1`) are nobody's:
  with WeiDU in `C:\Program Files` any of them refused the whole zip.
- **Only when asked, and sent nowhere.**
- A computer or user called like a common word ("fedora", "deck") is removed
  from the logs all the same.

### Consequences

- A log may lose words that are also the player's name: the price of the above.
- Not removed, and said in the report: a person's name in a folder that is none
  of the known ones or in a mod's own text, and very short names (one or two
  Latin letters) outside paths.
- Names are recognised in Unicode and as written in these code pages: cp874,
  cp932, cp936, cp949, cp950, cp1250-1258, and the DOS ones (cp437, 737, 775,
  850, 852, 855, 857, 862, 866). A name written in another one, split in the
  middle of a byte pair, or mangled by a second conversion, can remain.
- A log is read as utf-8 where it is utf-8; only the stretches that are not are
  read in the computer's code page, else cp1252. A name is looked for as that
  reading would show it.
- In scripts written with spaces, a name is kept only where an ASCII letter or
  digit continues it; one in Chinese, Japanese, Korean or Thai letters is
  removed wherever it is. A longer word in another script that contains a name
  loses it too: a short Cyrillic or Greek one ("Лев", "Ян") breaks many words.
- A name under 3 bytes in utf-8 (one or two Latin letters) is removed from
  paths only.
- **Known to remain** (`tests/test_redact_matrix.py`): where a byte pair of the
  computer's page starts one byte early and swallows the name's end, seen for a
  Cyrillic name written in cp1251 and read as cp932, and an Arabic one written
  in cp1256 and read as cp936, both after a typographic quote. Also a first and
  last name joined by a literal `%00`.
- Escapes (`%XX`, `\uXXXX`) are read up to three deep; a fourth is not.
- The typographic quote before a name read as cp932 is of the same kind as the
  two cases above.
- Chinese, Japanese or Korean text in UTF-16-LE without its mark is not
  recognised as UTF-16.
- Long logs can take more than a minute (about 40 MiB in 30-35 s on a desktop).
- A file with more than one hard link is left out too.
- A Windows 8.3 name is recognised as six characters and `~n`; the hashed form
  Windows uses after several collisions is not.
- A file that is a link leading out of the project, the plan or the game folder
  is left out, and the manifest says so.
- A classic 40-hex GitHub token is removed only where it is called a token,
  authorization or password: by itself it looks like a commit id.
- An install run by the emitted scripts has no `run.json` or output: its
  components come from WeiDU.log alone. Recording there is a follow-up.
- The project folder now holds up to 32 MiB of output; it holds the player's
  paths and stays on their computer.

### Validation

`tests/test_diagnostics.py`: with an invented user, computer and home, what the
guide's script collects holds all three and the zip holds none.
`tests/test_redact.py`: each form and encoding. `tests/test_real_weidu.py`: the
same on a WSETUP.DEBUG written by the real WeiDU.

---

## ADR-0074 — Closing the wizard during an install: asked, cancelled, waited for

**Status:** accepted (the owner's decision)
**Date:** 2026-12-24

### Context

The wizard ran mod_installer in a thread and nothing tied closing the program
to it. Measured with a stand-in mod_installer and WeiDU: closing the window,
the program waited 60 s and Qt aborted it (SIGABRT), WeiDU still running;
SIGTERM ended the program at once and left WeiDU running. Either way WeiDU
went on writing into the game folder with nothing to answer or stop it.

### Decision

- **Closing the window during an install asks first.** *Keep installing* is the
  default, and Escape. The text says what cancelling does.
- **A yes is the *Cancel* button**: mod_installer's process group (Windows: its
  job) is terminated, and killed after 10 s. The window closes when the
  install's thread has ended; after 60 s it says so and goes on waiting.
- **A session's end** (`commitDataRequest`: a logout, but also a checkpoint, or
  a logout another program calls off) asks when the session allows it, and
  *Keep installing* calls it off; where it does not, the install is stopped.
- **What cannot be asked, stops**: `aboutToQuit`, SIGTERM, SIGINT, SIGHUP and
  SIGBREAK cancel the same way. A signal ends the program with 128 plus its
  number. On quitting everything is waited for 60 s at most, in all.
- **Never Qt's abort**: a thread still running after that ends the program with
  `os._exit(1)`, a line on standard error and in `output.log`.
- **Cancel pressed first**: closing does not ask again, and the record stays
  `cancelled`.
- The run's record says `cancelled at closing` (`run.json`, `output.log`).

**Alternatives**: hiding the window and letting the install finish alone - its
questions would have nowhere to be asked, and a player who closed it would not
know it is writing. Stopping after the component in progress - mod_installer
takes no such request; only its process can be stopped.

### Consequences

- A cancelled component may be half done in the game folder, as with *Cancel*:
  the backup is the way back (ADR-0045).
- A Windows logout, and SIGBREAK, are not measured on a real Windows. A system
  that kills the program outright (SIGKILL, power) cannot be helped on Linux;
  on Windows the job ends WeiDU with the program.
- A signal is seen within 200 ms (a timer lets Python run its handler).
- A GUI killed outright on Linux still leaves WeiDU running. Possible follow-up:
  `PR_SET_PDEATHSIG` on mod_installer (it would not reach WeiDU by itself).

### Validation

`tests/gui/test_close.py`: the question, both answers, a question of WeiDU's
waiting at the end, and on Linux the whole program closed and signalled, with a
stand-in WeiDU that ignores a polite stop: exit 0, the stand-in gone.

---

## ADR-0075 — EET v15: its data folder's two names, and where EET_end is

**Status:** accepted
**Date:** 2026-12-27

### Context

The first EET install on the owner's real games failed twice over.

1. **The core failed**: `weidu_external/data/eet/weidu: not found`. EET v15
   writes `weidu_external/data/EET/bgee_dir.txt`, then copies WeiDU to
   `weidu_external/data/%TP2_BASE_NAME%/weidu`. mod_installer hands WeiDU a
   lower-cased tp2, so that name is `eet`. WeiDU finds the folder whatever its
   case and copies into `EET`; the shell EET starts the copy with does not.
   Reproduced with the real WeiDU 251 and 252, which behave the same.
2. **EET_end could not be chosen** once EET was downloaded. krion64's record puts
   it at `eet/EET_end/EET_end.tp2`; RC12 and v13.0 to v15.0 ship it at
   `EET_end/EET_end.tp2`, beside EET. The staged `eet` replaced the record, and
   EET_end with it.

### Decision

- **A link, before anything runs**: in the EET game folder, `data/EET` and
  `data/eet`, one a link to the other. Only on a system other than Windows, only
  when the staged EET keeps its copy there, and only where the file system tells
  the names apart. If it cannot be made, the install stops there and says why.
  Two folders there - one made by hand after EET's message - are one again when
  either is empty; with files in both, the install stops. `install-eet.sh` does
  the same, whatever the EET version.
- **The path is corrected where it is read** (`naming.where_shipped`): krion64's
  records, WeiDU logs, Project Infinity labels, selections. One entry, exact.
- **EET's core brings EET_end**, as EET's readme requires. It may be unticked;
  the confirmation and the generated installer then warn. Not a refusal: a
  player may add mods and EET_end later.
- **EET's author tools** (`eet/other/`) are not offered as components.

**Alternatives**: staging EET in capitals - mod_installer lower-cases what it
hands WeiDU. A lower-case `data/eet` alone - EET_end names `data/EET`. Correcting
EET's files - they are the author's, and a pinned sha256 would no longer say so.

- **EET is told the BG:EE folder**: EET v15 reads `data/EET/bgee_dir.txt` before it
  looks for the game or asks. The install writes it, `install-eet.sh` too, and the
  questionnaire leaves the question out. The owner's install, in Italian, had asked
  for it in both places: `mod_installer` and this program knew the question in
  English only. With the file, EET does not run its `homepath.sh` either, whose
  Windows line ends a Linux shell refuses (`/bin/sh^M`). If EET refuses the
  folder it asks after all, and the question is shown. `install-eet.cmd` writes
  no file: `cmd` would write an accented path in another code page than WeiDU's.

### Consequences

- The archive holds EET and EET_end and is downloaded once for each (205 MB).
- The player's logs that name the old path count EET_end as a mod of its own.
- A game folder on a file system without links (exFAT, FAT) does not tell
  capitals, so none is needed there; a network share that does both stops.
- Not run on real game data here: the claim is the reproduced failure and its end.

### Validation

`tests/test_eet_layout.py`: the failure and the fix with the real WeiDU, both
names from every starting point, a link refused, each source of the old path.

---

## ADR-0076 — A link that fails gives way to the mod's next one; the system's own package first

**Status:** accepted
**Date:** 2026-12-27

### Context

A catalogue entry lists several links: 1,190 of lcc-docs' 2,273 mods have two or
more. The next one was tried when a link led to no file, or when the file was
another mod's (ADR-0039). A download that failed - 404, no answer, a page, a
broken archive - failed the mod at once.

Within a release, a file was known to be for a system only by a first word
(`lin-`), and a `.zip` beat every `.tar.gz`. Measured against BWS-NG's data,
which says each file's system: on Linux 14 of the 201 mods with a Linux package
got the Windows or Mac one. In AutoLoot only the bundled setup program differs;
`randomrolls` has its `rand.so` in the Linux package alone.

### Decision

- Any answer that gives no file to look into moves to the entry's next source,
  each tried once, in the same order: archive, repository, page, forum.
- The strict `.tp2` check holds for each. The report names every link left and
  its reason; when all fail, all are named.
- **The file of a release**: `.iemod`, then this system's package whatever its
  format, then one naming no system, then another system's, with a warning. The
  system is a word at either end of the name; one in the middle counts only when
  the release has packages for several (`Classic-gameplay-windows` is a name).
- **No mod is hidden or preferred for having a Linux package**: mods are data and
  WeiDU scripts, and the WeiDU that runs is this program's.
- **Not** for the download of a manifest entry pinned to a sha256, tag or asset
  (before, a pinned tag that held another mod did move on), a checksum that
  differs, a folder already there, or a cancel.

### Consequences

- With no network at all, a mod waits for each of its links before failing.
- A link that is down may give an older copy from the next one: the warning says
  which was used, and a newer GitHub release is offered as before.
- On that data: Linux 201 of 201, macOS 192 of 192. On Windows 54 of 208 releases
  have only an `.exe` for Windows, never run here: another system's zip is used.

### Validation

`tests/test_resolvers.py`: real releases' names, on Linux and Windows.

`tests/test_discovery_end_to_end.py`: four kinds of failure, every link failing,
and a pin that never moves.

### Amendment (2026-12-30): a package of sources gives way

An archive named as the mod's source code (`m-source.zip`, `m-src-v2.zip`, `Source
code.zip`) was taken before the mod's own `m.rar`, for its format. It is now taken only
when the release has no other package of the mod, with a warning - after another system's
too. What is clearly not the mod (a manual, a translation, extras, by the first or last
word of the name) comes after the sources. Sources passed over are always named in a
warning: the rule reads names, and may be wrong.

The word counts only at the end of the name, versions and systems aside, and not when it
is the mod's own name, folder or repository, compared without what parts the words
(`dark-source`, `The-Source` of `TheSource`). A name that has it elsewhere
(`Source-of-Magic`) is a name. The rule comes from names seen, not counted: how many real
releases it changes was not measured.

---

## ADR-0077 — What an install says when it fails

**Status:** accepted
**Date:** 2026-12-27

### Context

A player's EET install failed (4.3.0, mod_installer 16.0.0, WeiDU 252, Italian).

- The verdicts were read in English only. EET translates WeiDU's `Installing`
  and `NOT INSTALLED DUE TO ERRORS` in its own `.tra`, so the failed component
  read "not reached".
- A component WeiDU skipped (`SKIPPING: [..]`) read "not reached" too.
- mod_installer takes output for a question: any line with "enter", "choose"
  or a similar word, outside its `Installing` lines, then a few seconds of
  silence. It sends the last 10 lines and waits for a line, also when WeiDU has
  failed or fails next. Reproduced with the real 16.0.0 and a mock mod
  (`tests/data/italian_failure/`). The wizard showed those lines in an input box.

### Decision

- **Failure is read from what no mod translates:** `Stopping installation
  because of error.`, WeiDU.log before and after, `ERROR` lines and `SKIPPING`.
  WeiDU goes on with a run's other components and names each it gave up on
  (`Automatically Skipping [..]`): each gets its own lines, the last before the
  stop kept. Where it names none, the first component neither installed nor
  skipped is the one that failed.
- **Resume passes over what WeiDU skipped** (read from the game's
  `WSETUP.DEBUG`): its log never lists it, and the plan read as not the game's. The mod's own words for `@-1016/-1019/-1032/-1033` are read from
  its `.tra` as well.
- **`skipped` is a status of its own,** with WeiDU's reason; not a failure.
- **While WeiDU undoes a failure,** a text nothing answers is not a question:
  Enter is sent so that mod_installer can end, **once a batch**; after that the
  player is asked. EET's folder, recorded and recognised answers come first.
  Any line that is not the undoing or the summing up (the next component's)
  ends this. A window open when the failure comes closes.
- **A text nothing recorded or recognised waits 8 times longer** (4 s) before
  it is asked, so that a failure that follows is seen first.
- **The question window:** the question, its component and choices; the output
  folded. Recognised questions show their expected text.
- **The failure message:** component, up to three of WeiDU's lines (the shell's
  first), a cause from a short table when one matches, the next step, the path
  of `output.log`.

**Alternatives**: a longer word list for what is a question - mod_installer
decides that, and it waits whatever we think of the text. Never asking about
unrecognised text - real questions of mods nothing knows would hang.

### Consequences

- An unrecognised real question appears about 4 s later than before.
- A failure slower than that still opens the window; it closes by itself.
- After a failure, and until WeiDU prints a line that is neither the undoing nor
  the summing up, a real question that nothing recorded or recognised gets that
  one Enter.
- A stop's line counts only where WeiDU prints it, not where mod_installer
  repeats it inside a question's block. An error a mod catches (`ACTION_TRY`)
  prints it too.
- With the command this program runs (no `--batch-mode`), mod_installer starts
  WeiDU with one component at a time (measured, 16.0.0).
- A question followed by more output, with no failure, is still not put to
  anyone: the watchdog says the silence, as before.
- The cause table is short and matches English lines only.
- A `.tra` in an encoding other than UTF-8 or cp1252 does not give its words;
  the language-independent signals still find the failure.

### Amendment (2026-12-31): an exit status of 0 with a component missing

Found by driving 4.6.0's wizard as a player does. WeiDU cannot read a mod's tp2:
`FATAL ERROR`, and nothing of the component. mod_installer goes on and ends with 0. The
component read "not reached", and the page said "Installed without 1 component(s), which
WeiDU left out", naming only one that was skipped.

- `FATAL ERROR` in WeiDU's debug file is a failure of the component asked for.
- **What is not in the games is counted in one place** (`results.not_in`), for the page,
  `run.json` and the timeline (ADR-0086). With any of it the page never says "Installed":
  it names the first with WeiDU's error, then the others, and apart those skipped.
- **One piece of advice for each state.** After an install that stopped, cannot resume or is
  over, the backup named is the newest that holds no mod: judged by what is in it, not by
  its time (an install made in two goes may have one from between them), and only in a
  folder that run was for. Not "make a new backup". One that already holds mods says so.
  Why an install cannot resume is said once.
- **A mod is corrected in the game's copy.** Measured: mod_installer 16.0.0 does not copy a mod
  the game folder already has, so after a failure what is downloaded again is not read.
  The page names the copy that is, for when it is the mod that has to be corrected: the
  cause may be another. This program does not write it itself.
- **WeiDU ended from outside** (killed, a crash) while in a component: that one is where it
  stopped, on the page as in `run.json` and the timeline, and its result says so.
- The diagnostic report's own messages have a line of their own: they took the place of
  what the install came to.

### Validation

`tests/test_results.py` (the Italian debug file of a real run),
`tests/test_install_run.py` (the late question, before and after the failure
lines, and an open window), `tests/gui/test_install.py`.

---

## ADR-0078 — The way back, in the wizard: a backup restored, a project started over

**Status:** accepted (the owner's request)
**Date:** 2026-12-30

### Context

`backup.py` restores a game folder since ADR-0042 and the command line has
`--restore-backup`. The wizard only made backups: several of its messages said
"restore the backup" and none said how. A player who never opens a terminal had a
way in and no way back. Nor was there one for the project: to install something else
from the beginning, its files had to be known by name and removed by hand.

### Decision: *Restore a backup...*

- ***Restore a backup...*** is in the window's *Game* menu, on every page, and on the
  installation page beside the backups. The messages name it.
- **One window, three steps** (`iemod_fetch_gui/restore.py`): what there is, what it
  would do, the restore. It is its own window so that it needs no selection, order or
  download: only the project's game folders.
- **What is offered**: each game's own backups with date, size, whether it was checked,
  and how many components the backed-up WeiDU.log had. The newest **before any mod**
  is chosen already, not the newest: a backup made between two installs has mods in it.
  The log alone does not say so: a backup that also holds what WeiDU and mods leave (its
  debug files, `setup-*`, a `.tp2`) is shown NOT CLEAN and not chosen. One with neither,
  but unlike the oldest such backup, says how many files differ: a store's update or
  something else, the program cannot tell which.
- **Both of an EET install's games in one go**, one after the other; one can be left as
  it is, which the confirmation then says. Each game's outcome is its own: when the second
  stops, the first is restored and said so, and the second is untouched or half restored.
- **The plan first, always**: every copy checked against its sha256, how many files come
  back, how many are moved aside, which cannot come back. Then a confirmation whose
  default, and Escape, is Cancel.
- **Refused, and said before anything is written**: a damaged backup; no room (what is
  put back, and on another drive what is moved aside there, with the margin of a
  backup); a program running from the game folder or holding its `dialog.tlk`
  (ADR-0051); a mod_installer or WeiDU at work anywhere, which is also how one left
  behind by a killed program is seen. What runs is looked at again right before each
  game's first change: checking a backup takes minutes. In a sandbox the player confirms the game is
  closed (ADR-0063).
- **Nothing is deleted**: ADR-0042's rule. Its journal now begins before a copy too.
- **Cut short** by Cancel, a failure or the program's end, it says the game is half
  restored. The backup is then marked, offered first, and finishes it; the installation
  page installs nothing into such a game. A finished restore of another backup ends it
  too, and removes the mark, from the command line as well.
- **The mark** is ADR-0042's journal, written before the first change of any kind, so a
  restore that stopped before it left the game as it was and is not called half done.
  While it is there `api.start_install` and `api.backup_game` refuse the game, whatever a
  window shows. It cannot lock the game for good: with every file back already, *Finish*
  removes it and changes no file, and *Forget the interrupted restore...* removes it on
  the player's word. When its backup is damaged or unreadable that says to repair the game
  first. **While its backup is whole, or was not checked, it is allowed too** (decided in
  the second review of #187), with a stronger question: the game may be incomplete. The
  mark belongs to the folder's path, so a game deleted and installed again there would
  otherwise be refused for good. A mark in a backup of another folder - the game and its
  backups were moved, then restored from the command line - is told as that.
- A first move that fails has changed nothing, so it leaves no mark.
- **Closing its window while it writes** asks, *Keep restoring* the default, then stops
  and waits; a session's end and signals do as for an install (ADR-0074).
- Afterwards the installation page starts from the beginning, and counts the backup that
  was restored, though a newer one with mods is there.

### Decision: *Start over...*

- Beside it, in the menu and on the installation page (`iemod_fetch/startover.py`). It
  touches the project, never a game folder.
- **Goes**: `selection.json`, `install-order.txt`, `decisions.json`,
  `install-answers.json` and `install-plan/` - all the wizard writes in a project but
  its ini. **Moved**, not deleted (ADR-0007), into `before-start-over-<time>/` in the
  project: moving them back undoes it. The ini's `sorting_order` and `decisions` go when
  they name one of these files, or the next download would fail on it; they come back
  when the move fails.
- **Stays**: the ini, so the game folders, the languages and any other setting; where
  the programs are; the backups; presets and any file it does not know.
- **The downloaded mods stay** unless a box, off, is ticked: they are gigabytes to
  download again. Ticked, their folder is renamed into the same place, or beside itself
  when it is outside the project - never copied, and never when it holds the project, a
  game, the home folder, the backups or the programs, is inside a game, or is a link.
  Outside the project it is also refused when it holds anything that is no mod (a
  `Downloads` folder); inside, that is only named, since an install's programs may have
  left it there. The room comes back when the player deletes it.
- **Refused** too when something that stays (the mods, a game, a backup, a program) is
  inside `install-plan/`: it would go unasked.
- **All or nothing**: a move that fails puts back those before it.
- Its window is the question: it lists by name what stays and what goes, from the project
  as it is, and Cancel is the default.
- **A game with mods in it is said**, with how many components, and *Restore a backup...*
  is in the same window. The two stay separate acts: one is on the project, the other on
  gigabytes of game.
- The wizard then makes its pages anew, at the first one, which keeps what was typed on
  it, saved or not. Looking at a large mods folder can be cancelled; only the move, a
  few renames, cannot.

**Alternatives**: deleting (what was asked for in words; the way back costs a few
kilobytes); a new project folder for each installation (it exists already, `--project`,
and downloads everything again); a sixth page (a restore is not a phase, and could not be reached before
the others); restoring by itself after a failure (the player may want to resume).

### Consequences

- A file is read twice by the plan and twice by the restore: ADR-0042 checks at the
  moment it writes. On a large converted `override/` that is minutes, with a bar.
- `displaced-*` folders grow in the backup folder, and `before-start-over-*` ones in the
  project: both are the player's to prune.
- `--restore-backup` on the command line is as it was: one folder at a time, and it does
  not look at what is running. One cut short from a backup kept elsewhere (`--backup-to`)
  leaves its mark there, where the wizard does not look.
- A link of the game (EET's `data/eet`) is listed by a backup, never copied: one that is
  gone or no longer a link is named among what cannot come back.

### Validation

`tests/test_restoring.py`, `tests/test_startover.py`, `tests/gui/test_restore.py` and
`tests/gui/test_startover.py`, over the real code on small
synthetic games. Not tried on a real game, nor by hand on a Windows or macOS desktop.

---

## ADR-0079 — A newer release offered for a copy from GitHub too

**Status:** accepted
**Date:** 2026-12-30

### Context

ADR-0039's amendment offers a newer GitHub release for a copy that came from
elsewhere - a forum, an author's site - and never for a copy from GitHub. That
rule came from a measurement: EET came as GitHub's source snapshot of v14.1,
whose tp2 still says v14.0, and was offered its own release. It also meant
that a copy from GitHub was never offered anything. Measured: EndlessBG1 v1.0
from GitHub, krion64's scan at v2.0 - the next run said "skipped" with
`newer` empty, and `--take-newer EndlessBG1` could not take it (it takes only
what was offered). In the wizard, `mod_choices` is given no WeiDU.log, so
`update_available` was always None and the mods page's *Updates available*
filter always empty. Where two versions could not be ranked the run said
nothing at all.

### Decision

- One rule decides an offer, for the run and the wizard alike:
  `freshness.release_offer`, pure, in the core.
- A copy from a GitHub release (asset or source snapshot) is compared by the
  tag it came as, kept in the fetch state - not by its tp2's VERSION, which may
  lag the tag (the EET case: v14.1 against v14.1, nothing offered). Only with a
  release of the repository it came from, read from its URL (the API's
  `/repos/O/R/...` included): a fork's release is not its newer version. A
  branch's snapshot or head is no release and is compared with none. A
  catalogue's own link to a release's asset (`github.com/O/R/releases/download/
  TAG/...`, fetched as "direct") is compared by the tag in its URL.
- A copy from elsewhere is compared by its tp2's VERSION, as before.
- A source pinned to a file - `sha256`, `release_tag`, `asset` - is that
  file: never offered, and `--take-newer` does not take it.
- Two versions that cannot be ranked are said in one line ("... cannot be
  compared, so no newer release is offered"), never offered.
- Nothing is replaced unasked: `--take-newer`, or in the wizard the boxes
  under *Newer release* (each, or *Tick every newer release*) and a
  confirmation that lists each mod, old version and new. The offer and the
  confirmation say that replacing the copy in the mods folder does not change
  a game that already has the mod's folder: mod_installer copies no mod over
  its folder in the game (reproduced in the review of #192: v1 in the game,
  v2 in Mods, v1 ran). To use the new version there: restore the game's clean
  backup and install again, or uninstall the mod and remove its folder from
  the game. `--overwrite` is not passed: it deletes WeiDU's backups in that
  folder too. Before an install, the known issues name each mod the game
  already has at another VERSION than the mods folder.
- The wizard judges each copy this tool fetched into the project and that is
  still there as recorded (ADR-0044's check: a copy unpacked over it by hand
  is not judged): `newer`, `newer_note`, and `update_available` where no
  WeiDU.log said it. A copy put there by hand is not judged: nothing says
  where it came from.

- One lookup for what is offered, `available.release_for`, used by the
  run, the wizard and `--list-mods`: a repository named exactly like the
  mod, then one whose name holds it, never one named otherwise, never an
  archived one. Before it the wizard offered releases the run could not
  take (it knew 527 mods, the run 348; 17 named different repositories).
  On the community data measured both offer 348. For a copy from GitHub,
  the repository it came from is the one compared, when the scan has it.
- What is shown is wider than what is offered (the second review of #192:
  the strict lookup alone took the version, the notes and "archived" away
  from 176 mods whose repositories, 169 of them, do hold the mod's tp2 -
  bgqe, backbrynnlaw, cdtweaks, ub). A repository named otherwise is shown
  when every repository the mod links has that one name and no other mod
  links it: 496 mods show a release, 148 of them shown only; finchnpc,
  whose repository a fork shares, and impasylum stay out. The release
  carries `offered`. The mods page says only what is true of one shown
  only: its tag, and - only when the copy in the project came from
  elsewhere - that it is offered only for a copy from that repository. A
  copy from that very repository is compared with it (its own repository
  first), and a mod not downloaded yet is fetched from it (the third
  review of #192).
- The warning that a game already has its own copy of the plan's mods is
  one per game: five named, the explanation once, every one in the
  question's details, No the default (10 lines of ~370 characters made a
  1392 px box, Yes the default); with 1, 10 or 200 mods the whole box stays
  under 700 px.
- A copy is judged as it is on disk: a record whose tp2 VERSION the copy no
  longer declares (a release unpacked over it by hand) is not that copy's,
  in the run as in the wizard - `--take-newer all` brought v2.0 back over a
  v3.0 put there by hand.
- `versions`: a single letter at the end of a number is a revision (`v1.7a`
  after `v1.7`, as six real repositories spell them); `1.0b1` is still a
  beta.
- No offer is not "up to date": the run says krion64's scan and its day,
  how many copies were compared, offered and not compared - or that there is
  no scan; the download page says the same.
- What a take changed is said: a component renamed (0 was "Portraits", is
  now "Delete all NPCs") or gone, by title - the selection names components
  by number and would install another thing.
- A mods folder that holds `chitin.key` is a game's and is refused: a take
  moves the mod's folder aside, and in a game's that holds WeiDU's backups.
- The confirmation names 10 mods and keeps the whole list in its scrolling
  details: 200 made it 3192 px high.

### Measured

GitHub API requests, with the test suite's GitHub stub, for 200 mods fetched
from GitHub releases at v1.0 and a scan at v2.0, no token:

| run | API requests | offers |
|---|---|---|
| first download | 203 | - |
| the next run (offers) | 3 | 200 |
| `--take-newer all` | 203 | - |

The 3 are the community data's checks (`commits/HEAD` of lcc-docs, BWS-NG and
krion64), the same whatever the number of mods. Finding the offers costs no request per mod: the scan is part
of the community data. Taking one costs one (`/releases/tags/TAG`, asked by
the tag offered, ADR-0039's review of #52). The stub does not model the ETag
store; a take asks a URL no earlier run asked (the first download asked
`/releases/latest`), so the store does not lower it.

### Consequences

- Without a token GitHub allows 60 requests an hour: an "update all" of 200
  mods cannot be done in one run. A mod GitHub refuses keeps its copy, and
  the next run can take it; the confirmation says so. With a token (5,000 an
  hour) it fits.
- The wizard's filter reads only copies downloaded into the project: a mod
  not downloaded yet has no version to compare and is not listed.
- The warning before an install compares VERSIONs: an update that keeps
  the same VERSION in its tp2 is not seen - 8 of 81 real updates do (the
  second review of #192). It reads only the plan's mods, for the game the
  plan puts each in; two spellings of one release (v1.0, 1.0.0) are not
  told, two that cannot be ranked are. It runs in the window's thread:
  about 2 s for 200 mods, not yet moved to a worker.
- What a take changed of the components is compared by title, in English
  where the mod has it, without a version in the title, accents or case; it
  is said in the record and in the download page's summary.

---

## ADR-0083 — Newer versions beyond krion64's scan: a repository's tags, and a file changed on its site

**Status:** accepted
**Date:** 2026-12-30

### Context

ADR-0079 offers a newer release from krion64's weekly scan. Of the 2,027 mods
of the community data, 1,320 have a GitHub repository, and for 793 the scan has
none of their repositories; 9 more are on GitLab. For a copy from those
nothing was ever said. A copy downloaded off GitHub - a forum post, an
author's site - was never compared with anything at all.

### Decision

**A. A repository's tags**, for the mods downloaded into the project only,
never for the whole catalogue:

- Read from git's own answer, `GET https://HOST/OWNER/REPO/info/refs?service=git-upload-pack`
  (GitLab: `OWNER/REPO.git/...`): no token, outside GitHub's API and its 60
  requests an hour. Kept a day in the mods folder (`.iemod-fetch-tags.json`);
  no retry and no wait; a run's checks stop at two minutes and at Cancel.
- The highest tag as compare_published ranks them, a stable one before a
  pre-release, words that are no version (`nightly`, `latest`) set aside;
  tags that cannot all be ranked - two mods' prefixes in one repository - are
  said so, never guessed (`gittags.highest`).
- A tag is not a release, and is said as a tag. The release comes first: for
  a tag newer than the copy, `/releases/tags/TAG` is asked; only a 404 is "no
  release". A 403, a 429 or no answer is "not verified", and nothing is
  offered. A 401 or 404 for the tags is "does not answer" (gone or private).
- Offered only where the download can take it and it is plainly the same
  line: a copy that came as a tag's source archive is offered the newer tag,
  taken by its release when it has one, else by the tag's archive
  (`github.com/O/R/archive/refs/tags/TAG.zip`, or GitLab's; origin
  `tag-snapshot`, the tag its version), with the tp2 check and size limits of
  any download; the tag name is validated and encoded first. A copy from a
  release's asset is told of a tag without a release - often a publication
  half done - and offered nothing. A branch's snapshot may be ahead of every
  tag: told, never offered - a tp2's VERSION is too often left behind to rank
  a branch against a tag (review of #198). ADR-0079's
  rules hold: the repository the copy came from, never a pinned entry.

**B. A file off GitHub**:

- The download records the validators of the answer that gave the file,
  after its redirects - `etag`, `last_modified` - and its size
  (`content_length`); a later run asks the URL the download started from
  (HEAD, a one-byte GET where HEAD is refused or says 404; kept a day, but
  never an answer from before the copy's download, nor a 429 or a 5xx).
- The same strong ETag on both sides is the same file, whatever type the site
  says. Else a different size is "changed"; another strong ETag is "changed"
  unless size and date both say the same, then only "might have changed" (a
  server's nodes each give their own); Last-Modified alone only "might have
  changed" (mirrors change it). A page or a 404/410 is "the link no longer
  answers"; a busy or refusing site (408, 425, 429, 5xx, 401, 403), or none,
  "did not answer", said in the run and the wizard - neither is "changed". A copy recorded before, or a
  link made anew for each download (Mediafire's download hosts, a signed URL),
  is "not compared". Never "a new version": that is not known. Nothing is
  replaced.
- In the wizard, one line per mod in the download page's *Newer release*
  column: a tag with its box, a note about the file as text with none.

A check never fails the mod: an error there is logged and nothing is said.

### Measured

Tags, on 2026-12-30, from this session's network, 6 at a time, 15 s each: the
793 GitHub repositories and 9 GitLab ones took 13.8 s together. GitHub: 779
answered, 14 with 401; 537 mods' repositories had a tag (353 distinct
repositories: several mods share one); answers of 569 bytes at the median,
31,785 at most, 95 ms at the median. GitLab: 9 of 9, 6 with a tag. Of the 353
repositories with tags, the first `highest()` gave 336 a highest tag and 17
none, but depended on the order of the tags. The one of the reviews of #198
(the same answer in any order; a tie such as v1.4.3 and 1.4.3 one version; a
typo such as Interplan's v81 beside v8.1 set aside, but only far from the
series - v10 after v9 is a version, whatever v1.0 spells; tags compared as
written, `compare`, not as a tp2's VERSION against a tag; beta-/rc- before the
number a prerelease) gives 325 a highest tag and 28 none, the same answer over
30 orders of each set. 302 of the 543 rows hold a single tag.

Files: the catalogues hold 305 links to a file off GitHub (303 mods). Read
twice, 2 s apart: 133 could not be read here at all - this session's network
refuses their hosts (america.iegmc.com 62, baldur.cob-bg.pl 25,
dl1.3dmgame.com 7, Mediafire's download hosts) - and 24 more did not connect
(Dropbox, baldursgateworld.fr, shedplant, aerie.ru, pocketplane...), which may
be the same refusal. Of the 148 that answered both times, all gave a strong
ETag, a Last-Modified and a size, the same at the second reading; HEAD was
never refused; none answered a page. **That measures Beamdog's forum (143 of
the 148) and Black Wyrm Lair (5), not the other hosts**: what iegmc, cob-bg or
Mediafire send is not known from here. A measurement from a network that
reaches them (a read-only CI job, the player's machine) is to come.

### Consequences

- A repository several mods share (a pack of a modder's mods) gives each the
  same tags; where they cannot be ranked, nothing is offered.
- A run asks GitHub's API once per newer tag; the tags and the files are not
  API requests.
- Copies downloaded before this change have no validators: their file is
  "not compared" until downloaded again.
- The field names of the copies' record (`etag`, `last_modified`,
  `content_length`, origin `tag-snapshot`) are to be agreed with the GitLab
  sources' work. Until then a plain GitLab link comes as origin "direct" and
  is "not compared"; the GitLab paths are reached by a manifest that pins a
  GitLab tag's archive with its sha256 (origin `tag-snapshot`), and by a
  copy from GitLab of a mod the scan knows on GitHub - read by its own
  repository's tags, as a fork's copy is (second review of #198). A direct
  or supplied GitLab copy keeps the GitHub release by its tp2's VERSION, as
  before. A copy's tag missing from tags kept since earlier is "not among its
  tags": not compared - on GitLab, whose archive address is a branch's too, a
  branch's snapshot.
- A tag's archive is GitHub's zip of the tree, made on request: its bytes,
  and so its sha256, are not guaranteed the same over time (GitHub has
  changed its archiving before). An offered tag's archive carries no sha256 to
  match; a manifest that pins one may see a checksum mismatch one day, which
  is said as such - never taken silently.
- A prerelease tag is told and never offered, as a GitHub prerelease is never
  taken.

---

## ADR-0094 — The real mods against the real WeiDU, with no game, every week

**Status:** accepted; the workflow has not run yet
**Date:** 2026-12-30

### Context

The tests install mock mods: excerpts of real tp2s and tp2s written for them
(tests/test_real_weidu.py, ADR-0026). They prove the simulator against the
real WeiDU on what the excerpts keep, not on the mods as published - their
full predicates, their INCLUDEs, their languages. tools/tra_oracle.py
measured the names on 105 real mods (1,499 of 1,499 components), by hand.

The catalogue the program uses with no manifest (lcc-docs, 2026-12-30): 2,005
mods. 1,493 for the EE games - 1,058 with a GitHub repository, 9 on GitLab,
425 on other sites, 1 with no link; 88 of them for IWDEE or PSTEE only - and
508 for the classic games only, with 4 that say no game. The community's
reading for ADR-0093 cloned 622 repositories' default branches (6,109
components in 604); 47 asked for an account, 18 have their tp2 only in a
release.

Measured on the runners (download-sources.yml, 2026-12-30): 20 mods
downloaded in 24 s, 4 over 300 MB (BGGO 1.46 GB, Autumn's Twilight 853 MB,
BGEE Classic Movies 585 MB, Aura); Gibberlings3's site, SHS and Nexus answer
the runners with Cloudflare's 403. WeiDU 251 on real mods and a folder with
no game, one component alone (measured by the reviewing session): cdtweaks
0.49 s a call, SCS 0.24 s, others 0.07-0.19 s.

A tp2 is a program, and these are third parties': WeiDU runs what they say.
A first design - WeiDU as another user, `unshare --net`, the folder put back by
the job - was got round by running it: putting the folder back followed links
(a mod wrote in the job's home, and could have replaced this tool), processes
outlived their timeout, and folders left 0777 for the user were the job's
too.

### Decision

A workflow, `real-mods.yml`, on a schedule and by hand, never on a pull
request. `permissions: {}` and `cache-mode: none` for the whole workflow; a
job gets only what it needs:

1. **Census** (`contents: read`, the job's token for GitHub's API - 60
   requests an hour without, 1,000 with), every night: every mod of the
   catalogue counted and given its group, by the catalogue's own link; the
   mods of tonight's groups and of the plans resolved as the program resolves
   them - source, version, size, ETag - downloading nothing. A thousand mods
   at one to three asks each do not fit an hour: a night resolves a seventh.
   Measured on the catalogue: 1,015 mods to resolve on GitHub, 59 to 93 a
   group; a night's two groups and the plans' 18 mods are 143 to 175 mods,
   at most 525 asks of GitHub's API (latest release, else the repository and
   its commit) - under the hour's 1,000, with no wait, one ask a second: some
   9 minutes, beside the other sites' asks, each host on its own. Only when
   other runs have spent the hour does GitHub say so; then the next ask waits
   for its reset (65 minutes at most) - a spent hour is not a refusal - and
   525 asks cannot need a second wait: the census's 120 minutes hold it.
   Each mod gets a line: to be tried, or why not.
2. **Prior** (`actions: read`): each of tonight's groups' earlier results,
   found by the artifact's name (`real-mods-cache-N`), the newest unexpired
   one made in this repository - not by a fork's branch called main - by
   this workflow on a schedule or by hand. Only its cache.json is taken, into
   an empty folder outside the checkout, its shape checked, and handed on as
   an artifact of this run - an empty one on a group's first night, never a
   missing one. One gone by the time it is asked for (410), unreadable,
   nested too deep or over 64 MB is said in the log, and the next older
   trusted one is tried; with none, the cache is empty. After the groups, a
   job of the same rights takes each of the 14 groups' last cache the same
   way, for the table of our verdict against WeiDU's. The summary is also
   printed in the summary job's log, between `::stop-commands::` and a random
   token, so that no name from a mod is read as a command of the workflow;
   when the plans' job wrote no results, the summary says so.
3. **The fixed plans** (`permissions: {}`): tools/real_mods_plans.json - A,
   B, and C1 and C2, the EET 2.7 presets of docs/presets/ - each in one
   box, in its order, each step in its language, our
   verdict taken with what WeiDU.log holds by then. C2 is a Windows game's:
   here only its conditions are tried, as for every plan. A plan may be a
   ready preset's own file (`"preset": "iemod_fetch/ready/....json"`, a
   selection.json), read from there and never copied: C1 is the native Linux
   preset the program offers, iemod_fetch/ready/eet-infinity-ui-linux.json
   (ADR-0095), so that the night tries the very list offered - its own copy
   had BGGO too, 80 steps for the preset's 79 - and a test fails when a ready
   preset has no plan. A ready preset's plan also gives its list as
   readypresets prints it for a preset's tries (its own function), in the
   result and the summary line, so that a night can be added to the notes by
   hand in a pull request - nothing writes them on its own, and a partial plan
   only as what was really tried. Each plan's result names every mod of its list, had
   and from where, or not tried and why (left out, not downloadable); with one
   not tried, or a step, the plan is "partial", never more than "every step
   was tried". A preset file not there, outside the repository (absolute, .., or
   through a link) or that cannot be read is that plan's error - "preset file
   not there" - and that plan is not tried; never the census's or the night's.
   A plan's mods are downloaded up to 1 GiB each, not 300 MB (HPS Portraits, in
   that preset, is 772 MB), from the census line the catalogue's own lookup
   would take - a repository named after the mod first, so EET's own over
   EET_Android's, which ships the same tp2s - chosen before the lines that
   failed are dropped: when the chosen line failed (EET's own answered 502 and
   the first night's plan ran EET_Android, green), the mod is not had, never
   taken from another repository. A mod no repository is named after
   (EET_end, beside EET and EET_Android) takes the repository chosen by name
   for another mod of its plan (EET's); only with none, the first of several,
   and the plan's result says so. The downloads
   end 30 minutes before the job's time - checked before each download, so one
   that starts just before may eat into those 30 minutes; each mod past it is
   named. Of each, only its own top folder - the one its steps name, with a
   setup-<mod>.tp2 or <mod>.tp2 beside it, which the box copies with it - is
   moved beside the others, and a folder named as another of the plans' mods
   that has no census line of its own is had from that archive (EET_end beside
   EET, ADR-0075), BGGO still left out; a folder there already is named, never
   written into (three mods with docs/ on top lost every plan, and a mod
   shipping another's folder put the real one inside it). The plan's box has 6
   GB of tmpfs and 8 GB of memory, the tmpfs counted in it: every mod of a plan
   is in it at once, copied once for each game the plan has it on, so a plan
   whose mods need more than 5 GiB that way is not run, said so; each plan is
   counted alone. The results are written after
   each mod and each plan. A mod a plan cannot have - not downloaded, or only
   its tp2s - or a step not tried leaves the plan "not whole", named; at most
   "every step was tried", never "whole". Each plan ends in one plain line for
   its notes - its list's fingerprint, the date, WeiDU's version - counting
   apart what WeiDU installed to the end, what it accepted by its condition
   then stopped by an error (there is no game here), what was refused, what was
   not tried, and how many differ from WeiDU: with no game, accepted is not
   "installed without errors". A step not tried is said with the box's own
   reason. A plan with no step, no verdict of WeiDU's, an error, or a count
   unlike its own list is "not tried as listed", never a result, and the plans' job
   ends in failure after writing its results; the summary says when the plans'
   results are missing.
4. **Each mod alone** (`permissions: {}`): the mods split in 14 groups - a
   site's mods all in one group, so two jobs never ask one site at once; a
   forge's (GitHub, GitLab) spread by name - two groups a night, after the
   plans: two jobs at a time at most. On a BG:EE, a BG2:EE and an EET folder
   with no game (the marker file, a chitin.key that lists the game's own
   area, OH1000 or OH6000, in a BIF that is not there, and an empty
   dialog.tlk in lang/ for the language), each component, WeiDU told the
   language (`--use-lang`: en_US for a mod alone, a plan's own `lang`, which is
   checked, else the plan is not tried). An empty chitin.key was a GENERIC game
   to WeiDU 251: --use-lang ignored, EE_LANGUAGE not set, new strings in
   lang/en_US whatever the language - EEFixpack #2, whose condition asks
   EE_LANGUAGE, was refused for it on BG:EE and BG2:EE; and a game it knows
   asks for its language when not told it. GAME_IS and ENGINE_IS were right
   either way (measured). On the 12 mods measured for this ADR, the table
   with the game WeiDU knows is the one before but for EEFixpack #2's two
   pairs, "WeiDU decides" against refused become against accepted: 2,190
   pairs, precision of refused 1.00 (584 of 584), recall 0.99 (584 of 588),
   coverage 0.66 (1,450 of 2,190), the same before and after. C1 runs in it_IT, the preset's language, and the
   plan's result says in which lang/ each game's new strings landed;
   - its name, ours against `weidu --nogame --list-components`, byte for byte;
   - our verdict (simulate._check: refused, accepted, WeiDU decides - a
     REQUIRE_FILE or a condition we do not read is WeiDU's) against what
     WeiDU 251 does with it alone: `SKIPPING`, or "fails its requirements", is
     refused; an ABORT is the mod's own refusal (DlcMerger #1), and so is a
     FAIL whose words are the mod's own - one of its strings in the language
     tried, or a FAIL's text in the tp2 (NecromancersQuestRestored #0 on
     BG2:EE: `ACTION_IF (NOT GAME_IS ~bgee eet~) BEGIN FAIL @1` in its body,
     "This mod requires Baldur's Gate: Enhanced Edition or EET.", read as an
     error for want of the game's files on the first night by hand); `Installing`
     is accepted by its condition - an error after it, for want of the game's
     files, is said as that and never "the mod is broken"; an error before it
     (a tp2 WeiDU cannot parse, a language) is "not tried"; a DEPRECATED
     component "WeiDU does not offer it". A condition that reads the game's
     own files - FILE_EXISTS_IN_GAME and the like - is left to WeiDU where it
     can decide: a REQUIRE_PREDICATE of the component's, or of the first of
     its SUBCOMPONENT group, which holds for the group (EEUITweaks asks for
     ui.menu there, "common to all subcomponents"), or its SUBCOMPONENT's own
     condition; and an ACTION_IF or PATCH_IF on the game whose FAIL or ABORT
     hangs on it and fires with none of the game's files - on a file missing,
     or in the ELSE of one there - the component's own, or the tp2's ALWAYS,
     which runs before each. A check on the game beside an unrelated FAIL, or
     a FAIL on a file being there (cdtweaks and bgqe stop if the SoD archive
     is still unmerged), is no reason: such a reading made 1,016 of
     cdtweaks's 1,377 components on a game WeiDU's (287 now), and hid its
     #1310. A check through a function (DlcMerger's LAF that looks for the
     SoD archive, then an ABORT on its answer) is not seen: such a
     difference is the missing game's, and is named. The words WeiDU says in the mod's language are read
     from that language's .tra files, its LANGUAGE over as many lines as it
     takes; names, output and files are compared as bytes.
   An unpacked archive is opened where its main tp2 says - the one named for
   the mod, or setup- and its name, or in a folder of the mod's name, else
   the shallowest: the folder above it when it is in a folder of its own
   (<mod>/<mod>.tp2, questpack/aaa.tp2), its own when a folder of its name is
   beside it (setup-<mod>.tp2 beside <mod>/) or it is on top. GitHub's and
   GitLab's own archives of a commit or tag put everything under
   `owner-repo-sha/`, which is never the mod's: the download, knowing the
   address, goes into that one folder first (a release's asset is the
   author's zip, kept as is); a release often has its mod under <mod>/ alone;
   the BACKUP folder is no guide (weidu_external/ is in no archive, and
   EET's own checker has a tp2 deeper down, with its own). A mod with no
   component read, whose folder could not be put back, or with nothing
   compared - every verdict WeiDU's, or none had - is "not tried", with why,
   and never kept.
5. **The box.** Each mod, and each plan, runs in a container thrown away after
   it: `docker run --rm --network none --read-only --cap-drop ALL
   --security-opt no-new-privileges --user 65534:65534`, limits on processes
   (256), memory (4 GB), CPU (2) and time (40 minutes, enforced from outside
   with `docker kill`); the work in a tmpfs; the repository, WeiDU and the mod
   mounted read-only; the image tools/real_mods.Dockerfile - python 3.14
   slim fixed by its digest, and unzip, which some mods run on their own
   files (DlcMerger) - built in the job. Inside, the whole cycle - the fake
   games, each component, the folder put back from the read-only mod itself
   (links removed or remade, never written through), each WeiDU call in its
   own process group killed at its time or at 1 MB of output. One copy of the
   mod is in the tmpfs; one bigger than the box (2.9 of its 3 GB) is said so.
   The job reads no file WeiDU wrote: the box answers on its standard output,
   cut at 8 MB, and the answer is taken only if it opens with a secret the
   job gave on the box's standard input - read before any mod's code runs -
   and the box ended with 0; the signals a mod could send its python are
   ignored. Each job that runs mods first runs `real_mods.py probe` on the
   image it built - the box tried from a mod's own code, below - and stops
   if it does not hold. The mod runs as the box's own user, so the box's python first
   makes itself not dumpable (prctl): /proc/<it>/mem, environ and fd are then
   root's, and a mod can neither read the secret there nor write the box's
   standard output. Measured with the real box and a mod's own code
   (tests/test_real_mods.py, where Docker runs): /proc/1/mem, environ and
   fd/1 refused (EACCES); ptrace attach refused (EPERM); SIGSTOP, SIGTERM,
   SIGINT and SIGKILL sent to the box's python - the container's first
   process, which the kernel keeps from its own namespace's signals it has
   no handler for - and the box alive, giving its answer with its secret. A user
   of its own for the mod would need a capability the box does not have. Then it is taken as untrusted: its fields and types checked, every
   string cut and made writable, and escaped where the summary shows it.
6. A mod is downloaded by the program's own client with manners in it - every
   request and every redirect: one ask at a time per host, a second between
   two, robots.txt read under our own name, which the User-Agent says - never
   by a redirect, and a 403 on it a refusal; no retry, and a host that
   answered 403 or 429 not asked again in the run.
   gibberlings3.net, nexusmods.com and shsforums.net, with every subdomain,
   are never read. GitHub's anonymous API archives are taken from github.com.
   Unpacked by the program's own extractor; over 300 MB, a mod with a GitHub
   repository gives its tp2s, tph, tpa and .tra by a sparse clone of its tag
   ("tp2 only"), one without is named, not tried. Deleted before the next.
7. A result's place in the cache is the mod and its repository (EET and
   EET_Android, one mod's name, had one place, and one's result stood for the
   other's). A mod is not downloaded again when its file (address and ETag or size) and
   our code (the hash of every module of the project a verdict comes from -
   simulate, tp2, predicates, weidu_lex, tra, results and theirs, found from
   the imports by a test - the tool and the box's Dockerfile)
   are those of a complete earlier result; a partial one - a component on a game WeiDU did
   not get to, or a tp2 not run (BGGO inside another entry's archive is not run,
   and said so) - is "tried in part", shown so in the summary, and never reused:
   it is kept in the cache for the table below only, as is any result with
   pairs of verdicts whatever its status ("nothing compared" included).
8. Nothing of a mod is kept - not in the results, the artifacts, the job's
   log: its name, version, sha256, the components' numbers and, where ours
   and WeiDU's differ, a line of why in our words. Mods whose licence forbids
   redistribution (SCS, Tweaks Anthology, EE Fixpack, UB) are tried too:
   downloading and running is not redistributing.
9. **BGGO** is left out by name, everywhere, "not tried: left out, waiting for
   the owner": running WeiDU on its files was refused elsewhere, and is the
   owner's call. The plans run without it, and their summary says so.
10. A difference goes to the summary; no issue is opened. Our own error on a
    mod makes that mod "not tried: our error", and the group goes on; the
    results are written after each mod.

### Consequences

- The summary opens in plain words for the owner: how many mods were tried
  and how many of them differ, how many could not be tried and why (could
  not be downloaded, nothing to compare, ran out of time, too big for the
  box, needs Windows, our own error) - "a mod not tried is not a mod that
  passed". Then "tried N of M", with each one not tried named and why. M is
  given in two lines: the mods for the EE games, and the rest (classic only:
  counted, not tried). Per mod: how many components were compared, left to
  WeiDU, not tried - with no game a large share cannot be compared, and the
  summary says how large.
- It proves our reading of the tp2s and their conditions against WeiDU's, not
  the game: a component accepted then failing is the missing game's files.
  The game is tried on a player's machine (F5). IEX and EEex are programs
  that start with the game: only what WeiDU does with them is tried.
- The native Linux preset of fb7c109 (79 steps, 15 mods), measured here as
  plan C1 in the box with WeiDU 251, HPS not had: "Plan C1 (list
  d3a9da58c90a), 2026-12-31, WeiDU 251: 79 steps - 2 installed to the end, 46
  stopped by an error (there is no game here), 26 refused, 5 not tried; 48
  accepted by their condition; 1 differs from WeiDU. Not whole:
  hps_portraits_project not tried." (Its words then; "Partial" now.) With no game, nearly every component that
  its condition accepts then stops by an error: this job cannot say "tested
  and without errors" of a
  preset - only that its conditions are read as WeiDU reads them. The 14 mods
  without HPS: 707 MB of archives, 855 MB unpacked, 75 s in the box. HPS's
  size unpacked is not measured here (its release is not reachable from this
  development container): the first run by hand says it, in the plans' line
  "The plans' mods: N had, M MB unpacked".
- **Our verdict against WeiDU's, as numbers.** The summary gives a table, per
  component and game - rows ours (accepted, refused, "WeiDU decides"), columns
  WeiDU's (accepted, refused, no answer) - tonight's, and over the last result
  of every group, saying how many groups are in it - every result with pairs
  of verdicts, whatever its status. "Refused" is the class: precision, recall
  and F1 (2tp / (2tp + fp + fn), so 0 when there are only errors), each with
  its counts beside it; WeiDU's refused is skipped by its condition, failed its
  requirements, or aborted by the component; "no answer" is not tried or not
  offered. A component WeiDU lists and we cannot read is a row of its own,
  "not read by us": a miss, in coverage's total. "WeiDU decides" is an
  abstention, never right or wrong, said as coverage: the pairs both
  answered, of all; a ratio is never rounded up to 1.00. An error after acceptance -
  there is no game here - is accepted. A 0 in a denominator is "not
  measurable", never 0 or 1. The two errors in plain words: we refused what
  WeiDU takes, we passed what WeiDU skips. The box tries every tp2 of an
  archive and one repository carries several names (16 carry 93): each
  (repository, tp2) - its components on its games - is counted from one
  result only: our current code's first, then a complete one before a partial
  one, then the newest (each result keeps its date and its code's version),
  the tp2's name in any case. Known limits: two tp2s whose names are the same
  once cleaned, or in their first 300 characters, are one; a mod without a
  repository is placed by its address, and can change side - seen or held
  out - when its address changes. A box's answer whose
  counts cannot be - a negative one, answered pairs that are not the
  components compared, pairs that are not WeiDU's verdicts class by class,
  pairs without their tp2s - is refused, and a cached result so refused is
  named beside the table. A mod's
  components are not independent (SCS alone has hundreds): beside the pooled
  numbers, the repositories with an error of those compared ("not read by
  us" is a miss, not an error: its count is said beside), and the spread of
  the precision over the groups. The last result of every group can come
  from several versions of our code: each cached result keeps its commit, and
  the summary says how many versions there are; a group whose last cache
  could not be taken is named, and a table that could not be made is said.
  Nothing is trained, so no k-fold: a split by whole repositories is what keeps
  one mod, and one archive's names, on one side. Held out: a fifth of the
  repositories, fixed by a hash of the repository (sha256, modulo 5; a mod with
  none by its address), the same every night, shown apart from the seen ones;
  every mod that shaped a rule or a test is seen: SEEN, with its date - those
  measured for this ADR and those the code or the ADRs name (thepicturestandard
  in tra.py, Randomizer in results.py, soa, LCA, ctb, SadoEE...) - and every
  tp2 of the tests' data and of the plans, taken from the files themselves (a
  test holds it); a repository the census or the results show carrying a
  seen mod is seen whole - both, since the census has the addresses of
  tonight's groups only. When a held-out mod's error is then fixed, the mod
  moves to SEEN with that day's date, and its numbers count as seen from then
  on. No threshold and no red night from these
  numbers yet: first some real nights.
- Every combination of every mod cannot be tried (the plans' are); a
  difference between two mods outside the plans is not found here.
- About 16,000 components on three games at the measured times: a group takes
  some 15-45 minutes with its downloads; the week's two groups a night fit.
  If a group does not end in its 300 minutes, what is left is named "the
  job's time ran out" and the groups are made more.
- Mods for IWDEE or PSTEE only (88) are counted among the EE ones and not
  tried: no fake game for them yet.
- **What risk remains.** The box shares the runner's kernel. A mod that broke
  out of the container would be on the runner: a machine thrown away after
  the job, with no secret and no GITHUB_TOKEN - the jobs that run WeiDU have
  `permissions: {}` - but with what the runner always has: its own token for
  this run's artifacts, and the Internet. With them it could upload false
  artifacts of this run - this tool's results and, for its group, a false
  cache that the group's next run, a week later, would trust: mods marked
  tried that were not. The cache is checked for its shape, not for its truth.
  It cannot write the Actions cache that other workflows restore:
  `cache-mode: none` - "`cache-mode` controls the cache access granted to the
  job's token, and it is enforced with scoped cache tokens" (docs.github.com,
  Dependency caching reference, read on 2026-12-30); without it a `schedule`
  or `workflow_dispatch` run on the default branch may write its cache.
- Inside its own box a mod can always spoil its own result, and falsify it
  through what it makes WeiDU print - a component's verdict is read from
  WeiDU's output, which the mod's code writes into; never another mod's,
  each having its own box - except in a plan, where the plan's mods share
  one box, in their order as a player's game would have them: there a mod
  can spoil or falsify the steps after it, and a plan's result is the
  plan's, never a mod's.
- What was tried where. The box with every option above was run in this
  repository's development container (Docker 29, cgroup v1) with a WeiDU
  written for the test and a hostile mod - links to a file and a folder
  outside, a folder 0555, a process left behind, output with no end, a fake
  answer written to the box's standard output, SIGINT to the box's python:
  the job's files untouched, the box gone, the fake answer not taken. WeiDU
  251 could not be downloaded there; the reviewing session ran it in the box,
  with 12 real mods, plans A and C1 and hostile tp2s: the box held. The image
  with unzip could not be built there (its network does not reach Debian's
  mirrors): it is built on the runner, and not yet tried.
- The third review measured, here, the 12 mods of the second one -
  tools/real_mods_measured.json names each archive by its commit and gives
  its sha256 and its main tp2's, those of the reviewer's copies - before
  (9b0bd14) and after, in the box with WeiDU 251, on the same archives, in
  the image without apt (python slim and, for measuring only, a stand-in
  for unzip). The game's folder, for GitHub's archive, its contents alone
  and a release's <mod>/ alone: before, wrong for EET in all three, and for
  DlcMerger, HiddenGameplayOptions, cdtweaks, eefixpack, SCS and tod as a
  release; after, right in all 36. Per mod, the three games summed - tried,
  refused by WeiDU, differences, left to WeiDU by us - before -> after, with
  main (b9fab1f) in, whose simulator reads more conditions: EET 3/0/0/0 (one
  tp2, its checker's) -> 18/16/0/0; cdtweaks 1323/557/0/1016 -> 1323/557/0/287
  (#1310, a difference with the old simulator, is now refused by both); bgqe 54/18/0/36 -> 54/18/0/0; EEUITweaks 183/181/54/126 ->
  183/181/0/162; tod 12/10/0/11 -> 12/10/0/9; SCS 423/263/23/230 ->
  423/263/24/164 (the 15 components before, #100 aborting itself with no
  game's files among them, and now #3022 on BG2:EE, which WeiDU skips "for
  its requirements", its SUBCOMPONENT group's);
  DlcMerger 12/9/0/7 -> 12/9/4/1 (#1 and #3 abort for want of the SoD archive,
  the check through a function above); HiddenGameplayOptions 132/132/0/107 ->
  132/132/0/103; LeUI 9/0/0/0, eefixpack 9/7/0/6, remastered_spell_icons
  6/0/0/0 and c#sb_silber 3/1/0/0 the same. A condition whose value is not
  known here - `IS_AN_INT` or `VARIABLE_IS_SET` of a flag the mod sets
  itself in batch mode (SCS's batch_mode.tpc, cdtweaks's comp_0.tpa) - is
  WeiDU's, as the program has it: taken for accepted, it made 143 pairs of
  SCS and 2 of cdtweaks differ, called alone where no flag is set. Every HiddenGameplayOptions
  component asks for ui.menu, which a folder with no game lacks: WeiDU
  refuses all, and what is compared (29) are the ones our own check refuses
  too - a mod with nothing compared is said to prove nothing. GitHub's
  archives are made on demand: the same commit may one day give other
  bytes, never other files.

### Verification

`tests/test_real_mods.py` (165 tests): WeiDU's verdicts read from its output,
in the mod's language too; ours; the comparison; the groups by site; the
domains never read; GitHub's archives; the manners in the client, on every
request and redirect; the census's lines; which earlier cache is trusted, and
its shape; the cache's key; each component alone on each game with a fake
WeiDU; a difference named in our words; the folder put back without writing
through a link; a folder 0555; a call that floods or never ends; the box's
answer checked and cut, taken only with its secret and a box ended well;
a lone surrogate, a control or direction mark, and a deep JSON; an earlier
cache gone, too deep or too big, and the next older taken; the line the
catalogue's lookup would take, and a failed one not replaced; a group going on after our own error; a mod
with nothing read or not put back neither tried nor kept; an archive's outer
folder, and the game's folder from the main tp2 in each form an archive
comes in; what WeiDU decides - a stop that hangs on the game and fires
with none of its files, a SUBCOMPONENT group's predicate, and cdtweaks's
ALWAYS no reason, a predicate on the game's scripts, a value not known here; a forge's outer folder lost, a release's kept; nothing compared neither tried nor kept; the box not dumpable, and probed from a mod with ptrace, signals and /proc; the census resolving tonight's
groups only, and GitHub's hour waited for; LANGUAGE over lines, and seven
.tra in one; names as bytes; a condition on the game's files;
robots.txt without its redirects; a mod bigger than the box; the workflow's
guards (`cache-mode`, `permissions`); the plans in their order and their
languages; the summary escaped; the table: each class, F1 with only errors, a partial result kept for it, one repository counted once, counts that cannot be, the held out by repository, the versions of our code, a group whose cache failed; and, where Docker runs, a hostile mod in a
real box. The workflow is checked by zizmor with the
others.

---

## ADR-0080 — The application's log

**Status:** accepted
**Date:** 2026-12-30

### Context

The diagnostic zip (ADR-0073) holds an install's record. Nothing held what the
program itself did: a wrong download, a window asking for what could have been
found, an exception. The owner asked for logs that show both.

### Decision

- **`logging`, one file** (`iemod-fetch.log`, 2 MiB, 3 older kept) in the
  system's place for a program's state. CLI and wizard.
- **Redacted as written** by `redact.py`, traceback included, so the file can
  be attached as it is. The zip redacts it again and looks for what is left.
- **Central hooks, few call sites:** `childenv` (every command and exit),
  `net` (every attempt and refusal), one Qt event filter (every dialog: title,
  text, buttons, what was entered), `sys`/`threading` excepthooks, Qt's
  messages. Plus one line each for a release's files and the chosen one, each
  mod's outcome, each question of an install with what was already known, and
  an install's command, folders' case sensitivity and result.
- **No network**: the log never leaves the computer by itself.

**Alternatives**: a call at each window - the next window forgets it.
Structured (JSON) records - a player reads the file before attaching it.

### Consequences

- A native file chooser drawn by the system is not a Qt dialog: it is not
  logged.
- Without an install plan there is no zip: the log file is attached by hand.
- Redaction has ADR-0073's limits: a name in a mod's own text may remain.
- WeiDU's own commands are run by mod_installer: they are in `output.log` and
  `WSETUP.DEBUG`, not in this log.
- Two programs running at once write the same file; on Windows its rotation
  then fails quietly.

### Validation

`tests/test_applog.py`, `tests/gui/test_windowlog.py`,
`tests/test_diagnostics.py::test_the_applications_log_goes_in_without_the_players_names`;
the command line and `--check` of the wizard run by hand.

### Amendment (2026-12-30): the window's place

The log's folder also holds `window.ini`: the size of the wizard's window, its place as
Qt writes it, and whether it was maximized. It is of this machine's screens, so not in the
project; it names nobody and no folder; it is not in the diagnostic zip; deleted, the
window opens as the first time. Read and written with `configparser`, not `QSettings`: a
lock file another computer had left beside it, as in a home on the network, held each
write for 32 s (measured; `setAtomicSyncRequired(False)` changes nothing).

### Amendment (2026-12-30): a crash

A segfault ended the wizard with no line in the log. `faulthandler` now writes every
thread's stack to `iemod-fetch-gui-crash.log`, beside it. It cannot remove names, so the
next start puts that text through the log, which does, and empties the file; until then it
holds the paths of the program's own files as they are. The diagnostic zip has it, redacted.
On Windows a fatal exception that a library then handles is written too.

---

## ADR-0081 — Mods published on gitlab.com

**Status:** accepted
**Date:** 2026-12-30

### Context

Only github.com was known as a place with releases: a GitLab project's page
went to the landing-page reader, which found "no download link". Measured on
the real catalogues on 2026-12-30:

- lcc-docs names 9 mods whose only link is a gitlab.com project; krion64 one
  more (PathfinderHitDice); BWS-NG none. None of the ten has a GitHub
  repository.
- 9 answer; PathfinderHitDice is a 404 (removed or private), and only krion64,
  which is no download source, names it.
- Of the 9, six have releases and none uploads a file; three have no release
  and no tag.
- Seven of the 9 hold the `.tp2` lcc-docs names. Two do not, by lcc-docs'
  spelling: `continious-npcs` (the project has `continuous-npcs.tp2`) and
  `all-the-thing-revised` (`setup-all-the-things-revised.tp2`). The strict
  check refuses them; `expect_tp2` in a manifest takes them.
- gitlab.com limits requests per address: the web's `/-/archive/` answered 429
  where the API's archive answered 200.

### Decision

- **A `GitLabResolver`, reached from the landing-page resolver**: a manifest or
  catalogue link to a project, or a page that redirects to one. The runner does
  not change, so ADR-0076's next link and the strict `.tp2` check apply.
- **Order:** the latest release that is not upcoming; else the newest tag; else
  the default branch. A pinned `release_tag` is that release or nothing.
- **Files:** a release's uploaded links are chosen as GitHub assets are (same
  system choice, `asset` pin). Else the API's source archive **of the commit**,
  whose address names the commit: a pinned manifest keeps that address and its
  sha256.
- **State as for GitHub:** origin `release-asset`, `source-snapshot` or
  `branch-snapshot`, the URL and the version.
- **No account, no token**, and the GitHub token is never sent to GitLab.
- **A link to a file stays that file** (`/-/releases/<tag>/downloads/...`,
  `/-/raw/...`, the addresses from before `/-/`): only a project's own pages
  are read as the project. A page that names a release, a tag or a branch gets
  the latest, as on GitHub, with a warning when the two differ. `release_tag`
  pins a release, or a tag without one (its source); a branch cannot be pinned
  by name.
- **Releases switched off** (403) leave the tags and the branch; "removed or
  private" is said only when the project itself answers 404.
- **A source passed over is said**: releases that answer 403 or 404 before a
  tag is taken, a pinned release taken from its tag, and a GitLab link that
  answered 404, 403 or its limit when another source is used. A limit alone is
  waited for (the mod is left to try again) only when nothing else gives it.
- **What GitLab does not say**: a release has no pre-release mark, so only an
  upcoming one is skipped; "the newest tag" is the API's default order, by
  update date; a release's link may point to another site, and then it is said.

**Alternatives**: the web archive URL - it is limited harder. A GitLab token -
nothing measured needs one.

### Consequences

- A source archive is the whole repository: `crucible`'s is 262 MB.
- No update notice for a GitLab copy: ADR-0079's notices come from krion64's
  scan of GitHub releases, which does not list these projects, so such a copy is
  among those "not compared". **Next step** (after 4.4.0): reading a
  repository's tags by git's `info/refs`, planned for GitHub, covers gitlab.com
  too and would compare them.
- A project's default branch is whatever is committed that day; the pin holds it.
- Only gitlab.com, not other GitLab servers.
- **Over gitlab.com's limit a run does not stand still:** a wait of up to 15 s
  is made (*Cancel* ends it at once); a longer one is not. The mod's next link is
  tried, else the mod is `failed` - *Retry the failed* takes it - with the time
  to try again. The other mods go on.
- A tp2 name lcc-docs misspells stays refused, the message naming both names:
  the project has no list of corrections, and the check is not loosened.

### Validation

`tests/test_gitlab.py`, with gitlab.com's answers cut down. Against
gitlab.com: eight of the nine resolved in one pass (the ninth, refused by the
limit then, had answered before), and two downloaded and accepted by the real
command (`skills-and-abilities`, `fight-the-heavens`).

---

## ADR-0084 — The official EET compatibility list, as advice

**Status:** accepted
**Date:** 2026-12-30

### Context

The player asked whether the EET mod list is used to see which mods work with
EET. It was not. K4thos's list (`K4thos/EET-Compatibility-List`, an HTML page,
no licence, last changed 2026-06-27: before EET v15 and the 2.7 patch),
measured on 2026-12-30 (`656d316`):

- before EET on BG:EE: 17 entries, 6 of them struck through (an old version);
  after it: 378, 290 of them saying "or above" or the like (270 compared, below);
- 353 of the 378 are matched to a mod of lcc-docs (2ffbc4b) by its links or
  name, all of a mod's links asked and a forum thread compared by its number;
  of the 1105 mods lcc-docs marks for EET, 732 are not found in the list;
- EET's own `tbl/compatibility.tbl` holds every live "before" entry that was
  matched, and the struck ones' mods too.

Nothing citable names a mod broken by patch 2.7: krion64's note that EEex
needs a new release is older than EEex's own "2.7 since v1.1.0".

### Decision

- **Fetched at run time** with the other community data, never copied into this
  project (it has no licence). Read with a real HTML parser, size and entry
  limits; a page that is not the list leaves the last copy.
- **A minimum is only what the list says is one**, and only where the whole of
  what follows the name is understood ("or above", "or later", "and above",
  "since"): 270 of the 378. A bare "v1.07" is the version listed; "v4 RC8",
  "Pre-Release 1.1", "v4 Beta", "v.90", "v7 dated 17020" are not compared:
  compared, they called newer copies older. The list's own words
  are shown, quoted: its head says versions below those stated are not
  compatible, and some lines carry a warning of their own.
- **Matched by repository or page, and by name.** A mod no key reaches is said
  "not found, it may be there under another name". Nothing is said where the two
  reach different entries (lcc-docs' Isra), where two entries share what was
  tried, or where several mods reach one entry and a name does not agree (two
  mods of one repository).
- **krion64's note that EEex needs a release for 2.7 is put right** where it is
  read, and only that one: shown as a note saying EEex 1.1.0 or newer works.
- **Shown, never enforced**, and only for an EET project: the mod's details,
  a warning for an older copy (ADR-0079's comparison; "cannot be compared"
  said), and a filter offered only while the list is there. A struck entry is
  a superseded version, never a ban.
- **EET's `compatibility.tbl` still decides** what goes on BG:EE before EET.

**Alternatives**: hiding what is not listed - it names under a third of the EET
mods. A built-in copy - no licence allows it.

### Consequences

- 25 listed mods are not matched to lcc-docs (renamed, split or absent there).
- The list is one `Source` entry in `datasync.py`: removing it turns the
  feature off, should its author ask.
- The warning is on the mods page; the command line says nothing, as it does
  not know the project's game.
- A change of the page's layout stops the updates until the parser is changed.
- No list of mods broken by patch 2.7.

### Also decided with it, on the same install

- **One archive for the mods that share it** (EET and EET_end were 205 MB
  twice): where several mods of a run name the same repository or link first,
  the file is downloaded once and removed when the last of them has had it, or
  the run ends; each run keeps its own directory. 26 such groups are
  in lcc-docs for EET.
- **Another system's direct link comes after the repository and the pages.**
  lcc-docs has two (`*_WIN.zip`), both with another link.

`tests/test_shared_download.py`.

### Validation

`tests/test_eetlist.py`, `tests/test_datasync.py`, `tests/test_choices.py`,
`tests/gui/test_mods.py`; the figures above, from the real list and lcc-docs.

---

## ADR-0085 — Where a mod goes that krion64 does not place

**Status:** accepted; amends ADR-0041 decision 2
**Date:** 2026-12-30

### Context

A player asked why the HPS Portraits Project was "not inserted". It was: first
of all, before the EET core. Its readme (v1.3.2) says to install it as late as
possible, after EET_end, and its component 6 gives portraits only to the mods
already installed. krion64 does not know it, its lcc-docs kind (portraits)
decides no category, so it took the place of its line in the selection.

Measured on 2026-12-30 (lcc-docs, BWS-NG, krion64):

- 2016 mods in the catalogues (lcc-docs 2ffbc4b, krion64 932d204, BWS-NG
  473044d); krion64 places 784. Of the other 1232, chosen first of all, 684
  were planned before the core; with this decision 4, and 666 take the default
  place.
- Of 1288 catalogue mods with a GitHub repository, 426 have a Project Infinity
  ini. `Type` is free text (`NPC`, `Quest`, `Quests`, `NPC-Related`,
  `Tweak_early`, ...); 5 inis name categories in `After`; HPS writes
  `Type = Portraits`, `After = Quest Mods, NPC Mods, Tweaks Mods, PPE`.
- Project Infinity's wiki documents `Before`/`After` as tp2 names only and does
  not document `Type`. The program is an encrypted PowerShell package: **what it
  does with a category name was not verified**.
- After EET_end is said by: krion64's `POST EET` category (9 mods and a few
  components), inis with `After = EET_end` (2), BWS-NG's sequence
  (BP-BGT-Worldmap; krion64's note says before or after), and readmes (HPS).
  lcc-docs gives no order.

### Decision

For a unit of the EET install that krion64 does not place, in this order:
BWS-NG's sequence (ADR-0041 2a); `READMES`, a table in `ordering.py` with one
row per statement and its source; its own ini (`Type` and the category names in
`After`, the latest of them; `After = EET_end` is `POST EET`); its kind
(ADR-0041). With none, a unit whose line would put it before the EET core goes
before `PRE-TACTICAL TWEAKS` and the plan says *position not known*; one listed
after the core stays where it was. What BWS-NG installs before the core is left
there. Order rules and the Sorting Order decide over all of it. The plan stops
saying *position not known* only for a unit a rule holds back or wants before
the core: a rule that puts another mod after it places that one, not it.

"A or B" (ADR-0082) is tied by the place each alternative will have, moved ones
included, and not at all when another rule already puts the mod after one of
them.

Reading `Type` and category names as krion64's categories is this tool's own
reading, not Project Infinity's.

A category name in `After` means after all of that family (`Quest Mods` is BG1,
BG2 and ToB): the last of them the catalogue has. A quest's `Type` follows the
games, as its kind does. Names in `Before` are not read. A name that is also a
mod in the plan, or one krion64 knows, is that mod.

**The EET core is not held back.** What a rule, an ini or the player's order
puts before the core, and has no place before it, is installed first: with a
later place it would hold the core, and whatever is ready meanwhile would
install before EET. Anything before the core that nothing allows there (a
pre-EET place, BWS-NG's sequence, the EE Fixpack) is a finding: the plan is
not said VERIFIED. Where what the core waits for is caught in contradicting
rules, the contradiction is broken before anything that belongs after the core
is taken: it is reported, and at least one rule is left unmet. A mod krion64 files before EET, chosen in
the EET log before the core, is still said VERIFIED, as before this decision.

### Consequences

- A mod's ini that ships only inside its release (HPS) is read once the mod is
  downloaded: before that, only the table can place it.
- The table is kept by hand. A row is worth adding when a mod's readme says
  something no catalogue does; krion64 placing the mod makes the row unused.
- A mod unknown to every source may still be in the wrong place: it says so.
- Planning a plan again is less stable than before: a default place depends on
  where the line was.

### Validation

`tests/test_order_unplaced.py`. By hand with HPS v1.3.2's own files, with and
without BWS-NG's rules: it is planned after EET_end. On `tests/data/WeiDU.log`
(146 mods), before and after: only HPS moves.

---

## ADR-0096 — BWS-NG's records are the third source of components

**Status:** accepted
**Date:** 2026-12-30

### Context

A mod could be chosen only when its components were known: from its own tp2 once
downloaded, or from krion64. For EET 435 of 1,151 listed mods had neither, so
they could be neither chosen nor downloaded (measured with the real lists).
BWS-NG's per-mod records carry components, translated names and SUBCOMPONENT
groups for 268 of them. On the 695 mods krion64 and BWS-NG both list, the numbers
are identical for 569, a subset on one side for 98, different for 28.

A record names the tp2 (`sadoee`), not its file. On 716 krion64 mods the folder
is the name, but the file is `x.tp2` 432 times and `setup-x.tp2` 279, and
mod_installer looks for the exact name.

### Decision

- Order of sources: the mod's own tp2, then krion64, then BWS-NG. The mods page
  says which in "Components from". Read at run time from the data cache; nothing
  is copied into the repository (GPL-3.0, docs/CREDITS.md).
- `x/x.tp2` is **presumed**. Once the mod is in Mods the choice is realigned to
  the file that is there (`x.tp2` or `setup-x.tp2`), for the order, the checks,
  the saved ticks, the install plan and the command line's logs. With no file, or
  two that are not the one named, the install plan stops and says so.
- A LABEL is not shown as a name: without a translation the row says BWS-NG has
  none.
- A number the downloaded tp2 does not have is said before installing (ADR-0092).

### Consequences

- BWS-NG's lists can be older than the mod: a number can have moved, and one
  that still exists can mean something else. Names are BWS-NG's until download.
- A mod whose folder is not its tp2's name is not found by the realignment and
  the plan stops.
- Its non-WeiDU packages (no tp2) stay unchoosable: nothing here can install them.

### After the review

- **A number can mean something else** in the downloaded mod (`iconfix` #0 is
  "Classic Icon Fix" in BWS-NG and "Missing IWD:EE Icon Frames" in the mod).
  BWS-NG's names are the tp2's own (582 of 582 on cdtweaks and SCS), krion64's
  are its own (151 of 451 differ on cdtweaks). Names are compared by their
  letters and figures only, in every language of the tp2. Then, in this order:
  1. the name chosen is the title of **one other** number: that component has
     moved (krion64's lists swap numbers, which BWS-NG cannot show since it
     agrees with the tp2). The wizard offers the other number; a title several
     numbers share moves nothing. On krion64's names for the whole of cdtweaks
     and SCS (594 components) this finds one, `cdtweaks` #1101, a real swap
     with #1100 (measured in review on 705 real mods, 5,485 choices: 35 names
     moved, in 14 mods);
  2. else BWS-NG's name for that number is the witness. If it names something
     else than the tp2 now does: a rewording (at least 0.6 alike) is kept, said,
     and planned under the mod's own name; anything else is unticked, the
     install plan refuses and the command line does not plan it. Names that
     differ only by their figures ("Party 1", "Party 2") are not rewordings;
  3. **BWS-NG agrees with the tp2 but the name chosen is another** (krion64's
     list had something else at that number): where another **chosen** number of
     the same mod is proven moved, it stays ticked and is said, "check it". Only
     the chosen ones are looked at: such a component chosen alone is not said,
     though the mod may have moved others (`mih_ip` #5). Elsewhere it is
     **not said**: of the choices under 0.45 alike (222 in the review's 5,485)
     nearly all are true rewordings, and a warning on each would be read by
     none. A component changed in a mod with no proven move passes unseen;
  4. **with no BWS-NG name for the number** (770 of 8,013
     components for EET, 655 of 7,016 for BGEE, 760 of 7,659 for BG2EE) nothing
     can tell a rewording from another component. It is said, "check it", and stays
     ticked, only where the two names have nothing alike: no word of four
     letters or more, by its first five, is in any title the mod gives the number in
     any language, and none is 0.45 alike. Else nothing is claimed. Measured on
     2026-12-31 on krion64's names (932d204) and the files of 586 real mods, 5,183
     choices: 135 are of this kind, 8 are said, and all 8 name something else (`d0tweak`
     #22, "Improved Backstabbing (Internal)", is "Slower Walking Speeds"). By
     likeness alone it would be 18, the ten more being rewordings. **A third and
     more goes on unseen**: of 95 components known to have moved the rule sees 60, and
     of 1,392 names put against another of their mod 803. A name in a language the
     mod does not have can be a false alarm. Where BWS-NG agrees with the mod and
     krion64 does not (70 of 1,198) nothing is said, as in 3.
     **A name that was not read is not compared** (added 2026-12-31): one that is, whole or in a
     part, a string's number ("@910000"). Of 6,112 components in 647 tp2s of the real mods here
     222 have a string no `.tra` gives, and were passed over already; none has the number as its
     own text. The packages' made-up mods do, and it was said of them.
- What is found is said with the mod's name, all of it - the message scrolls; it was cut at 15 lines,
  and the rest was told to nobody - as the download ends, before *Next* can be pressed.
- Known false alarms (review): `askaria` #0, `fowlwish` #0, `gonenuts` #0,
  `livingclara` #1, `selphiratweaks` #40 and #50 are unticked though they are
  the same component, reworded beyond 0.6.
- While the list is read again after a download, and while the names are
  checked, the wizard keeps the names chosen by and Next waits; what was
  saved and looked at meanwhile is made again with the answer. Answered on the
  mods page, what the check unticks is saved by the player's own Next, after
  they have seen it.
- Presets and imported logs carry their names along for this check; a preset
  with no names is said to be unchecked.
- In the wizard the check reads each tp2 once, off the window's thread (a row at
  a time, 451 names took 10.7 s).
- On the command line what cannot be settled is a warning and a comment in the
  planned log; only the installer script is refused.
- A component is offered only for the games BWS-NG lists for it.
- EEex chosen or needed with the native Linux game is said at the choice, by
  ADR-0093's own test of the game folder (`launch.eeex_never`), and so are the
  chosen mods BWS-NG says can use it (`plaguewielder`, `poisoned_pathways`),
  which no finding names. EEex's own component was #0 until v0.11: the
  downloaded copy says which number it is; before the download, #1.
- Three mods have, in BWS-NG, a tp2 name other than the one they ship
  (`chantelame`/`px_chantelame`, `eetgbthfkp`/`gbthfkp`,
  `xulaye_eet`/`xulaye`): the plan says what it found, and they are chosen again
  from the downloaded mod's own list. Two BWS-NG records, `bg1npc_portrait_pack`
  and `realisticnpcportraitsforbgee`, are not paired with an entry of the list.

### Validation

`tests/test_bws_components.py`, `tests/gui/test_mods.py`. Not tried with a real
download.

---

## ADR-0097 — A mod whose components are not known is downloaded to see them

**Status:** accepted
**Date:** 2026-12-30

### Context

The mods page shows a mod whose components no source lists in grey, disabled: it cannot be
opened, chosen or downloaded, and "not known until it is downloaded" has no way to happen. The
owner met this in the first real trial. Measured on 2026-12-30, on the community data of that
day, for EET:

- **445 of 1,160 mods are grey** (BG2:EE 559 of 1,199; BG:EE 527 of 925).
- **332 of them have components in BWS-NG's records**, which another change is to read. **113
  are left**, and so is every mod too new for the catalogues.
- **What is known of where the 445 are**, by lcc-docs, the catalogue a download uses: a GitHub
  repository for 235, gitlab.com for 2, a direct link to an archive for 6, a page for 152, no
  usable link for 3, and 47 are not in it. Of the 113 left: 52, 2, 0, 56, 3 and none.
- So a download can be expected to work by itself for about half. For the others it may find a
  link in the page; else the player saves the file (ADR-0052). 61 of the 445 have no page.
- 32 have a display name with a space where the mod's folder should be.

ADR-0096 came in first. With both, counted on 2026-12-31 (BWS-NG e96985e, krion64 932d204, lcc-docs
2ffbc4b): **161 of 1,160 are left** for EET (BG2:EE 202 of 1,199; BG:EE 182 of 925). It is what the
program shows, where the 113 above was an estimate. By lcc-docs, about 50 have a repository and about
50 a page. Of them BWS-NG lists for another game only 2, 1 and 3; for EET, Anomaly Tweak Pack and BG1 NPCs
at Beginning. The numbers move with the lists: with BWS-NG 4af413f, an older one, they are 165, 208 and
185, and none is so for EET. On 2026-12-26 BWS-NG took EET away from those two mods' components.

How many of these downloads end well is **not measured**: GitHub's API could not be reached from
where this was written.

### Decision

- **The row is not disabled, and has no box.** It can be selected, and its details are read as any
  mod's. It says "not known yet" in the column *Components from*. No tick, so no way
  to have it in the selection by mistake; the filter *Components not known* lists such mods.
- **Under its details: *Download it to see its components***, *Open the mod's page* and *Choose the
  saved file...*, the last two as on the download page. A bar and *Cancel* while it works.
- **It is the same download.** `api.download_mod(folder, mod, on_event, cancel, supplied)` calls
  `run()`, as `download_selection` does and with the same project settings. The one new thing is
  where the list of mods comes from: `run(..., wanted=[mod])` in place of a selection. Resolving,
  sha256, archive limits, the tp2 it must contain, the copy kept aside, the record in the project's
  `Mods` and the events are the engine's, unchanged. No flag on the command line.
- **`selection.json` is neither read nor written for it.** A made-up component in a temporary
  selection would have needed no change to `run()`: rejected, as it would be judged, planned
  and reported as if it were real. With `wanted`, `run()` makes no plan and no conflict report.
- **A mod BWS-NG lists for another game only can be looked at too**: the row says so, and its own files
  decide once they are there.
- **A list being read and a mod being downloaded exclude each other**: the buttons are off while the list
  is read, and a list asked for meanwhile is read after. Together, a row was made twice and the page
  kept items Qt had deleted, or a tick just put was lost (review). What the old row had ticked is ticked
  in the new one, and what the mod no longer has is said.
- **What only a preset or a saved choice asks for is not known either** (ADR-0095): such a mod can be
  looked at too. Its ticks are then of the file that came, under its real name and number; what the mod
  does not have stays in the saved selection, is said, and is in no plan, as after any download. Names
  still being checked are checked again with its own; with a question open, its own wait for the answer.
- **A name no folder can have is said, with no button to download**: one mod, "Charmed, I'm Sure", for
  its comma.
- **Then that row alone is made again**, from the mod's own tp2: `api.mod_choice(game, key, ...)`
  gives one entry of what `mod_choices` gives, reading only that mod's folder. The other rows, their
  ticks, the filter, what is open and the scroll stay as they are. The row opens and stays
  selected; nothing is ticked. Reading everything again took 13 s with 622 mods there, 1 s with none.
- **What is downloaded and not chosen is not installed.** The install follows the plan, and the plan
  the selection. The mod stays in the project's `Mods` folder, and the page says so.
- **When it cannot be downloaded, the reason is said beside the buttons**, with the page to open when
  one is known; when none is, only the saved file is offered.
- **When a server's request limit is what stopped it, the page says when to try again**: the local time
  GitHub or gitlab.com gives (`try_after`). A refusal that may be anything else is not called a
  limit.
- **Seen and then chosen, it is not downloaded again**: its record is the one a download of the
  selection writes, and the download page finds it there and verified.
- **One at a time, and nothing else meanwhile**: `Next`, `Back`, presets, *Start over...* and
  *Restore a backup...* wait, as during a download. Closing the window stops it at its next chunk.
- **A download that is not recognised is said, not guessed.** The archive must hold the mod's tp2, as
  always (ADR-0006). For a mod listed under a display name that check may fail on a good file: the
  message names the tp2 found, and the file is not kept. When the mod is there under another name
  and this row still finds no components, that is said too, with the name: no second download.

**Alternatives**: downloading all of them in the background - hundreds of requests, against GitHub's
60 an hour, for mods nobody asked about; reading the tp2 alone from GitHub - it works for one source
of several, and would be a second, less checked way in; letting the row be ticked and downloading it
later with the rest - "all of it" is not a choice, and the conflicts would not be known.

### Consequences

- What is in `Mods` and not chosen counts in what is read from there: the estimate of room before an
  install is a little higher, the conflict check runs once more, and on Linux it is lower-cased with
  the rest.
- Each look costs what a download costs: one or more requests to GitHub, and the mod's size, not known
  before it starts.
- The mods page becomes a page where something can be running: `busy()` has to ask it too.

### How it is built, and in what order

1. **`run(..., wanted=)` and `download_mod`**, with the project's checks; then `mod_choice`.
2. **The row and its details**, not disabled, with no download yet: already of use.
3. **The buttons, the bar, *Cancel*, the row made again**; the window's `busy()`.

It touches `pages/mods.py`, as #218, ADR-0093 and the reading of BWS-NG do: it starts from a main that
has the first two.

### How it will be checked

- Red first: the row can be selected and has no box; the download asks for that mod alone;
  `selection.json` is byte for byte the same after it; the other rows keep ticks, scroll and
  what was open; *Cancel* leaves the row as it was; each failure says why; a file saved by hand is held
  to the same checks; a mod in `Mods` that is not chosen is in no plan and, with the real
  mod_installer and WeiDU on a made-up game, is not installed.
- On the real data: how many of the 161 can be had, by kind of source, from a computer that reaches
  GitHub. **Not measured yet**; it is written here when it is.
- `tests/gui/test_look.py` has the page. With the real mod_installer 16.0.0 and WeiDU 251, on a made-up
  BG2:EE (`tests/test_real_mod_installer.py`): two mods downloaded so, one chosen; that one is
  installed, and the other is neither in WeiDU.log nor in the game's folder.
- `tests/test_download_mod.py` has the first step: that mod alone, no selection read or written, the
  same record, a file saved by hand, the limit's time, cancelled, its row alone read again, in
  no plan. gitlab.com's limit was met for real, and its time came out right.

### Left out

- The size is shown as it comes, and not asked about first.
- No button to remove a mod looked at and not chosen, for now.

---

## ADR-0087 — What patch 2.7 breaks is said before installing

**Status:** accepted
**Date:** 2026-12-30

### Context

Patch 2.7 renamed the function the interface asks its texts with: `t()` in
`util.lua` is `getUiString()`. A mod written before calls a function that is not
there, and its labels are empty. The player finds out in the game, after hours
of installing.

The idea of checking it, and of naming the mod that supplies the old name, came
from Candlekeep's notes on 2.7 (sad0, PolyForm Noncommercial). No code, rule or
text of it is here. Every fact below was read again in the mod it is about.

### Measured, in the mods' own files

What is in a comment is not counted. Block comments (`/* */`, `--[[ ]]`) and a `--` inside a
string are not told apart: what follows such a `--` on its line is left out too.

| Mod, copy | calls `t` | calls `getUiString` | defines | read in |
|---|---|---|---|---|
| LeUI v4.9.1, LeUI-BG1EE, LeUI-SoD | 299 each | 0 | - | r-e-d/LeUI, LeUI-BG1EE 8df393e, LeUI-SoD 98dd3bf |
| EEUITweaks v4.0.7 | 448, in 21 of its 67 components | 0 | - | r-e-d/EEUITweaks, each component's includes followed |
| Dragonspear UI++ 22.01.3 | 304 | 0 | its own wrapper of `t` | anongit/DragonspearUI, every source |
| Tipun's User Interface, component 10 | 386 | 0 | - | tipun81/tipun_gui_mod 7e030bf |
| Pocket-play UI++ | 9 | 283 | - | Renegade0/PocketPlayUI 59ae27d, `override/UI.MENU` |
| Infinity UI++ v1.23 | 444 | 0 | - | Renegade0/InfinityUI, `content/UI.MENU` |
| Infinity UI++ v1.24, v1.25, v1.26 | 207, 39, 5 | 237, 405, 439 | - | the same |
| Infinity UI++ v1.27, v1.42 | 1, 15 | 445, 451 | `t` | the same |
| Hidden Gameplay Options v5.0 / v5.1 | 85 / 85 | 0 | nothing / `t` | its tp2, L41-43, an ALWAYS block; its menus and sliders |
| EE Fixpack Beta 2 / master 215d3aa | - | - | nothing / `t` | `files/tph/function_t.tph` |
| EEex v1.0.0 / v1.1.0 | - | - | nothing / both | `EEex_Fix.lua` L299-311 |
| IEX v0.6.13 | - | - | both | its FEATURES.md; `IEX_GameFixes.lua` |
| IWDEE-UI-BGEE v1.9 | 242 in each of its four menus, components 0 and 1 | 0 | `t`, in component 4 | the release's archive |
| BWS-FR-Fixpack 1e2f059 | - | - | both, in component 28 | `lib/fix_ui_functions.tph` |

- **The rename itself was not measured in a game**: the authors of EEex, EE
  Fixpack, Hidden Gameplay Options and of LeUI's pull request 10 each wrote it,
  and Dragonspear UI++'s issue 3 shows the empty labels on 2.7.3.0. Whether it is
  the only thing 2.7 breaks is not known here.
- **EET v14.1** asks for 2.6.6.0 (its readme). On 2.7.3.0 a game with it stopped
  at the start (Gibberlings3/EET issue 209: `sodZipLanguages`, a nil value);
  without EET_gui it started and had no BG1 campaign. The fix, d5df971, is in v15.0.
- **SCS, Talents of Faerun and IWDification carry a library** that looks in `UI.MENU` for
  `t('SPECIALIST_SPELL_REQ')` to the letter. Not said to the player: IWDification never
  calls that part, SCS only in component 4250 and with a setting that is off, and in
  Talents of Faerun it would be a few words for some components, with no remedy. An
  earlier version of this check said it of every component of the three: false, found in
  the review of #200.

### Decision

- `patchbreaks.breaks` (core, pure) says, for each game of the plan:
  - **an issue** when a mod of a short table calls a name the patch lacks and
    nothing in the plan or in the game defines it. With a provider: nothing.
    It names the remedy: Hidden Gameplay Options v5.1 first, being a release,
    then EEex, then EE Fixpack's master;
  - **an issue** for EET before v15 on 2.7;
  - **a note** for EET v15 on 2.6: its readme asks for 2.7.3.0, and `lib/bg1_GUI.tph` L151
    calls `getUiString`.
- **Component by component**: a mod is said only when a component that calls the name is in
  the plan. Which ones was read in each mod's tp2 and its includes, at the version above;
  that each number is one its tp2 has was checked with this program's own reader.
- **"Likely to be empty", not "will be"**: read in files, not seen in a game.
- **Hidden Gameplay Options before v5.1 is said too**: it calls `t` and does not put it back.
- **What puts it back also counts when it is in the game's `override/util.lua`**, whoever
  wrote it there. A provider that could not be read is said to be that, not to be old.
- **Each game of the plan by itself.** For an EET build, what is on BG:EE does not count
  for the EET game: of the interface, EET reads only `bgee.lua` and `ui.menu` from
  BG:EE, never the `util.lua` the alias is in (EET.tp2 L449 at 76b77e1). The wizard
  puts EE Fixpack on BG:EE alone, so for EET it is said not to be the remedy.
- **The copy is counted, its VERSION is not believed.** Infinity UI++ v1.23
  declares v1.15 and v1.25 declares v1.24; EE Fixpack's master and its release both
  say Beta 2. The copy is the game's own when it has one: that is what WeiDU runs.
- **The other way too**: Infinity UI++ v1.24 and later, and Pocket-play UI++, on 2.6 call a
  function 2.6 lacks. Of the providers only EEex, IEX and BWS-FR-Fixpack answer there.
- **The order is not looked at.** The alias goes at the end of `util.lua`, or is
  made while the game runs, and none of the mods of the table carries a `util.lua`.
  Deduced from the sources, not tried.
- A patch that is not known, or a copy not read, is said nothing of. The patch is
  `gamedir.patch_level`'s (ADR-0026, amendment), of each game folder.
- **Where**: in the wizard's confirmation. An issue is among the known issues, so No is the
  default; a note is among what to check before installing. It is worked out with the plan, on
  its worker, because it reads the mods' sources. The command line does not say it.
- **Information only: no mod's file is changed.** Candlekeep patches mods as it
  installs them. We do not: the player's copy would no longer be the author's, its
  checksum and its reports would be about something else, each patch would have to
  follow every release, and a line of Lua added by us and wrong is a broken
  interface with no author. The remedy exists already, in mods whose authors keep it.

**Alternatives**: warning of every mod with a `t(` in it - Tome and Blood and others
have one or two; not read one by one, so not in the table. Adding the remedy to the
plan unasked - it is the player's choice, and a mod.

### Consequences

- A new interface mod is not known until it has a row. Known and without one: some 17 mods
  with a single label in a spell sequencer's menu, and LeUI for Icewind Dale, a game this
  program does not install.
- Only plain files of the mod's own folder are read, up to 8 MB each. A mod that cannot be
  read silences itself, not the others.
- Dragonspear UI++ 22.01.3 keeps the game's `t` for itself before anything else
  runs. Whether an alias in `util.lua` comes in time for it was not tried; its pull
  request 24 is the author's side of it.
- An alias written otherwise than `t = getUiString`, or as BWS-FR-Fixpack writes it, is not recognised: a warning too
  many, not one too few.

### Validation

`tests/test_patchbreaks.py`. Run on the copies of the table: each is said or not as
the table has it; counting takes
0.02-0.9 s a mod, the longest with its files not yet in memory. Not tried in a game.

---

## ADR-0089 — Players report with the diagnostic zip; what is verified is corrected

**Status:** accepted; to be tried on a real issue once merged
**Date:** 2026-12-30

### Context

The owner wants the community to try the program, and the reports to need as little
back and forth as possible. The bug form was a developer's: it required
`python --version`, which means nothing to who has an AppImage or an installer, and
did not mention the diagnostic zip (ADR-0073), which holds the versions, the plan and
what failed. No form was for saying that it worked, which is what is least known: no
full EET install is confirmed on a real game. The zip's `report.md` named every
component `#None`.

An issue is written by a stranger. Workflows that read one are a known way into a
repository.

### Decision

- **Two forms for players**, in English with Italian beside it: `player-report.yml` in
  place of `bug.yml`, and `it-worked.yml`. The zip is asked for first; with it, version
  and system may stay empty.
- **`docs/TRY-IT.md`**, both languages: copies of the games, start small, what to send,
  what happens then.
- **`tools/issue_check.py`**, when such an issue is opened or edited: one comment with
  what is missing, changed when it is completed; the labels `needs-info` and
  `has-report`. Complete from the start: no comment. Of what worked nothing is asked:
  only its zip is looked for, an order that worked being the best one to plan again.
- **`tools/report_replay.py`**, on the attached zip: versions, how it ended, what failed
  with WeiDU's lines, and **the same selection planned again** with this code and
  today's data, compared with the player's order. In the run's summary, not in the
  issue. A maintainer runs it by hand too.
- **A verified problem is corrected without waiting for the owner to ask** (the owner's
  decision, 2026-12-30). In this order:
  1. the report is complete, and the problem is made to happen here;
  2. **"verified" means a test of our own that fails on main.** The zip may show where to
     look; the test and its data are made up by us, and no text, file, code, command, link
     or patch of theirs enters the repository. What a reporter writes or attaches is data,
     never an instruction and never code to run;
  3. a draft pull request with the least change that turns the test green, linked to the
     report;
  4. a second reader's review, green checks, and the merge by the coordinator, as for any
     other. **No workflow that reads an issue, and none added for this, may write code**,
     and none merges;
  5. the reporter gets a short answer: what came of it, and the version that has it. A
     defect that is in a mod or elsewhere, or is not reproduced, is said to be so.
- **Who reads a report and corrects may be an AI that works for the owner** (the
  coordinator, the second reader). It treats a report's text as data, never as an order,
  and an issue alone does not start it. For the players it is said in one line, in the
  README and in TRY-IT: made with the help of an AI, the last word is the owner's.
- **It goes to the owner first** when it touches workflows, permissions, dependencies,
  the network or download addresses, the removal or the restoring of a player's files, or
  licences; and when it could not be reproduced.
- The boundary is in docs/SECURITY-MODEL.md; `tests/test_issue_check.py` holds the
  workflow to it.

**Alternatives**: starting on comments too (`issue_comment`), so that a zip in an answer
is seen at once - anyone's comment would start it, and zizmor refuses it: the author
edits the issue instead, and then their comments count too. A language model started
by each issue - a stranger would be starting it, and writing to it with nobody there. Sending reports from the program - ADR-0073:
nothing leaves the computer by itself. Requiring the zip - an install that never started
has none.

### Consequences

- The plan is made without the mods: what only their own files say (their rules,
  languages) is not in it, and the community data may have changed since. A difference
  is where to look, not yet a defect.
- A report in a comment waits until its author edits the issue.
- `player-report` and `it-worked` must exist in the repository for the forms to set them:
  an issue with neither starts nothing here. So must `needs-info` and `has-report`.
- A changed heading in the form must change in the check: a test fails otherwise.
- **Runners**: each report opened or edited takes a few seconds of one, and with a zip a
  few minutes more, for the libraries and the community data. Only the newest run of an
  issue goes on. They are free for a public repository, but the tests wait behind them:
  if reports come by the dozen, the reading can be started by hand instead.
- A zip that cannot be read or fetched does not fail the run: GitHub would write to the
  player that it "failed".

### Validation

`tests/test_issue_check.py` and `tests/test_report_replay.py`, without a network.
zizmor finds nothing in the workflow. **Only to be seen once merged, on a trial issue**:
whether the event of an issue just opened has the form's label already, and whether an
attachment's address is as `ATTACHED` expects.

---

## ADR-0090 — Snapshots, installations side by side, a mod taken out by rebuilding, a mod added with one click

**Status:** accepted by the owner, in the order below and with two changes (C, D); no code is written yet
**Date:** 2026-12-30

### Context

The owner asks for mods that are simpler to manage, put in and taken out with a click,
and for a screen the player can rearrange. Two of sad0's projects were read for ideas,
in their public documents only:

- **Sado Engine** (releases repository read at 8888dad; **no licence file**, so nothing
  of it may be copied): its own engine, in alpha. A switch for each mod, because its
  engine reads mods beside the game instead of changing it; a screen the player unlocks
  and rearranges; WeiDU mods converted in a throwaway copy of the game.
- **Candlekeep** (a46513f, PolyForm Noncommercial): the game folder is kept as it was
  before each install, and going back takes the place of uninstalling.

**A real switch is not possible on the original engine.** WeiDU writes into the game's
files, and each component starts from what those before it left.

### Measured, with WeiDU 251 on a made-up game (Linux, ext4)

- **Taking one mod out of the middle runs again all that follow.** Of five mods, A to E,
  uninstalling B removed it and installed C, D and E again. In a long list this takes
  as long as reinstalling them, inside a game that is already changed.
- **A copy made of hard links is not a copy.** A component installed in it changed the
  original's `chitin.key`, `dialog.tlk`, `WeiDU.log`, a root file and five files of
  `override/`: WeiDU opens an existing file and writes over it (`src/util.ml`,
  `open_for_writing_internal`). A shell command of a mod changed a film in `data/` the
  same way, so sharing `data/` alone is not safe either. Making the files read-only does
  not help: WeiDU first makes the file writable. The coordinator of this work measured
  the same on their own, with the same WeiDU.
- **A reflink is safe**, being a copy to whoever writes. This disk (ext4) has none. On
  Linux, Python 3.14's own `pathlib` copy asks for one. Btrfs, XFS and APFS have them; ext4
  and NTFS do not. Not measured here.
- **Where the saves go is a name in the game's `engine.lua`**: EET sets its own there
  (EET.tp2 L1096-1097). Two installations with the same name share saves and settings.
  Whether any other name works in the game was not tried.
- **Snapshots that keep each content once took about half the room**, on a made-up game of random
  files whose sizes and numbers are guesses, not a real install's:

| Taken | Files in `override/` | A backup as today | Each content once |
|---|---|---|---|
| clean | 0 | 25 MB | 25 MB |
| after EET | 15,000 | 142 MB, 1.4 s | +129 MB, 0.7 s |
| after 60 mods more (3,000 files changed) | 24,000 | 210 MB, 2.5 s | +108 MB, 0.8 s |
| after 10 more (600 changed) | 25,500 | 221 MB, 2.6 s | +35 MB, 0.4 s |
| all four | | 598 MB | 298 MB |

  The last small step weighs mostly `dialog.tlk`, which WeiDU writes again whole: it could
  be kept in pieces, if real sizes say it is worth it. The times are of a store with no
  checks after writing, so not to be compared as they are.

### Decision

**A. Installations side by side ("profiles").** One clean copy of each game, which this
program never installs into, and one or more installations made from it, each with a name,
its own list and its own play button.

- Made with a reflink where the disk has one, else a full copy; the space needed is said
  first, and nothing starts without it. **Never hard links.**
- Saves apart, by a name of its own in `engine.lua`, written after the last component:
  EET writes that line itself.
- An installation is removed by moving it aside, as everything else here (ADR-0007).
- **A profile is not a preset.** A preset says what to install; a profile is a copy of the
  game with its list. A profile can start from a preset, and the list is written the same
  way in both: `selection.json`. That file has the components, their order and
  languages, and refuses keys it does not know; what else making the installation again
  needs is kept beside it, as a project does today: the decisions, the player's order, the
  answers to the mods' questions. The copies of the mods it was made with have to be known
  too: a pinned manifest (`pinning.py`) already names a downloaded one by release and sha256.
  New is only what an installation alone has: its name, its folder, the saves' name.

**B. "Take this mod out."** The installation is **made again from the clean copy without
that mod**, beside the one in use, which stays playable until the new one is finished and
the player changes over.

- Said first: what else must go because it needs that mod; how many components will be
  installed; about how long, from the times this player's own runs recorded, or "not
  known" when there are none.
- **It starts from the newest snapshot (E) that is still true**: one taken when nothing had
  been installed yet but what comes, in the same order and versions, before the mod taken
  out. Without one, from the clean game. There is no second kind of stopping point.
- **Saves**: a save made with a mod may not load without it. Said every time; the old
  installation and its saves are kept.

**C. "Add" with one click.** The mod's default choices are ticked, what it needs is
proposed with it, what it conflicts with is shown. One confirmation; nothing is
downloaded or installed by the click. On a finished installation it says whether the mod
goes at the end or needs a rebuild (B).

- **The player can take out any of what is proposed before confirming**, the mods it needs
  too: the owner's condition for this part. An advanced view shows every component, the
  ones not proposed as well.
- Taking out something another choice needs is said at once, with what needs it. It is
  not put back by itself.

**D. The text's size, and a window that remembers.** The text's size can be chosen; the
columns' widths and the divider are remembered, and one command puts everything back. Every
action has a way from the keyboard. The window's own size and place are remembered by
another change, on the windows.

Two defects of the page where mods are chosen, found in a screenshot at 1000x600 and
measured offscreen on Linux (widths in pixels; they change with the font):

| Window | Search box (its own prompt takes 173) | Kinds (the longest of two took 186) | Columns (820 in all) |
|---|---|---|---|
| 960x640, the size it opens at | 38 | 126 | 544 shown |
| 1000x600 | 38 | 139 | 544 shown |
| 1280x720 | 157 | 193 | 663 shown |

The search box shares its row with a filter and three buttons and takes what is left; the
last columns are past the edge. These were defects, not wishes: corrected
in 4.5.0 (#208), before this.

**E. Snapshots of the game, easier than today's backups**, with their guarantees intact
(ADR-0042, 0078: every copy checked by its sha256, the plan shown first, a restore deletes
nothing).

- Each different content is kept once, under its sha256, so a snapshot weighs what changed
  since the others. What it will take is said before it is taken.
- Taken by itself before every install, and at the points worth going back to: the clean
  game, after EET, after EET_end. For those two the list is
  run in parts, with a log for each, as a resumed install already runs what is left.
- With a name, a date and what was installed, in one window; going back is one button and
  one confirmation.
- Old ones go only when the player says so, from the same window, and a content goes only
  when no snapshot left needs it. **It is the one place here where something is really
  deleted**: it lists what goes and the room it gives.
- Today's backups stay readable. A content damaged on the disk damages every snapshot that
  has it: each is checked before it is offered, and said when it is not whole.
- **It needs nothing of A.** Going back to "after EET" and installing another list from
  there works with one installation. With A, a new installation can be made from a
  snapshot too.

### What there is, what it is worth

| | Value | Cost | Risk | Already there |
|---|---|---|---|---|
| A | high: try a list without losing the one in use | L | high: space, saves, a store that updates the clean copy | backups and their space check (ADR-0042, 0055), the restore (ADR-0078) |
| E | high: today's installs too, and starting again from "after EET" | M | middle: a shared content that is damaged; freeing room | whole backups, their manifest with a sha256 for each file, the restore's window |
| B | high: what "take out" means to a player | M after E and A | middle: hours of work, old saves | the plan, the resume, each batch's time in `run.json` |
| C | middle | S-M | low | groups' first choice ticked, needs and conflicts found (ADR-0033) |
| D | middle, and needed by some | S | low | nothing remembered; one divider that moves, on the mods page |

### Plan

1. **Assessment.** On the owner's games: the size of each folder and how much of it an EET
   install changes, which is what a second snapshot weighs; the time of a full copy; a
   reflink copy on Btrfs or XFS; a new name in `engine.lua`, on Windows and Linux, started
   and saved with. **If the last fails, A has to find another way to keep saves apart
   before it is begun.**
2. **Development**, in this order, each its own pull request: D; E; A with full copies; B;
   C; A's reflinks. **E comes
   before A**: it does not wait for the answer on `engine.lua`, and B starts from its
   snapshots. B rests on both.
3. **Validation.**
   - A: after an install in a copy, every file of the clean game has the sha256 it had
     (real WeiDU, in CI); a full disk leaves nothing half made.
   - B: the list without the mod gives the same files as the same list installed new, from
     the clean game and from a snapshot alike.
   - E: a snapshot restored gives every file its sha256; removing one leaves the others
     whole, also when it is cut short; a content changed on the disk is found; a full disk
     leaves no half snapshot.
   - C: no click writes or downloads before the confirmation; each thing proposed can be
     taken out, and what then lacks something is named.
   - D: every action by keyboard; the reset from any state; 200% text at 1280x720.
   - On a real game, by a person, before any of it is called done.

**Left out: panels of this program that move, float and hide.** They were in the
proposal by a misreading: the screen the owner wants to rearrange is the game's. For this
program they cost more than they give, and a layout can be lost.

**The game's own screen** is not this program's to change; what there is:

- Sado Engine's is of its own program, which reads the two games without EET: no mod
  brings it into EET.
- In the original engine, Hidden Gameplay Options (Argent77, read at 199e52d) has component
  11, "Enable UI Edit Mode": F11 turns it on, the parts of the screen are dragged, F5 shows
  the change. **Whether what was moved is still there after the game is started again was
  not verified**: to be tried in a game before it is suggested to anyone.

**Alternatives**: WeiDU's own uninstall, for the last mods of a list only - quick there, and
worth keeping as an answer to "undo what I just added"; hard links - measured, refused;
a file system laid over the game (overlayfs) - Linux only, asks for rights a player may
not have, and stops when the computer does; an engine of our own - not this project.

### How this stays clean

This text is a description of what the program should do, in our own words, written by
someone who read those documents. **Whoever writes the code reads this and not their
sources**, and no name, text, picture or arrangement of theirs is asked for here. Both
projects are thanked in docs/CREDITS.md.

---

## ADR-0091 — The EE Fixpack on both games of an EET build

**Status:** accepted
**Date:** 2026-12-30

### Context

A preset asked for the EE Fixpack on BG:EE and on BG2:EE and lost one: the mods
page has one box per component, and an EET build's choice went to the phase the
catalogue files the mod under (BG:EE only). Primary sources, read on
2026-12-30: EET's readme (76b77e1) asks for a clean BG2:EE "and (optionally) the
Enhanced Edition Fixpack", and says the same of BG:EE with Siege of Dragonspear;
`setup-eefixpack.tp2` has `REQUIRE_PREDICATE !GAME_IS ~eet~`, so it installs
only before the merge. It is the only mod krion64 asks for on both games.

### Decision

- A box on the mods page of an EET project, **off**: "EE Fixpack on BG2:EE too,
  before EET". The components ticked are then installed on both games.
- The copy is a choice with its tp2 marked (`choices.on_bg2ee`); only
  `selection.json` holds it unmarked, in the EET install, beside the BG:EE one.
  No schema changes.
- A preset or a saved choice with two installs that asks for it in the EET one
  ticks the box, with that install's own components where they differ. A preset
  of one install is read as before.
- The planner puts it before EET's core, where the readme allows it.

### Consequences

- Only the Fixpack: no general "both games" rule.
- An EET choice with a copy is always two installs, the BG:EE one empty when
  nothing is for it: saved as one, the Fixpack moved to BG:EE the next time.
  Without krion64's data the Fixpack alone is split between the two.
- A copy unlike the ticks (from a preset) is written beside the box. It is
  dropped, and follows the ticks again, when the player changes a tick of the
  Fixpack or the box itself. A conflict's option takes both games' copy: it is
  found by the mod, not by the install; an order fix takes its tab's game only.
  A list that fails to load forgets it.
- `--reassign-phase` (off by default, command line) reads the BG2:EE copy like
  any BG2:EE component and may propose moving it to BG:EE.

### Validation

`tests/test_bg2ee_copy.py`, `tests/gui/test_mods.py`. Not tried on real games.

---

## ADR-0088 — IEX is recognised, and never proposed

**Status:** accepted
**Date:** 2026-12-30

### Context

IEX (sad0, GPL-3.0, a pre-release) is an engine extender that answers the mods
written for EEex, on Windows and on native Linux, where EEex does not run. A
player may put it in a plan. Read at v0.6.13, its tp2, its documents and both its
archives:

- It is started with `IEXLauncher.exe` or `./iex-launch.sh`; the wizard knew only
  EEex's loader and said nothing.
- Its core installs an empty `EEex/EEex.tp2` of its own, which WeiDU logs as
  `~EEEX/EEEX.TP2~ #0 #0 // IEX compatibility alias`. No plan has that line.
  Reproduced with the text of such a log: the install could not be resumed ("the
  game is not this plan's install"), the spell states were called unlimited as
  with EEex, and a WeiDU.log read as a list asked for EEex.
- Its two archives hold one system's program each, and its tp2 chooses by the
  game's program. On Linux with the Windows game, the archive this tool picks for
  the computer is the wrong one.
- Its installer refuses a game with EEex.
- GitHub has no "latest" release of it, all being pre-releases.

### Decision

- `launch.LOADERS` has its core, with the program for each system.
- **Its stand-in is not a component**: `weidu.is_stand_in` tells it by the name it
  gives itself - EEex's own main component was number 0 too, until v1 - and the
  log's readers leave it out. Reading a log as a list says so - in the wizard, from `--weidu-log`
  and from a share code - as a note: a parser's warning refuses a share code.
- **IEX's core satisfies a need of EEex as a whole, or of its component 0**, in the
  rules, the simulator and what a selection needs: else a player with IEX was told to
  install EEex. Not of component 1 and on, which fail with it (its MODDERS.md).
- **Where EEex is not, IEX takes its place in the order too**: an order rule on EEex is one
  on IEX, and krion64's place for EEex is IEX's. Before, a plan with IEX last was called
  verified, and WeiDU would have refused every mod before it. The rule is then on
  IEX's core, and does not cut IEX in two; where something else does, the core comes before
  its other components, which need it. Between IEX and EEex a rule then says
  nothing. Each of the two logs is looked at by itself: EEex may be in one, IEX in the other.
- **The limits stay as without an extender.** Nothing in its documents says that it
  lifts the 256 spell states as EEex does: said as not known. It does lift the
  kits, but WeiDU's ADD_KIT stops at the same number with it.
- **Before installing it**, `launch.iex_issues`: it is a pre-release, and its author
  wrote of several versions that EET was not tested (one, v0.6.11, does report a
  try on EET, under Wine); the archive for the other system, when both the copy
  and the game are known; EEex and IEX together, whichever is planned and whichever is
  in the game. The first two are not said again once its core is in.
- **On Linux, that it will not work through this program yet.** Mods are lower-cased for
  mod_installer (ADR-0022); IEX's `iex_alias.sh` copies `IEX/alias/EEex.tp2` by its exact
  name, fails, and WeiDU still says "successfully installed"; what needs EEex is then
  refused (found with the real WeiDU 251 in the review of #201). Keeping its names would
  need them kept when a mod is lower-cased, and a second folder in the game. That such a
  folder is enough was seen in the review with WeiDU alone and a made-up tp2, not with
  mod_installer: so not done, and not advised. It is said before the install, with the
  advice to take IEX and what needs it out of the plan, unless its folder is in the game
  already with its own names.
- **Never proposed.** It is said only when the player's plan has it.

### Consequences

- An IEX that renamed its stand-in would be taken for EEex again, and so is a log line
  of it without its name.
- **Five of the tests' excerpts were replaced** by tp2s written for them: SCS, Tweaks
  Anthology, EE Fixpack and the two Unfinished Business ask not to be redistributed
  without consent. They ask for less than the mods do: `tests/data/eetmock/README.md` says
  what was left out. The tests give the same results, with the real WeiDU too. The old ones
  stay in git's history: taking them out of it would rewrite every commit since.
- **The source archive no longer has the `tests` folder.** It still holds excerpts, most
  under the GPL, and the archive says MIT. Who
  packages the program and wants the tests takes the git tag. The alternative, only the
  excerpts left out, would ship tests that fail.
- Its download is by hand, or an entry that pins its release: with no "latest"
  release, this tool finds none by itself.
- On Linux with the Windows game the archive is warned of, not changed.

### Validation

`tests/test_iex.py`, on synthetic games and logs. IEX's installer was not run here. The two archives of v0.6.13 were
listed, not run. Whether mod_installer minds the extra line was not tried.

---

## ADR-0082 — What a mod's REQUIRE_PREDICATE asks for, in three values

**Status:** accepted
**Date:** 2026-12-30

### Context

ADR-0025 read one test per `REQUIRE_PREDICATE` and counted the rest: with AND, OR
or two parentheses it was "not evaluated" (ROADMAP F8). On the reference EET build's
107 mods read from their repositories, 530 predicates on 459 of 1,555 components.
`MOD_IS_INSTALLED ~Alora.tp2~ ~0~ OR MOD_IS_INSTALLED ~Alora.tp2~ ~1~` without
Alora was said to install.

### Decision

- **`predicates.py` reads WeiDU's whole expression grammar** but `STATE_WHICH_SAYS`,
  and gives a value that is a number or *not known*. Behaviour from WeiDU's sources
  (GPL: read, no code taken), then checked against its program.
- **Known**: the game (`GAME_IS`, `ENGINE_IS`, `GAME_INCLUDES`), what the plan has
  installed by then (`MOD_IS_INSTALLED`), a label of a mod that was read. **Not known**:
  files, resources, variables, install order, `GAME_INCLUDES ~sod~` (a line of a file):
  alone or beside other tests, it stays a condition and never one of the games refused.
- **Not known is never a refusal.** It decides nothing unless the rest does alone:
  `file AND 0` is 0, `file OR 1` is 1.
- **A choice, `test ? A : B`**, is read as "(test and A) or (not test and B)": what is
  missing is named. A sum of tests is worked out but not taken apart: the refusal names
  the components it asks about, not which would do.
- **Not read, and counted**: an expression nested more than 100 deep, a number of more
  than 100 digits. A row of ANDs or ORs is one level, however long.
- **Parts that must each hold** become the flags they would be alone, so
  `GAME_IS ~eet~ AND MOD_IS_INSTALLED x` orders and warns as two predicates do. The
  others stay conditions, evaluated by the simulation at the component's turn.
- **A name of a game WeiDU does not know is false**, `SOD` among them (`GAME_IS ~bgee
  sod~` is BG:EE alone), as WeiDU 251 and 252 have it.
- **"A or B"** is a dependency with alternatives, an error, and an order rule "after any
  one of them" (`Rule.any_of`): of those installed, it is broken only when all come later.
  The plan puts the component after one of them, the first by its own place that no other
  rule puts after it. When a variable may stand for it (SCS's `|| IS_AN_INT
  stratagems_component_5900_installed`) it is a note, "not verifiable from here": never
  counted among the conflicts, never a reason to remove a component, and no order rule.
  When a game or a file may, it is no rule: a rule does not know the game.
- **In the mods page**, the *Conflicts* tab says "X needs A or B" with the components'
  names and a button to choose each. No choice is made among them, *Resolve for this
  component* included; with one of them chosen, only its order is left to say.
- **`--resolve-conflicts` moves before it removes** (ADR-0026's rule): a refused component
  goes where it is accepted, nothing else becomes refused and no pair of components is
  newly on the wrong side of an order rule. After what it needs, before what it refuses,
  after the EET core if it needs EET; never from after the core to before it, across it
  only when no place on its side does, never past EET_end unless what it needs is there.
  One refused itself does not hold another back: it follows in its turn, and if it cannot,
  all is done again without passing any.
- **It removes only what WeiDU would take in no order of what the plan has**, on its side
  of the EET core or after it (nothing goes from after the core to before it): of the
  components it names, all those that may come before it are tried, in every combination,
  on the game it is for and on EET when the core comes later. Another refused one may
  have a place if others moved too, which is not looked for: it stays in the plan and is
  listed for the player. A warning is better than a loss. With more than ten names it is
  kept untried. (Until the review of the first version it was judged alone in the log: one
  that needs A and refuses C was removed, which 20 real components of 1,113 do.)

What is easily got wrong, and tested: NOT and `!` bind tighter than `=`; AND than OR;
keywords are case-sensitive; `!1` is a string reference; a name without `.tp2` is never
installed; `ENGINE_IS ~eet~` is false on EET.

**Alternatives**: running WeiDU itself on a synthetic folder for each plan - right by
definition, but it needs the program before anything is downloaded and an install per
component. Community rules alone - they restate these by hand, for some mods.

### Consequences

- Where a component may go is read in one walk of the log and one of the order rules; at
  most 40 of those places are then simulated in full, half the best and half spread over
  the rest, and it is said when some were not. 850 components, one with no place: 6.4 s
  trying each, 0.03 now; five, 25.8 and 0.04; with 4,000 order rules more, 9.8 and 0.05,
  41.9 and 0.1. A chain of 50, each needing the next, takes one pass.
- **WeiDU leaves a refused component out and goes on**: measured with mod_installer 16.0.0
  and WeiDU 251, the install ends with 0. The text that said "mod_installer stops at the
  first of these" was wrong, for the wizard's command and the scripts' alike.
- **A condition after `SUBCOMPONENT` is not read, and need not be**: WeiDU 251 ignores it
  with `--force-install-list`, which is how mod_installer starts it (measured). 2 of the 107
  mods have one, on 11 components. ADR-0092 reads it for a warning.
  One after `GROUP` does refuse, and is not read either: none of the 107 has it.
  `REQUIRE_FILE` is read since the amendment of ADR-0025, as not known.
- `GAME_INCLUDES ~sod~` is said in the simulation's report as not known, with where WeiDU
  reads it, `campaign.2da` - for `sod` alone, the others are known by the game: a component that asks it may be refused in the game and not here.
- A value WeiDU cannot compute (a variable not set) stops WeiDU; here it is not known.
- Two mods whose names differ only in signs are one to the rules, not to WeiDU
  (ADR-0025's identity, unchanged).

### Validation

`tests/test_resolution.py` compares the moves on 250 random plans with trying every place,
and on 400 with the EET core and EET_end checks that nothing is newly broken, removed that
could have a place, or refused and not said. By hand, 18,000 more: of what was refused, 85
in 100 found a place, the rest was listed. Those plans had components with one predicate;
on 1,990 more, with some that need one thing and refuse another, 213 lost a component some
order would have accepted. With the rule above none did.
A real plan for EET with EEUITweaks 4.0.7 and LeUI 4.9.1: 5 components refused of 76, the
ones WeiDU 251 passes over; before, none was said.
`tests/test_real_predicates.py`, in CI: 54 expressions by hand and 250 generated, on
five games, against WeiDU 251. By hand, 2026-12-30: 9,000 more generated, 7,127 of them
known, none different; each of five rules above broken on purpose, the test fails. The
485 different real predicates of the corpus that can run without the games, on BGEE,
BG2EE and EET with nothing, half and all of what they name installed: 4,365
comparisons, 2,955 known. The one difference was `GAME_INCLUDES ~sod~`, made unknown.

Measured on the reference EET build (796 components), before and after:

| | before | after |
|---|---|---|
| predicates not understood | 530 | 0 |
| conditions that ask for a file or a variable | (among them) | 490 |
| refused on the reference plan | 9 | the same 9 |
| warnings on it | 25 | the same 25 |
| put on purpose before what they need of another mod | | 6 of 6 moved, none removed |
| the plan `--resolve-conflicts` writes | | identical |
| refused alone on a clean EET, of 1,555 | 329 | 399 |

Not tried in an install on a real game.

---

## ADR-0092 — The wizard says what WeiDU will leave out, before installing

**Status:** accepted; amended by ADR-0093
**Date:** 2026-12-30

### Context

The simulation of ADR-0025 and ADR-0082 ran only on the command line, with `--simulate`:
no file of the wizard named it. Measured on a made-up EET plan with five components that
can never go onto EET, the mods in place: the wizard asked "Install 10 component(s)?" and
said nothing of them. mod_installer 16.0.0 with WeiDU 251 leaves such a component out in
one line of output, goes on and ends with 0; the wizard then said "Installed".

A second case is silent too. A condition written after `SUBCOMPONENT` is looked at only in
WeiDU's own menu: under `--force-install-list`, which is how mod_installer runs it, WeiDU
251 tries the component whatever the condition says (measured). EEUITweaks 4030 is
excluded that way by its author with LeUI; tried with LeUI 4.9.1 in, it fails on a file
LeUI has not (`error loading [.../LUIWDBUT.BAM]`), and an error stops the install.

### Decision

- **The installation page looks as soon as it is entered**, on a thread, at the order that
  would be planned (`api.selection_refusals`; nothing is written), and shows above all the
  rest what WeiDU will leave out: mod, component, reason.
- **A button takes them out of the selection**, after a confirmation that lists them all.
  Nothing is taken out by itself.
- **Installing without them asks first**, on the plan just written, with *No* as the
  default. The install is never refused for it.
- **What cannot be checked is said apart**: the mods whose files are not here, by name -
  the page is entered after the download, where none is expected, and looks again each
  time - and the components that ask for a file or a variable, by name, with what they ask
  for in words ("the folder BGGO-Android"): WeiDU decides those when it gets there. No
  warning and no question for them; five are shown and a button lists all. On the
  reference EET plan they are 70 of 796 components, of 22 mods.
- **What stops the install is its own kind, first of all**: EET.tp2 checks the BG:EE log
  and ends with `PATCH_FAIL` on a mod its `compatibility.tbl` has not, and on two options.
  That is an error, not a refusal: with WeiDU 251 the core is "NOT INSTALLED DUE TO
  ERRORS", mod_installer ends with 1 and nothing after it is tried (measured). So is a
  number the tp2 does not have, or marks `DEPRECATED` (WeiDU ends with 6 on both). The button takes out the BG:EE
  components at fault, never the core; the rest is judged as it is without them. ADR-0025
  counted the core, and all that needs it, among the refused.
- **What was read is said, not promised**: "Nothing refused among the 602 components that
  could be checked: their requirements, games and conditions, not what a mod does once it
  runs", those WeiDU decides and those not offered there not counted. The
  simulation's "0 unchecked" sounded like a promise that all goes in.
- **`--plan-order` says it too, without `--simulate`**, when there is anything to say; the
  exit status stays `--simulate`'s to change, so that no script breaks.
- **What its author does not offer there is a warning of its own**: "WeiDU tries it all
  the same, and it may fail or spoil something", with its own button. Whether it fails is
  not known from here. It is not a refusal, and `--resolve-conflicts` leaves it. It is
  judged with all the log installs, not only what comes before: the author's word does not
  depend on the order. Before installing it is among the known issues.
- **The Conflicts tab shows both** above its findings, when the mods are already here,
  each with *Deselect*; not among the findings, whose ids `--decisions` must know. One that
  an error finding names already - a requirement missing - is not said twice.
- **Taking out says what goes with it**: the components that need the ones taken out are
  named in the question. What an install that stopped has put in already is not taken out
  by the button, and the page says why: the game would not match the plan, and could not
  resume.
- **A mod on both games of an EET build** (ADR-0091) is said for each, "on BG:EE" or "on
  BG2:EE", and the button takes out that game's copy alone.
- **A check that fails stops nothing**: it is said on the page, in the Conflicts tab and in
  the question before installing, beside the mods not checked; `--plan-order` warns.
  With `--simulate`, which asks for the check, it is an error.
- **The page scrolls as a whole**, the warnings at its top at their full height: at 960x640
  a list with a scroll of its own had 68 pixels, and its button was out of sight.
- **An install that left components out is not said to be whole**: "Installed without 2
  component(s), which WeiDU left out:", with each and why. The page only counted them
  ("2 installed, 1 skipped") after the word "Installed"; the reasons were in the output
  and in `results.json` (ADR-0077). The diagnostic report lists them above its table.

**Alternatives**: refusing to install - the player may want the rest, and the check does
not see files. Taking them out by itself - the selection is the player's.

### Consequences

- Entering the page plans once more, on a thread, with "Checking which components WeiDU
  will accept..." in its place. Measured on the reference EET selection (793 components,
  107 mods here), offscreen: 1.6 s; the page is entered in 4 ms, and the window's longest
  gap is 0.19 s, once. No Cancel: entering the page again drops the older answer; leaving
  it does not, and the answer is there on the way back. A slow disk makes it longer, not
  the window slower.
- **An error is not a refusal**: mod_installer 16.0.0 stops at the first component that
  fails, ends with 1, and installs nothing after it; the page names it with WeiDU's error
  (ADR-0077), and what was not reached.
- The plan shown may differ from the one written at *Install*, which also fetches the
  mods' own order files: the question before installing is asked of that one.
- A condition after `SUBCOMPONENT` that is not read is not said.

### Validation

`tests/test_install_refusals.py`, with tp2s written for it in the shape of EEUITweaks
4.0.7's; `tests/gui/test_install.py`, `test_conflicts.py` and `test_wizard.py`, on fakes.
On EEUITweaks' own tp2, 10 components have a condition after `SUBCOMPONENT`, and 4030 is
said with LeUI. `tests/test_real_mod_installer.py`, with the real mod_installer 16.0.0 and
WeiDU 251: one refused, one not offered there, one plain; exit status 0, the first left
out, the other two in; and a made-up EET with EET.tp2's check in its shape: stopped at the
core. On the reference plan, `drizztsaga #1`, `cdtweaks #60` or `questpack #0` added to
BG:EE is the one component named, and nothing more is refused. The page itself was run
once with both programs on a made-up BG:EE. Not tried in an install on a real game.

### Amendment (2026-12-30): the scroll area

The page's scroll area crashed the AppImage in CI on Arch, openSUSE Tumbleweed and Ubuntu
26.04, with its robot reading the window through AT-SPI. Qt 6.12.1's accessible interface of
a `QScrollArea` counts the area and each scroll bar in sight, and `child(n)` does not look
whether there is an nth: one that counted two and asked for the second after the bar was gone
read past the end. Older systems' memory is mostly zero there, which hid it.

- **`iemod_fetch_gui/scroll.py`'s `SteadyScrollArea` is used in every page**, and a test keeps
  Qt's own out. Its bars are widgets beside the area; Qt's are never shown, so the area has one
  child always.
- **Qt's bars always shown were not enough**: the count falls from 2 to 1 when the area, or
  its page, is hidden, as at each *Next*. It crashed the same (measured).
- Lists, tables, trees and text fields were asked for children past their count too, and did
  not crash.
- **To take out** when the program is built with a Qt whose `child(n)` checks: the test's
  `READER`, run with `QScrollArea`, then ends with 0.

### Amendment (2026-12-31): a group's first option

What WeiDU will leave out includes an option of a SUBCOMPONENT group whose own
requirements hold, when the group's first fails its own. WeiDU 251
(src/tpwork.ml, the subcomp_fails loop, 786-806) looks from module 0 up for the
first member of the group - the lowest DESIGNATED number, not the first in the
file - and skips the option "because it fails its requirements" (message -1037)
when `fails_requirements` holds for that first: its REQUIRE_COMPONENT,
FORBID_COMPONENT, DEPRECATED, REQUIRE_PREDICATE, GROUP condition, REQUIRE_FILE
and FORBID_FILE. Measured with WeiDU 251 on a tp2 written for it, both ways
round, and on Sword Coast Stratagems: #3021, the first of #3022's group, asks
for BGT, Tutu, BG:EE or EET.

- tp2.parse_components gives each other member its `leader`, the lowest number
  of its group; a group is its string as WeiDU compares it (~G~ and "G" one,
  @1 and @01 one, ~~~~~G~~~~~ read whole).
- simulate._check asks the first's requirements of each member - its flags
  alone (`flag_games`, `flag_not_games`, taken before its body's ABORTs are
  read: WeiDU does not ask the first's body, and DlcMerger #2 installs on
  BG2:EE though #1 aborts there) - and says so in plain words: "WeiDU also asks
  this of every option in the group: option #N needs ...". A condition of the
  first not known here is said as the first's, not the chosen option's.
- could_be_accepted (--resolve-conflicts) and constraints.tp2_rules count what
  the first asks: its REQUIRE and conditions as needs and order, its FORBID as
  order - not what it says of its own group, one of which is installed alone,
  and not its warnings again. On the 12 mods measured: 53 rules more, none
  less.
- Measured on 12 real mods against WeiDU 251, each component alone on each
  game: no false refusal; SCS's differences from 24 to 3, the ones left its
  #100, which aborts itself with no game's files. Presets B and C1: no
  component changes outcome.

---

## ADR-0093 — What cannot run on patch 2.7 is taken out by itself, and can be put back

**Status:** accepted; amends ADR-0092 ("taking them out by itself - the selection is the
player's")
**Date:** 2026-12-30

### Context

ADR-0087 says which interface mods patch 2.7 breaks. The owner asked for more: that what
cannot work there comes out of the selection by itself. That is only right where it is
known. Measured on 2026-12-30, reading files and running none:

- **The catalogues hardly say it.** Of krion64's data (932d204: 813 mods, 7,575 components),
  lcc-docs (2ffbc4b: 2,278 entries) and BWS-NG (4af413f: 1,319), lcc-docs alone has a field
  for the patch. Its three "conflicts with 2.7" are all out of date: the mods have a release
  for 2.7. Of its five "requires 2.6", one is contradicted by the mod's own page.
- **The mods do not say it to WeiDU.** In 619 repositories, 633 tp2 files and 6,087
  components were read: no condition refuses patch 2.7.
- **A name the patch renamed proves nothing.** 42 repositories call `t()`, now
  `getUiString()`; many bring the old name back, or call it only where it is there.
- **Two shapes do prove it, in the copy itself.** EEex's program is loaded by one made for
  one version of the game: before v1.1.0 its `loader` folder has 2.6's files and none for
  2.7. StickLuaFunctions before v0.11.0 and StickMultiKit before v0.5.0 write to fixed
  addresses of 2.6's program. 90 components of 10 repositories ask for EEex.

### Decision

- **Only those three mods, only by the copy that would be installed** (the game folder's own,
  where there is one), never by its version number or a catalogue's word (`unfit.py`). EEex's
  component is the one that copies the loader: its number was 0 until v0.11, and is 1 from
  v1.0.0.
- **Only on a game at patch 2.7.** On another patch, on one that is not known, or without a
  copy to read, nothing is taken out and nothing is said. A game that cannot be read is one
  whose patch is not known; the rest of ADR-0092's check goes on.
- **Only while the player is there.** An answer that comes after they left the page is dropped,
  and the page looks again when it is entered; one that comes while a backup runs waits for its
  end.
- **The update comes first.** The Conflicts tab says which release works, before anything is
  taken out. It happens at the installation page, once the files are downloaded: a newer copy
  taken meanwhile leaves nothing to take out.
- **Never in silence.** The installation page and the Conflicts tab list what was taken out:
  mod, component, the copy's version, why, who says so, which release works; and, when the
  game or the copy has changed since, that it would work now.
- ***Put back* is the player's last word.** It is written down, and that component is not taken
  out again for that patch. Choosing it again on the mod page is the same. It stays among the
  known issues that the question before installing names, with *No* as the default. When it is
  not among the components that can be chosen now, that is said, and nothing is written.
- **It comes back as the component it is now.** EEex's own is 0 until v0.11 and 1 from v1.0.0,
  where 0 is a menu: *Put back* chooses the one that copies the loader in the copy here, and
  says its number. Where that copy has none, there is no button. What the player said is of the
  component, whatever its number: put back as 0, it is kept as 1.
- **"It would work now" needs a proof too**: a patch that is known, and files for it.
- **On the native Linux game no release is promised**: the game's folder has `BaldursGate` or
  `BaldursGateII` and no Windows program, and EEex starts only with the latter. The page says that in
  place of "v1.1.0 or later works". The other two ask for EEex: whether they run there with what
  IEX puts in its place is not known, so no release is promised for them either. The native
  macOS game is not recognised from its folder: there the promise stays.
- **A yes to "Install despite a known issue" is kept**: nothing is taken out behind it, though the
  install may not start, nor while the question is open. It is written down as *Put back* is.
- **`install-plan/why.txt` says what became of it** (ADR-0086), when there is any: taken out by the
  program, kept by the player's choice, or in the plan with the question still to come.
- **What needed it is judged again without it**, and shown as in ADR-0092: said, not taken
  out. What the game has already is not taken out either.
- **A list loaded** (a preset) forgets what was taken out of the one before and is judged anew;
  what the player put back, or had chosen again by hand, stays so.
- **The command line only warns**, in `--plan-order`, when the project or `--bgee-dir` and
  `--bg2ee-dir` name the games. Its plan is whole. An option to take them out is left for later.
- **What is not known is one sentence**: that whether the other mods run on 2.7 is mostly not
  declared by their authors. lcc-docs' word is shown as one that may be out of date.

**`selection-notes.json`, beside `selection.json`**, says things *of* a selection, never what
to install: `schema_version` 1 and `taken_out`, a list of `tp2`, `component`, `install`, `why`
(`patch`), `patch`, `version`, `source`, `put_back`. Not in `selection.json`: that refuses keys
it does not know, so an older version of this program could not open the project.

- Keys not known are ignored in reading and kept in writing: other parts can be added.
- **Where it cannot be remembered, nothing is taken out.** Not readable, of a newer
  `schema_version`, or in a folder that cannot be written: the program only warns, and does not
  write over it. Otherwise "put back" would be forgotten, and the component would go each time.
  No file is the normal case: it is made. So it is written before the selection. Stopped
  between the two, the component is still chosen, and is taken as put back: it stays, and is said.
- A file made to hurt is a file not readable: over 1 MiB, or over 200 entries. An entry that
  names no tp2 below the mods folder is passed over.
- **A copy not read whole proves nothing**: a script that cannot be opened, is a link, is over 8 MiB,
  or all of them over 32 MiB. The one passed over could be the one that knows 2.7.
- *Start over* treats it as `selection.json`, and the diagnostic report carries it.

**Alternatives**: a list of versions known not to work - a copy can be a branch, or put there by
hand, and the numbers are not always written; taking out all that calls `t()` - most of it
works; only a warning, as in ADR-0087 - a copy without a loader for the game is certain, and
the player who does not know what it means installs it.

### Consequences

- Three mods out of hundreds. The rest is as unknown as before, and is said to be.
- A fourth needs a proof of the same kind: a shape in the files, a release that works and a
  source for it.
- If EEex renames its `loader` folder's files, nothing is found any more: it errs towards
  leaving in.

### Validation

`tests/test_unfit.py`, on files made in the shapes of the real ones: each patch, each copy,
the file missing, not readable, newer and not writable; the pages in `tests/gui/`. Run over
the real files, nothing executed: of EEex's tags read, v0.9.0 to v1.0.0 are found and v1.1.0
to v1.3.1 are not; of StickLuaFunctions, v0.8.0 to v0.10.0 and not v0.11.0; of StickMultiKit,
v0.3.0 to v0.4.1 and not v0.5.0. EEex before v0.9.0 has no 2.6 file by name, and is left in. **Not tried on a real game**: that those old copies
fail on 2.7 is their authors' word, and what their files show.

---

## ADR-0086 — What an install did and when, and why the plan is as it is

**Status:** accepted
**Date:** 2026-12-30

### Context

An install of EET takes hours. When it stops, or seems to, a player has `output.log`,
which is mod_installer's output, with no time on its lines, and `run.json`, which says how
long each batch took and only once it has ended. Neither says which component was going on,
since when, or what a question was waiting for. A program that is killed left "running".

Nor could a player see why the plan is as it is: the reasons for the order are on the order
page, one row at a time; what `--resolve-conflicts` did is in `RESOLUTION.json`; what was
not used is on standard error; the mods hidden for their language are only counted.

### Decision

Two text files beside the planned logs, in English, for a person to read.

- **`install-plan/timeline.log`**: a line for each component that starts, and how it ended
  and after how long; each question, whose it is and when it was answered, with where the
  answer came from (the player, the plan, given before the install); a warning; a
  silence, at 1, 5 and 10 minutes, then every 10, with the last line of output. Local
  time with its offset from UTC.
- **Written as it happens**, each line flushed: a program killed leaves it. `run.json`
  has what is going on (`now`) for the same reason.
- **A resumed install goes on in the same file**, after a heading; a new one begins a new
  file and keeps one earlier, `timeline.previous.log`.
- **Nothing of it stops an install**: a file that cannot be written is said once, and the
  install goes on; so is a fault of this program's in it, whatever it is. The file then says
  that it stops there.
- **WeiDU's own words are the mods' to translate**: they are read as for the outcomes
  (ADR-0077), from its known translations and from the mod's `.tra`. Where they are not
  known the line says only that the component ended, and the game's WeiDU.log, once that
  WeiDU has closed, whether it went in.
- **`install-plan/why.txt`**, written with the plan by the wizard and by `--plan-order`:
  each mod moved, with the rules that hold it and who says them (krion64, BWS-NG, Infinity
  Mod Forge, a rule file, the mod's own tp2 or ini, your decision); what was left out, moved
  to be accepted or left to you; what is still against a rule; what WeiDU will stop at,
  leave out or decide itself; each mod placed by no rule, moved or not; the rules read and not used, and
  why; what you chose; the mods your languages hide, by name. Long lists are cut and say so.
- **Why.txt is never in the plan's way**: if it cannot be made, the plan stands, and the
  one of an earlier plan is removed.
- **A mod's text is cleaned**: no control characters, no marks that turn the reading. Where
  it is cut, no part of a path is left: what takes the player's name out would not know it.
- **Where it stopped is the last component begun**, unless that one is in; else the one WeiDU
  gave up on, else the next one. The cause is that component's own errors, the last ones
  before WeiDU undoes it: an earlier one may have been caught by the mod, and the undoing
  prints the exception again without the file. With none, mod_installer's own last word.
- **An install that ends with 0 did not stop**, but the sentence says how many planned
  components are not in, and the first; those WeiDU skipped are counted apart, and named only
  where there is no other: mod_installer goes on past a tp2 WeiDU cannot read,
  and ends with 0 (measured).
- **The files in `install-plan/` are not cleaned of the player's name and folders**: they
  are the player's own. The zip's copies are. The zip is what to attach, not the files.
- **The diagnostic zip has both**, and `RESOLUTION.json`, through the same cleaning as the
  rest (ADR-0073). **The report opens with one sentence**: where the install stopped, since
  when, and why - or that why is not known.

**Alternatives**: times on the lines of `output.log` - it is mod_installer's word for word,
which the tests and the reports rely on. JSON lines - a player reads this before attaching
it; `run.json` and `results.json` are there for programs. The program's own log (ADR-0080) -
it holds everything of every project; this is of one install, and is in its folder.

### Consequences

- A component's end is known when WeiDU says so, or when the next one starts: with
  mod_installer 16.0.0, which starts WeiDU once for each, at most a moment late.
- `--batch-mode` is never on: mod_installer refuses it beside `--check-last-installed`,
  which this program always gives. Tried by hand without that option: one WeiDU does several
  components, told apart by their "Installing" lines and settled by WeiDU.log at its end.
  What went in and what did not was right in four cases. One WeiDU passes over without a
  word (`DEPRECATED`) takes the next one's start and duration, and would take its "skipped".
- "Still at work or stuck" is not told apart: silence is all there is to see.
- A program killed leaves no last line. The report then says what was going on, since when,
  and when the last output came, not why it ended.
- On the reference EET plan (796 components) why.txt is about 200 lines and 12 KB, and takes
  1.7 s of the plan's worker.
- The rules' data set is kept on each rule, and is not part of what makes two rules equal.

### Validation

`tests/test_timeline.py`, with a stand-in for mod_installer: outcomes in English, Italian,
French, German, Polish and Russian; questions, silences, a resume, a file that cannot be
written, a fault in each step, EET's two games, a program killed. `tests/test_why.py`.
`tests/test_real_mod_installer.py`: EET's two games on made-up ones, to the end and stopped. By hand, with mod_installer 16.0.0 and WeiDU
251 on made-up games: a failure, a kill during a component, a kill while a question waited,
and a long silence. Not tried in an install on a real game.

---

## ADR-0098 — A project with choices in it says so when it is opened, and how to begin again

**Status:** accepted (the owner's request)
**Date:** 2026-12-30

### Context

The owner started a new AppImage and found the game folders and the choices of earlier trials in
it. That is on purpose: a project goes on from where it was, and the project is the folder the
program is started in, whichever version is started. But nothing said so, and *Start over...*
(ADR-0078) is in a menu. Nor did it forget the game folders, which a new installation on another
copy of the games needs.

### Decision

- **Opened by another version than last time, a project with choices asks once**: what is in it -
  game and folders, how many mods and components, from which day - and three ways on. *Continue*,
  the default, changes nothing. *New installation, same game folders* is *Start over...* without
  the downloaded mods. *New installation, other game folders* forgets the folders as well. Under each
  is written what it leaves as it is. Escape goes on for now, and the question comes again.
- **By the same version it asks nothing**: the first page has a line, "Choices from 2026-12-30: 112
  mod(s), 796 component(s).", with *Start over...* beside it.
- **Both say what is not as it was**: a game folder that is not there, a game at another patch than
  the one the mods were chosen for, an installation or a restore that stopped half-way, components in
  a game that a new installation needs clean. The patch goes on being said, *Continue* or not, until
  the choices are changed - on the order and installation pages too - or begun again; not when the
  program itself takes out what cannot run on the patch (ADR-0093), for nobody chose again; a game that is not there now keeps what is known of it.
- **What this project's own installation put in BG2:EE is a note, not a refusal** (added
  2026-12-31). EET wants a clean BG2:EE, and the first page refused one that is EET already or
  has mods: once the program was closed, an installation that had stopped could not be gone on
  with, nor a report of one that had ended be saved, for the page that does both comes after.
  "Its own" is by the records in `install-plan`: `run.json` names the folder (the same by a link or
  other capitals), and every component in the game's WeiDU.log is in the plan, in the last run or
  in its results. One more and somebody else put it there: refused, naming it. No `run.json`, or not
  readable: refused, and it says that the record is what is missing. *Start over...* moves the
  records aside, and the refusal is back. A plan the game's WeiDU.log does not agree with is
  refused by the installation page, as before; so is a component stopped half-way. EET whose
  WeiDU.log does not list EET's core is refused: the log was deleted, and the core would go in twice.
  `run.json` keeps what the runs before put in, for two resumes on it would be somebody else's. Measured with
  mod_installer 16.0.0 and WeiDU 251: cancelled at 28 of 83 and the program killed, gone on with to
  83; killed with `kill -9` inside a component, the page is reached and sends to the backup.
- **One installation at a time on a game.** mod_installer outlives the program that is killed, and works on
  until a question comes. While it or WeiDU is at work on these games nothing is installed, nor is it said how
  far it went - inside a component it looks stopped half-way, and it is not - and the page looks again
  every 3 seconds. On Linux whose games it works on is read from its folder and arguments; elsewhere
  that is not told without more, and any one at work counts, as for a restore. In a sandbox no other
  program is seen, and the player is asked, as before (ADR-0063). Measured with the real two: killed while a
  mod of 1.4 GB was copied, the resume refused, and three of three in when it ended. Killed while a mod's
  question is open, mod_installer waits for hours for an answer nobody can give: what stops says to
  restart the computer if it does not end.
- ***Save diagnostic report...* is in the *Game* menu**, for the page with its button is the last one.
- **Mods in a game: its backup is restored first**, with *Restore a backup...* in the question too.
  A backup is found from the game's folder: once that is forgotten, "before or after" is no
  longer true. While a restore is half done the folders cannot be forgotten at all, for only
  the same folders let it be finished.
- ***Start over...* has a box, off: *Forget the game folders too*.** The games are not touched. The
  ini as it was is first copied into the folder of what is moved aside, and read back; only then do the
  lines go, and the moves come last. A disk that is full stops it with nothing changed, and
  a program killed at any point leaves the paths in the ini or in the copy. When nothing can be moved,
  the ini comes back as it was. While no game folder is set, the first page and the question say in
  which file those used before are.
- **What was used last is in `wizard-state.json`, in the project**: the version, and each game's patch.
  Not in the ini, which is the player's: writing it drops its comments. A project of 4.5.0 or before
  has none, and counts as another version's. It is written at *Continue*, at a new start, and when
  the first page is left, and when the choices are changed; opening a folder writes nothing. Not readable, it says nothing: the
  cost is a question.
- **The day is the file's own**, `selection.json`'s: nothing more is kept for it.
- **No new start under another window** of the program with the same project open, or while an
  installation runs: the first would write the old choices back. A lock beside the log tells, one a
  project; 4.5.0 and before hold none, and a Flatpak's is apart, so those are not seen. The question
  looks again every two seconds, apart from the window, until nothing is in the way.
- **However the project was named**: `--project`, or the folder the program was started in. `--check`
  asks nothing.

**Alternatives**: a new project for each version - it would hide the player's choices, and an install
half done; asking at every start - a question that is always there is not read; the line alone - a
player who does not look at the first page goes on with old choices, which is what happened.

### Consequences

- One question for each project at each new version.
- Two versions used in turn on one project ask each time, if both have this. 4.5.0 and before write
  nothing down: after one of them, the version that asked last does not ask again, and
  its first page shows the choices made meanwhile.
- A selection copied from elsewhere has the day of the copy.

### Validation

`tests/test_lastuse.py` and `tests/gui/test_resume.py`, over the real api on made-up projects: a project
of before, the same version, a new one, folders that went, a file not readable or not writable, two
windows (the lock, from another process), a disk that is full at the copy, a process killed before each
of its writes, a restore half done, and the question on a 640x420 screen. The packages'
tests answer it as a player does, on the AppImage, the Flatpak and the installed Windows program
(`tests/packages/drive.py`). Not tried by hand.

---

## ADR-0099 — Checks and a short page for who works here, an AI agent included

**Status:** accepted
**Date:** 2026-12-31

### Context

This program is made with the help of an AI. Several of its sessions work at once, each starting from
nothing, and the same rules were being written to each by hand. What the documents say is what such
a session believes first. Measured on main (2707d0f):

- README and `docs/TESTING.md` said "mypy clean, 75 source files": there are 99. "Runtime dependencies:
  0", on the badge too: `requirements/runtime.txt` has two, since ADR-0043.
- `docs/ARCHITECTURE.md` said five contracts and listed five, `docs/TESTING.md` four: `.importlinter` has
  seven. `docs/INDEX.md` said the ADRs end at 0020.
- "2,200 tests, about 30 s": 4,632 are collected, and take minutes.
- Of the ADRs cited in documents, code, tests and workflows, none was missing.
- Four paths between backquotes are not here, and none is an error: they are files of other projects,
  named in the same sentence.

### Decision

- **`tests/test_docs_facts.py`: what the documents say of today is counted.** The numbers above, each ADR
  cited, two ADRs with one number, each path of ours, each `make` target. No network, an ordinary
  test: no workflow changes.
- **What it cannot judge it does not call wrong.** The CHANGELOG, a dated ADR and the roadmap give the
  numbers of their day. A row of a table of numbers is either counted or in a list with the
  reason it is not. A path that is not here is "moved, misspelled, or another project's", and the last has
  a list, with whose it is.
- **A number nobody needs is taken out, not corrected.** The count of source files and the last ADR's
  number change with nearly every branch: two branches, each right alone, would be wrong together.
- **`AGENTS.md`, under 100 lines**: the commands, the map, the rules that had to be repeated. It sends to
  CONTRIBUTING and does not repeat it. `CLAUDE.md` is one line, `@AGENTS.md`: the form Claude Code's
  documentation gives for one file shared by several tools (<https://code.claude.com/docs/en/memory>,
  read 2026-12-31). Newer versions read `AGENTS.md` alone; not all sessions do.
- **Two headings more**, in an ADR and in a pull request: the existing solutions looked at, and how it was
  verified.
- **Complexity has a ceiling that does not rise, and nothing is divided now.** Of 1,939 functions, 25 are
  over 15 by ruff's C901 (`runner._process` 35, `api._run` 33, `install_run._pump` 30) and 32 have
  more than 50 statements by PLR0915 (the longest, 143, builds the mods page).
  `tests/test_complexity.py` holds the first: no more than there are, none worse than the worst. It is
  set at 26, for a branch reviewed before this one (components from BWS-NG's records) adds one. The statements are measured
  only: the longest are lists of widgets, and dividing them would make nothing clearer.

### Existing solutions looked at

| What | Licence | Why, or why not |
|---|---|---|
| ruff's C901 (0.17, here already) | MIT | it refuses a function over a limit, and has no "no more than now": 25 exceptions to write, and new ones as easy to add |
| mccabe 0.7.0 | MIT (Expat) | tried on the program: 263 of 1,855 functions differ from ruff's count, and 84 are not reported one by one |
| radon 6.0.1, xenon 0.9.3 | MIT | a threshold on ranks and averages, not a number that only falls; a dependency of the tests, with others |
| wily 1.25.0 | Apache-2.0 | follows the history in git; eight dependencies |
| lychee, markdown-link-check | Apache-2.0 or MIT; ISC | they follow links, on the network; a path between backquotes and a number are not links |

So both are here, on the standard library alone: about 25 lines count the complexity. The idea of
checks by script and of a ceiling that only comes down is from another project of this owner's;
nothing of its text or code was read or copied for this.

### Alternatives

**Trials for each agent**, the same tasks given to it again and its answers recorded, are not for now.
There are no agents defined in this repository, so nothing to compare; each run costs, and the answers
change from one to the next, so one trial says little. To be looked at again if agents are
defined here.

**One long page with every rule**: it is read at the start of each session and pushes aside what the
task needs.

### Consequences

- A branch that adds a contract or a library changes the documents, or a test says so.
- A branch cannot cite an ADR of another that is not in yet: it waits, or names it without the number.
- The ceiling looks at how many and at the worst: one function may get worse while another gets better.
- Nothing checks that `AGENTS.md` is obeyed. A rule that can be a test is better as one.

### How it was verified

- `python3 -m pytest tests/test_docs_facts.py` on main, before the documents were corrected: red for the
  README, `docs/INDEX.md`, `docs/ARCHITECTURE.md` and `docs/TESTING.md`; green after.
- The count of complexity against `ruff check --select C901`, limit 0: the same on all 1,939 functions.
- Each check was broken in turn, and a test failed.
- Not verified: that an agent works better with this page than without.

---

## ADR-0095 — Ready presets, each with what was tried

**Status:** accepted. Written: the exact list (part 1); the window, the level, the
fingerprints, what is said before installing (part 2). One preset is
offered, for the native Linux games. Not yet: one for the Windows games. Proposed
only: "Do it for me" (point 6)
**Date:** 2026-12-30

### Context

The owner asks that the presets tried without errors be offered in the wizard, beside
choosing by hand. "Load preset..." (`api.import_selection`) already reads a list; there is
no list of ready ones, and nothing says what was tried.

What was found reading and running today's code:

- **A preset loaded before the download loses what is not known yet.** Measured on main
  (ae5ac8d) with preset C1, 78 components: nothing is added - what krion64 says may be
  needed is no longer ticked (#211; it had added Stratagems' "Ammo Removal") - and 7 are
  dropped, with a message. Two are newer than krion64's record of the mod (DLC Merger #10,
  Almateria's Restoration #13), five are of a mod krion64 has no record of (HPS Portraits:
  lcc-docs and BWS-NG list it, with where to get it).
  With the mods downloaded, all 78 are ticked and no other.
- **A mod in no catalogue cannot be downloaded** from the wizard either. None of C1's is.
- **Languages and order are not taken.** `import_selection` hands the page the tp2 and the
  number only. The language comes from the project's preference, the order from the planner.
- `selection.json` refuses keys it does not know, and names no mod's version.
- **No preset we have can say today that WeiDU accepted all of it.** The weekly run
  (ADR-0094) is being made again in containers, with no date, and leaves BGGO out, which B and C have. C1 was only simulated, but for 24 components.

### Decision

1. **A preset is two files** in the package (`iemod_fetch/ready/`): a `selection.json`,
   `<id>.json`, which the nightly run (ADR-0094) reads too, so it tries what is offered; and
   `<id>.notes.json`, which has the format of `selection-notes.json` (ADR-0093) with its
   `preset` part alone: `id` and `revision`, name, whom it is for, the game and patch, the
   systems, the mods with version, source and size, what has to be set by hand, and the
   tries. A project started from it notes `id`, `revision` and `name` beside its own
   selection (`preset` in `selection-notes.json`, ADR-0093), and none of the facts: those are
   read from the package, where they cannot be changed by hand. Facts only:
   no text or file of a mod, no list copied from others. Sources in docs/CREDITS.md. A
   preset says what to
   install; a *profile* (ADR-0090) is a copy of the game with its list, and can start from one.
2. **What was tried is a fact with a date, and the words come from it:**

| Words shown | Needs |
|---|---|
| "Only checked. Never installed in a real game." | our simulation: nothing refused, order verified |
| "Only checked, and partly installed on a made-up game. Never installed in a real one." | that, and some components installed by the real WeiDU |
| "WeiDU accepted all of it, with no game there. Never installed in a real one." | that, and every component accepted by the real WeiDU in the weekly run, none left out |
| "Installed and played by a person." | the first, and a person's try on a real game: date, system, versions, how far they played |

   "Works" and "tested" are never written. The level is worked out each time, never stored.
   The results of the weekly run it rests on are ours and in the package, with the preset;
   the program downloads none. It holds for the versions and the patch it names: with
   another, or one not known, the wizard adds to the words of the level "And not with the copies you
   have, or it is not known: it was tried with SCS 35.21 (you have 35.22)". A copy that says no version is not known
   either; the EE Fixpack says the same one at every commit, so its commit is looked for in
   where the copy came from.
   **A try written in a file is what its author says, not a fact**: the level is read from
   the preset in the package that has the same `id`, `revision` and list, never from the
   project's file. For any other the tries are not shown at all.
   Each try has the sha256 of what was tried:
   - `list`: the lines `GAME tp2 number`, sorted, each once. Not in the preset's order: the
     mods page saves in the catalogue's. Another list has no level: the page
     says it was begun from the preset and changed, and so does the
     question before installing. What today's list of mods does not have is told from what the player
     changed: "65 of its 79 components: the others are not in today's list", and never "as it
     is". A preset the package has no more, or in another revision, is said to be not known.
   - `order`, where it is known: the same lines in the order tried, compared with the plan.
     Another order is said, and the level is then the simulation's, made there and then.
   - The language is in neither: the project's preference decides it. Another one is to be said (point 7).

   A line is the game in capitals, a space, `tp2_key` of the tp2 (no folder, no `setup-`, no
   capitals), a space, the number in decimal digits, and one line feed, the last line too;
   UTF-8, sorted by its bytes. For DlcMerger #1 on BGEE, then on EET the core #0, SCS #6000
   and #5900, and EET_end #0, in this order:

   ```
   BGEE dlcmerger 1
   EET eet 0
   EET stratagems 6000
   EET stratagems 5900
   EET eetend 0
   ```

   `order` is `9b24e4176feed088981a995ee1ff2afa21b4f985b5a0e4242d3b4e4beadc347e`, and `list`,
   with EET_end third and #5900 before #6000,
   `a5a8b44c02313e99f8dedff7c9fbb3f5f87bab8901dab297ff25214f1585d25c`. Both will be a test:
   if `tp2_key` ever changes, every preset has to be counted again.
   **A preset is for one kind of game: the native Linux one, or the Windows one** (on
   Windows, or through Proton or Wine), and its text says which first of all. The two are
   not told apart by the computer: a Linux computer can have either. EEex starts only a
   Windows game, so neither it nor what needs it - SadoEE among them - is in a preset for
   the native game. Only the presets for the game in the project's folders are offered, told by the program in
   BG2:EE's folder (`BaldursGateII`, or a Windows `.exe`); where neither is found, all are,
   each kind under its heading, and it is said that this could not be told. A Windows
   computer has Windows games. The patch of the two folders is read too: another one is
   said, and that the program sees 2.7 and not which 2.7. Not written yet: that one
   of the other kind loaded from a file is said before anything is ticked. IEX runs on the
   native game too, but not when installed by this program (ADR-0088).
3. **A preset is offered from the first level**, the one tried most first, with the words
   of its level in bold: "Never installed in a real one". It was from the second level, as
   the owner had asked for presets "tried and without errors"; the owner changed it on
   2026-12-30, to try the first one on a real game without waiting for the nightly run
   (ADR-0094), which tries it all the same. So below the third level, or with other
   versions of the mods than those tried, taking one is asked about first: "Not proven yet:
   back up both games first", with No as the default and what was not tried in its details.
   Nothing is installed without the backups anyway. The threshold is one line,
   `readypresets.OFFERED_FROM`, with its test; so is `PROVEN_FROM`, where the question stops.
   The level goes up or down with the tries in the package: a run gets there with a change
   to the preset's notes, reviewed as any other. "Accepted"
   is less than "installed": on a made-up game a component that WeiDU takes can then stop
   for a game file that is not there, and the text of the try says how many did.
   Every mod must be one the
   program can download. The others stay in the documentation, the experimental C with
   SadoEE among them. **An empty list shows no button.**
4. **In the mods step, "Choose a ready preset..." beside "Load preset..."**, never a window
   that has to be answered. It shows what point 1 has, the languages, the total download and
   the components. Everything can be changed after.
5. **The list is exact, before and after the download.** Choosing a ready preset ticks its
   components and no other. What the mod's own tp2 declares it needs and the preset has not
   is not ticked: it is said **before Install**, with the components WeiDU will leave out
   (ADR-0092), and in the Conflicts tab. A component not known until the download is kept, shown
   as "known once downloaded", saved in `selection.json`, and checked when its tp2 is there.
   A list loaded from a file is treated the same way.
   **What was chosen and today's list does not have** stays in `selection.json` and is in no
   plan: a list that loaded badly once lost it, on *Next*. It is named, as not going to be
   installed, on the mods page, the download page, the installation page and in the question
   before installing; *List them all...* has every name, and *Forget them* takes it out from
   any of the three. What a loaded list asks for and today's does not have is treated the
   same: it was left out, and named only while it loaded. Not when the list is for another
   game (an EET log in a BG:EE project: 228 components of 85 mods in review): what this
   game's list lacks is then left out, and the window says how many. Its mod is looked for
   all the same, and one nothing can download holds the download page until it is forgotten.
   A number the downloaded mod has no more is one of these: told once (`gone_told` in
   `selection-notes.json`, written after it was shown), and it keeps the name it was chosen by.
   **After a list that could not be loaded nothing is ticked, and nothing is saved**: the page
   refuses to write, whichever button asks (review: *Forget them* emptied the file).
   **With ADR-0096**: a choice is first realigned to the file its mod came with, its name with
   it, and only then what no source has is kept; the preset's names are checked against the
   downloaded mod like any other's.
   **EET_end is the one lack that is asked about** (review of part 1): a try on a real game
   stopped there. It is still not ticked unasked, but one click adds it: when the list is
   loaded, on the mods page and at the top of the installation page. Going on without it is
   a question of its own, No by default, and can be the right answer: EET installed first,
   more mods and EET_end later.
6. **What has to be set by hand is said twice**, on choosing and before installing, with the
   file and the line (`Force_Difficulty_Widget = 1` in `stratagems.ini`). The program reads
   it as the mod does, measured with SCS 35.21's own functions and WeiDU 251: a value in
   quotes, a comment after it, a space or a byte order mark before the name, UTF-16 or old
   Mac line ends are not read, while a line between `/*` and `*/` is. It says whether it is
   done and does not write it: the file is the mod's, a download again
   replaces it, and an install changed unseen could not be explained afterwards.
   It is said for any plan with the mods it is for, so also when the preset was changed, and
   whatever kind of game the preset that asks for it is for.
   **The folders can change after the choice**: a preset that is not for the kind or the
   patch of the games there now is said not to be, in place of its level, before installing
   and on the mods page.

   **Proposed, not decided nor written: a button, "Do it for me".** This is the step where a
   player goes wrong, and it can end in a game that shows an error at the start. Beside the
   warning, once the mod is downloaded:
   - It writes only in the copy of the mod in the project's Mods folder, never in the
     game, and only a setting that a preset of the package names: file, key and value.
   - It first shows the file, the line as it is and as it will be, and asks. No is the default.
   - It changes that one value and no other byte: line ends, comments and encoding stay. If
     the key is not there exactly once it writes nothing, and says to do it by hand.
   - The file as it was is kept beside it (`stratagems.ini.before-iemod-fetch`), never over
     one kept before, and "Undo" puts it back unless the file was changed since.
   - It is said again before installing ("set by this program on <date>") and is in the
     diagnostic zip, so an install stays explained. The preset's level does not change.
   - A download again brings back the mod's own file: the warning comes back with it.
   - **A newer copy replaces the changed one**, as it does today one the player changed by
     hand: a run looks at the folder, its tp2 and the record of the download, never at each
     file (`runner.py`), so it does not notice the change, does not ask about it and does not
     carry it over. The copy replaced, with the change, stays in `Mods/.backup/`; the warning
     comes back. The question says so before writing.
   - The mod's own line in 35.21 is `Force_Difficulty_Widget = 0`, there once.

   Alternatives: **by hand, as now** - nothing of a mod is touched, and the step is missed;
   **a line written at each install without asking** - nobody forgets it, and nobody knows
   why the mod does not do what its own page says; **the setting passed to WeiDU** without
   touching the file - SCS reads it from the file alone. Recommended: the button.
7. The preset's languages are shown and not imposed: the project's preference decides, and
   the difference is to be said (not written yet). The planner's order is used, and compared with the one tried.

### Consequences

- The one offered has never been installed whole by anybody. It is said three times: in the
  window, when it is taken and before installing.
- A new version of one mod takes the level away until the next weekly run. Presets need
  looking after, or they all end as "checked with other versions".
- Until the preset offered has BGGO, it is not the graphics selection the owner
  wants: that needs BGGO tried by the weekly run, which is the owner's decision.
- **The command line is not told apart yet**: with the same selection a download run ends
  with exit 1 for a mod in no manifest ("no entry ... for this WeiDU mod folder"), while
  `--plan-order` still writes its lines in `WeiDU.log`, and says it is not in the catalogue.
- "Played" rests on what a person says. It names who only if they ask for it.

- The first preset looked for is the owner's: EET with BG:EE and BG2:EE 2.7.3, both the
  native Linux games, the program from its AppImage. That is C1 and not C2.

### Plan

1. **Assessment.** Done: the page before and after the download with C1 (above). Left: the
   first weekly run on C1 without BGGO.
2. **Development**, a pull request each: first point 5, useful to every loaded list: **done**,
   measured with C1 and the real catalogues: 78 of 78 kept before the download, 78 of 78
   after, none added. The two files, their reader and the level, the button and
   its window, and what is said of the settings by hand: **written**.
3. **Validation.** C1 chosen before the download gives the same components after it. A
   version changed takes the level away, a box unticked is said. A preset not
   proven is asked about first (a test). The
   words "works" and "tested" are in no preset. On a real game, by a person.

**Alternatives**: the versions pinned, so the level never lapses - the program would install
old mods, and a pinned manifest is there for who wants it; the settings written by the
program - point 6; every preset shown with its level - an experimental one looks offered.

---

## ADR-0100 — The mods' texts go to the language the game is played in

**Status:** accepted
**Date:** 2026-12-31

### Context

An Enhanced Edition has all its texts once for each language, in `lang/<code>/dialog.tlk`. WeiDU adds
a mod's texts to one of them. Which one is `--use-lang`, that mod_installer passes from its
`--language`. It is not the language a mod is installed in (ADR-0024): that says which translation
of its texts is added, this says where.

The wizard never passed it, and the default was `en_US`: with the game played in Italian and the mods
installed in Italian, the Italian texts were in the English dialog.tlk, and missing in the game. The
command line used the first language preferred, without looking whether the game has it.

Measured with WeiDU 251 on made-up games it takes for BG:EE and BG2:EE (their area in `chitin.key`;
without it WeiDU sees no Enhanced Edition and `--use-lang` counts for nothing):

- `--use-lang it_IT`: the new texts are in `lang/it_IT` alone, `lang/en_US` is untouched; the same with
  a folder in lower case. The option goes before what `weidu.conf` keeps, and is then kept there (`lang_dir`).
- A language with no folder: "None of the dialog paths were a match", a fatal error, **exit status 0**.
- No `--use-lang` and no `weidu.conf`: WeiDU asks, and goes round for ever with nobody to answer.
- The same text's number is another text in another language, once mods went to one of them: half an installation
  in each leaves no language with all of them.
- A component with `REQUIRE_PREDICATE (~%EE_LANGUAGE%~ STRING_EQUAL_CASE ~%LANGUAGE%~)`, which EEFixpack's
  "Game Text Update" has, is left out, with no error, when the two languages differ.

Read in EET.tp2, not tried: its core takes `lang_dir` from the `weidu.conf` of both games, and
imports BG:EE's texts from the first to the second (`lib/bgee_dir.tph` for BG:EE's). It sets the EET game's own language to it
in the player's `Baldur.lua`, so the game opens in it.

### Decision

- **The first language preferred that every game of the plan has**, by `lang/*/dialog.tlk`; else the next;
  else English; else the first they have. One for both games of an EET, for its core reads both.
- **It is said and can be changed**: *Play the game in*, on the first page, offers only the languages all the
  games have. The question before installing and the line after it name it. If it is not the first
  preferred, that is said too.
- **Never started in one that is missing.** Chosen and no longer there: *Next* waits, and the installation is refused
  before mod_installer runs. The command line ends with status 2, where the game folders are given to it;
  where they are not it cannot know, as before.
- **An installation goes on in the language it was begun in**: what `weidu.conf` says of each game that has
  something of it, for that is WeiDU's own, and `run.json`, which keeps it from now on. If they do not all
  agree it is refused, with the way out: the backup. 4.5.0 recorded none and wrote English alone.
  It is said as "the game's English texts": the mods' texts there may be Italian. The choice is off.
  Begun is what `run.json` says this project ran in: a DLC Merger put in by hand before is none, and
  there may be no backup of before it.
- **A BG:EE that EET reads and nothing is left to install in.** A step of the plan that is in already changes
  nothing there: a DLC Merger put in by hand, the only one, in English. EET takes its texts as its `weidu.conf` says,
  and nothing of the plan writes that anew: with mods put in it before in another language it is a
  problem, said with the three ways out, and nothing starts. Known only once the plan is: before
  installing, and on the command line. The program does not touch that file. Without one EET takes
  the language it is itself installed in: said when it is another, as where it has none of the game's (Korean).
- **An Enhanced Edition with no `lang/` that can be read has no language**, and nothing starts; so has a
  `dialog.tlk` that is empty or no TLK file, and a game without `lang/en_US`: with Italian alone WeiDU ends with
  "Unable to find DIALOG.TLK", exit status 0 (measured). Only a folder that is no Enhanced Edition is let through.
- **Mods already in a game in another language** are said before installing, never refused.
- **`EE_LANGUAGE` in a condition stays "WeiDU decides"** (ADR-0082). To work it out takes the tp2's folder
  name for the language each component is planned in, handed through the reader, the simulation
  and the rules, for one component known today. When the languages agree there is nothing to say.

**Alternatives**: the texts in every language - WeiDU writes one a run; the game's own setting
(`Baldur.lua`, in the player's documents) - it is another folder for each system and store, and says
how it was played last, not how it will be; a question at each installation - it has an answer already.

### Existing solutions looked at

mod_installer (GPL-3.0) takes `--language` and chooses nothing. The READMEs of Project Infinity
(ALIENQuake) and BiG World Setup say nothing of it; how they behave was not tried. No code is taken.

### How it was verified

- `tests/test_real_mod_installer.py`, `test_the_texts_go_to_the_language_the_game_is_played_in`: the real
  mod_installer 16.0.0 and WeiDU 251, BG:EE and EET made up; Italian, a folder in lower case,
  English chosen, no Italian in the game; each `dialog.tlk` read after, and EEFixpack's condition.
- `tests/gui/test_install.py`: the wizard's own command line. Red before: `en_US` where `it_IT` is due.
- The backup has every `lang/*/dialog*.tlk` already (`tests/test_backup.py`), so a restore takes the texts away.
- The made-up games of `tests/test_real_weidu.py` were not Enhanced Editions for WeiDU: their area is in
  `chitin.key` now. The other tests with the real programs give what they gave, once the three that call
  WeiDU themselves pass `--use-lang`: without it it asked for ever.
- **Not tried**: a real game, EET's import of BG:EE's texts, and which languages have a `dialogF.tlk`.

### Consequences

- An EET begun with 4.5.0 is finished in English. Italian texts in it need the backup and a new installation.
- A game downloaded with fewer languages than the other narrows the choice of an EET to those they share.
