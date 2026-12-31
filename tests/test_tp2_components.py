"""
A mod's own install-time constraints, read from its .tp2 (ADR-0025).

WeiDU enforces these when it installs a component - they are not opinions:

    BEGIN @100 DESIGNATED 1100
      REQUIRE_COMPONENT ~setup-dlcmerger.tp2~ ~1~ @200     must already be there
      FORBID_COMPONENT  ~setup-bgt.tp2~ ~0~ @201          must NOT already be there
      REQUIRE_PREDICATE GAME_IS ~bgee~ @202               only on this game
      REQUIRE_PREDICATE MOD_IS_INSTALLED ~x.tp2~ ~3~ @203
      REQUIRE_PREDICATE NOT MOD_IS_INSTALLED ~y.tp2~ ~4~ @204

The claims: component numbers follow WeiDU (DESIGNATED, else previous + 1);
`ACTION_IF ... BEGIN` is not a component; NOT and GAME_IS are read in their
simple, common forms and anything more complex is counted as unread rather
than half-understood.
"""
import pytest

from iemod_fetch.simulate import asks
from iemod_fetch.tp2 import parse_components

TP2 = r"""
BACKUP ~mymod/backup~
AUTHOR ~me~
VERSION ~v3~
LANGUAGE ~English~ ~english~ ~mymod/tra/english/setup.tra~

BEGIN @0                                         // component 0
REQUIRE_COMPONENT ~setup-dlcmerger.tp2~ ~1~ @10
COPY_EXISTING ~sw1h01.itm~ ~override~
ACTION_IF GAME_IS ~eet~ BEGIN                    // not a component
  PRINT ~x~
END

BEGIN ~Second~ DESIGNATED 1100                   /* component 1100 */
FORBID_COMPONENT ~SETUP-BGT.TP2~ ~0~ ~no BGT~
REQUIRE_PREDICATE GAME_IS ~bgee eet~ @11

BEGIN @2                                         // component 1101: 1100 + 1
SUBCOMPONENT @3
REQUIRE_PREDICATE MOD_IS_INSTALLED ~cdtweaks/setup-cdtweaks.tp2~ ~2100~ @12

BEGIN @4                                         // component 1102
SUBCOMPONENT @3
REQUIRE_PREDICATE NOT MOD_IS_INSTALLED ~stratagems/setup-stratagems.tp2~ ~4115~ @13

BEGIN @5 DESIGNATED 50
REQUIRE_PREDICATE (GAME_IS ~bgee~ OR MOD_IS_INSTALLED ~a.tp2~ ~1~) @14
"""


def by_number():
    return {c.number: c for c in parse_components(TP2)}


def test_component_numbers_follow_weidu():
    """Checked against WeiDU 251: `--list-components` on this very tp2 prints
    #0, #1100, #1101, #1102, #50 - an undesignated component is the previous
    number + 1, not its position."""
    assert list(by_number()) == [0, 1100, 1101, 1102, 50]


def test_an_action_if_block_is_not_a_component():
    assert len(parse_components(TP2)) == 5


def test_require_component_is_read_with_the_tp2_identity():
    assert by_number()[0].requires == [("dlcmerger", 1)]


def test_forbid_component_is_read_case_insensitively():
    assert by_number()[1100].forbids == [("bgt", 0)]


def test_a_component_game_requirement_is_read():
    assert by_number()[1100].games == ["BGEE", "EET"]
    assert by_number()[0].games == []                # an ACTION_IF is not a requirement


def test_mod_is_installed_predicates_become_requires_and_forbids():
    assert by_number()[1101].requires == [("cdtweaks", 2100)]
    assert by_number()[1102].forbids == [("stratagems", 4115)]


def test_subcomponent_groups_are_kept():
    assert by_number()[1101].group == by_number()[1102].group != ""


def test_a_compound_predicate_is_kept_as_what_it_asks_for():
    """Neither half alone is asked for: it is a condition of its own (ADR-0082)."""
    complex_one = by_number()[50]
    assert complex_one.requires == [] and complex_one.games == [] and complex_one.unread == 0
    assert [asks(c) for c in complex_one.conditions] == ["GAME_IS bgee or a #1"]


