"""
Mods published on gitlab.com (ADR-0081). The answers are gitlab.com's own,
measured on 2026-12-30 for the mods lcc-docs names there, cut to what is read.
"""
import io
import json
import threading
import time
import urllib.error
import urllib.parse
import zipfile

import pytest

from iemod_fetch import auth, cli
from iemod_fetch.errors import Cancelled, HttpStatusError
from iemod_fetch.manifest import ModSource
from iemod_fetch.net import HttpClient
from iemod_fetch.resolvers import GitHubResolver, LandingPageResolver
from iemod_fetch.urls import gitlab_archive, gitlab_project
from conftest import FakeResponse

API = "https://gitlab.com/api/v4/projects/"
SHA = "aa983df35e8cbe499f45848b24816b9f7f511879"
ARMAMENT = "morpheus562%2FForgotten-Armament"


def archive(project, sha=SHA):
    return f"{API}{project}/repository/archive.zip?sha={sha}"


def release(tag="v8.0", sha=SHA, links=(), upcoming=False):
    return {"tag_name": tag, "upcoming_release": upcoming, "commit": {"id": sha},
            "assets": {"links": list(links), "sources": [{"format": "zip", "url": "x"}]}}


class Client:
    """Answers by exact address; anything else is GitLab's 404."""

    def __init__(self, answers, page=None):
        self.answers, self.asked, self.page = answers, [], page

    def get_json(self, url):
        self.asked.append(url)
        if url not in self.answers:
            raise HttpStatusError(url, 404, "Not Found")
        if isinstance(self.answers[url], int):
            raise HttpStatusError(url, self.answers[url], "Forbidden")
        return self.answers[url]

    def open(self, url):
        self.asked.append(url)
        final = self.page

        class Response:
            headers = {"Content-Type": "text/html"}

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def geturl(self):
                return final or url

            def read(self, _n):
                return b"<html></html>"
        return Response()


def resolve(client, url="https://gitlab.com/morpheus562/Forgotten-Armament",
            platform="linux", **source):
    return LandingPageResolver(client, platform=platform).resolve(
        ModSource(key="fa", name="fa", url=url, **source))


@pytest.mark.parametrize("url, project", [
    ("https://gitlab.com/morpheus562/crucible", "morpheus562/crucible"),
    ("https://gitlab.com/moebiusproject/all-the-things-revised/",
     "moebiusproject/all-the-things-revised"),
    ("https://gitlab.com/A/B/C/PathfinderHitDice.git", "A/B/C/PathfinderHitDice"),
    ("https://gitlab.com/morpheus562/Tactics-Remix/-/releases/v11.0",
     "morpheus562/Tactics-Remix"),
    ("https://gitlab.com/morpheus562", None),
    ("https://gitlab.com/o/r/uploads/abc/mod.zip", None),
    ("https://gitlab.com/o/r/-/archive/v1/r-v1.zip", None),
    ("https://gitlab.com/api/v4/projects/1/repository/archive.zip", None),
    ("https://github.com/o/r", None),
    ("https://gitlab.com/o/r/-/releases/v1/downloads/mod.zip", None),
    ("https://gitlab.com/o/r/-/releases/permalink/latest/downloads/mod.zip", None),
    ("https://gitlab.com/o/r/-/raw/main/mod.zip", None),
    ("https://gitlab.com/o/r/raw/master/mod.zip", None),
    ("https://gitlab.com/o/r/repository/archive.zip?ref=v1", None),
    ("https://gitlab.com/o/r/releases/v1/downloads/mod.zip", None),
    ("https://gitlab.com/o/r/releases", "o/r"),
    ("https://gitlab.com/o/r/-/releases", "o/r"),
    ("https://gitlab.com/o/r/-/tree/dev", "o/r"),
    ("https://gitlab.com/o/r/-/releasesfoo", None),
    ("https://gitlab.com/groups/foo", None),
    ("https://gitlab.com/users/sign_in", None),
    # groups and projects called like a page or a file's way
    ("https://gitlab.com/g/sub/archive", "g/sub/archive"),
    ("https://gitlab.com/g/sub/repository/proj", "g/sub/repository/proj"),
    ("https://gitlab.com/g/sub/releases/proj", "g/sub/releases/proj"),
    ("https://gitlab.com/o/r/-/tree/main/downloads", "o/r"),
    ("https://gitlab.com/o/r/issues", None),
    ("https://gitlab.com/o/r/builds/artifacts/main/download", None),
    ("https://gitlab.com/search/projects", None),
    ("https://gitlab.com/o/r/-/releases/permalink/latest", "o/r"),
    # the addresses from before "/-/": GitLab reserves `tree`, `raw`, `blob`
    ("https://gitlab.com/o/r/tree/master", "o/r"),
    ("https://gitlab.com/g/sub/proj/tree/dev", "g/sub/proj"),
    ("https://gitlab.com/o/r/tags/v1", "o/r"),
    ("https://gitlab.com/o/r/releases/v11.0", "o/r"),
    ("https://gitlab.com/o/r/raw/master/README", None),
    ("https://gitlab.com/o/r/repository/v1/archive.zip", None),
    ("https://gitlab.com/o/r/commits/master", None),
    ("https://evil.example/gitlab.com/o/r", None),
])
def test_what_is_a_project_on_gitlab(url, project):
    assert gitlab_project(url) == project


