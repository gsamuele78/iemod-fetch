# 4.6.0 in full

Every change of 4.6.0, with the figures measured and the details the release notes leave out.
The notes are the `## [4.6.0]` section of [`CHANGELOG.md`](../CHANGELOG.md); this page is what
they were written from, kept so that nothing is lost. The ADR named in each entry is the reason.


### Added
- **Mods that could not be chosen before being downloaded now can** (ADR-0096):
  BWS-NG's records are a third source of components, after the mod's own tp2 and
  krion64. For EET, mods without components go from 435 to 167. The tp2 file's
  name is presumed until the download, then read from the mod; it never reaches
  an install log presumed.
  A name chosen that the downloaded mod has at another number is offered there;
  a number that now means something else is unticked and said. The wizard's
  Next waits while this is checked.
  With the native Linux game, a chosen mod that needs or can use EEex is said
  at the choice.
- **A ready preset to choose** (ADR-0095): *Choose a ready preset...* on the mods page shows a
  list of mods that comes with the program, with what it was tried with and when, what nobody
  has tried and what is to be done by hand. There is one, for EET with both games at patch
  2.7.3, the native Linux ones: 79 components, checked, 24 of them installed on a made-up game,
  **never installed whole in a real one: back up both games first**. That is said, and asked
  about, before it is taken.
- **The error the ready preset will show is said before it is taken**: Infinity UI++ against
  Hidden Gameplay Options, which the second's own installer does not forbid for what is in it. Keep both with *Accept...*;
  the button marked "(recommended)" takes out 24 of the 26 options. Also in docs/PRESET-C.md,
  with two larger presets to try, C1 and C2 (Italian; nothing tried in a game).
- **Before installing, a setting that Sword Coast Stratagems needs with Infinity UI++ is
  said** when it is not made: the file, the line and why.
- **The pairs lcc-docs lists as not working together are now shown**: its
  `conflicts` were read and never used. Two installed mods of a listed pair
  are a warning in the conflict report and the wizard, naming lcc-docs - never
  an error and never removed, since the list names whole mods and no reason. A
  pair that BWS-NG, krion64 or a tp2 already calls incompatible is left to that
  rule. On a 146-mod EET log it adds none.
  Its few conflicts written as words ("ToB") are a note on the mod.
- **The official EET compatibility list on the mods page** (ADR-0084), for an
  EET project: each mod says whether K4thos's list names it and from which
  version, a copy older than that is warned about, and the filter *In the EET
  list* shows only those. Advice only: a mod not in the list is not
  incompatible, and nothing is hidden or refused. The list is older than EET
  v15; it is fetched with the other community data, never bundled.
- **Every night, the catalogue's mods against the real WeiDU** (ADR-0094): the
  `Real mods` workflow tries two of 14 groups a night - every mod for the EE
  games once a week, of any licence, downloaded from where the program takes
  it - and the fixed plans in their order, on BG:EE, BG2:EE and EET folders
  with no game. Each mod runs alone in a container thrown away after it, with
  no network, no token and no secret; the job reads nothing WeiDU wrote. The
  summary opens in plain words: tried, could not be tried and why, and where our
  reading of a tp2 and WeiDU's differ. A mod not tried never reads as passed.
  BGGO is left out, waiting for its owner. Nothing of a mod is kept.
- **A mod whose components are not known can be downloaded to see them** (ADR-0097). It was grey, and
  could be neither read, chosen nor downloaded: 161 of 1,160 mods for EET are left so, with BWS-NG's
  records read too. Now its details can be read, with *Download it to see its components* under
  them, its page, and *Choose the saved file...*. Its row alone is made again; nothing is ticked, and
  what is not ticked is not installed.
  When GitHub or gitlab.com allows no more requests, it says when to try again. The filter
  *Components not known* lists such mods. How many of them can be had is not measured yet.
- **A chosen name that the downloaded mod has nothing like is said**, "check it", where no list can
  tell whether the number still means the same (ADR-0096). It stays ticked. On 5,183 real choices it
  says 8; about four changes in ten are still not seen.
- **What differs in the downloaded mods is said by the mod's name**, and all of it: it said "#0 was...",
  of no mod in particular, and stopped at 15 lines. A name the program could not read, "@910000", is
  no longer compared with the one chosen.
