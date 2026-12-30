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
    ("GAME_IS ~a_game_to_come~", None), ("GAME_IS ~%games%~", None),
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
