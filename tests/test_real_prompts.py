"""
Real prompts as test cases for item 48 (GUI-AUDIT M8 item 64). Which
components ask, and how, was noted by Chriz Easy BG's recipes
(Chrizhermann/chriz-bg-collection at 27f0cdb, MIT: manifest/mods/randomiser.toml,
recipes/curated-full-current/mods/bardicwonders.toml, manifest/curation-map.toml),
and checked here against the mods' own files: FredrikLindgren/randomiser at
9bf0a2e, Chrizhermann/Bardic-Wonders-Chriz-Balance-Patch at c0c2e41,
TheArtisanBG/Warlock at a821992. The fixtures below are our own reduction of
the shapes found there; no file of those mods or of Chriz Easy BG is copied.
"""
from iemod_fetch import api
from iemod_fetch.prompts import match_question, mod_installer_asks, recognisable
from iemod_fetch.readln import scan

KIT = """BACKUP ~kitmod/backup~
AUTHOR ~me~
BEGIN ~A kit with an optional NPC~ DESIGNATED 1008
ACTION_IF FILE_EXISTS_IN_GAME ~somebody.cre~ BEGIN
  PRINT ~OPTIONAL: give Somebody the kit?~
  PRINT ~Choose one:
[1] Yes
[2] No~
  OUTER_SPRINT ~kit~ ~placeholder~
  OUTER_WHILE (!(IS_AN_INT ~kit~) OR (~kit~ > 2) OR (~kit~ < 1)) BEGIN
    PRINT ~Please select 1 or 2 and press Enter.~
    ACTION_READLN ~kit~
  END
END
"""


def kit_prompt():
    [prompt] = scan("kitmod/kitmod.tp2", {"kitmod/kitmod.tp2": KIT}).of(1008)
    return prompt


def test_a_generic_re_ask_keeps_what_the_mod_printed_before_the_loop():
    """Bardic Wonders 1008 and Warlock 0: the line at the READLN only says
    `Please select 1 or 2`; what 1 and 2 mean is printed before the loop."""
    prompt = kit_prompt()
    assert prompt.text == "Please select 1 or 2 and press Enter."
    assert prompt.key == prompt.text            # the key does not change
    assert "give Somebody the kit?" in prompt.context
    assert "[1] Yes" in prompt.context and "[2] No" in prompt.context
    assert prompt.conditional and prompt.repeats


def test_the_context_is_not_another_blocks_message():
    tp2 = KIT.replace("ACTION_IF FILE_EXISTS", "ACTION_IF GAME_IS ~iwdee~ BEGIN\n"
                      "  PRINT ~Installing extra files...~\nEND\nACTION_IF FILE_EXISTS")
    [prompt] = scan("kitmod/kitmod.tp2", {"kitmod/kitmod.tp2": tp2}).of(1008)
    assert "Installing extra" not in prompt.context


def test_a_question_that_says_itself_has_no_context():
    """Item Randomiser 510: asked, then asked again while the answer is no
    percentage, by the same string."""
    tp2 = """BACKUP ~r/backup~
AUTHOR ~me~
LANGUAGE ~English~ ~english~ ~r/setup.tra~
BEGIN ~Randomly not randomise items~ DESIGNATED 510
  PRINT @100022
  ACTION_READLN chance
  OUTER_WHILE !IS_AN_INT chance OR chance > 100 OR chance < 0 BEGIN
    PRINT @100022
    ACTION_READLN chance
  END
"""
    files = {"r/r.tp2": tp2, "r/setup.tra":
             "@100022=~Please enter the chance, as a whole number (e.g. 10 for 10%)~\n"}
    first, again = scan("r/r.tp2", files).of(510)
    assert first.key == again.key == "@100022"
    assert first.context == again.context == ""
    assert again.repeats and not first.repeats
    assert recognisable(first.text) and mod_installer_asks(first.raw)


MODE = """BACKUP ~r/backup~
AUTHOR ~me~
LANGUAGE ~English~ ~english~ ~r/setup.tra~
BEGIN ~Randomise items~ DESIGNATED 1100
ACTION_IF prompt = 1 BEGIN
  OUTER_SPRINT first @100010
  OUTER_SPRINT second @100011
  OUTER_SPRINT both "%first%"^" %second%"
  PRINT "%both%"
  ACTION_READLN answer
  OUTER_WHILE NOT ("%answer%" STRING_EQUAL_CASE y OR "%answer%" STRING_EQUAL_CASE n) BEGIN
    PRINT @100011
    ACTION_READLN answer
  END
END
"""
MODE_TRA = ("@100010=~One or more installed mods use items this one moves.~\n"
            "@100011=~Do you wish to leave these items where they are? "
            "Please answer [y]es or [n]o.~\n")


