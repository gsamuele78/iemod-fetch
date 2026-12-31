"""
What the documents say of the repository today is what the repository has
(ADR-0099). The README said "Runtime dependencies: 0" with two of them, and
"mypy: 75 source files" with 99.

Judged: the numbers below, each ADR cited, each path of ours between backquotes,
each `make` target. A record of the past - CHANGELOG, a dated ADR, the roadmap -
gives the numbers of its day and is not judged for them. What cannot be counted
from the files is in NOT_JUDGED with the reason: this test does not call it right.
"""
import configparser
import glob
import os
import re
import tomllib

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# these speak of today; of the others only the paths and the ADRs are looked at
TODAY = ["README.md", "CONTRIBUTING.md", "AGENTS.md", "docs/INDEX.md", "docs/ARCHITECTURE.md",
         "docs/TESTING.md"]
OURS = ("iemod_fetch", "iemod_fetch_gui", "docs", "tests", "tools", "packaging", "schemas",
        "requirements", "legacy", ".github")
WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
         "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
# rows of the documents' tables of numbers that the files alone cannot settle
NOT_JUDGED = {
    "Tests": "how many there are depends on what is installed: pytest says it",
    "Branch coverage": "only a run under coverage measures it (its floor is judged)",
    "ruff": "its own CI job",
    "bandit": "its own CI job",
}
# named with a path of theirs: not files of this repository
ELSEWHERE = {
    "docs/handover.md": "Chriz Easy BG's",
    "docs/curation/components/EEEX.md": "Chriz Easy BG's",
    "docs/curation/components/*.md": "Chriz Easy BG's",
    "docs/modules/ui.md": "Candlekeep's",
}


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def documents():
    return [name for name in sorted(os.listdir(ROOT)) if name.endswith(".md")] + [
        f"docs/{name}" for name in sorted(os.listdir(os.path.join(ROOT, "docs")))
        if name.endswith(".md")] + [".github/pull_request_template.md"]


# ---------------------------------------------------------------- what there is
def project():
    return tomllib.loads(read("pyproject.toml"))


def source_files():
    return sum(name.endswith(".py") for folder in project()["tool"]["mypy"]["files"]
               for _here, _dirs, names in os.walk(os.path.join(ROOT, folder)) for name in names)


def contracts():
    parser = configparser.ConfigParser()
    parser.read_string(read(".importlinter"))
    return sum(name.startswith("importlinter:contract:") for name in parser.sections())


def pinned():
    return re.findall(r"^([A-Za-z0-9_.-]+)==", read("requirements/runtime.txt"), re.MULTILINE)


def records():
    return re.findall(r"^## ADR-(\d{4})\b", read("docs/ADR.md"), re.MULTILINE)


COUNTED = {
    "mypy's source files": (r"\b(\d+) source files\b", source_files),
    "runtime dependencies": (
        r"[Rr]untime dependencies(?::| \|)\s*(\d+)|runtime%20dependencies-(\d+)-", lambda: len(pinned())),
    "contracts": (r"[Aa]rchitecture contracts \|\s*(\d+)|\b(\w+) contracts(?: are enforced|, run in CI)",
                  contracts),
    "ADRs": (r"\b(\d+) ADRs\b", lambda: len(records())),
    "the last ADR": (r"\b0001\s*[-–]\s*(\d{4})\b", lambda: int(max(records()))),
    "coverage floor": (r"\bfloor:? (\d+)%", lambda: project()["tool"]["coverage"]["report"]["fail_under"]),
}


def wrong_numbers(text):
    """[(what, said, counted)] of the numbers in `text` that are not today's."""
    out = []
    for what, (pattern, count) in COUNTED.items():
        for found in re.finditer(pattern, text):
            said = next(group for group in found.groups() if group)
            number = WORDS.get(said.lower(), said)
            if str(number).isdigit() and int(number) != count():
                out.append((what, said, count()))
    return out


# --------------------------------------------------------------------- the tests
@pytest.mark.parametrize("path", TODAY)
def test_the_numbers_of_today_are_todays(path):
    assert wrong_numbers(read(path)) == []


