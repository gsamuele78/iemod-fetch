"""
The wizard's first phase, driven like a player drives it (M3, GUI-AUDIT items
14-15). The folders are synthetic games WeiDU itself would identify (marker
files, as tests/test_real_weidu.py); nothing needs a real game.
"""
import json
import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from iemod_fetch import api  # noqa: E402
from iemod_fetch.config import load_config  # noqa: E402
from iemod_fetch_gui.pages.game import GamePage  # noqa: E402
from iemod_fetch_gui.window import PHASES, MainWindow  # noqa: E402
from test_gamedir import TLK  # noqa: E402
from test_project import bg2ee, bgee  # noqa: E402


def no_plan(*_args):
    return {"phases": [], "cycles": [], "violations": [], "planned": False, "custom": False}


def no_check(*_args):
    return {"findings": [], "stale": [], "rules_checked": 0, "planned": False,
            "problem": None}


def window(qtbot, folder):
    # No test reaches the network: the catalogue comes from an empty loader.
    main = MainWindow(str(folder), load=lambda game, project: [], check=no_check,
                      plan=no_plan)
    qtbot.addWidget(main)
    return main


def choose(page, bgee_dir="", bg2ee_dir=""):
    page.bgee.edit.setText(bgee_dir)
    page.bg2ee.edit.setText(bg2ee_dir)
    page.check()


def test_next_waits_for_folders_that_are_what_eet_needs(qtbot, tmp_path):
    main = window(qtbot, tmp_path / "project")
    (tmp_path / "project").mkdir()
    assert main.game.game() == "EET" and not main.next.isEnabled()
    assert "BGEE_DIR: no folder chosen" in main.game.findings.text()
    choose(main.game, bg2ee(tmp_path), bgee(tmp_path))            # swapped
    assert not main.next.isEnabled() and "not BGEE" in main.game.findings.text()
    choose(main.game, bgee(tmp_path / "a"), bg2ee(tmp_path / "a"))
    assert main.next.isEnabled()
    assert "The folders are what EET needs" in main.game.findings.text()


def test_next_saves_the_project_the_cli_reads(qtbot, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    main = window(qtbot, project)
    first, second = bgee(tmp_path), bg2ee(tmp_path)
    choose(main.game, first, second)
    main.game.preferred.setCurrentIndex(main.game.preferred.findData("it_IT"))
    main.game.fallback.setCurrentIndex(main.game.fallback.findData("en_US"))
    qtbot.mouseClick(main.next, Qt.MouseButton.LeftButton)
    assert main.current == 1
    values = load_config(explicit=str(project / api.PROJECT_FILE)).values
    assert values == {"bgee_dir": first, "bg2ee_dir": second,
                      "language_preference": "it_IT,en_US"}
    qtbot.mouseClick(main.back, Qt.MouseButton.LeftButton)
    assert main.current == 0


def test_one_game_shows_only_its_folder(qtbot, tmp_path):
    page = GamePage(str(tmp_path))
    qtbot.addWidget(page)
    page.show()
    page.radios["BG2EE"].setChecked(True)
    assert page.bg2ee.isVisible() and not page.bgee.isVisible()
    choose(page, "", bg2ee(tmp_path))
    assert page.is_complete()
    assert api.load_project(page.save().rsplit(os.sep, 1)[0])["game"] == "BG2EE"


def test_a_saved_project_opens_where_it_was_left(qtbot, tmp_path):
    first = bgee(tmp_path)
    api.save_project(str(tmp_path), "BGEE", first, None, ["fr_FR", "en_US"])
    page = GamePage(str(tmp_path))
    qtbot.addWidget(page)
    assert page.game() == "BGEE" and page.bgee.path() == first
    assert page.language_preference() == ["fr_FR", "en_US"] and page.is_complete()


def test_an_eet_install_that_stopped_is_reached_after_closing(qtbot, tmp_path):
    """The first page said to go to the installation page, and kept Next off."""
    from test_project import begun
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two])
    api.save_project(project, "EET", one, two)
    page = GamePage(project)
    qtbot.addWidget(page)
    assert page.is_complete() and "own installation: the installation page" in page.findings.text()
    assert "Problem" not in page.findings.text() and "are what EET needs" not in page.findings.text()


