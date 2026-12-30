"""
EET as its archives really are (ADR-0075), from the first install on a real
game: EET_end beside EET and not inside it, and EET v15's own copy of WeiDU,
which a case-sensitive file system lost.
"""
import os
import subprocess

import pytest

from iemod_fetch import choices, install_run, pi
from iemod_fetch.errors import ConfigError
from iemod_fetch.naming import where_shipped
from iemod_fetch.weidu import parse_weidu_log

WEIDU = os.environ.get("IEMOD_WEIDU", "")
OLD = "eet\\EET_end\\EET_end.tp2"
NEW = "EET_end/EET_end.tp2"
# krion64's record as it is on 2026-12-27: the core's #100 is in it too
KRION = {"t": "EET_end", "co": [
    {"n": "Standard installation", "cn": 0, "wf": "eet", "wp": OLD, "wc": 0},
    {"n": "Create desktop shortcut", "cn": 100, "wf": "eet", "wp": OLD}]}
# the two lines of EET v15.0's lib/macros.tph and lib/bgee_dir.tph that matter
# here, in other words: a file under data/EET, then WeiDU copied to data/<tp2>
MACROS = "bin_folder = EVAL ~weidu_external/data/%TP2_BASE_NAME%~\n"


def test_krion64s_eet_end_is_offered_where_the_archive_has_it():
    found = choices.from_krion([KRION])
    assert list(found) == ["eetend"]
    (tp2,) = found["eetend"]
    assert tp2.tp2 == NEW and [c.number for c in tp2.components] == [0]


def test_eet_end_stays_once_eet_is_downloaded():
    """The user's report: EET staged, EET_end was there with no component."""
    core = choices.ModTp2("eet/EET.tp2", choices.TP2, [choices.Component(0, "core")])
    both = choices.merged({"eet": [core]}, choices.from_krion([KRION]))
    assert [t.tp2 for t in both["eetend"]] == [NEW]


def test_a_log_with_the_old_path_downloads_and_installs_the_real_one():
    mods = parse_weidu_log(f"~{OLD}~ #8 #0 // Standard installation\n").mods
    (mod,) = mods.values()
    assert (mod.folder, mod.tp2_file) == ("EET_end", "EET_end.tp2")
    assert mod.components[0].path == NEW.replace("/", "\\")     # its separators kept


def test_a_project_infinity_label_names_the_real_path():
    index = pi.add_krion(pi.LabelIndex(), [
        {"co": [{"wp": OLD, "wc": 0, "pi": "EET_end-std"}]}])
    selection, _notes = pi.selection_from_pi(
        pi.parse_pi_list('EET_end-std;Standard installation'), "EET", index)
    assert selection.installs[0].components[0].tp2 == NEW


def test_every_other_path_is_left_as_it_is():
    for path in ("eet\\EET.TP2", "EET_end/EET_end.tp2", "x/EET_end/EET_end.tp2"):
        assert where_shipped(path) == path


def test_only_the_eet_core_needs_an_end():
    assert choices.finishes("eet", 0) == "eetend"
    assert choices.finishes("eet", 100) is None and choices.finishes("ub", 0) is None


def test_eets_core_without_its_end_is_said():
    from iemod_fetch import api
    assert "EET_end" in api.install_unfinished([("eet/EET.tp2", 0), ("ub/ub.tp2", 0)])
    for whole in ([("eet/EET.tp2", 0), (NEW, 1)], [("ub/ub.tp2", 0)]):
        assert api.install_unfinished(whole) is None


def test_a_selection_with_the_old_path_reads_as_the_new():
    import json
    from iemod_fetch.selection import parse_selection
    text = json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": [{"tp2": OLD.replace("\\", "/"), "component": 0}]}]})
    assert parse_selection(text).installs[0].components[0].tp2 == NEW


def test_eets_tools_for_authors_are_not_mods_to_choose():
    one = [{"number": 0, "name": "x"}]
    found = choices.from_described([
        {"tp2": "eet/EET.tp2", "components": one},
        {"tp2": "eet/other/EET_modConverter/EET_modConverter.tp2", "components": one}])
    assert [t.tp2 for t in found["eet"]] == ["eet/EET.tp2"]


# ------------------------------------------------- the data folder's two names
@pytest.fixture
def eet(tmp_path):
    mods, game = tmp_path / "mods", tmp_path / "game"
    (mods / "eet" / "lib").mkdir(parents=True)
    (mods / "eet" / "lib" / "macros.tph").write_text(MACROS)
    game.mkdir()
    return game, mods


