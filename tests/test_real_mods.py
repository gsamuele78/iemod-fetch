"""
tools/real_mods.py (ADR-0094): the real mods against the real WeiDU, with no
game. Its verdicts, its census, its manners with the sites, what it keeps -
and what it never keeps - checked here with a WeiDU written for the test,
which skips a component as WeiDU 251 does (tools/real_mods.py's docstring).
"""
import importlib.util
import json
import os
import stat
import sys

import pytest

from iemod_fetch.results import Words
from iemod_fetch.tp2 import Tp2Component

HERE = os.path.dirname(__file__)
_SPEC = importlib.util.spec_from_file_location(
    "real_mods", os.path.join(HERE, os.pardir, "tools", "real_mods.py"))
rm = importlib.util.module_from_spec(_SPEC)
sys.modules["real_mods"] = rm               # dataclasses look their module up
_SPEC.loader.exec_module(rm)

SECRET = "TP2-TEXT-NEVER-KEPT-7f3a"         # in the mod's tp2 and WeiDU's output


# ------------------------------------------------------------- WeiDU's word
@pytest.mark.parametrize("output, verdict", [
    ("Installing [Bigger party]\nSKIPPING: [Bigger party]\nIt needs BG2:EE\n", rm.REFUSED),
    ("SKIPPING: [Bigger party]\n", rm.REFUSED),
    ("Installing [Bigger party]\nSUCCESSFULLY INSTALLED      Bigger party\n", rm.ACCEPTED),
    ("Installing [Bigger party]\nINSTALLED WITH WARNINGS     Bigger party\n", rm.ACCEPTED),
    (("Installing [Bigger party]\nERROR: [x.itm] not found\n"
      "NOT INSTALLED DUE TO ERRORS Bigger party\n"), rm.ACCEPTED_THEN_ERROR),
    ("Installing [Bigger party]\nERROR: cannot open chitin.key\n", rm.ACCEPTED_THEN_ERROR),
    ("PARSE ERROR at line 12 column 3-9\n", rm.NOT_TRIED),
    ("ERROR: no language 0\n", rm.NOT_TRIED),
    ("", rm.NOT_TRIED),
])
def test_what_weidu_did_is_read_from_its_output(output, verdict):
    """Only the condition counts: an error after it, with no game files, is
    "accepted, then an error"; one before it is "not tried" - never a mod
    "broken" or "working"."""
    said, why = rm.weidu_verdict(output)
    assert said == verdict
    assert "broken" not in why and "works" not in why


def test_weidu_speaking_the_mods_language_is_read_too():
    words = Words().with_tra(["@-1016 = ~Installazione~"])
    assert rm.weidu_verdict("Installazione [Party]\nERRORE\n", words)[0] == rm.ACCEPTED_THEN_ERROR
    assert rm.weidu_verdict("Installazione [Party]\n")[0] == rm.NOT_TRIED   # English only


def test_a_call_that_does_not_end_is_not_tried():
    assert rm.weidu_verdict("Installing [x]\n", timed_out=True)[0] == rm.NOT_TRIED


# ------------------------------------------------------------- our word
def test_our_verdict_is_the_programs_own_check():
    bg2 = Tp2Component(number=0, games=["BG2EE", "EET"])
    assert rm.our_verdict(bg2, "BGEE")[0] == rm.REFUSED
    assert rm.our_verdict(bg2, "EET")[0] == rm.ACCEPTED
    needs = Tp2Component(number=1, requires=[("eet", 0)])
    assert rm.our_verdict(needs, "EET")[0] == rm.REFUSED
    assert rm.our_verdict(needs, "EET", [("eet", 0)])[0] == rm.ACCEPTED
    unread = Tp2Component(number=2, unread=1)
    assert rm.our_verdict(unread, "BGEE")[0] == rm.DECIDES


