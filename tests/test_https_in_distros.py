"""tools/https_in_distros.sh, with a stand-in for docker: what it tries again."""
import os
import pathlib
import subprocess
import sys

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "tools" / "https_in_distros.sh"
CUT = "giving up after 2 attempts: The read operation timed out"
REFUSED = "giving up after 2 attempts: [SSL: CERTIFICATE_VERIFY_FAILED]"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the release's Linux job")
@pytest.mark.parametrize(("answers", "code", "asked"), [
    (["https ok"], 0, 1),
    ([CUT, "https ok"], 0, 2),              # #145's run on 7113d2f5, debian:trixie
    ([CUT, CUT, CUT], 1, 3),
    (["ca-certificates could not be installed", "https ok"], 0, 2),
    ([REFUSED, "https ok"], 1, 1),          # the fault looked for: final
    (["[SSL: WRONG_VERSION_NUMBER] wrong version number", "https ok"], 1, 1),
    (["[SSL: UNEXPECTED_EOF_WHILE_READING] timed out", "https ok"], 1, 1),
    (["Segmentation fault", "https ok"], 1, 1)])      # not known to be the network
def test_only_the_network_is_tried_again(
        tmp_path, answers, code, asked):
    """Debian's container gives `answers` in turn, the others are always well."""
    (tmp_path / "answers").write_text("".join(f"{line}\n" for line in answers))
    docker = tmp_path / "docker"
    docker.write_text("""#!/bin/sh
[ "$1" = run ] || exit 0
case "$*" in *debian:trixie*) ;; *) echo "https ok"; exit 0 ;; esac
echo x >> "$HERE/asked"
sed -n "$(wc -l < "$HERE/asked")p" "$HERE/answers"
""")
    docker.chmod(0o755)
    env = dict(os.environ, HERE=str(tmp_path), PAUSE="0",
               PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    done = subprocess.run(["bash", str(SCRIPT), str(tmp_path), "/b/x", "--check-https", "--",
                           "^https ok"], env=env, capture_output=True, text=True, timeout=60,
                          check=False)
    assert done.returncode == code, done.stdout + done.stderr
    assert len((tmp_path / "asked").read_text().split()) == asked
    assert done.stdout.count(": ok") == (5 if code == 0 else 4)
    again = [line for line in done.stdout.splitlines() if " of 3, the network: " in line]
    assert len(again) == (asked if asked == 3 else asked - 1)
    assert all(answers[n] in line for n, line in enumerate(again))      # and why
