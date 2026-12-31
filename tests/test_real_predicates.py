"""
predicates.py against the REAL WeiDU (ADR-0082): the same expressions, the same
answer.

Each expression is the REQUIRE_PREDICATE of a component that does nothing:
WeiDU installs it when the value is not 0. The game is a synthetic folder (a
marker file says which, as in test_real_weidu.py) with a WeiDU.log that lists
what is installed. Some expressions are written by hand, for what is easily
got wrong; most are generated, from a fixed seed.

The claim: where predicates.evaluate knows, it says what WeiDU does; where
it says None, the expression asks for a file.

Opt-in: IEMOD_WEIDU=/path/to/weidu.
"""
import os
import random
import re
import subprocess

import pytest

from iemod_fetch.predicates import State, evaluate, parse, reduce
from test_real_weidu import MARKER, WEIDU, make_game, write_key

pytestmark = pytest.mark.skipif(not (WEIDU and os.path.isfile(WEIDU)),
                                reason="real WeiDU not given (IEMOD_WEIDU)")

INSTALLED = {("alpha", 0), ("alpha", 12), ("beta", 3)}
MARKERS = {**{game: [name] for game, name in MARKER.items()},
           "EET": ["oh1000.are", "oh6000.are", "eet.flag"],
           "IWDEE": ["howparty.2da"], "PSTEE": ["pstchar.2da"]}
BY_HAND = [
    "NOT 1 = 0", "NOT (1 = 0)", "!(0) OR 1", "NOT 0 OR 1", "NOT 1 OR 1", "NOT 1 AND 0 OR 1",
    "1 OR 1 AND 0", "(1 OR 1) AND 0", "0 AND 0 OR 1", "0 AND (0 OR 1)", "NOT NOT 5", "2 AND 4",
    "1 = 1 AND 2 > 1", "1 + 1 * 2 = 3", "3 - 1 - 1 = 1", "1 ? 0 : 1", "0 ? 1 : 0 ? 0 : 1",
    "1 && 0 || 1", "~1~", '"0"', "0x10 = 16", "1 != 1 OR 0", "1 == 1", "5 BAND 2", "NOT 5 BAND 4",
    "! GAME_IS ~bgee~", "!GAME_IS ~bgee~", "NOT GAME_IS ~bgee~ OR GAME_IS ~bgee~",
    "GAME_IS ~BG2EE eet~", "GAME_IS bg2ee", "GAME_IS ~nosuch bgee~", "ENGINE_IS ~eet~",
    "ENGINE_IS ~bg2ee~", "GAME_INCLUDES ~bg1~", "GAME_INCLUDES tob", "GAME_IS ~tob~",
    "GAME_INCLUDES ~iwd~", "GAME_INCLUDES ~pst~", "GAME_INCLUDES ~soa~ AND NOT GAME_IS ~eet~",
    "MOD_IS_INSTALLED ~alpha/alpha.tp2~ 0", "MOD_IS_INSTALLED ~alpha/setup-alpha.tp2~ ~0~",
    "MOD_IS_INSTALLED ~SETUP-ALPHA.TP2~ ~12~", "MOD_IS_INSTALLED alpha.tp2 12",
    "MOD_IS_INSTALLED ~alpha~ 0", "NOT MOD_IS_INSTALLED ~alpha~ 0",
    "MOD_IS_INSTALLED ~alpha.tp2~ (10 + 2)", "MOD_IS_INSTALLED ~alpha.tp2~ 0 AND 0",
    "NOT MOD_IS_INSTALLED ~beta.tp2~ 3 OR MOD_IS_INSTALLED ~beta.tp2~ 3",
    "!MOD_IS_INSTALLED ~beta.tp2~ 4", "MOD_IS_INSTALLED ~beta.tp2~ 3 = 1",
    "NOT MOD_IS_INSTALLED ~beta.tp2~ 4 = 1", "FILE_EXISTS ~nosuch.txt~ OR 1",
    "FILE_EXISTS ~nosuch.txt~ AND 0", "FILE_EXISTS_IN_GAME ~nosuch.itm~ OR GAME_IS ~eet~",
]


