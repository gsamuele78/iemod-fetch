#!/usr/bin/env python3
"""
Do the addresses the bundles' notices give still answer (ADR-0072)?

Qt, PySide6, mod_installer's and the system libraries' source is offered as an
address on somebody else's host. If one dies the obligation stays, and that
source has to be attached instead. This reads the notices of the newest
published release - what people have downloaded, not what the next build would
write - and asks for every address in them.

    python tools/source_links.py               # the newest release
    python tools/source_links.py --tag v4.2.0

Exit 1 when an address does not answer, after some tries: 404 and 410 are said
apart from the rest, which may be the host's bad day. It holds nothing back: no
release waits for it.
"""
from __future__ import annotations

import argparse
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urldefrag, urlsplit

REPOSITORY = "gsamuele78/iemod-fetch"
BUNDLE = re.compile(r"^iemod-fetch-(gui|cli)-.*\.zip$")
NOTICE = re.compile(r"(^|/)NOTICE[^/]*\.txt$")
ADDRESS = re.compile(r"https?://[^\s<>()\"']+")
AGENT = {"User-Agent": "source-links/1.0"}
# The notices written into the AppImage and the Windows installer, and not in a
# zip: the module of packaging/ that has each one's text.
WRITTEN = {"AppImage": ("appimage", "RUNTIME_NOTICE"),
           "Windows installer": ("windows_installer", "INSTALLER_NOTICE")}
GONE = (404, 410)
TRIES, WAIT = 4, 10.0


def addresses(text: str) -> list[str]:
    """The addresses in a notice, without the sentence's punctuation."""
    return [urldefrag(found.rstrip(".,;:")).url for found in ADDRESS.findall(text)]


def in_bundle(name: str, data: bytes) -> dict[str, set[str]]:
    """{address: where it is given} for the notices in a bundle's zip."""
    found: dict[str, set[str]] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        for member in filter(NOTICE.search, bundle.namelist()):
            where = f"{name}: {member.rsplit('/', 1)[-1]}"
            for address in addresses(bundle.read(member).decode("utf-8")):
                found.setdefault(address, set()).add(where)
    if not found:
        raise SystemExit(f"{name}: no address in its notices: nothing was checked")
    return found


def read(url: str, token: str = "") -> bytes:
    """What is at `url`. A token goes to that address only, not where it
    redirects."""
    request = urllib.request.Request(url, headers=AGENT)  # noqa: S310 (https)
    if token:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    said = ""
    for attempt in range(TRIES):
        time.sleep(WAIT * attempt)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
                return bytes(response.read())
        except (OSError, http.client.HTTPException) as exc:
            said = f"{type(exc).__name__}: {exc}"
    raise SystemExit(f"{url}: {said}: nothing was checked")


def written_at(tag: str) -> dict[str, str]:
    """{package: its own notice} as the release's own packaging/ writes it. A
    release from before a package existed has none."""
    notices = {}
    with tempfile.TemporaryDirectory(prefix="iemod-links-") as work:
        with tarfile.open(fileobj=io.BytesIO(
                read(f"https://github.com/{REPOSITORY}/archive/refs/tags/{tag}.tar.gz"))) as tar:
            tar.extractall(work, filter="data")
        packaging = os.path.join(work, os.listdir(work)[0], "packaging")
        env = {name: value for name, value in os.environ.items() if name != "GITHUB_TOKEN"}
        for package, (module, notice) in WRITTEN.items():
            if not os.path.isfile(os.path.join(packaging, f"{module}.py")):
                continue
            done = subprocess.run([sys.executable, "-c",
                                   f"import {module}; print({module}.{notice})"],
                                  cwd=packaging, env=env, capture_output=True, text=True,
                                  encoding="utf-8", check=False)
            if done.returncode != 0:
                raise SystemExit(f"{tag}: the {package}'s notice was not read:\n{done.stderr}")
            notices[package] = done.stdout
    return notices


def published(tag: str | None) -> dict[str, set[str]]:
    """The addresses in a published release's bundles, and in the notices only
    its AppImage and its Windows installer have."""
    which = f"tags/{tag}" if tag else "latest"
    release = json.loads(read(f"https://api.github.com/repos/{REPOSITORY}/releases/{which}",
                              os.environ.get("GITHUB_TOKEN", "")))
    bundles = [asset for asset in release["assets"] if BUNDLE.match(asset["name"])]
    if not bundles:
        raise SystemExit(f"{release['tag_name']}: no bundle to read")
    sys.stdout.write(f"{release['tag_name']}: {len(bundles)} bundles\n")
    found: dict[str, set[str]] = {}
    for asset in bundles:
        for address, where in in_bundle(asset["name"],
                                        read(asset["browser_download_url"])).items():
            found.setdefault(address, set()).update(where)
    for package, text in written_at(release["tag_name"]).items():
        for address in addresses(text):
            found.setdefault(address, set()).add(f"the {package}'s own notice")
    return found


def ask(address: str) -> str:
    """"" when it answers, else what it said the last time."""
    said = ""
    for attempt in range(TRIES):
        time.sleep(WAIT * attempt)
        try:
            with urllib.request.urlopen(urllib.request.Request(address, headers=AGENT),  # noqa: S310
                                        timeout=60) as response:
                response.read(1)
            return ""
        except urllib.error.HTTPError as exc:
            exc.close()
            said = f"gone (HTTP {exc.code})" if exc.code in GONE else f"HTTP {exc.code}"
        except (OSError, http.client.HTTPException) as exc:
            said = f"no answer ({type(exc).__name__}: {exc})"
    return said


def dead(found: Iterable[str]) -> dict[str, str]:
    """{address: what it said} for those that do not answer; each host is
    asked one address at a time."""
    hosts: dict[str, list[str]] = {}
    for address in sorted(found):
        hosts.setdefault(urlsplit(address).netloc, []).append(address)
    with ThreadPoolExecutor(max_workers=len(hosts) or 1) as pool:
        answers = pool.map(lambda some: [(address, ask(address)) for address in some],
                           hosts.values())
        return {address: said for some in answers for address, said in some if said}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n", maxsplit=1)[0])
    parser.add_argument("--tag", help="a release's tag (the newest release)")
    args = parser.parse_args(argv)
    found = published(args.tag)
    silent = dead(found)
    lines = [f"{len(found) - len(silent)} of {len(found)} addresses answer"]
    for address, said in silent.items():
        lines += [f"- {address}: {said}", *(f"  - {where}" for where in sorted(found[address]))]
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(text)
    return 1 if silent else 0


if __name__ == "__main__":
    sys.exit(main())