def test_the_latest_release_is_taken_as_its_commits_source():
    """None of the eight with releases uploads a file: the source at the
    release's commit, by the API (the web's /-/archive/ answered 429)."""
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [
        release("v9.0-rc", "b" * 40, upcoming=True), release()]})
    got = resolve(client)
    assert got.candidate.url == archive(ARMAMENT)
    assert (got.candidate.origin, got.candidate.version) == ("source-snapshot", "v8.0")
    assert got.candidate.filename == f"Forgotten-Armament-{SHA}.zip"
    assert got.candidate.tag_of is None


@pytest.mark.parametrize("platform, taken", [("linux", "lin-fa.zip"), ("win32", "win-fa.zip")])
def test_an_uploaded_package_is_chosen_for_this_system_as_on_github(platform, taken):
    links = [{"name": n, "url": f"https://gitlab.com/o/r/uploads/x/{n}"}
             for n in ("lin-fa.zip", "win-fa.zip", "notes.txt")]
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [release(links=links)]})
    got = resolve(client, platform=platform).candidate
    assert (got.filename, got.origin) == (taken, "release-asset")
    assert got.url == f"https://gitlab.com/o/r/uploads/x/{taken}"


def test_with_no_release_the_newest_tag_then_the_default_branch():
    tags = {f"{API}{ARMAMENT}/releases?per_page=20": [],
            f"{API}{ARMAMENT}/repository/tags?per_page=1": [
                {"name": "v2", "commit": {"id": SHA}}]}
    got = resolve(Client(tags)).candidate
    assert (got.url, got.origin, got.version) == (archive(ARMAMENT), "source-snapshot", "v2")

    branch = {f"{API}{ARMAMENT}/releases?per_page=20": [],
              f"{API}{ARMAMENT}/repository/tags?per_page=1": [],
              f"{API}{ARMAMENT}": {"default_branch": "main"},
              f"{API}{ARMAMENT}/repository/commits/main": {"id": SHA}}
    found = resolve(Client(branch))
    assert (found.candidate.url, found.candidate.origin, found.candidate.version) == (
        archive(ARMAMENT), "branch-snapshot", "main")
    assert any("no releases" in w for w in found.warnings)


def test_a_pinned_tag_is_that_tag_and_no_other():
    client = Client({f"{API}{ARMAMENT}/releases/v7.10": release("v7.10", "c" * 40)})
    got = resolve(client, release_tag="v7.10").candidate
    assert got.url == archive(ARMAMENT, "c" * 40)
    missing = resolve(Client({}), release_tag="v1")
    assert not missing.ok and "v1" in missing.reason


def test_a_project_that_is_not_there_says_so():
    """PathfinderHitDice, which krion64 names: 404."""
    got = resolve(Client({}), url="https://gitlab.com/A/B/PathfinderHitDice")
    assert not got.ok and "A/B/PathfinderHitDice" in got.reason
    assert "removed or private" in got.reason


