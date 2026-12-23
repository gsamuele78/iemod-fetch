"""Staged, non-destructive installation - the fix for legacy defects L1, L2, L4."""
import os
import sys
import zipfile

import pytest

from iemod_fetch.errors import InstallConflict, UnsafeName, VerificationFailed
from iemod_fetch.install import (State, install_from_archive, locate_mod_root,
                                 verify_mod_dir)


def mod_zip(path, folder="DlcMerger", tp2=None, extra=()):
    tp2 = tp2 or f"{folder}/{folder}.tp2"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(tp2, "BACKUP ~x~")
        for name, data in extra:
            zf.writestr(name, data)
    return str(path)


# ------------------------------------------------------------- verification
def test_unrelated_tp2_does_not_verify_a_mod_directory(tmp_path):
    """Legacy defect L1: this returned True."""
    d = tmp_path / "eefixpack"
    d.mkdir()
    (d / "some-other-mod.tp2").write_text("x")
    assert verify_mod_dir(str(d), "eefixpack") is None


def test_correct_tp2_verifies(tmp_path):
    d = tmp_path / "eefixpack"
    d.mkdir()
    (d / "SETUP-EEFIXPACK.TP2").write_text("x")
    assert verify_mod_dir(str(d), "eefixpack") == "SETUP-EEFIXPACK.TP2"


# ----------------------------------------------------------------- install
def test_installs_into_the_folder_weidu_expects(tmp_path):
    target = tmp_path / "Mods"
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger",
                  extra=[("DlcMerger/readme.txt", "hi")])
    outcome = install_from_archive(arc, str(target), "DlcMerger")
    assert outcome.dest == str(target / "DlcMerger")
    assert (target / "DlcMerger" / "DlcMerger.tp2").exists()
    assert (target / "DlcMerger" / "readme.txt").exists()
    assert not (target / ".staging").exists()


def test_install_folder_name_comes_from_weidu_not_the_manifest_key(tmp_path):
    """
    Real case: WeiDU folder 'HiddenGameplayOptions', manifest key
    'a7-hiddengameplayoptions'. Installing under the manifest key would produce
    a directory WeiDU cannot use.
    """
    target = tmp_path / "Mods"
    arc = mod_zip(tmp_path / "m.zip", "HiddenGameplayOptions")
    install_from_archive(arc, str(target), "HiddenGameplayOptions")
    assert (target / "HiddenGameplayOptions" / "HiddenGameplayOptions.tp2").exists()
    assert not (target / "a7-hiddengameplayoptions").exists()


def test_archive_for_the_wrong_mod_is_rejected(tmp_path):
    target = tmp_path / "Mods"
    arc = mod_zip(tmp_path / "m.zip", "SomeOtherMod")
    with pytest.raises(VerificationFailed, match="none of them"):
        install_from_archive(arc, str(target), "DlcMerger")
    assert not (target / "DlcMerger").exists()


def test_archive_with_no_tp2_at_all_is_rejected(tmp_path):
    arc = tmp_path / "m.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        zf.writestr("docs/readme.txt", "nothing here")
    with pytest.raises(VerificationFailed, match="no .tp2"):
        install_from_archive(str(arc), str(tmp_path / "Mods"), "DlcMerger")


def test_traversal_in_the_folder_name_is_refused(tmp_path):
    arc = mod_zip(tmp_path / "m.zip", "x")
    with pytest.raises(UnsafeName):
        install_from_archive(arc, str(tmp_path / "Mods"), "../victim")


# ------------------------------------------------------------ data safety
def test_existing_directory_is_never_touched_without_force(tmp_path):
    """Legacy defect L4: the error path rmtree'd the destination."""
    target = tmp_path / "Mods"
    existing = target / "DlcMerger"
    existing.mkdir(parents=True)
    (existing / "DlcMerger.tp2").write_text("BACKUP ~x~")
    (existing / "my-hand-edits.txt").write_text("irreplaceable")

    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    with pytest.raises(InstallConflict, match="--force"):
        install_from_archive(arc, str(target), "DlcMerger")

    assert (existing / "my-hand-edits.txt").read_text() == "irreplaceable"