def flags(predicate):
    return parse_components(f"BEGIN ~x~\nREQUIRE_PREDICATE {predicate} @1\n")[0]


def test_parts_that_must_each_hold_are_the_flags_they_would_be_alone():
    found = flags("(GAME_IS ~bg2ee eet~ AND MOD_IS_INSTALLED ~a.tp2~ 3) && "
                  "!(MOD_IS_INSTALLED ~b.tp2~ 1 OR MOD_IS_INSTALLED ~setup-c.tp2~ ~2~)")
    assert found.games == ["BG2EE", "EET"] and found.requires == [("a", 3)]
    assert found.forbids == [("b", 1), ("c", 2)] and found.conditions == []


def test_a_condition_on_a_file_is_kept_and_one_not_understood_is_counted():
    found = flags("FILE_EXISTS ~x.txt~ AND MOD_IS_INSTALLED ~a.tp2~ 0")
    assert found.requires == [("a", 0)] and [asks(c) for c in found.conditions] == [
        "FILE_EXISTS ~x.txt~"]
    assert flags("MOD_IS_INSTALLED ~a.tp2~ 0 AND").unread == 1
    assert flags("STATE_WHICH_SAYS @1 FROM ~imoen~").unread == 1


# --------------------------------------- forms seen in the real tp2s (2026-10)
# Written for this test, in the forms those of SCS, Tweaks Anthology, Ascension,
# EE Fixpack, DlcMerger and EET use. The mods named are real, the lines are not theirs.
REAL = r"""
BEGIN ~mock a~ DESIGNATED 4100 GROUP ~mock g~                 // quotes, a bare number
FORBID_COMPONENT "setup-cdtweaks.tp2" 2370 ~mock: one of the two~

BEGIN ~mock b~ DESIGNATED 2370                                // `!`
REQUIRE_PREDICATE !MOD_IS_INSTALLED ~stratagems.tp2~ 4100 ~mock: there already~

BEGIN ~mock c~ DESIGNATED 2371                                // `!( )`
REQUIRE_PREDICATE !(MOD_IS_INSTALLED ~iwdification/setup-iwdification.tp2~ 30) ~mock: there~

BEGIN ~mock d~ DESIGNATED 0                                   // `!` and a game
REQUIRE_PREDICATE !GAME_IS ~eet~ ~mock: before EET~

BEGIN ~mock e~ DESIGNATED 1                                   // a bare word
REQUIRE_PREDICATE GAME_INCLUDES tob ~mock: another game~

BEGIN ~mock f~ DESIGNATED 2                                   // the engine
REQUIRE_PREDICATE ENGINE_IS ~bg2ee~ ~mock: another engine~
FORBID_COMPONENT ~setup-mockmap.tp2~ ~0~ ~mock: one of the two~

BEGIN ~mock g~ DESIGNATED 3                                   // the body narrows it
REQUIRE_PREDICATE (GAME_IS ~bgee bg2ee eet iwdee~) ~mock: another game~
ACTION_IF (NOT GAME_IS ~bgee~) BEGIN ABORT ~mock: only there~
END
"""


def real():
    return {c.number: c for c in parse_components(REAL)}


def test_bang_and_bang_paren_negations_are_forbids():
    assert real()[2370].forbids == [("stratagems", 4100)]
    assert real()[2371].forbids == [("iwdification", 30)]


def test_an_unquoted_component_number_is_read():
    assert real()[4100].forbids == [("cdtweaks", 2370)]


def test_a_negated_game_is_a_game_this_component_refuses():
    assert real()[0].not_games == ["EET"]


def test_game_includes_and_engine_is_name_the_games_they_hold_on():
    assert {"BG2EE", "EET"} <= set(real()[1].games)          # GAME_INCLUDES tob
    assert "BGEE" not in real()[1].games
    assert set(real()[2].games) == {"BG2EE", "EET"}          # ENGINE_IS bg2ee


def test_an_abort_in_the_body_narrows_the_header_requirement():
    """As DlcMerger: several games in its header, then ABORT unless BGEE."""
    assert real()[3].games == ["BGEE"]