def test_the_folders_are_looked_at_again_after_a_restore(qtbot, tmp_path):
    """The game was clean again, and the first page still said it was EET."""
    from test_project import begun
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two])
    api.save_project(project, "EET", one, two)
    main = window(qtbot, tmp_path / "project")
    assert "EET already" in main.game.findings.text()
    os.remove(os.path.join(two, "WeiDU.log"))
    os.remove(os.path.join(two, "override", "EET.flag"))
    main._restore_closed(0)
    assert "are what EET needs" in main.game.findings.text() and main.next.isEnabled()


def test_the_report_is_saved_from_any_page(qtbot, tmp_path, monkeypatch):
    """The page with its button is the last one, and may be out of reach."""
    from iemod_fetch_gui import text as qtext
    from test_project import begun
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    main = window(qtbot, tmp_path)
    assert not main.report_action.isEnabled()                       # nothing was installed
    project = begun(tmp_path, [one, two], record="{")               # and Next is off
    api.save_project(project, "EET", one, two)
    main = window(qtbot, tmp_path / "project")
    assert main.report_action.isEnabled() and not main.next.isEnabled()
    told, dest = [], tmp_path / "r.zip"
    monkeypatch.setattr(qtext, "information", lambda *args: told.append(args[2]))
    monkeypatch.setattr(main.install, "choose_report_path", lambda: "")
    main.report_action.trigger()                                    # thought better of
    monkeypatch.setattr(main.install, "choose_report_path", lambda: str(dest))
    for _ in range(2):
        with qtbot.waitSignal(main.install.finished, timeout=20000):
            main.report_action.trigger()
            assert not main.report_action.isEnabled()
        qtbot.waitUntil(lambda: main.report_action.isEnabled(), timeout=5000)
    assert dest.is_file() and len(told) == 2 and "Diagnostic report written" in told[0]


def test_an_eet_half_installed_takes_no_other_plan(qtbot, tmp_path):
    """Past the first page now: the installation page is what refuses it."""
    from test_project import begun
    one, two = bgee(tmp_path), bg2ee(tmp_path)
    project = begun(tmp_path, [one, two])
    games = {"BGEE": one, "EET": two}
    plan = os.path.join(project, "install-plan")
    with open(os.path.join(plan, "WeiDU-BGEE.log"), "w", encoding="utf-8"):
        pass
    assert api.install_progress(plan, games)["state"] == "partial"
    with open(os.path.join(plan, "WeiDU.log"), "w", encoding="utf-8") as fh:
        fh.write("~OTHER/OTHER.TP2~ #0 #0 // x\n~A/A.TP2~ #0 #0 // x\n")
    assert api.install_progress(plan, games)["state"] == "mismatch"
    for resume in (True, False):
        with pytest.raises(api.ConfigError, match="cannot resume|already"):
            api.start_install(plan, games, str(tmp_path), "mod_installer", "weidu",
                              ask=lambda *_: None, resume=resume)


def test_typing_a_path_rechecks_once_the_typing_stops(qtbot, tmp_path):
    page = GamePage(str(tmp_path))
    qtbot.addWidget(page)
    page.radios["BG2EE"].setChecked(True)
    folder = bg2ee(tmp_path)
    with qtbot.waitSignal(page.completeChanged, timeout=2000,
                          check_params_cb=lambda complete: complete) as signal:
        page.bg2ee.edit.setText(folder)
        assert not page.is_complete()          # unchecked until the typing stops
    assert signal.args == [True]