@pytest.mark.skipif(os.name == "nt", reason="Windows does not tell EET from eet")
@pytest.mark.parametrize("before", [(), ("EET",), ("eet",)])
def test_both_names_lead_to_one_folder(eet, before):
    game, mods = eet
    data = game / "weidu_external" / "data"
    for name in before:
        (data / name).mkdir(parents=True)
    install_run.prepare_eet(str(game), str(mods))
    (data / "EET" / "weidu").write_text("x")
    assert (data / "eet" / "weidu").read_text() == "x"
    assert install_run.prepare_eet(str(game), str(mods)) is None       # again: nothing to do


@pytest.mark.skipif(os.name == "nt", reason="Windows does not tell EET from eet")
@pytest.mark.parametrize("full", ["EET", "eet"])
def test_a_second_folder_made_by_hand_gives_way_when_empty(eet, full):
    """Review of #182: `mkdir .../eet` after EET's message left two folders,
    and the core failed again."""
    game, mods = eet
    if (game.parent / "GAME").exists():
        pytest.skip("this file system does not tell EET from eet")
    data = game / "weidu_external" / "data"
    for name in ("EET", "eet"):
        (data / name).mkdir(parents=True)
    (data / full / "kept").write_text("x")
    install_run.prepare_eet(str(game), str(mods))
    assert (data / "EET" / "kept").exists() and (data / "eet" / "kept").exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows does not tell EET from eet")
def test_two_folders_with_files_stop_the_install(eet):
    game, mods = eet
    if (game.parent / "GAME").exists():
        pytest.skip("this file system does not tell EET from eet")
    for name in ("EET", "eet"):
        (game / "weidu_external" / "data" / name).mkdir(parents=True)
        (game / "weidu_external" / "data" / name / name).write_text("x")
    with pytest.raises(ConfigError, match="keep one"):
        install_run.prepare_eet(str(game), str(mods))


def test_an_eet_that_keeps_no_copy_there_is_left_alone(eet):
    game, mods = eet
    (mods / "eet" / "lib" / "macros.tph").write_text("nothing\n")
    assert install_run.prepare_eet(str(game), str(mods)) is None
    assert os.listdir(game) == []


@pytest.mark.skipif(os.name == "nt", reason="Windows does not tell EET from eet")
def test_a_link_that_cannot_be_made_stops_it_before_the_install(eet, monkeypatch):
    game, mods = eet
    if (game.parent / "GAME").exists():
        pytest.skip("this file system does not tell EET from eet")

    def refused(*_args, **_kwargs):
        raise PermissionError("no links here")
    monkeypatch.setattr(os, "symlink", refused)
    with pytest.raises(ConfigError, match="both its names, EET and eet"):
        install_run.prepare_eet(str(game), str(mods))


# ------------------------------------------------- the BG:EE folder EET asks for
ASKS = """ACTION_IF (FILE_EXISTS ~weidu_external/data/EET/bgee_dir.txt~) BEGIN
  COPY ~weidu_external/data/EET/bgee_dir.txt~ ~weidu_external/data/EET/bgee_dir.txt~
    READ_ASCII 0x0 bgee_dir (%SOURCE_SIZE%)
  PRINT ~got=[%bgee_dir%]~
END ELSE BEGIN
  PRINT ~Inserisci il percorso~
  ACTION_READLN bgee_dir
END
"""


def test_eet_is_told_the_folder_it_would_ask_for(eet):
    """The user's install asked, in Italian, for a folder the project had."""
    game, mods = eet
    install_run.prepare_eet(str(game), str(mods))
    told = game / "weidu_external" / "data" / "EET" / "bgee_dir.txt"
    for folder in ("Baldur's Gate - Enhanced Edition", "another"):
        install_run.tell_eet(str(game), str(game / folder))
        assert told.read_bytes() == str(game / folder).encode()       # and no line end


def test_a_folder_that_cannot_be_written_only_leaves_eet_asking(eet):
    game, _mods = eet
    (game / "weidu_external").write_text("a file")
    install_run.tell_eet(str(game), str(game))


