"""
URL facts, with no network attached.

These three functions answer questions about a URL string: which repository does
it name, what is really behind this forum interstitial, how do I ask Dropbox for
the file rather than the viewer page. None of them fetches anything.

They lived in `resolvers` — which does HTTP — until the architecture contract in
`.importlinter` refused the import that `catalogues` needed to reach them.
`catalogues` had been working around it with a function-local `from .resolvers
import repo_from_url` to dodge a cycle, which is the usual sign that a pure
thing is trapped inside an impure module. Extracting them makes the catalogue
layer honestly pure, and makes these testable without a client at all.
"""
import re
import urllib.parse

ARCHIVE_EXT = (".iemod", ".zip", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz",
               ".7z", ".rar")

# Forum software wraps outbound links in an interstitial; the real target is a
# query parameter on it.
_REDIRECT_PARAMS = ("target", "url", "u", "redirect", "link")
_INTERSTITIAL = re.compile(r"/(leaving|redirect|goto|out)(\.\w+)?/?$", re.IGNORECASE)
_REPO_PART = re.compile(r"[A-Za-z0-9._-]+")


def has_archive_ext(path: str) -> bool:
    lowered = (path or "").lower()
    return any(lowered.endswith(ext) for ext in ARCHIVE_EXT)


def unwrap_redirect(url: str) -> str:
    """Return the real destination behind a forum 'you are leaving' interstitial."""
    parsed = urllib.parse.urlsplit(url or "")
    if not _INTERSTITIAL.search(parsed.path):
        return url
    query = urllib.parse.parse_qs(parsed.query)
    for key in _REDIRECT_PARAMS:
        for value in query.get(key, ()):
            if value.startswith(("http://", "https://")):
                return value
    return url


# Where code is published: never a forum, whatever its paths are called.
CODE_HOSTS = frozenset({"github.com", "gitlab.com", "bitbucket.org", "codeberg.org",
                        "sourceforge.net"})


def is_forum_post(url: str) -> bool:
    """
    A forum thread, or a file attached to one: anyone in the thread may have
    posted it. Measured on 2026-10-23 (GUI-AUDIT M7 item 58), with GitHub out
    of reach: from the Beamdog threads lcc-docs lists, 8 mods of one EET log
    got a file that was not the mod (a save game, debug logs, a patch, another
    mod, a sound) and two got one years behind their authors' releases
    (Ascension v1.5 BETA for 2.1.0, Finch v4.0 for v6.0).
    """
    parts = urllib.parse.urlsplit(url or "")
    host, path = (parts.hostname or "").lower(), parts.path.lower()
    segments = set(path.split("/"))
    # XenForo keeps the route in the query: `index.php?threads/45508/` is a
    # thread (baldurs-gate.de's link to a dead Dark Tidings .rar), while
    # `index.php?resources/...` is the author's own release page.
    route = parts.query.lower().lstrip("/") if path.endswith("/index.php") else ""
    if host.removeprefix("www.") in CODE_HOSTS:
        return False                    # a repository named `topic` is no thread
    return (host.startswith("forums.")
            or bool(segments & {"topic", "discussion", "threads"})   # G3: /forums/topic/
            or path.endswith("/viewtopic.php")
            or route.startswith("threads/"))


def is_url(url: str) -> bool:
    """False for what cannot be read as an address at all ("https://[bad")."""
    try:
        urllib.parse.urlsplit(url or "")
    except ValueError:
        return False
    return True


