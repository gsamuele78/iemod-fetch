"""tools/gui_latency_summary.py: the machine's share of a gap, from the witness."""
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gui_latency_summary as summary  # noqa: E402


def test_a_gap_is_laid_beside_what_held_the_witness(tmp_path, capsys):
    trace = tmp_path / "trace.json"
    trace.write_text(json.dumps({"gaps": [[10.0, 0.01], [10.2, 0.1], [11.0, 0.1]],
                                 "collections": [], "events": [], "handled": []}))
    witness = tmp_path / "witness.txt"
    witness.write_text("10.130000 0.020000\n10.150000 0.020000\n10.200000 0.050000\n"
                       "12.000000 0.500000\n13.0")                    # stopped mid-line
    assert summary.main([str(trace), "--over", "50", "--witness", str(witness)]) == 0
    said = capsys.readouterr().out
    assert [line.split("for ")[1] for line in said.splitlines() if "of the gap" in line] == [
        "50 ms of it at a stretch, 50% of the gap: not one stop of it (by chance 23.03%)",
        "0 ms of it at a stretch, 0% of the gap: not one stop of it (by chance 23.03%)"]
    assert "90%" not in said                        # the sum of its three late wakes
    assert "late 4 times, median 35 ms; 2 for 50 ms or more, 1 for 100 ms or more" in said
    assert "at most 500 ms" in said


def test_a_gap_the_witness_shares_at_one_stretch_is_the_machines(tmp_path, capsys):
    trace = tmp_path / "trace.json"
    trace.write_text(json.dumps({"gaps": [[10.2, 0.1]], "collections": [], "events": []}))
    witness = tmp_path / "witness.txt"
    witness.write_text("10.190000 0.080000\n")
    assert summary.main([str(trace), "--witness", str(witness)]) == 0
    assert "80 ms of it at a stretch, 80% of the gap: one stop of the machine" in capsys.readouterr().out


def test_how_often_it_would_be_so_by_chance():
    # one second watched from 0 to 10.1; a 100 ms moment has 80 ms of it held when it
    # starts between 4.98 and 5.92: 95 of 1000 starts
    spans = [(0.0, 0.02), (5.0, 6.0), (10.08, 10.1)]
    assert abs(summary.by_chance(spans, 0.1) - 0.095) < 0.002
    assert summary.by_chance([(0.0, 0.02), (10.0, 10.02)], 0.1) == 0
    assert summary.by_chance([], 0.1) == 0


def test_without_a_witness_nothing_is_said_of_one(tmp_path, capsys):
    trace = tmp_path / "trace.json"
    trace.write_text(json.dumps({"gaps": [[10.2, 0.1]], "collections": [], "events": []}))
    assert summary.main([str(trace)]) == 0
    assert "the witness was held" not in capsys.readouterr().out


def test_the_witness_reads_the_clock_the_test_does(tmp_path):
    """perf_counter counts from the same moment in every process of a machine."""
    code = "import time; print(time.perf_counter())"
    before = time.perf_counter()
    said = float(subprocess.run([sys.executable, "-c", code], capture_output=True,
                                text=True, check=True).stdout)
    assert before <= said <= time.perf_counter()
