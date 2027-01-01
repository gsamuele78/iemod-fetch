"""Shared test doubles: an offline urllib opener so no test ever touches the network."""
import http.server
import importlib.util
import email.message
import io
import json
import os
import socketserver
import sys
import urllib.error
import urllib.request

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


OFFLINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offline")
_spec = importlib.util.spec_from_file_location("offline", os.path.join(OFFLINE, "sitecustomize.py"))
offline = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(offline)
if not os.environ.get(offline.LOG):         # a pytest a test started has it already
    offline.hold()


@pytest.fixture(autouse=True)
def _no_test_goes_out(tmp_path_factory, monkeypatch):
    """A connection or a name outside this computer fails the test that asked,
    even where the program takes the refusal in its stride; so in the Python
    programs it starts (tests/offline/sitecustomize.py)."""
    tried = tmp_path_factory.mktemp("net") / "tried.txt"
    monkeypatch.setenv(offline.LOG, str(tried))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(
        filter(None, (OFFLINE, os.environ.get("PYTHONPATH")))))
    yield tried
    if tried.exists():
        pytest.fail("it went out to the network:\n" + tried.read_text(encoding="utf-8"),
                    pytrace=False)


@pytest.fixture(autouse=True)
def _log_in_a_temporary_folder(tmp_path_factory, monkeypatch):
    """No test writes the application's log into the home folder."""
    monkeypatch.setenv("IEMOD_FETCH_LOG_DIR", str(tmp_path_factory.mktemp("log")))
    yield
    from iemod_fetch import applog
    applog.stop()
    # kept, the folders of each test were looked for in every line the next ones logged,
    # and compiled again at each new one: test_cli_end_to_end took 25 s for 2
    applog._folders.clear()


class FakeResponse(io.BytesIO):
    """Minimal stand-in for http.client.HTTPResponse."""

    def __init__(self, body=b"", status=200, headers=None, url="https://example.invalid/"):
        super().__init__(body if isinstance(body, bytes) else body.encode("utf-8"))
        self.status = status
        self.code = status
        self.url = url
        self.headers = _Headers(headers or {})

    def geturl(self):
        return self.url

    def info(self):
        return self.headers

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class _Headers(dict):
    def get(self, key, default=None):
        for k, v in self.items():
            if k.lower() == str(key).lower():
                return v
        return default

    def get_params(self, failobj=None, header="content-type"):   # as http.client's own do
        message = email.message.Message()
        for name, value in self.items():
            message[name] = value
        return message.get_params(failobj, header)


class RecordingOpener:
    """Records every Request it is asked to open and replays scripted responses."""

    def __init__(self, routes=None, default=None):
        self.routes = routes or {}          # substring -> callable(req) | FakeResponse factory
        self.default = default
        self.requests = []                  # list of urllib.request.Request

    def open(self, req, *args, **kwargs):
        if isinstance(req, str):
            req = urllib.request.Request(req)
        self.requests.append(req)
        for needle, handler in self.routes.items():
            if needle in req.full_url:
                return handler(req) if callable(handler) else handler
        if self.default is not None:
            return self.default(req) if callable(self.default) else self.default
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", None, None)

    # convenience assertions
    def header_sent_to(self, needle, header):
        for r in self.requests:
            if needle in r.full_url:
                return r.get_header(header.capitalize()) or r.headers.get(header)
        return None

    @property
    def urls(self):
        return [r.full_url for r in self.requests]


@pytest.fixture
def fake_opener(monkeypatch):
    """Install a RecordingOpener in place of urllib.request.build_opener."""
    holder = {}

    def install(routes=None, default=None):
        opener = RecordingOpener(routes, default)
        holder["opener"] = opener
        monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: opener)
        return opener

    install.get = lambda: holder.get("opener")
    return install


class LoopbackServer(http.server.ThreadingHTTPServer):
    """HTTPServer looks its own address up by name as it starts: on GitHub's Intel
    Macs that took the first one of a process 35 s."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def json_response(payload, status=200):
    return FakeResponse(json.dumps(payload).encode("utf-8"), status=status,
                        headers={"Content-Type": "application/json"})


# ---------------------------------------------------------------- hypothesis
# Two profiles. The pull-request run stays fast enough that nobody skips it; the
# nightly job gets the budget where a rare counterexample actually lives.
try:
    from hypothesis import HealthCheck, settings

    settings.register_profile(
        "default", max_examples=300, deadline=None,
        suppress_health_check=[HealthCheck.too_slow])
    settings.register_profile(
        "nightly", max_examples=20000, deadline=None,
        suppress_health_check=[HealthCheck.too_slow])
    settings.load_profile(__import__("os").environ.get("HYPOTHESIS_PROFILE",
                                                       "default"))
except ImportError:                          # pragma: no cover - stdlib-only run
    pass


def pytest_configure(config):
    # Hypothesis emits this on slow CI runners; it is a timing observation, not
    # a defect in the code under test. Registered here rather than in
    # pyproject.toml so a run without Hypothesis does not fail on the filter.
    try:
        import hypothesis.errors  # noqa: F401
    except ImportError:                      # pragma: no cover - stdlib-only run
        return
    config.addinivalue_line(
        "filterwarnings", "ignore::hypothesis.errors.NonInteractiveExampleWarning")


@pytest.fixture(autouse=True)
def _no_community_data_refresh(tmp_path_factory, monkeypatch):
    """
    A run refreshes the community data cache when it starts (ADR-0032). Tests
    never reach GitHub and never touch the user's real cache: the refresh is
    off and the cache is an empty directory, unless a test turns it on.
    """
    monkeypatch.setenv("IEMOD_NO_UPDATE_DATA", "1")
    monkeypatch.setenv("IEMOD_DATA_DIR", str(tmp_path_factory.mktemp("data-cache")))


@pytest.fixture(autouse=True)
def _not_in_a_sandbox(tmp_path_factory, monkeypatch):
    """
    The suite as if it ran outside a sandbox, wherever it runs: from a
    Flatpak (an IDE's terminal) /.flatpak-info exists, and every install test
    would meet "cannot see whether the game is running" (ADR-0063). The
    sandbox tests point gamelock at a file of their own; FLATPAK_ID likewise.
    """
    from iemod_fetch import gamelock
    monkeypatch.setattr(gamelock, "FLATPAK_INFO",
                        str(tmp_path_factory.mktemp("no-sandbox") / ".flatpak-info"))
    monkeypatch.delenv("FLATPAK_ID", raising=False)
