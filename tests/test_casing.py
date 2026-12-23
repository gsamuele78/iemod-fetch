"""
The mods folder lower-cased for mod_installer on Linux (casing.py, ADR-0022
amendment): every name at any depth, the deepest first; the folder's own
hidden entries kept; links renamed, never followed; two names that would
become one refused before anything is renamed; a second run changes nothing.
"""
import os
import sys

import pytest

from iemod_fetch import casing
from iemod_fetch.errors import ConfigError


def tree(root, paths):
    for path in paths:
        full = root / path
        full.parent.mkdir(parents=True, exist_ok=True)
        if path.endswith("/"):
            full.mkdir(exist_ok=True)
        else:
            full.write_text(path)


def names(root):
    return sorted(os.path.relpath(os.path.join(here, n), root)
                  for here, dirs, files in os.walk(root) for n in dirs + files)


def test_every_name_at_any_depth_is_lower_cased(tmp_path):
    tree(tmp_path, ["EET/EET.TP2", "EET/Lib/Macro.TPA", "EET_end/eet_end.tp2",
                    "DlcMerger/DlcMerger.tp2", "ub/setup-ub.tp2"])
    assert casing.mixed_case(str(tmp_path)) == sorted([
        "DlcMerger", os.path.join("DlcMerger", "DlcMerger.tp2"), "EET",
        os.path.join("EET", "EET.TP2"), os.path.join("EET", "Lib"),
        os.path.join("EET", "Lib", "Macro.TPA"), "EET_end"])
    done = casing.lowercase_tree(str(tmp_path))
    assert len(done) == 7
    assert names(tmp_path) == sorted([
        "dlcmerger", os.path.join("dlcmerger", "dlcmerger.tp2"), "eet",
        os.path.join("eet", "eet.tp2"), os.path.join("eet", "lib"),
        os.path.join("eet", "lib", "macro.tpa"), "eet_end",
        os.path.join("eet_end", "eet_end.tp2"), "ub", os.path.join("ub", "setup-ub.tp2")])
    # the contents went with the names
    assert (tmp_path / "eet" / "lib" / "macro.tpa").read_text() == "EET/Lib/Macro.TPA"
    assert casing.mixed_case(str(tmp_path)) == []


def test_a_second_run_changes_nothing(tmp_path):
    tree(tmp_path, ["EET/EET.TP2"])
    casing.lowercase_tree(str(tmp_path))
    assert casing.lowercase_tree(str(tmp_path)) == []


def test_the_folders_own_hidden_entries_are_kept(tmp_path):
    tree(tmp_path, [".staging/EET-1234/EET.TP2", ".backup/EET.2026/", ".iemod-fetch-state.json",
                    "EET/.Hidden"])
    casing.lowercase_tree(str(tmp_path))
    assert (tmp_path / ".staging" / "EET-1234" / "EET.TP2").is_file()
    assert (tmp_path / ".backup" / "EET.2026").is_dir()
    assert (tmp_path / "eet" / ".Hidden").is_file()


def test_a_mods_hidden_entries_are_kept_at_any_depth(tmp_path):
    """Review of #144: `.git/HEAD` lower-cased broke the mod's git checkout,
    and the check before the install refused on it."""
    tree(tmp_path, ["MyMod/MyMod.tp2", "MyMod/.git/HEAD", "MyMod/.git/refs/heads/Main",
                    "MyMod/Lib/.Cache/X.TXT"])
    assert casing.mixed_case(str(tmp_path)) == sorted([
        "MyMod", os.path.join("MyMod", "Lib"), os.path.join("MyMod", "MyMod.tp2")])
    casing.lowercase_tree(str(tmp_path))
    assert (tmp_path / "mymod" / ".git" / "HEAD").is_file()
    assert (tmp_path / "mymod" / ".git" / "refs" / "heads" / "Main").is_file()
    assert (tmp_path / "mymod" / "lib" / ".Cache" / "X.TXT").is_file()
    assert casing.mixed_case(str(tmp_path)) == []


def test_only_a_to_z_is_lower_cased(tmp_path):
    """Review of #144: WeiDU's names are ASCII, and a tp2 naming `Écran.bmp`
    would not find `écran.bmp`."""
    tree(tmp_path, ["mod/École.bmp", "mod/Écran.BMP"])
    assert casing.mixed_case(str(tmp_path)) == [os.path.join("mod", "Écran.BMP")]
    casing.lowercase_tree(str(tmp_path))
    assert sorted(p.name for p in (tmp_path / "mod").iterdir()) == sorted(["Écran.bmp", "École.bmp"])


def test_a_failed_rename_says_how_far_it_got_and_can_run_again(tmp_path, monkeypatch):
    tree(tmp_path, ["AA/X.TXT", "BB/Y.TXT"])
    real, calls = casing.atomic.rename, []

    def flaky(old, new):
        calls.append(old)
        if len(calls) == 2:
            raise PermissionError(13, "Permission denied")
        real(old, new)
    monkeypatch.setattr(casing.atomic, "rename", flaky)
    with pytest.raises(ConfigError, match=r"lower-cased 1 of 4 name\(s\).*lower-case again"):
        casing.lowercase_tree(str(tmp_path))
    monkeypatch.setattr(casing.atomic, "rename", real)
    casing.lowercase_tree(str(tmp_path))
    assert casing.mixed_case(str(tmp_path)) == []


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                    reason="root writes any folder: it would prove nothing")
def test_a_read_only_folder_is_made_writable_by_its_owner_first(tmp_path):
    """A folder its owner cannot write (0555 from some unpackers; 0500 here):
    its entries could not be renamed."""
    tree(tmp_path, ["Mod/Sub/FILE.TXT"])
    os.chmod(tmp_path / "Mod" / "Sub", 0o500)
    try:
        casing.lowercase_tree(str(tmp_path))
    finally:
        for here, dirs, _files in os.walk(tmp_path):
            for d in dirs:
                os.chmod(os.path.join(here, d), 0o700)
    assert (tmp_path / "mod" / "sub" / "file.txt").is_file()


def test_two_names_that_would_become_one_stop_it_before_anything_is_renamed(tmp_path):
    if os.path.exists(str(tmp_path).upper()) or sys.platform != "linux":
        pytest.skip("needs a case-sensitive file system")
    tree(tmp_path, ["EET/EET.tp2", "EET/eet.tp2", "Other/README.TXT"])
    with pytest.raises(ConfigError) as caught:
        casing.lowercase_tree(str(tmp_path))
    assert os.path.join("EET", "EET.tp2") in str(caught.value)
    assert os.path.join("EET", "eet.tp2") in str(caught.value)
    assert names(tmp_path) == sorted(["EET", os.path.join("EET", "EET.tp2"),
                                      os.path.join("EET", "eet.tp2"), "Other",
                                      os.path.join("Other", "README.TXT")])


@pytest.mark.skipif(sys.platform == "win32", reason="links need privileges on Windows")
def test_a_link_is_renamed_never_followed(tmp_path):
    outside = tmp_path / "Outside"
    tree(outside, ["Keep/ME.TXT"])
    mods = tmp_path / "mods"
    mods.mkdir()
    (mods / "Linked").symlink_to(outside / "Keep", target_is_directory=True)
    casing.lowercase_tree(str(mods))
    assert (mods / "linked").is_symlink()
    assert (outside / "Keep" / "ME.TXT").is_file()       # what it points at is untouched


def test_a_missing_folder_has_nothing_to_lower_case(tmp_path):
    assert casing.mixed_case(str(tmp_path / "nowhere")) == []
    assert casing.collisions(str(tmp_path / "nowhere")) == []