def test_a_first_ask_built_from_variables_is_known_by_its_re_ask():
    """Item Randomiser 1100: the first ask is a PRINT of a concatenation,
    which the reading does not follow (left unknown); WeiDU's output ends
    with the re-ask's string all the same, so the window is recognised."""
    first, again = scan("r/r.tp2", {"r/r.tp2": MODE, "r/setup.tra": MODE_TRA}).of(1100)
    assert not first.keyed and first.conditional
    assert again.key == "@100011"
    window = ("One or more installed mods use items this one moves.\n "
              "Do you wish to leave these items where they are? Please answer [y]es or [n]o.\n")
    component = ("r.tp2", 1100)
    assert match_question(window, [(component, q.key, q.text if q.keyed else "")
                                   for q in (first, again)]) == (component, "@100011")


def test_the_same_generic_line_of_two_components_is_told_apart_by_batch():
    """Warlock 0 and Bardic Wonders 1008 ask the same line: match_question is
    given only the running batch's questions, and answers none when two of
    them read alike."""
    text = kit_prompt().text
    window = "Choose one:\n[1] Yes\n[2] No\n" + text + "\n"
    one, two = ("a.tp2", 0), ("b.tp2", 1008)
    assert match_question(window, [(one, text, text)]) == (one, text)
    assert match_question(window, [(one, text, text), (two, text, text)]) is None


TWICE = KIT + """
OUTER_SPRINT ~old~ ~placeholder~
PRINT ~Remove the old kit?~
OUTER_WHILE !(IS_AN_INT ~old~) BEGIN
  PRINT ~Please select 1 or 2 and press Enter.~
  ACTION_READLN ~old~
END
"""


def test_two_questions_that_read_alike_are_not_answered_by_one_answer(tmp_path):
    """Same component, same re-ask line, different questions before the loops:
    one stored answer must not serve both."""
    (tmp_path / "plan").mkdir()
    (tmp_path / "Mods" / "kitmod").mkdir(parents=True)
    (tmp_path / "Mods" / "kitmod" / "kitmod.tp2").write_text(TWICE)
    (tmp_path / "plan" / "WeiDU.log").write_text(
        "~KITMOD\\KITMOD.TP2~ #0 #1008 // A kit\n")
    coverage = api.install_questions(str(tmp_path / "plan"), str(tmp_path / "Mods"))
    [component] = coverage["components"]
    assert len({q["context"] for q in component["questions"]}) == 2
    assert not any(q["beforehand"] or q["by_question"] for q in component["questions"])
    # an answer kept from before is not written or counted either
    kept = {"kitmod.tp2#1008": {component["questions"][0]["key"]: "2"}}
    after = api.write_install_answers(str(tmp_path / "plan"), str(tmp_path / "Mods"), kept,
                                      coverage)
    assert after["components"][0]["status"] != "answered"
    assert "@wlb-inputs" not in (tmp_path / "plan" / "WeiDU.log").read_text()


def test_a_second_question_in_one_loop_does_not_repeat_the_loops_lead_in():
    tp2 = KIT.replace("    ACTION_READLN ~kit~\n",
                      "    ACTION_READLN ~kit~\n    PRINT ~And the colour?~\n"
                      "    ACTION_READLN ~colour~\n")
    first, second = scan("kitmod/kitmod.tp2", {"kitmod/kitmod.tp2": tp2}).of(1008)
    assert "[2] No" in first.context and second.context == ""


def test_a_line_asked_with_and_without_a_lead_in_is_two_questions(tmp_path):
    tp2 = KIT + "PRINT ~Please select 1 or 2 and press Enter.~\nACTION_READLN ~other~\n"
    (tmp_path / "plan").mkdir()
    (tmp_path / "Mods" / "kitmod").mkdir(parents=True)
    (tmp_path / "Mods" / "kitmod" / "kitmod.tp2").write_text(tp2)
    (tmp_path / "plan" / "WeiDU.log").write_text("~KITMOD\\KITMOD.TP2~ #0 #1008 // A kit\n")
    [component] = api.install_questions(str(tmp_path / "plan"),
                                        str(tmp_path / "Mods"))["components"]
    assert len(component["questions"]) == 2
    assert all(q["ambiguous"] for q in component["questions"])
