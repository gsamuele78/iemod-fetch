"""Faults from the triage queue, each reproduced here first (4.6.x)."""
import json

import pytest

from iemod_fetch import api
from iemod_fetch.conflicts import KEEP_BOTH, build_conflict_report
from iemod_fetch.decisions import Decisions
from iemod_fetch.resolution import apply_decisions, keep_both_rules
from iemod_fetch.rules import DEPENDS, Install, RuleSet
from iemod_fetch.tra import describe

HEAD = "BACKUP ~m/backup~\nAUTHOR ~a~\n"


def rules_of(tmp_path, entries, name="incompatibilities.json"):
    path = tmp_path / name
    path.write_text(json.dumps(entries), encoding="utf-8")
    return RuleSet.load_file(str(path))


def both(tmp_path, severity):
    install = Install(components={"alpha": {0}, "beta": {0}})
    rules = rules_of(tmp_path, [{"rule": "alpha(0):beta(0)", "severity": severity}])
    return build_conflict_report([install], rules)


class Plan:
    residual: list = []
    logs: dict = {}

    def reverify(self, *_args):
        pass


def test_keep_both_saved_for_a_warning_that_is_now_an_error_is_no_crash(tmp_path):
    finding, = both(tmp_path, "warning").findings
    option = next(o for o in finding.options if o.action == KEEP_BOTH)
    decisions = Decisions({finding.id: option.id(finding.id)}, {})
    report = both(tmp_path, "error")                     # the rule data changed
    assert [f.id for f in report.findings] == [finding.id]
    assert keep_both_rules(report, decisions) == []
    result = apply_decisions(Plan(), report, decisions)
    left, = result.left_for_operator
    assert "no longer offered" in left.why and not result.accepted


def test_a_plain_rules_optional_dependency_is_optional(tmp_path):
    rules = rules_of(tmp_path, [{"rule": "alpha(0):beta(0)", "optional": True}],
                     "dependencies.json")
    assert [r.optional for r in rules.rules if r.kind == DEPENDS] == [True]


@pytest.mark.parametrize("right, said", [
    ("bg1npc(10,200)", "install bg1npc: #10, #200"), ("bg1npc", "install bg1npc")])
def test_the_remedy_of_a_need_says_which_components(tmp_path, right, said):
    rules = rules_of(tmp_path, [{"rule": f"alpha(0):{right}"}], "dependencies.json")
    finding, = build_conflict_report([Install(components={"alpha": {0}})], rules).findings
    assert finding.options[0].description == said


@pytest.mark.parametrize("line", [
    "Version @7", "Version v1", "version 1.0", "Version@7",
    "ALWAYS\n  version ~3~\nEND", "ALWAYS\nEND\nVersion ~3~"])
def test_a_version_weidu_rejects_is_said(line):
    """Each tried with WeiDU 252.01: PARSE ERROR."""
    said = describe(f"{HEAD}{line}\nBEGIN ~A~\n", lambda _p: None, ["en_US"])
    assert said.get("weidu_refuses")


@pytest.mark.parametrize("line", [
    "ALWAYS\n  OUTER_SPRINT\n  version ~3~\nEND", "ALWAYS\n  OUTER_SET\n  version = 3\nEND",
    "ALWAYS\n  OUTER_SPRINT x\n  version\nEND", "VERSION v1", "VERSION@7"])
def test_what_weidu_accepts_is_not_said_rejected(line):
    said = describe(f"{HEAD}{line}\nBEGIN ~A~\n", lambda _p: None, ["en_US"])
    assert "weidu_refuses" not in said


def test_api_names_the_saved_keep_both_that_is_not_done(tmp_path):
    finding, = both(tmp_path, "warning").findings
    option = next(o for o in finding.options if o.action == KEEP_BOTH)
    error, = both(tmp_path, "error").findings
    said = api._decision(error, {"choose": {finding.id: option.id(finding.id)}, "accept": {}})
    assert said["not_done"] and said["said"] == option.description