def test_the_phases_are_bws_ngs_and_the_last_one_installs(qtbot, tmp_path):
    from iemod_fetch_gui.pages.install import InstallPage
    main = window(qtbot, tmp_path)
    assert [main.phases.item(i).text() for i in range(main.phases.count())] == [
        f"{n}  {name}" for n, name in enumerate(PHASES, start=1)]
    assert isinstance(main.pages[4], InstallPage)           # M4 item 22c


def test_next_never_saves_a_path_typed_after_the_last_check(qtbot, tmp_path):
    """Review of #31: typing, then Next within the re-check delay."""
    project = tmp_path / "project"
    main = window(qtbot, project)
    main.game.radios["BGEE"].setChecked(True)
    choose(main.game, bgee(tmp_path), "")
    assert main.next.isEnabled()
    main.game.bgee.edit.setText(str(tmp_path / "nowhere"))      # timer pending
    assert not main.next.isEnabled()
    main.go_next()                                               # e.g. a shortcut
    assert main.current == 0 and not (project / api.PROJECT_FILE).exists()


def test_a_broken_project_file_still_opens_the_wizard(qtbot, tmp_path):
    (tmp_path / api.PROJECT_FILE).write_text("[iemod-fetch]\nworkers = many\n")
    main = window(qtbot, tmp_path)
    assert "could not be read" in main.game.findings.text()


def test_the_window_builds_the_tls_context_before_it_is_shown(qtbot, tmp_path, monkeypatch):
    """ADR-0048: on Windows building it reads the certificate store holding
    the GIL; built in a download's thread it froze the window 50-240 ms."""
    from iemod_fetch import net
    monkeypatch.setattr(net, "_HTTPS_CONTEXT", None)
    window(qtbot, tmp_path)                     # constructed, never shown
    assert net._HTTPS_CONTEXT is not None


def test_a_warning_on_the_folders_is_shown_and_does_not_stop_the_wizard(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "check_game_folders", lambda *_a: {
        "ok": True, "problems": [], "warnings": ["BG:EE is <2.6>"], "notes": []})
    window = MainWindow(str(tmp_path / "project"))
    qtbot.addWidget(window)
    window.game.check()
    assert "<b>Warning:</b> BG:EE is &lt;2.6&gt;" in window.game.findings.text()
    assert window.game.is_complete()


def test_what_weidu_would_leave_out_is_unticked_from_the_install_page(qtbot, tmp_path):
    """The button's answer reaches the mods page, the saved selection and the
    install page, which looks again (ADR-0092)."""
    from gui.test_m3_end_to_end import EET, TW, UB, check, load, plan
    api.save_project(str(tmp_path), "EET")
    main = MainWindow(str(tmp_path), load=load, check=check, plan=plan)
    qtbot.addWidget(main)
    seen = []
    main.install.services.refusals = lambda _game, chosen, *_args: seen.append(chosen) or {}
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    for key in [(UB, 0), (EET, 0), (TW, 100)]:
        main.mods.items[key].setCheckState(0, Qt.CheckState.Checked)
    with qtbot.waitSignal(main.order.planned, timeout=5000):
        main.install.removeWanted.emit([[TW, 100]])
    assert main.mods.chosen() == [(UB, 0), (EET, 0)]
    assert TW not in (tmp_path / api.SELECTION_FILE).read_text()
    qtbot.waitUntil(lambda: seen == [[(UB, 0), (EET, 0)]], timeout=5000)
    assert main.install.wanted[1] == [(UB, 0), (EET, 0)]


