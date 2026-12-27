"""
What held the wizard's event loop: the traces of the M3 end-to-end test
(tests/gui/test_m3_end_to_end.py, run with IEMOD_LATENCY_TRACE) lined up.

For every run: its longest gap. For every gap over --over ms, in any run:
the garbage collections that overlapped it (with their generation and
length), the last two events the download sent before it and those it sent
during it (stamped in the download's thread, when sent), and how many events
the window took in during it (stamped when handled). A gap a collection
covers was the collector holding the GIL. A gap during which the download
kept sending, with no collection, was the window's thread waiting while the
worker ran; one with nothing sent either was every thread held (or the
runner not scheduling the process). Where the run held the loop past 40 ms,
faulthandler's watchdog (a C thread, no GIL needed) wrote every thread's
stack at that moment to <trace>.stacks.txt, shown after the run: what the
download, the test's own HTTP server (in the same process) and the window
were each running while the window waited. With --witness, what
tools/stall_witness.py wrote meanwhile: how much of the gap a process that does
nothing was held as well, at one stretch. Not the sum of its late wakes: macOS wakes
a 10 ms sleep 20 ms late as a rule, and those alone would add up to most of a gap.

    python tools/gui_latency_summary.py trace-*.json --over 50 --witness FILE
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys

MACHINE = 0.8                   # of a gap, at one stretch, and it was the machine's


def held_too(path: str) -> list[tuple[float, float]]:
    """(start, end) of each time the witness woke late. Its last line may be cut."""
    spans = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.endswith("\n"):
                end, late = map(float, line.split())
                spans.append((end - late, end))
    return spans


def stretch(witness: list[tuple[float, float]], start: float, end: float) -> float:
    """The longest single time the witness was held between the two."""
    return max((max(0.0, min(e, end) - max(b, start)) for b, e in witness), default=0.0)


def by_chance(witness: list[tuple[float, float]], length: float) -> float:
    """How often a moment as long as `length`, taken anywhere (every 10 ms), has the
    witness held for MACHINE of it at a stretch: what a coincidence is worth."""
    if not witness:
        return 0.0
    first, last = witness[0][0], witness[-1][1] - length
    long = [span for span in witness if span[1] - span[0] >= MACHINE * length]
    moments = max(1, int((last - first) / 0.01))
    hit: set[int] = set()
    for b, e in long:               # the starts from which this span covers enough
        low, high = b + MACHINE * length - length, e - MACHINE * length
        hit.update(range(max(0, math.ceil((low - first) / 0.01)),
                         min(moments, math.floor((high - first) / 0.01) + 1)))
    return len(hit) / moments


def explain(path: str, over_s: float,
            witness: list[tuple[float, float]] | None = None) -> tuple[float, list[str]]:
    with open(path, encoding="utf-8") as fh:
        trace = json.load(fh)
    gaps = trace["gaps"]
    if not gaps:
        return 0.0, [f"{path}: no gap measured"]
    lines = []
    for (end, gap), cpu in zip(gaps, trace.get("cpu") or [None] * len(gaps), strict=True):
        if gap < over_s:
            continue
        start = end - gap
        held = [(b, e, g) for b, e, g in trace["collections"] if b < end and e > start]
        before = [ev for ev in trace["events"] if ev[0] <= start][-2:]
        inside = [ev for ev in trace["events"] if start < ev[0] <= end]
        taken = sum(1 for t in trace.get("handled", []) if start < t <= end)
        lines.append(f"  gap {gap * 1000:.0f} ms")
        if cpu:
            lines.append(f"    processor time in it: the window's thread {cpu[0] * 1000:.0f} ms, "
                         f"the whole process {cpu[1] * 1000:.0f} ms, {cpu[1] / gap:.0%} of the gap")
        if held:
            for b, e, g in held:
                lines.append(f"    gc gen {g}: {(e - b) * 1000:.0f} ms, "
                             f"{max(0.0, min(e, end) - max(b, start)) / gap:.0%} of the gap")
        else:
            lines.append("    no garbage collection overlapped it")
        if witness is not None:
            both = stretch(witness, start, end)
            lines.append(f"    the witness was held for {both * 1000:.0f} ms of it at a stretch, "
                         f"{both / gap:.0%} of the gap: "
                         f"{'one stop of the machine' if both >= MACHINE * gap else 'not one stop of it'} "
                         f"(by chance {by_chance(witness, gap):.2%})")
        for when, what in (("sent before", before), ("sent during", inside)):
            for t, kind, folder in what:
                lines.append(f"    {when}: {kind} {folder} at {(t - start) * 1000:+.0f} ms")
        lines.append(f"    handled by the window during it: {taken} event(s)")
    return max(gap for _end, gap in gaps), lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("traces", nargs="+")
    parser.add_argument("--over", type=float, default=50.0, help="explain gaps over this (ms)")
    parser.add_argument("--limit", type=float, default=100.0, help="the test's limit (ms)")
    parser.add_argument("--stack-lines", type=int, default=60,
                        help="lines of each run's stack dump to show")
    parser.add_argument("--witness", help="what tools/stall_witness.py wrote")
    args = parser.parse_args(argv)
    witness = held_too(args.witness) if args.witness else None
    worst = []
    for path in args.traces:
        top, lines = explain(path, args.over / 1000, witness)
        worst.append(top)
        print(f"{path}: longest gap {top * 1000:.1f} ms")
        print("\n".join(lines))
        try:
            with open(path + ".stacks.txt", encoding="utf-8", errors="replace") as fh:
                stacks = fh.read().strip()
        except OSError:
            stacks = ""
        if stacks:
            print("  stacks while the loop was held:")
            print("\n".join("    " + line for line in stacks.splitlines()[:args.stack_lines]))
    over = sum(1 for w in worst if w * 1000 >= args.limit)
    print(f"\n{len(worst)} runs; longest gap median {statistics.median(worst) * 1000:.1f} ms, "
          f"max {max(worst) * 1000:.1f} ms; {over} over {args.limit:.0f} ms")
    for name, what in (("gaps", "downloading"), ("idle", "with nothing to do")):
        gaps = []
        for path in args.traces:
            with open(path, encoding="utf-8") as fh:
                gaps += [gap for _end, gap in json.load(fh).get(name, [])]
        if gaps:
            print(f"the loop {what}, {sum(gaps):.0f} s in all: "
                  f"{sum(1 for g in gaps if g * 1000 >= args.over)} gaps over {args.over:.0f} ms, "
                  f"{sum(1 for g in gaps if g * 1000 >= args.limit)} over {args.limit:.0f} ms, "
                  f"median {statistics.median(gaps) * 1000:.1f} ms, max {max(gaps) * 1000:.0f} ms")
    if witness is not None:
        late = [e - b for b, e in witness]
        print(f"the witness, the tests' start and end included: late {len(late)} times, "
              f"median {statistics.median(late or [0.0]) * 1000:.0f} ms; "
              f"{sum(1 for s in late if s * 1000 >= args.over)} for {args.over:.0f} ms or more, "
              f"{sum(1 for s in late if s * 1000 >= args.limit)} for {args.limit:.0f} ms or more, "
              f"at most {max(late, default=0) * 1000:.0f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
