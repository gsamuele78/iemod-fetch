"""
Simulating the install the way WeiDU will run it (ADR-0025).

No game data is needed: each component's own tp2 constraints are checked in
plan order against what is installed by then, on the game it lands on. The
claims:

* the pre-EET log installs on BGEE; the EET log on BG2EE, which becomes EET once
  the EET core is in - so a BG2EE-only component after the core is refused;
* REQUIRE_COMPONENT / MOD_IS_INSTALLED must already be satisfied, FORBID /
  NOT MOD_IS_INSTALLED must not be, and a refusal cascades to what needs it;
* the result says, per refused component, exactly which constraint refused it.
"""
import pytest

from iemod_fetch.ordering import EET_LOG, PRE_EET_LOG
from iemod_fetch.simulate import simulate_install
from iemod_fetch.tp2 import Tp2Component


def comp(number, requires=(), forbids=(), games=(), not_games=()):
    return Tp2Component(number=number, requires=list(requires), forbids=list(forbids),
                        games=list(games), not_games=list(not_games))


# the constraint table: mod -> component -> its own tp2 flags
CONSTRAINTS = {
    "dlcmerger": {1: comp(1, games=["BGEE"])},
    "eefixpack": {0: comp(0)},
    "bg1ub": {0: comp(0, games=["BGEE", "EET"])},
    "eet": {0: comp(0, games=["BG2EE"])},
    "cdtweaks": {2100: comp(2100), 4000: comp(4000, games=["BG2EE"])},
    "stratagems": {4115: comp(4115, forbids=[("cdtweaks", 2100)]),
                   5000: comp(5000, requires=[("eet", 0)])},
    "ascension": {0: comp(0, requires=[("stratagems", 5000)])},
    "eetend": {0: comp(0, requires=[("eet", 0)], games=["EET"])},
}

PRE = [("dlcmerger", 1), ("eefixpack", 0), ("bg1ub", 0)]


def run(eet_order, pre=PRE, constraints=CONSTRAINTS):
    return simulate_install({PRE_EET_LOG: pre, EET_LOG: eet_order}, constraints)


def refused(result):
    return {(r.mod, r.component): r.reason for r in result.refused}


def test_a_clean_eet_install_installs_everything():
    result = run([("eet", 0), ("cdtweaks", 2100), ("stratagems", 5000),
                  ("ascension", 0), ("eetend", 0)])
    assert result.refused == []
    assert result.installed[EET_LOG][-1] == ("eetend", 0)


def test_the_bgee_phase_runs_on_bgee():
    result = run([("eet", 0)], pre=[("dlcmerger", 1), ("eet", 0)])
    assert "game is BGEE" in refused(result)[("eet", 0)]


def test_a_bg2ee_only_component_after_the_eet_core_is_refused():
    result = run([("eet", 0), ("cdtweaks", 4000)])
    assert "game is EET" in refused(result)[("cdtweaks", 4000)]


def test_a_missing_requirement_refuses_and_cascades():
    result = run([("stratagems", 5000), ("eet", 0), ("ascension", 0)])
    got = refused(result)
    assert "needs eet #0" in got[("stratagems", 5000)]          # not installed yet
    assert "needs stratagems #5000" in got[("ascension", 0)]    # cascaded


def test_a_forbidden_component_already_installed_refuses():
    result = run([("eet", 0), ("cdtweaks", 2100), ("stratagems", 4115)])
    assert "cdtweaks #2100 is installed" in refused(result)[("stratagems", 4115)]


def test_forbid_only_looks_backwards_as_weidu_does():
    result = run([("eet", 0), ("stratagems", 4115), ("cdtweaks", 2100)])
    assert ("stratagems", 4115) not in refused(result)


def test_a_mod_without_a_readable_tp2_is_assumed_to_install_and_counted():
    result = run([("eet", 0), ("unknownmod", 3)])
    assert result.refused == [] and result.unchecked == [(EET_LOG, "unknownmod", 3)]


