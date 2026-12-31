#!/usr/bin/env python3
"""
A player's machine for the packages' tests (ADR-0066): two synthetic games, the
mock EET mods on a local mirror, a project - and the verdict on what an install
left in the games.

    python tests/packages/world.py make DIR          # needs pytest (the fixtures' own)
    python tests/packages/world.py serve DIR         # the mirror, until killed
    python tests/packages/world.py verify DIR        # exit 1 and why, or what is installed

No game data: the folders are test_real_weidu.make_game's, the mods are
tests/data/eetmock's excerpts of the real ones, made installable as that test
makes them, plus one mod that asks a question. What must be installed is the
plan the command line resolves from the mock's logs, the one the real-weidu job
installs. WeiDU is not here: the package downloads its pinned one, as a player's
does.
"""
import argparse
import functools
import http.server
import io
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = os.path.dirname(HERE)
PORT = int(os.environ.get("IEMOD_WORLD_PORT", "8737"))
CHOSEN = "chosen.json"
# where krion64 places the mods its excerpt here lacks
PLACE = {"DlcMerger": "PRE EET BGEE MODS", "eefixpack": "PRE EET BGEE MODS"}
ANSWER = "42"
QUESTION = "Please enter the number of the inn's rooms:"
ASKER = f"""BACKUP ~asker/backup~
AUTHOR ~iemod-fetch test~
VERSION ~1~

BEGIN ~Asks one thing~
PRINT ~{QUESTION}~
ACTION_READLN rooms
<<<<<<<< .../rooms.txt
>>>>>>>>
COPY ~.../rooms.txt~ ~override/asker-answer.txt~
APPEND_OUTER ~override/asker-answer.txt~ ~%rooms%~
"""


def _steps(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return [(m[1].replace("\\", "/"), int(m[2])) for line in fh
                if (m := re.match(r"^~([^~]+)~\s+#\d+\s+#(\d+)", line))]


def _cache(data, chosen):
    """The community data as a refresh a minute ago left it: the tests' own
    excerpts, so the catalogue the wizard shows does not change under the test.
    krion64's excerpts name no component: the chosen ones are listed, as its
    real records list a mod's, by number: a made-up word is not in the mod, and
    the wizard says so (ADR-0096)."""
    mock, krion = (os.path.join(TESTS, "data", n) for n in ("eetmock", "krion"))
    shutil.copytree(krion, os.path.join(data, "krion64", "data"))
    records = os.path.join(data, "krion64", "data", "mods")
    known = {os.path.splitext(n)[0].lower(): n for n in os.listdir(records)}
    components = {}
    for tp2, number in chosen:
        components.setdefault(tp2.split("/")[0], set()).add((tp2, number))
    for order, (mod, found) in enumerate(components.items()):
        path = os.path.join(records, known.get(mod.lower(), f"{mod}.json"))
        record = {"t": mod, "c": PLACE.get(mod, "TACTICAL MODS"), "ord": 100 + order}
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                record = json.load(fh)
        record["co"] = [{"wf": mod, "wp": tp2.replace("/", "\\"), "wc": n, "n": f"#{n}"}
                        for tp2, n in sorted(found)]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
    shutil.copytree(os.path.join(mock, "rules"), os.path.join(data, "bws-ng", "data", "rules"))
    os.makedirs(os.path.join(data, "lcc-docs", "db"))
    with open(os.path.join(data, "lcc-docs", "db", "mods.json"), "w", encoding="utf-8") as fh:
        json.dump([{"tp2": m, "name": m, "categories": [], "games": ["BGEE", "BG2EE", "EET"],
                    "urls": []} for m in components], fh)
    with open(os.path.join(data, "sources.json"), "w", encoding="utf-8") as fh:
        json.dump({name: {"commit": "0" * 40, "date": "2026-01-01T00:00:00Z",
                          "checked_at": time.time()}
                   for name in ("lcc-docs", "bws-ng", "krion64")}, fh)
    return list(components)


def _write_log(path, rows):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("// Log of Currently Installed WeiDU Mods\n")
        fh.writelines(f"~{tp2}~ #0 #{number} // x\n" for tp2, number in rows)


def make(root):
    """The world in `root`."""
    sys.path[:0] = [TESTS, os.path.dirname(TESTS)]
    import test_real_weidu as real

    from iemod_fetch import cli
    os.makedirs(root)
    games = os.path.join(root, "games")
    for name in ("BGEE", "BG2EE"):
        real.make_game(os.path.join(games, name), name)
    os.makedirs(os.path.join(games, "BGEE", "movies"))      # SoD, merged: EET's own check
    open(os.path.join(games, "BGEE", "movies", "sodcin05.wbm"), "wb").close()

    plan = os.path.join(root, "resolved")
    out = io.StringIO()
    cli.main(["--check-only", "-m", real.MANIFEST,
              "-w", os.path.join(real.MOCK, "WeiDU.log") + ":EET",
              "-w", os.path.join(real.MOCK, "WeiDU-BGEE.log") + ":BGEE",
              "-t", real.MODS, "--order-catalogue", real.KRION, "--plan-order", plan,
              "--rules", os.path.join(real.MOCK, "rules"), "--resolve-conflicts",
              "--no-update-data", "--no-default-data"], stream=out)
    bgee = _steps(os.path.join(plan, "WeiDU-BGEE.log"))
    eet = [*_steps(os.path.join(plan, "WeiDU.log"))]
    eet.insert(len(eet) - 1, ("asker/asker.tp2", 0))         # EET_end stays last

    chosen = [*bgee, *eet]
    mods = _cache(os.path.join(root, "cache", "iemod-fetch", "data"), chosen)

    staged = os.path.join(root, "staged")
    os.makedirs(staged)
    real.stage_mods(staged)
    os.makedirs(os.path.join(staged, "asker"))
    with open(os.path.join(staged, "asker", "asker.tp2"), "w", encoding="utf-8") as fh:
        fh.write(ASKER)
    mirror = os.path.join(root, "mirror")
    for mod in mods:
        shutil.make_archive(os.path.join(mirror, mod), "zip", staged, mod)

    project = os.path.join(root, "project")
    os.makedirs(project)
    logs = os.path.join(root, "chosen")
    os.makedirs(logs)
    _write_log(os.path.join(logs, "WeiDU-BGEE.log"), bgee)
    _write_log(os.path.join(logs, "WeiDU.log"), eet)
    # selection.json by the command line's own writer, as test_m3_end_to_end
    cli.main(["-w", os.path.join(logs, "WeiDU-BGEE.log") + ":BGEE",
              "-w", os.path.join(logs, "WeiDU.log") + ":EET", "-m", real.MANIFEST,
              "--emit-selection", os.path.join(project, "selection.json"), "--check-only",
              "--no-update-data", "--no-default-data", "--no-discovery", "--no-gh-cli",
              "--no-git-credential", "-q"], stream=out)
    with open(os.path.join(project, "mods.json"), "w", encoding="utf-8") as fh:
        json.dump({"mods": [{"name": m, "tp2": m, "url": f"http://127.0.0.1:{PORT}/{m}.zip"}
                            for m in mods]}, fh)
    with open(os.path.join(project, "iemod-fetch.ini"), "w", encoding="utf-8") as fh:
        fh.write("[iemod-fetch]\nmanifest = mods.json\nallow_http = true\nretries = 1\n"
                 "no_update_data = true\nno_default_data = true\nno_discovery = true\n"
                 "no_gh_cli = true\nno_git_credential = true\nlanguage_preference = en_US\n"
                 f"bgee_dir = {os.path.join(root, 'games', 'BGEE')}\n"
                 f"bg2ee_dir = {os.path.join(root, 'games', 'BG2EE')}\n"
                 "[iemod-fetch-gui]\ngame = EET\n")
    with open(os.path.join(root, CHOSEN), "w", encoding="utf-8") as fh:
        json.dump(chosen, fh)
    os.makedirs(os.path.join(root, "home"))
    if not (bgee and eet and os.path.isfile(os.path.join(project, "selection.json"))):
        raise SystemExit("the mock's plan was not resolved:\n" + out.getvalue()[-3000:])


def serve(root):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                directory=os.path.join(root, "mirror"))
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler).serve_forever()