def test_a_page_that_leads_to_gitlab_is_followed_there():
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [release()]},
                    page="https://gitlab.com/morpheus562/Forgotten-Armament/-/releases")
    got = resolve(client, url="https://morpheus-mart.example/kitpack")
    assert got.ok and got.candidate.url == archive(ARMAMENT)


def test_a_commits_archive_is_fetched_again_as_named():
    assert gitlab_archive(archive(ARMAMENT)) == ("morpheus562/Forgotten-Armament", SHA)
    assert gitlab_archive(archive(ARMAMENT, "main")) is None
    client = Client({})
    for resolver in (LandingPageResolver(client), GitHubResolver(client)):
        got = resolver.resolve(ModSource(key="fa", name="fa", url=archive(ARMAMENT)))
        assert got.candidate.origin == "branch-snapshot"
        assert got.candidate.filename == f"Forgotten-Armament-{SHA}.zip"
    assert client.asked == []


@pytest.mark.parametrize("origin", ["source-snapshot", "branch-snapshot"])
def test_a_pinned_manifest_names_the_commits_address(origin):
    from iemod_fetch.manifest import Manifest
    from iemod_fetch.pinning import build_pinned_manifest
    from iemod_fetch.report import Record, Status
    source = ModSource(key="fa", name="fa",
                       url="https://gitlab.com/morpheus562/Forgotten-Armament")
    manifest = Manifest(sources={"fa": source}, order=["fa"])
    record = Record("fa", Status.OK, "", source_key="fa", url=archive(ARMAMENT),
                    origin=origin, version="8.0", sha256="d" * 64)
    entry = build_pinned_manifest(manifest, [record])["mods"][0]
    assert entry["url"] == archive(ARMAMENT) and entry["sha256"] == "d" * 64
    assert "release_tag" not in entry and "asset" not in entry
    assert "Forgotten-Armament" in entry["notes"]


# ------------------------------------------------- gitlab.com's request limit
def limited(headers, then=None):
    """An opener's answer: 429 the first time, or always when `then` is None."""
    calls = []

    def answer(request):
        calls.append(request.full_url)
        if then is None or len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests",
                                         headers, None)
        return FakeResponse(then)
    answer.calls = calls
    return answer


@pytest.mark.parametrize("headers", [
    {"Retry-After": "600"},
    {"RateLimit-Reset": str(int(time.time()) + 600)},
])
def test_a_long_limit_is_not_waited_out_and_says_when_to_try_again(fake_opener, headers):
    slept = []
    answer = limited(headers)
    fake_opener(default=answer)
    with pytest.raises(HttpStatusError) as caught:
        HttpClient(retries=3, sleep=slept.append).get_json(f"{API}o%2Fr/releases")
    assert slept == [] and len(answer.calls) == 1
    assert "gitlab.com's request limit: try again after " in str(caught.value)


def test_a_short_limit_is_waited_out(fake_opener):
    slept = []
    fake_opener(default=limited({"Retry-After": "3"}, then=b'{"ok": 1}'))
    assert HttpClient(sleep=slept.append).get_json(f"{API}o%2Fr") == {"ok": 1}
    assert slept == [3.0]


def test_cancel_during_a_short_wait_stops_at_once(fake_opener):
    begun, waits = threading.Event(), []

    class Cancel(threading.Event):
        def wait(self, timeout=None):
            waits.append(timeout)
            begun.set()
            return super().wait(timeout)

    fake_opener(default=limited({"Retry-After": "15"}))
    client = HttpClient()                  # the real time.sleep
    client.cancel = Cancel()
    # should the wait never tell, the cancel still comes: a failure, not a hang
    threading.Thread(target=lambda: (begun.wait(20), client.cancel.set()),
                     daemon=True).start()
    with pytest.raises(Cancelled):
        client.get_json(f"{API}o%2Fr")
    assert waits == [15]