- **Mods published on gitlab.com are downloaded** (ADR-0081): the latest
  release, else the newest tag, else the default branch, by GitLab's public
  API with no account, pinned to the commit. An uploaded package is chosen for
  the system as on GitHub. 7 mods of lcc-docs that had no download now have one.
  Over gitlab.com's request limit a mod is left to be tried again, with the time,
  and the others go on.
- **Decided: snapshots of the game, installations side by side, a mod taken out by
  rebuilding, a mod added with one click** (ADR-0090). Nothing of it is in the program yet.
- **A project with choices in it says so when a new version opens it** (ADR-0098): the game, its
  folders, how many mods and from which day, and three ways on - *Continue*, a new installation with
  the same game folders, or with others. Nothing is deleted. With the same version there is no
  question: the first page has a line with it, and *Start over...* beside. It also says when a game
  folder is gone, a game is at another patch than the one the mods were chosen for, an install or
  a restore stopped half-way, or a game has mods to be taken out first, with *Restore a backup...*
  beside. *Start over...* has a box to forget the game folders too.
- **What cannot run on patch 2.7 is taken out of the selection by itself** (ADR-0093), on a game
  at that patch: a copy of EEex, StickLuaFunctions or StickMultiKit that its own files show to
  be for 2.6 alone, and no other mod. The Conflicts tab says first which release works; what was
  taken out is listed with the reason, and *Put back* is remembered, in `selection-notes.json`
  beside the selection. `--plan-order` only warns. Not tried on a real game.
- **Reporting made for players** (ADR-0089): a form for what went wrong and one for
  what worked, with the diagnostic report as the main thing to attach, and
  docs/TRY-IT.md, in English and Italian. An automatic check says once what a report
  of a problem lacks; the zip attached to either is read and its list planned again. When
  a problem is ours, it is corrected and the reporter is told which version has it.
- **What an install did and when, in a file of its own** (ADR-0086):
  `install-plan/timeline.log` has each component's start, end, duration and outcome, the
  questions with who answered, and says when nothing has come for 1, 5, 10 minutes and
  more. A program killed leaves it. The diagnostic report opens with where the install
  stopped, since when, and why when that is known.
- **Why the plan is as it is** (ADR-0086): `install-plan/why.txt`, from the wizard and from
  `--plan-order`: each mod moved with the rule and who says it, what was left out or is
  still against a rule, each mod no rule placed and why it is where it is, the rules not
  used, your choices, the mods your languages hide.

### Changed
- **The roadmap is one page** (docs/ROADMAP.md): what comes, what waits for someone else, what is
  not planned and why; the old text is in docs/archive/ROADMAP-2026.md.
- **README, the guide and docs/TRY-IT.md say which language to choose** for the mods and for the
  game.
- **The wizard's window can be made small, and remembers its place.** It could not go
  below 910x612. A page that needs more room now scrolls, with *Back*, *Next* and *Open
  the log folder* always in sight; the steps' names give up their width first, and the
  lists keep six rows. Text at 150% or 200% no longer widens the window. It opens where
  it was closed, maximized too; on a screen of another width it keeps its size, not its
  place. The first time it takes a part of the screen. Its size is kept beside the log
  (`window.ini`), not in the project.
- **No window of the wizard opens larger than the screen.** A message too long for it
  scrolls, with what must not be missed and the question in sight below; a question of
  many lines is read in the text, which opens at its end. *Start over* and *Restore a
  backup* scroll and put their buttons on more rows.
- **For who works on the code** (ADR-0099): a test finds the documents' numbers, ADRs and paths that
  are no longer true, another keeps complex functions from growing in number, and `AGENTS.md` is the
  short page for an AI agent. The README said the program needs no library: it carries two.
- **The mouse wheel changes a list's choice only once you clicked it or came to it with
  Tab**: passing over it scrolls the page.
- **Tab brings into sight what it reaches**, a list's current row too.

### Fixed
- **The diagnostic report no longer tells where the game is by its backup** (in 4.5.0 too): the
  game's folder was replaced by a placeholder and its backups', beside it, was not. Nor were
  the folders of WeiDU and mod_installer, chosen by hand or in a cache out of the home, nor,
  in the program's log, the game's when a project was opened again. Now **any other folder is hidden
  too**, as `<ELSEWHERE>`: one nobody thought of is not told. A test looks for
  every folder of a whole install in every file of the zip.