@pytest.mark.parametrize("text, wrong", [
    ("| mypy | clean, 3 source files |", 1), ("| Runtime dependencies | 0 |", 1),
    ('alt="Runtime dependencies: 0" src="badge/runtime%20dependencies-0-green"', 2),
    ("Four contracts are enforced", 1), ("| Architecture contracts | 99, all kept |", 1),
    ("Records 0001–0020", 1), ("12 ADRs", 1), ("(floor: 1%)", 1), ("Some contracts are enforced; mypy is clean", 0)])
def test_a_wrong_number_is_seen(text, wrong):
    assert len(wrong_numbers(text)) == wrong


def test_the_dependencies_declared_are_the_pinned_ones():
    declared = [re.match(r"[A-Za-z0-9_.-]+", spec)[0] for spec in project()["project"]["dependencies"]]
    assert sorted(declared) == sorted(pinned())


def rows(text, header):
    """The first cells of the table that starts with `header`."""
    lines = text[text.index(header):].splitlines()[2:]
    return [line.split("|")[1].strip() for line in
            lines[:next((n for n, line in enumerate(lines) if not line.startswith("|")), None)]]


@pytest.mark.parametrize("path, header", [("README.md", "| Gate | State |"),
                                          ("docs/TESTING.md", "| | |\n|---|---|\n| Tests |")])
def test_each_row_of_numbers_is_judged_or_said_not_to_be(path, header):
    judged = {"mypy", "Architecture contracts", "Runtime dependencies"}
    assert set(rows(read(path), header)) - judged - set(NOT_JUDGED) == set()


def test_no_two_adrs_have_one_number():
    found = records()
    assert sorted(set(found)) == sorted(found)


def test_every_adr_cited_exists():
    """In the documents, the code, the tests and the workflows. One that is not
    here is a slip, or of a branch that is not in yet."""
    files = [*documents(), "pyproject.toml", ".importlinter", "Makefile", "build.py"]
    for top in OURS:
        for here, dirs, names in os.walk(os.path.join(ROOT, top)):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "data")]
            files += [os.path.join(here, name) for name in names
                      if name.endswith((".py", ".yml", ".sh", ".json", ".txt"))]
    known, unknown = set(records()), []
    for path in files:
        unknown += [(os.path.relpath(os.path.join(ROOT, path), ROOT), f"ADR-{number}")
                    for number in re.findall(r"\bADR-(\d{4})\b", read(path)) if number not in known]
    assert unknown == []


def paths_in(text):
    """The paths of ours between backquotes: no line number, no test's name."""
    out = set()
    for quoted in re.findall(r"`([^`\n]+(?:\n[^`\n]+)?)`", re.sub(r"```.*?```", "", text, flags=re.DOTALL)):
        for word in quoted.split():
            path = re.sub(r"(::|:\d|#).*$", "", word).rstrip(".,;:)")
            if path.startswith(tuple(f"{top}/" for top in OURS)) and re.fullmatch(r"[\w./*?-]+", path):
                out.add(path)
    return out


def test_paths_are_read_as_they_are_written():
    assert paths_in("`tests/test_a.py::test_b`, `docs/X.md:12` and `python tools/run.py --all`; `api.py`, "
                    "`docs/<name>.md`, docs/PROSE.md\n```\ntools/fenced.py\n```\n"
                    ) == {"tests/test_a.py", "docs/X.md", "tools/run.py"}


def test_every_path_of_ours_exists():
    """One that is not here was moved, or misspelled, or is another project's:
    say whose in ELSEWHERE. Which of the three, this test cannot tell."""
    missing = {}
    for document in documents():
        if document == "CHANGELOG.md":              # of its day: files moved since
            continue
        for path in paths_in(read(document)) - set(ELSEWHERE):
            if not glob.glob(os.path.join(ROOT, path)):
                missing.setdefault(path, []).append(document)
    assert missing == {}


def test_the_list_of_other_projects_paths_is_in_use():
    cited = set().union(*(paths_in(read(document)) for document in documents()))
    assert set(ELSEWHERE) <= cited


def test_every_make_target_named_exists():
    targets = set(re.findall(r"^([a-z-]+):", read("Makefile"), re.MULTILINE))
    named = {target for document in TODAY for target in
             re.findall(r"(?:^|`)make ([a-z-]+)", read(document), re.MULTILINE)}
    assert named and named <= targets


def test_the_agents_file_is_short_and_is_read():
    assert len(read("AGENTS.md").splitlines()) <= 100
    assert read("CLAUDE.md") == "@AGENTS.md\n"