def test_the_bgee_mods_count_as_installed_on_eet_when_eet_imports_them():
    """EET merges the BGEE game; a BG2-phase check for a BGEE mod then holds."""
    constraints = dict(CONSTRAINTS, needsub={0: comp(0, requires=[("bg1ub", 0)])})
    eet = [("eet", 0), ("needsub", 0)]
    imported = simulate_install({PRE_EET_LOG: PRE, EET_LOG: eet}, constraints,
                                eet_imports_bgee=True)
    assert imported.refused == []
    separate = simulate_install({PRE_EET_LOG: PRE, EET_LOG: eet}, constraints,
                                eet_imports_bgee=False)
    assert ("needsub", 0) in refused(separate)


def test_the_report_names_each_refusal_and_the_constraint():
    text = run([("eet", 0), ("cdtweaks", 2100), ("stratagems", 4115)]).render()
    assert "WOULD REFUSE" in text and "stratagems #4115" in text
    assert "FORBID" in text


# ------------------------------------------------------- EET's merge check
# EET.tp2 reads the BG:EE WeiDU.log at merge time and FAILs on any mod missing
# from its tbl/compatibility.tbl, and on two wrong options. A BG:EE mod can
# therefore make the EET core - and everything that needs EET - impossible.
from iemod_fetch.constraints import EetMergeRules  # noqa: E402
from iemod_fetch.tp2 import parse_components  # noqa: E402

MERGE = EetMergeRules(allowed={"dlcmerger", "eefixpack", "bg1ub", "soa"},
                      wrong_components={("soa", 1)})
EET_TAIL = [("eet", 0), ("stratagems", 5000), ("eetend", 0)]


def merging(*more, tail=EET_TAIL):
    result = simulate_install({PRE_EET_LOG: [*PRE, *more], EET_LOG: tail}, CONSTRAINTS,
                              eet_rules=MERGE)
    return result, [(r.log, r.mod, r.component) for r in result.stops]


def test_a_bgee_mod_eet_does_not_import_stops_the_install_and_is_the_one_named():
    """EET.tp2 fails there: mod_installer stops. It is not a refusal, and
    neither the core nor what comes after it is at fault."""
    result, stops = merging(("bg1aerie", 0))
    assert stops == [(PRE_EET_LOG, "bg1aerie", 0)] and result.refused == []
    assert "compatibility.tbl" in result.stops[0].reason
    text = result.render()
    assert "EET WILL STOP THE INSTALL" in text and "WOULD REFUSE" not in text


def test_a_wrong_option_on_bgee_stops_the_install():
    result, stops = merging(("soa", 1))
    assert stops == [(PRE_EET_LOG, "soa", 1)] and result.refused == []
    assert "option" in result.stops[0].reason


def test_the_merge_is_checked_on_what_went_in_and_only_when_eet_does():
    tail = [("cdtweaks", 2100)]
    assert merging(("bg1aerie", 0), tail=tail)[1] == []


def test_a_number_the_mod_does_not_have_stops_the_install():
    """WeiDU 251 ends with 6 on it, mod_installer with 1 (measured); a mod
    whose files are not here is only not checked."""
    result = run([("eet", 0), ("stratagems", 77), ("absent", 1)])
    assert [(r.mod, r.component) for r in result.no_such] == [("stratagems", 77)]
    assert result.unchecked == [(EET_LOG, "absent", 1)] and result.refused == []
    assert "THE INSTALL WILL STOP" in result.render()


def test_a_bgee_install_eet_accepts_merges():
    result = simulate_install({PRE_EET_LOG: PRE, EET_LOG: EET_TAIL}, CONSTRAINTS,
                              eet_rules=MERGE)
    assert result.refused == []


def test_eet_does_not_carry_bgee_mods_into_its_own_log_by_default():
    """EET.tp2 copies the BG:EE log to WeiDU-BGEE.log, not into WeiDU.log, and
    MOD_IS_INSTALLED reads WeiDU.log - so a BGEE-phase mod does not count."""
    constraints = dict(CONSTRAINTS, needsub={0: comp(0, requires=[("bg1ub", 0)])})
    result = simulate_install({PRE_EET_LOG: PRE, EET_LOG: [("eet", 0), ("needsub", 0)]},
                              constraints)
    assert ("needsub", 0) in refused(result)


