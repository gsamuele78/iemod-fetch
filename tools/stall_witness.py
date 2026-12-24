"""
A witness for the event loop's gaps: a process with nothing to do but sleep
10 ms at a time, which writes when it woke late. A gap of the window during
most of which the witness was held too, at one stretch, was the machine's; one
it slept through on time was the program's, or a wait for a processor of the
window's thread alone. Wakes 10 or 20 ms late are macOS's habit, not a stop.

    python tools/stall_witness.py OUT     until it is stopped

Each line: when it woke, and how long after the last time, in seconds of
time.perf_counter - one clock for every process of the machine, on the three
systems - so tools/gui_latency_summary.py can lay them beside a trace.
"""
from __future__ import annotations

import sys
import time

LATE_S = 0.02                    # asked for 10 ms


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[0], "w", encoding="utf-8", buffering=1) as fh:
        last = time.perf_counter()
        while True:
            time.sleep(0.01)
            now = time.perf_counter()
            if now - last >= LATE_S:
                fh.write(f"{now:.6f} {now - last:.6f}\n")
            last = time.perf_counter()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
