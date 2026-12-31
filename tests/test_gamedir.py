"""
Game folders, verified before anything is planned onto them (ADR-0026).

The game is identified exactly as WeiDU's GAME_IS does it (WeiDU src/tppe.ml):
`oh1000.are` is BG:EE, `oh6000.are` BG2:EE, `eet.flag` EET - each looked up in
override/ and in chitin.key. EET's own requirements come from its readme: a
clean BG2:EE, and BG:EE with Siege of Dragonspear (`movies/sodcin05.wbm`), which
on GOG/Steam is a DLC archive DlcMerger must merge first.
"""
import struct

import pytest

from iemod_fetch import gamedir
from iemod_fetch.gamedir import identify, key_resources, verify_eet

ARE, TWODA = 0x3F2, 0x3F4
TLK = b"TLK V1  " + struct.pack("<HII", 0, 0, 18)      # a text file with no texts


def chitin(resources):
    """A real KEY V1 file: no BIFs, the given (resref, type) entries."""
    header = b"KEY V1  " + struct.pack("<IIII", 0, len(resources), 24, 24)
    body = b"".join(name.encode().ljust(8, b"\0") + struct.pack("<HI", kind, 0)
                    for name, kind in resources)
    return header + body


def game(tmp_path, name, resources=(), override=(), files=()):
    root = tmp_path / name
    (root / "override").mkdir(parents=True)
    (root / "chitin.key").write_bytes(chitin(list(resources)))
    for item in override:
        (root / "override" / item).write_bytes(b"")
    for item in files:
        path = root / item
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TLK if path.name.lower() == "dialog.tlk" else b"")
    return str(root)


def test_key_resources(tmp_path):
    root = game(tmp_path, "g", resources=[("OH6000", ARE), ("CAMPAIGN", TWODA)])
    assert key_resources(root) == {("oh6000", ARE), ("campaign", TWODA)}


@pytest.mark.parametrize("resources,override,expected", [
    ([("OH1000", ARE)], (), "BGEE"),
    ([("OH1000", ARE), ("OH6000", ARE)], (), "BG2EE"),   # BGEE needs NOT bg2ee
    ([("OH6000", ARE)], (), "BG2EE"),
    ([("OH6000", ARE)], ("EET.flag",), "EET"),
    ([], ("oh1000.are",), "BGEE"),                       # override counts, any case
    ([], (), None),
])
def test_the_game_is_identified_as_weidu_does(tmp_path, resources, override, expected):
    assert identify(game(tmp_path, "g", resources, override)) == expected


def test_a_folder_without_chitin_key_is_not_a_game(tmp_path):
    (tmp_path / "empty").mkdir()
    assert identify(str(tmp_path / "empty")) is None


def bgee(tmp_path, **extra):
    return game(tmp_path, "BGEE", [("OH1000", ARE)], **extra)


def bg2ee(tmp_path, **extra):
    return game(tmp_path, "BG2EE", [("OH6000", ARE)], **extra)


def test_a_clean_pair_with_merged_sod_passes(tmp_path):
    report = verify_eet(bgee(tmp_path, files=["movies/sodcin05.wbm"]), bg2ee(tmp_path),
                        plan_mods={"dlcmerger"})
    assert report.problems == []
    assert report.sod == "merged"


def test_sod_as_a_dlc_archive_needs_dlcmerger_in_the_plan(tmp_path):
    folder, other = bgee(tmp_path, files=["dlc/sod-dlc.zip"]), bg2ee(tmp_path)
    report = verify_eet(folder, other, plan_mods=set())
    assert report.sod == "dlc"
    assert any("DlcMerger" in p for p in report.problems)
    assert verify_eet(folder, other, plan_mods={"dlcmerger"}).problems == []


def test_no_sod_at_all_is_refused(tmp_path):
    report = verify_eet(bgee(tmp_path), bg2ee(tmp_path), plan_mods={"dlcmerger"})
    assert any("Siege of Dragonspear" in p for p in report.problems)


def test_the_folders_must_be_the_right_games(tmp_path):
    swapped = verify_eet(bg2ee(tmp_path), bgee(tmp_path, files=["movies/sodcin05.wbm"]),
                         plan_mods=set())
    assert any("is BG2EE, not BGEE" in p for p in swapped.problems)
    assert any("is BGEE, not BG2EE" in p for p in swapped.problems)


def test_an_eet_game_is_not_a_clean_bg2ee(tmp_path):
    done = game(tmp_path, "EETdone", [("OH6000", ARE)], override=["EET.flag"])
    report = verify_eet(bgee(tmp_path, files=["movies/sodcin05.wbm"]), done,
                        plan_mods=set())
    assert any("already EET" in p for p in report.problems)


def test_a_modded_bg2ee_is_not_clean(tmp_path):
    folder = bg2ee(tmp_path)
    with open(f"{folder}/WeiDU.log", "w") as fh:
        fh.write("~UB/SETUP-UB.TP2~ #0 #0 // Unfinished Business\n")
    report = verify_eet(bgee(tmp_path, files=["movies/sodcin05.wbm"]), folder,
                        plan_mods=set())
    assert any("clean" in p for p in report.problems)


