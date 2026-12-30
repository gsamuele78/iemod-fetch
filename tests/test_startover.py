"""A project taken back to its beginning (ADR-0078): what stays, what is moved
aside and never deleted, all of it or nothing."""
import os
import threading
from pathlib import Path

import pytest

from iemod_fetch import api, gamelock, startover
from iemod_fetch.errors import ConfigError


@pytest.fixture(autouse=True)
def nothing_running(monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", list)


FILES = ("selection.json", "install-order.txt", "decisions.json", "install-answers.json",
         "install-plan/WeiDU.log", "install-plan/output.log")
KEPT = ("iemod-fetch.ini", "my-preset.json", "mods.json", "Mods/ub/setup-ub.tp2")


@pytest.fixture
def project(tmp_path):
    folder, one, two = tmp_path / "project", tmp_path / "bgee", tmp_path / "bg2ee"
    for game in (one, two):
        game.mkdir()
        (game / "chitin.key").write_text("")
    (two / "WeiDU.log").write_text("~EET/EET.TP2~ #0 #0 // core\n~UB/UB.TP2~ #0 #1 // x\n")
    folder.mkdir()
    api.save_project(str(folder), "EET", str(one), str(two), ["it_IT"])
    for name in (*FILES, *KEPT[1:]):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"{name} as it was")
    return folder


def files(folder):
    return {str(p.relative_to(folder)).replace(os.sep, "/"): p.read_text()
            for p in Path(folder).rglob("*") if p.is_file()}


def test_what_it_would_do_is_told_and_nothing_changes(project):
    before = files(project)
    what = api.start_over_look(str(project))
    assert list(what["reset"]) == ["selection.json", "install-order.txt", "decisions.json",
                                   "install-answers.json", "install-plan"]
    assert what["installed"] == {"EET": 2}
    mods = what["mods"]
    assert mods["there"] and mods["bytes"] == len("Mods/ub/setup-ub.tp2 as it was")
    assert mods["problem"] is None and mods["path"] == str(project / "Mods")
    assert files(project) == before


def test_choices_are_moved_aside_and_the_settings_mods_and_presets_stay(project):
    before = files(project)
    done = api.start_over(str(project))
    aside = os.path.basename(done["aside"])
    assert aside.startswith("before-start-over-") and done["mods"] is None
    after = files(project)
    assert {name for name in after if not name.startswith(aside)} == set(KEPT)
    assert files(done["aside"]) == {name: before[name] for name in FILES}      # every byte
    kept = api.load_project(str(project))
    assert kept["game"] == "EET" and kept["language_preference"] == ["it_IT"]
    assert kept["bgee_dir"].endswith("bgee") and kept["bg2ee_dir"].endswith("bg2ee")


def test_the_downloaded_mods_go_too_only_when_asked(project):
    done = api.start_over(str(project), mods_too=True)
    assert not (project / "Mods").exists()
    assert files(done["mods"]) == {"ub/setup-ub.tp2": "Mods/ub/setup-ub.tp2 as it was"}
    assert done["mods"].startswith(done["aside"])


def test_mods_kept_outside_the_project_are_renamed_where_they_are(project, tmp_path):
    outside = tmp_path / "big-drive" / "mods"
    (outside / "ub").mkdir(parents=True)
    (outside / "ub" / "ub.tp2").write_text("")
    ini = project / "iemod-fetch.ini"
    ini.write_text(ini.read_text().replace("[iemod-fetch]\n", f"[iemod-fetch]\ntarget = {outside}\n", 1))
    done = api.start_over(str(project), mods_too=True)
    assert os.path.dirname(done["mods"]) == str(outside.parent)
    assert not outside.exists() and os.path.isdir(os.path.join(done["mods"], "ub"))


