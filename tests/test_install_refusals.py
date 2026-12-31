"""
What WeiDU will leave out of a wizard's install, said before it (ADR-0092): from
the staged mods' own tp2s, on the plan the install runs.
"""
import os

import pytest

from iemod_fetch import api

KRION = os.path.join(os.path.dirname(__file__), "data", "krion")
# the shape of EEUITweaks 4.0.7's predicates, written for the test
TWEAKS = "".join(f"BEGIN ~Tweak {number}~ DESIGNATED {number}\nREQUIRE_PREDICATE {asked} @1\n"
                 for number, asked in (
    (1040, "GAME_IS ~bgee bg2ee eet~"),
    (1060, "GAME_IS ~bgee bg2ee~ OR (GAME_IS ~eet~ AND MOD_IS_INSTALLED ~EET_gui.tp2~ ~0~)"),
    (2080, "GAME_IS ~bgee~ AND NOT MOD_IS_INSTALLED ~LeUI.tp2~ ~0~"),
    (2090, "GAME_IS ~pstee~"), (2100, "GAME_IS ~pstee~ AND FILE_EXISTS_IN_GAME ~ui.menu~"),
    (2140, "GAME_IS ~bgee~ AND NOT FILE_EXISTS_IN_GAME ~x.menu~"),
    (4030, "GAME_IS ~bg2ee eet~ @1 SUBCOMPONENT ~Books~ (NOT MOD_IS_INSTALLED ~LeUI.tp2~ ~0~)"),
    (3000, "NOT FILE_EXISTS_IN_GAME ~y.menu~"), (4000, "MOD_IS_INSTALLED ~gone.tp2~ ~0~")))
UI = "eeuitweaks/eeuitweaks.tp2"
CHOSEN = [("EET/EET.tp2", 0), *((UI, n) for n in (1040, 1060, 2080, 2090, 2100, 2140, 3000)),
          ("absent/absent.tp2", 0), ("EET_end/EET_end.tp2", 0)]
IMPOSSIBLE = {1060, 2080, 2090, 2100, 2140}


def staged(folder):
    for name, text in (("eeuitweaks", TWEAKS), ("EET", "BEGIN ~core~\n"),
                       ("EET_end", "BEGIN ~end~\nREQUIRE_PREDICATE GAME_IS ~eet~ @1\n")):
        (folder / "Mods" / name).mkdir(parents=True)
        (folder / "Mods" / name / f"{name}.tp2").write_text(text)
    return {"folder": str(folder), "target": str(folder / "Mods"), "order_catalogue": KRION,
            "data_dir": str(folder / "no-cache")}


def test_the_plan_says_which_components_weidu_will_leave_out(tmp_path):
    extra = staged(tmp_path)
    for found in (api.write_install_plan("EET", CHOSEN, **extra)["refusals"],
                  api.selection_refusals("EET", CHOSEN, **extra)):
        assert {(r["mod"], r["component"]) for r in found["refused"]} == {
            ("eeuitweaks", n) for n in IMPOSSIBLE}
        gui = next(r for r in found["refused"] if r["component"] == 1060)
        assert gui["chosen"] == [[UI, 1060]] and "needs eetgui #0" in gui["reason"]
        assert found["not_checked"] == [["absent/absent.tp2", 0]] and [
            (i["component"], i["reason"]) for i in found["not_known"]] == [
                (3000, "it asks for no game's file y.menu")]
        assert found["checked"] == 8             # not the one WeiDU decides


def test_with_no_mod_here_nothing_is_said_to_be_refused(tmp_path):
    extra = {**staged(tmp_path), "target": str(tmp_path / "nothing")}
    found = api.selection_refusals("EET", CHOSEN, **extra)
    assert found["refused"] == [] and len(found["not_checked"]) == len(CHOSEN)


def test_looking_writes_no_plan(tmp_path):
    extra = staged(tmp_path)
    api.selection_refusals("EET", CHOSEN, **extra)
    assert not (tmp_path / "install-plan").exists()


