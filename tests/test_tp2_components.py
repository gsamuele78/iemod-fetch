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
    assert [c.group for c in parse_components(tp2)] == ["~Choose a class~"] * 2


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
