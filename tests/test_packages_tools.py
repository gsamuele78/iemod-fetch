"""
The tools the packages' tests are judged by (tests/packages, ADR-0066): a
verdict that said "installed" of an untouched game, or a library check that
missed an absent library, would make every job there green for nothing.
"""
import json
import os
import re
import shutil
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "packages"))
import appimage_libs  # noqa: E402
import world  # noqa: E402

WORKFLOWS = os.path.join(os.path.dirname(HERE), ".github", "workflows")
LOGS = (("BGEE", "WeiDU-BGEE.log"), ("BG2EE", "WeiDU.log"))


@pytest.fixture
def made(tmp_path):
    root = tmp_path / "world"
    world.make(str(root))
    return root


def installed(root):
    """What the wizard's plan and WeiDU leave when all goes well."""
    chosen = json.loads((root / world.CHOSEN).read_text(encoding="utf-8"))
    plan = root / "project" / "install-plan"
    plan.mkdir()
    for (game, name), rows in zip(LOGS, (chosen[:5], chosen[5:]), strict=True):
        world._write_log(plan / name, rows)
        shutil.copy(plan / name, root / "games" / game / "WeiDU.log")
    override = root / "games" / "BG2EE" / "override"
    (override / "EET.flag").write_text("")
    (override / "asker-answer.txt").write_text(world.ANSWER + "\n")


def test_an_untouched_world_is_not_installed(made):
    wrong = "\n".join(world.verify(str(made)))
    assert "BGEE: installed []" in wrong and "BG2EE: installed []" in wrong
    assert "EET.flag" in wrong and "reached WeiDU as ''" in wrong


def test_a_finished_install_is_verified_and_a_missing_component_is_not(made):
    installed(made)
    assert world.verify(str(made)) == []
    log = made / "games" / "BG2EE" / "WeiDU.log"
    log.write_text("".join(log.read_text().splitlines(keepends=True)[:-1]))
    wrong = "\n".join(world.verify(str(made)))
    assert "chosen and not installed: [('eet_end/eet_end.tp2', 0)]" in wrong


def test_the_world_holds_the_mocks_mods_and_a_selection(made):
    mods = {name[:-4] for name in os.listdir(made / "mirror")}
    assert {"eet", "EET_end", "DlcMerger", "stratagems", "asker"} <= mods
    selection = json.loads((made / "project" / "selection.json").read_text(encoding="utf-8"))
    assert [i["game"] for i in selection["installs"]] == ["BGEE", "EET"]


def test_the_excludelist_is_read_without_its_comments():
    names = appimage_libs.excludelist()
    assert {"libwayland-client.so.0", "libX11.so.6", "libc.so.6"} <= names
    # what the AppImage must carry itself; commented out there, or never there
    assert not {"libwayland-cursor.so.0", "libxcb-cursor.so.0", "libcrypt.so.1"} & names
    assert all(re.fullmatch(r"\S+\.so(\.\d+)*", name) for name in names)


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("readelf"),
                    reason="readelf (binutils), on Linux")
def test_a_library_no_desktop_has_is_missing_and_one_carried_is_not(tmp_path, monkeypatch):
    shutil.copy(os.path.realpath("/bin/ls"), tmp_path / "program")
    needed, _carried = appimage_libs.needs(str(tmp_path))
    assert "libc.so.6" in needed
    monkeypatch.setattr(appimage_libs, "excludelist", set)
    assert appimage_libs.missing(str(tmp_path))["libc.so.6"] == ["program"]
    (tmp_path / "libc.so.6").write_bytes(b"")
    assert "libc.so.6" not in appimage_libs.missing(str(tmp_path))


def test_an_empty_folder_is_no_verdict(tmp_path):
    with pytest.raises(SystemExit, match="nothing was checked"):
        appimage_libs.missing(str(tmp_path))


def test_the_packages_are_built_with_the_releases_own_libraries():
    """packages.yml reads release.yml's apt list: the step it looks for is there."""
    with open(os.path.join(WORKFLOWS, "release.yml"), encoding="utf-8") as fh:
        step = fh.read().split("- name: Qt's system libraries (Linux)", 1)[1]
    assert "libxcb-cursor0" in step.split("- name:", 1)[0]


def test_a_known_absent_library_is_said_and_another_still_fails(monkeypatch, capsys):
    known = next(iter(appimage_libs.KNOWN))
    monkeypatch.setattr(appimage_libs, "missing", lambda _root: {known: ["x"]})
    assert appimage_libs.main(["."]) == 0
    assert f"KNOWN {known}" in capsys.readouterr().out
    monkeypatch.setattr(appimage_libs, "missing",
                        lambda _root: {known: ["x"], "libxcb-shape.so.0": ["y"]})
    assert appimage_libs.main(["."]) == 1
    assert "MISSING libxcb-shape.so.0" in capsys.readouterr().out