@pytest.mark.parametrize("ours, theirs, said", [
    (rm.REFUSED, rm.REFUSED, "same"),
    (rm.ACCEPTED, rm.ACCEPTED_THEN_ERROR, "same"),
    (rm.ACCEPTED, rm.REFUSED, "differs"),
    (rm.REFUSED, rm.ACCEPTED, "differs"),
    (rm.ACCEPTED, rm.NOT_TRIED, None),          # nothing can be said
    (rm.DECIDES, rm.REFUSED, None),             # ours leaves it to WeiDU
])
def test_ours_and_weidus_are_compared_by_the_condition_alone(ours, theirs, said):
    assert rm.agree(ours, theirs) == said


# ------------------------------------------------------------- groups, games, hosts
def test_a_mods_group_is_the_same_every_week_and_every_group_is_used():
    names = [f"mod{n}" for n in range(500)]
    first = [rm.group_of(n, 14) for n in names]
    assert first == [rm.group_of(n, 14) for n in names]
    assert set(first) == set(range(14))
    assert rm.group_of("Stratagems", 14) == rm.group_of("stratagems", 14)


@pytest.mark.parametrize("games, kind", [
    (("BGEE",), "EE"), (("EET", "BG2"), "EE"), (("SoD",), "EE"),
    (("IWDEE",), "IWDEE/PSTEE only"), (("BG2", "Tutu"), "classic only"), ((), "no game said"),
])
def test_what_a_mod_is_for(games, kind):
    assert rm.games_kind(games) == kind


@pytest.mark.parametrize("url, never", [
    ("https://www.gibberlings3.net/forums/topic/1-x/", True),
    ("https://www.gibberlings3.net/files/file/702-a-mod/", True),
    ("https://www.nexusmods.com/baldursgate2ee/mods/9", True),
    ("https://www.shsforums.net/files/file/1/", True),
    ("https://github.com/Gibberlings3/SwordCoastStratagems/releases", False),
    ("https://downloads.weaselmods.net/download/x/", False),
])
def test_the_hosts_never_read(url, never):
    assert rm.never_read(url) is never


# ------------------------------------------------------------- manners
class Resp:
    def __init__(self, body=b"", headers=None):
        self.body, self.headers = body, headers or {}

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Client:
    def __init__(self, robots=None):
        self.robots, self.asked = robots or {}, []

    def open(self, url, **kw):
        self.asked.append(url)
        host = url.split("/")[2]
        if url.endswith("/robots.txt") and host in self.robots:
            return Resp(self.robots[host].encode())
        raise OSError("no")


def test_one_host_is_asked_with_a_pause_between_two_asks():
    now = [0.0]
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds
    polite = rm.Polite(Client(), pause=1.0, clock=lambda: now[0], sleep=sleep)
    polite.wait("https://a.example/1")
    polite.wait("https://a.example/2")              # at once: waits the pause
    polite.wait("https://b.example/1")              # another host: no wait
    assert slept == [1.0]


def test_robots_txt_is_read_and_a_refusing_host_is_not_asked_again():
    client = Client({"mods.example": "User-agent: *\nDisallow: /private/\n"})
    polite = rm.Polite(client, pause=0)
    assert polite.may("https://mods.example/files/m.zip") == ""
    assert "robots.txt" in polite.may("https://mods.example/private/m.zip")
    assert client.asked.count("https://mods.example/robots.txt") == 1    # read once
    polite.refused_by("https://other.example/x", 429)
    assert "refused" in polite.may("https://other.example/y")
    assert "never read" in polite.may("https://www.nexusmods.com/x")


# ------------------------------------------------------------- the census
class Entry:
    def __init__(self, tp2, games=("BGEE",), urls=("https://github.com/o/r",), github="o/r"):
        self.tp2, self.name, self.games, self.urls, self.github = tp2, tp2, games, urls, github


