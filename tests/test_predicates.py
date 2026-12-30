"""
REQUIRE_PREDICATE in three values (ADR-0082), without WeiDU: what is known
decides, what is not is never a refusal. That the values are WeiDU's is
tests/test_real_predicates.py's.
"""
import pytest

from iemod_fetch.predicates import Node, State, evaluate, parse, reduce
from iemod_fetch.simulate import asks, simulate_install
from iemod_fetch.tp2 import parse_components, tp2_identity

HERE = State("EET", {("a", 0), ("b", 2)}, {("a", "main"): 0}, tp2_identity)


def value(text, state=HERE):
    node, end = parse(text + " @1")
    assert node is not None and end == len(text) + 1, text
    return evaluate(node, state)


@pytest.mark.parametrize("text,expected", [
    ("FILE_EXISTS ~x~", None), ("NOT FILE_EXISTS ~x~", None),
    ("FILE_EXISTS ~x~ OR GAME_IS ~eet~", 1), ("FILE_EXISTS ~x~ AND GAME_IS ~bgee~", 0),
    ("FILE_EXISTS ~x~ OR GAME_IS ~bgee~", None), ("FILE_EXISTS ~x~ AND GAME_IS ~eet~", None),
    ("MOD_IS_INSTALLED ~c.tp2~ 0 || IS_AN_INT c_0_installed", None),
    ("!VARIABLE_IS_SET batch OR !batch", None), ("~%LANGUAGE%~ STRING_EQUAL_CASE ~en~ = 0", None),
    ("1 ? 1 : FILE_EXISTS ~x~", 1), ("FILE_EXISTS ~x~ ? 1 : 1", 1),
    ("MOD_IS_INSTALLED ~a.tp2~ (ID_OF_LABEL ~a.tp2~ ~main~)", 1),
    ("MOD_IS_INSTALLED ~a.tp2~ (ID_OF_LABEL ~a.tp2~ ~other~)", None),
    ("MOD_IS_INSTALLED ~%mod%.tp2~ 0", None), ("MOD_IS_INSTALLED ~a.tp2~ ~%n%~", None),
    ("GAME_IS ~a_game_to_come~", 0), ("ENGINE_IS ~nosuch~", 0), ("GAME_IS ~sod~", 0), ("GAME_IS ~%games%~", None),
    ("NOT GAME_INCLUDES ~sod~", None),          # a line of campaign.2da
    ("INDEX (~a~ ~b~) = 1 OR 1", 1), ("$x(~a~) OR 0", None), ("EVAL ~%x%~", None),
])
def test_what_is_not_known_stays_so_unless_the_rest_decides(text, expected):
    assert value(text) == expected


@pytest.mark.parametrize("text", [
    "", "1 AND", "(1", "AND 1", "1 or 0", "MOD_IS_INSTALLED ~a.tp2~", "GAME_IS", "!1",
    "STATE_WHICH_SAYS @1 FROM ~x~", "INDEX (~a~"])
def test_what_is_not_an_expression_is_not_half_read(text):
    assert parse(text + " @1") == (None, 0)


def test_the_message_must_follow():
    assert parse("GAME_IS ~eet~") == (None, 0)
    text = "GAME_IS ~eet~ ~only on EET~"
    assert text[parse(text)[1]:] == "~only on EET~"


def test_a_very_deep_expression_is_not_read_and_does_not_fail():
    assert parse("(" * 100_000 + "1" + ")" * 100_000 + " @1") == (None, 0)


def test_a_not_is_brought_down_to_the_tests():
    node, _ = parse("NOT (GAME_IS ~bgee~ OR NOT MOD_IS_INSTALLED ~a.tp2~ 0) AND "
                    "NOT (MOD_IS_INSTALLED ~b.tp2~ 1 AND MOD_IS_INSTALLED ~c.tp2~ 2) @1")
    assert asks(reduce(node, State("", identity=tp2_identity))) == \
        "not GAME_IS bgee and a #0 and (no b #1 or no c #2)"
    assert reduce(node, State("BGEE", identity=tp2_identity)) == Node("number", (0,))


# ------------------------------------------------------------- in a plan
ALORA = """BEGIN ~x~
REQUIRE_PREDICATE (MOD_IS_INSTALLED ~Alora.tp2~ ~0~ OR MOD_IS_INSTALLED ~Alora.tp2~ ~1~) @1
"""


def refused(tp2, *before, game="EET"):
    constraints = {"x": {0: parse_components(tp2)[0]}}
    result = simulate_install({"WeiDU.log": [*before, ("x", 0)]}, constraints,
                              games={"WeiDU.log": game})
    return [item.reason for item in result.refused]