def test_force_moves_the_old_directory_aside_rather_than_deleting_it(tmp_path):
    target = tmp_path / "Mods"
    existing = target / "DlcMerger"
    existing.mkdir(parents=True)
    (existing / "my-hand-edits.txt").write_text("irreplaceable")

    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    outcome = install_from_archive(arc, str(target), "DlcMerger", force=True)

    assert outcome.backup and os.path.isdir(outcome.backup)
    assert os.path.exists(os.path.join(outcome.backup, "my-hand-edits.txt"))
    assert (target / "DlcMerger" / "DlcMerger.tp2").exists()


def test_a_failed_install_leaves_no_debris(tmp_path):
    target = tmp_path / "Mods"
    target.mkdir()
    arc = mod_zip(tmp_path / "m.zip", "WrongMod")
    with pytest.raises(VerificationFailed):
        install_from_archive(arc, str(target), "DlcMerger")
    assert sorted(os.listdir(target)) == []


# -------------------------------------------------------------------- state
def test_state_round_trips(tmp_path):
    state = State.load(str(tmp_path))
    state.record("DlcMerger", sha256="ab" * 32, version="v1.2", tp2_file="DlcMerger.tp2")
    state.save()
    assert State.load(str(tmp_path)).get("dlcmerger")["version"] == "v1.2"


def test_corrupt_state_file_does_not_crash_the_run(tmp_path):
    (tmp_path / ".iemod-fetch-state.json").write_text("{not json")
    assert State.load(str(tmp_path)).mods == {}


def test_locate_mod_root_finds_a_nested_wrapper_directory(tmp_path):
    staging = tmp_path / "s"
    inner = staging / "Mod-v1.2-release" / "DlcMerger"
    inner.mkdir(parents=True)
    (inner / "DlcMerger.tp2").write_text("x")
    root, tp2, matched = locate_mod_root(str(staging), "DlcMerger")
    assert root == str(inner) and tp2 == "DlcMerger.tp2" and matched == "DlcMerger"


# ============ archives whose tp2 differs from the WeiDU folder (real cases) ============
def test_a_renamed_mod_is_refused_without_an_override(tmp_path):
    """`Reflections` in the log, `Reflections_of_Destiny.tp2` in the archive."""
    arc = mod_zip(tmp_path / "m.zip", "Reflections_of_Destiny")
    with pytest.raises(VerificationFailed, match="expect_tp2"):
        install_from_archive(arc, str(tmp_path / "Mods"), "Reflections")


def test_expect_tp2_accepts_the_renamed_mod(tmp_path):
    target = tmp_path / "Mods"
    arc = mod_zip(tmp_path / "m.zip", "Reflections_of_Destiny")
    outcome = install_from_archive(arc, str(target), "Reflections",
                                   expect_tp2="Reflections_of_Destiny")
    # WeiDU needs the directory to match the tp2 the mod ships, so the archive's
    # own name wins over the stale log entry - and the change is reported.
    assert outcome.folder == "Reflections_of_Destiny"
    assert outcome.renamed_from == "Reflections"
    assert (target / "Reflections_of_Destiny" / "Reflections_of_Destiny.tp2").exists()
    assert not (target / "Reflections").exists()


def test_expect_tp2_still_refuses_an_unrelated_archive(tmp_path):
    """The override widens the accepted set by one name, not to anything."""
    arc = mod_zip(tmp_path / "m.zip", "SomethingElse")
    with pytest.raises(VerificationFailed):
        install_from_archive(arc, str(tmp_path / "Mods"), "Reflections",
                             expect_tp2="Reflections_of_Destiny")


def test_the_folder_name_still_wins_when_the_archive_matches_it(tmp_path):
    target = tmp_path / "Mods"
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    outcome = install_from_archive(arc, str(target), "DlcMerger",
                                   expect_tp2="SomethingElse")
    assert outcome.folder == "DlcMerger" and outcome.renamed_from is None