def test_one_folder_cannot_be_both_games(tmp_path):
    folder = bgee(tmp_path, files=["movies/sodcin05.wbm"])
    report = verify_eet(folder, folder, plan_mods=set())
    assert any("same folder" in p for p in report.problems)


def test_the_report_names_what_was_not_checked(tmp_path):
    report = verify_eet(bgee(tmp_path, files=["movies/sodcin05.wbm"]), bg2ee(tmp_path),
                        plan_mods=set())
    assert any("patch" in note for note in report.notes)
    assert "GAME FOLDERS" in report.render()


# ------------------------------- a folder seen through a Flatpak's portal (ADR-0064)
def test_a_folder_through_the_document_portal_gets_the_override_command(monkeypatch):
    monkeypatch.setenv("FLATPAK_ID", "io.github.example.app")
    folder = "/run/user/1000/doc/ab12cd34/Baldur's Gate II Enhanced Edition"
    note = gamedir.portal_note("BG2EE_DIR", folder)
    assert note and "document portal" in note and "experimental" in note
    assert ("flatpak override --user --filesystem=<the folder that holds the game folder> "
            "io.github.example.app") in note
    # and why not the game's folder alone (ADR-0042, amendment)
    assert "not the game's alone" in note and "lost when it closes" in note


def test_the_portals_host_path_fills_the_command_when_it_is_given(monkeypatch):
    monkeypatch.setenv("FLATPAK_ID", "io.github.example.app")
    host = b"/home/me/Baldur's Games/Baldur's Gate II Enhanced Edition"
    monkeypatch.setattr(gamedir.os, "getxattr", lambda path, name: host + b"\0",
                        raising=False)
    note = gamedir.portal_note("BG2EE_DIR", "/run/user/1000/doc/ab12cd34/BG2EE")
    assert ("--filesystem='/home/me/Baldur'\"'\"'s Games' io.github.example.app") in note


@pytest.mark.parametrize(("home", "host", "given"), [
    ("/home/me", "/home/me/BG2EE", "/home/me/BG2EE"),       # not the whole home
    ("/home/me", "/BG2EE", "/BG2EE"),                       # flatpak refuses "/"
    ("/home/me", "/home/BG2EE", "/home/BG2EE"),
    ("/home/me", "/var/home/me/BG2EE", "/var/home/me/BG2EE"),   # Fedora Atomic
    ("/var/home/me", "/home/me/BG2EE", "/home/me/BG2EE"),
    ("/home/me", "/home/me/Games/BG2EE", "/home/me/Games"),
    ("/home/me", "/home/meg/BG2EE", "/home/meg"),           # a name alike, not it
    ("/home/me", "/mnt/d/BG2EE", "/mnt/d")])
def test_the_command_never_gives_the_whole_home(monkeypatch, home, host, given):
    monkeypatch.setattr(gamedir.os.path, "expanduser", lambda _path: home)
    monkeypatch.setattr(gamedir.os, "getxattr", lambda path, name: host.encode(),
                        raising=False)
    note = gamedir.portal_note("BG2EE_DIR", "/run/user/1000/doc/ab12cd34/BG2EE")
    assert f"--filesystem={given} " in note
    assert ("too much to give" in note) is (given == host)


def test_any_other_folder_gets_no_portal_note():
    for folder in (None, "", "/home/me/BG2EE", "/run/user/1000/BG2EE", "C:\\Games\\BG2EE"):
        assert gamedir.portal_note("BG2EE_DIR", folder) is None


def test_the_first_phase_check_says_it(tmp_path):
    report = gamedir.check_folders("BG2EE", None, "/run/user/1000/doc/ab12cd34/BG2EE")
    assert any("document portal" in note for note in report.notes)
    assert report.problems                     # the folder itself is still checked
    plain = gamedir.check_folders("BG2EE", None, str(tmp_path))
    assert not any("document portal" in note for note in plain.notes)


# ------------------------------------------------- the patch level (ROADMAP F7)
def chitin_with(resources, bifs):
    """A KEY V1 file that lists `bifs` too, as the games' own do."""
    names = b"".join(name.encode() + b"\0" for name in bifs)
    at_names, table, at = 24 + 12 * len(bifs), b"", 0
    for name in bifs:
        table += struct.pack("<IIHH", 0, at_names + at, len(name) + 1, 1)
        at += len(name) + 1
    body = b"".join(name.encode().ljust(8, b"\0") + struct.pack("<HI", kind, 0)
                    for name, kind in resources)
    return (b"KEY V1  " + struct.pack("<IIII", len(bifs), len(resources), 24,
                                      at_names + len(names)) + table + names + body)