@pytest.mark.parametrize("where", ["project", "above", "game", "link"])
def test_a_mods_folder_that_holds_more_than_mods_is_never_moved(project, tmp_path, where):
    mods = {"project": project, "above": tmp_path, "game": tmp_path / "bg2ee" / "mods",
            "link": tmp_path / "link"}[where]
    if where == "link":
        try:
            mods.symlink_to(project / "Mods", target_is_directory=True)
        except OSError:
            pytest.skip("no links here")
    mods.mkdir(exist_ok=True)
    games, before = api.install_games(str(project)), files(tmp_path)
    assert startover.look(str(project), {}, str(mods), games)["mods"]["problem"]
    with pytest.raises(ConfigError, match="nothing changed"):
        startover.begin(str(project), {"selection.json": ""}, str(mods), games)
    assert files(tmp_path) == before


def test_a_move_that_fails_puts_everything_back(project, monkeypatch):
    before, real = files(project), startover.atomic.rename

    def rename(source, target):
        if source.endswith("install-plan"):
            raise PermissionError(13, "held by another program", source)
        real(source, target)
    monkeypatch.setattr(startover.atomic, "rename", rename)
    with pytest.raises(ConfigError, match="nothing changed.*held by another program"):
        api.start_over(str(project))
    assert files(project) == before
    assert not [n for n in os.listdir(project) if n.startswith("before-")]


def test_an_installation_at_work_stops_it(project, monkeypatch):
    monkeypatch.setattr(gamelock, "running_executables", lambda: [(9, "/opt/weidu")])
    before = files(project)
    with pytest.raises(ConfigError, match="pid 9"):
        api.start_over(str(project))
    assert files(project) == before


def test_twice_in_one_second_and_with_nothing_to_move(project, monkeypatch):
    monkeypatch.setattr(startover.time, "strftime", lambda _f: "20261230T100000")
    first = api.start_over(str(project))["aside"]
    assert api.start_over(str(project)) == {"aside": None, "moved": [], "mods": None}
    (project / "selection.json").write_text("new")
    second = api.start_over(str(project))["aside"]
    assert first != second and files(second) == {"selection.json": "new"}


def test_a_project_with_no_game_yet_can_start_over(tmp_path):
    (tmp_path / "selection.json").write_text("{}")
    assert api.start_over_look(str(tmp_path))["installed"] == {}
    assert api.start_over(str(tmp_path))["moved"] == ["selection.json"]


# ---------------------------------------------------- the review of #189
def moved_mods(project, where):
    ini = project / "iemod-fetch.ini"
    ini.write_text(ini.read_text(encoding="utf-8").replace(
        "[iemod-fetch]\n", f"[iemod-fetch]\ntarget = {where}\n", 1), encoding="utf-8")


def ini_of(project):
    return api._config.read_section(str(project / "iemod-fetch.ini"), "iemod-fetch")


def by_hand(project):
    """An order set by hand, as the order page saves it."""
    api.save_install_order(str(project), [])
    assert ini_of(project)["sorting_order"] == "install-order.txt"


def test_the_inis_lines_that_name_what_was_moved_go_with_it(project):
    api._config.write_values(str(project / "iemod-fetch.ini"), {"decisions": "decisions.json"})
    by_hand(project)
    api.start_over(str(project))
    assert "sorting_order" not in ini_of(project) and "decisions" not in ini_of(project)


def test_an_order_file_of_the_players_own_stays_named(project):
    (project / "mine.txt").write_text("")
    api._config.write_values(str(project / "iemod-fetch.ini"), {"sorting_order": "mine.txt"})
    api.start_over(str(project))
    assert ini_of(project)["sorting_order"] == "mine.txt"


def test_the_order_is_named_again_when_nothing_could_be_moved(project, monkeypatch):
    by_hand(project)
    before = files(project)

    def rename(source, target):
        raise PermissionError(13, "held", source)
    monkeypatch.setattr(startover.atomic, "rename", rename)
    with pytest.raises(ConfigError, match="nothing changed"):
        api.start_over(str(project))
    assert files(project) == before


