"""
What a tp2's REQUIRE_PREDICATE asks for, in three values (ADR-0082).

    REQUIRE_PREDICATE (MOD_IS_INSTALLED ~Alora.tp2~ ~0~ OR
                       MOD_IS_INSTALLED ~Alora.tp2~ ~1~) @20

    condition, end = parse(text, at)            # None when it is not understood
    evaluate(condition, State("EET", installed))     # 1, 0, or None: not known
    reduce(condition, "EET")                    # what is left to ask for there

WeiDU evaluates the expression before it installs the component, and skips
the component when it is 0. Which game it is and what is installed are known
to a plan. A file, a variable, a resource are not: their value is None, and
stays None unless the rest decides alone (`None AND 0` is 0, `None OR 1` is 1).
None is never a refusal.

The grammar and the values are WeiDU's, checked against WeiDU 251 itself on
generated expressions (tests/test_real_predicates.py). What is easily got
wrong:

- NOT and `!` bind tighter than any operator between two values: `NOT a = b`
  is `(NOT a) = b`, and `NOT a OR b` is `(NOT a) OR b`;
- AND binds tighter than OR; both sides are truth values, any number but 0;
- keywords are case-sensitive: `or` is a word, not an operator;
- MOD_IS_INSTALLED compares the file's name with its extension: a name
  without `.tp2` is never installed.

Pure: no file is opened here.
"""
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from .weidu_lex import _skip, _string

Step = tuple[str, int]

_WORD = re.compile(r"[0-9A-Za-z_][0-9A-Za-z#_\-.']*")
_REFERENCE = re.compile(r"[@#!]-?[0-9]+")
_SYMBOL = re.compile(r"\*\*|&&|\|\||\^\^|<<|>>|>=|<=|==|!=|[()?$:+\-*/=<>!&|`]")

_SPELT = {"&&": "AND", "||": "OR", "!": "NOT", "==": "=", "&": "BAND", "|": "BOR",
          "^^": "BXOR", "<<": "BLSL", ">>": "BLSR", "`": "BNOT", "REM": "/%"}
# how tightly each binds (WeiDU's own order); all group from the left
_BINDS = {"**": 120, "*": 110, "/": 110, "/%": 110, "+": 100, "-": 100, "BLSL": 90,
          "BLSR": 90, "BASR": 90, ">": 80, ">=": 80, "<": 80, "<=": 80, "=": 70, "!=": 70,
          "BAND": 60, "BXOR": 50, "BOR": 40, "AND": 30, "OR": 20}
_PREFIX = {"NOT": 130, "BNOT": 130, "ABS": 130, "BYTE_AT": 140, "SBYTE_AT": 140,
           "SHORT_AT": 140, "SSHORT_AT": 140, "LONG_AT": 140, "SLONG_AT": 140}
_COMPARE_STRINGS = {"STRING_COMPARE", "STR_CMP", "STRING_COMPARE_CASE", "STRING_EQUAL",
                    "STRING_EQUAL_CASE", "STR_EQ", "STRING_MATCHES_REGEXP",
                    "STRING_COMPARE_REGEXP", "STRING_CONTAINS_REGEXP"}
# tests of what a plan does not know, and how many strings each takes
_FILES = {"FILE_EXISTS": 1, "DIRECTORY_EXISTS": 1, "FILE_EXISTS_IN_GAME": 1,
          "BIFF_IS_COMPRESSED": 1, "FILE_IS_IN_COMPRESSED_BIF": 1,
          "FILE_IS_IN_COMPRESSED_BIFF": 1, "FILE_MD5": 2, "FILE_SIZE": 2, "SIZE_OF_FILE": 1,
          "FILE_CONTAINS": 2, "RESOURCE_CONTAINS": 2, "STRING_LENGTH": 1,
          "VALID_SCRIPT_ACTIONS": 1, "VALID_SCRIPT_TRIGGERS": 1, "DEFINED_AS_FUNCTION": 1,
          "DEFINED_AS_INLINED": 1, "BUFFER_LENGTH": 0, "IS_SILENT": 0, "NEXT_STRREF": 0}