def test_a_limited_mod_is_to_try_again_and_the_others_go_on(fake_opener, tmp_path,
                                                            monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("fine/fine.tp2", "BACKUP ~x~")
    archive_bytes = buf.getvalue()

    def answer(request):
        if urllib.parse.urlsplit(request.full_url).hostname == "gitlab.com":
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests",
                                         {"Retry-After": "600"}, None)
        return FakeResponse(archive_bytes, headers={"Content-Type": "application/zip"},
                            url=request.full_url)
    fake_opener(default=answer)
    (tmp_path / "m.json").write_text(json.dumps({"mods": [
        {"tp2": "slow", "name": "slow", "url": "https://gitlab.com/o/slow"},
        {"tp2": "fine", "name": "fine", "url": "https://x.example/fine.zip"}]}))
    monkeypatch.chdir(tmp_path)
    # what it waits, not how long it takes: the machine's own gh and git, asked
    # for a token, may take 15 s each
    waits = []
    monkeypatch.setattr(HttpClient, "_wait", lambda _self, _url, delay, _stop: waits.append(delay))
    for ask in ("_from_gh_cli", "_from_git_credential"):
        monkeypatch.setattr(auth, ask, lambda: None)
    out = io.StringIO()
    code = cli.main(["--manifest", "m.json", "--all-manifest-entries", "--target", "Mods",
                     "--no-discovery", "--json-report", "r.json"], stream=out)
    assert waits == [] and code == 1
    records = {r["folder"]: r for r in json.loads((tmp_path / "r.json").read_text())["records"]}
    assert records["fine"]["status"] == "ok"
    assert records["slow"]["status"] == "failed"          # "Retry the failed" takes it
    assert "try again after" in records["slow"]["detail"]


def test_a_gitlab_copy_is_counted_as_not_compared_never_offered(tmp_path, monkeypatch):
    """ADR-0081 with ADR-0079: the scan lists GitHub only - a repository there
    of the same name is not where this copy came from."""
    from test_take_newer import ARGS, CATALOGUE, WEIDU, make, mod_zip, record, run

    from test_discovery_end_to_end import DiscoveryStub
    commit = archive("g%2FEndlessBG1")

    class Stub(DiscoveryStub):
        def get_json(self, url):
            if url.endswith("g%2FEndlessBG1/releases?per_page=20"):
                return [release("v1.0")]
            return super().get_json(url)
    stub = Stub({}, {}, {commit: mod_zip("v1.0")})
    make(tmp_path, monkeypatch, stub,
         WEIDU, CATALOGUE)
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": "EndlessBG1", "name": "Endless BG1",
         "urls": ["https://gitlab.com/g/EndlessBG1"]}]}))
    (tmp_path / "vc.json").write_text(json.dumps({"Gibberlings3/EndlessBG1": {"tag": "v2.0"}}))
    assert run(ARGS)[0] == 0 and stub.downloaded == [commit]

    code, out = run(ARGS)

    assert code == 0 and "1 not compared" in out and "0 offered" in out, out
    assert not record(tmp_path)["newer"]


# ------------------------------------------------- review of #197
TAG_ONLY = {f"{API}{ARMAMENT}/repository/tags?per_page=1": [
    {"name": "v2", "commit": {"id": SHA}}]}


@pytest.mark.parametrize("status", [403, 404])
def test_releases_switched_off_leave_the_tags(status):
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": status, **TAG_ONLY})
    got = resolve(client)
    assert got.ok and got.candidate.version == "v2"


def test_removed_or_private_is_said_only_when_the_project_is_not_there():
    there = Client({f"{API}{ARMAMENT}/releases?per_page=20": 403,
                    f"{API}{ARMAMENT}": {"default_branch": "main"}})
    assert "removed or private" not in resolve(there).reason


@pytest.mark.parametrize("path, named", [("-/releases/v1", "v1"), ("-/tags/v1.5", "v1.5"),
                                         ("-/tree/dev", "dev")])
def test_a_link_that_names_a_release_tag_or_branch_says_what_is_taken_instead(path, named):
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [release()]})
    got = resolve(client, url=f"https://gitlab.com/morpheus562/Forgotten-Armament/{path}")
    assert got.ok and any(named in w and "v8.0" in w for w in got.warnings), got.warnings


def linked(*links, platform="linux", **source):
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [release(links=links)]})
    return resolve(client, platform=platform, **source)


UP = "https://gitlab.com/o/r/uploads/x"