def test_one_of_two_is_enough_and_neither_is_said():
    assert refused(ALORA) == [("needs alora #0 or alora #1, none of which is installed by then "
                              "(REQUIRE_PREDICATE)")]
    assert refused(ALORA, ("alora", 1)) == [] and refused(ALORA, ("alora", 0)) == []
    assert refused(ALORA, ("alora", 2)) != []


def test_what_a_game_makes_needed_says_which_game():
    tp2 = "BEGIN ~x~\nREQUIRE_PREDICATE !GAME_IS ~eet~ OR MOD_IS_INSTALLED ~a.tp2~ 0 @1\n"
    assert refused(tp2, game="BG2EE") == []
    assert refused(tp2) == [("needs a #0, which is not installed by then and the game is EET "
                            "(REQUIRE_PREDICATE)")]


def test_a_file_or_a_variable_never_refuses():
    for asked in ("FILE_EXISTS_IN_GAME ~x.itm~", "!FILE_EXISTS ~x~ AND 1",
                  "MOD_IS_INSTALLED ~a.tp2~ 0 || IS_AN_INT a_0_installed"):
        assert refused(f"BEGIN ~x~\nREQUIRE_PREDICATE {asked} @1\n") == []


# ---------------------------------------------------- the review of #195
NEEDS = "BEGIN ~x~\nREQUIRE_PREDICATE {} @1\n"


def test_a_choice_by_game_says_what_is_missing_there():
    tp2 = NEEDS.format("(GAME_IS ~eet~ ? MOD_IS_INSTALLED ~a.tp2~ 0 : MOD_IS_INSTALLED ~b.tp2~ 0) "
                       "AND FILE_EXISTS ~f~")
    said = "needs {} #0, which is not installed by then and the game is {} (REQUIRE_PREDICATE)"
    assert refused(tp2) == [said.format("a", "EET")]
    assert refused(tp2, game="BGEE") == [said.format("b", "BGEE")]
    assert refused(tp2, ("a", 0)) == []
    node, _ = parse("NOT (FILE_EXISTS ~f~ ? MOD_IS_INSTALLED ~a.tp2~ 0 : 0) @1")
    assert asks(reduce(node, State("", identity=tp2_identity))) == \
        "(FILE_EXISTS ~f~ and no a #0) or NOT FILE_EXISTS ~f~"


def test_what_is_computed_and_not_so_is_said_without_guessing():
    for asked in ("(MOD_IS_INSTALLED ~a.tp2~ 0 + MOD_IS_INSTALLED ~b.tp2~ 0) = 1 AND FILE_EXISTS ~f~",
                  "(MOD_IS_INSTALLED ~a.tp2~ 0 + MOD_IS_INSTALLED ~b.tp2~ 0) = 1"):
        assert refused(NEEDS.format(asked)) == [
            "what it asks of a #0, b #0 is not so by then (REQUIRE_PREDICATE)"]
        assert refused(NEEDS.format(asked), ("a", 0)) == []


@pytest.mark.parametrize("asked", [
    "GAME_IS ~bgee~ AND NOT GAME_INCLUDES ~sod~", "NOT GAME_INCLUDES ~sod~",
    "GAME_INCLUDES ~sod~", "GAME_IS ~bgee a_game_to_come~ AND GAME_INCLUDES ~sod~"])
def test_a_game_test_not_known_is_never_a_refusal(asked):
    assert refused(NEEDS.format(asked), game="BGEE") == []


def test_a_game_test_not_known_does_not_hide_one_that_is():
    said, = refused(NEEDS.format("GAME_IS ~bgee~ AND NOT GAME_INCLUDES ~sod~"), game="BG2EE")
    assert "needs game BGEE" in said


def test_very_many_alternatives_are_read():
    many = " OR ".join(f"MOD_IS_INSTALLED ~m{i}.tp2~ 0" for i in range(3000))
    assert "needs m0 #0 or m1 #0" in refused(NEEDS.format(many))[0]
    assert refused(NEEDS.format(many), ("m2999", 0)) == []


@pytest.mark.parametrize("asked", [
    " + ".join(["1"] * 3000), " = ".join(["1"] * 3000), "NOT " * 500 + "1",
    " ".join(f"{i} ? 1 :" for i in range(3000)) + " 1", "9" * 5000,
    "MOD_IS_INSTALLED ~a.tp2~ " + "9" * 5000])
def test_one_too_long_to_work_out_is_not_read_and_does_not_fail(asked):
    component = parse_components(NEEDS.format(asked))[0]
    assert component.unread == 1 and component.conditions == []
    assert refused(NEEDS.format(asked)) == []


def test_a_number_too_long_elsewhere_does_not_fail_either():
    found, = parse_components(f"BEGIN ~x~ DESIGNATED {'9' * 5000}\n"
                              f"REQUIRE_COMPONENT ~a.tp2~ {'9' * 5000} @1\n")
    assert found.requires == []