def test_a_file_naming_another_game_does_not_stay(eet, monkeypatch):
    """Review of #182: EET would have imported the game of an earlier install."""
    import builtins
    game, _mods = eet
    install_run.tell_eet(str(game), "/old")
    told = game / "weidu_external" / "data" / "EET" / "bgee_dir.txt"
    real = builtins.open

    def refused(path, *args, **kwargs):
        if str(path) == str(told):
            raise PermissionError("read-only")
        return real(path, *args, **kwargs)
    monkeypatch.setattr(builtins, "open", refused)
    install_run.tell_eet(str(game), "/new")
    assert not told.exists()
    told.mkdir()                                  # nothing removes this one
    monkeypatch.setattr(os, "remove", lambda _path: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(ConfigError, match="neither written nor removed"):
        install_run.tell_eet(str(game), "/new")


@pytest.mark.parametrize("lib,asked", [(ASKS, []), ("ACTION_READLN bgee_dir\n", ["bgee_dir"])])
def test_the_questionnaire_leaves_out_what_eet_is_told(tmp_path, monkeypatch, lib, asked):
    from iemod_fetch import api
    (tmp_path / "mods" / "eet" / "lib").mkdir(parents=True)
    (tmp_path / "mods" / "eet" / "lib" / "bgee_dir.tph").write_text(lib)
    (tmp_path / "mods" / "eet" / "eet.tp2").write_text(
        "BACKUP ~b~\nAUTHOR ~a~\nBEGIN ~core~\nINCLUDE ~%MOD_FOLDER%/lib/bgee_dir.tph~\n")
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan" / "WeiDU.log").write_text("~eet\\eet.tp2~ #0 #0 // core\n")
    (one,) = api.install_questions(str(tmp_path / "plan"), str(tmp_path / "mods"))["components"]
    assert len(one["questions"]) == len(asked)
    if not asked:                      # kept aside: EET asks if it refuses the folder
        assert len(one["told"]) == 1
    given = {}
    monkeypatch.setattr(install_run, "start", lambda *_a, **kw: given.update(kw))
    api.start_install(str(tmp_path / "plan"), {}, str(tmp_path / "mods"), "", "", lambda *_a: "")
    assert len(given["expected"][("eet.tp2", 0)]) == 1


@pytest.mark.skipif(not os.path.isfile(WEIDU) or os.name == "nt",
                    reason="real WeiDU not given (IEMOD_WEIDU)")
def test_the_real_weidu_reads_the_folder_and_does_not_ask(eet):
    from test_real_weidu import make_game
    game, _mods = eet
    game.rmdir()
    make_game(str(game), "BG2EE")
    (game / "eet").mkdir()
    (game / "eet" / "eet.tp2").write_text(
        "BACKUP ~weidu_external/backup/EET~\nAUTHOR ~a~\nBEGIN ~core~\n" + ASKS)
    first = game.parent / "Baldur's Gate - Ed\u00eczione"
    install_run.tell_eet(str(game), str(first))
    said = subprocess.run([WEIDU, "eet/eet.tp2", "--game", ".", "--no-exit-pause",
                           "--noautoupdate", "--language", "0", "--use-lang", "en_US",
                           "--force-install-list", "0"], cwd=game, capture_output=True,
                          encoding="utf-8", timeout=60, check=False,
                          stdin=subprocess.DEVNULL).stdout
    assert f"got=[{first}]" in said and "Inserisci" not in said


TP2 = """BACKUP ~weidu_external/backup/EET~
AUTHOR ~iemod-fetch test~
BEGIN ~core~
<<<<<<<< .../dir.txt
x
>>>>>>>>
COPY + ~.../dir.txt~ ~weidu_external/data/EET/bgee_dir.txt~
OUTER_SPRINT bin ~weidu_external/data/%TP2_BASE_NAME%~
MKDIR ~%bin%~
COPY ~%WEIDU_EXECUTABLE%~ ~%bin%/weidu~
AT_NOW code ~chmod +x "%bin%/weidu" && "%bin%/weidu" --version~ EXACT
PRINT ~code=[%code%]~
"""


@pytest.mark.skipif(not os.path.isfile(WEIDU) or os.name == "nt",
                    reason="real WeiDU not given (IEMOD_WEIDU)")
@pytest.mark.parametrize("prepared", [False, True])
def test_the_real_weidu_starts_eets_copy_once_both_names_are_there(eet, prepared):
    """The failure itself, and its end. Without the link, WeiDU copies into
    EET and the shell looks in eet: that half says EET still needs it."""
    from test_real_weidu import make_game
    game, mods = eet
    if (game.parent / "GAME").exists():
        pytest.skip("this file system does not tell EET from eet")
    game.rmdir()
    make_game(str(game), "BG2EE")
    (game / "eet").mkdir()
    (game / "eet" / "eet.tp2").write_text(TP2)
    if prepared:
        install_run.prepare_eet(str(game), str(mods))
    said = subprocess.run([WEIDU, "eet/eet.tp2", "--game", ".", "--no-exit-pause",
                           "--noautoupdate", "--language", "0", "--use-lang", "en_US",
                           "--force-install-list", "0"], cwd=game, capture_output=True,
                          text=True, timeout=60, check=False,
                          stdin=subprocess.DEVNULL).stdout
    assert ("code=[0]" in said) is prepared, said[-1500:]