- **Components that do not exist, and wrong names with them**: a `BEGIN` of
  code followed by an assignment (`"a"="%a%"+1`) was read as a component, and a
  number the mod has not stops the whole installation; a component whose name
  runs over several lines was not read at all. In DetailedDescription that put
  every number one off: one component was chosen and WeiDU installed another.
  `VERSION` is now read as WeiDU prints it: empty (`Name: `), without quotes, or
  translated (`@7`), and never taken from a `version` in the code or a text. A
  component is also read where its name is glued to `BEGIN`, stands below a
  blank line or a comment, or is very long.
- **Every button of a conflict is in sight however narrow the *Conflicts* tab is**: on a screen of
  1280x720 *Accept...*, which the ready preset asks for, was past its right edge. A button wider
  than the tab has its text cut in the middle, whole in its tooltip.
- **An answer to a conflict keeps the place and the focus**: the list went back to its top.
- **A preset made in another language is read in yours**: the ready one, made in Italian, had its
  components' Italian names in the conflicts, the plan and the results.
- **The download page says what *Next* waits for** after one mod was retried or supplied by hand,
  and no longer says "Nothing downloaded yet" of mods that are here. An installation that is over
  no longer asks for a backup "before installing", but before installing anything more.
- **Rules that your own order breaks are not said to contradict each other**: the page says that your
  order is kept, that *Fix...* follows a rule, and when it is the downloaded mods that brought them.
  Rules that do contradict each other are still said, under your own order too.
- **The timeline has a component's whole name** where it has a colon ("Mages: smarter ones" was
  "Mages"), and a *Cancel* that falls between two components no longer says the one just
  installed "was being installed".
- **The mods' texts go to the language you play in** (ADR-0100; in 4.5.0 too, always English). A game
  has its texts once for each language, and WeiDU adds a mod's to one of them alone: the wizard
  always said English, so with the game in Italian the mods' texts were missing. Now it is your
  first language that every game of the plan has, else the next, else English; the first page
  shows it, *Play the game in*, and lets you choose another the games have, and it is said before
  and after installing. EET sets the game to it by itself. **An installation
  begun with 4.5.0 goes on in the game's English texts**, and says so: play it in English, or restore the
  backup and install again. With EET and nothing to install in BG:EE, a BG:EE that had mods in another
  language is said before installing: EET would take Baldur's Gate 1's texts in that one.
- **No installation starts in a language the game has not**, from the wizard, or from the command line
  when it is given the game's folder: WeiDU ends there with an error, and says to the system
  that all went well.
- ***Resolve for this component* says why when it can do nothing**: pressed on a component
  whose conflicts are all yours to decide, it did nothing in silence.
- **An EET installation that stopped can be gone on with after closing the program**.
  In 4.5.0 it cannot. BG2:EE is EET by then, or has mods, and the first page refused it: *Next* stayed
  off, and the installation page, the one that resumes, restores and saves the diagnostic
  report, was past it. What this project's own installation put there is now said, not refused;
  one component of somebody else's in it, or no record of it, and it is refused as before, with
  what to do. Killed inside a component, an installation still cannot be gone on with, and says so.
- **No second installation starts beside one still at work** (in 4.5.0 too, it did). Closed by force, the program
  leaves mod_installer going on alone: opened again, *Install* put the same components in twice and
  said "Installed". The page now says that it is at work, waits for it to end, and then says how far it went.
- ***Save diagnostic report...* is in the *Game* menu too**, from any page.
- **An error could be shown as a warning, or not at all** (in 4.5.0 too): the
  conflict report kept one rule per pair of mods, the first in the rule data,
  whatever its severity. Every rule broken is now listed, with its own
  components: the report and the wizard put the rules of one pair and severity
  together, and `--resolve-conflicts` takes them one at a time.
- **A conflict the plan had ended was still shown as to decide**: where the side
  had been moved to the other game's install and removed there, or the rule
  named the folder and the mod was refused under its tp2's name.
- **The installation page no longer says "Installed" when a mod did not go in**: when WeiDU
  cannot read a mod, mod_installer goes on and ends well. The page now names the mod,
  WeiDU's error and what to do, the same as the timeline and the diagnostic report.
