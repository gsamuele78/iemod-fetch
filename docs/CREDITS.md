# Credits

This program stands on other people's work. Below, for each project: who made
it, under what licence, what is used here and how, and the version it was read
at. **No code of these projects is in this repository.** Three words are used:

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
| [EET](https://github.com/Gibberlings3/EET) | K4thos and contributors | GPL-3.0 (its readme) | the mod itself is downloaded like any other; how it installs, as facts | v14.1, v15.0 |
| [lcc-docs](https://github.com/RiwsPy/lcc-docs) (La Couronne de Cuivre) | RiwsPy and contributors | MIT | data at run time: where mods are, their kinds, games and status | see `datasync` in each run |
| [BigWorldSetup Next-Generation](https://github.com/Selphira/BigWorldSetup-Next-Generation) | Selphira and contributors, after BigWorldSetup | GPL-3.0 | data at run time: order, conflict and dependency rules. Ideas: an order edited by component | the same |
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
| [Candlekeep](https://github.com/sad0/Candlekeep) | sad0 | PolyForm Noncommercial 1.0.0 | looking for what patch 2.7 breaks. Its catalogue is **not** used: it has no licence, and permission has not been given | a46513f |
| [IEX](https://github.com/sad0/IEX) | sad0 | GPL-3.0 | facts on how it installs and starts, so that it is recognised (ADR-0088) | v0.6.13 |
| [IESDP](https://github.com/Gibberlings3/iesdp) | the Gibberlings Three community | see its site | the game's file formats, as facts | docs/ADR.md |

The decisions that came from each are in [`ADR.md`](ADR.md), with the file and
the version read, and in [`GUI-AUDIT.md`](GUI-AUDIT.md).

## How this is made

This project is developed with the help of Claude, an AI by Anthropic: code,
tests and documents are written with it, under the direction of the maintainer,
who decides what goes in. Commits say so.

## Something missing or wrong?

If your work is here and is described badly, is used in a way you do not want,
or should be here and is not, please open an issue: it will be corrected.