_VARIABLES = {"VARIABLE_IS_SET": 1, "IS_AN_INT": 1, "VARIABLE_IS_IN_ARRAY": 1}
_IN_PARENS = {"FILE_CONTAINS_EVALUATED", "TRA_ENTRY_EXISTS", "RESOLVE_STR_REF",
              "IDS_OF_SYMBOL", "INDEX", "RINDEX", "INDEX_BUFFER", "RINDEX_BUFFER", "RANDOM"}
_GAMES = {"GAME_IS", "ENGINE_IS", "GAME_INCLUDES"}
# deeper than any predicate written by hand; a row of ANDs or ORs is one level
_MAX_DEPTH = 100
_RESERVED = (set(_BINDS) | set(_PREFIX) | _COMPARE_STRINGS | set(_FILES) | set(_VARIABLES)
             | _IN_PARENS | _GAMES | {"MOD_IS_INSTALLED", "ID_OF_LABEL", "INSTALL_ORDER",
                                      "STATE_WHICH_SAYS", "EVAL", "EVALUATE_BUFFER", "BEGIN",
                                      "END", "AFTER", "BEFORE", "REM"})

# The games a plan is made for, and what each says it is. GAME_IS knows one
# name for each; ENGINE_IS does not know EET, which it takes for BG2:EE.
PLANNED = ("BGEE", "BG2EE", "EET", "IWDEE", "PSTEE")
_INCLUDES = {"BG1": {"BGEE", "EET"}, "TOTSC": {"BGEE", "EET"}, "BG2": {"BG2EE", "EET"},
             "SOA": {"BG2EE", "EET"}, "TOB": {"BG2EE", "EET"}, "PST": {"PSTEE"},
             "IWD": {"IWDEE"}, "IWD1": {"IWDEE"}, "HOW": {"IWDEE"}, "TOTLM": {"IWDEE"},
             "IWD2": set(), "CA": set()}


@dataclass(frozen=True)
class Node:
    """One operator or test: `op`, and what it is of."""
    op: str
    args: tuple = ()


@dataclass
class State:
    """What a plan knows where a component installs."""
    game: str
    installed: set[Step] = field(default_factory=set)
    labels: Mapping[tuple[str, str], int] = field(default_factory=dict)
    # the name rules know a mod by, from its tp2's
    identity: Callable[[str], str] = str.lower


class _Unread(Exception):
    """Not an expression this reads."""