def test_a_game_no_weidu_knows_is_not_this_one():
    """WeiDU 251 and 252: false for any name they do not know, SOD too."""
    for asked, on in (("GAME_IS ~bgee sod~", {"BGEE"}), ("GAME_IS ~sod~", set()),
                      ("NOT GAME_IS ~sod~", {"BGEE", "BG2EE", "EET"}),
                      ("GAME_IS ~nosuch~", set()), ("NOT GAME_IS ~nosuch eet~", {"BGEE", "BG2EE"})):
        assert {game for game in ("BGEE", "BG2EE", "EET")
                if not refused(NEEDS.format(asked), game=game)} == on, asked


def test_what_cannot_be_told_is_said_in_the_report():
    constraints = {"x": {0: parse_components(NEEDS.format("NOT GAME_INCLUDES ~sod~"))[0]}}
    result = simulate_install({"WeiDU.log": [("x", 0)]}, constraints,
                              games={"WeiDU.log": "BGEE"})
    assert result.refused == [] and result.not_known == [
        ("WeiDU.log", "x", 0, "no Siege of Dragonspear in campaign.2da")]
    said = result.render()
    assert "WEIDU DECIDES WHEN IT GETS THERE - 1 of those that would install" in said
    assert "[WeiDU.log] x #0: it asks for no Siege of Dragonspear in campaign.2da" in said


@pytest.mark.parametrize("asked,said", [
    ("DIRECTORY_EXISTS ~BGGO-Android~", "the folder BGGO-Android"),       # BGGO #1
    ("NOT FILE_EXISTS ~override/x.mrk~", "no file override/x.mrk"),
    ("FILE_EXISTS_IN_GAME ~a.itm~ OR FILE_EXISTS_IN_GAME ~b.itm~",
     "the game's file a.itm or the game's file b.itm"),
    ("MOD_IS_INSTALLED ~a.tp2~ 0 || IS_AN_INT a_in", "a #0 or `IS_AN_INT a_in`"),
    ("NOT VARIABLE_IS_SET ~x~", "not `VARIABLE_IS_SET ~x~`"),
    ("FILE_SIZE ~a~ 3 + 1 = 2", "what this program cannot work out")])
def test_what_weidu_will_decide_is_said_in_words(asked, said):
    constraints = {"x": {0: parse_components(NEEDS.format(asked))[0]}}
    result = simulate_install({"WeiDU.log": [("x", 0)]}, constraints)
    assert [item[3] for item in result.not_known] == [said]


def test_a_long_list_of_them_is_cut_and_counted():
    component = parse_components(NEEDS.format("FILE_EXISTS ~f~"))[0]
    result = simulate_install({"WeiDU.log": [("x", n) for n in range(45)]},
                              {"x": dict.fromkeys(range(45), component)})
    said = result.render()
    assert said.count("it asks for the file f") == 40 and "... and 5 more" in said
    assert "in the tp2s of 45 of them" in said and "unchecked" not in said


# the shape of the predicates of EEUITweaks 4.0.7's components the owner's EET
# plan had chosen and WeiDU 251 passed over; this tp2 is written for the test
TWEAKS = "\n".join(f"BEGIN ~{number}~ DESIGNATED {number}\nREQUIRE_PREDICATE {asked} @1" for number, asked in (
    (1040, "(GAME_IS ~bgee bg2ee eet~)"),
    (1060, "((GAME_IS ~bgee bg2ee~) OR ((GAME_IS ~eet~) AND (MOD_IS_INSTALLED ~EET_gui.tp2~ ~0~)))"),
    (2080, "((GAME_IS ~bgee~) AND (NOT (MOD_IS_INSTALLED ~LeUI.tp2~ ~0~)))"),
    (2090, "((GAME_IS ~pstee~) AND (NOT (MOD_IS_INSTALLED ~LeUI.tp2~ ~0~)))"),
    (2100, "((GAME_IS ~pstee~) AND (FILE_EXISTS_IN_GAME ~ui.menu~))"),
    (2140, "((GAME_IS ~bgee~) AND (NOT (FILE_EXISTS_IN_GAME ~x.menu~)))"))) + "\n"


def test_the_components_that_can_never_go_onto_eet_are_refused_with_the_reason():
    constraints = {"eeuitweaks": {c.number: c for c in parse_components(TWEAKS)}}
    result = simulate_install({"WeiDU.log": [("eeuitweaks", n) for n in constraints["eeuitweaks"]]},
                              constraints, games={"WeiDU.log": "EET"})
    assert {item.component: item.reason.split(" (REQ")[0] for item in result.refused} == {
        1060: "needs eetgui #0, which is not installed by then and the game is EET",
        2080: "needs game BGEE, but the game is EET",
        2090: "needs game PSTEE, but the game is EET",
        2100: "needs game PSTEE, but the game is EET",
        2140: "needs game BGEE, but the game is EET"}