def test_an_authors_word_is_judged_on_the_game_the_component_met():
    """BG2:EE until the EET core is in: what comes before it is offered there."""
    offered = parse_components("BEGIN ~x~\nSUBCOMPONENT ~S~ (GAME_IS ~bg2ee~)\n")[0]
    constraints = dict(CONSTRAINTS, early={0: offered}, late={0: offered})
    result = run([("early", 0), ("eet", 0), ("late", 0)], constraints=constraints)
    assert [r.mod for r in result.advised] == ["late"]


def test_what_must_not_be_there_is_not_said_to_be_missing():
    asked = parse_components("BEGIN ~x~\nREQUIRE_PREDICATE GAME_IS ~bgee~ OR "
                             "NOT MOD_IS_INSTALLED ~cdtweaks.tp2~ ~2100~ @1\n")[0]
    result = run([("cdtweaks", 2100), ("xmod", 0)], constraints=dict(CONSTRAINTS, xmod={0: asked}))
    assert refused(result)["xmod", 0].startswith("needs no cdtweaks #2100, which is not so by then")
    assert "WeiDU leaves these out, and the install goes on without them" in result.render()


def test_a_required_file_is_not_known_and_a_game_nobody_plans_for_is_named():
    tp2 = ("BEGIN ~file~ DESIGNATED 0\nREQUIRE_FILE ~nothing.itm~ ~no~\n"
           "BEGIN ~iwd~ DESIGNATED 1\nREQUIRE_PREDICATE GAME_IS ~iwd-in-bg2~ ~why~\n")
    constraints = {"m": {c.number: c for c in parse_components(tp2)}}
    result = simulate_install({EET_LOG: [("m", 0), ("m", 1)]}, constraints)
    assert [n for _log, _mod, n, _asked in result.not_known] == [0]
    assert "needs game IWD-in-BG2" in result.refused[0].reason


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


def test_a_subcomponent_is_refused_when_its_groups_first_fails_its_requirements():
    """SCS #3022 on BG2:EE: its own predicates hold there, but #3021, the
    first of its group, asks for BGT, Tutu, BG:EE or EET - and WeiDU 251
    skips #3022 "because it fails its requirements" (measured, and
    tpwork.ml). A FORBID or REQUIRE of the first holds for the group too."""
    from iemod_fetch.simulate import _check
    from iemod_fetch.tp2 import parse_components
    by = {c.number: c for c in parse_components(_SCS_3021)}
    refusal = _check(by[3022], "BG2EE", set(), {})
    assert refusal is not None and "option #3021" in refusal[0] and "every option in the group" \
        in refusal[0]
    assert _check(by[3022], "BGEE", set(), {}) is None
    assert _check(by[3021], "BG2EE", set(), {}) is not None          # its own, as before
    lead = Tp2Component(number=1, group="@9", requires=[("x", 0)])
    second = Tp2Component(number=2, group="@9", leader=lead)
    refusal = _check(second, "BGEE", set(), {})
    assert refusal is not None and refusal[1] == (("x", 0),)
    assert _check(second, "BGEE", {("x", 0)}, {}) is None
    gone = Tp2Component(number=3, group="@8", deprecated=True)
    assert _check(Tp2Component(number=4, group="@8", leader=gone), "BGEE", set(), {}) is not None


def test_a_groups_first_left_unknown_is_said_for_the_group():
    """What the first asks that this program cannot work out is said for the
    whole group, as for a component's own."""
    from iemod_fetch.predicates import parse
    asked, _end = parse("FILE_EXISTS_IN_GAME ~ui.menu~ @1")
    lead = Tp2Component(number=0, group="@1", conditions=[asked])
    second = Tp2Component(number=1, group="@1", leader=lead)
    result = run([("m", 0), ("m", 1)], pre=[], constraints={"m": {0: lead, 1: second}})
    assert [(n, why) for _role, _mod, n, why in result.not_known] == [
        (0, "the game's file ui.menu"),
        (1, "the game's file ui.menu (WeiDU asks it of every option in the group, for option #0)")]


