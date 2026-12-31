"""
Game folders, verified before a plan is installed onto them (ADR-0026).

Which game a folder holds is decided exactly as WeiDU's GAME_IS decides it
(WeiDU src/tppe.ml, PE_GameIs): by whether a marker resource exists, looked up
in override/ first and then in chitin.key -

    BGEE   oh1000.are, and not oh6000.are, and not eet.flag
    BG2EE  oh6000.are, and not eet.flag
    EET    eet.flag  (written to override/ by the EET core, EET.tp2:2797)

EET's own requirements come from its readme (readme-EET.html): the core needs
"a clean BG2:EE installation"; the BG:EE side needs Siege of Dragonspear, which
EET verifies through `movies/sodcin05.wbm`, and which GOG and Steam ship as a
DLC archive that DlcMerger must merge before any other mod. DlcMerger looks for
`sod-dlc.zip` in the game folder, `dlc/` and `workshop/` (as `.mod`) - and in
the user's documents folder, which is not looked at here.

The patch level is read as Infinity Orchestrator's rule reads it: the highest nn
of the data/PATCHnn.bif chitin.key lists, 26 for 2.6 and 27 for 2.7. Two real
2.7 games have the files so named; that their chitin.key lists them is not
confirmed yet (ROADMAP F7). It does not tell 2.7.0 from 2.7.3. So two games of
an EET at different levels are warned of, never refused.

Not checked, and said so: the patch's last number (EET v15 asks for v2.7.3.0),
and whether the game data is intact.
"""
import contextlib
import os
import re
import shlex
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field

_MAX_KEY_BYTES = 64 * 1024 * 1024
_MAX_RESOURCE_BYTES = 16 * 1024 * 1024
_MAX_BIF_NAME = 260                   # Windows' longest path, which the games were made for
_TYPES = {"spl": 0x3EE, "ids": 0x3F0, "are": 0x3F2, "2da": 0x3F4}
MARKERS = {"bgee": "oh1000.are", "bg2ee": "oh6000.are", "eet": "eet.flag"}
PATCHES = {26: "2.6", 27: "2.7"}      # any other number: not known, not guessed
_PATCH_BIF = re.compile(r"data/patch(\d{1,4})\.bif")
ASKS = "EET v15 asks for v2.7.3.0 of both games, v14.1 for v2.6.6.0"
SOD_MOVIE = os.path.join("movies", "sodcin05.wbm")
SOD_ARCHIVES = (("sod-dlc.zip",), ("dlc", "sod-dlc.zip"), ("workshop", "sod-dlc.mod"))


def _find(root: str, *parts: str) -> str | None:
    """A path under `root`, each part matched case-insensitively (Linux)."""
    current = root
    for part in parts:
        direct = os.path.join(current, part)
        if os.path.exists(direct):
            current = direct
            continue
        try:
            match = next((e for e in os.listdir(current) if e.lower() == part.lower()),
                         None)
        except OSError:
            return None
        if match is None:
            return None
        current = os.path.join(current, match)
    return current


def key_resources(game_dir: str) -> set[tuple[str, int]]:
    """(resref, type) of every resource chitin.key lists; empty if unreadable."""
    path = _find(game_dir, "chitin.key")
    if path is None or os.path.getsize(path) > _MAX_KEY_BYTES:
        return set()
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 24 or data[:8] != b"KEY V1  ":
        return set()
    _bifs, count, _bif_offset, offset = struct.unpack_from("<IIII", data, 8)
    out: set[tuple[str, int]] = set()
    for i in range(count):
        start = offset + 14 * i
        if start + 14 > len(data):
            break
        name = data[start:start + 8].split(b"\0", 1)[0].decode("latin-1").lower()
        (kind,) = struct.unpack_from("<H", data, start + 8)
        out.add((name, kind))
    return out


def _key(game_dir: str) -> bytes | None:
    path = _find(game_dir, "chitin.key")
    if path is None or os.path.getsize(path) > _MAX_KEY_BYTES:
        return None
    with open(path, "rb") as fh:
        data = fh.read()
    return data if len(data) >= 24 and data[:8] == b"KEY V1  " else None