def test_every_mod_has_a_line_and_the_ones_not_tried_say_why():
    entries = [Entry("ok"), Entry("old", games=("BG2",)), Entry("iwd", games=("IWDEE",)),
               Entry("nolink", urls=(), github=None),
               Entry("nexus", urls=("https://www.nexusmods.com/x",), github=None),
               Entry("broken")]

    def resolve(entry):
        if entry.tp2 == "broken":
            raise RuntimeError("no release\nsecond line")
        return f"https://github.com/o/r/releases/download/v1/{entry.tp2}.zip", "v1", "o/r"
    lines = rm.census(entries, resolve, lambda url: 1234, rm.Polite(Client(), pause=0))
    by = {line.mod: line for line in lines}
    assert len(lines) == len(entries)
    assert by["ok"].size == 1234 and not by["ok"].why and by["ok"].version == "v1"
    assert "classic" in by["old"].why and "IWDEE" in by["iwd"].why
    assert "no link" in by["nolink"].why and "never reads" in by["nexus"].why
    assert by["broken"].why == "not resolved: no release"
    said = "\n".join(rm.counted(lines, ["ok"]))
    assert "for the EE games: 5 (1 to try, 1 tried)" in said
    assert "the rest: 1 (1 classic only)" in said


# ------------------------------------------------------------- the trial
FAKE_WEIDU = r'''#!{python}
import os, re, sys
args = sys.argv[1:]
if os.environ.get("GITHUB_TOKEN"):
    print("TOKEN SEEN " + os.environ["GITHUB_TOKEN"])
tp2 = args[-1] if "--list-components" not in args else args[args.index("--list-components") + 1]
text = open(tp2).read()
comps = re.findall(r"BEGIN ~([^~]+)~\s*(?:REQUIRE_PREDICATE GAME_IS ~(\w+)~ ~[^~]*~)?", text)
if "--list-components" in args:
    for n, (name, _g) in enumerate(comps):
        print("~%s~ #0 #%d // %s" % (tp2.upper(), n, name))
    sys.exit(0)
n = int(args[args.index("--force-install") + 1])
name, game = comps[n]
print("{secret} line of the mod")
print("Installing [%s]" % name)
here = "bg2ee" if os.path.exists("override/oh6000.are") else "bgee"
if os.path.exists("override/EET.flag"):
    here = "eet"
if game and game.lower() != here and not ({lie} and n == 1):
    print("SKIPPING: [%s]" % name)
    sys.exit(0)
open("override/written-by-%d" % n, "w").write("x")
open("dialog.tlk", "ab").write(b"changed")
if "--keep" in text:
    with open("WeiDU.log", "a") as fh:
        fh.write("~%s~ #0 #%d // %s\n" % (tp2.upper(), n, name))
    print("SUCCESSFULLY INSTALLED      %s" % name)
else:
    print("ERROR: no game files")
    print("NOT INSTALLED DUE TO ERRORS %s" % name)
'''

TP2 = f"""// {SECRET}
BACKUP ~mymod/backup~
AUTHOR ~someone~
LANGUAGE ~English~ ~english~ ~mymod/tra/english/setup.tra~
BEGIN ~Anywhere~
BEGIN ~Only on BG2:EE~
REQUIRE_PREDICATE GAME_IS ~bg2ee~ ~Needs BG2:EE~
BEGIN ~Only on EET~
REQUIRE_PREDICATE GAME_IS ~eet~ ~Needs EET~
"""


def fake_weidu(tmp_path, lie=False):
    path = tmp_path / "weidu"
    path.write_text(FAKE_WEIDU.replace("{python}", sys.executable)
                    .replace("{secret}", SECRET).replace("{lie}", str(lie)))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def mod_tree(root, tp2=TP2):
    (root / "mymod" / "tra" / "english").mkdir(parents=True)
    (root / "mymod" / "mymod.tp2").write_text(tp2)
    (root / "mymod" / "tra" / "english" / "setup.tra").write_text("@1 = ~x~\n")
    return str(root)


def test_each_component_alone_on_each_game_agrees_with_weidu(tmp_path):
    mod = mod_tree(tmp_path / "mod")
    result = rm.try_mod(fake_weidu(tmp_path), mod, str(tmp_path / "scratch"),
                        rm.ModResult(mod="mymod"))
    assert result.components == 3 and result.calls == 1 + 3 * 3
    assert result.differ == [], result.differ
    assert result.verdicts["BGEE: refused"] == 2
    assert result.verdicts["BG2EE: " + rm.ACCEPTED_THEN_ERROR] == 2
    assert result.verdicts["EET: " + rm.ACCEPTED_THEN_ERROR] == 2


