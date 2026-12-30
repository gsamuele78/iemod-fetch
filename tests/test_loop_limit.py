"""loop_limit.py: when the M3 test's limit is tried again, and that it is said."""
import loop_limit
import pytest


@pytest.fixture(autouse=True)
def nothing_said(monkeypatch):
    monkeypatch.setattr(loop_limit, "said", [])


@pytest.mark.parametrize(("platform", "env", "allowed"), [
    ("darwin", {"CI": "true"}, 3),
    ("darwin", {}, 1),                                              # a player's or a developer's Mac
    ("darwin", {"CI": "true", "IEMOD_LATENCY_TRACE": "t.json"}, 1),
    ("linux", {"CI": "true"}, 1), ("win32", {"CI": "true"}, 1)])
def test_only_macos_in_ci_tries_again(platform, env, allowed):
    assert loop_limit.attempts_allowed(platform, env) == allowed


@pytest.mark.parametrize(("measured", "allowed", "taken", "red"), [
    ([0.02], 3, 1, False),
    ([0.117, 0.02], 3, 2, False),
    ([0.117, 0.122, 0.0999], 3, 3, False),
    ([0.117, 0.122, 0.1], 3, 3, True),                              # the limit itself is over
    ([0.117, 0.02], 1, 1, True)])                                   # Linux, Windows: one
def test_red_only_when_every_attempt_is_over(measured, allowed, taken, red):
    asked = []

    def measure(number):
        asked.append(number)
        return measured[number - 1]
    gaps = loop_limit.tried(measure, allowed)
    assert asked == list(range(1, taken + 1)) and gaps == measured[:taken]
    assert (min(gaps) >= loop_limit.LIMIT_S) is red


def test_another_failure_is_not_tried_again():
    asked = []

    def measure(number):
        asked.append(number)
        raise AssertionError("the selection differs")
    with pytest.raises(AssertionError, match="differs"):
        loop_limit.tried(measure, 3)
    assert asked == [1]


def test_every_figure_is_said_and_a_pass_at_a_later_attempt_stands_out(tmp_path):
    summary, lines = tmp_path / "summary.md", []
    env = {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary)}
    loop_limit.tried(lambda n: [0.117, 0.122, 0.02][n - 1], 3)
    loop_limit.report(lines.append, env)
    line = ("M3, the event loop's longest gap, limit 100 ms: 117.0 ms (over), 122.0 ms (over), "
            "20.0 ms - PASSED ONLY AT ATTEMPT 3 of 3")
    assert lines == [line, f"::warning title=The wizard's event loop::{line}"]
    assert summary.read_text(encoding="utf-8").strip() == line


def test_one_run_says_its_figure_with_no_warning():
    lines = []
    loop_limit.tried(lambda _n: 0.0114, 1)
    loop_limit.report(lines.append, {"GITHUB_ACTIONS": "true"})
    assert lines == ["M3, the event loop's longest gap, limit 100 ms: 11.4 ms"]


def test_all_over_is_said_so():
    assert loop_limit.verdict([0.117, 0.122, 0.2], 3).endswith("over at every attempt, 3 of 3")
