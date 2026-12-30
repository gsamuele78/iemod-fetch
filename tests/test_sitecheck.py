"""
Has the file on the site changed since it was downloaded? (ADR-0083, part B)

What can be told is only that: never "a new version". A strong ETag on both
sides decides; else a different length; a Last-Modified alone only "might
have"; a link that answers a page or a 404 "no longer answers"; a copy with no
validator, or a link whose address changes each time, "not compared".
"""
import pytest

from iemod_fetch.freshness import file_verdict

URL = "https://forums.beamdog.com/uploads/FileUpload/2c/93c3.zip"
KEPT = {"url": URL, "etag": '"abc"', "last_modified": "Mon, 01 Dec 2026 10:00:00 GMT",
        "content_length": 1000}


def now(**fields):
    base = {"status": 200, "etag": '"abc"', "last_modified": KEPT["last_modified"],
            "content_length": 1000, "content_type": "application/zip"}
    base.update(fields)
    return base


@pytest.mark.parametrize("seen, verdict", [
    (now(), "unchanged"),
    (now(etag='"xyz"', content_length=2000), "changed"),              # a strong ETag and size
    (now(etag='"abc"', content_length=2000), "unchanged"),            # ... even over the length
    (now(etag=None, content_length=2000), "changed"),                 # no ETag: the length
    (now(etag=None, last_modified="Tue, 02 Dec 2026 10:00:00 GMT"), "might have changed"),
    (now(etag='W/"weak"', content_length=1000,
         last_modified="Tue, 02 Dec 2026 10:00:00 GMT"), "might have changed"),  # a weak one: no
    (now(status=404), "no longer answers"),
    (now(etag=None, content_type="text/html; charset=utf-8"), "no longer answers"),  # a page
])
def test_what_the_site_says_of_the_file(seen, verdict):
    assert file_verdict(KEPT, seen)[0] == verdict


def test_a_copy_without_validators_is_not_compared():
    assert file_verdict({"url": URL}, now())[0] == "not compared"


def test_a_link_whose_address_changes_each_time_is_not_compared():
    kept = dict(KEPT, url="https://download1346.mediafire.com/abc/def/mod.zip")
    assert file_verdict(kept, now())[0] == "not compared"
    signed = dict(KEPT, url="https://x.s3.amazonaws.com/m.zip?X-Amz-Signature=1&Expires=2")
    assert file_verdict(signed, now())[0] == "not compared"


def test_no_answer_is_said_and_never_changed():
    """D: the docs promise "the site did not answer" - a verdict of its own,
    said in the run and the wizard, never "changed"."""
    assert file_verdict(KEPT, None) == ("no answer", "the site did not answer: not compared")


def test_the_words_never_say_a_new_version():
    for seen in (now(etag='"xyz"', content_length=2), now(etag=None, last_modified="x"),
                 now(status=404)):
        _verdict, text = file_verdict(KEPT, seen)
        assert "version" not in text.lower() and "since your download" in text or \
            "no longer" in text


# ------------------------------------------ the second review of #198 (N7, N9)
@pytest.mark.parametrize("status", [401, 403, 408, 425, 429, 500, 502, 503])
def test_a_site_busy_or_refusing_did_not_answer(status):
    """N7: a 429 or a 503 was said "the link no longer answers with the
    file" - it said nothing of the file."""
    verdict, text = file_verdict(KEPT, now(status=status))
    assert verdict == "no answer" and "did not answer" in text


@pytest.mark.parametrize("status", [404, 410])
def test_a_link_gone_no_longer_answers(status):
    assert file_verdict(KEPT, now(status=status))[0] == "no longer answers"


def test_another_etag_with_the_same_size_and_date_only_might_have_changed():
    """N9: a server's nodes each give their own ETag for one file."""
    assert file_verdict(KEPT, now(etag='"xyz"'))[0] == "might have changed"
    assert file_verdict(KEPT, now(etag='"xyz"', content_length=2000))[0] == "changed"
    assert file_verdict(KEPT, now(etag='"xyz"', last_modified="Tue, 02 Dec 2026 10:00:00 GMT"))[
        0] == "changed"


def test_the_same_etag_is_the_same_file_whatever_type_it_is_said():
    """N9: a site that says text/html of every file, with the same ETag."""
    assert file_verdict(KEPT, now(content_type="text/html"))[0] == "unchanged"
    assert file_verdict(KEPT, now(etag='"xyz"', content_type="text/html"))[0] == \
        "no longer answers"