def test_a_difference_is_named_by_number_in_our_words(tmp_path):
    mod = mod_tree(tmp_path / "mod")
    result = rm.try_mod(fake_weidu(tmp_path, lie=True), mod, str(tmp_path / "scratch"),
                        rm.ModResult(mod="mymod"))
    differ = {(d["component"], d["game"]) for d in result.differ}
    assert differ == {(1, "BGEE"), (1, "EET")}         # WeiDU accepted, ours refused
    assert all(SECRET not in json.dumps(d) for d in result.differ)


def test_each_run_starts_from_the_folder_as_it_was(tmp_path):
    """What a run added or changed is put back before the next: one
    component's install never decides another's verdict."""
    root = tmp_path / "g"
    root.mkdir()
    rm.make_game(str(root), "BGEE")
    (root / "keep.txt").write_text("mine")
    pristine = tmp_path / "p"
    import shutil
    shutil.copytree(root, pristine)
    before = rm.snapshot(str(root))
    (root / "override" / "new.itm").write_text("added")
    (root / "keep.txt").write_text("changed by a run, longer")
    (root / "newdir" / "deep").mkdir(parents=True)
    rm.restore(str(root), str(pristine), before)
    assert rm.snapshot(str(root)).keys() == before.keys()
    assert (root / "keep.txt").read_text() == "mine"
    assert not (root / "newdir").exists()