def patched(root, *bifs):
    path = root + "/chitin.key"
    kind = ("OH6000", ARE) if root.endswith("BG2EE") else ("OH1000", ARE)
    with open(path, "wb") as fh:
        fh.write(chitin_with([kind], bifs))
    return root


@pytest.mark.parametrize("bifs,level", [
    (["data/AREA000A.bif", "data/PATCH25.bif", "data/PATCH26.bif"], "2.6"),
    (["data/PATCH27.bif", "data/PATCH26.bif"], "2.7"),              # the highest, in any order
    (["DATA\\patch26.BIF"], "2.6"),
    # the names in the data folders of two real 2.7 games, BG:EE's and BG2:EE's
    (["data/PATCH20.BIF", "data/PATCH25.BIF", "data/PATCH26.BIF", "data/PATCH27.bif"], "2.7"),
    (["data/patch13.bif", "data/Patch24.bif", "data/Patch25.bif", "data/PATCH26.BIF",
      "data/PATCH27.bif", "data/Patch2.bif"], "2.7"),
    (["data/PATCH28.bif", "data/PATCH27.bif"], None),               # not known yet: not guessed
    (["data/PATCH25.bif"], None),
    (["data/AREA000A.bif"], None),
    (["lang/en_US/data/PATCH27.bif", "data/PATCH27B.bif", "data/xPATCH27.bif"], None),
])
def test_the_patch_level_is_the_highest_patch_bif(tmp_path, bifs, level):
    assert gamedir.patch_level(patched(bg2ee(tmp_path), *bifs)) == level


def test_a_key_that_is_cut_or_missing_has_no_patch_level(tmp_path):
    root = patched(bg2ee(tmp_path), "data/PATCH27.bif")
    with open(root + "/chitin.key", "rb") as fh:
        data = fh.read()
    for cut in (30, 40):
        with open(root + "/chitin.key", "wb") as fh:
            fh.write(data[:cut])
        assert gamedir.patch_level(root) is None
    assert gamedir.patch_level(str(tmp_path / "nowhere")) is None


def test_two_games_of_different_patches_are_warned_of_and_not_refused(tmp_path):
    one = patched(bgee(tmp_path, files=["movies/sodcin05.wbm"]), "data/PATCH26.bif")
    two = patched(bg2ee(tmp_path), "data/PATCH27.bif")
    report = verify_eet(one, two, plan_mods=set())
    assert report.problems == [] and report.patches == ("2.6", "2.7")
    warning, = report.warnings
    assert "BG:EE is 2.6 and BG2:EE is 2.7" in warning
    said = report.render()
    assert "WARNING" in said and "BGEE, patch 2.6" in said and "BG2EE, patch 2.7" in said


def test_the_same_patch_is_no_warning_and_what_is_not_known_is_said(tmp_path):
    one = patched(bgee(tmp_path, files=["movies/sodcin05.wbm"]), "data/PATCH27.bif")
    two = patched(bg2ee(tmp_path), "data/PATCH27.bif")
    report = verify_eet(one, two, plan_mods=set())
    assert report.warnings == []
    note = next(n for n in report.notes if n.startswith("the patch"))
    assert "2.7.0 from 2.7.3" in note and "v2.7.3.0" in note
    patched(two, "data/AREA000A.bif")                     # one of them not known: no comparison
    assert verify_eet(one, two, plan_mods=set()).warnings == []


def test_one_game_alone_says_its_patch(tmp_path):
    report = gamedir.check_folders("BG2EE", None, patched(bg2ee(tmp_path), "data/PATCH26.bif"))
    assert report.patches == (None, "2.6") and report.problems == []
    assert any(n.startswith("the patch") and "BG2:EE is 2.6" in n for n in report.notes)


# ---------------------------------------------------- the review of #194
def test_swapped_folders_do_not_say_the_others_patch(tmp_path):
    one = patched(bgee(tmp_path, files=["movies/sodcin05.wbm"]), "data/PATCH26.bif")
    two = patched(bg2ee(tmp_path), "data/PATCH27.bif")
    report = verify_eet(two, one, plan_mods=set())
    assert report.problems and report.warnings == []
    assert not any("BG:EE is" in n or "BG2:EE is" in n for n in report.notes)
    assert "patch 2.7" in report.render()                # beside the game it really is
    alone = gamedir.check_folders("BGEE", two, None)
    assert not any("BG:EE is" in n for n in alone.notes)


def test_a_key_made_to_fill_the_memory_does_not(tmp_path):
    """20,000 entries that each name the same 64 KiB."""
    import tracemalloc
    root = bg2ee(tmp_path)
    count, names = 20_000, b"a" * 65_535
    table = b"".join(struct.pack("<IIHH", 0, 24 + 12 * count, 65_535, 1) for _ in range(count))
    with open(root + "/chitin.key", "wb") as fh:
        fh.write(b"KEY V1  " + struct.pack("<IIII", count, 0, 24, 24 + 12 * count) + table + names)
    tracemalloc.start()
    assert gamedir.patch_level(root) is None
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 5_000_000, peak