def repo_from_url(url: str) -> str | None:
    """Extract owner/repo from a github.com URL. None for a profile URL, and
    for what is no URL ("https://[bad"): one bad link is one bad link."""
    try:
        parsed = urllib.parse.urlparse(url or "")
    except ValueError:
        return None
    if parsed.hostname not in ("github.com", "www.github.com"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    repo = repo.removesuffix(".git")
    if not _REPO_PART.fullmatch(owner) or not _REPO_PART.fullmatch(repo):
        return None
    return f"{owner}/{repo}"


# gitlab.com's own pages: no group or person is called so
_NOT_PROJECTS = frozenset({"api", "groups", "users", "explore", "dashboard", "help",
                           "search", "snippets"})
# a project's pages that name no file
_PROJECT_PAGES = ("releases", "tags", "tree")
# pages of a project that are not the project
_OTHER_PAGES = frozenset({"issues", "merge_requests", "snippets", "search", "pipelines"})
# names GitLab lets no project or subgroup take (docs.gitlab.com/user/reserved_names),
# so at any depth they are a page or a file's way
_RESERVED = frozenset({"tree", "raw", "blob", "blame", "builds", "commits", "wikis"})
_A_VERSION = re.compile(r"v?\d")


def _old_file(parts: list[str]) -> bool:
    """A file's archive from before "/-/": `archive` and `repository` are free
    names, so by the shape of each way."""
    for i in range(2, len(parts) - 1):
        word, after = parts[i], parts[i + 1:]
        if word == "archive" and has_archive_ext(after[-1]):
            return True
        if word == "repository" and (after[0].startswith("archive")
                                     or after[-1].startswith("archive.")):
            return True
    return False


def _gitlab_page(url: str) -> tuple[str, str] | None:
    """(project, the release, tag or branch the address names) for a page of
    a gitlab.com project - a project may sit under groups. None for anything
    else: a link to a file stays that file."""
    parsed = urllib.parse.urlparse(url or "")
    if parsed.hostname not in ("gitlab.com", "www.gitlab.com"):
        return None
    path, mark, under = parsed.path.partition("/-/")
    parts = [p for p in path.split("/") if p]
    rest: list[str] = []
    if mark:
        rest = [p for p in under.split("/") if p]
        if not rest or rest[0] not in _PROJECT_PAGES:
            return None
    else:
        if _old_file(parts) or (len(parts) > 2 and parts[2] in _OTHER_PAGES):
            return None
        at = next((i for i in range(2, len(parts)) if parts[i] in _RESERVED), None)
        if at is not None:
            if parts[at] != "tree":
                return None
            parts, rest = parts[:at], parts[at:]
        # `releases` and `tags` are free names: a page only as "owner/project/
        # releases", with a version, or with a file after it
        elif (len(parts) > 2 and parts[2] in ("releases", "tags")
                and (len(parts) == 3 or "downloads" in parts[3:]
                     or (len(parts) == 4 and _A_VERSION.match(parts[3])))):
            parts, rest = parts[:2], parts[2:]
    if rest[:1] == ["releases"] and "downloads" in rest[1:]:         # its file
        return None
    if len(parts) < 2 or parts[0] in _NOT_PROJECTS or "uploads" in parts:
        return None
    parts[-1] = parts[-1].removesuffix(".git")
    if not all(_REPO_PART.fullmatch(part) for part in parts):
        return None
    named = urllib.parse.unquote("/".join(rest[1:]))
    return "/".join(parts), "" if named.startswith("permalink") else named


def gitlab_project(url: str) -> str | None:
    """The project of a gitlab.com page (ADR-0081), else None."""
    page = _gitlab_page(url)
    return page[0] if page else None


def gitlab_named(url: str) -> str:
    """The release, tag or branch a project's page names, or ''."""
    page = _gitlab_page(url)
    return page[1] if page else ""


def gitlab_archive_url(project: str, commit: str) -> str:
    """GitLab's source archive of a commit, by its public API."""
    return (f"https://gitlab.com/api/v4/projects/{urllib.parse.quote(project, safe='')}"
            f"/repository/archive.zip?sha={commit}")


_GITLAB_ARCHIVE = re.compile(
    r"https://gitlab\.com/api/v4/projects/([\w.%-]+)/repository/archive\.zip\?sha=([0-9a-f]{40})")


def gitlab_archive(url: str) -> tuple[str, str] | None:
    """(project, commit) when `url` is GitLab's source archive of a commit,
    else None."""
    match = _GITLAB_ARCHIVE.fullmatch(url or "")
    return (urllib.parse.unquote(match.group(1)), match.group(2)) if match else None


def normalize_dropbox(url: str) -> str:
    """Force dl=1 without destroying the rest of the query (rlkey, st, ...)."""
    parsed = urllib.parse.urlsplit(url)
    query = [(k, v) for k, v in
             urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
             if k != "dl"]
    query.append(("dl", "1"))
    return urllib.parse.urlunsplit(
        parsed._replace(query=urllib.parse.urlencode(query), fragment=""))


_COMMIT_ZIPBALL = re.compile(
    r"https://api\.github\.com/repos/([\w.-]+/[\w.-]+)/zipball/([0-9a-f]{40})")


def commit_zipball(url: str) -> tuple[str, str] | None:
    """(owner/repo, commit) when `url` is GitHub's source archive of a commit -
    how a branch snapshot is named and pinned (ADR-0065) - else None."""
    match = _COMMIT_ZIPBALL.fullmatch(url or "")
    return (match.group(1), match.group(2)) if match else None