def test_the_mods_the_languages_hide_reach_the_install_plan(qtbot, tmp_path):
    """For its why.txt (ADR-0086): by name, and none that is chosen."""
    from gui.test_m3_end_to_end import check, load, plan
    api.save_project(str(tmp_path), "EET", language_preference=["it"])
    main = MainWindow(str(tmp_path), load=load, check=check, plan=plan)
    qtbot.addWidget(main)
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    first, second, *_rest = main.mods.mods
    for mod, code in ((first, "ru_RU"), (second, "it_IT")):
        mod.update(languages=[code], text_free=False, any_language=False)
    hidden = main.mods.hidden_by_language()
    assert first.get("name", first["key"]) in hidden
    assert second.get("name", second["key"]) not in hidden
    seen = []
    services = main.install.services
    services.refusals = lambda *_args: {}
    services.plan = lambda *args: seen.append(args) or {"plan_dir": str(tmp_path)}
    from iemod_fetch_gui.pages.install import _plan_and_questions
    main.install.prepare("EET", [], {}, hidden)
    _plan_and_questions(services, "EET", [], {}, str(tmp_path), hidden=main.install.hidden)
    assert seen[0][4] == hidden


def test_a_selection_that_cannot_be_saved_is_not_planned_or_looked_at(qtbot, tmp_path, monkeypatch):
    from gui.test_m3_end_to_end import EET, TW, UB, check, load, plan
    api.save_project(str(tmp_path), "EET")
    main = MainWindow(str(tmp_path), load=load, check=check, plan=plan)
    qtbot.addWidget(main)
    seen, said = [], []
    main.install.services.refusals = lambda *_args: seen.append(1) or {}
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    for key in [(UB, 0), (EET, 0), (TW, 100)]:
        main.mods.items[key].setCheckState(0, Qt.CheckState.Checked)

    def full():
        raise OSError("disk full")
    monkeypatch.setattr(main.mods, "save", full)
    monkeypatch.setattr("iemod_fetch_gui.text.critical", lambda _p, _t, text: said.append(text))
    main.install.removeWanted.emit([[TW, 100]])
    qtbot.wait(100)
    assert said == ["disk full"] and seen == [] and main.install.wanted is None


def taking(qtbot, tmp_path, monkeypatch, there=True):
    """The wizard with one component that cannot run on 2.7, by its fake check."""
    from gui.test_m3_end_to_end import EET, TW, UB, check, load, plan
    api.save_project(str(tmp_path), "EET")
    main = MainWindow(str(tmp_path), load=load, check=check, plan=plan)
    qtbot.addWidget(main)
    seen = []

    def judge(_game, chosen, *_args):
        seen.append(list(chosen))
        noted = api._noted(str(tmp_path), [], chosen, "")
        item = {"mod": "TW", "key": "tw", "component": 100, "name": "", "log": "WeiDU.log",
                "chosen": [[TW, 100]], "game": "EET", "patch": "2.7", "version": "v1",
                "source": "a page", "works_from": "v2", "reason": "will not work", "kept": False}
        entries = api.notes.taken_out(api._load_notes(str(tmp_path)))
        item["kept"] = bool(entries)
        return {"unfit": [item] if (TW, 100) in chosen else [], **noted}
    main.install.services.refusals = judge
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    for key in [(UB, 0), (EET, 0), (TW, 100)]:
        main.mods.items[key].setCheckState(0, Qt.CheckState.Checked)
    main.stack.setCurrentIndex(main.pages.index(main.install if there else main.mods))
    main.install.prepare("EET", main.mods.chosen(), main.mods.labels())
    return main, seen, (TW, 100)


def test_what_cannot_run_is_unticked_remembered_and_can_be_put_back(qtbot, tmp_path, monkeypatch):
    main, seen, key = taking(qtbot, tmp_path, monkeypatch)
    qtbot.waitUntil(lambda: len(seen) == 2 and main.install._judging is None, timeout=5000)
    assert key not in main.mods.chosen() and key[0] not in (tmp_path / api.SELECTION_FILE).read_text()
    entry, = api.notes.taken_out(api._load_notes(str(tmp_path)))
    assert (entry.tp2, entry.component, entry.put_back) == (*key, False)
    main.install.putBackWanted.emit([
        {"tp2": key[0].upper().replace(".TP2", ".tp2"), "component": key[1], "game": "EET", "mod": "TW"}])
    qtbot.waitUntil(lambda: len(seen) == 3 and main.install._judging is None, timeout=5000)
    assert key in main.mods.chosen() and key[0] in (tmp_path / api.SELECTION_FILE).read_text()
    entry, = api.notes.taken_out(api._load_notes(str(tmp_path)))
    qtbot.wait(100)
    assert entry.put_back and len(seen) == 3                    # not taken out again