def test_a_begin_inside_an_inlined_file_is_not_a_component():
    """EET_end.tp2 inlines a .d file whose text is `BEGIN ~%file%~`. WeiDU reads
    `<<<<<<<< name ... >>>>>>>>` as file content, so the first real component -
    the one requiring the EET core - is #0. Found by running the real WeiDU."""
    text = ("<<<<<<<< .../blank.d\nBEGIN ~%file%~\n>>>>>>>>\n"
            "LANGUAGE ~English~ ~english~ ~EET/lang/en_US/setup.tra~\n"
            "BEGIN ~mock: new~ // the usual one\nSUBCOMPONENT ~mock: how~\n"
            "REQUIRE_COMPONENT ~EET/EET.tp2~ ~0~ ~mock: EET first~\n"
            "BEGIN ~mock: old~\nSUBCOMPONENT ~mock: how~\n")
    first, second = parse_components(text)
    assert (first.number, first.requires) == (0, [("eet", 0)])
    assert second.number == 1


# Found by measuring against WeiDU 251's --list-components on 103 real mods.
def test_an_undesignated_component_follows_the_previous_number_not_its_position():
    """WeiDU numbers a component without DESIGNATED as the previous one + 1:
    EEUITweaks' five `BEGIN ~dummy~` after DESIGNATED 5041 are 5042-5046."""
    tp2 = ("BEGIN ~a~ DESIGNATED 10\n"
           "BEGIN ~b~\n"
           "BEGIN ~c~ DESIGNATED 40\n"
           "BEGIN ~d~\n")
    assert [c.number for c in parse_components(tp2)] == [10, 11, 40, 41]


def test_forced_subcomponent_is_a_subcomponent_group():
    tp2 = ("BEGIN ~Thief~\nFORCED_SUBCOMPONENT ~Choose a class~\n"
           "BEGIN ~Mage~\nFORCED_SUBCOMPONENT ~Choose a class~\n")
    assert [c.group for c in parse_components(tp2)] == ["Choose a class"] * 2


def test_begin_alone_on_its_line_with_the_name_on_the_next():
    """LCA's tp2: `BEGIN` then `@800` on the following line."""
    assert [c.number for c in parse_components("BEGIN\n  @800\nCOPY ~a~ ~b~\n")] == [0]


# ------------------------------------------------ a SUBCOMPONENT group's first
_SCS_3021 = """BEGIN @20073 DESIGNATED 3021 GROUP @4 SUBCOMPONENT @36 // no-shatter
REQUIRE_PREDICATE (GAME_IS ~tutu tutu_totsc bgee bg2ee eet iwdee~ || MOD_IS_INSTALLED ~setup-bg2fixpack.tp2~ ~0~ ) @24124
REQUIRE_PREDICATE !GAME_IS ~iwdee~ @50009
REQUIRE_PREDICATE GAME_IS ~bgt tutu tutu_totsc bgee eet~ @16001
BEGIN @20072 DESIGNATED 3022 GROUP @4 SUBCOMPONENT @36 // shatter
REQUIRE_PREDICATE (GAME_IS ~tutu tutu_totsc bgee bg2ee eet iwdee~ || MOD_IS_INSTALLED ~setup-bg2fixpack.tp2~ ~0~ ) @24124
REQUIRE_PREDICATE !GAME_IS ~iwdee~ @50009
BEGIN @3325 DESIGNATED 3040 GROUP @4 SUBCOMPONENT @16005
BEGIN @16006 DESIGNATED 3041 GROUP @4 SUBCOMPONENT @16005
REQUIRE_COMPONENT ~setup-stratagems.tp2~ 3021 @1
BEGIN @1 DESIGNATED 3050
"""


def test_each_member_of_a_subcomponent_group_knows_its_first():
    """WeiDU 251 (tpwork.ml, the subcomp_fails loop): a component of a
    SUBCOMPONENT group is skipped "because it fails its requirements" when
    the group's first member, in the tp2's order, fails its own."""
    by = {c.number: c for c in parse_components(_SCS_3021)}
    assert by[3021].leader is None and by[3040].leader is None and by[3050].leader is None
    assert by[3022].leader is by[3021]
    assert by[3041].leader is by[3040]