def test_verify_mod_dir_accepts_the_expected_tp2(tmp_path):
    d = tmp_path / "Reflections_of_Destiny"
    d.mkdir()
    (d / "Reflections_of_Destiny.tp2").write_text("x")
    assert verify_mod_dir(str(d), "Reflections") is None
    assert verify_mod_dir(str(d), "Reflections",
                          expect_tp2="Reflections_of_Destiny") is not None


# ------------------------------------------------ the mod's own version, from its tp2
def test_the_installed_version_is_read_from_the_tp2(tmp_path):
    target = tmp_path / "Mods"
    arc = tmp_path / "m.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        zf.writestr("DlcMerger/DlcMerger.tp2",
                    "BACKUP ~x~\nVERSION ~v2.1.3~\n"
                    "REQUIRE_PREDICATE GAME_IS ~bgee eet~ @1\n")
    outcome = install_from_archive(str(arc), str(target), "DlcMerger")
    assert outcome.version == "v2.1.3"
    assert outcome.tp2_info.normalised_games == ["BGEE", "EET"]


def test_a_tp2_without_a_version_is_not_an_error(tmp_path):
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    outcome = install_from_archive(arc, str(tmp_path / "Mods"), "DlcMerger")
    assert outcome.version is None and outcome.tp2_info is not None


# --------------------------------------------------- tp2 at the archive root
# The older WeiDU packaging: setup-<mod>.tp2 and setup-<mod>.exe at the root,
# the mod's files in <mod>/. The tp2's paths are relative to the game
# directory, so <mod>/setup-<mod>.tp2 is equivalent - and it is the only layout
# a one-folder-per-mod staging area can represent. Copying the archive root
# verbatim produced <mod>/<mod>/..., which WeiDU cannot install.
def _root_tp2_zip(path, folder_in_archive="d0questpack"):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("setup-d0questpack.tp2", "BACKUP ~d0questpack/backup~")
        zf.writestr("setup-d0questpack.exe", "MZ weidu")
        zf.writestr(f"{folder_in_archive}/tra/english/setup.tra", "@1 = ~x~")
    return str(path)


def test_a_root_level_tp2_is_moved_into_its_mod_folder(tmp_path):
    target = tmp_path / "Mods"
    outcome = install_from_archive(_root_tp2_zip(tmp_path / "m.zip"), str(target),
                                   "d0questpack")
    mod = target / "d0questpack"
    assert outcome.dest == str(mod)
    assert (mod / "setup-d0questpack.tp2").is_file()
    assert (mod / "tra" / "english" / "setup.tra").is_file()
    assert not (mod / "d0questpack").exists()           # no nesting
    assert not (mod / "setup-d0questpack.exe").exists()  # a WeiDU binary, not mod data


def test_the_root_tp2_folder_match_is_case_insensitive_but_strict(tmp_path):
    outcome = install_from_archive(_root_tp2_zip(tmp_path / "m.zip", "D0QuestPack"),
                                   str(tmp_path / "Mods"), "d0questpack")
    assert os.path.isfile(os.path.join(outcome.dest, "setup-d0questpack.tp2"))
    assert os.path.isfile(os.path.join(outcome.dest, "tra", "english", "setup.tra"))


def test_a_root_tp2_without_its_folder_is_left_as_the_archive_has_it(tmp_path):
    """No matching folder: nothing to fold into, and nothing is guessed."""
    arc = tmp_path / "m.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        zf.writestr("setup-d0questpack.tp2", "BACKUP ~d0questpack/backup~")
        zf.writestr("other/readme.txt", "x")
    outcome = install_from_archive(str(arc), str(tmp_path / "Mods"), "d0questpack")
    assert os.path.isfile(os.path.join(outcome.dest, "setup-d0questpack.tp2"))
    assert os.path.isfile(os.path.join(outcome.dest, "other", "readme.txt"))