def _bif_names(key: bytes) -> Iterator[str]:
    """The BIFFs chitin.key lists, as paths with '/', lower case. One at a
    time, and none longer than a path may be: the entries of a key made badly
    may all name the same 64 KiB."""
    bifs, _count, table, _offset = struct.unpack_from("<IIII", key, 8)
    for entry in range(table, table + 12 * bifs, 12):
        if entry + 12 > len(key):
            break
        _length, at, size, _where = struct.unpack_from("<IIHH", key, entry)
        if size <= _MAX_BIF_NAME:
            yield (key[at:at + size].split(b"\0", 1)[0].decode("latin-1")
                   .replace("\\", "/").lower())


def patch_level(game_dir: str) -> str | None:
    """"2.6" or "2.7", by the highest data/PATCHnn.bif chitin.key lists; None
    when it lists none, or a number not known here (module doc)."""
    data = _key(game_dir)
    found = (_PATCH_BIF.fullmatch(name) for name in _bif_names(data)) if data else ()
    return PATCHES.get(max((int(m[1]) for m in found if m), default=0))


def read_resource(game_dir: str, resource: str) -> bytes | None:
    """
    A resource as the game sees it: override/ first, else the BIFF that
    chitin.key points to - the lookup WeiDU's load_resource makes. None when
    it is in neither, or its BIFF is compressed (BIFC, classic games only) or
    unreadable: nothing is guessed.
    """
    override = _find(game_dir, "override", resource)
    if override is not None and os.path.isfile(override):
        if os.path.getsize(override) > _MAX_RESOURCE_BYTES:
            return None
        with open(override, "rb") as fh:
            return _plain(fh.read())
    name, _dot, ext = resource.lower().rpartition(".")
    data = _key(game_dir)
    if data is None or ext not in _TYPES:
        return None
    bifs, count, bif_offset, offset = struct.unpack_from("<IIII", data, 8)
    for i in range(count):
        start = offset + 14 * i
        if start + 14 > len(data):
            return None
        if data[start:start + 8].split(b"\0", 1)[0].decode("latin-1").lower() != name:
            continue
        kind, locator = struct.unpack_from("<HI", data, start + 8)
        if kind != _TYPES[ext]:
            continue
        return _plain(_from_bif(game_dir, data, bifs, bif_offset, locator))
    return None


def _plain(data: bytes | None) -> bytes | None:
    """None for an XOR-encrypted 2DA/IDS (classic games: it starts FF FF):
    WeiDU decrypts those; read as text, one would look nearly empty."""
    return None if data is None or data[:2] == b"\xff\xff" else data