def test_nothing_of_the_mod_is_kept_and_weidu_never_sees_a_token(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_secret_token")
    mod = mod_tree(tmp_path / "mod")
    result = rm.try_mod(fake_weidu(tmp_path), mod, str(tmp_path / "scratch"),
                        rm.ModResult(mod="mymod"))
    kept = json.dumps(result.to_json())
    assert SECRET not in kept and "TOKEN SEEN" not in kept
    output, _late = rm.weidu_run(fake_weidu(tmp_path), mod,
                                 ["--force-install", "0", "mymod/mymod.tp2"])
    assert "ghs_secret_token" not in output             # an empty environment
    assert not os.path.exists(tmp_path / "scratch" / "BGEE")   # thrown away
    text = rm.summary([dict(result.to_json(), status="tried")])
    assert SECRET not in text and "Tried 1 of 1" in text


def test_the_same_version_tried_by_the_same_code_is_not_tried_again():
    cache = {"mymod": {"mod": "mymod", "version": "v1", "judge": "abc", "status": "tried"}}
    assert rm.cached(cache, {"mod": "MyMod", "version": "v1"}, "abc")
    assert rm.cached(cache, {"mod": "mymod", "version": "v2"}, "abc") is None
    assert rm.cached(cache, {"mod": "mymod", "version": "v1"}, "new") is None


def test_the_judges_version_follows_our_code(tmp_path):
    for rel in rm.JUDGE:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("a")
    first = rm.judge_version(str(tmp_path))
    (tmp_path / "iemod_fetch" / "simulate.py").write_text("b")
    assert rm.judge_version(str(tmp_path)) != first


# ------------------------------------------------------------- the plans
def test_a_plan_is_tried_in_its_order_with_what_weidu_installed_by_then(tmp_path):
    """Our verdict for a component that needs another is taken with what
    WeiDU's own WeiDU.log holds: one that failed with no game files does not
    make every later one "different"."""
    tp2 = TP2 + "// --keep\nBEGIN ~Needs the first~\nREQUIRE_COMPONENT ~mymod/mymod.tp2~ ~0~ ~Needs 0~\n"
    mod = mod_tree(tmp_path / "mod", tp2)
    plan = {"name": "X", "steps": [{"game": "BG2EE", "tp2": "mymod/mymod.tp2",
                                    "components": [0, 1, 3]},
                                   {"game": "BGEE", "tp2": "missing/missing.tp2",
                                    "components": [0]}]}
    got = rm.try_plan(fake_weidu(tmp_path), plan, {"mymod": mod}, str(tmp_path / "s"))
    assert got["steps"] == 4 and got["differ"] == [], got
    assert got["same"] == 3                    # 3 needs 0, which WeiDU.log holds
    assert [d["tp2"] for d in got["not_tried"]][-1] == "missing/missing.tp2"
    assert "could not be had" in got["not_tried"][-1]["why"]


def test_the_summary_counts_names_what_was_not_tried_and_says_what_it_is_not():
    results = [{"mod": "a", "status": "tried", "calls": 4, "seconds": 2.0,
                "verdicts": {"BGEE: refused": 1},
                "differ": [{"tp2": "a/a.tp2", "component": 3, "game": "EET",
                            "ours": "refused", "weidu": "accepted", "why": "needs game BG2EE"}]},
               {"mod": "b", "status": "not tried", "why": "not downloaded: HTTP 404"},
               {"plan": "A", "steps": 2, "same": 1, "differ": [],
                "not_tried": [{"tp2": "x/x.tp2", "component": 0, "game": "EET", "why": "no"}]}]
    text = rm.summary(results)
    assert "Tried 1 of 2 mods" in text and "0.50 s each" in text
    assert "a a/a.tp2 #3 on EET: ours refused, WeiDU accepted" in text
    assert "not tried: b: not downloaded: HTTP 404" in text
    assert "### Plan A: 2 steps, 1 the same" in text
    assert "not the mod" in text and "IEX and EEex are not started" in text


def test_a_plan_may_name_a_mod_by_its_folder_alone(tmp_path):
    """The plans' lists name some mods by folder (`hiddengameplayoptions`):
    the mod's own tp2 is found in it, setup- or not."""
    root = tmp_path / "g"
    (root / "hiddengameplayoptions").mkdir(parents=True)
    (root / "hiddengameplayoptions" / "HiddenGameplayOptions.tp2").write_text("x")
    (root / "eefixpack").mkdir()
    (root / "eefixpack" / "setup-eefixpack.tp2").write_text("x")
    assert rm.locate_tp2(str(root), "hiddengameplayoptions").endswith("HiddenGameplayOptions.tp2")
    assert rm.locate_tp2(str(root), "EEFixpack").endswith("setup-eefixpack.tp2")
    assert rm.locate_tp2(str(root), "eefixpack/setup-eefixpack.tp2").endswith("setup-eefixpack.tp2")
    assert rm.locate_tp2(str(root), "missing") is None


def test_the_plans_file_is_a_list_of_mods_and_reads():
    with open(os.path.join(HERE, os.pardir, "tools", "real_mods_plans.json"), encoding="utf-8") as fh:
        plans = json.load(fh)
    assert [p["name"] for p in plans] == ["A", "B", "C1", "C2"]
    steps = [s for p in plans for s in rm.plan_steps(p)]
    assert all(game in rm.GAMES for game, _tp2, _n, _lang in steps)
    for plan in plans[:2]:                      # EET's core first among A's and B's EET steps
        eet = [tp2.split("/")[0].lower() for game, tp2, _n, _l in rm.plan_steps(plan)
               if game == "EET"]
        assert eet[0] == "eet"
    # C as its preset gives it: 80 and 87 components, each in its language
    counts = {p["name"]: len(rm.plan_steps(p)) for p in plans}
    assert counts["C1"] == 80 and counts["C2"] == 87
    assert ("BGEE", "DlcMerger/DlcMerger.tp2", 1, 6) in rm.plan_steps(plans[2])


def test_a_plan_step_is_run_in_its_language(tmp_path):
    seen = []

    def run(weidu, cwd, args, timeout=60):
        seen.append(args[args.index("--language") + 1])
        return "SKIPPING: [x]\n", False
    mod = mod_tree(tmp_path / "mod")
    plan = {"name": "L", "steps": [{"game": "BGEE", "tp2": "mymod/mymod.tp2",
                                    "components": [0], "language": 6},
                                   {"game": "BGEE", "tp2": "mymod/mymod.tp2", "components": [1]}]}
    rm.try_plan("weidu", plan, {"mymod": mod}, str(tmp_path / "s"), run=run)
    assert seen == ["6", "0"]


# ------------------------------------------- the coordinator's review of the workflow
def artifact(name, run, branch="main", expired=False, created="2026-12-30T01:00:00Z"):
    return {"name": name, "expired": expired, "created_at": created,
            "workflow_run": {"id": run, "head_branch": branch}}


def test_the_groups_cache_is_found_by_its_name_not_by_the_last_run():
    """1: the last successful run tried two other groups - its artifact of
    this group was a week older, or none. The newest unexpired one of this
    group's name, from main, whatever the rest of its run did."""
    listing = {"artifacts": [
        artifact("real-mods-cache-3", 10, created="2026-12-23T01:00:00Z"),
        artifact("real-mods-cache-3", 30, created="2026-12-30T01:00:00Z", expired=True),
        artifact("real-mods-cache-3", 20, created="2026-12-29T01:00:00Z", branch="wip/x"),
        artifact("real-mods-cache-3", 25, created="2026-12-28T01:00:00Z"),
        artifact("real-mods-cache-4", 40, created="2026-12-30T02:00:00Z")]}
    assert rm.pick_cache(listing, 3) == 25
    assert rm.pick_cache(listing, 5) is None
    assert rm.pick_cache({"artifacts": []}, 3) is None


def test_weidu_runs_as_another_user_with_no_network(monkeypatch):
    """3: an empty environment is not enough against a hostile tp2 - on the
    runner the job's user has sudo and can read the job's files. WeiDU runs as
    a user without them, in a network namespace with no network, PATH minimal,
    and what it creates stays writable for the job to put back."""
    seen = {}

    def fake_run(command, **kw):
        seen["command"], seen["env"] = command, kw.get("env")

        class P:
            stdout = b"SKIPPING: [x]\n"
        return P()
    monkeypatch.setattr(rm.subprocess, "run", fake_run)
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_x")
    output, late = rm.weidu_run("/opt/weidu/weidu", "/srv/real-mods/BGEE",
                                ["--force-install", "0", "m/m.tp2"], isolate="realmods")
    command = seen["command"]
    assert command[:4] == ["sudo", "-n", "unshare", "--net"]
    assert "setpriv" in command and "--reuid=realmods" in command and "--clear-groups" in command
    assert "umask 000" in " ".join(command)
    assert command[-4:] == ["/opt/weidu/weidu", "--force-install", "0", "m/m.tp2"]
    assert "ghs_x" not in " ".join(command) and "GITHUB_TOKEN" not in (seen["env"] or {})
    assert output == "SKIPPING: [x]\n" and not late


def test_what_third_parties_name_is_escaped_in_the_summary():
    """3: mods' names and their tp2s come from third parties; the summary is
    markdown rendered by GitHub."""
    results = [{"mod": "<img src=x onerror=alert(1)>|**bold**", "status": "not tried",
                "why": "not downloaded: " + "x" * 500},
               {"mod": "m", "status": "tried", "differ": [
                   {"tp2": "a/[link](http://evil)", "component": 1, "game": "EET",
                    "ours": "refused", "weidu": "accepted", "why": "`code` <b>"}]}]
    text = rm.summary(results)
    import re
    assert not re.search(r"(?<!\\)[<>]", text)        # no tag GitHub would render
    assert "\\<img" in text and not re.search(r"(?<!\\)\[link\]\(", text)
    assert "\\|" in text and "\\*\\*bold" in text
    assert max(len(line) for line in text.splitlines()) < 400


def test_bggo_is_left_out_waiting_for_the_owner():
    """BGGO: left out of everything, by name, counted as not tried."""
    lines = rm.census([Entry("BGGO"), Entry("ok")], lambda e: ("https://x/y.zip", "v1", "o/r"),
                      lambda url: 1, rm.Polite(Client(), pause=0))
    by = {line.mod: line for line in lines}
    assert "waiting for the owner" in by["BGGO"].why and not by["ok"].why
    plan = {"name": "B", "steps": [{"game": "EET", "tp2": "bggo/bggo.tp2", "components": [0]}]}
    got = rm.try_plan("weidu", plan, {}, "/nonexistent", run=lambda *a, **k: ("", False))
    assert got["not_tried"] == [{"tp2": "bggo/bggo.tp2", "component": 0, "game": "EET",
                                 "why": "left out, waiting for the owner"}]