def test_a_mod_already_in_its_folder_is_never_folded_again(tmp_path):
    """X/setup-X.tp2 with an X/X/ subfolder is a normal mod with a subfolder."""
    arc = tmp_path / "m.zip"
    with zipfile.ZipFile(arc, "w") as zf:
        zf.writestr("d0questpack/setup-d0questpack.tp2", "x")
        zf.writestr("d0questpack/d0questpack/data.bin", "x")
    outcome = install_from_archive(str(arc), str(tmp_path / "Mods"), "d0questpack")
    assert os.path.isfile(os.path.join(outcome.dest, "setup-d0questpack.tp2"))
    assert os.path.isfile(os.path.join(outcome.dest, "d0questpack", "data.bin"))


def test_a_supplied_file_replaces_a_lower_cased_copy(tmp_path):
    """Review of #144: what a supplied file or --force installs (force=True)
    replaces the copy lower-cased for mod_installer, kept in .backup/, and
    comes as the archive made it: nobody asked for it lower-cased here."""
    target = tmp_path / "Mods"
    (target / "dlcmerger").mkdir(parents=True)
    (target / "dlcmerger" / "dlcmerger.tp2").write_text("old")
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    outcome = install_from_archive(arc, str(target), "DlcMerger", force=True)
    assert outcome.folder == "dlcmerger" and outcome.backup
    assert sorted(os.listdir(target)) == [".backup", "dlcmerger"]
    assert outcome.tp2_file == "DlcMerger.tp2"
    with open(os.path.join(outcome.backup, "dlcmerger.tp2")) as fh:
        assert fh.read() == "old"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="lower-casing is for Linux")
def test_where_the_player_chose_lower_case_a_new_copy_comes_lower_cased(tmp_path):
    """Review of #144: only on the player's yes (casing.mark_chosen, written
    by the install page's lower-casing), a fresh mod as well as a replaced one."""
    from iemod_fetch import casing
    target = tmp_path / "Mods"
    target.mkdir()
    casing.mark_chosen(str(target))
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger", extra=[("DlcMerger/Lang/Setup.TRA", "x")])
    outcome = install_from_archive(arc, str(target), "DlcMerger")
    assert outcome.folder == "dlcmerger" and outcome.note is None
    assert casing.mixed_case(str(target)) == []
    assert (target / "dlcmerger" / "lang" / "setup.tra").is_file()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs a case-sensitive file system")
def test_names_that_would_become_one_are_installed_as_they_come_and_said(tmp_path):
    from iemod_fetch import casing
    target = tmp_path / "Mods"
    target.mkdir()
    casing.mark_chosen(str(target))
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger",
                  extra=[("DlcMerger/A.TXT", "1"), ("DlcMerger/a.txt", "2")])
    outcome = install_from_archive(arc, str(target), "DlcMerger")
    assert "lower-cased, not its contents" in outcome.note and "A.TXT and" in outcome.note
    assert (target / "dlcmerger" / "A.TXT").read_text() == "1"


def test_two_replacements_in_one_second_keep_two_backups(tmp_path, monkeypatch):
    """Review of #144 (pre-existing): the same .backup/<folder>.<second> twice
    failed the second run."""
    import time as clock
    monkeypatch.setattr(clock, "strftime", lambda fmt, *a: "20261222T190000")
    target = tmp_path / "Mods"
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    install_from_archive(arc, str(target), "DlcMerger")
    first = install_from_archive(arc, str(target), "DlcMerger", force=True)
    second = install_from_archive(arc, str(target), "DlcMerger", force=True)
    assert first.backup != second.backup
    assert sorted(os.listdir(target / ".backup")) == [
        "DlcMerger.20261222T190000", "DlcMerger.20261222T190000-2"]


def test_a_lower_cased_copy_is_not_overwritten_without_force(tmp_path):
    target = tmp_path / "Mods"
    (target / "dlcmerger").mkdir(parents=True)
    (target / "dlcmerger" / "dlcmerger.tp2").write_text("old")
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    with pytest.raises(InstallConflict):
        install_from_archive(arc, str(target), "DlcMerger")
    # the exact names: a file system that ignores case finds one in the other
    assert sorted(os.listdir(target)) == ["dlcmerger"]
    assert (target / "dlcmerger" / "dlcmerger.tp2").read_text() == "old"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs a case-sensitive file system")