def test_only_an_https_link_is_an_attachment_and_the_others_are_said():
    got = linked({"name": "m.zip", "url": "http://gitlab.com/o/r/uploads/x/m.zip"})
    assert got.candidate.url == archive(ARMAMENT)
    assert any("https" in w for w in got.warnings), got.warnings


def test_a_pinned_asset_is_that_file_and_the_reason_is_true():
    links = ({"name": "a.zip", "url": f"{UP}/a.zip"}, {"name": "bb.zip", "url": f"{UP}/bb.zip"})
    assert linked(*links, asset="bb.zip").candidate.filename == "bb.zip"
    got = linked({"name": "m.zip", "url": "http://x.example/m.zip"}, asset="m.zip")
    assert not got.ok and "no uploaded file that can be used" in got.reason


def test_a_pinned_sha256_goes_with_the_source_archive_and_the_attachment():
    pin = "e" * 64
    assert linked(sha256=pin).candidate.sha256 == pin
    assert linked({"name": "a.zip", "url": f"{UP}/a.zip"}, sha256=pin).candidate.sha256 == pin


def test_the_direct_asset_address_and_the_links_name():
    got = linked({"name": "mod.zip", "url": f"{UP}/1",
                  "direct_asset_url": "https://gitlab.com/o/r/-/releases/v8.0/downloads/get"})
    assert got.candidate.url == "https://gitlab.com/o/r/-/releases/v8.0/downloads/get"
    assert got.candidate.filename == "mod.zip"


def test_two_links_with_one_file_name_keep_their_system():
    got = linked({"name": "Windows", "url": f"{UP}/1/mod.zip"},
                 {"name": "Linux", "url": f"{UP}/2/mod.zip"})
    assert got.candidate.url == f"{UP}/2/mod.zip"


def test_an_attachment_elsewhere_says_where_it_comes_from():
    got = linked({"name": "a.zip", "url": "https://files.example/a.zip"})
    assert any("files.example" in w for w in got.warnings), got.warnings


def test_attachments_that_hold_nothing_to_install_are_said():
    got = linked({"name": "notes.txt", "url": f"{UP}/notes.txt"})
    assert got.candidate.url == archive(ARMAMENT)
    assert any("notes.txt" in w for w in got.warnings), got.warnings


def test_an_exe_attachment_only_when_allowed():
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [
        release(links=[{"name": "m.exe", "url": f"{UP}/m.exe"}])]})
    source = ModSource(key="fa", name="fa",
                       url="https://gitlab.com/morpheus562/Forgotten-Armament")
    assert LandingPageResolver(client, platform="linux").resolve(
        source).candidate.url == archive(ARMAMENT)
    assert LandingPageResolver(client, platform="linux", allow_exe=True).resolve(
        source).candidate.url == f"{UP}/m.exe"


def test_a_release_with_no_commit_is_not_a_download():
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [release(sha="main")]})
    got = resolve(client)
    assert not got.ok and "no commit" in got.reason


@pytest.mark.parametrize("headers", [{}, {"Retry-After": "1"}])
def test_a_limit_that_goes_on_is_to_try_again(fake_opener, headers):
    fake_opener(default=limited(headers))
    with pytest.raises(HttpStatusError) as caught:
        HttpClient(retries=3, sleep=lambda _s: None).get_json(f"{API}o%2Fr")
    assert "gitlab.com's request limit: try again after" in str(caught.value)


def test_another_hosts_limit_is_not_gitlabs(fake_opener):
    slept = []
    fake_opener(default=limited({"Retry-After": "600"}, then=b"{}"))
    HttpClient(sleep=slept.append).get_json("https://x.example/a")
    assert slept


def test_the_pin_names_the_tag_and_the_links_name_not_the_tp2s_version():
    from iemod_fetch.manifest import Manifest
    from iemod_fetch.pinning import build_pinned_manifest
    from iemod_fetch.report import Record, Status
    source = ModSource(key="fa", name="fa",
                       url="https://gitlab.com/morpheus562/Forgotten-Armament")
    manifest = Manifest(sources={"fa": source}, order=["fa"])
    record = Record("fa", Status.OK, "", source_key="fa", origin="release-asset",
                    url="https://gitlab.com/o/r/-/releases/v8.0/downloads/get",
                    version="8.0", tag="v8.0", asset="mod.zip", sha256="d" * 64)
    entry = build_pinned_manifest(manifest, [record])["mods"][0]
    assert (entry["release_tag"], entry["asset"]) == ("v8.0", "mod.zip")