def test_what_cannot_be_written_down_is_not_taken_out(qtbot, tmp_path, monkeypatch):
    """A folder that is read-only: "put back" could not be remembered."""
    def refused(*_args):
        raise PermissionError("read-only")
    monkeypatch.setattr(api, "take_out", refused)
    main, seen, key = taking(qtbot, tmp_path, monkeypatch)
    qtbot.waitUntil(lambda: "read-only" in main.install.unfit_text.text(), timeout=5000)
    qtbot.wait(100)
    assert key in main.mods.chosen() and len(seen) == 1


def test_nothing_is_taken_out_once_the_player_has_left_the_page(qtbot, tmp_path, monkeypatch):
    """The answer comes after Back (review of ADR-0093)."""
    main, seen, key = taking(qtbot, tmp_path, monkeypatch, there=False)
    qtbot.waitUntil(lambda: len(seen) == 1 and main.install._judging is None, timeout=5000)
    qtbot.wait(100)
    assert key in main.mods.chosen() and not (tmp_path / api.NOTES_FILE).exists()


def test_one_that_is_not_on_the_page_is_not_put_back_in_silence(qtbot, tmp_path, monkeypatch):
    main, seen, key = taking(qtbot, tmp_path, monkeypatch)
    qtbot.waitUntil(lambda: len(seen) == 2 and main.install._judging is None, timeout=5000)
    said, before = [], (tmp_path / api.NOTES_FILE).read_bytes()
    monkeypatch.setattr("iemod_fetch_gui.text.critical", lambda _p, title, text: said.append(text))
    main.install.putBackWanted.emit([
        {"tp2": key[0], "component": 100, "back": 9999, "game": "EET", "mod": "TW"}])
    assert "TW #100" in said[0] and len(seen) == 2
    assert (tmp_path / api.NOTES_FILE).read_bytes() == before


def test_nothing_is_taken_out_while_something_runs(qtbot, tmp_path, monkeypatch):
    main, seen, key = taking(qtbot, tmp_path, monkeypatch, there=False)
    qtbot.waitUntil(lambda: len(seen) == 1 and main.install._judging is None, timeout=5000)
    main.stack.setCurrentIndex(main.pages.index(main.install))
    monkeypatch.setattr(main.download, "running", lambda: True)
    main._take_out(main.install.refusals["unfit"])
    assert key in main.mods.chosen() and not (tmp_path / api.NOTES_FILE).exists()


def test_what_a_loaded_preset_brings_back_is_taken_out_again_and_said(qtbot, tmp_path,
                                                                      monkeypatch):
    """A preset is ticked exactly (ADR-0095), then judged as any choice: what cannot
    run is named with its reason and "Put back", unless the player put it back."""
    main, seen, key = taking(qtbot, tmp_path, monkeypatch)
    done = lambda: main.install._judging is None and key not in main.mods.chosen()  # noqa: E731
    qtbot.waitUntil(lambda: len(seen) == 2 and done(), timeout=5000)
    from gui.test_m3_end_to_end import UB
    preset = [(UB, 0), key]
    assert main.mods.apply_preset(preset) == [] and key in main.mods.chosen()
    assert api.notes.taken_out(api._load_notes(str(tmp_path))) == []        # judged anew
    main.install.prepare("EET", main.mods.chosen(), main.mods.labels())
    qtbot.waitUntil(lambda: len(seen) == 4 and done(), timeout=5000)
    entry, = api.notes.taken_out(api._load_notes(str(tmp_path)))
    assert (entry.tp2, entry.component, entry.put_back) == (*key, False)
    api.put_back(str(tmp_path), [{"tp2": key[0], "component": key[1], "game": "EET"}])
    main.mods.apply_preset(preset)
    main.install.prepare("EET", main.mods.chosen(), main.mods.labels())
    qtbot.waitUntil(lambda: len(seen) == 5 and main.install._judging is None, timeout=5000)
    qtbot.wait(100)
    assert key in main.mods.chosen() and len(seen) == 5


