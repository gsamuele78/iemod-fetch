#!/usr/bin/env python3
"""
Read a player's diagnostic report, and plan its install again (ADR-0089).

    report_replay.py REPORT.zip [--data DIR]

Says the versions, how the run ended and which components failed, then plans
the same selection with this checkout and the community data in DIR, and
compares the order with the one the player had: the same, or where it differs.
Nothing is installed or downloaded, and no mod is needed.

The zip is a stranger's file. Only the names below are read, each up to a limit;
nothing is unpacked where it says, and nothing in it is run. The files that go
to the planner are data it already reads, written under names of our own.
What is printed is one line at a time, letters and signs only, in a code block.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from iemod_fetch import api, resume  # noqa: E402
from iemod_fetch.errors import ModFetchError  # noqa: E402

MIB = 1024 * 1024
ENTRIES, EACH = 64, 4 * MIB
PROJECT = ("selection.json", "decisions.json", "install-order.txt")
PLANNED = ("plan/WeiDU-BGEE.log", "plan/WeiDU.log")
WANTED = ("manifest.json", "plan/run.json", "plan/results.json", *PROJECT, *PLANNED)
SHOWN = 20
_ODD = re.compile(r"[^\w .,:;#/\\()+'&!?=@~-]|`", re.ASCII)


class NotAReport(Exception):
    """The file is not a diagnostic report, or not one this reads."""


def read(path: str) -> dict[str, str]:
    """{name: text} of the files of WANTED the zip has."""
    found: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > ENTRIES:
                raise NotAReport(f"{len(infos)} files: a report has fewer")
            for info in infos:
                if info.filename not in WANTED:
                    continue
                if info.filename in found or info.flag_bits & 1:
                    raise NotAReport(f"{info.filename}: twice, or encrypted")
                with archive.open(info) as fh:          # what it unpacks to, not what it says
                    data = fh.read(EACH + 1)
                if len(data) > EACH:
                    raise NotAReport(f"{info.filename}: over {EACH // MIB} MiB")
                found[info.filename] = data.decode("utf-8", "replace")
    except (zipfile.BadZipFile, OSError, EOFError, NotImplementedError, RuntimeError,
            ValueError) as exc:
        raise NotAReport(f"not a zip that can be read: {type(exc).__name__}") from exc
    except Exception as exc:                            # zlib.error, lzma.LZMAError
        if isinstance(exc, NotAReport):
            raise
        raise NotAReport(f"damaged: {type(exc).__name__}") from exc
    if "manifest.json" not in found:
        raise NotAReport("no manifest.json: not made by Save diagnostic report...")
    return found


def said(value: object, most: int = 160) -> str:
    """A stranger's words on one line, without what a page or a terminal obeys."""
    return _ODD.sub("?", " ".join(str(value)[:most * 2].split()))[:most]


def _json(text: str | None) -> dict:
    try:
        data = json.loads(text or "")
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def summary(found: dict[str, str]) -> list[str]:
    versions = _json(found["manifest.json"]).get("versions")
    lines = [f"{said(name, 30)}: {said(value)}" for name, value in list(versions.items())[:12]] \
        if isinstance(versions, dict) else ["no versions recorded"]
    run = _json(found.get("plan/run.json"))
    lines.append(f"run: {said(run.get('state', 'not recorded'), 30)}, "
                 f"exit {said(run.get('returncode'), 10)}")
    components = _json(found.get("plan/results.json")).get("components")
    components = [c for c in components if isinstance(c, dict)] \
        if isinstance(components, list) else []
    tally: dict[str, int] = {}
    others = False
    for item in components:
        status = said(item.get("status"), 40)
        if status in tally or len(tally) < 12:         # ours are six
            tally[status] = tally.get(status, 0) + 1
        else:
            others = True
    lines.append("components: " + (", ".join(f"{n} {status}" for status, n in sorted(
        tally.items())) or "none recorded") + (", and others" if others else ""))
    failed = [c for c in components if c.get("status") == "not installed (errors)"]
    for item in failed[:SHOWN]:
        lines.append(f"failed: {said(item.get('tp2'), 80)} #{said(item.get('component'), 8)} "
                     f"{said(item.get('name', ''), 80)}")
        errors = item.get("errors")
        lines += [f"  {said(line)}" for line in (errors if isinstance(errors, list) else [])[:4]]
    return lines


def _order(text: str) -> list[tuple[str, int]]:
    return [(path, number) for (path, _language, number), _line in resume.components(text)]


def compare(before: list[tuple[str, int]], now: list[tuple[str, int]]) -> list[str]:
    """The player's order against today's."""
    if before == now:
        return [f"the same order, {len(now)} component(s)"]
    out = [f"not the same: {len(before)} component(s) then, {len(now)} now"]
    had, has = set(before), set(now)
    for word, these in (("only then", [k for k in before if k not in has]),
                        ("only now", [k for k in now if k not in had])):
        out += [f"{word}: {said(path, 80)} #{number}" for path, number in these[:SHOWN]]
    first = next((n for n, pair in enumerate(zip(before, now, strict=False))
                  if pair[0] != pair[1]), None)
    if first is not None:
        then, today = before[first], now[first]
        out.append(f"first difference at {first + 1}: {said(then[0], 80)} #{then[1]} then, "
                   f"{said(today[0], 80)} #{today[1]} now")
    return out


def replay(found: dict[str, str], data: str | None, **plan) -> list[str]:
    """The selection planned again; `plan` goes to api.write_install_plan."""
    if "selection.json" not in found or not any(name in found for name in PLANNED):
        return ["no selection and plan in the report: nothing to plan again"]
    with tempfile.TemporaryDirectory() as folder:
        for name in PROJECT:
            if name in found:
                with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                    fh.write(found[name])
        try:
            installs = api.load_selection(os.path.join(folder, "selection.json")).installs
            game = "EET" if len(installs) == 2 else installs[0].game
            chosen = [(c.tp2, c.component) for install in installs for c in install.components]
            done = api.write_install_plan(game, chosen, folder=folder, data_dir=data,
                                          target=os.path.join(folder, "Mods"), **plan)
            now = {os.path.basename(path): pathlib.Path(path).read_text(encoding="utf-8")
                   for path in done["logs"]}
            orders = [(name.removeprefix("plan/"), _order(found.get(name, "")),
                       _order(now.get(name.removeprefix("plan/"), "")))
                      for name in PLANNED
                      if name in found or name.removeprefix("plan/") in now]
        except (ModFetchError, OSError, ValueError, RecursionError) as exc:
            return [f"could not be planned again: {said(exc, 300)}"]
    lines = [f"{short}: {line}" for short, then, today in orders
             for line in compare(then, today)]
    return [*lines, ("the mods were not here: what only their own files say (their rules, "
                     "languages) is not in today's order")]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Read a diagnostic report and plan it again.")
    parser.add_argument("report")
    parser.add_argument("--data", help="the community data's folder (IEMOD_DATA_DIR)")
    args = parser.parse_args(argv)
    try:
        found = read(args.report)
    except NotAReport as exc:
        # not a failure of this program: GitHub would write to the player that
        # their report "failed"
        print(f"not read: {said(exc)}")
        return 0
    print("\n".join(["```text", *summary(found), "", "planned again:",
                     *replay(found, args.data), "```"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