def test_pinning_again_does_not_grow_the_notes():
    from iemod_fetch.manifest import Manifest
    from iemod_fetch.pinning import build_pinned_manifest
    from iemod_fetch.report import Record, Status
    source = ModSource(key="fa", name="fa", url=archive(ARMAMENT),
                       notes="source page: https://gitlab.com/o/r")
    manifest = Manifest(sources={"fa": source}, order=["fa"])
    record = Record("fa", Status.OK, "", source_key="fa", url=archive(ARMAMENT),
                    origin="branch-snapshot", sha256="d" * 64)
    entry = build_pinned_manifest(manifest, [record])["mods"][0]
    assert entry["notes"] == "source page: https://gitlab.com/o/r"


def test_a_github_asset_link_that_gives_another_file_says_so():
    class GitHub:
        def get_json(self, url):
            return {"tag_name": "v2", "assets": [
                {"name": "m.zip",
                 "browser_download_url": "https://github.com/o/r/releases/download/v2/m.zip"}]}
    named = "https://github.com/o/r/releases/download/v1/m.zip"
    got = GitHubResolver(GitHub()).resolve(ModSource(key="m", name="m", url=named))
    assert any(named in w and "v2" in w for w in got.warnings), got.warnings


# ------------------------------------------------- review of the delta of #197
def pinned_v2(status, state_version="v1", **pin):
    from iemod_fetch.manifest import Manifest
    from iemod_fetch.pinning import build_pinned_manifest
    from iemod_fetch.report import Record
    source = ModSource(key="m", name="m", github="o/m", **pin)
    kept = {"m": {"version": state_version, "asset": "m1.zip", "sha256": "1" * 64,
                  "origin": "release-asset",
                  "url": "https://github.com/o/m/releases/download/v1/m1.zip"}}
    planned = status.value == "planned"
    record = Record("m", status, "", source_key="m",
                    **({"origin": "release-asset", "version": "v2", "tag": "v2",
                        "url": "https://github.com/o/m/releases/download/v2/m2.zip"}
                       if planned else {}))
    return build_pinned_manifest(Manifest(sources={"m": source}, order=["m"]),
                                 [record], kept)["mods"][0]


@pytest.mark.parametrize("status", ["skipped", "planned"])
def test_the_manifests_pin_is_not_mixed_with_the_older_copy_on_disk(status):
    from iemod_fetch.report import Status
    entry = pinned_v2(Status(status), release_tag="v2", asset="m2.zip", sha256="2" * 64)
    assert (entry["release_tag"], entry["asset"], entry["sha256"]) == ("v2", "m2.zip", "2" * 64)


@pytest.mark.parametrize("origin", ["supplied", "direct", "page-link"])
def test_a_file_that_is_no_release_is_given_no_release_tag(origin):
    from iemod_fetch.manifest import Manifest
    from iemod_fetch.pinning import build_pinned_manifest
    from iemod_fetch.report import Record, Status
    source = ModSource(key="m", name="m", url="https://x.example/p")
    record = Record("m", Status.OK, "", source_key="m", origin=origin, version="8.0",
                    url="https://x.example/m.zip", sha256="d" * 64)
    entry = build_pinned_manifest(Manifest(sources={"m": source}, order=["m"]),
                                  [record])["mods"][0]
    assert "release_tag" not in entry


@pytest.mark.parametrize("path, taken", [("-/releases/v8.0", "v8.0"), ("-/releases/a%2Fb", "a/b")])
def test_no_warning_when_the_name_in_the_link_is_the_one_taken(path, taken):
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [release(taken)]})
    got = resolve(client, url=f"https://gitlab.com/morpheus562/Forgotten-Armament/{path}")
    assert got.ok and not any("the link names" in w for w in got.warnings), got.warnings