def test_where_the_mods_would_go_is_said_and_true(project, tmp_path, monkeypatch):
    monkeypatch.setattr(startover.time, "strftime", lambda _f: "NOW")
    inside = api.start_over_look(str(project))["mods"]["to"]
    assert inside == str(project / "before-start-over-<date>" / "Mods")
    outside = tmp_path / "drive" / "mods"
    (outside / "ub").mkdir(parents=True)
    (outside / "ub" / "ub.tp2").write_text("")
    moved_mods(project, outside)
    said = api.start_over_look(str(project))["mods"]["to"]
    assert said == f"{outside}-before-start-over-<date>"
    assert api.start_over(str(project), mods_too=True)["mods"] == said.replace("<date>", "NOW")


def test_the_look_stops_when_told(project):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        api.start_over_look(str(project), cancel=cancel)


@pytest.mark.parametrize("what", ["program", "backups"])
def test_mods_that_hold_a_program_or_the_backups_stay(project, what, monkeypatch):
    programs = {}
    if what == "program":
        programs = {"WeiDU": str(project / "Mods" / "tools" / "weidu")}
        (project / "Mods" / "tools").mkdir()
        (project / "Mods" / "tools" / "weidu").write_text("")
    else:
        monkeypatch.setattr(api, "backups_dir", lambda _g: str(project / "Mods" / "backups"))
        (project / "Mods" / "backups").mkdir()
    before = files(project)
    assert "holds" in api.start_over_look(str(project), programs=programs)["mods"]["problem"]
    with pytest.raises(ConfigError, match="nothing changed.*holds"):
        api.start_over(str(project), mods_too=True, programs=programs)
    assert files(project) == before


def test_what_is_in_the_mods_folder_and_is_no_mod_is_named(project, tmp_path):
    """Beside the project's own mods it is said; a folder elsewhere with other
    things in it (Downloads) is not moved at all."""
    (project / "Mods" / "holiday.jpg").write_text("")
    (project / "Mods" / ".iemod-fetch-state.json").write_text(
        '{"version": 1, "mods": {"known": {}}}')
    (project / "Mods" / "Known").mkdir()
    mods = api.start_over_look(str(project))["mods"]
    assert mods["problem"] is None and mods["others"] == ["holiday.jpg"]
    downloads = tmp_path / "Downloads"
    (downloads / "ub").mkdir(parents=True)
    (downloads / "ub" / "setup-ub.tp2").write_text("")
    (downloads / "invoice.pdf").write_text("")
    moved_mods(project, downloads)
    assert "invoice.pdf" in api.start_over_look(str(project))["mods"]["problem"]
    with pytest.raises(ConfigError, match="nothing changed.*invoice.pdf"):
        api.start_over(str(project), mods_too=True)
    assert (downloads / "invoice.pdf").exists() and (project / "selection.json").exists()


