"""
The tools the packages' tests are judged by (tests/packages, ADR-0066): a
verdict that said "installed" of an untouched game would make every job there
green for nothing.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "packages"))
import world  # noqa: E402

from iemod_fetch import api  # noqa: E402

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
        (root / "games" / f"{game}-iemod-backups" / f"{game}-20260101T000000").mkdir(
            parents=True)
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


def test_a_backup_that_did_not_outlive_the_program_is_missed(made):
    installed(made)
    shutil.rmtree(made / "games" / "BGEE-iemod-backups")
    assert world.verify(str(made)) == ["BGEE: no backup of it is left on this machine"]


def test_the_names_chosen_by_open_no_window_once_the_mods_are_here(made):
    """ADR-0096: a name nothing in the mod is like is said, in a window with an
    OK of its own - and the driver pressed that one for the question's."""
    records = made / "cache" / "iemod-fetch" / "data" / "krion64" / "data" / "mods"
    labels = {(c["wp"].replace("\\", "/"), c["wc"]): c["n"]
              for path in records.glob("*.json")
              for c in json.loads(path.read_text(encoding="utf-8")).get("co") or () if "n" in c}
    chosen = [tuple(pair) for pair in json.loads((made / world.CHOSEN).read_text(encoding="utf-8"))]
    assert set(chosen) <= set(labels)
    assert api.changed_components(chosen, labels, str(made / "staged")) == {}


def test_the_world_holds_the_mocks_mods_and_a_selection(made):
    mods = {name[:-4] for name in os.listdir(made / "mirror")}
    assert {"eet", "EET_end", "DlcMerger", "stratagems", "asker"} <= mods
    selection = json.loads((made / "project" / "selection.json").read_text(encoding="utf-8"))
    assert [i["game"] for i in selection["installs"]] == ["BGEE", "EET"]


def test_the_packages_are_built_with_the_releases_own_libraries():
    """packages.yml reads release.yml's apt list: the step it looks for is there."""
    with open(os.path.join(WORKFLOWS, "release.yml"), encoding="utf-8") as fh:
        step = fh.read().split("- name: Qt's system libraries (Linux)", 1)[1]
    assert "libxcb-cursor0" in step.split("- name:", 1)[0]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="a Linux job's script")
@pytest.mark.parametrize("bundled", ["io.github.gsamuele78.iemod_fetch",       # 4.2.0's
                                     "io.github.gsamuele78.iemod-fetch"])
def test_the_flatpak_is_run_by_the_id_its_bundle_has(tmp_path, bundled):
    """On a release's tag the bundle may be older than this checkout, and have
    the ID of then. One left installed, of either ID, goes first."""
    apps = tmp_path / "apps"
    apps.write_text("org.example.Other\nio.github.gsamuele78.iemod_fetch\n"
                    "io.github.gsamuele78.iemod-fetch\n")
    fake = tmp_path / "bin" / "flatpak"
    fake.parent.mkdir()
    fake.write_text(f"""#!/bin/sh
echo "$*" >> "{tmp_path}/asked"
for last; do :; done
case "$1" in
  list) cat "{apps}" ;;
  install) echo {bundled} >> "{apps}" ;;
  uninstall) grep -vxF "$last" "{apps}" > "{apps}.new"; mv "{apps}.new" "{apps}" ;;
esac
""")
    fake.chmod(0o755)
    (tmp_path / "x.flatpak").write_text("")
    env = dict(os.environ, HOME=str(tmp_path), PYTHON="false",      # stops at the world's making
               PATH=f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    done = subprocess.run(["bash", os.path.join(HERE, "packages", "flatpak.sh"),
                           str(tmp_path / "x.flatpak"), "portal", str(tmp_path / "out")],
                          env=env, capture_output=True, text=True, timeout=60, check=False)
    assert f"APP {bundled}\n" in done.stdout, done.stdout + done.stderr
    assert apps.read_text().split() == ["org.example.Other", bundled]
    assert f"override --user --reset {bundled}\n" in (tmp_path / "asked").read_text()