def test_the_conflicts_page_gets_them_beside_its_findings(tmp_path):
    result = api.selection_conflicts("EET", [*CHOSEN, ("eeuitweaks/eeuitweaks.tp2", 4000)],
                                     **staged(tmp_path))
    refused = result["refusals"]["refused"]
    assert {item["component"] for item in refused} == IMPOSSIBLE     # 4000 is a finding's
    assert next(i for i in refused if i["component"] == 2080)["chosen"] == [[UI, 2080]]
    missing, = (f for f in result["findings"] if f["kind"] == "depends")
    assert missing["left"]["components"] == [4000]


def test_one_its_author_does_not_offer_there_is_said_apart(tmp_path):
    """WeiDU does not look at SUBCOMPONENT's condition when mod_installer runs
    it: the component goes in, over what its author excludes it with."""
    extra, leui = staged(tmp_path), ("leui/leui.tp2", 0)
    for chosen in ([leui, (UI, 4030)], [(UI, 4030), leui]):          # whichever comes first
        found = api.selection_refusals("BG2EE", chosen, **extra)
        assert found["refused"] == [] and [(i["component"], i["chosen"]) for i in found["advised"]] == [
            (4030, [[UI, 4030]])]
        assert found["advised"][0]["reason"] == (
            "its author does not offer it with leui #0; WeiDU tries it all the same, and it may fail or spoil something (SUBCOMPONENT)")
    assert api.selection_refusals("BG2EE", [(UI, 4030)], **extra)["advised"] == []
    assert api.selection_conflicts("BG2EE", [leui, (UI, 4030)], **extra)["refusals"]["advised"]


def test_what_was_not_checked_is_refused_once_its_files_are_here(tmp_path):
    """The case: Hidden Gameplay Options 15 asks for PSTEE. Before its download
    it is not checked, and named; after it, refused."""
    extra, hgo = staged(tmp_path), "hiddengameplayoptions/hiddengameplayoptions.tp2"
    chosen = [("EET/EET.tp2", 0), (hgo, 15), ("EET_end/EET_end.tp2", 0)]
    found = api.selection_refusals("EET", chosen, **extra)
    assert found["refused"] == [] and found["not_checked"] == [[hgo, 15]]
    (tmp_path / "Mods" / "hiddengameplayoptions").mkdir()
    (tmp_path / "Mods" / hgo).write_text(
        "BEGIN ~x~ DESIGNATED 15\nREQUIRE_PREDICATE GAME_IS ~pstee~ @1\n")
    found = api.selection_refusals("EET", chosen, **extra)
    assert found["not_checked"] == [] and [r["component"] for r in found["refused"]] == [15]


def test_a_planned_order_says_it_without_being_asked(tmp_path):
    """--plan-order alone: the exit status is --simulate's to change."""
    import io

    from iemod_fetch import cli
    staged(tmp_path)
    log = tmp_path / "eet.log"
    log.write_text("~EET\\EET.TP2~ #0 #0 // core\n~EEUITWEAKS\\EEUITWEAKS.TP2~ #0 #2080 // x\n"
                   "~ABSENT\\ABSENT.TP2~ #0 #0 // y\n")
    argv = ["--check-only", "-m", os.path.join(os.path.dirname(KRION), "mod_downloads.json"), "-w", f"{log}:EET", "--target", str(tmp_path / "Mods"),
            "--order-catalogue", KRION, "--plan-order", str(tmp_path / "plan")]
    codes = []
    for more in ([], ["--simulate"]):
        out = io.StringIO()
        codes.append(cli.main([*argv, *more], stream=out))
        said = out.getvalue()
        assert "eeuitweaks #2080: needs game BGEE, but the game is EET" in said
        assert "NOT CHECKED - 1 mod(s) whose files are not here: absent" in said
    assert codes == [0, 1]


# ------------------------------------------- what stops the install with an error
def merging(folder, allowed):
    """EET's own check, in the shape EET.tp2 writes it."""
    extra = staged(folder)
    mods = folder / "Mods"
    (mods / "EET" / "tbl").mkdir()
    (mods / "EET" / "tbl" / "compatibility.tbl").write_text(allowed)
    (mods / "EET" / "EET.tp2").write_text(
        "BEGIN ~core~\n"
        'COUNT_REGEXP_INSTANCES "^~BG1UB[/\\\\]BG1UB\\.TP2~ #[0-9]+ #1 " n\n'
        "PATCH_IF (n > 0) BEGIN\n  PATCH_FAIL @900006\nEND\n")
    (mods / "bg1ub").mkdir()
    (mods / "bg1ub" / "bg1ub.tp2").write_text(
        "BEGIN ~zero~\nBEGIN ~one~\nBEGIN ~two~\nREQUIRE_COMPONENT ~bg1ub.tp2~ ~1~ @1\n")
    return extra