def test_a_link_with_a_slash_at_its_end_is_a_link(project, tmp_path):
    link = tmp_path / "link"
    try:
        link.symlink_to(project / "Mods", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    games = api.install_games(str(project))
    assert "is a link" in startover.look(str(project), {}, f"{link}{os.sep}", games)["mods"]["problem"]


def test_mods_inside_the_plans_folder_are_not_moved_unasked(project):
    inside = project / "install-plan" / "mods"
    (inside / "ub").mkdir(parents=True)
    (inside / "ub" / "ub.tp2").write_text("")
    moved_mods(project, inside)
    before = files(project)
    assert "install-plan" in api.start_over_look(str(project))["blocked"]
    for too in (False, True):
        with pytest.raises(ConfigError, match="nothing changed.*install-plan"):
            api.start_over(str(project), mods_too=too)
    assert files(project) == before


def test_a_folder_that_cannot_be_made_is_said(project, monkeypatch):
    def makedirs(path, *_a, **_k):
        raise PermissionError(13, "read-only", path)
    before = files(project)
    monkeypatch.setattr(startover.os, "makedirs", makedirs)
    with pytest.raises(ConfigError, match="nothing changed.*read-only"):
        api.start_over(str(project))
    assert files(project) == before


# ---------------------------------------------------- the second review of #189
@pytest.mark.parametrize("key", ["sorting_order", "sorting-order", "decisions"])
@pytest.mark.parametrize("how", ["name", "dot", "absolute"])
def test_a_moved_file_is_known_however_the_ini_names_it(project, key, how):
    name = "decisions.json" if key == "decisions" else "install-order.txt"
    value = {"name": name, "dot": f"./{name}", "absolute": str(project / name)}[how]
    ini = project / "iemod-fetch.ini"
    ini.write_text(ini.read_text(encoding="utf-8").replace(
        "[iemod-fetch]\n", f"[iemod-fetch]\n{key} = {value}\n", 1), encoding="utf-8")
    api.start_over(str(project))
    assert key not in ini_of(project)


def test_a_moved_file_named_in_other_letters_is_known_where_case_is_one(project, monkeypatch):
    monkeypatch.setattr(api.os.path, "normcase", str.lower)           # as on Windows
    api._config.write_values(str(project / "iemod-fetch.ini"), {"sorting_order": "Install-Order.TXT"})
    api.start_over(str(project))
    assert "sorting_order" not in ini_of(project)


def test_nothing_changed_is_true_of_the_inis_comments_too(project, monkeypatch):
    by_hand(project)
    ini = project / "iemod-fetch.ini"
    ini.write_bytes(b"# mine\n" + ini.read_bytes())
    before = ini.read_bytes()

    def rename(source, _target):
        raise PermissionError(13, "held", source)
    monkeypatch.setattr(startover.atomic, "rename", rename)
    with pytest.raises(ConfigError, match="nothing changed.*held"):
        api.start_over(str(project))
    assert ini.read_bytes() == before


def test_an_ini_that_cannot_be_written_is_said_and_the_first_cause_kept(project, monkeypatch):
    by_hand(project)
    before = files(project)

    def fails(path, *_a, **_k):
        raise PermissionError(13, "read-only", path)
    with monkeypatch.context() as patch:
        patch.setattr(api._config, "write_values", fails)
        with pytest.raises(ConfigError, match="nothing changed.*read-only"):
            api.start_over(str(project))
    assert files(project) == before
    monkeypatch.setattr(startover.atomic, "rename", lambda *_a: fails("the first cause"))
    monkeypatch.setattr(api, "write_text", fails)
    with pytest.raises(ConfigError, match="the first cause.*sorting_order = install-order.txt"):
        api.start_over(str(project))


def test_what_a_desktop_leaves_in_a_folder_is_not_something_else(project, tmp_path):
    outside = tmp_path / "drive" / "mods"
    (outside / "ub").mkdir(parents=True)
    for name in ("ub/ub.tp2", "Desktop.ini", "Thumbs.db"):
        (outside / name).write_text("")
    moved_mods(project, outside)
    mods = api.start_over_look(str(project))["mods"]
    assert mods["problem"] is None and mods["others"] == []


def test_the_ini_comes_back_with_the_line_ends_it_had(project, monkeypatch):
    """On any system: Windows made LF into CRLF (CI of #189)."""
    by_hand(project)
    ini = project / "iemod-fetch.ini"
    before = ini.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n", 1)      # both kinds
    ini.write_bytes(before)
    real = os.fdopen
    monkeypatch.setattr(startover.atomic.os, "fdopen", lambda fd, mode, encoding, newline=None:
                        real(fd, mode, encoding=encoding,
                             newline="\r\n" if newline is None else newline))       # as Windows

    def rename(source, _target):
        raise PermissionError(13, "held", source)
    monkeypatch.setattr(startover.atomic, "rename", rename)
    with pytest.raises(ConfigError, match="nothing changed"):
        api.start_over(str(project))
    assert ini.read_bytes() == before
