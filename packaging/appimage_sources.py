#!/usr/bin/env python3
"""
The source of the AppImage's runtime, as one file for the release (ADR-0072).

The runtime at the start of the AppImage (packaging/appimage.py) is a static
program: libfuse is in it under the LGPL-2.1, whose section 6 asks for the
source of the library and of the program that uses it. This packs both, with
the other libraries linked in, in the versions the pinned runtime was built
from:

* libfuse and squashfuse: the archives, and their digests, that the runtime's
  own build script names (scripts/common/install-dependencies.sh);
* musl, zlib, zstd and mimalloc: Alpine 3.21's packages. The runtime's build
  names no image digest, so the versions are Alpine's at the time of the build
  (APORTS): their recipes with the patches, and the archives those name.

The runtime itself is read first: it must be the one these sources are for,
and say the versions it can say. A new runtime stops the release until this
list is brought to it.

    python packaging/appimage_sources.py --dist runtime-source
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import appimage  # noqa: E402

# The runtime these sources are for: its digest, its commit, and what its
# program says of itself (measured 2026-12-23).
RUNTIME_SHA256 = "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"
RUNTIME_REV = "dd6cebedcbddde9c82f89b011e8e1d40b6e43868"
SAYS = {"type2-runtime": b"type2-runtime/commit/dd6cebe",
        "libfuse": b"\x003.15.0\x00",
        "zstd": b"\x001.5.6\x00",
        "zlib": b" inflate 1.3.1 ",
        "mimalloc": b"mimalloc: "}

RUNTIME_REPOSITORY = "https://github.com/AppImage/type2-runtime"
# Alpine's recipes, 3.21-stable on 2025-11-06, two days before the runtime's
# release. Those of these four did not change between the runtime's commit
# (2025-10-27) and its release.
APORTS_REPOSITORY = "https://github.com/alpinelinux/aports"
APORTS_REV = "3eefe013233a0474c75a51fdc0ba509d01efeb79"
APORTS = ("main/musl", "main/zlib", "main/zstd", "community/mimalloc2")

# name in the tar, digest, where from. The sha256 are the build script's; the
# sha512 are those of Alpine's recipes, which are in the tar too. Alpine keeps
# a copy of its packages' archives: the second address.
ALPINE = "https://distfiles.alpinelinux.org/distfiles/v3.21/"
ARCHIVES = (
    ("fuse-3.15.0.tar.xz",
     "70589cfd5e1cff7ccd6ac91c86c01be340b227285c5e200baa284e401eea2ca0",
     ("https://github.com/libfuse/libfuse/releases/download/fuse-3.15.0/fuse-3.15.0.tar.xz",)),
    ("squashfuse-0.5.2.tar.gz",
     "db0238c5981dabbd80ee09ae15387f390091668ca060a7bc38047912491443d3",
     ("https://github.com/vasi/squashfuse/archive/0.5.2.tar.gz",)),
    ("musl-1.2.5.tar.gz",
     ("7bb7f7833923cd69c7a1a9b8a5f1784bfd5289663eb6061dcd43d583e45987df"
     "8a68a1be05d75cc1c88a3f5b610653d1a70f4a9cff4d8f7fd41ae73ee058c17c"),
     ("https://musl.libc.org/releases/musl-1.2.5.tar.gz", ALPINE + "musl-1.2.5.tar.gz")),
    ("zlib-1.3.1.tar.gz",
     ("580677aad97093829090d4b605ac81c50327e74a6c2de0b85dd2e8525553f3dd"
     "de17556ea46f8f007f89e435493c9a20bc997d1ef1c1c2c23274528e3c46b94f"),
     ("https://github.com/madler/zlib/releases/download/v1.3.1/zlib-1.3.1.tar.gz",
      ALPINE + "zlib-1.3.1.tar.gz")),
    ("zstd-1.5.6.tar.gz",
     ("ca12dffd86618ca008e1ecc79056c1129cb4e61668bf13a3cd5b2fa5c93bc9c9"
     "2c80f64c1870c68b9c20009d9b3a834eac70db72242d5106125a1c53cccf8de8"),
     ("https://github.com/facebook/zstd/archive/v1.5.6.tar.gz", ALPINE + "zstd-1.5.6.tar.gz")),
    ("mimalloc-2.1.7.tar.gz",
     ("4e30976758015c76a146acc1bfc8501e2e5c61b81db77d253de0d58a8edef987"
     "669243f232210667b32ef8da3a33286642acb56ba526fd24c4ba925b44403730"),
     ("https://github.com/microsoft/mimalloc/archive/v2.1.7/mimalloc-2.1.7.tar.gz",
      ALPINE + "mimalloc-2.1.7.tar.gz")),
)

SOURCE = appimage.RUNTIME_SOURCE
README = f"""The source of the AppImage runtime in iemod-fetch-gui-linux-x86_64.AppImage