# ------------------------------------------------- the trial of 4.6.0 as a whole
def at_the_download(qtbot, tmp_path):
    """The window on the download page, the order planned with no mod here."""
    from gui.test_m3_end_to_end import EET, UB, check, load, plan
    api.save_project(str(tmp_path), "EET")
    seen = []

    def planned(*args):
        seen.append(os.path.isdir(tmp_path / "Mods" / "ub"))
        found = plan(*args)
        if seen[-1]:
            found["violations"] = ["[WeiDU.log] UB should be installed before EET"]
        return found
    main = MainWindow(str(tmp_path), load=load, check=check, plan=planned)
    qtbot.addWidget(main)
    main.install.services.refusals = lambda *_args: {}
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    for key in [(UB, 0), (EET, 0)]:
        main.mods.items[key].setCheckState(0, Qt.CheckState.Checked)
    main.stack.setCurrentIndex(1)
    with qtbot.waitSignal(main.order.planned, timeout=5000):
        main.go_next()
    assert seen == [False] and "should be" not in main.order.problems.text()
    main.go_next()
    folder = tmp_path / "Mods" / "ub"
    folder.mkdir(parents=True)
    (folder / "setup-ub.tp2").write_text("BACKUP ~ub/backup~\nAUTHOR ~x~\nBEGIN ~c~\n")
    return main, seen


def test_the_names_that_differ_are_said_on_the_download_page_before_next(qtbot, tmp_path, monkeypatch):
    """Not on the installation page, where the packages' player had gone past it."""
    from gui.test_m3_end_to_end import UB
    said = []
    main, _seen = at_the_download(qtbot, tmp_path)
    monkeypatch.setattr("iemod_fetch_gui.text.information",
                        lambda _p, _title, text: said.append((main.current, text)))
    monkeypatch.setattr(api, "changed_components", lambda rows, labels, *_: {
        key: api.NameCheck(labels[key], "Other", reworded=True, unsure=True) for key in rows})
    here = json.loads(json.dumps(main.mods.mods))           # the list, read again: UB is here
    for tp2 in (t for mod in here for t in mod["tp2s"] if t["tp2"] == UB):
        tp2["origin"] = "tp2"
        for component in tp2["components"]:
            component["name"] = "Other"
    main.mods.load = lambda *_args: here
    main.download.finished.emit()
    for _ in range(500):                        # from the end of the download on
        if said:
            break
        assert not main.next.isEnabled()
        qtbot.wait(10)
    assert [page for page, _text in said] == [3] and '"Other"' in said[0][1]


def test_the_order_is_planned_again_once_the_mods_are_here(qtbot, tmp_path):
    """Their own tp2s say what goes before what: the order planned without them
    showed no rule in red, and the install then said it broke two."""
    main, seen = at_the_download(qtbot, tmp_path)
    main.download.finished.emit()                        # a run of it has ended
    qtbot.waitUntil(lambda: seen == [False, True] and main.order.is_complete(), timeout=5000)
    main.go_back()
    assert "UB should be installed before EET" in main.order.problems.text()
    main.download.finished.emit()                        # nothing new: not planned again
    qtbot.wait(200)
    assert seen == [False, True]