def test_a_pinned_link_says_nothing_of_the_name_and_a_branch_advises_no_tag():
    client = Client({f"{API}{ARMAMENT}/releases/v7": [],
                     f"{API}{ARMAMENT}/releases?per_page=20": [release()]})
    here = "https://gitlab.com/morpheus562/Forgotten-Armament"
    branch = resolve(client, url=f"{here}/-/tree/dev")
    assert any("dev" in w for w in branch.warnings)
    assert not any("release_tag" in w for w in branch.warnings), branch.warnings
    pinned = Client({f"{API}{ARMAMENT}/releases/v8.0": release()})
    got = resolve(pinned, url=f"{here}/-/releases/v1", release_tag="v8.0")
    assert got.ok and not got.warnings


@pytest.mark.parametrize("status", [403, 404])
def test_a_pinned_tag_without_a_release_is_that_tags_source(status):
    client = Client({f"{API}{ARMAMENT}/releases/v2": status,
                     f"{API}{ARMAMENT}/repository/tags/v2": {"name": "v2", "commit": {"id": SHA}}})
    got = resolve(client, release_tag="v2")
    assert got.ok and (got.candidate.url, got.candidate.version) == (archive(ARMAMENT), "v2")


def test_brackets_in_a_pinned_name_are_the_name():
    got = linked({"name": "Mod [EE].zip", "url": f"{UP}/get"}, asset="Mod [EE].zip")
    assert got.ok, got.reason


def test_a_pinned_asset_that_is_gone_is_not_replaced_by_the_source():
    got = linked({"name": "other.zip", "url": f"{UP}/other.zip"}, asset="mine.zip")
    assert not got.ok and "mine.zip" in got.reason


def test_the_address_behind_a_direct_asset_address_is_checked_too():
    plain = linked({"name": "a.zip", "url": "http://x.example/a.zip",
                    "direct_asset_url": f"{UP}/a.zip"})
    assert plain.candidate.url == archive(ARMAMENT)
    away = linked({"name": "a.zip", "url": "https://files.example/a.zip",
                   "direct_asset_url": f"{UP}/a.zip"})
    assert any("files.example" in w for w in away.warnings), away.warnings


def test_a_limit_on_a_page_is_to_try_again_too(fake_opener):
    fake_opener(default=limited({"Retry-After": "600"}))
    got = LandingPageResolver(HttpClient(sleep=lambda _s: None)).resolve(
        ModSource(key="fa", name="fa", url="https://gitlab.com/o/r/uploads/abc/get"))
    assert "request limit: try again after" in got.reason, got.reason


def test_a_redirect_to_a_named_page_says_it_too():
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": [release()]},
                    page="https://gitlab.com/morpheus562/Forgotten-Armament/-/releases/v1")
    got = resolve(client, url="https://morpheus-mart.example/kitpack")
    assert any("'v1'" in w for w in got.warnings), got.warnings


class Releases:
    """GitHub's latest release, v2, with the given assets."""

    def __init__(self, *names, zipball=None):
        self.data = {"tag_name": "v2", "assets": [
            {"name": n, "browser_download_url": f"https://github.com/o/r/releases/download/v2/{n}"}
            for n in names]}
        if zipball:
            self.data["zipball_url"] = zipball

    def get_json(self, url):
        return self.data


def github(url, client, **source):
    return GitHubResolver(client).resolve(ModSource(key="m", name="m", url=url, **source))


@pytest.mark.parametrize("url, source", [
    ("https://github.com/O/R/releases/download/v2/M.zip", {}),
    ("https://github.com/o/r/releases/download/v2/m.zip?raw=1", {}),
    ("https://github.com/o/r/releases/download/v1/m.zip", {"asset": "m.zip"}),
])
def test_no_warning_for_the_same_file_or_a_pinned_one(url, source):
    assert github(url, Releases("m.zip"), **source).warnings == []


def test_the_source_taken_for_a_named_file_says_so():
    named = "https://github.com/o/r/releases/download/v1/m.zip"
    got = github(named, Releases(zipball="https://api.github.com/repos/o/r/zipball/v2"))
    assert any(named in w for w in got.warnings), got.warnings