class _Reader:
    def __init__(self, text: str, at: int):
        self.text, self.at = text, at
        self.kind, self.value, self.end = "", "", at
        self.advance(at)

    def advance(self, at: int) -> None:
        """The token at or after `at`: kind is word, string, ref, symbol or ''."""
        i = self.at = _skip(self.text, at)
        value, end = _string(self.text, i)
        if value is not None:
            self.kind, self.value, self.end = "string", value, end
            return
        for kind, pattern in (("ref", _REFERENCE), ("word", _WORD), ("symbol", _SYMBOL)):
            match = pattern.match(self.text, i)
            if match:
                self.kind, self.value, self.end = kind, match.group(0), match.end()
                if kind != "ref":
                    self.value = _SPELT.get(self.value, self.value)
                return
        self.kind, self.value, self.end = "", "", i

    def next(self) -> None:
        self.advance(self.end)

    def is_operator(self, *names: str) -> bool:
        return self.kind in ("word", "symbol") and self.value in names

    def expect(self, name: str) -> None:
        if not self.is_operator(name):
            raise _Unread(f"{name} expected at {self.at}")
        self.next()

    def string(self) -> str | None:
        """A string, or a word where one may stand; None for one set elsewhere
        (EVAL, an array's element)."""
        if self.is_operator("EVAL", "EVALUATE_BUFFER"):
            self.next()
            self.string()
            return None
        if self.is_operator("$"):
            self.next()
            self.string()
            self.expect("(")
            while not self.is_operator(")"):
                self.string()
            self.next()
            return None
        if self.kind == "string" or (self.kind == "word" and self.value not in _RESERVED):
            value = self.value
            self.next()
            return value
        raise _Unread(f"a string expected at {self.at}")

    # ------------------------------------------------------------ the grammar
    def expression(self, least: int = 0) -> Node:
        left = self.operand()
        row: list[Node] = []
        while True:
            binds = _BINDS.get(self.value) if self.kind in ("word", "symbol") else None
            choice = self.is_operator("?") and least <= 10
            if row and (choice or binds is None or binds < least):
                left = Node(left.op, (*left.args, *row))
                row = []
            if choice:
                self.next()
                yes = self.expression(10)
                self.expect(":")
                left = Node("if", (left, yes, self.expression(10)))
                continue
            if binds is None or binds < least:
                return left
            operator = self.value
            self.next()
            right = self.expression(binds + 1)
            if operator in ("AND", "OR") and left.op == operator:
                row.append(right)               # one node for a row, however long
                continue
            if row:
                left = Node(left.op, (*left.args, *row))
                row = []
            left = Node(operator, (left, right))

    def operand(self) -> Node:
        if self.is_operator("("):
            self.next()
            inner = self.expression()
            self.expect(")")
            return inner
        if self.kind in ("word", "symbol") and self.value in _PREFIX:
            operator = self.value
            self.next()
            return Node(operator, (self.expression(_PREFIX[operator]),))
        start = self.at
        if self.kind == "word" and self.value in _RESERVED - {"EVAL", "EVALUATE_BUFFER"}:
            return self.test(start)
        value = self.string()
        if self.kind == "word" and self.value in _COMPARE_STRINGS:
            self.next()
            self.string()
            return Node("unknown", ("variable", self.said(start)))
        number = _integer(value)
        return (Node("number", (number,)) if number is not None else
                Node("unknown", ("variable", self.said(start))))

    def test(self, start: int) -> Node:
        name = self.value
        self.next()
        if name in _GAMES:
            if self.is_operator("CACHE", "CLEAR"):
                self.next()
            if self.kind != "string" and (self.kind != "word" or self.value in _RESERVED):
                raise _Unread(f"a game expected at {self.at}")
            value = self.value
            self.next()
            return Node("game", (name, value))
        if name == "MOD_IS_INSTALLED":
            tp2 = self.string()
            number = self.number()
            return (Node("mod", (tp2, number)) if tp2 is not None and "%" not in tp2 else
                    Node("unknown", ("variable", self.said(start))))
        if name == "ID_OF_LABEL":
            tp2, label = self.string(), self.string()
            return (Node("label", (tp2, label)) if tp2 is not None and label is not None else
                    Node("unknown", ("variable", self.said(start))))
        if name == "INSTALL_ORDER":
            self.string()
            self.number()
            if not self.is_operator("AFTER", "BEFORE"):
                raise _Unread(f"AFTER or BEFORE expected at {self.at}")
            self.next()
            self.string()
            self.number()
            return Node("unknown", ("order", self.said(start)))
        if name in _IN_PARENS:
            self.expect("(")
            depth = 1
            while depth:
                if not self.kind:
                    raise _Unread("a parenthesis is not closed")
                depth += self.is_operator("(") - self.is_operator(")")
                self.next()
            return Node("unknown", ("file", self.said(start)))
        for table, kind in ((_FILES, "file"), (_VARIABLES, "variable")):
            if name in table:
                for _ in range(table[name]):
                    self.string()
                return Node("unknown", (kind, self.said(start)))
        raise _Unread(f"{name} at {start}")

    def number(self) -> Node:
        """MOD_IS_INSTALLED's component: a word, a string or a parenthesis."""
        if self.is_operator("("):
            return self.operand()
        start = self.at
        value = _integer(self.string())
        return (Node("number", (value,)) if value is not None else
                Node("unknown", ("variable", self.said(start))))

    def said(self, start: int) -> str:
        return " ".join(self.text[start:self.at].split())