UB = "bg1ub/bg1ub.tp2"
MERGED = [(UB, 1), (UB, 2), ("EET/EET.tp2", 0), ("EET_end/EET_end.tp2", 0)]


@pytest.mark.parametrize("allowed, at_fault, why, then", [
    ("BG1UB // 1\n", [1], "option", [2]), ("DLCMERGER // 1\n", [1, 2], "compatibility.tbl", [])])
def test_what_eet_does_not_import_is_an_error_and_names_the_ones_at_fault(
        tmp_path, allowed, at_fault, why, then):
    """Review of 2108050: EET's check ends in PATCH_FAIL, which stops
    mod_installer. The core and what needs it were called refused, and the
    button took them out; the one at fault stayed."""
    found = api.selection_refusals("EET", MERGED, **merging(tmp_path, allowed))
    assert [(i["log"], i["chosen"]) for i in found["stops"]] == [
        ("WeiDU-BGEE.log", [[UB, n]]) for n in at_fault]
    assert why in found["stops"][0]["reason"] and found["refused"] == []
    # what goes with it, named before it is taken out
    assert [i["component"] for i in found["then_refused"]["stops"]] == then


def test_a_number_the_files_do_not_have_is_not_the_mod_missing(tmp_path):
    found = api.selection_refusals("BG2EE", [(UI, 1040), (UI, 9999)], **staged(tmp_path))
    assert [(i["component"], "no component #9999" in i["reason"]) for i in found["stops"]] == [
        (9999, True)]
    assert found["not_checked"] == [] and found["checked"] == 1


def test_one_the_mod_no_longer_offers_stops_the_install(tmp_path):
    """Review of 888b8bb: WeiDU 251 says it does not have it, and ends with 6.
    The word in a name is not the mark."""
    extra = staged(tmp_path)
    (tmp_path / "Mods" / "old").mkdir()
    (tmp_path / "Mods" / "old" / "old.tp2").write_text(
        "BEGIN ~zero~\nDEPRECATED @7\nSUBCOMPONENT ~S~ (GAME_IS ~pstee~)\n"
        "REQUIRE_PREDICATE GAME_IS ~pstee~ @1\n"
        "BEGIN ~one, DEPRECATED~\nCOPY ~a~ ~b~ // DEPRECATED\n")
    found = api.selection_refusals("EET", [("old/old.tp2", 0), ("old/old.tp2", 1)], **extra)
    assert [(i["component"], i["reason"]) for i in found["stops"]] == [
        (0, "the mod no longer offers this component")]
    assert found["refused"] == found["advised"] == [] and found["checked"] == 1


def test_a_check_that_fails_stops_nothing(tmp_path, monkeypatch):
    """The plan is written before it: an install must still be possible."""
    def broken(*_args, **_kwargs):
        raise RuntimeError("odd tp2")
    monkeypatch.setattr(api, "simulate_install", broken)
    extra = staged(tmp_path)
    plan = api.write_install_plan("EET", CHOSEN, **extra)
    assert plan["refusals"]["problem"] == "RuntimeError: odd tp2" and plan["logs"]
    assert api.selection_conflicts("EET", CHOSEN, **extra)["refusals"]["refused"] == []
    assert api.selection_refusals("EET", CHOSEN, **extra)["problem"]


def order_run(folder, lines, *more):
    import io

    from iemod_fetch import cli
    log, out = folder / "eet.log", io.StringIO()
    log.write_text("".join(f"{line}\n" for line in lines))
    code = cli.main(["--check-only", "-m",
                     os.path.join(os.path.dirname(KRION), "mod_downloads.json"), "-w", f"{log}:EET",
                     "--target", str(folder / "Mods"), "--order-catalogue", KRION,
                     "--plan-order", str(folder / "plan"), *more], stream=out)
    return code, out.getvalue()


