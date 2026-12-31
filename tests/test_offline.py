"""The guard that keeps the tests off the network (tests/offline)."""
import contextlib
import os
import socket
import subprocess
import sys
import urllib.request

import pytest

OUT = "import socket; socket.create_connection(('192.0.2.1', 9), 1)"


def taken(tried):
    """What was written down, and nothing left to fail this test with."""
    said = tried.read_text(encoding="utf-8")
    tried.unlink()
    return said


def opened(kind, use):
    with socket.socket(socket.AF_INET, kind) as one:
        return use(one)


@pytest.mark.parametrize("go, what", [
    (lambda: socket.create_connection(("192.0.2.1", 9), 1), "192.0.2.1"),
    (lambda: opened(socket.SOCK_STREAM, lambda s: s.connect_ex(("192.0.2.1", 9))), "192.0.2.1:9"),
    (lambda: opened(socket.SOCK_DGRAM, lambda s: s.sendto(b"x", ("192.0.2.1", 53))),
     "192.0.2.1:53"),
    (lambda: socket.getaddrinfo("mods.example", 443), "mods.example"),
    (lambda: urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        "http://mods.example/", timeout=1), "mods.example")])
def test_going_out_is_refused_and_written_down(_no_test_goes_out, go, what):
    with pytest.raises(OSError, match="no test goes out"):
        go()
    said = taken(_no_test_goes_out)
    assert what in said and "test_offline.py" in said


def test_a_python_program_a_test_starts_is_held_too(_no_test_goes_out):
    done = subprocess.run([sys.executable, "-c", OUT], capture_output=True, text=True,
                          check=False, timeout=60)
    assert done.returncode and "no test goes out" in done.stderr
    assert "192.0.2.1" in taken(_no_test_goes_out)


def test_this_computer_is_reached(_no_test_goes_out, tmp_path, monkeypatch):
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        with contextlib.suppress(OSError), socket.socket(family) as server:   # no IPv6 here
            server.bind((host, 0))
            server.listen()
            for name in (host, "localhost") if family == socket.AF_INET else (host,):
                with socket.create_connection((name, server.getsockname()[1]), 5) as client:
                    assert client.getpeername()[1] == server.getsockname()[1]
    if hasattr(socket, "AF_UNIX") and os.name != "nt":
        monkeypatch.chdir(tmp_path)         # macOS takes 104 bytes, its tmp_path alone has more
        with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client:
            server.bind("s")
            server.listen()
            client.connect("s")
    one, other = socket.socketpair()
    one.sendall(b"x")
    assert other.recv(1) == b"x"
    one.close()
    other.close()
    assert not _no_test_goes_out.exists()


def test_the_test_that_goes_out_fails_even_when_the_program_takes_it(tmp_path):
    """Run in a pytest of its own, with this folder's conftest."""
    (tmp_path / "test_it.py").write_text(
        f"import contextlib\ndef test_quiet():\n    with contextlib.suppress(OSError):\n"
        f"        exec({OUT!r})\n", encoding="utf-8")
    here = os.path.dirname(os.path.abspath(__file__))
    (tmp_path / "conftest.py").write_text(
        f"import sys\nsys.path.insert(0, {here!r})\n"
        "from conftest_of_the_tests import *\nfrom conftest_of_the_tests import _no_test_goes_out\n",
        encoding="utf-8")
    with open(os.path.join(here, "conftest.py"), encoding="utf-8") as fh:
        text = fh.read().replace("os.path.abspath(__file__)", repr(os.path.join(here, "conftest.py")))
    (tmp_path / "conftest_of_the_tests.py").write_text(text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "IEMOD_TEST_NET_LOG"}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           str(tmp_path / "test_it.py")], cwd=tmp_path, env=env,
                          capture_output=True, text=True, check=False, timeout=120)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "it went out to the network" in done.stdout and "192.0.2.1" in done.stdout