def backups(root, game):
    """The backups of `game` on this machine: beside it, or in the app's data."""
    data = os.path.dirname(os.path.realpath(os.path.join(root, "project")))
    return [os.path.join(where, name) for top in (os.path.join(root, "games"), data)
            for where, folders, _files in os.walk(top) for name in folders
            if re.fullmatch(rf"{game}-\d{{8}}T\d{{6}}.*", name)]


def verify(root):
    """What is wrong in the games, in words; [] when the plan is all there."""
    with open(os.path.join(root, CHOSEN), encoding="utf-8") as fh:
        chosen = {(tp2.lower(), n) for tp2, n in json.load(fh)}
    wrong, installed = [], set()
    for game, name in (("BGEE", "WeiDU-BGEE.log"), ("BG2EE", "WeiDU.log")):
        got, want = (([(tp2.lower(), n) for tp2, n in _steps(path)] if os.path.isfile(path)
                      else []) for path in (os.path.join(root, "games", game, "WeiDU.log"),
                                            os.path.join(root, "project", "install-plan", name)))
        print(f"{game}: {len(got)} component(s) installed, {len(want)} planned")
        if got != want or not want:
            wrong.append(f"{game}: installed {got}, planned {want}")
        installed |= set(got)
    if installed != chosen:
        wrong.append(f"chosen and not installed: {sorted(chosen - installed)}; "
                     f"installed and not chosen: {sorted(installed - chosen)}")
    for game in ("BGEE", "BG2EE"):
        # looked for from here, the program closed: a backup kept in a sandbox's own
        # memory is gone with it, whatever its page said
        if not backups(root, game):
            wrong.append(f"{game}: no backup of it is left on this machine")
    override = os.path.join(root, "games", "BG2EE", "override")
    flags = [n for n in os.listdir(override) if n.lower() == "eet.flag"]
    if not flags:
        wrong.append("BG2EE: no override/EET.flag, so EET's core did not run")
    answer = os.path.join(override, "asker-answer.txt")
    said = ""
    if os.path.isfile(answer):
        with open(answer, encoding="utf-8") as fh:
            said = fh.read().strip()
    if said != ANSWER:
        wrong.append(f"the answer typed in the wizard ({ANSWER}) reached WeiDU as {said!r}")
    return wrong


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("what", choices=("make", "serve", "verify"))
    parser.add_argument("root")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    if args.what == "verify":
        wrong = verify(root)
        print("\n".join(f"WRONG: {w}" for w in wrong) or "VERIFIED: the plan is installed")
        return 1 if wrong else 0
    make(root) if args.what == "make" else serve(root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