def test_a_groups_first_aborting_in_its_body_does_not_refuse_the_group():
    """DlcMerger: #1, the first of its group, aborts in its body unless the
    game is BG:EE; #2, on BG2:EE, was refused for it - but WeiDU asks of the
    group only the first's requirements (its flags: REQUIRE_PREDICATE and
    the like), never what its body does. Measured: WeiDU installs #2."""
    from iemod_fetch.simulate import _check
    from iemod_fetch.tp2 import parse_components
    text = ("BEGIN @1 SUBCOMPONENT @0 DESIGNATED 1\n"
            "REQUIRE_PREDICATE (GAME_IS ~bgee bg2ee eet iwdee pstee~) @52\n"
            "ACTION_IF (NOT GAME_IS ~bgee~) BEGIN\n  ABORT @50\nEND\n"
            "BEGIN @2 SUBCOMPONENT @0 DESIGNATED 2\n"
            "REQUIRE_PREDICATE (GAME_IS ~bgee bg2ee eet iwdee pstee~) @52\n")
    first, second = parse_components(text)
    assert second.leader is first
    assert _check(first, "BG2EE", set(), {}) is not None             # its own body, as before
    assert _check(second, "BG2EE", set(), {}) is None
    assert _check(second, "EET", set(), {}) is None


def test_the_groups_first_is_the_lowest_number_both_ways():
    """Measured by the reviewer with WeiDU 251 on BG:EE: #10 asking for
    BG2:EE and #5 in its group - WeiDU installs #5; the other way round, #10
    is refused for #5."""
    from iemod_fetch.simulate import _check
    from iemod_fetch.tp2 import parse_components
    one = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 10 SUBCOMPONENT ~G~\nREQUIRE_PREDICATE GAME_IS ~bg2ee~ ~x~\n"
        "BEGIN ~b~ DESIGNATED 5 SUBCOMPONENT ~G~\n")}
    assert _check(one[5], "BGEE", set(), {}) is None
    other = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 5 SUBCOMPONENT ~G~\nREQUIRE_PREDICATE GAME_IS ~bg2ee~ ~x~\n"
        "BEGIN ~b~ DESIGNATED 10 SUBCOMPONENT ~G~\n")}
    assert _check(other[10], "BGEE", set(), {}) is not None


def test_the_player_is_told_in_plain_words_whose_requirement_it_is():
    from iemod_fetch.simulate import _check
    from iemod_fetch.tp2 import parse_components
    by = {c.number: c for c in parse_components(_SCS_3021)}
    reason = _check(by[3022], "BG2EE", set(), {})[0]
    assert reason.startswith("WeiDU also asks this of every option in the group: option #3021 "
                             "needs game "), reason
    assert "SUBCOMPONENT" not in reason


def test_the_groups_first_is_asked_by_its_flags_games_alone():
    """Mutations: the first's games by its flags, not by its body - neither
    ignored, nor the same list as its games, nor left empty."""
    from iemod_fetch.simulate import _check
    from iemod_fetch.tp2 import parse_components
    body = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 1 SUBCOMPONENT ~G~\n"
        "ACTION_IF GAME_IS ~bg2ee~ BEGIN ABORT ~no~ END\n"
        "BEGIN ~b~ DESIGNATED 2 SUBCOMPONENT ~G~\n")}
    assert body[1].not_games == ["BG2EE"] and body[1].flag_not_games == []
    assert _check(body[2], "BG2EE", set(), {}) is None
    flags = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 1 SUBCOMPONENT ~G~\nREQUIRE_PREDICATE !GAME_IS ~bg2ee~ ~x~\n"
        "BEGIN ~b~ DESIGNATED 2 SUBCOMPONENT ~G~\n")}
    assert flags[1].flag_not_games == ["BG2EE"]
    assert _check(flags[2], "BG2EE", set(), {}) is not None
    assert _check(flags[2], "BGEE", set(), {}) is None


