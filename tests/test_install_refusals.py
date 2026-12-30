"""
What WeiDU will leave out of a wizard's install, said before it (ADR-0092): from
the staged mods' own tp2s, on the plan the install runs.
"""
import os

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
        assert found["checked"] == 9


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
