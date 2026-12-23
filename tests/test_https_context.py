"""
One TLS context per process (ADR-0048): building one loads the system's
trust store - on Windows every certificate of the store, parsed while the
GIL is held, 50-240 ms measured on the runner - so a download started from
the wizard froze its window. Built once, shared by every HttpClient, and
built by the wizard before its window is drawn.
"""
import ssl
import sys
import urllib.error
import urllib.request

import pytest

from iemod_fetch import api, net


@pytest.fixture
def fresh(monkeypatch):
    """No context built yet, and every build counted."""
    monkeypatch.setattr(net, "_HTTPS_CONTEXT", None)
    built = []
    real = ssl.create_default_context

    def counting(*args, **kwargs):
        built.append(1)
        return real(*args, **kwargs)
    # http.client builds through this hook (PEP 476), and so does net
    monkeypatch.setattr(net.ssl, "_create_default_https_context", counting)
    return built


def _https_handler(client):
    return next(h for h in client._opener.handlers
                if isinstance(h, urllib.request.HTTPSHandler))


def test_every_client_shares_one_context_built_once(fresh):
    first, second = net.HttpClient(), net.HttpClient(allow_http=True)
    assert len(fresh) == 1
    assert _https_handler(first)._context is _https_handler(second)._context
    assert _https_handler(first)._context is net.https_context()


def test_the_shared_context_still_verifies(fresh):
    """Sharing changes when it is built, not what it accepts: the settings
    of the context http.client would have built itself."""
    import http.client
    context = net.https_context()
    theirs = http.client._create_https_context(11)
    assert context.verify_mode == theirs.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is theirs.check_hostname is True
    assert context.minimum_version == theirs.minimum_version
    assert context.options == theirs.options
    assert context.post_handshake_auth == theirs.post_handshake_auth


def test_prepare_https_builds_it_ahead_of_any_run(fresh):
    api.prepare_https()
    assert len(fresh) == 1 and net._HTTPS_CONTEXT is not None
    net.HttpClient()
    assert len(fresh) == 1          # the run finds it built


def test_a_site_s_pep_476_hook_is_still_honoured(monkeypatch):
    """A site that sets ssl._create_default_https_context (a corporate CA, a
    test) got that context from urllib before; it still does."""
    monkeypatch.setattr(net, "_HTTPS_CONTEXT", None)
    theirs = ssl.create_default_context()
    monkeypatch.setattr(net.ssl, "_create_default_https_context", lambda: theirs)
    assert _https_handler(net.HttpClient())._context is theirs


def test_a_failed_early_build_does_not_stop_the_wizard(monkeypatch):
    """SSLKEYLOGFILE in a folder that does not exist makes the build raise:
    prepare_https lets the window open, keeps nothing, and the first run
    meets the error itself, as a failed run, as before ADR-0048."""
    monkeypatch.setattr(net, "_HTTPS_CONTEXT", None)

    def broken():
        raise FileNotFoundError(2, "No such file or directory", "/nowhere/keys.log")
    monkeypatch.setattr(net.ssl, "_create_default_https_context", broken)
    api.prepare_https()
    assert net._HTTPS_CONTEXT is None
    with pytest.raises(FileNotFoundError):
        net.HttpClient()


# ---------------------------------------- a bundle on another distribution
# A self-signed CA made for this test (openssl req -x509 -newkey ec ...), key discarded.
CA = """-----BEGIN CERTIFICATE-----
MIIBkjCCATmgAwIBAgIULlGm6Q0DHJY59MXik7jS3+3clccwCgYIKoZIzj0EAwIw
HjEcMBoGA1UEAwwTaWVtb2QtZmV0Y2ggdGVzdCBDQTAgFw0yNjEyMjIxODU5MTJa
GA8yMTI2MTEyODE4NTkxMlowHjEcMBoGA1UEAwwTaWVtb2QtZmV0Y2ggdGVzdCBD
QTBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABJZeoBgiU8yH9i8C2L3etukWBw6L
pRYedIwfBmkVzF+LGPbM2nw6EzHBhwVxFnOsg36YdY4cc+QsD6GAGThiwMOjUzBR
MB0GA1UdDgQWBBQOob3ZWqsb8m6fB24D6RW5T6xm3DAfBgNVHSMEGDAWgBQOob3Z
Wqsb8m6fB24D6RW5T6xm3DAPBgNVHRMBAf8EBTADAQH/MAoGCCqGSM49BAMCA0cA
MEQCIB8tkxYIqcPpBKNYdX1Aw3HvhhlUdYshv+nUoDawknENAiB5uSI4WKl9Cjdh
oC/XhQbLlh1OjL4GMq1u9PeAkEZxUA==
-----END CERTIFICATE-----
"""


@pytest.fixture
def elsewhere(monkeypatch, tmp_path):
    """OpenSSL's own folder is not on this system: Ubuntu's, on Fedora."""
    for name in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(name, raising=False)
    nowhere = ssl.DefaultVerifyPaths(None, None, "SSL_CERT_FILE", "/usr/lib/ssl/cert.pem",
                                     "SSL_CERT_DIR", "/usr/lib/ssl/certs")
    monkeypatch.setattr(net.ssl, "get_default_verify_paths", lambda: nowhere)
    bundle = tmp_path / "ca-bundle.pem"
    bundle.write_text(CA)
    monkeypatch.setattr(net, "CA_BUNDLES", (str(tmp_path / "absent.crt"), str(bundle)))
    monkeypatch.setattr(net, "CA_FOLDER", str(tmp_path / "no-folder"))
    return bundle


def _trusted(context):
    return [dict(x[0] for x in cert["subject"])["commonName"] for cert in context.get_ca_certs()]