def test_install_pressed_while_the_order_is_planned_again_has_the_new_order(
        qtbot, tmp_path, monkeypatch):
    """The install writes its own plan, from the mods as they are on disk: it
    neither waits for the order page nor takes the order shown there before."""
    import json
    import shutil
    import threading

    from gui import test_install as installing
    world = installing.make_world(tmp_path)
    installing.backed_up(world)
    mods = tmp_path / "Mods"
    shutil.rmtree(tmp_path / "mods")                 # the same folder, on Windows and macOS
    api.save_project(str(tmp_path), "BG2EE")
    services = world["services"]
    services.mods_dir = lambda _project: str(mods)
    services.refusals = lambda *_args: {}
    services.plan = lambda game, chosen, labels, folder, *_hidden: api.write_install_plan(
        game, chosen, labels, folder=folder, order_catalogue=str(krion),
        data_dir=str(tmp_path / "no-cache"))
    krion = tmp_path / "krion"
    (krion / "mods").mkdir(parents=True)
    (krion / "categories.json").write_text(json.dumps({"categories": {"TWEAKS": {}}}))
    for place, name in enumerate(("aaa", "zzz")):
        (krion / "mods" / f"{name}.json").write_text(json.dumps(
            {"t": name, "c": "TWEAKS", "ord": place,
             "co": [{"n": name, "cn": 0, "wc": 0, "wp": f"{name}/setup-{name}.tp2"}]}))
    chosen = [("aaa/setup-aaa.tp2", 0), ("zzz/setup-zzz.tp2", 0)]

    def requirer_first():
        (log,) = (tmp_path / api.INSTALL_PLAN_DIR).glob("WeiDU*.log")
        text = log.read_text(encoding="utf-8").lower()
        return text.index("setup-aaa") < text.index("setup-zzz")
    services.plan("BG2EE", chosen, {}, str(tmp_path))
    assert requirer_first()                          # with no mod here: the community's
    going, started = threading.Event(), threading.Event()

    def slow(*_args):
        started.set()
        going.wait(20)
        return {}
    main = MainWindow(str(tmp_path), load=lambda *_args: [], plan=slow, install=services)
    qtbot.addWidget(main)
    main.install.prepare("BG2EE", chosen, {})
    main.stack.setCurrentIndex(main.pages.index(main.install))
    installing.settled(qtbot, main.install)
    for name, needs in (("aaa", "REQUIRE_COMPONENT ~zzz/setup-zzz.tp2~ ~0~ ~zzz first~\n"),
                        ("zzz", "")):
        (mods / name).mkdir(parents=True)
        (mods / name / f"setup-{name}.tp2").write_text(
            f"BACKUP ~{name}/backup~\nAUTHOR ~x~\nBEGIN ~{name}~ DESIGNATED 0\n{needs}")
    asked = []

    def confirm(_title, text, _more=""):
        asked.append((going.is_set(), requirer_first(), text))
        return False
    monkeypatch.setattr(main.install, "confirm", confirm)
    try:
        main._mods_arrived()
        assert started.wait(5) and not main.order.is_complete()
        assert main.install.install_button.isEnabled(), main.install.ready()
        main.install.install_button.click()
        qtbot.waitUntil(lambda: bool(asked), timeout=20000)
        assert asked[0][:2] == (False, False), asked      # not waited for, and the new order
    finally:
        going.set()
    qtbot.waitUntil(lambda: main.order._planning is None, timeout=5000)


def test_the_order_page_is_told_that_the_mods_brought_the_rules(qtbot, tmp_path, monkeypatch):
    main, _seen = at_the_download(qtbot, tmp_path)
    told = []
    monkeypatch.setattr(main.order, "start", lambda *_a, **how: told.append(how))
    main.download.finished.emit()
    qtbot.waitUntil(lambda: bool(told), timeout=5000)
    assert told == [{"came": True}]


