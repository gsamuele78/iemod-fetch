# Draft: a post for the Gibberlings3 forum

A draft for the maintainer to change and post, or not. Nothing here is posted by a
program. Check the version, and that what is "not tried" is still so.

---

**[Tool] iemod-fetch: download, order and install a mod list for EET, BG:EE and BG2:EE (Windows, Linux) - testers wanted**

Hi all,

iemod-fetch is a free, open source (MIT) tool with a step by step window. You choose the
mods; it downloads them from their own pages, puts them in order, shows what conflicts
with what and why, and runs WeiDU through dark0dave's mod_installer. When it does not
know something it says so instead of guessing.

**What I am asking.** It has many tests, but they run on EET's own files and on small
made-up games. **No full EET install has been confirmed on a real game with version 4.6.0
yet.** I need people to try it on a *copy* of their games and say how it went, good or bad.

**What is not known yet**
- a complete EET install, from two clean games to a game that starts and plays;
- a large list (100 mods and more) from start to end;
- the mods' texts in a real game played in another language than English: up to 4.5.0 they went into
  the English texts, and were missing;
- Windows and Linux desktops other than the ones the automatic tests use;
- macOS: the newest release has no file for it.

**What to expect**
- It wants a backup before it installs, and can put it back.
- Some mods can only be downloaded by hand; it tells you which, and takes the file.
- Its order comes from community data. It is not better than the authors' own readmes:
  where they disagree, believe the readme, and tell me.

**How to try it**: https://github.com/gsamuele78/iemod-fetch/blob/main/docs/TRY-IT.md
(English and Italian). Start with EET alone or two or three small mods.

**How to report**: *Save diagnostic report...* makes a zip with your names removed. Look
inside, then attach it to an issue. Nothing is ever sent by itself.

**Thanks.** This stands on the work of others: WeiDU, mod_installer (dark0dave), EET
(K4thos), lcc-docs (RiwsPy), BigWorldSetup Next-Generation (Selphira), krion64's Infinity
Mod Forge, Project Infinity (AL|EN), Infinity Orchestrator (Born2BSalty), Candlekeep and
IEX (sad0), and every mod author here. If you would rather your mod were handled
differently, please say so.

It is developed with the help of Claude, an AI, with automatic tests for every change.

Download: https://github.com/gsamuele78/iemod-fetch/releases/latest
