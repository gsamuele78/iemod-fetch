"""The wizard's limit on its event loop (GUI-AUDIT M3), and how often it is tried.

Once, everywhere but on GitHub's Macs: there the loop is held for more than 100 ms
with nothing to do too (docs/TESTING.md), so one measure says little. Up to three
are taken, and only all of them over the limit are a failure. Every figure is said,
those of an attempt that was tried again first of all.
"""
import os
import sys

LIMIT_S = 0.1                           # "never blocks for more than 100 ms"
said: list[str] = []                    # for the end of pytest's report (gui/conftest.py)


def attempts_allowed(platform: str = sys.platform, env=os.environ) -> int:
    """A trace is one run's: the measuring workflow counts each by itself."""
    on_ci = env.get("CI") == "true"
    return 3 if platform == "darwin" and on_ci and not env.get("IEMOD_LATENCY_TRACE") else 1


def tried(measure, allowed: int) -> list[float]:
    """The longest gap of each attempt, in seconds: `measure(number)` until one is
    under the limit, or none is left. Any other failure of it is not tried again."""
    gaps: list[float] = []
    while len(gaps) < allowed and (not gaps or gaps[-1] >= LIMIT_S):
        gaps.append(measure(len(gaps) + 1))
    said.append(verdict(gaps, allowed))
    return gaps


def verdict(gaps: list[float], allowed: int) -> str:
    figures = ", ".join(f"{gap * 1000:.1f} ms" + (" (over)" if gap >= LIMIT_S else "")
                        for gap in gaps)
    line = f"M3, the event loop's longest gap, limit {LIMIT_S * 1000:.0f} ms: {figures}"
    if len(gaps) > 1:
        passed = gaps[-1] < LIMIT_S
        line += (f" - {'PASSED ONLY AT ATTEMPT' if passed else 'over at every attempt,'} "
                 f"{len(gaps)} of {allowed}")
    return line


def report(write, env=os.environ) -> None:
    """At the end of the run, and in the job's summary on GitHub; a pass that took
    more than one attempt is a warning on the run's page too."""
    for line in said:
        write(line)
        if env.get("GITHUB_ACTIONS") == "true" and "PASSED ONLY" in line:
            write(f"::warning title=The wizard's event loop::{line}")
        if env.get("GITHUB_STEP_SUMMARY"):
            with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write(f"{line}\n\n")