def test_after_the_yes_a_copy_with_upper_case_is_still_the_one_replaced(tmp_path):
    """Review of #149: a copy installed before the yes (or by hand, or from
    Windows) as `DlcMerger` was not found once the new one was lower-cased,
    and both stayed side by side."""
    from iemod_fetch import casing
    target = tmp_path / "Mods"
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    install_from_archive(arc, str(target), "DlcMerger")
    casing.mark_chosen(str(target))
    outcome = install_from_archive(arc, str(target), "DlcMerger", force=True)
    assert outcome.backup and os.path.basename(outcome.backup).startswith("DlcMerger.")
    assert sorted(os.listdir(target)) == [".backup", ".iemod-fetch-lowercase", "dlcmerger"]
    assert (target / "dlcmerger" / "dlcmerger.tp2").is_file()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="lower-casing is for Linux")
def test_a_failed_rename_in_staging_says_the_copy_on_disk_is_unchanged(tmp_path, monkeypatch):
    """Review of #149: lower-casing's own message (fix it and lower-case
    again) is wrong in staging, which is thrown away."""
    from iemod_fetch import casing
    target = tmp_path / "Mods"
    (target / "dlcmerger").mkdir(parents=True)
    (target / "dlcmerger" / "dlcmerger.tp2").write_text("old")
    casing.mark_chosen(str(target))

    def refuse(old, new):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(casing.atomic, "rename", refuse)
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    with pytest.raises(VerificationFailed) as caught:
        install_from_archive(arc, str(target), "DlcMerger", force=True)
    text = str(caught.value)
    assert "not installed, could not lower-case" in text
    assert "the copy on disk is unchanged" in text and "lower-case again" not in text
    assert (target / "dlcmerger" / "dlcmerger.tp2").read_text() == "old"
    assert sorted(os.listdir(target)) == [".iemod-fetch-lowercase", "dlcmerger"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs a case-sensitive file system")
@pytest.mark.parametrize("asked, chosen", [("DlcMerger", True), ("dlcMerger", False)])
def test_two_copies_differing_in_case_are_refused_both_named(tmp_path, asked, chosen):
    """Review of #149: with `DlcMerger` and `DLCMERGER` on disk, one was
    replaced and the other left beside the new copy, chosen by sort order."""
    from iemod_fetch import casing
    target = tmp_path / "Mods"
    for name in ("DlcMerger", "DLCMERGER"):
        (target / name).mkdir(parents=True)
        (target / name / "DlcMerger.tp2").write_text(name)
    if chosen:
        casing.mark_chosen(str(target))
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    with pytest.raises(InstallConflict) as caught:
        install_from_archive(arc, str(target), asked, force=True)
    text = str(caught.value)
    assert os.sep + "DLCMERGER and " in text and text.count(os.sep + "DlcMerger ") == 1
    assert sorted(n for n in os.listdir(target) if not n.startswith(".")) == [
        "DLCMERGER", "DlcMerger"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs a case-sensitive file system")
def test_without_the_yes_the_exact_name_of_two_is_the_one_replaced(tmp_path):
    target = tmp_path / "Mods"
    for name in ("DlcMerger", "DLCMERGER"):
        (target / name).mkdir(parents=True)
        (target / name / "DlcMerger.tp2").write_text(name)
    arc = mod_zip(tmp_path / "m.zip", "DlcMerger")
    outcome = install_from_archive(arc, str(target), "DlcMerger", force=True)
    assert os.path.basename(outcome.backup).startswith("DlcMerger.")
    assert (target / "DLCMERGER" / "DlcMerger.tp2").read_text() == "DLCMERGER"
    assert (target / "DlcMerger" / "DlcMerger.tp2").read_text() == "BACKUP ~x~"