def test_a_groups_first_is_its_lowest_number_not_the_first_in_the_file():
    """WeiDU 251 (tpwork.ml 790-801) looks for the group's first from module
    0 up: the lowest DESIGNATED number, wherever it is in the file."""
    text = ("BEGIN ~a~ DESIGNATED 10 SUBCOMPONENT ~G~\nREQUIRE_PREDICATE GAME_IS ~bg2ee~ ~x~\n"
            "BEGIN ~b~ DESIGNATED 5 SUBCOMPONENT ~G~\n")
    by = {c.number: c for c in parse_components(text)}
    assert by[5].leader is None and by[10].leader is by[5]


@pytest.mark.parametrize("one, other, same", [
    ("~G~", '"G"', True), ("@1", "@01", True), ("~~~~~G~~~~~", "~~~~~H~~~~~", False),
    ("~G~", "~H~", False), ("~~~~~G~~~~~", "~G~", True)])
def test_a_group_is_named_as_weidu_reads_its_string(one, other, same):
    """~G~ and "G" are one group, @1 and @01 one; ~~~~~G~~~~~ and
    ~~~~~H~~~~~ were read as one, which made a false refusal."""
    text = (f"BEGIN ~a~ DESIGNATED 1 SUBCOMPONENT {one}\nREQUIRE_PREDICATE GAME_IS ~bg2ee~ ~x~\n"
            f"BEGIN ~b~ DESIGNATED 2 SUBCOMPONENT {other}\n")
    by = {c.number: c for c in parse_components(text)}
    assert (by[2].leader is by[1]) == same


def test_own_needs_counts_what_the_groups_first_requires_and_asks():
    """own_needs, for a member: the first's REQUIRE_COMPONENT and its
    "installed before, or a flag it sets" both."""
    from iemod_fetch.tp2 import own_needs
    text = ("BEGIN ~a~ DESIGNATED 1 SUBCOMPONENT ~G~\n"
            "REQUIRE_COMPONENT ~setup-m.tp2~ 0 ~x~\n"
            "REQUIRE_PREDICATE MOD_IS_INSTALLED ~setup-m.tp2~ 7 || IS_AN_INT m_component_7_installed ~x~\n"
            "BEGIN ~b~ DESIGNATED 2 SUBCOMPONENT ~G~\n")
    assert sorted(own_needs(text, "setup-m.tp2")[2]) == [0, 7]


def test_the_order_rules_of_a_groups_first_hold_for_every_option():
    """constraints.tp2_rules: amod #1 was put before xmod, and then refused
    for what amod #0, the first of its group, asks - by our own order."""
    from iemod_fetch.constraints import ModConstraints, tp2_rules
    from iemod_fetch.rules import DEPENDS, ORDER
    amod = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 0 SUBCOMPONENT ~G~\nREQUIRE_COMPONENT ~xmod.tp2~ 0 ~x~\n"
        "REQUIRE_PREDICATE MOD_IS_INSTALLED ~ymod.tp2~ 0 ~y~\n"
        "FORBID_COMPONENT ~zmod.tp2~ 0 ~z~\n"
        "BEGIN ~b~ DESIGNATED 1 SUBCOMPONENT ~G~\n")}
    rules = tp2_rules(ModConstraints(by_mod={"amod": amod}))

    def about(kind, number):
        """The kind's rules about amod #number, amod #number written as "me"."""
        def spec(one):
            mine = one.mod == "amod" and one.components == frozenset({number})
            return "me" if mine else (one.mod, tuple(sorted(one.components or ())))
        return {(r.direction, spec(r.left), tuple(spec(x) for x in r.right)) for r in rules
                if r.kind == kind and "me" in (spec(r.left), *map(spec, r.right))}
    for kind in (ORDER, DEPENDS):
        assert about(kind, 1) and about(kind, 1) == about(kind, 0), kind
    assert not [r for r in rules if r.kind not in (ORDER, DEPENDS)
                and r.left.mod == "amod" and r.left.components == frozenset({1})]  # no warning twice