def test_a_planned_order_is_written_though_the_check_fails(tmp_path, monkeypatch, capsys):
    def broken(*_args, **_kwargs):
        raise RuntimeError("odd tp2")
    monkeypatch.setattr(api, "simulate_install", broken)
    staged(tmp_path)
    code, _said = order_run(tmp_path, ["~EET\\EET.TP2~ #0 #0 // core"])
    assert code == 0 and (tmp_path / "plan" / "WeiDU.log").is_file()
    assert "could not be checked: RuntimeError: odd tp2" in capsys.readouterr().err


def test_a_planned_order_with_only_a_warning_says_it(tmp_path):
    staged(tmp_path)
    (tmp_path / "Mods" / "leui").mkdir()
    (tmp_path / "Mods" / "leui" / "leui.tp2").write_text("BEGIN ~UI~\n")
    lines = ["~EET\\EET.TP2~ #0 #0 // core", "~LEUI\\LEUI.TP2~ #0 #0 // UI",
             "~EEUITWEAKS\\EEUITWEAKS.TP2~ #0 #4030 // Books"]
    code, said = order_run(tmp_path, lines)
    assert code == 0 and "AGAINST THEIR AUTHOR'S WORD" in said and "WOULD REFUSE" not in said
    code, said = order_run(tmp_path, [*lines[:2], "~EEUITWEAKS\\EEUITWEAKS.TP2~ #0 #9999 // x"],
                           "--simulate")
    assert code == 1 and "THE INSTALL WILL STOP" in said


def test_what_only_stops_the_install_is_said_and_sets_the_status(tmp_path):
    """Nothing refused, nothing warned of: the BG:EE mod alone."""
    import io

    from iemod_fetch import cli
    merging(tmp_path, "DLCMERGER // 1\n")
    logs = []
    for name, game, line in (("a.log", "BGEE", "~BG1UB\\BG1UB.TP2~ #0 #0 // x"),
                             ("b.log", "EET", "~EET\\EET.TP2~ #0 #0 // core")):
        (tmp_path / name).write_text(line + "\n")
        logs += ["-w", f"{tmp_path / name}:{game}"]
    codes = []
    for more in ([], ["--simulate"]):
        out = io.StringIO()
        codes.append(cli.main(["--check-only", "-m", os.path.join(
            os.path.dirname(KRION), "mod_downloads.json"), *logs, "--target",
            str(tmp_path / "Mods"), "--order-catalogue", KRION, "--plan-order",
            str(tmp_path / "plan"), *more], stream=out))
        said = out.getvalue()
        assert "EET WILL STOP THE INSTALL" in said and "WOULD REFUSE" not in said
    assert codes == [0, 1]


@pytest.mark.parametrize("asked, reason", [
    ("NOT MOD_IS_INSTALLED ~leui.tp2~ ~0~ AND MOD_IS_INSTALLED ~gone.tp2~ ~0~",
     "with leui #0 and without gone #0"),
    ("MOD_IS_INSTALLED ~gone.tp2~ ~0~ OR NOT MOD_IS_INSTALLED ~leui.tp2~ ~0~",
     "with what you chose"),
    ("MOD_IS_INSTALLED ~gone.tp2~ ~0~ OR MOD_IS_INSTALLED ~gone.tp2~ ~1~",
     "without gone #0 or gone #1"),
    ("GAME_IS ~bgee~ OR NOT MOD_IS_INSTALLED ~leui.tp2~ ~0~", "with leui #0"),
    ("GAME_IS ~bgee~", "on BG2EE")])
def test_the_reason_its_author_gives_is_a_true_one(tmp_path, asked, reason):
    extra = staged(tmp_path)
    for name, body in (("leui", ""), ("twk", f"SUBCOMPONENT ~S~ ({asked})\n")):
        (tmp_path / "Mods" / name).mkdir()
        (tmp_path / "Mods" / name / f"{name}.tp2").write_text(f"BEGIN ~x~\n{body}")
    item, = api.selection_refusals("BG2EE", [("leui/leui.tp2", 0), ("twk/twk.tp2", 0)],
                                   **extra)["advised"]
    assert item["reason"].startswith(f"its author does not offer it {reason};")
