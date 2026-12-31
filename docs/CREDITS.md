# Credits

This program stands on other people's work. Below, for each project: who made
it, under what licence, what is used here and how, and the version it was read
at. **None of the code of the projects in the first three tables is in the program**; what a
release carries is in the fourth. The repository also holds short excerpts of mods
and data for the tests: they are listed [below](#excerpts-kept-for-the-tests), each
under its own licence. Three words are used:

- **data at run time**: downloaded to the player's computer from its own
  repository, never copied into ours or into a release;
- **run**: a program of theirs is started as it is;
- **ideas, facts**: something learned by reading it, written here in our own
  words and code, and checked again at its source where it is a fact.

Thank you to all of them, to the hundreds of authors whose mods this only
downloads and orders, and to the players who report what goes wrong.

## What the program needs to work

| Project | By | Licence | What is used | Read at |
|---|---|---|---|---|
| [WeiDU](https://github.com/WeiDUorg/weidu) | Westley Weimer and the WeiDU contributors | GPL-2.0 | run; its rules for a tp2 and WeiDU.log, as facts | 251 |
| [mod_installer](https://github.com/dark0dave/mod_installer) | dark0dave | GPL-3.0 | run, and shipped unchanged beside the wizard with its licence and source offer | 16.0.0 |
| [EEex](https://github.com/Bubb13/EEex) | Bubb13 | no licence file at a6d21ab | how it is started and what its components are, as facts | v1.3.1 |
| [EET](https://github.com/Gibberlings3/EET) | K4thos and contributors | GPL-3.0 (its readme) | the mod itself is downloaded like any other; how it installs, as facts | v14.1, v15.0 |
| [lcc-docs](https://github.com/RiwsPy/lcc-docs) (La Couronne de Cuivre) | RiwsPy and contributors | MIT | data at run time: where mods are, their kinds, games and status | see `datasync` in each run |
| [BigWorldSetup Next-Generation](https://github.com/Selphira/BigWorldSetup-Next-Generation) | Selphira and contributors, after BigWorldSetup | GPL-3.0 | data at run time: order, conflict and dependency rules, and each mod's components with their names (ADR-0096). Ideas: an order edited by component | the same |
| [krion64's Infinity Mod Forge](https://github.com/krion64/krion64.github.io) | krion64 and its contributors | MIT | data at run time: categories, order, components, weekly release scan | the same |

## What it speaks

| Project | By | Licence | What is used | Read at |
|---|---|---|---|---|
| [Project Infinity](https://github.com/ALIENQuake/ProjectInfinity) | ALIENQuake (AL\|EN) | no licence file | its formats, from its wiki: a mod's metadata ini, the Sorting Order, a list of labels | 0.10.7 |
| [Infinity Orchestrator (BIO)](https://github.com/Born2BSalty/Born2BSaltys_Infinity_Orchestrator) | Born2BSalty | GPL-3.0 | its share code's format, and its note of a prompt's answer in WeiDU.log. Ideas: the patch level read from the game | 33800cc |

## Ideas

| Project | By | Licence | What we learned | Read at |
|---|---|---|---|---|
| [Infinity Mod Runner](https://github.com/Anprionsa/infinity-mod-runner) | Anprionsa | MIT | backups checked, an install resumed, WeiDU.log against what WeiDU said | docs/GUI-AUDIT.md |
| [Chriz Easy BG](https://github.com/Chrizhermann/chriz-bg-collection) | Chrizhermann | MIT | an answer sent only when its question shows; the checks before an install; downloads done by hand | 508256a |
| [Candlekeep](https://github.com/sad0/Candlekeep) | sad0 | PolyForm Noncommercial 1.0.0 | looking for what patch 2.7 breaks. Its catalogue is **not** used: it is under the same licence, which is not for every use this program allows, and the copy published for players (Candlekeep-releases) has no licence file. Permission has not been asked yet | a46513f |
| [Sado Engine](https://github.com/sad0/SadoEngine-releases) | sad0 | no licence file | read in its public documents only: mods handled one by one, a screen the player arranges (ADR-0090). Nothing of it is here | 8888dad |
| [IEX](https://github.com/sad0/IEX) | sad0 | GPL-3.0 | facts on how it installs and starts, so that it is recognised (ADR-0088) | v0.6.13 |
| [IESDP](https://github.com/Gibberlings3/iesdp) | the Gibberlings Three community | all rights reserved (its legal page) | the game's file formats, as facts; no text of it | docs/ADR.md |
| [WeiDU Install Tool](https://github.com/InfinityTools/WeiduInstallTool) | Argent77 | Apache-2.0 | how another program starts WeiDU | docs/GUI-AUDIT.md |

The decisions that came from each are in [`ADR.md`](ADR.md), with the file and
the version read, and in [`GUI-AUDIT.md`](GUI-AUDIT.md).

## What a release carries, or runs

Each is unmodified, and its licence is inside the release that carries it.

| | By | Licence | Where |
|---|---|---|---|
| Python | the Python Software Foundation | PSF | the bundles |
| [filelock](https://github.com/tox-dev/filelock) | its contributors | MIT | everywhere, the `.pyz` too |
| [publicsuffixlist](https://github.com/ko-zu/psl) and the Public Suffix List | ko-zu; Mozilla and contributors | MPL-2.0 | everywhere, the `.pyz` too |
| [Qt and PySide6](https://doc.qt.io/qtforpython-6/) | The Qt Company and contributors | LGPL-3.0 | the wizard, as separate libraries |
| [mod_installer](https://github.com/dark0dave/mod_installer) | dark0dave | GPL-3.0 | beside the wizard; its source is with each release |
| [PyInstaller](https://pyinstaller.org) | its contributors | GPL-2.0 with an exception for what it builds | its start-up program, in the bundles |
| [The AppImage runtime](https://github.com/AppImage/type2-runtime) | the AppImage project | MIT, with the libraries its notice lists | the AppImage |
| [Inno Setup](https://jrsoftware.org/isinfo.php) | Jordan Russell and Martijn Laan | its own licence | the Windows installer |
| libarchive's `bsdtar`, `unar`, 7-Zip | their authors | their own | not carried: run when the computer has them, to open archives |

## Excerpts kept for the tests

They are read by the tests and are in none of the files this project builds: the source
archive (`iemod_fetch-*.tar.gz`) leaves the `tests` folder out for this reason. GitHub's
own "Source code" archives are the whole repository, tests included.

| In the repository | From | Licence there |
|---|---|---|
| `tests/data/eetmock/Mods/eet`, `EET_end` | EET, Gibberlings3/EET at 6e51624 | GPL-3.0 (its readme) |
| a few lines in `tests/test_constraints.py`, `test_eet_layout.py`, `test_real_weidu.py` | EET: how it looks at WeiDU.log, asks for the BG:EE folder and writes its flag | GPL-3.0 (its readme) |
| `.../DlcMerger` | A7-DlcMerger (Argent77) at 8899fdb | CC BY-SA 4.0 (its readme) |
| `.../ascension` | Ascension (David Gaider, DavidW and others) at 990b0f4 | no licence file; its readme lets it be passed on, with credit |
| `.../rules` | one rule of BigWorldSetup Next-Generation | GPL-3.0 |
| `tests/data/krion`, `lcc-sample.json` | krion64's Forge; lcc-docs | MIT |
| `tests/data/italian_failure/setup.tra` | six lines of EET's Italian texts | GPL-3.0 (its readme) |
| `tests/data/mod_installer-16.0.0-parser.toml` | mod_installer's default settings | GPL-3.0 |
| `tests/data/winget` | winget-cli's manifest schemas (Microsoft) | MIT, its text beside them |

The mods' are the few lines by which each says what it needs and refuses, as
their authors wrote them. Sword Coast Stratagems, Tweaks Anthology, EE Fixpack and the
two Unfinished Business ask in their readmes not to be redistributed without their
authors' consent: what stands for them in `eetmock` was written for these tests, and only
the tp2's name, the component numbers and some of what each asks for are theirs. The program's
own settings for mod_installer (`iemod_fetch/mi_parser.py`, `prompts.py`) repeat its short
lists of default words ("choose", "enter", "installing"...), since a settings file
replaces them all. `packaging/appimage/excludelist` is
AppImageCommunity/pkg2appimage's (Simon Peter and contributors, MIT:
`excludelist.LICENSE` beside it), used when the AppImage is built.

## How this is made

iemod-fetch is made with the help of an AI, Claude. The last word is the owner's.

## Something missing or wrong?

If your work is here and is described badly, is used in a way you do not want,
or should be here and is not, please open an issue: it will be corrected.