def _from_bif(game_dir: str, key: bytes, bifs: int, bif_offset: int,
              locator: int) -> bytes | None:
    index, file_index = locator >> 20, locator & 0x3FFF
    entry = bif_offset + 12 * index
    if index >= bifs or entry + 12 > len(key):
        return None
    _length, name_offset, name_length, _where = struct.unpack_from("<IIHH", key, entry)
    relative = key[name_offset:name_offset + name_length].split(b"\0", 1)[0]
    parts = relative.decode("latin-1").replace("\\", "/").split("/")
    # A BIFF lives under the game folder: no parent, drive, stream or root part.
    if any(p == ".." or ":" in p for p in parts):
        return None
    parts = [p for p in parts if p not in ("", ".")]
    path = _find(game_dir, *parts) if parts else None
    if path is None or not os.path.isfile(path):
        return None
    with open(path, "rb") as fh:
        header = fh.read(20)
        if len(header) < 20 or header[:8] != b"BIFFV1  ":
            return None
        files, _tilesets, table = struct.unpack_from("<III", header, 8)
        if table + 16 * files > os.fstat(fh.fileno()).st_size:     # a damaged BIFF
            return None
        fh.seek(table)
        entries = fh.read(16 * files)
        for i in range(len(entries) // 16):
            res_locator, res_offset, size, _kind = struct.unpack_from("<IIIH", entries, 16 * i)
            if res_locator & 0x3FFF == file_index:
                if size > _MAX_RESOURCE_BYTES:
                    return None
                fh.seek(res_offset)
                blob = fh.read(size)
                return blob if len(blob) == size else None
    return None


def spell_files(game_dir: str) -> set[str]:
    """Every SPL resref the game has, in override/ or chitin.key, lower case."""
    names = {name for name, kind in key_resources(game_dir) if kind == _TYPES["spl"]}
    override = _find(game_dir, "override")
    if override is not None and os.path.isdir(override):
        names.update(entry[:-4].lower() for entry in os.listdir(override)
                     if entry.lower().endswith(".spl"))
    return names


def _exists(game_dir: str, resource: str, keys: set[tuple[str, int]]) -> bool:
    if _find(game_dir, "override", resource):
        return True
    name, _dot, ext = resource.lower().rpartition(".")
    return ext in _TYPES and (name, _TYPES[ext]) in keys


def identify(game_dir: str) -> str | None:
    """BGEE, BG2EE, EET, or None - WeiDU's GAME_IS rules, nothing else."""
    if not os.path.isdir(game_dir) or _find(game_dir, "chitin.key") is None:
        return None
    keys = key_resources(game_dir)
    has = {game: _exists(game_dir, marker, keys) for game, marker in MARKERS.items()}
    if has["eet"]:
        return "EET"
    if has["bg2ee"]:
        return "BG2EE"
    if has["bgee"]:
        return "BGEE"
    return None


def same_folder(one: str, other: str) -> bool:
    """By what the disk says where both are there: a link, macOS' capitals."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        pass
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def installed_components(game_dir: str) -> int:
    path = _find(game_dir, "WeiDU.log")
    if path is None:
        return 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        return sum(1 for line in fh if line.startswith("~"))


def sod_state(bgee_dir: str) -> str:
    """'merged' (EET's own check passes), 'dlc' (an archive to merge), 'none'."""
    if _find(bgee_dir, *SOD_MOVIE.split(os.sep)):
        return "merged"
    if any(_find(bgee_dir, *parts) for parts in SOD_ARCHIVES):
        return "dlc"
    return "none"


GO_ON = ("the installation page goes on from there, or says what came of it; for a new "
         "installation, restore its backup first")


@dataclass
class GameReport:
    bgee: str
    bg2ee: str
    games: tuple[str | None, str | None] = (None, None)
    sod: str = "none"
    patches: tuple[str | None, str | None] = (None, None)      # patch_level's
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)          # said, never a refusal
    notes: list[str] = field(default_factory=list)

    def _patch_note(self) -> None:
        """What is known of the patch level, and what is not: of the game each
        folder is for, not of another found in it."""
        known = [f"{name} is {level}"
                 for name, wanted, game, level in zip(("BG:EE", "BG2:EE"), ("BGEE", "BG2EE"),
                                                      self.games, self.patches, strict=True)
                 if level and game == wanted]
        self.notes.append(
            f"the patch level ({ASKS})" if not known else
            f"the patch's last number ({' and '.join(known)}, by the highest data/PATCHnn.bif "
            f"in chitin.key, which does not tell 2.7.0 from 2.7.3; {ASKS})")

    def render(self) -> str:
        def said(which: int) -> str:
            level = self.patches[which]
            return (self.games[which] or "not a known game") + (f", patch {level}" if level else "")
        lines = [("GAME FOLDERS (identified as WeiDU's GAME_IS does; EET's readme "
                 "for what it needs)"),
                 (f"  BGEE_DIR  {self.bgee}: {said(0)}"
                 f", Siege of Dragonspear {self.sod}"),
                 f"  BG2EE_DIR {self.bg2ee}: {said(1)}"]
        lines += [f"  PROBLEM  {p}" for p in self.problems]
        lines += [f"  WARNING  {w}" for w in self.warnings]
        lines += [f"  not checked: {n}" for n in self.notes]
        if not self.problems:
            lines.append("  both folders are what an EET install needs")
        return "\n".join(lines)


def verify_eet(bgee_dir: str, bg2ee_dir: str, plan_mods: set[str],
               begun: bool = False, else_say: str = "") -> GameReport:
    """The two folders an EET plan installs onto, against EET's requirements.
    `begun`: that very plan's install was begun in them, so what it put in
    BG2:EE is said and refuses nothing - it could never be gone on with.
    `else_say`: added where the mods in it do refuse."""
    report = GameReport(bgee_dir, bg2ee_dir,
                        games=(identify(bgee_dir), identify(bg2ee_dir)),
                        patches=(patch_level(bgee_dir), patch_level(bg2ee_dir)))
    for label, folder, wanted, found in (("BGEE_DIR", bgee_dir, "BGEE", report.games[0]),
                                         ("BG2EE_DIR", bg2ee_dir, "BG2EE",
                                          report.games[1])):
        if not os.path.isdir(folder):
            report.problems.append(f"{label} {folder} does not exist")
        elif _find(folder, "chitin.key") is None:
            report.problems.append(f"{label} {folder} has no chitin.key: not a game folder")
        elif found == "EET" and wanted == "BG2EE" and begun:
            report.notes.append(f"{label} {folder} is EET already, by this project's own "
                                f"installation: {GO_ON}")
        elif found == "EET":
            report.problems.append(f"{label} {folder} is already EET (override/EET.flag): "
                                   f"EET installs onto a clean BG2:EE{else_say}")
        elif found != wanted:
            report.problems.append(f"{label} {folder} is {found or 'no known game'}, "
                                   f"not {wanted}")
    if os.path.realpath(bgee_dir) == os.path.realpath(bg2ee_dir):
        report.problems.append("BGEE_DIR and BG2EE_DIR are the same folder: EET needs "
                               "two separate games")
    there = installed_components(bg2ee_dir) if report.games[1] == "BG2EE" else 0
    if there and begun:
        report.notes.append(f"BG2EE_DIR has {there} component(s) of this project's own "
                            f"installation: {GO_ON}")
    elif there:
        report.problems.append(f"BG2EE_DIR already has {there} "
                               f"component(s) in its WeiDU.log: EET's core requires a "
                               f"clean BG2:EE (EET readme){else_say}")
    if report.games[0] == "BGEE":
        report.sod = sod_state(bgee_dir)
        if report.sod == "dlc" and "dlcmerger" not in plan_mods:
            report.problems.append("Siege of Dragonspear is a DLC archive here (GOG/Steam): "
                                   "DlcMerger #1 must be the first mod of the BGEE plan")
        elif report.sod == "none":
            report.problems.append(f"no Siege of Dragonspear in {bgee_dir} "
                                   f"({SOD_MOVIE} missing, no sod-dlc archive): EET "
                                   f"needs BG:EE with SoD")
    one, two = report.patches
    if report.games == ("BGEE", "BG2EE") and one and two and one != two:
        report.warnings.append(f"the two games are not at the same patch: BG:EE is {one} and "
                               f"BG2:EE is {two}, by the data/PATCHnn.bif each lists. {ASKS}. "
                               f"The install is not stopped for this: check the versions the "
                               f"games themselves show")
    report._patch_note()
    report.notes.append("whether the game data itself is intact")
    return report


# Where a Flatpak sees a folder the player chose through the file portal:
# the document portal's FUSE mount (ADR-0064)
PORTAL_PATH = re.compile(r"^/run/user/\d+/doc/")
HOST_PATH_XATTR = "user.document-portal.host-path"


def portal_note(label: str, folder: str | None) -> str | None:
    """A note for a game folder seen through the document portal, with the
    command that gives the Flatpak the folder holding it; None for any other
    folder. Not the game's folder alone: what is beside it is then the
    sandbox's memory (ADR-0042, amendment). The game's alone, though, when what
    holds it is the home or wider: the backups are in the app's data anyway,
    and flatpak refuses "/". An install through the portal is
    measured on synthetic games only (ADR-0064, amendment)."""
    if not folder or not PORTAL_PATH.match(folder):
        return None
    host = None
    with contextlib.suppress(OSError, AttributeError):   # older portals: no attribute
        host = os.fsdecode(os.getxattr(folder, HOST_PATH_XATTR)).rstrip("\0") or None
    app = os.environ.get("FLATPAK_ID") or "<the app's ID>"
    parent = os.path.dirname(host.rstrip("/")) if host else ""
    alone = bool(parent) and _whole_home(parent)
    target = shlex.quote(host.rstrip("/") if alone else parent) if host else \
        "<the folder that holds the game folder>"
    why = (f"Only the game's folder, because what holds it, {parent}, is too much to give: "
           f"anything written beside the game would be lost when the Flatpak closes (its "
           f"backups are not, they are in the app's own data)") if alone else (
           "Give the folder that holds the game, not the "
           "game's alone: what is written beside the game would stay in the sandbox's "
           "memory and be lost when it closes")
    return (f"{label} is seen through the Flatpak document portal ({folder}); an install "
            f"there is tried on test games only (the Flatpak is experimental). To give the "
            f"Flatpak your folders directly, close it, run "
            f"`flatpak override --user --filesystem={target} {app}`, start it again "
            f"and choose the folder again. {why}")


def _whole_home(folder: str) -> bool:
    """The player's home, or a folder that holds it (/, /home). Fedora Atomic's
    home is /var/home, by its other name /home."""
    def plain(path: str) -> str:
        path = path.rstrip("/") + "/"
        return path[4:] if path.startswith("/var/home/") else path
    return plain(os.path.expanduser("~")).startswith(plain(folder))


def check_folders(game: str, bgee_dir: str | None,
                  bg2ee_dir: str | None, begun: bool = False, else_say: str = "") -> GameReport:
    """
    The folders a game needs, before anything is chosen (the wizard's first
    phase): EET needs a BG:EE and a clean BG2:EE (verify_eet), BGEE and BG2EE
    one folder of that game. A Siege of Dragonspear still in its DLC archive is
    a note here - DlcMerger is then needed first, which the plan checks later.
    A folder seen through a Flatpak's document portal is a note too. `begun`,
    `else_say`: verify_eet's.
    """
    report = _check_folders(game, bgee_dir, bg2ee_dir, begun, else_say)
    for label, folder in (("BGEE_DIR", bgee_dir), ("BG2EE_DIR", bg2ee_dir)):
        note = portal_note(label, folder)
        if note:
            report.notes.insert(0, note)
    return report


def _check_folders(game: str, bgee_dir: str | None,
                   bg2ee_dir: str | None, begun: bool, else_say: str) -> GameReport:
    game = game.upper()
    if game == "EET" and not (bgee_dir and bg2ee_dir):
        report = GameReport(bgee_dir or "", bg2ee_dir or "")
        report.problems += [f"{label}: no folder chosen" for label, folder in
                            (("BGEE_DIR", bgee_dir), ("BG2EE_DIR", bg2ee_dir)) if not folder]
        return report
    if game == "EET":
        report = verify_eet(bgee_dir or "", bg2ee_dir or "", plan_mods={"dlcmerger"}, begun=begun,
                            else_say=else_say)
        if report.sod == "dlc":
            report.notes.insert(0, "Siege of Dragonspear is a DLC archive here (GOG/"
                                   "Steam): DlcMerger #1 will be needed first")
        return report
    if game not in ("BGEE", "BG2EE"):
        report = GameReport(bgee_dir or "", bg2ee_dir or "")
        report.problems.append(f"unknown game {game!r}: EET, BGEE or BG2EE")
        return report
    label, folder = ("BGEE_DIR", bgee_dir) if game == "BGEE" else ("BG2EE_DIR", bg2ee_dir)
    found = identify(folder) if folder and os.path.isdir(folder) else None
    report = GameReport(bgee_dir or "", bg2ee_dir or "",
                        games=(found, None) if game == "BGEE" else (None, found))
    if not folder:
        report.problems.append(f"{label}: no folder chosen")
    elif not os.path.isdir(folder):
        report.problems.append(f"{label} {folder} does not exist")
    elif _find(folder, "chitin.key") is None:
        report.problems.append(f"{label} {folder} has no chitin.key: not a game folder")
    elif found == "EET":
        report.problems.append(f"{label} {folder} is EET (override/EET.flag), not {game}")
    elif found != game:
        report.problems.append(f"{label} {folder} is {found or 'no known game'}, not {game}")
    if game == "BGEE" and found == "BGEE":
        report.sod = sod_state(folder or "")
    level = patch_level(folder) if folder else None
    report.patches = (level, None) if game == "BGEE" else (None, level)
    report._patch_note()
    report.notes.append("whether the game data itself is intact")
    return report
