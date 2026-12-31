"""
tools/real_mods.py (ADR-0094): the real mods against the real WeiDU, with no
game, each mod in a container thrown away after it. Its verdicts, its census,
its manners with the sites, the cache it trusts, what it keeps - and what a
hostile mod can do to it - checked with a WeiDU written for the test, which
skips a component as WeiDU 251 does; the box itself in a real container
where Docker runs.

Linux only, the whole file: tools/real_mods.py is the tool of one workflow,
run on the Linux runner, in Docker - prctl, process groups, #! scripts and
Docker's box are Linux's. The program itself does not use it; what it uses of
the program (the simulator, the tp2 and tra readers) is tested by their own
files on every system.
"""
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

if sys.platform != "linux":
    pytest.skip("tools/real_mods.py runs on the Linux runner, in Docker: Linux only",
                allow_module_level=True)

from iemod_fetch.results import Words  # noqa: E402
from iemod_fetch.tp2 import Tp2Component  # noqa: E402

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
    ("Skipping [Bigger party] because it fails its requirements.\n", rm.REQUIREMENTS),
    ("Installing [Bigger party]\nSUCCESSFULLY INSTALLED      Bigger party\n", rm.ACCEPTED),
    ("Installing [Bigger party]\nINSTALLED WITH WARNINGS     Bigger party\n", rm.ACCEPTED),
    (("Installing [Bigger party]\nERROR: [x.itm] not found\n"
      "NOT INSTALLED DUE TO ERRORS Bigger party\n"), rm.ACCEPTED_THEN_ERROR),
    (("Installing [Merge DLC]\nABORT: no DLC to merge\n"
      "Automatically Skipping [Merge DLC] because it was aborted.\n"), rm.ABORTED),
    ("PARSE ERROR at line 12 column 3-9\n", rm.NOT_TRIED),
    ("ERROR: no language 0\n", rm.NOT_TRIED),
    ("", rm.NOT_TRIED),
])
def test_what_weidu_did_is_read_from_its_output(output, verdict):
    """Only the condition counts: an error after it, with no game files, is
    "accepted, then an error"; one before it "not tried"; an ABORT the mod's
    own refusal (DlcMerger #1); "fails its requirements" a verdict of its own."""
    said, why = rm.weidu_verdict(output)
    assert said == verdict
    assert "broken" not in why and "works" not in why


def test_weidu_speaking_the_mods_language_is_read_too():
    words = Words().with_tra(["@-1016 = ~Installazione~"])
    assert rm.weidu_verdict("Installazione [Party]\nERRORE\n", words)[0] == rm.ACCEPTED_THEN_ERROR
    assert rm.weidu_verdict("Installazione [Party]\n")[0] == rm.NOT_TRIED   # English only
    assert rm.weidu_verdict("Installing [x]\n", timed_out=True)[0] == rm.NOT_TRIED


def test_the_languages_own_tra_files_are_read_whole():
    """M7: the .tra of the language used, with no cap on how many."""
    tp2 = ("BACKUP ~m/backup~\nLANGUAGE ~English~ ~english~ ~m/tra/en/a.tra~ ~m/tra/en/b.tra~\n"
           "LANGUAGE ~Italiano~ ~italian~ ~m/tra/it/a.tra~\n")
    files = {"m/tra/en/a.tra": "A", "m/tra/en/b.tra": "B", "m/tra/it/a.tra": "C"}
    assert rm.language_tras(tp2, 0, files.get) == ["A", "B"]
    assert rm.language_tras(tp2, 1, files.get) == ["C"]
    assert rm.language_tras(tp2, 5, files.get) == []


# ------------------------------------------------------------- our word
def test_our_verdict_is_the_programs_own_check():
    bg2 = Tp2Component(number=0, games=["BG2EE", "EET"])
    assert rm.our_verdict(bg2, "BGEE")[0] == rm.REFUSED
    assert rm.our_verdict(bg2, "EET")[0] == rm.ACCEPTED
    needs = Tp2Component(number=1, requires=[("eet", 0)])
    assert rm.our_verdict(needs, "EET")[0] == rm.REFUSED
    assert rm.our_verdict(needs, "EET", [("eet", 0)])[0] == rm.ACCEPTED
    assert rm.our_verdict(Tp2Component(number=2, unread=1), "BGEE")[0] == rm.DECIDES
    # M4: a REQUIRE_FILE we do not read leaves it to WeiDU
    assert rm.our_verdict(Tp2Component(number=3), "BGEE", reads_files=True)[0] == rm.DECIDES


@pytest.mark.parametrize("ours, theirs, said", [
    (rm.REFUSED, rm.REFUSED, "same"),
    (rm.REFUSED, rm.ABORTED, "same"),
    (rm.REFUSED, rm.REQUIREMENTS, "same"),
    (rm.ACCEPTED, rm.ACCEPTED_THEN_ERROR, "same"),
    (rm.ACCEPTED, rm.REFUSED, "differs"),
    (rm.ACCEPTED, rm.ABORTED, "differs"),
    (rm.REFUSED, rm.ACCEPTED, "differs"),
    (rm.ACCEPTED, rm.NOT_TRIED, None),
    (rm.ACCEPTED, rm.NOT_OFFERED, None),
    (rm.DECIDES, rm.REFUSED, None),
])
def test_ours_and_weidus_are_compared_by_the_condition_alone(ours, theirs, said):
    assert rm.agree(ours, theirs) == said


# ------------------------------------------------------------- groups, hosts, addresses
def test_a_sites_mods_are_one_group_and_a_forges_are_spread():
    """H3: two jobs never ask one site at once."""
    site = [{"mod": f"m{n}", "url": f"https://www.weaselmods.net/{n}.zip"} for n in range(40)]
    assert len({rm.group_of(line, 14) for line in site}) == 1
    forge = [{"mod": f"m{n}", "url": f"https://github.com/o/m{n}/archive/x.zip"} for n in range(300)]
    assert {rm.group_of(line, 14) for line in forge} == set(range(14))
    assert rm.group_of({"mod": "A", "url": ""}, 14) == rm.group_of("a", 14)


@pytest.mark.parametrize("url, never", [
    ("https://www.gibberlings3.net/forums/topic/1-x/", True),
    ("https://downloads.gibberlings3.net/file/x.zip", True),
    ("https://gibberlings3.net./x", True),                          # the final dot
    ("https://staticdelivery.nexusmods.com/mods/x.zip", True),
    ("https://forums.shsforums.net/files/file/1/", True),
    ("https://notgibberlings3.net/x", False),
    ("https://github.com/Gibberlings3/SwordCoastStratagems/releases", False),
])
def test_the_domains_never_read_with_every_subdomain(url, never):
    assert rm.never_read(url) is never


def test_an_archive_of_githubs_anonymous_api_is_taken_from_github():
    """M8: api.github.com allows 60 an hour without a token."""
    assert rm.github_archive("https://api.github.com/repos/o/r/zipball/" + "a" * 40) == \
        "https://github.com/o/r/archive/" + "a" * 40 + ".zip"
    assert rm.github_archive("https://api.github.com/repos/o/r/zipball/v2.0") == \
        "https://github.com/o/r/archive/refs/tags/v2.0.zip"
    assert rm.github_archive("https://github.com/o/r/releases/download/v1/m.zip").endswith("m.zip")


# ------------------------------------------------------------- manners
def test_one_host_is_asked_with_a_pause_between_two_asks():
    now = [0.0]
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds
    polite = rm.Polite(lambda host: None, pause=1.0, clock=lambda: now[0], sleep=sleep)
    polite.wait("https://a.example/1")
    polite.wait("https://a.example/2")
    polite.wait("https://b.example/1")
    assert slept == [1.0]


def test_robots_txt_is_read_with_our_name_and_a_refusing_host_is_not_asked_again():
    asked = []

    def robots(host):
        asked.append(host)
        return f"User-agent: {rm.AGENT}\nDisallow: /private/\n" if host == "mods.example" else None
    polite = rm.Polite(robots, pause=0)
    assert polite.may("https://mods.example/files/m.zip") == ""
    assert "robots.txt" in polite.may("https://mods.example/private/m.zip")
    assert asked == ["mods.example"]                                 # read once
    polite.refused_by("https://other.example/x", 429)
    assert "refused" in polite.may("https://other.example/y")
    assert "never read" in polite.may("https://www.nexusmods.com/x")


def test_the_client_asks_through_its_manners_every_request_and_every_redirect(monkeypatch):
    """H3: Polite was beside the client - resolve() opened the page before
    it, `test` downloaded without it, a 429 was asked again, and the agent
    said Chrome. It is in the client now, with our own name."""
    import urllib.request
    seen = []

    class Opener:
        def open(self, req, timeout=None):
            seen.append((req.full_url, req.get_header("User-agent")))
            raise urllib.error.HTTPError(req.full_url, 429, "busy", {}, io.BytesIO(b""))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: Opener())
    client = rm.polite_client(None, rm.Polite(lambda host: None, pause=0))
    from iemod_fetch.errors import ModFetchError
    with pytest.raises((ModFetchError, OSError)):
        client.read_bytes("https://site.example/a.zip")
    with pytest.raises((ModFetchError, OSError)):
        client.read_bytes("https://site.example/b.zip")             # refused: not asked
    with pytest.raises((ModFetchError, OSError)):
        client.read_bytes("https://downloads.gibberlings3.net/x.zip")
    assert seen == [("https://site.example/a.zip", rm.AGENT)]       # once, our name, no retry


def test_a_redirect_to_a_host_never_read_is_not_followed(monkeypatch):
    client = rm.polite_client(None, rm.Polite(lambda host: None, pause=0))
    handler = next(h for h in client._opener.__class__.__dict__.values() if False) \
        if False else None
    import urllib.request
    req = urllib.request.Request("https://github.com/o/r/releases/download/v1/m.zip")
    from iemod_fetch.net import SafeRedirectHandler
    redirect = [c for c in SafeRedirectHandler.__subclasses__() if c.__module__ == "real_mods"]
    assert redirect, "the client's own redirect handler"
    with pytest.raises(rm.NotAsked):
        redirect[-1](False).redirect_request(req, None, 302, "Found", {},
                                             "https://staticdelivery.nexusmods.com/x.zip")
    assert handler is None


# ------------------------------------------------------------- the census
class Entry:
    def __init__(self, tp2, games=("BGEE",), urls=("https://github.com/o/r",), github="o/r"):
        self.tp2, self.name, self.games, self.urls, self.github = tp2, tp2, games, urls, github


def test_every_mod_has_a_line_and_the_ones_not_tried_say_why():
    entries = [Entry("ok"), Entry("old", games=("BG2",)), Entry("iwd", games=("IWDEE",)),
               Entry("nolink", urls=(), github=None),
               Entry("nexus", urls=("https://www.nexusmods.com/x",), github=None),
               Entry("broken"), Entry("BGGO"), Entry("api")]

    def resolve(entry):
        if entry.tp2 == "broken":
            raise RuntimeError("no release\nsecond line")
        if entry.tp2 == "api":
            return "https://api.github.com/repos/o/r/zipball/" + "b" * 40, "v1", "o/r"
        return f"https://github.com/o/r/releases/download/v1/{entry.tp2}.zip", "v1", "o/r"
    lines = rm.census(entries, resolve, lambda url: (1234, '"e1"'))
    by = {line["mod"]: line for line in lines}
    assert len(lines) == len(entries)
    assert by["ok"]["size"] == 1234 and by["ok"]["etag"] == '"e1"' and "why" not in by["ok"]
    assert "classic" in by["old"]["why"] and "IWDEE" in by["iwd"]["why"]
    assert "no link" in by["nolink"]["why"] and "never reads" in by["nexus"]["why"]
    assert by["broken"]["why"] == "not resolved: no release"
    assert by["BGGO"]["why"] == "not tried: left out, waiting for the owner"
    assert by["api"]["url"] == "https://github.com/o/r/archive/" + "b" * 40 + ".zip"
    said = "\n".join(rm.counted(lines, ["ok"]))
    assert "for the EE games: 7 (2 to try, 1 tried)" in said
    assert "the rest: 1 (1 classic only)" in said


# ------------------------------------------------------------- the cache an earlier run left
def artifact(run, branch="main", repo=1, head=1, expired=False, created="2026-12-30T01:00:00Z",
             group=3):
    return {"name": f"real-mods-cache-{group}", "expired": expired, "created_at": created,
            "workflow_run": {"id": run, "head_branch": branch, "repository_id": repo,
                             "head_repository_id": head}}


def test_the_groups_cache_is_trusted_only_from_this_repository_on_schedule_or_by_hand():
    """C3: a fork's branch called main must not poison it; nor a run of
    another workflow, or of a pull request."""
    listing = {"artifacts": [
        artifact(60, head=999, created="2026-12-30T05:00:00Z"),      # a fork's "main"
        artifact(50, created="2026-12-30T04:00:00Z"),                # another workflow
        artifact(40, created="2026-12-30T03:00:00Z"),                # a pull request's run
        artifact(30, created="2026-12-30T02:00:00Z", expired=True),
        artifact(20, branch="wip/x", created="2026-12-30T01:30:00Z"),
        artifact(10, created="2026-12-23T01:00:00Z"),
        artifact(70, group=4, created="2026-12-30T06:00:00Z")]}
    runs = {50: {"path": ".github/workflows/ci.yml", "event": "schedule", "head_repository": {"id": 1}},
            40: {"path": rm.WORKFLOW, "event": "pull_request", "head_repository": {"id": 1}},
            10: {"path": rm.WORKFLOW, "event": "schedule", "head_repository": {"id": 1}}}
    assert rm.pick_cache(listing, 3, 1, runs.get) == 10
    assert rm.pick_cache(listing, 5, 1, runs.get) is None


def test_a_cache_is_checked_as_untrusted():
    value = {"ok": {"mod": "ok", "status": "tried", "key": "k", "calls": 3,
                    "verdicts": {"BGEE: refused": 2, "evil": 9, "EET: <script>": 1},
                    "differ": [{"tp2": "x" * 999, "component": 1, "extra": "dropped"}]},
             "bad": "not a record", 7: {"mod": "x"}}
    clean = rm.valid_cache(value)
    assert set(clean) == {"ok"}
    assert clean["ok"]["verdicts"] == {"BGEE: refused": 2}
    assert len(clean["ok"]["differ"][0]["tp2"]) == 300 and "extra" not in clean["ok"]["differ"][0]
    assert rm.valid_cache(["a list"]) == {}


def test_the_same_file_tried_by_the_same_code_is_not_tried_again():
    """M5: the key is the file's address and ETag or size, and our code."""
    line = {"mod": "MyMod", "url": "https://x/m.zip", "etag": '"1"'}
    cache = {rm.cache_place(line): {"status": "tried", "key": rm.cache_key(line, "abc")}}
    assert rm.cached(cache, line, "abc")
    assert rm.cached(cache, dict(line, etag='"2"'), "abc") is None
    assert rm.cached(cache, line, "new") is None
    cache[rm.cache_place(line)]["status"] = "not tried"                           # never a partial one
    assert rm.cached(cache, line, "abc") is None


def test_the_judges_version_follows_our_code(tmp_path):
    for rel in rm.JUDGE:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("a")
    first = rm.judge_version(str(tmp_path))
    (tmp_path / "iemod_fetch" / "simulate.py").write_text("b")
    assert rm.judge_version(str(tmp_path)) != first