def generated(random_, depth=0):
    """An expression, with as few parentheses as chance leaves."""
    if depth > 3 or random_.random() < 0.25:
        return random_.choice([
            "0", "1", "2", "~1~", "GAME_IS ~bgee~", "GAME_IS ~bg2ee eet~", "ENGINE_IS ~bg2ee~",
            "GAME_INCLUDES ~bg1~", "GAME_INCLUDES ~tob~", "MOD_IS_INSTALLED ~alpha.tp2~ ~0~",
            "MOD_IS_INSTALLED ~alpha/setup-alpha.tp2~ 1", "MOD_IS_INSTALLED ~beta.tp2~ 3",
            "MOD_IS_INSTALLED ~gamma.tp2~ 0", "FILE_EXISTS ~chitin.key~",
            "FILE_EXISTS ~nosuch.txt~"])
    if random_.random() < 0.3:
        return f"{random_.choice(['NOT ', '! ', '!'])}{no_reference(generated(random_, depth + 1))}"
    if random_.random() < 0.15:
        test, yes, no = (generated(random_, depth + 1) for _ in range(3))
        return f"(({test}) ? ({yes}) : ({no}))"
    operator = random_.choice(["AND", "OR", "AND", "OR", "&&", "||", "=", "!=", ">", "<=", "+", "-"])
    text = f"{generated(random_, depth + 1)} {operator} {generated(random_, depth + 1)}"
    return f"({text})" if random_.random() < 0.4 else text


def no_reference(text):
    """`!1` is a string reference to WeiDU, not NOT 1."""
    return f"({text})" if text[:1].isdigit() else text


def weidu_says(tmp_path, game, expressions):
    root = tmp_path / game
    make_game(str(root), "BGEE")
    os.remove(root / "override" / MARKER["BGEE"])
    write_key(str(root), MARKERS[game])
    for name in MARKERS[game]:
        (root / "override" / name).write_bytes(b"")
    (root / "WeiDU.log").write_text("// Log of Currently Installed WeiDU Mods\n" + "".join(
        f"~{mod.upper()}/SETUP-{mod.upper()}.TP2~ #0 #{number} // {mod}\n"
        for mod, number in sorted(INSTALLED)))
    (root / "probe").mkdir()
    (root / "probe" / "probe.tp2").write_text(
        "BACKUP ~probe/backup~\nAUTHOR ~x~\n" + "".join(
            f"BEGIN ~c{i}~ DESIGNATED {i}\nREQUIRE_PREDICATE {text} ~no~\n"
            for i, text in enumerate(expressions)))
    said = subprocess.run(
        [WEIDU, "probe/probe.tp2", "--game", ".", "--no-exit-pause", "--noautoupdate",
         "--use-lang", "en_us", "--language", "0", "--skip-at-view", "--force-install-list",
         *map(str, range(len(expressions)))], cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
        timeout=100, check=False).stdout.decode("utf-8", "replace")
    assert "SUCCESSFULLY INSTALLED" in said, said[-2000:]
    log = (root / "WeiDU.log").read_text()
    return {int(n) for n in re.findall(r"^~PROBE/PROBE\.TP2~ #0 #(\d+)", log, re.MULTILINE)}


@pytest.mark.parametrize("game", sorted(MARKERS))
def test_every_expression_has_the_value_weidu_gives_it(tmp_path, game):
    random_ = random.Random(f"ADR-0082 {game}")
    expressions = BY_HAND + [generated(random_) for _ in range(250)]
    installed = weidu_says(tmp_path, game, expressions)
    state, wrong, known = State(game, INSTALLED, {}, identity), [], 0
    for i, text in enumerate(expressions):
        node, _end = parse(f"{text} ~no~")
        assert node is not None, text
        for asked in (node, reduce(node, State(game, set(), {}, identity))):
            value = evaluate(asked, state) if asked is node else holds(asked)
            if value is not None and bool(value) != (i in installed):
                wrong.append((text, value, i in installed, asked is node))
        known += evaluate(node, state) is not None
    assert wrong == []
    assert known > len(expressions) * 0.7         # the rest ask for a file


def identity(name):
    from iemod_fetch.tp2 import tp2_identity
    return tp2_identity(name)


def holds(node):
    """A reduced condition's value, with INSTALLED."""
    if node.op == "number":
        return node.args[0]
    if node.op in ("has", "lacks"):
        return int((node.args in INSTALLED) == (node.op == "has"))
    if node.op not in ("all", "any"):
        return None
    values = [holds(one) for one in node.args]
    end = 0 if node.op == "all" else 1
    return end if end in values else None if None in values else 1 - end