- **A rule whose right side lists numbers with `|` was lost without a word**:
  `x(1):y(0|1)` in a rule file was read as two mods there are not, and never
  matched. **85 of BWS-NG's rules written with several mods were ignored** - several
  sides, `|` or `&` - and are now read: more conflicts may be shown, and
  `--resolve-conflicts` may take more out. A rule no reading understands is
  skipped with a warning that says the file, its place in it and the rule. A
  long run of spaces in a rule no longer stops the program for hours.
- **The installation page gives one piece of advice**: after an install, it names the newest
  backup that holds no mod as the one to go back to, not "make a new backup"; one made
  half-way through says it already holds mods. Why an install cannot resume is said once,
  and saving the diagnostic report leaves what the install came to in sight.
- **After a failure the page says which copy of the mod to correct**: the one in the game
  folder, which is what the resumed install reads. It said to download the mod again,
  which changed nothing.
- **A quest mod is no longer "incompatible" with EET_end**: a tp2 that FORBIDs
  EET_end or BP-BGT Worldmap says "install me before it", which the planned
  order does. It was also reported as INCOMPATIBLE COMPONENTS, with "deselect"
  the mod (or EET_end) as the way out; only the order rule remains, broken only
  by the wrong order. BWS-NG has such a rule against EET_end for 27 mods.
- **An error of the rules did not count for the very version they were written with** (in 4.5.0
  too), where BWS-NG records it as `35.21 (master@a083ec2)` or only `master@bee2427`: the copy
  looked newer than that, and the rule out of date. 247 of its 1,319 records are written so.
- **A mod the catalogue does not know stays in "verify by hand" when the plan
  moves it**, with the reason it has no place; "left where you put them" names
  only those that did not move.
- **Only dropbox.com and its own subdomains are taken for Dropbox**: an address on a
  look-alike host (`dropbox.com.example.net`) was used as a direct download, unread,
  instead of as a page. Found by CodeQL; no address of the catalogues is known to do it.
- **A mod nobody places no longer lands before the EET core** (ADR-0085). The
  HPS Portraits Project, whose readme says to install it after EET_end, was
  planned first of all. A mod krion64 does not place now goes by its readme (a
  short list, with the source), by its own ini (`Type`, and category names in
  `After`), by its kind; else, if your list had it before the core, after the
  content mods and before the tweaks, said as *position not known*. Measured: of
  2016 catalogue mods krion64 places 784; chosen first of all, 684 of the others
  would have preceded the core, now 4. On a real 146-mod EET log only HPS moved.
- **The plan says when something would install before the EET core** and may
  not, instead of "verified"; a mod your order or its ini puts above EET no
  longer drags the core late with other mods ahead of it.
- **An option of a group is refused when the group's first option fails its
  requirements**, as WeiDU does (ADR-0092): WeiDU skips it "because it fails its
  requirements" even when its own hold. The first is the option with the lowest
  number, wherever it is in the tp2; only its requirements count, never what its
  body does. Sword Coast Stratagems' #3022 on BG2:EE, and 14 more of its
  components, were said to install and were left out; the plan now says so -
  "WeiDU also asks this of every option in the group: option #3021 needs ..." -
  and orders each option by what the first asks. Measured on 12 real mods
  against WeiDU 251: no option refused that WeiDU installs.
- **Four things found by trying 4.5.0 on a real EET project:**
  - **A mod with groups of options can be unticked by its box.** The first click chose it
    well; the second ticked every option of every group (440 of the 441 components of
    Tweaks Anthology, 279 before), and no click after it unticked the mod.
  - **"EET needs EET_end" has a button that works.** A choice saved by 4.4.0 has EET
    without EET_end, and *install EET_end* was greyed out. For another mod asked for
    without saying which component, the button shows it in the list.
  - **The Linux download opens the log folder and the mods' pages** in your own programs:
    it handed them its own libraries, and they closed without a word (ADR-0058). The
    folder's path is written at the bottom of the window too.
  - **The Conflicts tab fits its width**: a button as long as its components' names pushed
    every *Deselect* out of sight. What WeiDU will leave out has *Deselect all*.
- **While the mod list loads a bar moves over it**, with what is being done: it looked stuck.
- **No more advice to stay on 2.6.6 for EEex**: krion64's warning, written
  before patch 2.7, is shown as a note - EEex 1.1.0 or newer works on 2.7.