def test_a_second_pin_keeps_the_projects_address_in_the_notes():
    from iemod_fetch.manifest import Manifest
    from iemod_fetch.pinning import build_pinned_manifest
    from iemod_fetch.report import Record, Status
    source = ModSource(key="fa", name="fa", url=archive(ARMAMENT))
    record = Record("fa", Status.OK, "", source_key="fa", url=archive(ARMAMENT),
                    origin="branch-snapshot", sha256="d" * 64)
    entry = build_pinned_manifest(Manifest(sources={"fa": source}, order=["fa"]),
                                  [record])["mods"][0]
    assert entry["notes"] == "source page: https://gitlab.com/morpheus562/Forgotten-Armament"


# ---------------------------------------- review of the second delta of #197
def test_an_older_state_without_the_assets_name_is_not_given_the_manifests():
    from iemod_fetch.manifest import Manifest
    from iemod_fetch.pinning import build_pinned_manifest
    from iemod_fetch.report import Record, Status
    source = ModSource(key="m", name="m", github="o/m", release_tag="v2", asset="m2.zip")
    kept = {"m": {"version": "v1", "sha256": "1" * 64, "origin": "release-asset",
                  "url": "https://github.com/o/m/releases/download/v1/m1.zip"}}
    entry = build_pinned_manifest(Manifest(sources={"m": source}, order=["m"]),
                                  [Record("m", Status.SKIPPED, "", source_key="m")],
                                  kept)["mods"][0]
    assert (entry["release_tag"], entry["asset"], entry["sha256"]) == ("v1", "m1.zip", "1" * 64)


def test_a_project_name_that_has_source_in_it_is_the_mods_own():
    from iemod_fetch.resolvers import _is_sources
    here = ModSource(key="x", name="x", url="https://gitlab.com/o/dark-source")
    assert not _is_sources("dark-source-v2.zip", here)


def test_two_source_code_links_of_one_name_are_still_source_code():
    got = linked({"name": "Source code", "url": f"{UP}/1/fa.zip"},
                 {"name": "Windows", "url": f"{UP}/2/fa.zip"}, platform="linux")
    assert got.candidate.url == f"{UP}/2/fa.zip", got.candidate.url


def test_a_pinned_asset_is_not_looked_for_in_a_tags_source():
    client = Client({f"{API}{ARMAMENT}/releases/v2": 404,
                     f"{API}{ARMAMENT}/repository/tags/v2": {"name": "v2", "commit": {"id": SHA}}})
    assert not resolve(client, release_tag="v2", asset="mine.zip").ok


@pytest.mark.parametrize("status", [403, 404])
def test_releases_that_cannot_be_had_are_said_when_a_tag_is_taken(status):
    client = Client({f"{API}{ARMAMENT}/releases?per_page=20": status, **TAG_ONLY})
    got = resolve(client)
    assert any("releases" in w and str(status) in w for w in got.warnings), got.warnings


def test_a_gitlab_source_passed_over_is_named_with_why(fake_opener, tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("m/m.tp2", "BACKUP ~x~")
    data = buf.getvalue()

    def answer(request):
        if urllib.parse.urlsplit(request.full_url).hostname == "gitlab.com":
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests",
                                         {"Retry-After": "600"}, None)
        return FakeResponse(data, headers={"Content-Type": "application/zip"},
                            url=request.full_url)
    fake_opener(default=answer)
    (tmp_path / "m.json").write_text(json.dumps({"mods": [
        {"tp2": "m", "name": "m", "url": "https://gitlab.com/o/m"}]}))
    (tmp_path / "lcc.json").write_text(json.dumps({"mods": [
        {"tp2": "m", "name": "m", "urls": ["https://x.example/m.zip"]}]}))
    monkeypatch.chdir(tmp_path)
    out = io.StringIO()
    code = cli.main(["--manifest", "m.json", "--all-manifest-entries", "--target", "Mods",
                     "-c", "lcc.json", "--no-discovery", "--json-report", "r.json"],
                    stream=out)
    report = json.loads((tmp_path / "r.json").read_text())
    assert code == 0, out.getvalue()
    assert any("gitlab.com/o/m" in w and "request limit" in w
               for w in report["records"][0]["warnings"]), report["records"][0]["warnings"]
