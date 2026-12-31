"""
Which version of the wizard last used a project, and how its games were then
(ADR-0098): what the wizard says when it opens one with choices in it.

    <project>/wizard-state.json
    {"schema_version": 1, "version": "4.6.0", "patches": {"EET": "2.7"}}

A file of its own: the ini is the player's, and writing it drops its comments;
an older version reads none of this. One that is missing or cannot be read is
one that says nothing: the worst it costs is a question more.
"""
import contextlib
import hashlib
import json
import os
from typing import Any

from .atomic import write_text

FILE = "wizard-state.json"
SCHEMA_VERSION = 1
_MOST = 64 * 1024


def load(project: str) -> dict[str, Any]:
    """{"version": str or None, "patches": {game: patch}}."""
    out: dict[str, Any] = {"version": None, "patches": {}}
    try:
        with open(os.path.join(project, FILE), "rb") as fh:
            data = json.loads(fh.read(_MOST).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return out
    if not isinstance(data, dict):
        return out
    version, patches = data.get("version"), data.get("patches")
    if isinstance(version, str) and version.isprintable() and len(version) <= 40:
        out["version"] = version
    if isinstance(patches, dict):
        out["patches"] = {game: patch for game, patch in patches.items()
                          if isinstance(patch, str) and patch.isprintable() and len(patch) <= 10}
    return out


def save(project: str, version: str | None, patches: dict[str, str]) -> None:
    write_text(os.path.join(project, FILE), json.dumps(
        {"schema_version": SCHEMA_VERSION, "version": version, "patches": patches},
        indent=2) + "\n")


def hold(project: str, folder: str) -> Any:
    """Hold `project` as open in this window, by a lock in `folder` (this
    program's own, not the project's): an object to release, or None when
    another window has it. Where no lock can be made nothing is known, and it
    is as if there were no other."""
    from filelock import FileLock, Timeout        # about 40 ms, as in datasync
    name = hashlib.sha256(os.path.normcase(os.path.realpath(project)).encode(
        "utf-8", "surrogatepass")).hexdigest()[:24]
    with contextlib.suppress(OSError):
        os.makedirs(folder, exist_ok=True)
    lock = FileLock(os.path.join(folder, f"{name}.lock"), thread_local=False)     # a worker's too
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return None
    except (OSError, NotImplementedError):
        return contextlib.nullcontext()
    return lock