- **Two portrait packs on one character are "choose one"**, not an error to
  fix by force: nothing is taken out by `--resolve-conflicts` or recommended,
  and they are listed after the other errors. A rule with no text now says
  where it comes from.
- **Why a component failed is no longer lost to another mod's translation**: with Item
  Randomizer in the plan, whose Hindi file has only `[` for one of WeiDU's phrases, the
  results gave the last thing WeiDU printed while undoing it, not the error.
- **The order is planned again once the mods are downloaded**: their own files say what
  goes before what, and the order page had been planned without them. The question before
  installing said rules were broken "in red on the order page", where nothing was red.
- **A mod that declares no language is no longer said to be missing** ("not staged yet -
  fetch them and plan again") in the output, with its files in place.
- **EET's archive is downloaded once** for EET and EET_end, and so is any
  archive several mods of a run come from.
- **A link made for another system waits for the others** (`Mod_WIN.zip`, an
  `.exe` on Linux or macOS): taken only when nothing else gives the mod.
- **A pinned manifest names the release's tag, not the mod's VERSION** (from
  GitHub too): a tag `v8.0` with VERSION `8.0` was written as `8.0` and did not
  resolve again.
- **The `.pyz` carries its own `LICENSE` and `NOTICE`**, as the other downloads already did; of
  the libraries inside it the licences were there.
- **docs/TRY-IT.md said the program offers a backup; it does not**: *Back up now* is pressed,
  once for each game, and *Install* stays off until then. It also says now how to get past
  SmartScreen and macOS's refusal, how to start the AppImage, what RAR and 7z mods need on
  Linux, the five pages, and that writing to us takes a GitHub account.
- A manifest or catalogue link to one file of a GitHub release still takes the
  latest release, and now says so when that is not the file named.
- **The order page no longer takes you back to the selected row after each move** when
  you had scrolled away, nor when the window is resized. Since 4.4.0 the place was kept
  for an instant and then lost.
- **A .7z or .rar is held to the same limits as a .zip where 7-Zip is not installed**: what
  the unpacker writes is measured while it writes, and it is stopped at 2 GiB or 100,000
  files. A few KB could unpack to any size. Names that lead out of the folder are
  refused before, by bsdtar's list (Windows' own `tar.exe`).
- **A download's name is read as its site means it**: `My%20Mod.zip` is `My Mod.zip`, one
  with a `;` in it is not cut there, and of two names the exact one (`filename*`) is taken.
- **`XDG_CACHE_HOME`, `XDG_STATE_HOME` and `XDG_DATA_HOME` are ignored when they are not
  whole paths**, as their specification says: the data and the log went under the
  folder the program was started in.
- *Move to...* opened 1,703 pixels wide with a long mod name.
- The packages' tests give up a registry or a mirror that has stopped answering, say so
  and ask once more (docs/TESTING.md); one had kept a job silent for 951 seconds. A test
  of the question at the start and one of the timeline no longer fail on a slow machine.
- On macOS two confirmations - closing during an install, stopping a restore - did not
  show their question: it was only in the title, which macOS does not show.
- **A loaded preset ticks its own components and no other, before the download too**
  (ADR-0095). What the program does not know yet was dropped: with one preset of 78
  components, 7. It is kept now, shown as "known once downloaded" and saved, and once
  the mod is here its own files decide.
- **EET without EET_end is said, and one click adds it**: when a list that has not it is
  loaded, on the mods page, and at the top of the installation page, where *Install* then
  asks about it apart, with No as the answer Enter gives. It is not added by itself to a
  loaded list: who installs in two times puts it off.
- **What was chosen and is not in today's list of mods stays in the saved selection**, and
  is named as not going to be installed, on the mods, download and installation pages and
  before installing, until *Forget them* is pressed: a list that loaded badly once, then
  *Next*, lost it. So is what a loaded preset or log
  asks for; from one for another game, what this game's list lacks is left out, and counted. A mod that came with its tp2 under the other of its two names keeps its choice.
- **The installation page no longer stands still while it reads the backups**: each has a
  list of all its game's files, and 12 of a game of 40,000 held the window for up to
  0.9 s at every look. They are read aside; *Install* waits for them, as before.
- When an install starts, the page scrolls all the way to mod_installer's output.