def test_what_a_groups_first_says_of_its_own_group_is_no_rule_for_the_others():
    """cdtweaks #3490 FORBIDs #3491, its own group's: for #3491 that made
    "#3491 before #3491", and "#3493 before #3491" - one of a group is
    installed alone anyway."""
    from iemod_fetch.constraints import ModConstraints, tp2_rules
    cd = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 3490 SUBCOMPONENT ~G~\n"
        "FORBID_COMPONENT ~setup-cdtweaks.tp2~ 3491 ~x~\n"
        "FORBID_COMPONENT ~zmod.tp2~ 0 ~z~\n"
        "BEGIN ~b~ DESIGNATED 3491 SUBCOMPONENT ~G~\n"
        "BEGIN ~c~ DESIGNATED 3493 SUBCOMPONENT ~G~\n")}
    rules = tp2_rules(ModConstraints(by_mod={"cdtweaks": cd}))
    pairs = {(r.left.mod, tuple(r.left.components), tuple((x.mod, tuple(x.components))
                                                          for x in r.right)) for r in rules}
    assert ("cdtweaks", (3491,), (("cdtweaks", (3491,)),)) not in pairs
    assert ("cdtweaks", (3493,), (("cdtweaks", (3491,)),)) not in pairs
    assert ("cdtweaks", (3493,), (("zmod", (0,)),)) in pairs              # the rest holds


def test_a_number_given_twice_is_its_first_component_for_the_group():
    """WeiDU looks a number up once and takes the first component of the file
    with it: #123 of group G, the second with that number, is never the first
    of G - #132 is. Measured by the reviewer on BG:EE: WeiDU installs #132."""
    text = ("BEGIN ~a~ DESIGNATED 123 SUBCOMPONENT ~H~\n"
            "BEGIN ~b~ DESIGNATED 132 SUBCOMPONENT ~G~\n"
            "BEGIN ~c~ DESIGNATED 123 SUBCOMPONENT ~G~\nREQUIRE_PREDICATE GAME_IS ~bg2ee~ ~x~\n")
    a, b, c = parse_components(text)
    assert b.leader is None and c.leader is b and a.leader is None


def test_a_groups_first_naming_its_own_group_in_a_require_or_condition_is_no_rule():
    """The group's own members, skipped in the first's REQUIRE and its
    conditions as in its FORBID."""
    from iemod_fetch.constraints import ModConstraints, tp2_rules
    m = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 1 SUBCOMPONENT ~G~\n"
        "REQUIRE_COMPONENT ~m.tp2~ 2 ~x~\n"
        "REQUIRE_PREDICATE MOD_IS_INSTALLED ~m.tp2~ 3 ~y~\n"
        "BEGIN ~b~ DESIGNATED 2 SUBCOMPONENT ~G~\n"
        "BEGIN ~c~ DESIGNATED 3 SUBCOMPONENT ~G~\n")}
    rules = tp2_rules(ModConstraints(by_mod={"m": m}))
    mine = [r for r in rules if "group (option #1)" in r.message]
    assert mine == []


def test_two_options_whose_groups_forbid_each_other_are_one_incompatibility():
    """EEUITweaks #4006 (its group's first, #4005, FORBIDs #4020) and #4020
    (which FORBIDs #4006): an order each way, a cycle no order breaks. The
    first's FORBID counts in the pair: one INCOMPATIBLE."""
    from iemod_fetch.constraints import ModConstraints, tp2_rules
    from iemod_fetch.rules import INCOMPATIBLE, ORDER
    ee = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 4005 SUBCOMPONENT ~G~\n"
        "FORBID_COMPONENT ~eeuitweaks.tp2~ 4020 ~x~\n"
        "BEGIN ~b~ DESIGNATED 4006 SUBCOMPONENT ~G~\n"
        "BEGIN ~c~ DESIGNATED 4020\nFORBID_COMPONENT ~eeuitweaks.tp2~ 4006 ~y~\n")}
    rules = tp2_rules(ModConstraints(by_mod={"eeuitweaks": ee}))

    def between(kind):
        return [r for r in rules if r.kind == kind and {r.left.components, *(x.components for x in
                r.right)} == {frozenset({4006}), frozenset({4020})}]
    assert len(between(INCOMPATIBLE)) == 1 and between(INCOMPATIBLE)[0].severity == "error"
    assert between(ORDER) == []