def _integer(text: str | None) -> int | None:
    """A number as WeiDU converts one (OCaml's): 12, -3, 0x1F."""
    if text is None or not re.fullmatch(r"-?(0[xX][0-9a-fA-F]+|[0-9]+)", text):
        return None
    if len(text) > 100:
        raise _Unread("a number too long")
    value = int(text, 16) if "x" in text.lower() else int(text)
    return value if -2**31 <= value < 2**31 else None


def parse(text: str, at: int = 0) -> tuple[Node | None, int]:
    """The expression at `at` in `text`, and where it ends: the message that
    follows it - a string or `@12` - must start there. (None, at) when it is
    not one this reads: not half-understood."""
    reader = _Reader(text, at)
    try:
        node = reader.expression()
    except (_Unread, RecursionError):
        return None, at
    if reader.kind not in ("string", "ref") or _too_deep(node):
        return None, at
    return node, reader.at


def parse_group(text: str, at: int) -> Node | None:
    """The expression in the parenthesis that opens at `at`, whatever follows
    it; None when none opens there, or it is not one this reads."""
    reader = _Reader(text, at)
    if not reader.is_operator("("):
        return None
    try:
        node = reader.operand()
    except (_Unread, RecursionError):
        return None
    return None if _too_deep(node) else node


def _too_deep(node: Node) -> bool:
    """Whether what works it out, a call for each level, could fail on it."""
    level, depth = [node], 0
    while level:
        depth += 1
        if depth > _MAX_DEPTH:
            return True
        level = [arg for one in level for arg in one.args if isinstance(arg, Node)]
    return False


# ------------------------------------------------------------------- the value
def evaluate(node: Node, state: State) -> int | None:
    """The expression's value there: a number, or None when it is not known.
    `node` is parse's, or reduce's."""
    op, args = node.op, node.args
    if op == "number":
        return int(args[0])
    if op == "unknown":
        return None
    if op == "game":
        return _game(args[0], args[1], state.game)
    if op == "not game":
        value = _game(args[0], args[1], state.game)
        return None if value is None else int(not value)
    if op in ("has", "lacks"):
        return int((args in state.installed) == (op == "has"))
    if op == "mod":
        return _installed(args[0], evaluate(args[1], state), state)
    if op == "label":
        return state.labels.get((state.identity(args[0]), args[1].lower()))
    values = [evaluate(arg, state) for arg in args]
    if op == "NOT":
        return None if values[0] is None else int(not values[0])
    if op in ("AND", "all"):
        return 0 if 0 in values else None if None in values else 1
    if op in ("OR", "any"):
        return 1 if any(values) else None if None in values else 0
    if op == "if":
        if values[0] is None:
            return values[1] if values[1] == values[2] else None
        return values[1] if values[0] else values[2]
    if None in values:
        return None
    return _computed(op, [int(value) for value in values if value is not None])


def _computed(op: str, values: list[int]) -> int | None:
    if op in ("=", "!=", ">", ">=", "<", "<="):
        one, two = values
        return int({"=": one == two, "!=": one != two, ">": one > two, ">=": one >= two,
                    "<": one < two, "<=": one <= two}[op])
    if op in ("+", "-", "*"):
        one, two = values
        result = one + two if op == "+" else one - two if op == "-" else one * two
        return result if -2**31 <= result < 2**31 else None
    if op == "ABS":
        return abs(values[0])
    return None                     # no predicate seen computes with the others


def _game(keyword: str, text: str, game: str) -> int | None:
    names = {name.upper() for name in text.split()}
    if game not in PLANNED or "%" in text:
        return None
    if keyword == "GAME_INCLUDES":
        name = text.upper()
        # SOD is a line of campaign.2da, a file: not in the table, so not known
        return int(game in _INCLUDES[name]) if name in _INCLUDES else None
    here = "BG2EE" if keyword == "ENGINE_IS" and game == "EET" else game
    if here in names:
        return 1
    return 0                        # a name WeiDU does not know too, SOD among them