def test_another_order_is_looked_for_with_what_the_groups_first_asks():
    """--resolve-conflicts: amod #0, the first of its group, asks for xmod #0;
    amod #1 is chosen, before xmod. Another order takes it: it must not be
    taken out as never possible."""
    from iemod_fetch.simulate import could_be_accepted
    from iemod_fetch.tp2 import parse_components
    amod = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 0 SUBCOMPONENT ~G~\nREQUIRE_COMPONENT ~xmod.tp2~ 0 ~x~\n"
        "BEGIN ~b~ DESIGNATED 1 SUBCOMPONENT ~G~\n")}
    constraints = {"amod": amod, "xmod": {0: Tp2Component(number=0)}}
    order = [("amod", 1), ("xmod", 0)]
    assert could_be_accepted(("amod", 1), EET_LOG, order, constraints, "BG2EE")


def test_a_forbid_of_the_groups_first_is_said_in_plain_words():
    from iemod_fetch.simulate import _check
    lead = Tp2Component(number=4005, group="G", forbids=[("eeuitweaks", 4020)])
    second = Tp2Component(number=4006, group="G", leader=lead)
    reason = _check(second, "BGEE", {("eeuitweaks", 4020)}, {})[0]
    assert reason == ("WeiDU also asks this of every option in the group: option #4005 cannot go "
                      "in after eeuitweaks #4020, which is installed"), reason


def test_another_order_is_looked_for_with_the_groups_firsts_conditions():
    """could_be_accepted: what the first asks in a REQUIRE_PREDICATE counts."""
    from iemod_fetch.simulate import could_be_accepted
    from iemod_fetch.tp2 import parse_components
    amod = {c.number: c for c in parse_components(
        "BEGIN ~a~ DESIGNATED 0 SUBCOMPONENT ~G~\n"
        "REQUIRE_PREDICATE MOD_IS_INSTALLED ~xmod.tp2~ 0 ~x~\n"
        "BEGIN ~b~ DESIGNATED 1 SUBCOMPONENT ~G~\n")}
    constraints = {"amod": amod, "xmod": {0: Tp2Component(number=0)}}
    order = [("amod", 1), ("xmod", 0)]
    assert could_be_accepted(("amod", 1), EET_LOG, order, constraints, "BG2EE")


@pytest.mark.parametrize("token, name", [("iwd1", "IWD"), ("ca", "CA"), ("tutu+totsc", "Tutu"),
                                         ("iwd-in-bg2", "IWD-in-BG2"),
                                         ("iwdinbg2", "IWD-in-BG2")])
def test_a_game_nobody_plans_for_is_named_in_the_refusal(token, name):
    tp2 = f"BEGIN ~a~ DESIGNATED 0\nREQUIRE_PREDICATE GAME_IS ~{token}~ ~why~\n"
    constraints = {"m": {c.number: c for c in parse_components(tp2)}}
    result = simulate_install({EET_LOG: [("m", 0)]}, constraints)
    assert f"needs game {name}," in result.refused[0].reason


@pytest.mark.parametrize("directive, said", [("REQUIRE_FILE", "the file x.itm"),
                                             ("FORBID_FILE", "no file x.itm")])
def test_a_file_on_disk_is_not_known_and_said_as_a_file(directive, said):
    """Not the game's resources: x.itm in override alone is not this file.
    FORBID_FILE read as REQUIRE_FILE, or not at all, fails here."""
    tp2 = f"BEGIN ~a~ DESIGNATED 0\n{directive} ~x.itm~ ~no~\n"
    constraints = {"m": {c.number: c for c in parse_components(tp2)}}
    result = simulate_install({EET_LOG: [("m", 0)]}, constraints)
    assert result.refused == []
    assert [why for _log, _mod, _n, why in result.not_known] == [said]