# ------------------------------------------------------------- the box, in this process
FAKE_WEIDU = r'''#!{python}
import os, re, sys, subprocess, time
args = sys.argv[1:]
if os.environ.get("GITHUB_TOKEN"):
    print("TOKEN SEEN " + os.environ["GITHUB_TOKEN"])
tp2 = args[-1] if "--list-components" not in args else args[args.index("--list-components") + 1]
text = open(tp2).read()
comps = re.findall(r"BEGIN ~([^~]+)~\s*(?:REQUIRE_PREDICATE GAME_IS ~(\w+)~ ~[^~]*~)?", text)
if "--phantom" in text:                       # one component only WeiDU lists
    comps.append(("Phantom", "nowhere"))
if "--list-components" in args:
    for n, (name, _g) in enumerate(comps):
        print("~%s~ #0 #%d // %s" % (tp2.upper(), n, name))
    sys.exit(0)
n = int(args[args.index("--force-install") + 1])
name, game = comps[n]
print("{secret} line of the mod")
if "--hostile" in text and n == 0:
    for target in ("link-to-file", "link-to-dir/planted"):          # write through links
        try:
            open(target, "w").write("planted")
        except OSError:
            pass
    subprocess.Popen(["sleep", "300"], start_new_session=True)       # a process left behind
    try:                                                             # a fake answer of ours
        os.write(os.open("/proc/%d/fd/1" % os.getppid(), os.O_WRONLY), b'{"calls": 999999}')
    except OSError:
        pass
    if os.path.exists("/.dockerenv"):                                # in a box only: the
        import signal                                                # box's python told to
        try:                                                         # stop, its answer gone
            os.kill(os.getppid(), signal.SIGINT)
        except OSError:
            pass
if "--strings" in text and "--use-lang" in args:    # a new string, in the language asked
    with open(os.path.join("lang", args[args.index("--use-lang") + 1], "dialog.tlk"), "ab") as fh:
        fh.write(b"a new string")
if "--flood" in text and n == 1:
    while True:
        sys.stdout.write("x" * 65536)
print("Installing [%s]" % name)
here = "bg2ee" if os.path.exists("override/oh6000.are") else "bgee"
if os.path.exists("override/EET.flag"):
    here = "eet"
if game and game.lower() != here and not ({lie} and n == 1):
    print("SKIPPING: [%s]" % name)
    sys.exit(0)
open("override/written-by-%d" % n, "w").write("x")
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


def fake_weidu(path, lie=False, python=sys.executable):
    path.write_text(FAKE_WEIDU.replace("{python}", python)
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
    out = rm.box_mod(fake_weidu(tmp_path / "weidu"), mod, str(tmp_path / "work"), time.monotonic() + 60)
    assert out["components"] == 3 and out["calls"] == 1 + 3 * 3
    assert out["differ"] == [], out["differ"]
    assert out["verdicts"]["BGEE: refused"] == 2
    assert out["verdicts"]["BG2EE: " + rm.ACCEPTED_THEN_ERROR] == 2
    assert SECRET not in json.dumps(out)


def test_a_difference_is_named_by_number_in_our_words(tmp_path):
    mod = mod_tree(tmp_path / "mod")
    out = rm.box_mod(fake_weidu(tmp_path / "weidu", lie=True), mod, str(tmp_path / "work"),
                     time.monotonic() + 60)
    assert {(d["component"], d["game"]) for d in out["differ"]} == {(1, "BGEE"), (1, "EET")}
    assert SECRET not in json.dumps(out["differ"])


def test_the_folder_is_put_back_never_writing_through_a_link(tmp_path):
    """C1: restore followed links - a mod wrote in $HOME through one, and
    could replace the tool. A link is removed or remade, never written."""
    outside = tmp_path / "outside.txt"
    outside.write_text("mine")
    root, pristine = tmp_path / "g", tmp_path / "p"
    root.mkdir()
    rm.make_game(str(root), "BGEE")
    (root / "keep.txt").write_text("mine")
    os.symlink(outside, root / "link")
    shutil.copytree(root, pristine, symlinks=True)
    before = rm.snapshot(str(root))
    (root / "link").unlink()
    (root / "link").write_text("a file where a link was")
    os.symlink(outside, root / "new-link")
    (root / "keep.txt").write_text("changed by a run, longer")
    (root / "newdir" / "deep").mkdir(parents=True)
    rm.restore(str(root), str(pristine), before)
    assert rm.snapshot(str(root)).keys() == before.keys()
    assert (root / "keep.txt").read_text() == "mine"
    assert os.path.islink(root / "link") and not (root / "newdir").exists()
    assert outside.read_text() == "mine"


def test_a_read_only_folder_of_the_mod_does_not_stop_the_game(tmp_path):
    """H2: one folder 0555 ended every component after it."""
    root = tmp_path / "m"
    (root / "locked").mkdir(parents=True)
    (root / "locked").chmod(0o555)
    rm.writable(str(root))
    assert os.access(root / "locked", os.W_OK)


def test_a_call_that_floods_or_does_not_end_is_cut(tmp_path):
    """C2 and the output's cap: one call is killed with its process group at
    its time or its cap."""
    flood = tmp_path / "flood"
    flood.write_text(f"#!{sys.executable}\nimport sys\nwhile True: sys.stdout.write('x' * 65536)\n")
    flood.chmod(0o755)
    started = time.monotonic()
    output, late = rm.weidu_call(str(flood), str(tmp_path), [], timeout=30, cap=1024 * 1024)
    assert len(output) <= 1024 * 1024 and not late and time.monotonic() - started < 20
    sleeper = tmp_path / "sleeper"
    sleeper.write_text("#!/bin/sh\nsleep 30\n")
    sleeper.chmod(0o755)
    started = time.monotonic()
    output, late = rm.weidu_call(str(sleeper), str(tmp_path), [], timeout=1)
    assert late and time.monotonic() - started < 10


def test_the_containers_answer_is_checked_and_cut(tmp_path):
    class Proc:
        def __init__(self, body):
            self.r, w = os.pipe()
            os.write(w, body)
            os.close(w)
            self.stdout = os.fdopen(self.r, "rb")
            self.stdin = io.BytesIO()
            self.returncode = 0

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0
    killed = []
    good = b"k\n" + json.dumps({"calls": 3, "verdicts": {"BGEE: refused": 1, "x": 2},
                                "differ": [{"tp2": "<b>", "component": "7"}]}).encode()
    got = rm.run_box(["x"], "n", 10, popen=lambda *a, **k: Proc(good),
                     kill=lambda: killed.append(1), secret="k")
    assert got["calls"] == 3 and got["verdicts"] == {"BGEE: refused": 1}
    assert got["differ"][0]["component"] == 0                    # a string is no number
    assert "not ours" in rm.run_box(["x"], "n", 10,
                                    popen=lambda *a, **k: Proc(b'k\n{"a": 1}{"b"'),
                                    kill=lambda: None, secret="k")["error"]
    big = rm.run_box(["x"], "n", 10, cap=10, popen=lambda *a, **k: Proc(b"x" * 100),
                     kill=lambda: killed.append(2), secret="k")
    assert "more than" in big["error"] and 2 in killed


def test_a_group_goes_on_after_our_own_error_and_writes_after_each_mod(tmp_path, monkeypatch):
    lines = [{"mod": "a", "url": "https://github.com/o/a/archive/x.zip"},
             {"mod": "b", "url": "https://github.com/o/b/archive/x.zip"}]
    calls = []

    def fake_download(client, line, dest):
        calls.append(line["mod"])
        if line["mod"] == "a":
            raise RuntimeError("ours")
        os.makedirs(dest + "/mod")
        return dest + "/mod", "sha", ""
    monkeypatch.setattr(rm, "download", fake_download)
    out, cache = tmp_path / "r.json", tmp_path / "c.json"
    results = rm.test_group(lines, group=0, of=1, weidu="w", scratch=str(tmp_path), client=None,
                            cache={}, deadline=time.monotonic() + 60, out_path=str(out),
                            cache_path=str(cache),
                            box=lambda name, mods: {"calls": 2, "components": 1,
                                                       "compared": 1})
    assert [r["status"] for r in results] == ["not tried", "tried"]
    assert results[0]["why"] == "our error: RuntimeError"
    assert json.loads(out.read_text())[1]["mod"] == "b" and "b|" in json.loads(cache.read_text())


# ------------------------------------------------------------- the plans
def test_a_plan_is_tried_in_its_order_with_what_weidu_installed_by_then(tmp_path):
    tp2 = TP2 + "// --keep\nBEGIN ~Needs the first~\nREQUIRE_COMPONENT ~mymod/mymod.tp2~ ~0~ ~Needs 0~\n"
    mods = mod_tree(tmp_path / "mods", tp2)
    plan = {"name": "X", "steps": [{"game": "BG2EE", "tp2": "mymod/mymod.tp2",
                                    "components": [0, 1, 3]},
                                   {"game": "BGEE", "tp2": "missing/missing.tp2",
                                    "components": [0]},
                                   {"game": "EET", "tp2": "bggo/bggo.tp2", "components": [0]}]}
    got = rm.box_plan(fake_weidu(tmp_path / "weidu"), plan, mods, str(tmp_path / "w"),
                      time.monotonic() + 60)
    assert got["steps"] == 5 and got["differ"] == [], got
    assert got["same"] == 3                    # 3 needs 0, which WeiDU.log holds
    whys = {d["tp2"]: d["why"] for d in got["not_tried"]}
    assert whys["missing/missing.tp2"] == "the mod could not be had"
    assert whys["bggo/bggo.tp2"] == "left out, waiting for the owner"


def test_a_plan_step_is_run_in_its_language(tmp_path, monkeypatch):
    seen = []

    def call(weidu, cwd, args, **kw):
        seen.append(args[args.index("--language") + 1])
        return "SKIPPING: [x]\n", False
    monkeypatch.setattr(rm, "weidu_call", call)
    mods = mod_tree(tmp_path / "mods")
    plan = {"name": "L", "steps": [{"game": "BGEE", "tp2": "mymod/mymod.tp2",
                                    "components": [0], "language": 6},
                                   {"game": "BGEE", "tp2": "mymod/mymod.tp2", "components": [1]}]}
    rm.box_plan("weidu", plan, mods, str(tmp_path / "w"), time.monotonic() + 60)
    assert seen == ["6", "0"]


def test_a_plan_may_name_a_mod_by_its_folder_alone(tmp_path):
    root = tmp_path / "g"
    (root / "hiddengameplayoptions").mkdir(parents=True)
    (root / "hiddengameplayoptions" / "HiddenGameplayOptions.tp2").write_text("x")
    (root / "eefixpack").mkdir()
    (root / "eefixpack" / "setup-eefixpack.tp2").write_text("x")
    assert rm.locate_tp2(str(root), "hiddengameplayoptions").endswith("HiddenGameplayOptions.tp2")
    assert rm.locate_tp2(str(root), "EEFixpack").endswith("setup-eefixpack.tp2")
    assert rm.locate_tp2(str(root), "eefixpack/setup-eefixpack.tp2").endswith("setup-eefixpack.tp2")
    assert rm.locate_tp2(str(root), "missing") is None
    assert rm.locate_tp2(str(root), "../etc/passwd.tp2") is None


def test_the_plans_file_is_a_list_of_mods_and_reads():
    plans = rm.load_plans(os.path.join(HERE, os.pardir, "tools", "real_mods_plans.json"))
    assert [p["name"] for p in plans] == ["A", "B", "C1", "C2"]
    steps = [s for p in plans for s in rm.plan_steps(p)]
    assert all(game in rm.GAMES for game, _tp2, _n, _lang in steps)
    for plan in plans[:2]:
        eet = [tp2.split("/")[0].lower() for game, tp2, _n, _l in rm.plan_steps(plan)
               if game == "EET"]
        assert eet[0] == "eet"
    counts = {p["name"]: len(rm.plan_steps(p)) for p in plans}
    # C1 is the ready preset offered, read from its file: its own copy had BGGO too (80)
    assert counts["C1"] == 79 and counts["C2"] == 87
    assert ("BGEE", "DlcMerger/DlcMerger.tp2", 1, 6) in rm.plan_steps(plans[2])


# ------------------------------------------------------------- the summary
def test_the_summary_counts_names_what_was_not_tried_and_escapes_third_parties():
    results = [{"mod": "a", "status": "tried", "calls": 4, "seconds": 2.0, "compared": 1,
                "verdicts": {"BGEE: refused": 1, "EET: not tried": 1},
                "differ": [{"tp2": "a/a.tp2", "component": 3, "game": "EET",
                            "ours": "refused", "weidu": "accepted", "why": "needs game BG2EE"}]},
               {"mod": "<img src=x onerror=alert(1)>|**bold**", "status": "not tried",
                "why": "not downloaded: " + "x" * 500},
               {"plan": "A", "steps": 2, "same": 1, "differ": [],
                "not_tried": [{"tp2": "[link](http://evil)", "component": 0, "game": "EET",
                               "why": "no"}]}]
    text = rm.summary(results)
    assert "Tried 1 of 2 mods" in text and "0.50 s each" in text
    assert "WeiDU gave a verdict on 1 (50%)" in text                  # M6: said, not hidden
    assert "| a | 1 | 0 | 1 |" in text
    assert "a a/a.tp2 #3 on EET: ours refused, WeiDU accepted" in text
    import re
    assert not re.search(r"(?<!\\)[<>]", text) and not re.search(r"(?<!\\)\[link\]\(", text)
    assert max(len(line) for line in text.splitlines()) < 400
    assert "### Plan A: 2 steps, 1 the same" in text
    assert "not the mod" in text and "BGGO is left out" in text


# ------------------------------------------------------------- a hostile mod, in a real box
def _docker() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", rm.IMAGE], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not _docker(), reason="no Docker, or the pinned image is not pulled")
def test_a_hostile_mod_in_its_box_reaches_nothing_of_the_job(tmp_path):
    """A mod that writes through links to a file and a folder outside, leaves
    a process behind, floods its output, writes a fake answer of ours to the
    box's standard output and tells the box's python to stop: the job's files
    are untouched, the box ends, and the fake answer is not taken."""
    home = tmp_path / "home"
    home.mkdir()
    target = home / "job-file.txt"
    target.write_text("the job's")
    (home / "dir").mkdir()
    mods = tmp_path / "mods"
    mod_tree(mods, TP2 + "// --hostile --flood\n")
    os.symlink(target, mods / "mymod" / "link-to-file")
    os.symlink(home / "dir", mods / "mymod" / "link-to-dir")
    (mods / "mymod" / "locked").mkdir()
    (mods / "mymod" / "locked").chmod(0o555)
    for path in (tmp_path, mods, mods / "mymod", home):
        path.chmod(0o755)
    weidu = fake_weidu(tmp_path / "weidu", python="/usr/local/bin/python")
    os.chmod(weidu, 0o755)
    name = f"real-mods-test-{os.getpid()}"
    started = time.monotonic()
    answer = rm.run_box(rm.box_command(name, weidu, str(mods), minutes=3), name, 240)
    assert time.monotonic() - started < 240
    assert target.read_text() == "the job's" and not (home / "dir" / "planted").exists()
    assert answer.get("calls", 0) < 999999                       # the fake answer did not stand
    assert "error" in answer or answer["components"] == 3
    left = subprocess.run(["docker", "ps", "-q", "--filter", f"name={name}"],
                          capture_output=True, text=True, timeout=30).stdout.strip()
    assert left == ""                                            # the box, and its sleeper, gone


# ------------------------------------------- the second security review (0eec1cb)
def test_an_archive_with_an_outer_folder_is_opened_where_its_mod_is(tmp_path):
    """1: GitHub's source archives put everything under `repo-sha/`: bgqe
    gave 54 "not tried" and was called tried. The game's folder is the one
    where the tp2's BACKUP folder is."""
    outer = tmp_path / "x" / "Gibberlings3-bgqe-0123abc"
    (outer / "bgqe").mkdir(parents=True)
    (outer / "bgqe" / "setup-bgqe.tp2").write_text("BACKUP ~bgqe/backup~\nBEGIN ~a~\n")
    assert rm.game_root(str(tmp_path / "x")) == str(outer)
    flat = tmp_path / "y"                                  # setup-*.tp2 beside its folder
    (flat / "o-r-sha" / "mymod").mkdir(parents=True)
    (flat / "o-r-sha" / "setup-mymod.tp2").write_text("BACKUP ~mymod/backup~\n")
    assert rm.game_root(str(flat)) == str(flat / "o-r-sha")
    plain = tmp_path / "z"                                 # already right
    (plain / "eefixpack").mkdir(parents=True)
    (plain / "eefixpack" / "setup-eefixpack.tp2").write_text("BACKUP ~eefixpack/backup~\n")
    assert rm.game_root(str(plain)) == str(plain)


def test_the_census_resolves_only_tonights_groups_and_the_plans_mods():
    """2: ~1,000 mods at 1-3 API asks each do not fit the token's 1,000 an
    hour: tonight's groups are resolved, every mod still counted."""
    entries = [Entry(f"m{n}", urls=(f"https://github.com/o/m{n}",), github=f"o/m{n}")
               for n in range(60)]
    asked = []

    def resolve(entry):
        asked.append(entry.tp2)
        return f"https://github.com/o/{entry.tp2}/releases/download/v1/x.zip", "v1", "o/r"
    lines = rm.census(entries, resolve, lambda url: (1, None), groups={3}, of=14,
                      also={"m0"})
    assert len(lines) == 60 and all("group" in line for line in lines)
    tonight = {line["mod"] for line in lines if line["group"] == 3} | {"m0"}
    assert set(asked) == tonight
    assert all("url" not in line for line in lines if line["mod"] not in tonight)


def test_githubs_rate_limit_is_waited_for_not_taken_as_a_refusal():
    """2: the first 403 of the API closed api.github.com for the whole run."""
    now, slept = [0.0], []
    polite = rm.Polite(lambda host: None, pause=0, clock=lambda: now[0],
                       sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)),
                       wall=lambda: 1000.0)
    polite.saw("https://api.github.com/repos/o/r", {"X-RateLimit-Remaining": "0",
                                                     "X-RateLimit-Reset": "1600"})
    assert polite.may("https://api.github.com/repos/o/s") == ""
    polite.wait("https://api.github.com/repos/o/s")
    assert slept and 599 <= slept[0] <= 602                   # until the reset
    polite.refused_by("https://api.github.com/repos/o/s", 403,
                      {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700"})
    assert "api.github.com" not in polite.refused


@pytest.mark.parametrize("answer, why", [
    ({"components": 0, "calls": 1}, "no component"),
    ({"components": 3, "calls": 4, "not_tried": [{"tp2": "m/m.tp2", "game": "BGEE",
                                                  "why": "the folder could not be put back"}]},
     "the folder could not be put back"),
])
def test_a_mod_with_nothing_read_or_not_put_back_is_not_tried_nor_kept(tmp_path, monkeypatch,
                                                                       answer, why):
    """3: an unreadable folder (0 components) and one that stopped the
    folder being put back were "tried" and kept."""
    def fake_download(client, line, dest):
        os.makedirs(dest + "/mod")
        return dest + "/mod", "sha", ""
    monkeypatch.setattr(rm, "download", fake_download)
    cache = {}
    results = rm.test_group([{"mod": "m", "url": "https://github.com/o/m/archive/x.zip"}],
                            group=0, of=1, weidu="w", scratch=str(tmp_path), client=None,
                            cache=cache, deadline=time.monotonic() + 60,
                            out_path=str(tmp_path / "r.json"), cache_path=str(tmp_path / "c.json"),
                            box=lambda name, mods: rm.valid_box(answer))
    assert results[0]["status"] == "not tried" and why in results[0]["why"]
    assert cache == {}
    assert why in rm.summary(results)


def test_the_boxs_answer_must_carry_its_secret_and_its_exit():
    """4: a fake answer on /proc/1/fd/1, then SIGINT to the box's python, was
    taken. The answer must open with the secret the job gave on standard
    input - which no mod can read - and the box must end well."""
    class Proc:
        def __init__(self, body, code=0):
            self.r, w = os.pipe()
            os.write(w, body)
            os.close(w)
            self.stdout = os.fdopen(self.r, "rb")
            self.stdin = io.BytesIO()
            self.returncode = code

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode
    secret = "s3cr3t"
    ok = (secret + "\n" + json.dumps({"calls": 2})).encode()
    assert rm.run_box(["x"], "n", 10, popen=lambda *a, **k: Proc(ok), kill=lambda: None,
                      secret=secret)["calls"] == 2
    fake = json.dumps({"calls": 999}).encode()
    assert "not ours" in rm.run_box(["x"], "n", 10, popen=lambda *a, **k: Proc(fake),
                                    kill=lambda: None, secret=secret)["error"]
    assert "ended" in rm.run_box(["x"], "n", 10, popen=lambda *a, **k: Proc(ok, code=130),
                                 kill=lambda: None, secret=secret)["error"]


def test_a_lone_surrogate_or_a_deep_json_does_not_fell_the_job():
    """5: \\ud800 broke the summary; a nested JSON a RecursionError."""
    clean = rm.valid_box({"differ": [{"tp2": "a\ud800b", "why": "x\udfffy"}]})
    text = rm.summary([{"mod": "m\ud800", "status": "tried", **clean}])
    text.encode("utf-8")                                    # writable as it is
    deep = ("[" * 100000 + "]" * 100000).encode()

    class Proc:
        def __init__(self):
            r, w = os.pipe()
            os.write(w, b"k\n" + deep[:60000])
            os.close(w)
            self.stdout = os.fdopen(r, "rb")
            self.stdin = io.BytesIO()
            self.returncode = 0

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0
    assert "not ours" in rm.run_box(["x"], "n", 10, popen=lambda *a, **k: Proc(),
                                    kill=lambda: None, secret="k")["error"]


def test_a_language_block_on_several_lines_is_read():
    """7: EET, cdtweaks, HGO and DlcMerger write LANGUAGE over lines."""
    tp2 = ("BACKUP ~m/backup~\nLANGUAGE ~English~\n  ~english~\n  ~m/tra/en/a.tra~\n"
           "  ~m/tra/en/b.tra~ // the second\n\nLANGUAGE\n ~Italiano~ ~italian~\n ~m/tra/it/a.tra~\n"
           "BEGIN ~x~\n")
    files = {"m/tra/en/a.tra": "A", "m/tra/en/b.tra": "B", "m/tra/it/a.tra": "C"}
    assert rm.language_tras(tp2, 0, files.get) == ["A", "B"]
    assert rm.language_tras(tp2, 1, files.get) == ["C"]


def test_names_are_compared_byte_for_byte_whatever_the_encoding(tmp_path):
    """7: our names read as latin-1, WeiDU's output as UTF-8 - an accented
    name never matched. Both are bytes, as WeiDU prints them."""
    script = tmp_path / "say"
    script.write_bytes(b"#!/bin/sh\nprintf '~M/M.TP2~ #0 #0 // Caf\\303\\251\\n'\n")
    script.chmod(0o755)
    output, _late = rm.weidu_call(str(script), str(tmp_path), [])
    assert rm.listed_names(output)[0] == "Caf\xc3\xa9"         # the bytes, as latin-1


def test_a_condition_on_the_games_files_is_left_to_weidu():
    """8: EEUITweaks asks for ui.menu, which a game with no files lacks: 54
    differences that were ours."""
    chunk = "BEGIN ~x~\nREQUIRE_PREDICATE FILE_EXISTS_IN_GAME ~ui.menu~ ~needs a UI~\n"
    assert rm.game_readers(chunk) == {0}
    always = "ALWAYS\n  ACTION_IF NOT FILE_EXISTS_IN_GAME ~ui.menu~ BEGIN FAIL ~no~ END\nEND\n"
    assert rm.game_readers(always + "BEGIN ~y~\n") == {0}
    assert rm.game_readers("BEGIN ~z~\nREQUIRE_PREDICATE GAME_IS ~bgee~ ~x~\n") == set()


def test_robots_txt_is_read_without_following_its_redirects_and_a_403_is_a_refusal(monkeypatch):
    """9: robots.txt's redirect reached nexusmods.com; its 403 was ignored."""
    import urllib.request
    seen = []

    class Opener:
        def open(self, req, timeout=None):
            seen.append(req.full_url)
            if req.full_url.endswith("/robots.txt") and "site" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b""))
            raise urllib.error.HTTPError(req.full_url, 302, "moved",
                                         {"Location": "https://www.nexusmods.com/robots.txt"},
                                         io.BytesIO(b""))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: Opener())
    client = rm.polite_client(None, None)
    assert "refused" in client.polite.may("https://site.example/m.zip")
    assert client.polite.may("https://other.example/m.zip") == ""
    assert not any("nexusmods" in url for url in seen)


def test_a_mod_too_big_for_the_box_is_said_so(tmp_path):
    """10: a mod over half the tmpfs did not fit twice: "our error". One copy
    now, and one bigger than the box is said so."""
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "big.bin").write_bytes(b"x" * 2048)
    out = rm.box_mod("weidu", str(mod), str(tmp_path / "w"), time.monotonic() + 60, room=1024)
    assert "bigger than the box" in out["error"]


def test_the_workflow_keeps_its_guards():
    """zizmor does not see a typo in `cache-mode`: this does."""
    with open(os.path.join(HERE, os.pardir, ".github", "workflows", "real-mods.yml"),
              encoding="utf-8") as fh:
        text = fh.read()
    import re
    assert re.search(r"^cache-mode: none$", text, re.MULTILINE)
    assert "The plans' results are missing" in text          # said, when the plans wrote none
    # the summary in the log too, never read as workflow commands
    block = text.split("cat summary.md >> \"$GITHUB_STEP_SUMMARY\"", 1)[1]
    assert block.index('echo "::stop-commands::$token"') < block.index("cat summary.md") \
        < block.index('echo "::$token::"')
    assert "secrets.token_hex" in block
    assert re.search(r"^permissions: \{\}$", text, re.MULTILINE)
    assert "pull_request" not in text.split("\njobs:")[0]
    last = re.split(r"\n  [a-z]+:\n", text.split("\n  last:\n", 1)[1])[0]
    assert re.search(r"permissions:\n      actions: read  #", last) and "contents" not in last
    assert '--all "${last[@]}"' in text
    assert '--failed-groups "$(cat got/failed-groups.txt)"' in text   # W1: named
    assert "The groups' last caches are missing" in text                # and said when none
    for job in ("plans", "mods", "summary"):
        block = re.split(r"\n  [a-z]+:\n", text.split(f"\n  {job}:\n", 1)[1])[0]
        assert "permissions: {}" in block, job
        if job != "summary":                    # the box held, before any mod runs in it
            built = block.index("docker build")
            probed = block.index("python tools/real_mods.py probe")
            assert built < probed < block.index("python tools/real_mods.py test"), job


# ------------------------------------------- the third review (9b0bd14)
def _tp2(path, text="BEGIN ~a~\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.mark.parametrize("form", ["wrapped", "flat", "release"])
def test_the_game_folder_is_found_from_the_main_tp2_whatever_its_backup(tmp_path, form):
    """A: a BACKUP in weidu_external/ is no folder of the archive, and a tp2
    deeper in the mod (EET's checker) has its own: the game's folder came out
    as .../DlcMerger and .../EET/other/BGEE_to_EET_mod_checker. It is the
    folder of the main tp2 - the mod's name, or the shallowest - or the one
    above when the tp2 is in <mod>/."""
    top = {"wrapped": tmp_path / "x" / "o-EET-sha", "flat": tmp_path / "x",
           "release": tmp_path / "x"}[form]
    _tp2(top / "EET" / "EET.tp2", "BACKUP ~weidu_external/backup/EET~\nBEGIN ~a~\n")
    checker = top / "EET" / "other" / "BGEE_to_EET_mod_checker"
    _tp2(checker / "BGEE_to_EET_mod_checker.tp2", "BACKUP ~backup~\nBEGIN ~b~\n")
    (checker / "backup").mkdir()
    if form != "release":
        (top / "README.md").write_text("x")
    if form == "wrapped":
        (top / "docs").mkdir()
    assert rm.game_root(str(tmp_path / "x"), "EET") == str(top)
    assert rm.game_root(str(tmp_path / "x")) == str(top)       # the shallowest, with no name
    lone = tmp_path / "y"                                      # DlcMerger's release: one folder
    _tp2(lone / "DlcMerger" / "DlcMerger.tp2", "BACKUP ~weidu_external/backup/DlcMerger~\n")
    assert rm.game_root(str(lone), "DlcMerger") == str(lone)
    setup = tmp_path / "z" / "o-cdtweaks-sha"                  # setup-<mod>.tp2 in <mod>/
    _tp2(setup / "cdtweaks" / "setup-cdtweaks.tp2", "BACKUP ~weidu_external/backup/cdtweaks~\n")
    (setup / "docs").mkdir()
    assert rm.game_root(str(tmp_path / "z"), "cdtweaks") == str(setup)
    loose = tmp_path / "w" / "o-r-sha"                         # setup-<mod>.tp2 beside <mod>/
    _tp2(loose / "setup-mymod.tp2")
    (loose / "mymod").mkdir()
    assert rm.game_root(str(tmp_path / "w"), "mymod") == str(loose)


def test_download_gives_the_mods_name_to_the_game_folders_search(tmp_path, monkeypatch):
    """A: download() is what real runs call."""
    import zipfile
    archive = tmp_path / "src.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("DlcMerger/DlcMerger.tp2", "BACKUP ~weidu_external/backup/DlcMerger~\n")

    class Got:
        sha256 = "0" * 64

    class Client:
        def download(self, url, dest):
            shutil.copy(archive, dest)
            return Got()
    folder, _sha, why = rm.download(Client(), {"mod": "DlcMerger", "url": "u"},
                                    str(tmp_path / "d"))
    assert why == "" and folder == str(tmp_path / "d" / "mod")


_CDTWEAKS_ALWAYS = """ALWAYS
  ACTION_IF ((FILE_EXISTS ~dlc/sod-dlc.zip~) OR (FILE_EXISTS ~sod-dlc.zip~)) THEN BEGIN FAIL @27 END
  ACTION_IF !VARIABLE_IS_SET cd_tweaks_always THEN BEGIN
    ACTION_IF FILE_EXISTS_IN_GAME ~ar0602.are~ BEGIN OUTER_SET x = 1 END
    ACTION_IF x = 2 BEGIN FAIL ~not this~ END
  END
END
"""


def test_an_always_that_reads_the_game_decides_only_what_its_stop_depends_on():
    """B: an ALWAYS with a check on the game and a FAIL anywhere made every
    component "WeiDU decides" (cdtweaks 272 -> 1016 of 1377, bgqe 0 -> 36 of
    54) and hid the true differences, #1310 among them. A check decides only
    when its stop hangs on it, and fires in a folder with no game's files: on
    a file missing, not on one there (the SoD archive DlcMerger merges)."""
    text = _CDTWEAKS_ALWAYS + ("BEGIN @131000 DESIGNATED 1310\nGROUP @13\n"
                               "REQUIRE_PREDICATE GAME_IS ~iwd-in-bg2~ @25\n"
                               "LABEL ~cd_tweaks_restore_bg2_spells~\n")
    assert 1310 not in rm.game_readers(text)
    missing = ("ALWAYS\n  ACTION_IF NOT FILE_EXISTS_IN_GAME ~ui.menu~ BEGIN FAIL ~no~ END\nEND\n"
               "BEGIN ~a~\nBEGIN ~b~\n")
    assert rm.game_readers(missing) == {0, 1}
    otherwise = ("ALWAYS\n  ACTION_IF FILE_EXISTS_IN_GAME ~ui.menu~ THEN BEGIN OUTER_SET ok = 1 END "
                 "ELSE BEGIN ABORT ~no~ END\nEND\nBEGIN ~a~\n")
    assert rm.game_readers(otherwise) == {0}
    body = ("BEGIN ~a~\nACTION_IF !FILE_EXISTS_IN_GAME ~x.itm~ BEGIN FAIL ~no~ END\n"
            "BEGIN ~b~\nACTION_IF FILE_EXISTS_IN_GAME ~x.itm~ BEGIN FAIL ~has it~ END\n")
    assert rm.game_readers(body) == {0}
    words = ("BEGIN ~a~\nACTION_IF NOT FILE_EXISTS_IN_GAME ~x.itm~ BEGIN PRINT ~END FAIL~ END\n")
    assert rm.game_readers(words) == set()                     # words in a string are words


def test_a_subcomponents_predicate_holds_for_its_whole_group():
    """8: EEUITweaks put its check on the game on the first of a SUBCOMPONENT
    group, "common to all subcomponents", or after the SUBCOMPONENT itself:
    the 54 false differences were the siblings."""
    text = ("BEGIN @103000 DESIGNATED 1030\nGROUP @1\nREQUIRE_PREDICATE (\n"
            + "".join(f"\t(GAME_IS ~g{i}~) OR\n" for i in range(8))
            + "\t(FILE_EXISTS_IN_GAME ~UI.MENU~)\n) @39\nSUBCOMPONENT @510\n"
            "BEGIN @104000 DESIGNATED 1040\nSUBCOMPONENT @510\n\n"
            "BEGIN @104100 DESIGNATED 1041\nSUBCOMPONENT @520\n"
            "(\n  (NOT(GAME_IS ~bgee~)) OR\n  (FILE_EXISTS_IN_GAME ~BD0010.ARE~)\n)\n"
            "BEGIN @104200 DESIGNATED 1042\nSUBCOMPONENT @520\n"     # its own, not the group's
            "BEGIN @105000 DESIGNATED 1050\nREQUIRE_PREDICATE GAME_IS ~bgee~ @1\n")
    assert rm.game_readers(text) == {1030, 1040, 1041}


def test_the_box_cannot_be_read_by_what_it_runs():
    """4: the mod and the box run as the same user, so a mod could read the
    box's memory - its secret - in /proc/1/mem, or write its standard output.
    The box makes itself not dumpable first: /proc/<it>/ is then root's."""
    script = ("import ctypes, sys; sys.path.insert(0, sys.argv[1]); import real_mods as rm; "
              "rm.not_dumpable(); print(ctypes.CDLL(None).prctl(3, 0, 0, 0, 0))")
    out = subprocess.run([sys.executable, "-c", script, os.path.join(HERE, os.pardir, "tools")],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    assert out.strip() == "0"


def test_the_summary_says_per_mod_what_we_left_to_weidu():
    """M6, from the box: the "WeiDU decides" column counted WeiDU's verdicts,
    which are never that, so it was always 0."""
    text = rm.summary([{"mod": "a", "status": "tried", "calls": 1, "seconds": 1.0,
                        "verdicts": {"BGEE: refused": 2, "EET: accepted": 1},
                        "ours": {"BGEE: WeiDU decides": 2, "EET: accepted": 1}, "compared": 1}])
    assert "| a | 1 | 2 | 0 |" in text
    assert rm.valid_box({"ours": {"BGEE: WeiDU decides": 2, "X: y": 1}})["ours"] == {
        "BGEE: WeiDU decides": 2}


def test_a_language_with_many_tra_files_reads_them_all():
    """7: EET's Polish names 7 .tra after its folder (8 strings), DlcMerger's
    2 after its folder (3): every one is read, the folder is no file."""
    names = [f"EET/lang/pl_PL/{n}.tra" for n in ("prompts", "setup", "chapters", "dialog",
                                                 "2da", "compatibility", "extra")]
    tp2 = ("LANGUAGE ~English~ ~en_US~ ~EET/lang/en_US/setup.tra~\n"
           "LANGUAGE ~Polski~\n         ~pl_PL~\n"
           + "".join(f"         ~{n}~ // {i}\n" for i, n in enumerate(names)) + "BEGIN ~a~\n")
    files = {n: n.upper() for n in names}
    assert rm.language_tras(tp2, 1, files.get) == [n.upper() for n in names]


def test_a_mod_with_nothing_compared_is_said_to_prove_nothing():
    """HGO: every component asks for ui.menu, which a folder with no game
    lacks - WeiDU refused all 132, and what we left to it was not compared.
    A mod tried with nothing compared is said so, not counted as agreeing."""
    text = rm.summary([{"mod": "hgo", "status": "tried", "calls": 1, "seconds": 1.0,
                        "compared": 0, "verdicts": {"BGEE: refused": 3},
                        "ours": {"BGEE: WeiDU decides": 3}}])
    assert "nothing compared: hgo" in text


def test_a_predicate_on_the_games_scripts_is_left_to_weidu():
    """cdtweaks #3340-3347: VALID_SCRIPT_TRIGGERS reads the game's
    TRIGGER.IDS, which a folder with no game lacks."""
    text = ("BEGIN @333001 DESIGNATED 3340\n"
            "REQUIRE_PREDICATE (NOT GAME_IS ~pstee~ && VALID_SCRIPT_TRIGGERS ~NextTriggerObject(Player1)~) @25\n"
            "BEGIN ~b~ DESIGNATED 3350\nREQUIRE_PREDICATE VALID_SCRIPT_ACTIONS ~X()~ @1\n")
    assert rm.game_readers(text) == {3340, 3350}


def test_a_condition_we_cannot_work_out_is_left_to_weidu():
    """SCS #6000: `MOD_IS_INSTALLED ... 5900 || IS_AN_INT
    stratagems_component_5900_installed` - a flag SCS sets itself in batch
    mode. Its value is not known here; the program leaves it to WeiDU, and so
    must our verdict: it was taken as accepted, 143 pairs of SCS."""
    from iemod_fetch.tp2 import parse_components
    text = ("BEGIN @61 DESIGNATED 6000\nREQUIRE_PREDICATE MOD_IS_INSTALLED \"setup-stratagems.tp2\" 5900"
            " || IS_AN_INT stratagems_component_5900_installed @16025\n"
            "BEGIN @62 DESIGNATED 6010\nREQUIRE_PREDICATE MOD_IS_INSTALLED \"setup-stratagems.tp2\" 5900 @1\n")
    six, other = parse_components(text)
    assert rm.our_verdict(six, "BGEE")[0] == rm.DECIDES
    assert rm.our_verdict(six, "BGEE", [("stratagems", 5900)])[0] == rm.ACCEPTED
    assert rm.our_verdict(other, "BGEE")[0] == rm.REFUSED


def test_a_tp2_named_for_neither_its_folder_nor_the_mod_is_in_its_folder(tmp_path):
    """questpack/aaa.tp2: in a folder of its own, so the game's folder is the
    one above, as for <mod>/<mod>.tp2 - one level too deep before. A tp2 with
    a folder of its own name beside it stays where it is (setup-mymod.tp2)."""
    wrapped = tmp_path / "x" / "o-questpack-sha"
    _tp2(wrapped / "questpack" / "aaa.tp2")
    (wrapped / "README.md").write_text("x")
    assert rm.game_root(str(tmp_path / "x"), "questpack") == str(wrapped)
    release = tmp_path / "y"
    _tp2(release / "questpack" / "aaa.tp2")
    assert rm.game_root(str(release)) == str(release)
    loose = tmp_path / "z"
    _tp2(loose / "setup-mymod.tp2")
    (loose / "mymod").mkdir()
    assert rm.game_root(str(loose)) == str(loose)
    top = tmp_path / "w"                                    # a tp2 alone on top
    _tp2(top / "aaa.tp2")
    assert rm.game_root(str(top)) == str(top)


# ------------------------------------------- the last look (3150180..86544bc)
def _zip(path, files):
    import zipfile
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)


class _Got:
    sha256 = "0" * 64


def _client(archive):
    class Client:
        def download(self, url, dest):
            shutil.copy(archive, dest)
            return _Got()
    return Client()


@pytest.mark.parametrize("files", [
    {"setup-mymod.tp2": "BEGIN ~a~\n", "mm_data/x.itm": "x"},
    {"setup-mymod.tp2": "BEGIN ~a~\n", "lang/english/setup.tra": "@1=~x~", "README.md": "x"},
    {"aaa.tp2": "BEGIN ~a~\n", "README.md": "x"},
])
def test_githubs_outer_folder_is_never_taken_for_the_mods(tmp_path, files):
    """86544bc took GitHub's o-r-sha/ for the mod's folder when no folder of
    the tp2's name was beside it: the game's folder came out a level too
    high, 0 of 6 compared, and the mod "tried" and kept. download() knows the
    address: a forge's archive loses its one outer folder before the search."""
    wrapped, plain = tmp_path / "w.zip", tmp_path / "p.zip"
    _zip(wrapped, {f"o-r-0123abc/{k}": v for k, v in files.items()})
    _zip(plain, files)
    for archive, url in ((wrapped, "https://github.com/o/r/archive/0123abc.zip"),
                         (wrapped, "https://codeload.github.com/o/r/zip/0123abc"),
                         (wrapped, "https://gitlab.com/o/r/-/archive/v1/r-v1.zip"),
                         (plain, "https://github.com/o/r/releases/download/v1/r.zip")):
        dest = tmp_path / f"d{abs(hash(url)) % 1000}-{archive.stem}"
        folder, _sha, why = rm.download(_client(archive), {"mod": "mymod", "url": url}, str(dest))
        top = os.path.join(str(dest), "mod", "o-r-0123abc") if archive == wrapped \
            else os.path.join(str(dest), "mod")
        assert why == "" and folder == top, (url, folder)


def test_a_release_with_its_mod_in_one_folder_is_not_unwrapped(tmp_path):
    """A release's zip with questpack/aaa.tp2 alone keeps its folder: only a
    forge's archive has an outer folder to lose."""
    archive = tmp_path / "r.zip"
    _zip(archive, {"questpack/aaa.tp2": "BEGIN ~a~\n"})
    folder, _sha, _why = rm.download(_client(archive), {
        "mod": "questpack", "url": "https://example.org/questpack.zip"}, str(tmp_path / "d"))
    assert folder == os.path.join(str(tmp_path / "d"), "mod")


def test_a_mod_with_nothing_compared_is_neither_tried_nor_kept(tmp_path):
    """b: 0 compared is no result: "not tried", with why, and not cached."""
    cache: dict = {}
    line = {"mod": "m", "url": "https://example.org/m.zip", "group": 0}
    archive = tmp_path / "m.zip"
    _zip(archive, {"m/m.tp2": "BEGIN ~a~\n"})
    box = lambda name, mods: {"components": 3, "calls": 10, "compared": 0,  # noqa: E731
                              "verdicts": {"BGEE: refused": 3}, "differ": [], "not_tried": []}
    out = rm.test_group([line], group=0, of=14, weidu="w", scratch=str(tmp_path / "s"),
                        client=_client(archive), cache=cache, deadline=time.monotonic() + 60,
                        out_path=str(tmp_path / "o.json"), cache_path=str(tmp_path / "c.json"),
                        box=box)
    assert out[0]["status"] == "not tried" and "nothing" in out[0]["why"]
    assert cache == {}




@pytest.mark.skipif(not _docker(), reason="needs Docker")
def test_the_mod_cannot_trace_signal_or_read_the_real_box(tmp_path):
    """4, measured with the real box_main: from the mod's own code, ptrace
    attach, SIGSTOP, SIGTERM, SIGINT and SIGKILL on the box's python, and
    /proc/<box>/mem, environ and fd/1 - each fails or does nothing, and the
    box still gives its answer, with its secret. The jobs run the same,
    `real_mods.py probe`, after building the box, and stop if it fails."""
    assert rm.probe_box(str(tmp_path)) == []


def test_the_summary_opens_in_plain_words_for_the_owner():
    """The owner reads each night how many were tried, how many could not be
    and why, and how many differ - a mod not tried never reads as passed."""
    results = [
        {"mod": "a", "status": "tried", "compared": 3, "differ": [{"component": 1}]},
        {"mod": "b", "status": "tried", "compared": 2, "differ": []},
        {"mod": "c", "status": "not tried", "why": "not downloaded: HTTP 404"},
        {"mod": "d", "status": "not tried", "why": "over 300 MB, and no git repository for its tp2"},
        {"mod": "e", "status": "not tried", "why": "nothing compared: every verdict was WeiDU's"},
        {"mod": "f", "status": "not tried", "why": "the job's time ran out before it"},
        {"mod": "g", "status": "not tried", "why": "the container did not end in 40 min"},
        {"mod": "h", "status": "not tried", "why": "our error: KeyError"},
        {"mod": "i", "status": "not tried", "why": "a Windows game's only"},
    ]
    first = rm.summary(results).split("\n\n")[1]
    assert first.startswith("In plain words: 2 mods tried, 1 with a difference; 7 could not be "
                            "tried - "), first
    for said in ("2 could not be downloaded", "1 had nothing to compare", "2 ran out of time",
                 "1 our own error", "1 needs Windows"):
        assert said in first, (said, first)
    assert "A mod not tried is not a mod that passed." in first


# ------------------------------------------- the reviewer's five lines (bec5afc)
# what real_mods.py imports to fetch and count, never to judge a component
# what fetches, unpacks or names, never a verdict: readypresets only prints a
# ready preset's list for its notes, in the plans' results
_NOT_JUDGING = {"net", "catalogues", "datasync", "archives", "manifest", "resolvers",
                "readypresets"}


def _project_imports(path: str) -> set[str]:
    import ast
    found = set()
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level and node.module:
                found.add(node.module.split(".")[0])
            elif node.level:
                found.update(a.name for a in node.names)
            elif node.module and node.module.split(".")[0] == "iemod_fetch" and "." in node.module:
                found.add(node.module.split(".")[1])
    package = os.path.join(HERE, os.pardir, "iemod_fetch")
    return {m for m in found if os.path.exists(os.path.join(package, f"{m}.py"))}


def test_the_judges_version_covers_every_module_a_verdict_comes_from():
    """1: JUDGE left out predicates.py and weidu_lex.py - a fix there did not
    try the cached mods again. The modules are found from the imports
    themselves, from real_mods.py down, and each must be in JUDGE."""
    package = os.path.join(HERE, os.pardir, "iemod_fetch")
    todo = _project_imports(os.path.join(HERE, os.pardir, "tools", "real_mods.py")) - _NOT_JUDGING
    seen: set[str] = set()
    while todo:
        module = todo.pop()
        if module not in seen:
            seen.add(module)
            todo |= _project_imports(os.path.join(package, f"{module}.py")) - seen
    missing = {f"iemod_fetch/{m}.py" for m in seen} - set(rm.JUDGE)
    assert not missing, missing
    assert "tools/real_mods.py" in rm.JUDGE and "tools/real_mods.Dockerfile" in rm.JUDGE


def test_a_left_out_mod_inside_another_archive_is_not_run(tmp_path):
    """2: BGGO may come inside another entry's archive: box_mod ran every
    tp2 it found. A tp2 left out is not run, and the answer says so."""
    mod = mod_tree(tmp_path / "mod")
    (tmp_path / "mod" / "bggo").mkdir()
    (tmp_path / "mod" / "bggo" / "bggo.tp2").write_text(TP2)
    out = rm.box_mod(fake_weidu(tmp_path / "weidu"), mod, str(tmp_path / "work"),
                     time.monotonic() + 60)
    assert out["components"] == 3 and out["calls"] == 1 + 3 * 3       # mymod's alone
    assert {"tp2": "bggo/bggo.tp2", "why": rm.LEFT_OUT["bggo"]} in out["not_tried"]


def test_a_mod_tried_in_part_is_said_so_and_not_kept(tmp_path):
    """4: 1 compared and 5 "not tried" was kept as "tried", against point 7
    of the ADR. It is "tried in part", never kept, and the summary says so."""
    cache: dict = {}
    line = {"mod": "m", "url": "https://example.org/m.zip", "group": 0}
    archive = tmp_path / "m.zip"
    _zip(archive, {"m/m.tp2": "BEGIN ~a~\n"})
    box = lambda name, mods: {"components": 2, "calls": 7, "compared": 1,  # noqa: E731
                              "verdicts": {"BGEE: refused": 1, "BGEE: not tried": 5},
                              "differ": [], "not_tried": []}
    out = rm.test_group([line], group=0, of=14, weidu="w", scratch=str(tmp_path / "s"),
                        client=_client(archive), cache=cache, deadline=time.monotonic() + 60,
                        out_path=str(tmp_path / "o.json"), cache_path=str(tmp_path / "c.json"),
                        box=box)
    assert out[0]["status"] == "tried in part" and "5 of 6" in out[0]["why"]
    assert cache == {}
    text = rm.summary(out)
    assert "1 mods tried, 1 of them only in part" in text
    assert "tried in part: m" in text


# ------------------------------------------- the plans: a preset's own file, four counts
_SELECTION = {"schema_version": 1, "installs": [
    {"game": "BGEE", "components": [
        {"tp2": "DlcMerger/DlcMerger.tp2", "component": 1, "language": 6},
        {"tp2": "DlcMerger/DlcMerger.tp2", "component": 10, "language": 6},
        {"tp2": "eefixpack/setup-eefixpack.tp2", "component": 0, "language": 0}]},
    {"game": "EET", "components": [
        {"tp2": "EET/EET.tp2", "component": 0, "language": 8},
        {"tp2": "hps_portraits_project/hps_portraits_project.tp2", "component": 0,
         "language": 0}]}]}


def test_a_plan_is_read_from_a_presets_own_file_or_said_missing(tmp_path):
    """C1 is to be the native Linux preset the owner is offered, read from its
    own selection.json - never a second copy. A file not there is said so,
    and the plan is not tried."""
    ready = tmp_path / "iemod_fetch" / "ready"
    ready.mkdir(parents=True)
    raw = json.dumps(_SELECTION).encode()
    (ready / "eet-infinity-ui-linux.json").write_bytes(raw)
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([
        {"name": "C1", "preset": "iemod_fetch/ready/eet-infinity-ui-linux.json"},
        {"name": "C9", "preset": "iemod_fetch/ready/gone.json"},
        {"name": "A", "steps": [{"game": "BGEE", "tp2": "x/x.tp2", "components": [0]}]}]))
    loaded = {p["name"]: p for p in rm.load_plans(str(plans), root=str(tmp_path))}
    assert rm.plan_steps(loaded["C1"]) == [
        ("BGEE", "DlcMerger/DlcMerger.tp2", 1, 6), ("BGEE", "DlcMerger/DlcMerger.tp2", 10, 6),
        ("BGEE", "eefixpack/setup-eefixpack.tp2", 0, 0), ("EET", "EET/EET.tp2", 0, 8),
        ("EET", "hps_portraits_project/hps_portraits_project.tp2", 0, 0)]
    import hashlib
    assert loaded["C1"]["fingerprint"] == hashlib.sha256(raw).hexdigest()[:12]
    assert loaded["C9"]["missing"] == "preset file not there: iemod_fetch/ready/gone.json"
    assert rm.plan_steps(loaded["C9"]) == []
    assert len(loaded["A"]["fingerprint"]) == 12


def test_a_plans_result_tells_installed_stopped_refused_and_not_tried_apart():
    """With no game, "accepted" is not "installed without errors": the four
    are counted apart, with the differences from WeiDU, in one plain line for
    the notes - date, WeiDU's version, the list's fingerprint. Never "whole":
    at most "every step was tried"."""
    plan = {"plan": "C1", "steps": 6, "listed": 6, "same": 4, "fingerprint": "0123456789ab",
            "verdicts": {"BGEE: accepted": 2, f"BGEE: {rm.ACCEPTED_THEN_ERROR}": 1,
                         "EET: refused": 1, f"EET: {rm.ABORTED}": 1},
            "differ": [{"tp2": "a/a.tp2", "component": 1}], "not_tried": [],
            "missing": [{"mod": "hps_portraits_project", "why": "over 1024 MB"}]}
    line = rm.plan_in_plain_words(plan, today="2026-12-31")
    assert line == ("Plan C1 (list 0123456789ab), 2026-12-31, WeiDU 251: 6 steps - 2 installed "
                    "to the end, 1 stopped by an error (there is no game here), 2 refused, 1 "
                    "not tried; 3 accepted by their condition; 1 differs from WeiDU. Partial: "
                    "hps_portraits_project not tried (over 1024 MB).")
    tried = dict(plan, missing=[], steps=5, listed=5)
    assert rm.plan_in_plain_words(tried, today="2026-12-31").endswith(
        "1 differs from WeiDU. Every step was tried.")
    assert "Whole" not in rm.plan_in_plain_words(tried, today="x")
    steps_left = dict(plan, missing=[])                       # the other cause: a step not tried
    assert rm.plan_in_plain_words(steps_left, "x").endswith(" Partial: 1 step not tried.")
    today = time.strftime("%Y-%m-%d", time.gmtime())
    assert rm.md(rm.plan_in_plain_words(plan, today), 600) in rm.summary([plan])   # rendered


@pytest.mark.parametrize("change, why", [
    ({"steps": 0, "listed": 0, "verdicts": {}}, "no step"),
    ({"steps": 2, "listed": 6}, "the box counted 2 steps, the list has 6"),
    ({"steps": 2, "listed": 2}, "5 verdicts for 2 steps"),
    ({"error": "the box ended with code 137: its answer is not taken", "verdicts": {}},
     "code 137")])
def test_a_plan_that_did_not_run_as_listed_is_an_error_never_a_result(change, why):
    plan = {"plan": "C1", "steps": 6, "listed": 6, "fingerprint": "f",
            "verdicts": {"BGEE: accepted": 5}, "differ": [], "not_tried": [], "missing": []}
    plan.update(change)
    line = rm.plan_in_plain_words(plan, "x")
    assert why in line and "not tried as listed" in line and "installed" not in line, line
    assert not rm.plan_ran(plan)



def test_a_plans_mod_had_only_as_its_tp2s_leaves_the_plan_not_whole(tmp_path, monkeypatch):
    """HPS Portraits is 772 MB, over the cap: had as its tp2s alone it cannot
    be installed, so the plan names it not tried and is never whole. A plan
    whose preset file is not there is not run at all."""
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([
        {"name": "C1", "steps": [{"game": "EET", "tp2": "hps/hps.tp2", "components": [0]},
                                 {"game": "EET", "tp2": "m/m.tp2", "components": [0]}]},
        {"name": "C9", "preset": "iemod_fetch/ready/gone.json"}]))
    lines = [{"mod": "hps", "url": "u1"}, {"mod": "m", "url": "u2"}]

    def download(client, line, dest):
        folder = os.path.join(dest, "mod")
        os.makedirs(os.path.join(folder, line["mod"]))
        return folder, "0" * 64, "tp2 only" if line["mod"] == "hps" else ""
    ran = []
    monkeypatch.setattr(rm, "download", download)
    monkeypatch.setattr(rm, "run_box", lambda command, name, seconds: ran.append(name) or {
        "steps": 2, "same": 1, "verdicts": {"EET: accepted": 1}, "differ": [],
        "not_tried": [{"tp2": "hps/hps.tp2", "component": 0, "game": "EET",
                       "why": "the mod could not be had"}]})

    class Args:
        weidu = "w"
    Args.plans = str(plans)
    out = rm.test_plans(Args, lines, None, str(tmp_path / "s"), time.monotonic() + 3600)
    by = {r["plan"]: r for r in out if "plan" in r}
    assert len(ran) == 1                                          # C9 is not run
    assert by["C9"]["error"] == "preset file not there: iemod_fetch/ready/gone.json"
    assert by["C1"]["missing"] == [{"mod": "hps", "why": "over 300 MB: only its tp2s could "
                                                        "be had"}]
    assert "Partial: hps not tried" in rm.plan_in_plain_words(by["C1"], "x")


def test_a_plans_mods_have_room_of_their_own():
    """HPS Portraits, 772 MB, never fit the 300 MB of a mod alone: a plan's
    mods are downloaded up to PLAN_MAX_BYTES, and a plan's box has the room
    for every mod of it at once - the tmpfs counts against its memory."""
    assert rm.PLAN_MAX_BYTES >= 1024 * 2**20 > 772 * 2**20 > rm.MAX_BYTES
    alone = rm.box_command("n", "w", "m")
    plan = rm.box_command("n", "w", "m", plan="p.json")
    assert "/work:rw,size=3g,mode=1777" in alone and "4g" in alone
    assert "/work:rw,size=6g,mode=1777" in plan
    assert plan[plan.index("--memory") + 1] == "8g" == plan[plan.index("--memory-swap") + 1]
    assert rm.polite_client(None, max_bytes=rm.PLAN_MAX_BYTES).max_bytes == rm.PLAN_MAX_BYTES


def test_a_plans_mods_had_are_not_said_not_tried_and_their_size_is_said():
    """The plans' job lists the mods it had for its plans: they were said
    "not tried", with no why. They are had, with the room they took - which
    the first run is to measure for HPS."""
    text = rm.summary([{"mod": "eet", "status": "had", "why": "", "unpacked_mb": 216},
                       {"mod": "tod", "status": "had", "why": "", "unpacked_mb": 48},
                       {"mod": "hps", "status": "not tried", "why": "over 1024 MB"}])
    assert "not tried: eet" not in text and "not tried: tod" not in text
    assert "The plans' mods: 2 had, 264 MB unpacked" in text
    assert "1 could not be tried - 1 could not be downloaded" in text


def test_what_the_groups_first_asks_and_we_cannot_work_out_is_weidus():
    """After #228 a component's group's first is asked of it too: a condition
    of the first not known here leaves the component to WeiDU, and one the
    first cannot read makes it WeiDU's - never taken for accepted."""
    from iemod_fetch.tp2 import parse_components
    first, second = parse_components(
        "BEGIN ~a~ DESIGNATED 1 SUBCOMPONENT ~G~\n"
        "REQUIRE_PREDICATE IS_AN_INT m_flag ~x~\n"
        "BEGIN ~b~ DESIGNATED 2 SUBCOMPONENT ~G~\n")
    assert second.leader is first
    assert rm.our_verdict(second, "BGEE")[0] == rm.DECIDES
    unread = Tp2Component(number=1, group="H", unread=1)
    assert rm.our_verdict(Tp2Component(number=2, group="H", leader=unread), "BGEE")[0] \
        == rm.DECIDES


def test_a_preset_file_that_is_bad_or_outside_the_repository_is_that_plans_error(tmp_path):
    """4, 5: a malformed preset stopped the census and the night; a path
    with .., absolute or through a link reached outside the repository."""
    ready = tmp_path / "repo" / "iemod_fetch" / "ready"
    ready.mkdir(parents=True)
    (ready / "bad.json").write_text("{not json")
    (ready / "keys.json").write_text('{"installs": [{"game": "EET"}]}')
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(_SELECTION))
    os.symlink(outside, ready / "link.json")
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": n, "preset": p} for n, p in (
        ("bad", "iemod_fetch/ready/bad.json"), ("keys", "iemod_fetch/ready/keys.json"),
        ("up", "../outside.json"), ("abs", str(outside)), ("link", "iemod_fetch/ready/link.json"))]))
    by = {p["name"]: p for p in rm.load_plans(str(plans), root=str(tmp_path / "repo"))}
    assert "could not be read" in by["bad"]["missing"] and "could not be read" in by["keys"]["missing"]
    for name in ("up", "abs", "link"):
        assert "outside the repository" in by[name]["missing"], name
        assert by[name]["steps"] == []
    assert rm.plan_mods(by.values()) == set()


def test_the_plans_mods_are_in_the_census_and_the_cap_is_the_plans_alone(tmp_path, monkeypatch):
    """The census resolves the plans' mods, a preset's included; the 1 GiB
    cap is given to the plans' job, never to a group's."""
    ready = tmp_path / "iemod_fetch" / "ready"
    ready.mkdir(parents=True)
    (ready / "p.json").write_text(json.dumps(_SELECTION))
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": "C1", "preset": "iemod_fetch/ready/p.json"}]))
    assert rm.plan_mods(rm.load_plans(str(plans), root=str(tmp_path))) == {
        "dlcmerger", "eefixpack", "eet", "hps_portraits_project"}
    caps = []
    monkeypatch.setattr(rm, "polite_client", lambda token, polite=None, max_bytes=rm.MAX_BYTES:
                        caps.append(max_bytes) or None)
    monkeypatch.setattr(rm, "test_plans", lambda *a, **k: [])
    monkeypatch.setattr(rm, "test_group", lambda *a, **k: [])
    census = tmp_path / "census.json"
    census.write_text(json.dumps({"mods": []}))
    rm.main(["test", "--census", str(census), "--weidu", "w", "--scratch", str(tmp_path),
             "--plans", str(plans), "--out", str(tmp_path / "o.json")])
    rm.main(["test", "--census", str(census), "--weidu", "w", "--scratch", str(tmp_path),
             "--group", "3", "--of", "14", "--out", str(tmp_path / "g.json")])
    assert caps == [rm.PLAN_MAX_BYTES, rm.MAX_BYTES]


def test_a_plan_moves_only_the_folders_it_needs_and_names_a_clash(tmp_path, monkeypatch):
    """3: three mods each with a docs/ or .github/ folder on top - the second
    move raised and every plan was lost; a mod shipping b/ put the real b in
    b/b, said had. Only the plan's own folders are moved; a clash is named."""
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": "C1", "steps": [
        {"game": "EET", "tp2": "a/a.tp2", "components": [0]},
        {"game": "EET", "tp2": "b/b.tp2", "components": [0]},
        {"game": "EET", "tp2": "c/c.tp2", "components": [0]}]}]))
    lines = [{"mod": m, "url": f"u-{m}"} for m in ("a", "b", "c")]

    def download(client, line, dest):
        folder = os.path.join(dest, "mod")
        for top in (line["mod"], "docs", ".github") + (("b",) if line["mod"] == "a" else ()):
            os.makedirs(os.path.join(folder, top), exist_ok=True)
            with open(os.path.join(folder, top, f"from-{line['mod']}"), "w") as fh:
                fh.write("x")
        return folder, "0" * 64, ""
    monkeypatch.setattr(rm, "download", download)
    seen = {}

    def box(command, name, seconds):
        root = next(a for a in command if a.endswith(":/mods:ro")).rsplit(":", 2)[0]
        seen.update({n: sorted(os.listdir(os.path.join(root, n))) for n in os.listdir(root)})
        return {"steps": 3, "same": 3, "verdicts": {"EET: accepted": 3}, "differ": [],
                "not_tried": []}
    monkeypatch.setattr(rm, "run_box", box)

    class Args:
        weidu = "w"
        plans = str(tmp_path / "plans.json")
        out = str(tmp_path / "o.json")
    out = rm.test_plans(Args, lines, None, str(tmp_path / "s"), time.monotonic() + 3600)
    assert set(seen) == {"a", "b", "c"} and seen["b"] == ["from-b"], seen
    plan = next(r for r in out if "plan" in r)
    assert plan["fingerprint"] and plan["listed"] == 3
    assert json.loads((tmp_path / "o.json").read_text()) == out          # written as it went


def test_the_plans_downloads_end_in_time(tmp_path, monkeypatch):
    """9: the downloads end before the boxes' time: each mod after is named,
    and the results are written. (A plan's room: counted per plan and per
    game copy, below.)"""
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": "C1", "steps": [
        {"game": "EET", "tp2": f"{m}/{m}.tp2", "components": [0]} for m in ("a", "b")]}]))
    lines = [{"mod": m, "url": f"u-{m}"} for m in ("a", "b")]
    monkeypatch.setattr(rm, "run_box", lambda *a: {"error": "the box ended with code 137: its "
                                                            "answer is not taken"})
    monkeypatch.setattr(rm, "download", lambda c, line, dest: pytest.fail("downloaded"))

    class Args:
        weidu = "w"
        plans = str(tmp_path / "plans.json")
        out = str(tmp_path / "o.json")
    late = rm.test_plans(Args, lines, None, str(tmp_path / "s"), time.monotonic() + 60)
    assert all("time ran out" in r["why"] for r in late if "mod" in r)
    plan = next(r for r in late if "plan" in r)
    assert not rm.plan_ran(plan) and "code 137" in rm.plan_in_plain_words(plan, "x")


def test_the_plans_job_fails_when_a_plan_did_not_run(tmp_path, monkeypatch):
    """2: no plan ran - a preset missing, a box ended 137 - and the job was
    green. The results are written, then the job ends with 1."""
    monkeypatch.setattr(rm, "polite_client", lambda *a, **k: None)
    monkeypatch.setattr(rm, "test_plans", lambda *a, **k: [
        {"plan": "C1", "error": "preset file not there: x.json", "steps": 0}])
    census = tmp_path / "census.json"
    census.write_text(json.dumps({"mods": []}))
    code = rm.main(["test", "--census", str(census), "--weidu", "w", "--scratch", str(tmp_path),
                    "--plans", str(tmp_path / "p.json"), "--out", str(tmp_path / "o.json")])
    assert code == 1 and json.loads((tmp_path / "o.json").read_text())[0]["plan"] == "C1"


def test_the_summary_keeps_a_plans_own_fields_from_its_file(tmp_path):
    """The summary job reads the results from their file: a plan's list
    length, its fingerprint and the mods it could not have were dropped."""
    results = tmp_path / "results-plans.json"
    results.write_text(json.dumps([{"plan": "C1", "steps": 1, "listed": 1, "same": 1,
                                    "fingerprint": "0123456789ab",
                                    "verdicts": {"EET: accepted": 1}, "differ": [],
                                    "not_tried": [],
                                    "missing": [{"mod": "hps", "why": "over 1024 MB"}]}]))
    out = io.StringIO()
    import contextlib
    with contextlib.redirect_stdout(out):
        assert rm.main(["summary", str(results)]) == 0
    assert "0123456789ab" in out.getvalue() and "hps not tried" in out.getvalue()


# ------------------------------------------- the plans, re-read (0c5f9a2)
def _plans_args(tmp_path, steps, name="C1"):
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": name, "steps": steps}]))

    class Args:
        weidu = "w"
        out = str(tmp_path / "o.json")
    Args.plans = str(plans)
    return Args


def _archive_with(tops):
    def download(client, line, dest):
        folder = os.path.join(dest, "mod")
        for top in tops(line["mod"]):
            os.makedirs(os.path.join(folder, top), exist_ok=True)
            with open(os.path.join(folder, top, "f"), "w") as fh:
                fh.write("x" * 1000)
        return folder, "0" * 64, ""
    return download


def test_eet_end_beside_eet_in_its_archive_is_had_when_it_has_no_line_of_its_own(tmp_path,
                                                                                monkeypatch):
    """N1: EET_end/ comes beside EET/ in EET's archive (ADR-0075); with no
    census line of its own it was thrown away, "not in the census". A top
    folder named as another mod the plans want, with no line of its own, is
    had from that archive - and BGGO stays left out wherever it comes."""
    args = _plans_args(tmp_path, [{"game": "EET", "tp2": t, "components": [0]} for t in (
        "EET/EET.tp2", "EET_end/EET_end.tp2", "bggo/bggo.tp2")])
    monkeypatch.setattr(rm, "download", _archive_with(lambda mod: ("EET", "EET_end", "bggo")))
    seen = {}
    monkeypatch.setattr(rm, "run_box", lambda command, name, seconds: seen.update(
        mods=sorted(os.listdir(next(a for a in command if a.endswith(":/mods:ro"))
                               .rsplit(":", 2)[0]))) or {
        "steps": 3, "same": 2, "verdicts": {"EET: accepted": 2}, "differ": [], "not_tried": []})
    out = rm.test_plans(args, [{"mod": "EET", "url": "u"}], None, str(tmp_path / "s"),
                        time.monotonic() + 3600)
    by = {r["mod"]: r for r in out if "mod" in r}
    assert by["eet_end"]["status"] == "had" and "eet" in by["eet_end"]["why"]
    assert by["bggo"]["status"] == "not tried" and seen["mods"] == ["EET", "EET_end"]


def test_the_first_census_line_of_a_mod_is_the_plans_not_the_last(tmp_path, monkeypatch):
    """EET and EET_end each have two lines: Gibberlings3's, and EET_Android's
    after it. The plans took the last; they take the first, the catalogue's."""
    args = _plans_args(tmp_path, [{"game": "EET", "tp2": "EET/EET.tp2", "components": [0]}])
    asked = []

    def download(client, line, dest):
        asked.append(line["url"])
        return _archive_with(lambda mod: ("EET",))(client, line, dest)
    monkeypatch.setattr(rm, "download", download)
    monkeypatch.setattr(rm, "run_box", lambda *a: {"steps": 1, "same": 1, "differ": [],
                                                   "verdicts": {"EET: accepted": 1},
                                                   "not_tried": []})
    rm.test_plans(args, [{"mod": "EET", "url": "gibberlings3"}, {"mod": "EET", "url": "android"}],
                  None, str(tmp_path / "s"), time.monotonic() + 3600)
    assert asked == ["gibberlings3"]


def test_a_folder_two_archives_both_bring_is_had_once_and_the_clash_named(tmp_path,
                                                                          monkeypatch):
    args = _plans_args(tmp_path, [{"game": "EET", "tp2": f"{m}/{m}.tp2", "components": [0]}
                                  for m in ("a", "b", "c")])
    monkeypatch.setattr(rm, "download", _archive_with(lambda mod: (mod, "c")))
    monkeypatch.setattr(rm, "run_box", lambda *a: {"steps": 3, "same": 3, "differ": [],
                                                   "verdicts": {"EET: accepted": 3},
                                                   "not_tried": []})
    out = rm.test_plans(args, [{"mod": "a", "url": "u"}, {"mod": "b", "url": "v"}], None,
                        str(tmp_path / "s"), time.monotonic() + 3600)
    c = [r for r in out if r.get("mod") == "c"]
    assert [r["status"] for r in c] == ["had"]
    assert any("c is there already" in r.get("clash", "") for r in out if r.get("mod") == "b")


def test_a_plan_with_no_verdict_did_not_run(tmp_path):
    """N2: every download failed, the census empty, no time left: 0 verdicts
    was a plan run, and green."""
    plan = {"plan": "C1", "steps": 3, "listed": 3, "verdicts": {}, "differ": [],
            "not_tried": [{"tp2": "a/a.tp2", "component": 0, "game": "EET",
                           "why": "the mod could not be had"}] * 3, "missing": []}
    assert not rm.plan_ran(plan) and "no verdict" in rm.plan_in_plain_words(plan, "x")


def test_a_plans_room_is_counted_per_game_copy_and_per_plan(tmp_path, monkeypatch):
    """N3: the box copies a mod once per game it is on: a plan needs the sum
    over its games, and the plans are counted apart, never together."""
    args = _plans_args(tmp_path, [{"game": g, "tp2": "a/a.tp2", "components": [0]}
                                  for g in ("BGEE", "EET")])
    monkeypatch.setattr(rm, "download", _archive_with(lambda mod: (mod,)))
    ran = []
    monkeypatch.setattr(rm, "run_box", lambda *a: ran.append(1) or {
        "steps": 2, "same": 2, "differ": [], "verdicts": {"EET: accepted": 2}, "not_tried": []})
    monkeypatch.setattr(rm, "PLAN_TOTAL_BYTES", 1500)       # 1000 bytes a copy, two copies
    out = rm.test_plans(args, [{"mod": "a", "url": "u"}], None, str(tmp_path / "s"),
                        time.monotonic() + 3600)
    plan = next(r for r in out if "plan" in r)
    assert ran == [] and "2000 bytes" in plan["error"] and not rm.plan_ran(plan)
    monkeypatch.setattr(rm, "PLAN_TOTAL_BYTES", 2000)
    out = rm.test_plans(args, [{"mod": "a", "url": "u"}], None, str(tmp_path / "s2"),
                        time.monotonic() + 3600)
    assert ran == [1]


def test_a_step_not_tried_is_said_with_the_boxs_own_reason():
    """N5: "Partial: 5 steps not tried" said not why."""
    plan = {"plan": "C1", "steps": 6, "listed": 6, "fingerprint": "f",
            "verdicts": {"EET: accepted": 1}, "differ": [], "missing": [],
            "not_tried": [{"tp2": "h/h.tp2", "component": n, "game": "EET",
                           "why": "the mod could not be had"} for n in range(4)]
            + [{"tp2": "t/t.tp2", "component": 0, "game": "EET", "why": "the plan's time ran out"},
               {"tp2": "s/s.tp2", "component": 0, "game": "EET", "why": "WeiDU skipped it"}]}
    assert rm.plan_in_plain_words(plan, "x").endswith(
        "Partial: 5 steps not tried (4 the mod could not be had; 1 the plan's time ran out).")


def test_a_preset_with_a_number_too_big_or_too_deep_is_that_plans_error(tmp_path):
    ready = tmp_path / "iemod_fetch" / "ready"
    ready.mkdir(parents=True)
    (ready / "big.json").write_text('{"installs": [{"game": "EET", "components": [{"tp2": "a/a.tp2", '
                                    '"component": 1e999}]}]}')
    (ready / "deep.json").write_text("[" * 100000 + "]" * 100000)
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": n, "preset": f"iemod_fetch/ready/{n}.json"}
                                 for n in ("big", "deep")]))
    by = {p["name"]: p for p in rm.load_plans(str(plans), root=str(tmp_path))}
    assert all("could not be read" in by[n]["missing"] for n in ("big", "deep"))


def test_the_census_resolves_a_presets_mods(tmp_path, monkeypatch):
    """also = plan_mods(...) in the census: a preset's mods resolved too."""
    ready = tmp_path / "iemod_fetch" / "ready"
    ready.mkdir(parents=True)
    (ready / "p.json").write_text(json.dumps(_SELECTION))
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": "C1", "preset": "iemod_fetch/ready/p.json"}]))
    asked = {}
    monkeypatch.setattr(rm, "ROOT", str(tmp_path))
    monkeypatch.setattr(rm, "polite_client", lambda *a, **k: None)
    monkeypatch.setattr(rm, "catalogue_entries", lambda d: ([], []))
    monkeypatch.setattr(rm, "census", lambda entries, resolve, head, groups=None, of=14, also=():
                        asked.update(also=set(also)) or [])
    rm.main(["census", "--out", str(tmp_path / "c.json"), "--plans", str(plans)])
    assert asked["also"] == {"dlcmerger", "eefixpack", "eet", "hps_portraits_project"}


def test_the_census_counts_keep_host_names_and_the_reason_left_out():
    """The first run by hand: "its links are on hosts this job never reads
    (www.gibberlingsNnet)" - the numbers folded ate a host's digit and dot -
    and BGGO's "not tried: left out, waiting for the owner" said "not tried"."""
    lines = [{"mod": "a", "games": "EE", "why": "its links are on hosts this job never reads "
                                                "(www.gibberlings3.net)"},
             {"mod": "bggo", "games": "EE", "why": "not tried: left out, waiting for the owner"},
             {"mod": "c", "games": "EE", "why": "not resolved: HTTP 404 on 12 tries"},
             {"mod": "d", "games": "EE", "why": "not resolved: HTTP 404 on 3 tries"}]
    text = "\n".join(rm.counted(lines))
    assert rm.md("(www.gibberlings3.net)") in text
    assert "left out, waiting for the owner" in text
    assert "not tried: 2 - not resolved" in text


def test_a_groups_first_night_has_an_empty_earlier_cache_not_a_missing_one(tmp_path, monkeypatch):
    """The first run by hand: "Artifact not found for name: real-mods-prior-0"
    as an error, for a group with no earlier run. The prior job writes an
    empty cache.json then, which the group's job finds and reads as nothing."""
    monkeypatch.setattr(rm, "prior", lambda group, out_dir, repo, token, **k: None)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    out = tmp_path / "prior"
    assert rm.main(["prior", "--group", "0", "--out", str(out)]) == 0
    assert json.loads((out / "cache.json").read_text()) == {}
    assert rm.valid_cache({}) == {}


def test_where_each_mod_came_from_is_said_and_the_undownloadable_by_host(tmp_path, monkeypatch):
    """The plans ran EET from EET_Android, and no one could see it: each
    plan says where each of its mods came from, and the summary says by host
    what could not be downloaded here."""
    args = _plans_args(tmp_path, [{"game": "EET", "tp2": "EET/EET.tp2", "components": [0]}])
    monkeypatch.setattr(rm, "download", _archive_with(lambda mod: ("EET",)))
    monkeypatch.setattr(rm, "run_box", lambda *a: {"steps": 1, "same": 1, "differ": [],
                                                   "verdicts": {"EET: accepted": 1},
                                                   "not_tried": []})
    url = "https://github.com/Gibberlings3/EET/archive/abc.zip"
    out = rm.test_plans(args, [{"mod": "EET", "url": url}], None, str(tmp_path / "s"),
                        time.monotonic() + 3600)
    plan = next(r for r in out if "plan" in r)
    assert plan["sources"] == [{"mod": "eet", "url": url}]
    text = rm.summary(out + [
        {"mod": "x", "status": "not tried", "why": "not downloaded: HTTP 404",
         "url": "https://www.example.org/x.zip"},
        {"mod": "y", "status": "not tried", "why": "not downloaded: HTTP 403",
         "url": "https://www.example.org/y.zip"},
        {"mod": "z", "status": "not tried", "why": "not downloaded: timed out",
         "url": "https://other.example/z.zip"}])
    assert rm.md("eet from https://github.com/Gibberlings3/EET/archive/abc.zip") in text
    assert "Not downloadable here, by host: www.example.org 2, other.example 1" in text
    kept = rm._plan_fields({"sources": plan["sources"]})
    assert kept["sources"] == plan["sources"]


# ------------------------------------------- the plans' second review, round one
def test_the_plans_take_the_line_the_catalogue_would_and_a_failed_one_is_not_had(tmp_path,
                                                                                monkeypatch):
    """E1: the first line was luck. EET's own line failed (502), EET_Android's
    was fine, and the plan ran EET_Android, green. The catalogue's rule picks
    the line - the repository named after the mod first - before the failed
    lines are dropped; a chosen line that failed leaves the mod not had."""
    args = _plans_args(tmp_path, [{"game": "EET", "tp2": "EET/EET.tp2", "components": [0]}])
    asked = []

    def download(client, line, dest):
        asked.append(line["url"])
        return _archive_with(lambda mod: ("EET",))(client, line, dest)
    monkeypatch.setattr(rm, "download", download)
    monkeypatch.setattr(rm, "run_box", lambda *a: {"steps": 1, "same": 1, "differ": [],
                                                   "verdicts": {"EET: accepted": 1},
                                                   "not_tried": []})
    android = {"mod": "EET", "repo": "Someone/EET_Android", "url": "android"}
    own = {"mod": "EET", "repo": "Gibberlings3/EET", "url": "g3"}
    rm.test_plans(args, [android, own], None, str(tmp_path / "s"), time.monotonic() + 3600)
    assert asked == ["g3"]                                  # not the first line: the rule's
    asked.clear()
    failed = {"mod": "EET", "repo": "Gibberlings3/EET",
              "why": "not resolved: HTTP Error 502: Bad Gateway"}
    (tmp_path / "again").mkdir()
    again = _plans_args(tmp_path / "again", [{"game": "EET", "tp2": "EET/EET.tp2",
                                              "components": [0]}])
    out = rm.test_plans(again, [android, failed], None, str(tmp_path / "t"),
                        time.monotonic() + 3600)
    assert asked == []
    eet = next(r for r in out if r.get("mod") == "eet")
    assert eet["status"] == "not tried" and "502" in eet["why"]
    plan = next(r for r in out if "plan" in r)
    assert plan["missing"] == [{"mod": "eet", "why": eet["why"]}]


def test_the_plans_are_given_the_census_lines_that_failed_too(tmp_path, monkeypatch):
    """E1: the failed lines were dropped before the plans could choose."""
    monkeypatch.setattr(rm, "polite_client", lambda *a, **k: None)
    got = {}
    monkeypatch.setattr(rm, "test_plans", lambda args, lines, *a: got.update(lines=lines) or [])
    census = tmp_path / "census.json"
    census.write_text(json.dumps({"mods": [{"mod": "EET", "repo": "G/EET", "why": "502"},
                                           {"mod": "EET", "repo": "S/EET_Android", "url": "u"}]}))
    rm.main(["test", "--census", str(census), "--weidu", "w", "--scratch", str(tmp_path),
             "--plans", str(tmp_path / "p.json"), "--out", str(tmp_path / "o.json")])
    assert [ln["repo"] for ln in got["lines"]] == ["G/EET", "S/EET_Android"]


def test_a_census_line_keeps_its_repository_when_it_fails():
    """E1: the rule needs the repository of a line that did not resolve."""
    class Entry:
        tp2, name, games, urls, github = "EET", "EET", ["EET"], ["https://github.com/G/EET"], "G/EET"

    def resolve(entry):
        raise RuntimeError("HTTP Error 502: Bad Gateway")
    line = rm.census([Entry], resolve, lambda url: (None, None), of=14)[0]
    assert line["repo"] == "G/EET" and "502" in line["why"]


def test_two_repositories_of_one_mod_have_two_cache_places():
    """E1/T3: EET and EET_Android shared the cache's place `eet`: one's
    result stood for the other's. The place is the mod and its repository."""
    own = {"mod": "EET", "repo": "Gibberlings3/EET", "url": "g3", "etag": '"1"'}
    fork = {"mod": "EET", "repo": "Someone/EET_Android", "url": "android", "etag": '"1"'}
    assert rm.cache_place(own) != rm.cache_place(fork)
    cache = {rm.cache_place(fork): {"status": "tried", "key": rm.cache_key(fork, "abc")}}
    assert rm.cached(cache, fork, "abc") and rm.cached(cache, own, "abc") is None


class _PriorClient:
    """GitHub's answers for prior(): the repository, the artifacts, the runs
    and the downloads, each of which is a function of the artifact."""

    def __init__(self, archives):
        self.archives = archives            # artifact id -> callable(dest) or an exception

    def get_json(self, url):
        if url.endswith("/repos/o/r"):
            return {"id": 1}
        if "/actions/artifacts" in url:
            return {"artifacts": [
                {"id": i, "name": "real-mods-cache-0", "expired": False,
                 "created_at": f"2026-12-{30 - i:02d}T01:00:00Z",
                 "archive_download_url": f"https://api/{i}",
                 "workflow_run": {"id": 100 + i, "head_branch": "main",
                                  "head_repository_id": 1, "repository_id": 1}}
                for i in self.archives]}
        return {"path": rm.WORKFLOW, "event": "schedule", "head_repository": {"id": 1}}

    def download(self, url, dest, require_archive=True):
        made = self.archives[int(url.rsplit("/", 1)[1])]
        if isinstance(made, Exception):
            raise made
        made(dest)


def _cache_zip(text):
    def make(dest):
        import zipfile
        with zipfile.ZipFile(dest, "w") as zf:
            zf.writestr("cache.json", text)
    return make


def test_an_earlier_cache_gone_or_too_deep_or_too_big_gives_the_next_older(tmp_path,
                                                                          monkeypatch):
    """The newest artifact can be gone by the time it is asked for (410), or
    be nested too deep to read (RecursionError), or too big: each is said and
    the next older trusted one is tried."""
    from iemod_fetch.errors import HttpStatusError
    monkeypatch.setattr(rm, "PRIOR_MAX_BYTES", 300000)
    # how deep json.loads goes before RecursionError is the Python's own: 3.14
    # on GitHub's runner read 100,000 levels. The error is made here, as deep
    # JSON gives it where it does.
    loads = json.loads

    def deep(text, *a, **k):
        if text.startswith("[[[["):
            raise RecursionError("maximum recursion depth exceeded")
        return loads(text, *a, **k)
    monkeypatch.setattr(rm.json, "loads", deep)
    good = json.dumps({"eet|g/eet": {"mod": "EET", "status": "tried", "key": "k"}})
    client = _PriorClient({
        1: HttpStatusError("https://api/1", 410, "Gone"),
        2: _cache_zip("[" * 100000 + "]" * 100000),
        3: _cache_zip(json.dumps({"x": "y" * 400000})),
        4: _cache_zip("[1, 2]"),                                   # not an object
        5: _cache_zip(good)})
    said: list[str] = []
    path = rm.prior(0, str(tmp_path / "out"), "o/r", "t", client=client, said=said)
    assert path and "eet|g/eet" in json.loads(Path(path).read_text())
    text = " ".join(said)
    assert "HTTP 410" in text and "too deep" in text and "too big" in text, said
    assert "not an object" in text and "https://api/1" not in text        # no ask's text
    said.clear()
    none = _PriorClient({1: HttpStatusError("https://api/1", 410, "Gone")})
    assert rm.prior(0, str(tmp_path / "none"), "o/r", "t", client=none, said=said) is None
    assert "410" in " ".join(said)


def test_text_from_a_mod_loses_its_control_and_direction_marks():
    """Third parties' text: C0 and C1 controls (an escape that colours a
    log, a NEL) and the marks that turn text around (U+202E) are dropped;
    a tab and a newline stay."""
    assert rm._clean("a\x1b[31mb\u202ec\x85d\u200fe\u2066f\x7fg\th\ni\ud800") == \
        "a[31mbcdefg\th\ni?"
    assert rm.md("ok\u202edone\x1b") == "okdone"


def test_a_mods_own_folder_already_there_is_named_and_not_moved(tmp_path, monkeypatch):
    """The clash check on a mod's own folder: never written into."""
    root = tmp_path / "mods"
    (root / "a").mkdir(parents=True)
    (root / "a" / "keep").write_text("first")
    monkeypatch.setattr(rm, "download", _archive_with(lambda mod: ("a",)))
    got = rm._had_for_plans(None, {"mod": "a", "url": "u"}, "a", str(tmp_path / "dl"),
                            str(root), set())
    assert got.get("status") != "had" and "its a is there already" in got["why"]
    assert os.listdir(root / "a") == ["keep"]


def test_a_mod_no_repository_is_named_after_takes_the_one_its_plan_chose_by_name(tmp_path,
                                                                                monkeypatch):
    """EET_end: neither EET nor EET_Android is named after it, so the rule
    took the first line - luck, wrong once the catalogue's order changes.
    It takes the repository chosen by name for another mod of its plan
    (EET's); only with none, the first of several, and the plan says so."""
    args = _plans_args(tmp_path, [{"game": "EET", "tp2": t, "components": [0]}
                                  for t in ("EET/EET.tp2", "EET_end/EET_end.tp2")])
    asked = []

    def download(client, line, dest):
        asked.append(line["url"])
        return _archive_with(lambda mod: (line["mod"],))(client, line, dest)
    monkeypatch.setattr(rm, "download", download)
    monkeypatch.setattr(rm, "run_box", lambda *a: {"steps": 2, "same": 2, "differ": [],
                                                   "verdicts": {"EET: accepted": 2},
                                                   "not_tried": []})
    lines = [{"mod": m, "repo": r, "url": f"{r}/{m}"}
             for r in ("Someone/EET_Android", "Gibberlings3/EET") for m in ("EET", "EET_end")]
    out = rm.test_plans(args, lines, None, str(tmp_path / "s"), time.monotonic() + 3600)
    assert sorted(asked) == ["Gibberlings3/EET/EET", "Gibberlings3/EET/EET_end"]
    plan = next(r for r in out if "plan" in r)
    how = {s["mod"]: s.get("how", "") for s in plan["sources"]}
    assert how["eet"] == "" and "chosen by name" in how["eet_end"] and "Gibberlings3/EET" in \
        how["eet_end"]
    # alone in its plan, nothing chosen by name: the first of several, said
    (tmp_path / "alone").mkdir()
    alone = _plans_args(tmp_path / "alone", [{"game": "EET", "tp2": "EET_end/EET_end.tp2",
                                              "components": [0]}])
    asked.clear()
    out = rm.test_plans(alone, lines, None, str(tmp_path / "t"), time.monotonic() + 3600)
    assert asked == ["Someone/EET_Android/EET_end"]
    plan = next(r for r in out if "plan" in r)
    assert "the first of 2 repositories" in plan["sources"][0]["how"]
    assert rm._plan_fields(plan)["sources"][0]["how"] == plan["sources"][0]["how"]
    assert "the first of 2 repositories" in rm.summary(out)


# ------------------------------------------- our verdict against WeiDU's: precision and recall
def _counts(pairs, tp2="x.tp2"):
    """A box's counts that can be: verdicts by WeiDU's class, the components
    compared, the pairs of one tp2."""
    said = {"accepted": rm.ACCEPTED, "refused": rm.REFUSED, "no answer": rm.NOT_TRIED}
    verdicts: dict = {}
    for key, n in pairs.items():
        name = f"EET: {said[key.split('|')[1]]}"
        verdicts[name] = verdicts.get(name, 0) + n
    answered = sum(n for k, n in pairs.items() if k.split("|")[0] in ("accepted", "refused")
                   and not k.endswith("|no answer"))
    return {"compared": answered, "verdicts": verdicts, "pairs": dict(pairs),
            "by_tp2": {tp2: dict(pairs)} if pairs else {}}


def _rec(mod, pairs, group=0, **more):
    return {"mod": mod, "status": "tried", "group": group, **_counts(pairs), **more}


def test_the_box_counts_our_verdict_against_weidus_per_component_and_game(tmp_path):
    mod = mod_tree(tmp_path / "mod")
    out = rm.box_mod(fake_weidu(tmp_path / "weidu", lie=True), mod, str(tmp_path / "work"),
                     time.monotonic() + 60)
    assert sum(out["pairs"].values()) == 9                     # 3 components on 3 games
    assert set(out["pairs"]) <= {f"{o}|{w}" for o in rm.OURS_CLASSES for w in rm.WEIDU_CLASSES}
    assert rm.valid_box(dict(out, pairs={**out["pairs"], "x|y": 3}))["pairs"] == out["pairs"]


def test_precision_recall_and_f1_of_refused_with_their_counts_and_decides_as_coverage():
    """Made-up: refused is the class; WeiDU decides is an abstention, never
    right or wrong, said as coverage; each number with its counts."""
    records = [_rec("a", {"refused|refused": 6, "refused|accepted": 2, "accepted|refused": 3,
                          "accepted|accepted": 9, "decides|refused": 4, "accepted|no answer": 1})]
    t = rm.verdict_table(records)
    assert t["precision"] == (6, 8) and t["recall"] == (6, 9)
    text = "\n".join(rm.table_lines(records, "tonight"))
    assert "precision of refused: 0.75 (6 of 8)" in text
    assert "recall of refused: 0.67 (6 of 9)" in text
    assert "F1: 0.71" in text
    assert "coverage: 0.80 (20 answered of 25)" in text      # "no answer" is not answered
    assert "we refused what WeiDU takes: 2" in text and "we passed what WeiDU skips: 3" in text
    assert "| refused | 2 | 6 | 0 |" in text and "| WeiDU decides | 0 | 4 | 0 |" in text


def test_a_zero_denominator_is_not_measurable_never_0_or_1():
    records = [_rec("a", {"accepted|accepted": 5, "decides|refused": 2})]
    text = "\n".join(rm.table_lines(records, "tonight"))
    assert "precision of refused: not measurable (0 of 0)" in text
    assert "recall of refused: not measurable (0 of 0)" in text
    assert "F1: not measurable" in text
    empty = "\n".join(rm.table_lines([], "tonight"))
    assert "coverage: not measurable (0 answered of 0)" in empty


def test_the_per_mod_view_and_the_spread_over_groups():
    """Components of one mod are not independent: beside the pooled numbers,
    the mods with an error of the mods compared, and the spread by group."""
    records = [_rec("a", {"refused|refused": 1, "refused|accepted": 1}, group=0),
               _rec("b", {"refused|refused": 4}, group=1),
               _rec("c", {"accepted|accepted": 3}, group=1),
               _rec("d", {"decides|refused": 3}, group=2)]
    text = "\n".join(rm.table_lines(records, "the last result of 3 groups"))
    assert "mods with an error: 1 of 3 compared" in text
    assert "precision of refused by group: 0.50 to 1.00 (2 groups measurable of 3)" in text


def test_held_out_mods_are_a_fixed_split_by_name_and_the_seen_are_named():
    """A fixed split by whole mods, by a hash of the name - the same every
    night - and every mod used to write or fix a rule is seen."""
    names = [f"mod{n}" for n in range(1000)]
    share = sum(rm.held_out(m) for m in names) / len(names)
    assert 0.15 < share < 0.25 and rm.held_out("mod7") == rm.held_out("MOD7")
    records = [_rec(m, {"refused|refused": 1}) for m in names[:200]] + [
        _rec(m, {"refused|refused": 1}) for m in rm.SEEN if rm.held_out(m)]
    text = "\n".join(rm.summary_tables(records, groups=1))
    held = sum(rm.held_out(m) for m in names[:200])
    assert f"#### Held out: {held} mods" in text and f"#### Seen: {len(records) - held} mods" in text


def test_the_summary_tables_the_last_result_of_every_group_it_is_given(tmp_path):
    """Over the last result of the 14 groups - their caches - saying how many
    groups are in it; an empty cache, a group's first night, counts none."""
    for g, mods in ((0, {"a": {"refused|refused": 2}}), (5, {"b": {"accepted|accepted": 3}}),
                    (9, {})):
        (tmp_path / f"cache-{g}.json").write_text(json.dumps({
            m: {"mod": m, "status": "tried", "group": g, **_counts(pairs)}
            for m, pairs in mods.items()}))
    results = tmp_path / "results-0.json"
    results.write_text("[]")
    out = io.StringIO()
    import contextlib
    with contextlib.redirect_stdout(out):
        rm.main(["summary", str(results), "--all", *(str(p) for p in sorted(tmp_path.glob("cache-*")))])
    text = out.getvalue()
    assert "the last result of 2 groups" in text and "precision of refused: 1.00 (2 of 2)" in text


# ------------------------------------------- the table's review (round two)
def _summary_of(*argv):
    out = io.StringIO()
    import contextlib
    with contextlib.redirect_stdout(out):
        rm.main(["summary", *argv])
    return out.getvalue()


def test_a_mod_with_only_weidus_verdicts_counts_in_tonights_coverage():
    """T1: a mod with 50 "decides" vanished, its status "not tried" (nothing
    compared), and coverage read 1.00 (9 of 9); the truth is 9 of 59."""
    tried = _rec("a", {"refused|refused": 4, "accepted|accepted": 5})
    left = dict(_rec("b", {"decides|refused": 20, "decides|accepted": 30}),
                status="not tried", why="nothing compared: every verdict was WeiDU's")
    text = rm.summary([tried, left])
    assert "coverage: 0.15 (9 answered of 59)" in text, text


def test_a_mod_tried_in_part_is_kept_for_the_table_never_for_reuse(tmp_path, monkeypatch):
    """T2: "tried in part" was never cached, so the 14 groups' table never
    had it - and those hold the errors: recall 0.88 tonight, 1.00 in the
    last results. It is stored for the table, not for being reused."""
    monkeypatch.setattr(rm, "download", lambda c, line, dest: (str(tmp_path), "sha", ""))
    answer = {"components": 2, **_counts({"accepted|refused": 1}), "differ": [],
              "not_tried": []}
    answer["verdicts"]["BGEE: not tried"] = 1
    cache: dict = {}
    line = {"mod": "p", "url": "https://github.com/o/p/archive/x.zip", "repo": "o/p", "group": 0}
    out = rm.test_group([line], group=0, of=14, weidu="w", scratch=str(tmp_path / "s"),
                        client=None, cache=cache, deadline=time.monotonic() + 60,
                        out_path=str(tmp_path / "o.json"), cache_path=str(tmp_path / "c.json"),
                        box=lambda name, mods: dict(answer))
    assert out[0]["status"] == "tried in part"
    assert cache[rm.cache_place(line)]["status"] == "tried in part"
    assert rm.cached(cache, line, rm.judge_version()) is None            # never reused
    (tmp_path / "cache-0.json").write_text(json.dumps({
        "t|o/t": {"mod": "t", "status": "tried", "group": 0, "repo": "o/t",
                  **_counts({"refused|refused": 7})},
        **json.loads((tmp_path / "c.json").read_text())}))
    (tmp_path / "r.json").write_text("[]")
    text = _summary_of(str(tmp_path / "r.json"), "--all", str(tmp_path / "cache-0.json"))
    assert "recall of refused: 0.88 (7 of 8)" in text, text


def test_one_repositorys_tp2s_are_counted_once_whatever_names_it_carries(tmp_path):
    """T3: the box tries every tp2 of an archive, and 16 repositories carry
    93 names: one (repository, tp2, component, game) is counted once."""
    mod = mod_tree(tmp_path / "mod")
    out = rm.box_mod(fake_weidu(tmp_path / "weidu", lie=True), mod, str(tmp_path / "work"),
                     time.monotonic() + 60)
    by = out["by_tp2"]
    assert by and sum(sum(c.values()) for c in by.values()) == sum(out["pairs"].values())
    assert rm.valid_box(out)["by_tp2"] == by
    one = {"a/a.tp2": {"refused|refused": 2}, "b/b.tp2": {"refused|accepted": 1}}
    twice = [_rec("a", {"refused|refused": 2, "refused|accepted": 1}, repo="o/r", by_tp2=one),
             _rec("b", {"refused|refused": 2, "refused|accepted": 1}, repo="O/R", by_tp2=one)]
    t = rm.verdict_table(twice)
    assert t["precision"] == (2, 3)
    other = twice + [_rec("c", {"refused|refused": 2}, repo="o/other",
                          by_tp2={"a/a.tp2": {"refused|refused": 2}})]
    assert rm.verdict_table(other)["precision"] == (4, 5)
    assert "mods with an error: 1 of 2 compared" in "\n".join(rm.table_lines(twice + other[2:],
                                                                            "x"))


def test_held_out_is_by_repository_and_the_seen_hold_every_mod_a_rule_came_from():
    """T4: a hash of the name split one repository's mods; it is the
    repository's. SEEN holds every mod that shaped a rule or a test."""
    for mod in ("thepicturestandard", "randomizer", "stratagems", "eeuitweaks"):
        assert mod in rm.SEEN, mod
    names = [f"mod{n}" for n in range(200)]
    records = [_rec(m, {"refused|refused": 1}, repo="o/one") for m in names]
    sides = {rm.held_out(rm.place_of(r)) for r in records}
    assert len(sides) == 1
    seen_repo = [_rec("stratagems", {"refused|refused": 1}, repo="o/one"),
                 _rec("other", {"refused|refused": 1}, repo="o/one")]
    text = "\n".join(rm.summary_tables(seen_repo, groups=1))
    assert "#### Seen: 2 mods" in text and "#### Held out: 0 mods" in text


def test_the_held_out_are_those_whose_hash_leaves_no_remainder():
    """The surviving mutant: any remainder held out passed the old test."""
    import hashlib
    rest = {n: int(hashlib.sha256(f"o/r{n}".encode()).hexdigest(), 16) % 5 for n in range(40)}
    for n, r in rest.items():
        assert rm.held_out(f"o/r{n}") == (r == 0), (n, r)
    assert rm.held_out("O/R1") == rm.held_out("o/r1")


def test_a_box_answer_with_a_count_that_cannot_be_is_refused():
    """T5: a negative count, answered pairs not the components compared, or
    more pairs than verdicts, cannot come from our box: refused."""
    ok = _counts({"refused|refused": 2, "decides|refused": 1}, tp2="a.tp2")
    assert rm.valid_box(ok)["pairs"] == ok["pairs"]
    for bad in (dict(ok, pairs={"refused|refused": -1}), dict(ok, compared=3),
                dict(ok, verdicts={"EET: refused": 2}),
                dict(ok, by_tp2={"a.tp2": {"refused|refused": 5}}),
                # F5: by class - as many pairs as verdicts, but not of WeiDU's class
                dict(ok, verdicts={"EET: accepted": 3}),
                # F5: pairs without their tp2s would count twice
                dict(ok, by_tp2={})):
        with pytest.raises(ValueError):
            rm.valid_box(bad)
    cache = rm.valid_cache({"x|": dict(ok, compared=3, mod="x"), "y|": dict(ok, mod="y")})
    assert list(cache) == ["y|"]                               # the one, not the whole cache

def test_a_result_whose_counts_cannot_be_is_said_and_not_counted(tmp_path):
    """T5, in the summary: the results file is read as untrusted too."""
    (tmp_path / "r.json").write_text(json.dumps([
        {"mod": "x", "status": "tried", **_counts({"refused|refused": 1}),
         "pairs": {"refused|refused": -4}}]))
    text = _summary_of(str(tmp_path / "r.json"))
    assert "its counts cannot be: a negative count" in text and "refused|refused" not in text


def test_f1_is_zero_when_there_are_only_errors_and_the_classes_are_named():
    """T6: F1 = 2tp/(2tp+fp+fn): 0 when there are only errors, never "not
    measurable"; WeiDU's refused and "no answer" are said for what they are."""
    text = "\n".join(rm.table_lines([_rec("a", {"refused|accepted": 2,
                                                  "accepted|refused": 1})], "x"))
    assert "F1: 0.00" in text
    assert "aborted by the component" in text and "failed its requirements" in text
    assert "not tried or not offered" in text
    assert "F1: not measurable" in "\n".join(rm.table_lines([_rec("a", {"accepted|accepted": 1})],
                                                             "x"))


def test_weidus_abort_and_requirements_are_refused():
    """The surviving mutant: ABORT and requirements counted as refused."""
    for theirs in (rm.ABORTED, rm.REQUIREMENTS, rm.REFUSED):
        assert rm.pair_of(rm.REFUSED, theirs) == "refused|refused"
    for theirs in (rm.ACCEPTED, rm.ACCEPTED_THEN_ERROR):
        assert rm.pair_of(rm.REFUSED, theirs) == "refused|accepted"
    assert rm.pair_of(rm.ACCEPTED, rm.NOT_TRIED) == "accepted|no answer"


def test_a_mod_whose_only_error_is_passing_what_weidu_skips_has_an_error():
    """The surviving mutant: "passed what WeiDU skips" in the mods with an error."""
    text = "\n".join(rm.table_lines([_rec("a", {"accepted|refused": 1, "accepted|accepted": 2}),
                                      _rec("b", {"accepted|accepted": 2})], "x"))
    assert "mods with an error: 1 of 2 compared" in text


def test_the_last_results_say_how_many_versions_of_our_code_they_come_from(tmp_path,
                                                                            monkeypatch):
    """T6: the last result of 14 groups can mix versions of our code: said,
    and each cached result records its commit."""
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setattr(rm, "download", lambda c, line, dest: (str(tmp_path), "sha", ""))
    cache: dict = {}
    answer = {"components": 1, **_counts({"refused|refused": 1}), "differ": [],
              "not_tried": []}
    rm.test_group([{"mod": "m", "url": "https://x/m.zip", "group": 0}], group=0, of=14, weidu="w",
                  scratch=str(tmp_path / "s"), client=None, cache=cache,
                  deadline=time.monotonic() + 60, out_path=str(tmp_path / "o.json"),
                  cache_path=str(tmp_path / "c.json"), box=lambda name, mods: dict(answer))
    assert rm.valid_cache(cache)["m|"]["commit"] == "a" * 40
    records = [_rec("a", {"refused|refused": 1}, judge="j1", commit="c1"),
               _rec("b", {"refused|refused": 1}, judge="j2", commit="c2")]
    assert "2 versions of our code" in "\n".join(rm.summary_tables(records, groups=2))


def test_a_group_whose_last_cache_failed_is_named_and_a_missing_table_said(tmp_path):
    """W1: one failing group wrote nothing and the table was quietly
    smaller; no table at all was not said."""
    (tmp_path / "r.json").write_text("[]")
    (tmp_path / "cache-0.json").write_text("{}")
    text = _summary_of(str(tmp_path / "r.json"), "--all", str(tmp_path / "cache-0.json"),
                       "--failed-groups", "3,5")
    assert "Groups 3, 5: their last cache could not be taken" in text, text
    assert "The table of every group's last result is missing" in text


def test_the_last_job_names_a_failing_group_and_goes_on(tmp_path):
    """W1: one group failing ended the job and the table lost every group.
    The step's own script, run with a `python` that fails for group 2."""
    import yaml
    with open(os.path.join(HERE, os.pardir, ".github", "workflows", "real-mods.yml"),
              encoding="utf-8") as fh:
        flow = yaml.safe_load(fh)
    script = next(s["run"] for s in flow["jobs"]["last"]["steps"]
                  if s.get("name", "").startswith("The 14 groups' last caches"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "python"
    fake.write_text('#!/bin/sh\n[ "$4" = 2 ] && exit 1\nmkdir -p "$6" && echo \'{"m|": {}}\' '
                    '> "$6/cache.json"\n')
    fake.chmod(0o755)
    done = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True,
                          env={"PATH": f"{bin_dir}:/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path),
                               "GROUP_COUNT": "4"})
    assert done.returncode == 0, done.stderr
    last = tmp_path / "last"
    assert (last / "failed-groups.txt").read_text().strip() == "2"
    assert json.loads((last / "cache-2.json").read_text()) == {}
    assert all(json.loads((last / f"cache-{g}.json").read_text()) for g in (0, 1, 3))
    assert "group 2: its last cache could not be taken" in done.stdout


# ------------------------------------------- the table's review, its second reading
def test_the_components_we_do_not_read_count_in_coverage():
    """F1: 12 listed, 2 read, on 3 games gave coverage 1.00 (6 of 6); the
    truth is 6 of 36. The box counts what we cannot read as "not read by us"."""
    pairs = {"refused|refused": 6, "unread|refused": 10, "unread|accepted": 20}
    text = "\n".join(rm.table_lines([_rec("a", pairs)], "x"))
    assert "coverage: 0.17 (6 answered of 36)" in text, text
    assert "| not read by us | 20 | 10 | 0 |" in text


def test_the_box_counts_a_component_weidu_lists_and_we_do_not_read(tmp_path):
    """F1, in the box: a component only WeiDU lists has its pair too."""
    mod = mod_tree(tmp_path / "mod", TP2 + "// --phantom\n")
    out = rm.box_mod(fake_weidu(tmp_path / "weidu", lie=True), mod, str(tmp_path / "work"),
                     time.monotonic() + 60)
    unread = sum(n for k, n in out["pairs"].items() if k.startswith("unread|"))
    listed_only = sum(1 for d in out["differ"] if "we do not read it" in d.get("why", ""))
    assert unread == listed_only == 3                          # one component, three games
    rm.valid_box(out)                                          # its counts can be


def test_a_complete_result_beats_a_partial_one_whatever_the_order(tmp_path):
    """F2: the first record of a (repository, tp2) won, in the groups'
    order: partial then complete gave recall 1.00, reversed 0.56. A complete
    one wins over a partial one, then the newest."""
    partial = dict(_rec("a", {"refused|refused": 2}, repo="o/r"), status="tried in part",
                   date="2026-12-31T01:00:00Z")
    full = dict(_rec("b", {"refused|refused": 5, "accepted|refused": 4}, repo="o/r"),
                date="2026-12-30T01:00:00Z")
    for order in ([partial, full], [full, partial]):
        assert rm.verdict_table(order)["recall"] == (5, 9), order
    old = dict(full, date="2026-12-01T01:00:00Z",
               **_counts({"refused|refused": 1, "accepted|refused": 1}))
    for order in ([old, full], [full, old]):
        assert rm.verdict_table(order)["recall"] == (5, 9)


def test_a_tp2_is_one_whatever_its_case():
    """The live mutant: the tp2 compared without ignoring case."""
    one = _rec("a", {"refused|refused": 2}, repo="o/r")
    other = dict(_rec("b", {"refused|refused": 2}, repo="o/r"),
                 by_tp2={"X.TP2": {"refused|refused": 2}})
    assert rm.verdict_table([one, other])["precision"] == (2, 2)


def test_nothing_compared_is_in_the_table_of_every_groups_last_result(tmp_path):
    """The live mutant: a "nothing compared" record dropped from the 14 groups' table."""
    (tmp_path / "cache-0.json").write_text(json.dumps({
        "a|": {"mod": "a", "status": "tried", "group": 0, **_counts({"refused|refused": 9})},
        "b|": {"mod": "b", "status": "not tried", "why": "nothing compared", "group": 0,
               **_counts({"decides|refused": 50})}}))
    (tmp_path / "r.json").write_text("[]")
    text = _summary_of(str(tmp_path / "r.json"), "--all", str(tmp_path / "cache-0.json"))
    assert "coverage: 0.15 (9 answered of 59)" in text, text


def test_every_tp2_of_the_tests_data_and_of_the_plans_is_seen():
    """F3: a list by hand missed soa, SadoEE and some 70 of tests/data's
    WeiDU.log; the fixtures' and the plans' tp2s are taken from the files."""
    seen = rm.seen_names()
    for name in ("soa", "sadoee", "aura_bg1_2_eet", "g3anniversary", "herthimoney",
                 "morpheus562-s-kitpack", "sword_and_fist", "a7-testyourmettle", "therune",
                 "vampiretales", "autumns_twilight", "godcall", "bonehilleet", "lca", "ctb",
                 "eet", "eet_end", "ascension"):
        assert rm.tp2_identity(name) in seen, name
    import glob
    import re
    root = os.path.join(HERE, os.pardir)
    for log in glob.glob(os.path.join(root, "tests", "**", "*.log"), recursive=True):
        with open(log, encoding="utf-8", errors="replace") as fh:
            for path in re.findall(r"^~([^~]+)~", fh.read(), re.MULTILINE):
                assert rm.tp2_identity(path.replace("\\", "/").rsplit("/", 1)[-1]) in seen, path
    for tp2 in glob.glob(os.path.join(root, "tests", "**", "*.tp2"), recursive=True):
        assert rm.tp2_identity(os.path.basename(tp2)) in seen, tp2
    for plan in rm.load_plans(os.path.join(root, "tools", "real_mods_plans.json")):
        for step in plan["steps"]:
            assert rm.tp2_identity(step["tp2"].rsplit("/", 1)[-1]) in seen, step


def test_a_repository_is_seen_from_the_census_not_from_tonights_results():
    """F4: a repository with a seen mod is seen whole even when that mod was
    not tried tonight: the census says what the repository carries."""
    census = [{"mod": "stratagems", "repo": "o/one"}, {"mod": "x", "repo": "o/one"}]
    tonight = [_rec("x", {"refused|refused": 1}, repo="o/one")]
    text = "\n".join(rm.summary_tables(tonight, groups=1, census=census))
    assert "#### Seen: 1 mods" in text and "#### Held out: 0 mods" in text


def test_a_refused_cache_record_is_named_in_the_table_of_every_group(tmp_path):
    """F6: a record whose counts cannot be was dropped without a word."""
    (tmp_path / "cache-0.json").write_text(json.dumps({
        "a|": {"mod": "a", "status": "tried", "group": 0, **_counts({"refused|refused": 2})},
        "bad|": {"mod": "bad", "status": "tried", "group": 0,
                 **_counts({"refused|refused": 2}), "compared": 9}}))
    (tmp_path / "r.json").write_text("[]")
    text = _summary_of(str(tmp_path / "r.json"), "--all", str(tmp_path / "cache-0.json"))
    assert "bad: its counts cannot be" in text, text


def test_a_mod_of_many_tp2s_is_not_refused_for_their_number():
    """F7: by_tp2 cut at 500 broke the sum, and an honest mod was refused whole."""
    by = {f"t{n}.tp2": {"refused|refused": 1} for n in range(700)}
    answer = dict(_counts({"refused|refused": 700}), by_tp2=by)
    assert len(rm.valid_box(answer)["by_tp2"]) == 700


def test_the_commit_is_escaped_and_a_ratio_never_rounds_up_to_one():
    """F8: the commit comes from a cache: escaped. F9: 999 of 1000 is 0.99."""
    records = [_rec("a", {"refused|refused": 1}, judge="j1", commit="c1|<b>"),
               _rec("b", {"refused|refused": 1}, judge="j2", commit="c2")]
    text = "\n".join(rm.summary_tables(records, groups=2))
    assert "c1\\|\\<b\\>" in text and "c1|<b>" not in text
    assert rm._ratio(999, 1000) == "0.99" and rm._ratio(1000, 1000) == "1.00"
    assert rm._ratio(1, 3) == "0.33" and rm._ratio(2, 3) == "0.67"
    assert rm._ratio(1, 1000) == "0.01" and rm._ratio(0, 1000) == "0.00"


# ------------------------------------------- the table's review, its third reading
def test_a_seen_mod_with_no_repository_outside_tonights_groups_stays_seen(tmp_path):
    """F4: a mod with no repository is placed by its address, which the
    census has for tonight's groups only: six SEEN mods became held out in
    the 14 groups' table. The census and the results, both."""
    url = next(f"https://www.example.org/q{n}.zip" for n in range(100)
               if rm.held_out(f"https://www.example.org/q{n}.zip"))
    quayle = dict(_rec("quayle", {"refused|refused": 1}), url=url, group=3)
    text = "\n".join(rm.summary_tables([quayle], groups=1, census=[{"mod": "other",
                                                                   "repo": "o/r"}]))
    assert "#### Seen: 1 mods" in text and "#### Held out: 0 mods" in text
    # the table of every group's last result is given the census too: a seen
    # mod of the census, its repository's other mod seen with it
    (tmp_path / "cache-0.json").write_text(json.dumps({
        "x|o/one": {"mod": "x", "status": "tried", "group": 0, "repo": "o/one",
                    **_counts({"refused|refused": 1})}}))
    (tmp_path / "census.json").write_text(json.dumps({"mods": [
        {"mod": "stratagems", "repo": "o/one"}, {"mod": "x", "repo": "o/one"}]}))
    (tmp_path / "r.json").write_text("[]")
    last = _summary_of(str(tmp_path / "r.json"), "--census", str(tmp_path / "census.json"),
                       "--all", str(tmp_path / "cache-0.json"))
    if rm.held_out("o/one"):
        assert "#### Held out: 0 mods" in last, last
    one = next(p for p in (f"o/r{n}" for n in range(100)) if rm.held_out(p))
    (tmp_path / "cache-0.json").write_text(json.dumps({
        "x|": {"mod": "x", "status": "tried", "group": 0, "repo": one,
               **_counts({"refused|refused": 1})}}))
    (tmp_path / "census.json").write_text(json.dumps({"mods": [
        {"mod": "stratagems", "repo": one}, {"mod": "x", "repo": one}]}))
    last = _summary_of(str(tmp_path / "r.json"), "--census", str(tmp_path / "census.json"),
                       "--all", str(tmp_path / "cache-0.json"))
    assert last.count("#### Held out: 0 mods") == 1, last


def test_a_result_of_our_current_code_comes_first(tmp_path):
    """An old complete result (9 right) hid a new partial one (4 wrong):
    our current code's result first, then complete, then the newest."""
    judge = rm.judge_version()
    old = dict(_rec("a", {"refused|refused": 9}, repo="o/r", judge="old"),
               date="2026-12-31T01:00:00Z")
    new = dict(_rec("b", {"accepted|refused": 4}, repo="o/r", judge=judge),
               status="tried in part", date="2026-12-30T01:00:00Z")
    for order in ([old, new], [new, old]):
        assert rm.verdict_table(order)["passed_skipped"] == 4, order


def test_the_spread_by_group_never_rounds_up_to_one():
    """(3): 999 of 1000 showed 1.00 in the precision by group."""
    records = [_rec("a", {"refused|refused": 999, "refused|accepted": 1}, group=0),
               _rec("b", {"refused|refused": 1, "refused|accepted": 1}, group=1)]
    text = "\n".join(rm.table_lines(records, "x"))
    assert "precision of refused by group: 0.50 to 0.99" in text, text


def test_the_mods_with_an_error_say_what_we_do_not_read_is_not_in_them():
    """(4): "not read by us" is a miss, not an error: said beside, with its count."""
    text = "\n".join(rm.table_lines([_rec("a", {"refused|refused": 1, "unread|refused": 5})],
                                    "x"))
    assert "5 components not read by us are not in it" in text, text


# ------------------------------------------- the ready presets, as the program offers them
def test_every_ready_preset_is_a_plan_read_from_its_own_file():
    """The preset offered (ADR-0095) and the night's plan were two lists: the
    plan had its own copy. Each ready preset is a plan's `preset`, its steps
    read from the file the program offers, never a copy of it."""
    from iemod_fetch import readypresets
    root = os.path.join(HERE, os.pardir)
    plans = rm.load_plans(os.path.join(root, "tools", "real_mods_plans.json"))
    by_file = {p["preset"]: p for p in plans if "preset" in p}
    offered = readypresets.ready()
    assert offered
    for preset in offered:
        rel = f"iemod_fetch/ready/{preset['selection']}"
        assert rel in by_file, f"the ready preset {rel} has no plan"
        plan = by_file[rel]
        assert not plan.get("missing"), plan.get("missing")
        assert [(s["game"], s["tp2"], s["components"][0]) for s in plan["steps"]] == \
            readypresets.selected(preset)


def test_a_plan_reports_every_mod_of_its_list_and_is_partial_when_one_is_missing(
        tmp_path, monkeypatch):
    """Every mod of a plan's list is in its result, had or not and why - one
    left out (BGGO), one that could not be downloaded - and the plan is then
    partial, never "every step was tried"."""
    args = _plans_args(tmp_path, [{"game": "EET", "tp2": f"{m}/{m}.tp2", "components": [0]}
                                  for m in ("a", "gone", "bggo")])
    monkeypatch.setattr(rm, "download", _archive_with(lambda mod: (mod,)))
    monkeypatch.setattr(rm, "run_box", lambda *a: {
        "steps": 3, "same": 1, "differ": [], "verdicts": {"EET: accepted": 1},
        "not_tried": [{"tp2": "gone/gone.tp2", "component": 0, "game": "EET",
                       "why": "the mod could not be had"},
                      {"tp2": "bggo/bggo.tp2", "component": 0, "game": "EET",
                       "why": "the mod could not be had"}]})
    lines = [{"mod": "a", "url": "https://x/a.zip"},
             {"mod": "gone", "why": "not resolved: HTTP Error 404: Not Found"}]
    out = rm.test_plans(args, lines, None, str(tmp_path / "s"), time.monotonic() + 3600)
    plan = next(r for r in out if "plan" in r)
    mods = {m["mod"]: m for m in plan["mods"]}
    assert set(mods) == {"a", "gone", "bggo"}
    assert mods["a"]["status"] == "had" and mods["a"]["url"] == "https://x/a.zip"
    assert mods["gone"]["status"] == "not tried" and "404" in mods["gone"]["why"]
    assert mods["bggo"]["status"] == "not tried" and "owner" in mods["bggo"]["why"]
    words = rm.plan_in_plain_words(plan, "x")
    assert " Partial: " in words and "Every step was tried" not in words
    assert rm._plan_fields(plan)["mods"] == plan["mods"]
    text = rm.summary(out)
    assert "gone not tried" in text and "bggo not tried" in text


def test_a_ready_presets_plan_gives_the_presets_own_list_print(tmp_path, monkeypatch):
    """So that a night of a ready preset can be added to its notes' tries by
    hand: the plan's result carries the list as readypresets prints it - its
    own function, not a second one - and the summary line shows it."""
    from iemod_fetch import readypresets
    root = os.path.join(HERE, os.pardir)
    preset = readypresets.ready()[0]
    rel = f"iemod_fetch/ready/{preset['selection']}"
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([{"name": "C1", "preset": rel}, {"name": "A", "steps": [
        {"game": "EET", "tp2": "a/a.tp2", "components": [0]}]}]))
    loaded = rm.load_plans(str(plans), root)
    assert loaded[0]["list"] == readypresets.list_print(readypresets.selected(preset))
    assert "list" not in loaded[1]                            # a plan of its own: none

    class Args:
        weidu = "w"
        out = str(tmp_path / "o.json")
    Args.plans = str(plans)
    monkeypatch.setattr(rm, "download", lambda *a: pytest.fail("downloaded"))
    monkeypatch.setattr(rm, "run_box", lambda *a: {"steps": 79, "same": 1, "differ": [],
                                                   "verdicts": {"EET: accepted": 79},
                                                   "not_tried": []})
    monkeypatch.setattr(rm, "load_plans", lambda path, root=None: loaded)
    out = rm.test_plans(Args, [], None, str(tmp_path / "s"), time.monotonic() + 7200)
    plan = next(r for r in out if r.get("plan") == "C1")
    assert plan["list"] == loaded[0]["list"]
    assert rm._plan_fields(plan)["list"] == plan["list"]
    assert f"preset list {plan['list']}" in rm.plan_in_plain_words(plan, "x")


# ------------------------------------------- the made-up game, recognised by WeiDU
def _key_resources(path):
    import struct
    data = Path(path).read_bytes()
    assert data[:8] == b"KEY V1  "
    bifs, res, _bif_off, res_off = struct.unpack("<IIII", data[8:24])
    out = []
    for n in range(res):
        at = res_off + 14 * n
        name, kind = data[at:at + 8].rstrip(b"\0").decode(), struct.unpack("<H", data[at + 8:at + 10])[0]
        out.append((name, kind))
    return bifs, out


def test_the_made_up_games_key_lists_its_area(tmp_path):
    """An empty chitin.key is a GENERIC game to WeiDU: --use-lang is ignored,
    EE_LANGUAGE is not set and new strings land in lang/en_US whatever the
    language (measured with WeiDU 251; EEFixpack #2 refused for it). The key
    lists the game's area, OH1000 for BG:EE and OH6000 for BG2:EE and EET,
    and the language's dialog.tlk is there."""
    for game, area in (("BGEE", "OH1000"), ("BG2EE", "OH6000"), ("EET", "OH6000")):
        root = tmp_path / game
        rm.make_game(str(root), game, "it_IT")
        bifs, listed = _key_resources(root / "chitin.key")
        assert bifs == 1 and listed == [(area, 0x3F2)], listed
        assert (root / "lang" / "it_IT" / "dialog.tlk").exists()
        assert (root / "lang" / "en_US" / "dialog.tlk").exists()


def test_every_install_is_told_its_language(tmp_path, monkeypatch):
    """A recognised game asks for its language when WeiDU is not told it,
    and every verdict is "not tried": each install passes --use-lang - en_US
    for a mod alone, the plan's own `lang` for a plan."""
    seen = []

    def call(weidu, cwd, args, **kw):
        if "--force-install" in args:
            seen.append(args[args.index("--use-lang") + 1] if "--use-lang" in args else None)
            assert args.index("--use-lang") < args.index("--force-install")
        return ("~MYMOD/MYMOD.TP2~ #0 #0 // Anywhere\n" if "--list-components" in args
                else "SKIPPING: [x]\n"), False
    monkeypatch.setattr(rm, "weidu_call", call)
    mods = mod_tree(tmp_path / "mods")
    rm.box_mod("weidu", str(tmp_path / "mods"), str(tmp_path / "work"), time.monotonic() + 60)
    assert seen and set(seen) == {"en_US"}
    seen.clear()
    plan = {"name": "L", "lang": "it_IT", "steps": [{"game": "BGEE", "tp2": "mymod/mymod.tp2",
                                                     "components": [0]}]}
    rm.box_plan("weidu", plan, mods, str(tmp_path / "w"), time.monotonic() + 60)
    assert seen == ["it_IT"]


def test_a_plans_language_is_checked_and_said_where_its_strings_went(tmp_path):
    """A plan's `lang` is a game language (xx_YY) or the plan is not tried;
    the plan's result says in which lang/ folder each game's new strings
    landed."""
    plans = tmp_path / "plans.json"
    plans.write_text(json.dumps([
        {"name": "ok", "lang": "it_IT", "steps": [{"game": "EET", "tp2": "a/a.tp2",
                                                   "components": [0]}]},
        {"name": "bad", "lang": "../x", "steps": [{"game": "EET", "tp2": "a/a.tp2",
                                                   "components": [0]}]}]))
    ok, bad = rm.load_plans(str(plans))
    assert ok["lang"] == "it_IT" and not ok.get("missing")
    assert bad["steps"] == [] and "language" in bad["missing"]
    mod_tree(tmp_path / "mods", TP2 + "// --strings\n")
    plan = {"name": "L", "lang": "it_IT", "steps": [{"game": "BGEE", "tp2": "mymod/mymod.tp2",
                                                     "components": [0]}]}
    got = rm.box_plan(fake_weidu(tmp_path / "weidu"), plan, str(tmp_path / "mods"),
                      str(tmp_path / "w"), time.monotonic() + 60)
    assert got["lang"] == "it_IT" and got["strings_in"] == {"BGEE": ["it_IT"]}, got
    clean = rm.valid_box(got)
    assert clean["lang"] == "it_IT" and clean["strings_in"] == {"BGEE": ["it_IT"]}
    assert "knows each made-up game for what it is" in rm.summary([])
    words = rm.plan_in_plain_words(dict(got, plan="L", listed=1), "x")
    assert "in it_IT" in words and "new strings in lang/it_IT on BGEE" in words, words


@pytest.mark.skipif(not os.environ.get("IEMOD_WEIDU"), reason="needs the real WeiDU: "
                    "IEMOD_WEIDU names it - a skip is not a pass")
def test_the_real_weidu_takes_the_made_up_game_in_its_language(tmp_path):
    """With WeiDU itself: the made-up game is recognised, EE_LANGUAGE is the
    language asked for, and a new string lands in lang/<it>/dialog.tlk."""
    root = tmp_path / "game"
    rm.make_game(str(root), "BGEE", "it_IT")
    (root / "probe").mkdir()
    (root / "probe" / "probe.tp2").write_text(
        "BACKUP ~probe/backup~\nAUTHOR ~x~\nBEGIN ~probe~\n"
        "PRINT ~P: EE_LANGUAGE=%EE_LANGUAGE%~\n"
        "ACTION_IF GAME_IS ~bgee~ BEGIN PRINT ~P: bgee~ END\n"
        "OUTER_SET s = RESOLVE_STR_REF(~probe string~)\n")
    before = {lang: (root / "lang" / lang / "dialog.tlk").stat().st_size
              for lang in ("en_US", "it_IT")}
    out, late = rm.weidu_call(os.environ["IEMOD_WEIDU"], str(root), [
        "--game", ".", "--no-exit-pause", "--noautoupdate", "--language", "0",
        "--skip-at-view", "--use-lang", "it_IT", "--force-install", "0", "probe/probe.tp2"])
    assert "P: EE_LANGUAGE=it_IT" in out and "P: bgee" in out, out[-2000:]
    after = {lang: (root / "lang" / lang / "dialog.tlk").stat().st_size
             for lang in ("en_US", "it_IT")}
    assert after["it_IT"] > before["it_IT"] and after["en_US"] == before["en_US"]


# ------------------------------------------- the first night by hand, re-read
NQR_BG2EE = """Installing [NecromancersQuestRestored.] [1.4]
Installing NecromancersQuestRestored for BGEE / EET...
ERROR Installing [NecromancersQuestRestored.], rolling back to previous state
Will uninstall   0 files for [NecromancersQuestRestored/NecromancersQuestRestored.tp2] component 0.
ERROR: Failure("This mod requires Baldur's Gate: Enhanced Edition or EET.")
Automatically Skipping [NecromancersQuestRestored.] because of error.
NOT INSTALLED DUE TO ERRORS NecromancersQuestRestored.
"""
MISSING_FILE = """Installing [Game Text Update] [Beta 2 - Working Master]
ERROR locating resource for 'COPY'
Resource [SPELL.IDS] not found in KEY file:
ERROR: Failure("resource [SPELL.IDS] not found for 'COPY'")
NOT INSTALLED DUE TO ERRORS Game Text Update
"""


def test_a_mods_own_fail_is_its_refusal_not_the_missing_games_files(tmp_path):
    """NecromancersQuestRestored #0 on BG2:EE: `ACTION_IF (NOT GAME_IS ~bgee
    eet~) BEGIN FAIL @1` in its body. WeiDU 251 accepts its condition, then
    the mod's FAIL stops it - "This mod requires Baldur's Gate: Enhanced
    Edition or EET." (measured in the box) - and that was read as "accepted,
    then an error with no game files": a difference with our refusal that is
    not one. A failure whose text is one of the mod's own strings, in its
    language, is the mod's refusal; one of WeiDU's own (a resource not
    found) stays the missing game's."""
    says = {"This mod requires Baldur's Gate: Enhanced Edition or EET."}
    assert rm.weidu_verdict(NQR_BG2EE, mod_says=says)[0] == rm.FAILED
    assert rm.FAILED in rm._REFUSED and rm.FAILED in rm.VERDICTS
    assert rm.weidu_verdict(NQR_BG2EE)[0] == rm.ACCEPTED_THEN_ERROR      # not known: as before
    assert rm.weidu_verdict(MISSING_FILE, mod_says=says)[0] == rm.ACCEPTED_THEN_ERROR
    assert rm.agree(rm.REFUSED, rm.FAILED) == "same"
    assert rm.pair_of(rm.REFUSED, rm.FAILED) == "refused|refused"
    # its strings: its language's .tra files, and a FAIL's own ~text~
    (tmp_path / "m" / "tra").mkdir(parents=True)
    (tmp_path / "m" / "tra" / "setup.tra").write_text(
        "@1 = ~This mod requires Baldur's Gate: Enhanced Edition or EET.~\n")
    tp2 = ("BACKUP ~m/backup~\nAUTHOR ~x~\nLANGUAGE ~English~ ~en_US~ ~m/tra/setup.tra~\n"
           "BEGIN ~a~\nACTION_IF NOT GAME_IS ~bgee~ BEGIN FAIL ~Only on BG:EE~ END\n")
    got = rm.mod_strings(tp2, 0, rm._reader(str(tmp_path)))
    assert "This mod requires Baldur's Gate: Enhanced Edition or EET." in got
    assert "Only on BG:EE" in got