def _installed(tp2: str, number: int | None, state: State) -> int | None:
    if not tp2.lower().endswith(".tp2"):
        return 0
    if number is None:
        return None
    return int((state.identity(tp2), number) in state.installed)


# ------------------------------------------------------- what it asks for
def reduce(node: Node, state: State | None = None) -> Node:
    """
    The same condition as ANDs and ORs of tests, each NOT brought down to its
    test: Node("all"|"any", nodes), Node("has"|"lacks", (tp2's identity,
    component)), Node("game"|"not game", ...), Node("unknown", ...), or
    Node("number", (0 or 1,)). With a `state`, the game's tests are decided for
    its game; what is installed is not looked at.
    """
    return _reduce(node, True, state or State(""))


def _reduce(node: Node, wanted: bool, state: State) -> Node:
    op, args = node.op, node.args
    if op == "NOT":
        return _reduce(args[0], not wanted, state)
    if op in ("AND", "OR", "all", "any"):
        return _joined("all" if (op in ("AND", "all")) == wanted else "any",
                       [_reduce(arg, wanted, state) for arg in args])
    if op == "if" and not any(part.op == "if" for part in _parts(args[0])):
        # by game or by mod: (test and yes) or (not test and no). Not when the
        # test has another in it: each would double what is written
        return _joined("any", [
            _joined("all", [_reduce(args[0], held, state), _reduce(branch, wanted, state)])
            for held, branch in ((True, args[1]), (False, args[2]))])
    if op in ("has", "lacks"):
        return Node("has" if (op == "has") == wanted else "lacks", args)
    if op == "not game":
        return _reduce(Node("game", args), not wanted, state)
    if op == "mod":
        number = evaluate(args[1], state)
        if number is not None and args[0].lower().endswith(".tp2"):
            return Node("has" if wanted else "lacks", (state.identity(args[0]), number))
    value = evaluate(node, State(state.game, set(), state.labels, state.identity)) \
        if op != "mod" or not args[0].lower().endswith(".tp2") else None
    if value is not None and not _asks_what_is_installed(node):
        return Node("number", (int(bool(value) == wanted),))
    if op == "game":
        return Node("game" if wanted else "not game", args)
    if op == "unknown":
        return node if wanted else Node("unknown", (args[0], f"NOT {args[1]}"))
    return Node("unknown", ("computed", ""))


def leaves(node: Node) -> list[Node]:
    """The tests a reduced condition is made of."""
    if node.op in ("all", "any"):
        return [leaf for part in node.args for leaf in leaves(part)]
    return [node]


def _parts(node: Node) -> list[Node]:
    """The node and everything in it."""
    return [node, *(part for arg in node.args if isinstance(arg, Node) for part in _parts(arg))]


def named(node: Node, state: State) -> list[Step]:
    """The components an expression asks about, in any way."""
    out = []
    for part in _parts(node):
        if part.op in ("has", "lacks"):
            out.append(part.args)
        elif part.op == "mod":
            number = evaluate(part.args[1], state)
            if number is not None:
                out.append((state.identity(part.args[0]), number))
    return list(dict.fromkeys(out))


def _asks_what_is_installed(node: Node) -> bool:
    return any(part.op == "mod" and part.args[0].lower().endswith(".tp2")
               for part in _parts(node))


def _joined(how: str, parts: list[Node]) -> Node:
    """Flattened, without what does not matter: a 1 in an `all`, a 0 in an `any`."""
    ends = Node("number", (0 if how == "all" else 1,))
    out: dict[Node, None] = {}
    for part in parts:
        for one in part.args if part.op == how else (part,):
            if one == ends:
                return ends
            if one.op != "number":
                out[one] = None
    if not out:
        return Node("number", (1 if how == "all" else 0,))
    return next(iter(out)) if len(out) == 1 else Node(how, tuple(out))