def test_the_distributions_certificates_are_found_where_openssl_does_not_look(elsewhere):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    net._system_cas(context)
    assert _trusted(context) == ["iemod-fetch test CA"]
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


@pytest.mark.parametrize("name", ["SSL_CERT_FILE", "SSL_CERT_DIR"])
def test_the_users_own_certificates_are_not_added_to(elsewhere, monkeypatch, name):
    monkeypatch.setenv(name, "/the/users/own")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    net._system_cas(context)
    assert _trusted(context) == []


def test_openssls_own_place_is_enough(elsewhere, monkeypatch):
    own = elsewhere.parent / "certs"
    own.mkdir()
    (own / "0a1b2c3d.0").write_text(CA)
    found = ssl.DefaultVerifyPaths(None, str(own), "", "", "", "")
    monkeypatch.setattr(net.ssl, "get_default_verify_paths", lambda: found)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    net._system_cas(context)
    assert _trusted(context) == []


@pytest.mark.parametrize("held", [[], ["ca-certificates.crt"]])
def test_a_folder_of_its_own_with_nothing_openssl_opens_is_not_enough(elsewhere, monkeypatch,
                                                                     tmp_path, held):
    """Review of #148: the folder is there, but no file named by its hash."""
    own = tmp_path / "certs"
    own.mkdir()
    for name in held:
        (own / name).write_text(CA)
    monkeypatch.setattr(net.ssl, "get_default_verify_paths",
                        lambda: ssl.DefaultVerifyPaths(None, str(own), "", "", "", ""))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    assert net._system_cas(context) and _trusted(context) == ["iemod-fetch test CA"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux's certificates")
def test_the_shared_context_takes_them(fresh, elsewhere, monkeypatch):
    monkeypatch.setattr(net.ssl, "_create_default_https_context",
                        lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    assert _trusted(net.https_context()) == ["iemod-fetch test CA"]


def test_a_bundle_with_no_certificate_in_it_is_passed_over(elsewhere, monkeypatch, tmp_path):
    empty = tmp_path / "empty.crt"
    empty.write_text("")
    monkeypatch.setattr(net, "CA_BUNDLES", (str(empty), str(elsewhere)))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    assert net._system_cas(context) and _trusted(context) == ["iemod-fetch test CA"]


def test_a_system_with_no_certificates_says_what_to_do(fresh, elsewhere, monkeypatch):
    """Not a bare CERTIFICATE_VERIFY_FAILED; and verification stays on."""
    monkeypatch.setattr(net, "CA_BUNDLES", ())
    monkeypatch.setattr(net.sys, "platform", "linux")
    client = net.HttpClient(retries=1)
    assert net.https_context().verify_mode == ssl.CERT_REQUIRED

    def refused():
        raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed"))
    with pytest.raises(net.NetworkError, match="SSL_CERT_FILE"):
        client._with_retries("https://example.org/", refused)

    def unreachable():
        raise urllib.error.URLError(ConnectionRefusedError(111, "refused"))
    with pytest.raises(net.NetworkError) as other:       # another fault: not said
        client._with_retries("https://example.org/", unreachable)
    assert "SSL_CERT_FILE" not in str(other.value)


def test_check_https_answers_for_the_command_line_and_the_wizard(monkeypatch):
    import io

    from iemod_fetch import cli

    def said():
        out = io.StringIO()
        return cli.main(["--check-https"], stream=out), out.getvalue().strip()
    asked = []
    monkeypatch.setattr(net.HttpClient, "read_bytes",
                        lambda self, url, limit=None: asked.append(url) or b"")
    assert said() == (0, "https ok") and asked[0].startswith("https://")

    def refused(self, url, limit=None):
        raise net.NetworkError(f"{url}: not verified")
    monkeypatch.setattr(net.HttpClient, "read_bytes", refused)
    code, text = said()
    assert code == 1 and "not verified" in text

    def forbidden(self, url, limit=None):             # a proxy's answer: verified all the same
        raise net.HttpStatusError(url, 403, "Forbidden")
    monkeypatch.setattr(net.HttpClient, "read_bytes", forbidden)
    assert said() == (0, "https ok (HTTP 403)")


@pytest.mark.parametrize("status", [403, 404, 429, 500, 503])
def test_any_answer_is_a_verified_connection(monkeypatch, status):
    """Through the client's own retries: 429 and 5xx end there as "giving up"."""
    import urllib.error

    from iemod_fetch import api
    asked = []

    def answers(self, url, *args, **kwargs):
        asked.append(url)
        raise urllib.error.HTTPError(url, status, "no", {}, None)
    monkeypatch.setattr(net.HttpClient, "open", answers)
    monkeypatch.setattr(net.HttpClient, "_wait", lambda *a, **k: None)
    assert api.check_https() == (True, f"https ok (HTTP {status})")
    assert len(asked) == (2 if status in net._RETRYABLE_STATUS else 1)


def test_a_connection_that_never_answers_is_not_ok(monkeypatch):
    import urllib.error

    from iemod_fetch import api

    def fails(self, url, *args, **kwargs):
        raise urllib.error.URLError("CERTIFICATE_VERIFY_FAILED")
    monkeypatch.setattr(net.HttpClient, "open", fails)
    monkeypatch.setattr(net.HttpClient, "_wait", lambda *a, **k: None)
    ok, text = api.check_https()
    assert not ok and "CERTIFICATE_VERIFY_FAILED" in text


def test_check_https_does_not_read_the_ini(tmp_path, monkeypatch):
    import io

    from iemod_fetch import api, cli
    (tmp_path / "iemod-fetch.ini").write_text("not an ini")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(api, "check_https", lambda: (True, "https ok"))
    assert cli.main(["--check-https"], stream=io.StringIO()) == 0