The first part of that file, the program that mounts it, is AppImage's
type2-runtime, release {appimage.RUNTIME_TAG}, taken unchanged from
{RUNTIME_REPOSITORY}/releases/tag/{appimage.RUNTIME_TAG}
(runtime-x86_64, sha256 {RUNTIME_SHA256}).
It is a static program. This is its source and that of the libraries in it;
none of it is written or changed by iemod-fetch.

type2-runtime.tar   the runtime at commit {RUNTIME_REV}
                    (MIT), with the scripts that build it and its patch to
                    libfuse. scripts/docker/build-with-docker.sh starts them.
archives/           what is linked in, as its authors published it:
                    libfuse 3.15.0 (LGPL-2.1), squashfuse 0.5.2 (BSD-2-Clause),
                    musl 1.2.5 (MIT), zlib 1.3.1 (zlib License),
                    zstd 1.5.6 (BSD-3-Clause or GPL-2.0), mimalloc 2.1.7 (MIT)
alpine-recipes.tar  how Alpine Linux 3.21 builds the last four, with its
                    patches: {APORTS_REPOSITORY}
                    at commit {APORTS_REV}
SHA256SUMS          of the files here

How the versions are known. libfuse and squashfuse are named, with their
digests, in the runtime's scripts/common/install-dependencies.sh. The runtime's
program itself says its commit and the versions of libfuse, zlib and zstd. It
does not say those of musl and mimalloc: the runtime is built on the image
alpine:3.21, without a digest, and these are the versions Alpine 3.21 had from
the runtime's commit (2025-10-27) to its release (2025-11-08).

GCC's support library (libgcc) may be in the program too, under the GPL-3.0
with the GCC Runtime Library Exception, which does not ask for its source here.
"""


def read_runtime(data: bytes) -> None:
    """Stop unless `data` is the runtime these sources are for."""
    found = hashlib.sha256(data).hexdigest()
    if found != RUNTIME_SHA256:
        raise SystemExit(f"no source: the AppImage's runtime is {found}, these sources are for "
                         f"{RUNTIME_SHA256}: bring packaging/appimage_sources.py to it")
    silent = [name for name, text in SAYS.items() if text not in data]
    if silent:
        raise SystemExit(f"no source: the runtime does not say what is expected of {silent}")


def matches(data: bytes, digest: str) -> bool:
    kind = {64: hashlib.sha256, 128: hashlib.sha512}[len(digest)]
    return kind(data).hexdigest() == digest


def download(name: str, digest: str, urls: tuple[str, ...], tries: int = 3,
             wait: float = 5) -> bytes:
    """The archive, from the first address that gives the pinned bytes."""
    said = []
    for attempt in range(tries):
        if attempt:
            time.sleep(wait * attempt)
        for url in urls:
            try:
                with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 (pinned https)
                    data = response.read()
            except (OSError, urllib.error.URLError) as exc:
                said.append(f"{url}: {exc}")
                continue
            if matches(data, digest):
                return data
            said.append(f"{url}: not the pinned bytes")
    raise SystemExit(f"no source for {name}:\n  " + "\n  ".join(said))


def from_git(repository: str, rev: str, paths: tuple[str, ...], work: str) -> bytes:
    """`git archive` of `paths` at `rev`: a commit id names its content."""
    folder = tempfile.mkdtemp(dir=work)

    def git(*args: str) -> bytes:
        done = subprocess.run(["git", *args], cwd=folder, check=True, stdout=subprocess.PIPE)
        return bytes(done.stdout)

    git("init", "-q", "--bare")
    git("remote", "add", "origin", repository)
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", rev)
    return git("archive", "--format=tar", rev, *paths)


def pack(files: dict[str, bytes], path: str) -> None:
    """`files` under one folder: the same bytes give the same tar.gz."""
    folder = SOURCE.removesuffix(".tar.gz")
    with open(path, "wb") as out, \
            gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as zipped, \
            tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dist", default=os.path.join(appimage.shared.ROOT, "dist"))
    args = parser.parse_args(argv)
    os.makedirs(args.dist, exist_ok=True)
    out = os.path.join(args.dist, SOURCE)
    with tempfile.TemporaryDirectory(prefix="iemod-sources-") as work:
        with open(appimage.fetch(*appimage.RUNTIME, os.path.join(work, "runtime")), "rb") as fh:
            read_runtime(fh.read())
        files = {f"archives/{name}": download(name, digest, urls)
                 for name, digest, urls in ARCHIVES}
        files["type2-runtime.tar"] = from_git(RUNTIME_REPOSITORY, RUNTIME_REV, (), work)
        files["alpine-recipes.tar"] = from_git(APORTS_REPOSITORY, APORTS_REV, APORTS, work)
    files["README.txt"] = README.encode()
    files["SHA256SUMS"] = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                                  for name, data in sorted(files.items())).encode()
    pack(files, out)
    sys.stdout.write(f"{out} ({os.path.getsize(out):,} bytes)\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