def test_the_order_is_planned_again_after_what_runs(qtbot, tmp_path, monkeypatch):
    main, seen = at_the_download(qtbot, tmp_path)
    monkeypatch.setattr(main.install, "running", lambda: True)
    main.download.finished.emit()                        # and Install pressed at once
    qtbot.wait(200)
    assert seen == [False]
    monkeypatch.setattr(main.install, "running", lambda: False)
    monkeypatch.setattr(main.mods, "settling", lambda: True)      # the list is being read
    main.install.finished.emit()
    qtbot.wait(100)
    assert seen == [False]
    monkeypatch.setattr(main.mods, "settling", lambda: False)
    main.mods.failed = True                              # no list: nothing to plan
    main.install.finished.emit()
    qtbot.wait(100)
    assert seen == [False]
    main.mods.failed = False
    main.install.finished.emit()
    qtbot.waitUntil(lambda: seen == [False, True], timeout=5000)


# ------------------------------------------- the language of the game (ADR-0100)
def with_texts(folder, *codes):
    for code in codes:
        os.makedirs(os.path.join(folder, "lang", code), exist_ok=True)
        with open(os.path.join(folder, "lang", code, "dialog.tlk"), "wb") as fh:
            fh.write(TLK)
    return folder


def pick(combo, code):
    combo.setCurrentIndex(combo.findData(code))
    combo.activated.emit(combo.currentIndex())


def test_the_game_is_played_in_a_language_both_games_have(qtbot, tmp_path):
    page = GamePage(str(tmp_path))
    qtbot.addWidget(page)
    choose(page, with_texts(bgee(tmp_path), "en_US", "it_IT", "fr_FR"),
           with_texts(bg2ee(tmp_path), "en_US", "it_IT", "de_DE"))
    assert [page.texts.itemData(n) for n in range(page.texts.count())] == [None, "en_US", "it_IT"]
    assert page.texts.currentText() == "Automatic: English (en_US)"
    pick(page.preferred, "it_IT")
    assert page.texts.currentText() == "Automatic: Italian (it_IT)"
    pick(page.preferred, "de_DE")
    assert "the games have no German (de_DE)" in page.findings.text()
    assert page.is_complete()
    pick(page.texts, "it_IT")                            # the player's word, kept
    page.save()
    again = GamePage(str(tmp_path))
    qtbot.addWidget(again)
    assert again.texts.currentData() == "it_IT"
    (tmp_path / "b").mkdir()
    other = GamePage(str(tmp_path / "b"))               # start over: what is on this page
    qtbot.addWidget(other)
    other.take(page)
    assert other.texts.currentData() == "it_IT"


def test_next_waits_while_a_game_has_not_the_chosen_language(qtbot, tmp_path):
    first, second = with_texts(bgee(tmp_path), "en_US"), with_texts(bg2ee(tmp_path), "en_US")
    api.save_project(str(tmp_path), "EET", first, second, ["it_IT"], "it_IT")
    page = GamePage(str(tmp_path))
    qtbot.addWidget(page)
    assert not page.is_complete()
    assert page.texts.currentText() == "Italian (it_IT) - not in the game"
    assert "cannot go to Italian (it_IT)" in page.findings.text()
    pick(page.texts, None)
    assert page.is_complete()


def test_the_language_an_installation_was_begun_in_cannot_be_changed(qtbot, tmp_path):
    folder = with_texts(bg2ee(tmp_path), "en_US", "it_IT")
    plan = tmp_path / api.INSTALL_PLAN_DIR
    plan.mkdir()
    for path in (plan / "WeiDU.log", os.path.join(folder, "WeiDU.log")):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("~UB/SETUP-UB.TP2~ #0 #0 // x\n")
    (plan / "run.json").write_text(json.dumps({"folders": [folder]}))
    api.save_project(str(tmp_path), "BG2EE", None, folder, ["it_IT"])
    page = GamePage(str(tmp_path))
    qtbot.addWidget(page)
    assert page.texts.currentText() == "English (en_US)" and not page.texts.isEnabled()
    assert "game&#x27;s English (en_US) texts, and goes on in them" in page.findings.text()
    assert page.is_complete()
