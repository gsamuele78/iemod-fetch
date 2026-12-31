"""
Phase 4, download and extraction, driven like a player drives it (M3,
GUI-AUDIT item 18, ADR-0039). The downloader is injected: it answers the way
api.download_selection answers, sending its events from other threads as the
run's worker pool does (test_download_selection.py checks the real one).
"""
import json
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from iemod_fetch import api  # noqa: E402
from iemod_fetch_gui.pages.download import DownloadPage  # noqa: E402
from iemod_fetch_gui.window import PHASES, MainWindow  # noqa: E402


def event(kind, **fields):
    return {"schema_version": 1, "event": kind, **fields}


def record(folder, status, detail="", size=0):
    return {"folder": folder, "status": status, "detail": detail, "url": None,
            "version": None, "bytes": size, "error_code": None}


class Fake:
    """Downloads `mods`; those in `failing` fail until `failing` is emptied."""

    def __init__(self, mods=("ub", "tweaks"), failing=(), progress=3, hold=False):
        self.mods, self.failing, self.progress = list(mods), set(failing), progress
        self.hold = hold                    # wait for cancel before finishing
        self.calls = []
        self.started = threading.Event()

    def __call__(self, folder, on_event, cancel, only):
        self.calls.append(list(only))
        mods = [m for m in self.mods if not only or m in only]
        records = []

        def pool():                         # the run's worker threads
            on_event(event("run_started", mods=len(mods)))
            for mod in mods:
                on_event(event("mod_started", folder=mod))
                self.started.set()
                if self.hold:
                    cancel.wait(5)
                if cancel.is_set():
                    records.append(record(mod, "cancelled", "stopped while it was downloaded or unpacked"))
                    on_event(event("mod_finished", folder=mod, status="cancelled",
                                   detail="stopped while it was downloaded or unpacked"))
                    continue
                for n in range(1, self.progress + 1):
                    on_event(event("download_progress", folder=mod, bytes=n * 1000,
                                   total=self.progress * 1000))
                if mod in self.failing:
                    records.append(record(mod, "failed", "HTTP 404"))
                    on_event(event("mod_finished", folder=mod, status="failed",
                                   detail="HTTP 404"))
                    continue
                on_event(event("mod_extracting", folder=mod))
                records.append(record(mod, "ok", f"installed {mod}.tp2", 3000))
                on_event(event("mod_finished", folder=mod, status="ok",
                               detail=f"installed {mod}.tp2"))
            on_event(event("run_finished", cancelled=cancel.is_set(), counts={}))
        thread = threading.Thread(target=pool)
        thread.start()
        thread.join()
        counts = {}
        for r in records:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        return {"records": records, "cancelled": cancel.is_set(), "counts": counts,
                "exit_code": 0 if all(r["status"] == "ok" for r in records) else 1}


def page(qtbot, tmp_path, fake, confirm=None):
    widget = DownloadPage(str(tmp_path), fake,
                          confirm=confirm or (lambda parent, title, text, details: True))
    qtbot.addWidget(widget)
    return widget


def run(qtbot, widget, only=None):
    with qtbot.waitSignal(widget.finished, timeout=5000):
        if only is None:
            widget.start_button.click()
        else:
            widget.retry_button.click()


def states(widget):
    return {folder: item.text(1) for folder, item in widget.rows.items()}


def test_nothing_is_downloaded_until_the_player_asks(qtbot, tmp_path):
    fake = Fake()
    widget = page(qtbot, tmp_path, fake)
    assert fake.calls == [] and not widget.is_complete()
    run(qtbot, widget)
    assert fake.calls == [[]]
    assert states(widget) == {"ub": "Done", "tweaks": "Done"}
    assert widget.is_complete() and not widget.retry_button.isEnabled()
    assert "2 done" in widget.summary.text()
    assert widget.rows["ub"].text(2) == "2.9 KiB"


def test_progress_reaches_the_window_at_most_ten_times_a_second(qtbot, tmp_path):
    fake = Fake(mods=["ub"], progress=2000)
    widget = page(qtbot, tmp_path, fake)
    shown = []
    widget._bridge.event.connect(lambda e: shown.append(e["event"]))
    run(qtbot, widget)
    # 2,000 chunks in well under a second: the first and the last one pass
    assert 2 <= shown.count("download_progress") < 50
    assert widget.rows["ub"].text(1) == "Done"


def test_a_failed_mod_can_be_retried_alone(qtbot, tmp_path):
    fake = Fake(failing=["tweaks"])
    widget = page(qtbot, tmp_path, fake)
    run(qtbot, widget)
    assert states(widget) == {"ub": "Done", "tweaks": "Failed"}
    assert widget.rows["tweaks"].text(3) == "HTTP 404"
    assert not widget.is_complete() and widget.retry_button.isEnabled()
    fake.failing.clear()
    with qtbot.waitSignal(widget.completeChanged, timeout=5000,
                          check_params_cb=lambda complete: complete):
        widget.retry_button.click()
    assert fake.calls[-1] == ["tweaks"]
    assert states(widget) == {"ub": "Done", "tweaks": "Done"}       # ub kept, not redone


def test_cancel_stops_the_run_and_says_so(qtbot, tmp_path):
    fake = Fake(hold=True)
    widget = page(qtbot, tmp_path, fake)
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.start_button.click()
        assert fake.started.wait(5)
        assert widget.cancel_button.isEnabled() and not widget.start_button.isEnabled()
        widget.cancel_button.click()
    assert set(states(widget).values()) == {"Cancelled"}
    assert widget.summary.text().startswith("Cancelled")
    assert not widget.is_complete() and widget.start_button.isEnabled()


def test_a_download_that_cannot_start_is_shown_not_a_crash(qtbot, tmp_path):
    def broken(*_args):
        raise RuntimeError("no download source: no manifest")
    widget = page(qtbot, tmp_path, broken)
    run(qtbot, widget)
    assert "no download source" in widget.summary.text()
    assert not widget.is_complete() and widget.start_button.isEnabled()


def test_the_wizard_goes_on_once_every_mod_is_there(qtbot, tmp_path):
    assert PHASES[3:] == ["Download and extraction", "Installation"]
    fake = Fake()
    main = MainWindow(str(tmp_path), load=lambda game, project: [],
                      check=lambda *a: {"findings": [], "stale": [], "rules_checked": 0,
                                        "planned": False, "problem": None},
                      plan=lambda *a: {}, download=fake)
    qtbot.addWidget(main)
    main.stack.setCurrentIndex(3)
    main._refresh()
    assert main.pages[3] is main.download and not main.next.isEnabled()
    run(qtbot, main.download)
    assert main.next.isEnabled()


def test_a_new_selection_starts_the_phase_again(qtbot, tmp_path):
    # Review of #39: a complete download of the old selection let Next through
    # with a mod added since and never downloaded.
    widget = page(qtbot, tmp_path, Fake())
    widget.prepare(("EET", ("ub",)))
    run(qtbot, widget)
    assert widget.is_complete()
    widget.prepare(("EET", ("ub",)))                    # same selection: kept
    assert widget.is_complete()
    widget.prepare(("EET", ("ub", "tweaks")))            # another: start again
    assert not widget.is_complete() and widget.rows == {}
    assert "what is here already is checked" in widget.summary.text()


def test_a_retried_mod_the_selection_no_longer_has_leaves_the_list(qtbot, tmp_path):
    fake = Fake(failing=["tweaks"])
    widget = page(qtbot, tmp_path, fake)
    run(qtbot, widget)
    fake.mods = ["ub"]                   # the run's plan no longer has tweaks
    run(qtbot, widget, only=True)
    assert fake.calls[-1] == ["tweaks"]
    assert set(widget.rows) == {"ub"} and widget.is_complete()
    assert not widget.retry_button.isEnabled()


def test_back_waits_for_a_running_download(qtbot, tmp_path):
    fake = Fake(hold=True)
    main = MainWindow(str(tmp_path), load=lambda game, project: [],
                      check=lambda *a: {"findings": [], "stale": [], "rules_checked": 0,
                                        "planned": False, "problem": None},
                      plan=lambda *a: {}, download=fake)
    qtbot.addWidget(main)
    main.stack.setCurrentIndex(3)
    main._refresh()
    assert main.back.isEnabled()
    with qtbot.waitSignal(main.download.finished, timeout=5000):
        main.download.start_button.click()
        assert fake.started.wait(5)
        assert not main.back.isEnabled() and not main.next.isEnabled()
        main.go_back()                                   # refused while it runs
        assert main.current == 3
        main.download.stop()
    assert main.back.isEnabled()


# ------------------------------------------- a newer GitHub release (item 59)
OFFER = {"version": "2.1.0", "installed": "v1.5 BETA", "repo": "Gibberlings3/Ascension",
         "date": "2025-05-18", "url": None}


class Offering(Fake):
    """`ascension` came from a forum post; GitHub has 2.1.0 until it is taken."""

    def __init__(self):
        super().__init__(mods=("ascension", "ub"))
        self.taken = []

    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        self.taken.append(list(take_newer or []))
        result = super().__call__(folder, on_event, cancel, only)
        for rec in result["records"]:
            rec["newer"] = (dict(OFFER) if rec["folder"] == "ascension"
                            and "ascension" not in (take_newer or []) else None)
        return result


def test_a_newer_release_is_offered_and_taken_only_when_ticked(qtbot, tmp_path):
    fake = Offering()
    widget = page(qtbot, tmp_path, fake)
    run(qtbot, widget)
    row = widget.rows["ascension"]
    assert "2.1.0 (Gibberlings3/Ascension)" in row.text(4)
    assert "v1.5 BETA" in row.toolTip(4)
    assert row.checkState(4) == Qt.CheckState.Unchecked
    assert widget.rows["ub"].data(4, Qt.ItemDataRole.CheckStateRole) is None
    assert "GitHub has a newer release" in widget.summary.text()
    assert not widget.newer_button.isEnabled()        # nothing ticked, nothing taken

    row.setCheckState(4, Qt.CheckState.Checked)
    assert widget.newer_button.isEnabled()
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.newer_button.click()

    assert fake.calls[-1] == ["ascension"] and fake.taken[-1] == ["ascension"]
    assert row.text(4) == "" and row.data(4, Qt.ItemDataRole.CheckStateRole) is None
    assert not widget.newer_button.isEnabled()


def test_a_plain_download_never_asks_for_a_newer_release(qtbot, tmp_path):
    fake = Offering()
    widget = page(qtbot, tmp_path, fake)
    run(qtbot, widget)
    assert fake.taken == [[]]


class TakeFails(Offering):
    """GitHub out of reach when the take is asked for: the core says manual."""

    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        result = super().__call__(folder, on_event, cancel, only, take_newer)
        if take_newer:
            for rec in result["records"]:
                rec.update(status="manual", newer=None,
                           detail="--take-newer: GitHub could not give it; the copy on "
                                  "disk is kept")
        return result


def _ticked_take(qtbot, widget):
    row = widget.rows["ascension"]
    row.setCheckState(4, Qt.CheckState.Checked)
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.newer_button.click()
    return row


def test_a_take_that_fails_leaves_the_mod_as_it_was(qtbot, tmp_path):
    """Review of #62: the row flipped to "No download found" and Next locked."""
    widget = page(qtbot, tmp_path, TakeFails())
    run(qtbot, widget)

    row = _ticked_take(qtbot, widget)

    assert row.text(1) == "Done" and widget.is_complete()
    assert "2.1.0" in row.text(4)                         # still offered, to retry
    assert "not installed" in row.text(3) and "GitHub could not" in row.text(3)
    assert not widget.retry_button.isEnabled()


def test_a_cancelled_take_leaves_the_mod_as_it_was(qtbot, tmp_path):
    fake = Offering()
    widget = page(qtbot, tmp_path, fake)
    run(qtbot, widget)
    widget.rows["ascension"].setCheckState(4, Qt.CheckState.Checked)
    fake.hold = True
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.newer_button.click()
        fake.started.wait(5)
        widget.stop()

    row = widget.rows["ascension"]
    assert row.text(1) == "Done" and widget.is_complete()
    assert "2.1.0" in row.text(4)


def test_space_ticks_the_selected_rows_offer(qtbot, tmp_path):
    """Review of #62: the box in the last column was out of the keyboard's reach."""
    widget = page(qtbot, tmp_path, Offering())
    run(qtbot, widget)
    widget.table.setCurrentItem(widget.rows["ascension"])

    qtbot.keyClick(widget.table, Qt.Key.Key_Space)

    assert widget.rows["ascension"].checkState(4) == Qt.CheckState.Checked
    assert widget.newer_button.isEnabled()
    widget.table.setCurrentItem(widget.rows["ub"])        # no offer: nothing to tick
    qtbot.keyClick(widget.table, Qt.Key.Key_Space)
    assert widget.rows["ub"].data(4, Qt.ItemDataRole.CheckStateRole) is None
    assert widget.newer_button.accessibleName()


# ------------------------------------------- a download supplied by hand (item 68)
class Gated(Fake):
    """`ub` has no download (its page is gated) until the player supplies a file."""

    def __init__(self):
        super().__init__(mods=("ub", "tweaks"))
        self.supplied = []
        self.threads = []

    def __call__(self, folder, on_event, cancel, only, supplied=None):
        self.calls.append(list(only))
        self.threads.append(threading.current_thread())
        records = []
        for mod in [m for m in self.mods if not only or m in only]:
            if mod == "ub" and not supplied:
                records.append({**record(mod, "manual", "no download found"),
                                "url": "https://www.gibberlings3.net/mods/ub/"})
            elif supplied and mod in supplied:
                self.supplied.append((mod, supplied[mod]))
                records.append({**record(mod, "ok", "installed from the file you chose",
                                         3000), "url": "https://www.gibberlings3.net/mods/ub/"})
            else:
                records.append(record(mod, "ok", f"installed {mod}.tp2", 3000))
        counts = {}
        for r in records:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        return {"records": records, "cancelled": False, "counts": counts, "exit_code": 0}


def test_a_gated_mod_is_opened_in_the_browser_and_supplied_by_hand(qtbot, tmp_path):
    gated, opened, asked = Gated(), [], []
    widget = DownloadPage(str(tmp_path), gated,
                          choose_file=lambda _parent, mod: asked.append(mod) or "/dl/ub.zip",
                          open_url=lambda url, _page: opened.append(url))
    qtbot.addWidget(widget)
    widget.start()
    qtbot.waitUntil(lambda: not widget.running(), timeout=5000)
    assert not widget.is_complete()
    assert "supplied by hand" in widget.summary.text()
    # nothing selected, or a mod already there: neither button applies
    assert not widget.page_button.isEnabled() and not widget.supply_button.isEnabled()
    widget.table.setCurrentItem(widget.rows["tweaks"])
    assert not widget.supply_button.isEnabled()
    widget.table.setCurrentItem(widget.rows["ub"])
    assert widget.page_button.isEnabled() and widget.supply_button.isEnabled()
    widget.page_button.click()
    assert opened == ["https://www.gibberlings3.net/mods/ub/"]
    widget.supply_button.click()
    qtbot.waitUntil(lambda: not widget.running(), timeout=5000)
    assert asked == ["ub"] and gated.supplied == [("ub", "/dl/ub.zip")]
    # hashing and unpacking a file of hundreds of MB never on the window's thread
    assert threading.main_thread() not in gated.threads
    assert gated.calls[-1] == ["ub"]                    # only that mod, nothing else
    assert widget.rows["ub"].text(1) == "Done" and widget.is_complete()


def test_choosing_no_file_starts_nothing(qtbot, tmp_path):
    gated = Gated()
    widget = DownloadPage(str(tmp_path), gated, choose_file=lambda *_a: "",
                          open_url=lambda _url, _page: None)
    qtbot.addWidget(widget)
    widget.start()
    qtbot.waitUntil(lambda: not widget.running(), timeout=5000)
    widget.table.setCurrentItem(widget.rows["ub"])
    widget.supply_button.click()
    assert not widget.running() and len(gated.calls) == 1 and gated.supplied == []


def test_a_row_with_no_page_has_nothing_to_open(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Fake(failing=("ub",)))
    widget.start()
    qtbot.waitUntil(lambda: not widget.running(), timeout=5000)
    widget.table.setCurrentItem(widget.rows["ub"])
    assert widget.supply_button.isEnabled() and not widget.page_button.isEnabled()


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)",
                                 "ftp://example.org/ub.zip", "C:\\Mods\\ub.zip"])
def test_only_a_web_page_is_ever_opened(qtbot, tmp_path, url):
    """Review of #108: a record's url is opened only when it is http(s)."""
    class Odd(Gated):
        def __call__(self, *args, **kwargs):
            result = super().__call__(*args, **kwargs)
            for r in result["records"]:
                if r["folder"] == "ub":
                    r["url"] = url
            return result
    opened = []
    widget = DownloadPage(str(tmp_path), Odd(), choose_file=lambda *_a: "",
                          open_url=lambda u, _page: opened.append(u))
    qtbot.addWidget(widget)
    widget.start()
    qtbot.waitUntil(lambda: not widget.running(), timeout=5000)
    widget.table.setCurrentItem(widget.rows["ub"])
    assert not widget.page_button.isEnabled()
    widget.open_page()                                  # even called directly
    assert opened == []



# ------------------------------- a newer release for a copy from GitHub (ADR-0079)
GITHUB_OFFER = dict(OFFER, installed="v2.0", installed_from="release")


class GitHubOffering(Offering):
    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        result = super().__call__(folder, on_event, cancel, only, take_newer)
        for rec in result["records"]:
            if rec["newer"]:
                rec["newer"] = dict(GITHUB_OFFER)
        return result


def test_a_github_copys_offer_says_which_release_it_is(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, GitHubOffering())
    run(qtbot, widget)
    assert "this copy is release v2.0" in widget.rows["ascension"].toolTip(4)
    assert "came from elsewhere" not in widget.summary.text()
    assert "GitHub has a newer release" in widget.summary.text()


def test_newer_releases_are_installed_only_once_confirmed(qtbot, tmp_path):
    asked = []
    answer = [False]

    def confirm(parent, title, text, details):
        asked.append(text + details)
        return answer[0]
    fake = Offering()
    widget = page(qtbot, tmp_path, fake, confirm=confirm)
    run(qtbot, widget)
    widget.rows["ascension"].setCheckState(4, Qt.CheckState.Checked)
    widget.newer_button.click()                       # refused: nothing starts
    assert fake.taken == [[]] and not widget.running()
    assert "ascension" in asked[0] and "2.1.0" in asked[0]
    assert "its folder in the game" in asked[0] and "--overwrite" not in asked[0]
    assert "60 an hour" in asked[0]                   # 200 mods: 200 requests (ADR-0079)
    answer[0] = True
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.newer_button.click()
    assert fake.taken[-1] == ["ascension"]


def test_every_newer_release_can_be_ticked_at_once(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Offering())
    run(qtbot, widget)
    assert widget.tick_all_button.isEnabled()
    widget.tick_all_button.click()
    assert widget.ticked() == ["ascension"]
    assert widget.rows["ub"].data(4, Qt.ItemDataRole.CheckStateRole) is None


class Said(Offering):
    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        result = super().__call__(folder, on_event, cancel, only, take_newer)
        result["releases"] = {"compared": 1, "offered": 1, "not_compared": 1,
                              "date": "2026-12-29", "scan": True,
                              "line": "krion64's scan of 2026-12-29: 1 compared, "
                                      "1 offered, 1 not compared"}
        return result


def test_the_summary_says_what_was_compared_for_newer_releases(qtbot, tmp_path):
    """Review of #192: no offer read as "up to date"."""
    widget = page(qtbot, tmp_path, Said())
    run(qtbot, widget)
    assert "krion64's scan of 2026-12-29" in widget.summary.text()
    assert "1 not compared" in widget.summary.text()



class Many(Fake):
    def __init__(self):
        super().__init__(mods=tuple(f"mod{n:03}" for n in range(200)))

    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        result = super().__call__(folder, on_event, cancel, only)
        for rec in result["records"]:
            rec["newer"] = dict(OFFER) if not take_newer else None
        return result


def test_the_confirmation_of_200_releases_fits_on_the_screen(qtbot, tmp_path):
    """Review of #192: 200 mods made a 3192 px box, its buttons off the screen."""
    asked = []

    def confirm(parent, title, text, details):
        asked.append((text, details))
        return False
    widget = page(qtbot, tmp_path, Many(), confirm=confirm)
    run(qtbot, widget)
    widget.tick_all()
    widget.newer_button.click()
    text, details = asked[0]
    assert len(text.splitlines()) <= 20 and "and 190 more" in text
    assert all(f"mod{n:03}" in details for n in range(200))


def test_the_real_confirmation_keeps_the_list_in_its_details(qtbot):
    from PySide6.QtWidgets import QMessageBox
    from iemod_fetch_gui.pages.download import confirmation_box
    box = confirmation_box(None, "Install?", "Replace 200 mods?", "\n".join(
        f"- mod{n}" for n in range(200)))
    qtbot.addWidget(box)
    assert box.detailedText().count("\n") == 199 and "mod199" not in box.text()
    assert box.standardButtons() & QMessageBox.StandardButton.Yes


class Changed(Offering):
    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        result = super().__call__(folder, on_event, cancel, only, take_newer)
        if take_newer:
            for rec in result["records"]:
                if rec["folder"] == "ascension":
                    rec["components_changed"] = (
                        'component 0 was "Portraits", is now "Delete all NPCs"')
        return result


def test_components_a_take_changed_are_said_in_the_summary(qtbot, tmp_path):
    """Second review of #192: said only in a 320 px column, while the summary
    said "1 done." - it may install the wrong thing."""
    widget = page(qtbot, tmp_path, Changed())
    run(qtbot, widget)
    widget.rows["ascension"].setCheckState(4, Qt.CheckState.Checked)
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.newer_button.click()
    said = widget.summary.text()
    assert "ascension" in said and "Delete all NPCs" in said and "selection" in said


# ----------------------------------- a tag, or a file changed on its site (ADR-0083)
TAG_OFFER = dict(OFFER, kind="tag", path="archive", installed="v1.0", installed_from="tag")


class Beyond(Fake):
    """`ascension` has a newer tag; `ub`'s file has changed on its site."""

    def __init__(self):
        super().__init__(mods=("ascension", "ub"))

    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        result = super().__call__(folder, on_event, cancel, only)
        for rec in result["records"]:
            rec["newer"] = dict(TAG_OFFER) if rec["folder"] == "ascension" else None
            rec["update_note"] = ("the file on the site has changed since your download"
                                  if rec["folder"] == "ub" else None)
        return result


def test_a_newer_tag_says_tag_and_a_changed_file_has_no_box(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Beyond())
    run(qtbot, widget)
    tag, ub = widget.rows["ascension"], widget.rows["ub"]
    assert "tag" in tag.text(4) and "release" not in tag.text(4)
    assert "tag" in tag.toolTip(4) and "no release" in tag.toolTip(4)
    assert tag.checkState(4) == Qt.CheckState.Unchecked             # a tag can be taken
    assert "changed since your download" in ub.text(4)
    assert ub.data(4, Qt.ItemDataRole.CheckStateRole) is None        # nothing to tick
    assert "changed since your download" in ub.toolTip(4)


def test_a_newer_tag_is_said_as_a_tag_in_the_summary_and_the_confirmation(qtbot, tmp_path):
    """The review of #198 (M7): "GitHub has a newer release" and "their newer
    GitHub release?" of a tag with no release."""
    asked = []

    def confirm(parent, title, text, details):
        asked.append(title + text + details)
        return False
    widget = page(qtbot, tmp_path, Beyond(), confirm=confirm)
    run(qtbot, widget)
    said = widget.summary.text()
    assert "newer tag" in said and "GitHub has a newer release" not in said
    widget.rows["ascension"].setCheckState(4, Qt.CheckState.Checked)
    widget.newer_button.click()
    assert "(tag, Gibberlings3/Ascension)" in asked[0]
    assert "newer GitHub release?" not in asked[0]


def test_take_newers_help_says_a_tag_too():
    from iemod_fetch.cli import build_parser
    helps = {a.dest: a.help for a in build_parser()._actions}
    assert "tag" in helps["take_newer"]


class TagWithRelease(Fake):
    def __init__(self):
        super().__init__(mods=("ascension",))

    def __call__(self, folder, on_event, cancel, only, take_newer=None):
        result = super().__call__(folder, on_event, cancel, only)
        for rec in result["records"]:
            rec["newer"] = dict(TAG_OFFER, path="release")
        return result


def test_a_newer_tag_with_a_release_is_not_said_without_one(qtbot, tmp_path):
    """The second review of #198 (N11): counted by kind, not by path."""
    widget = page(qtbot, tmp_path, TagWithRelease())
    run(qtbot, widget)
    said = widget.summary.text()
    assert "without a release" not in said and "newer release of 1 mod" in said


def test_the_confirmation_says_source_archive_only_for_a_tag_without_a_release(qtbot, tmp_path):
    """N11 for the confirmation: a tag with a release is taken as a release."""
    asked = []

    def confirm(parent, title, text, details):
        asked.append(text)
        return False
    for fake, archive in ((TagWithRelease(), False), (Beyond(), True)):
        widget = page(qtbot, tmp_path / str(archive), fake, confirm=confirm)
        run(qtbot, widget)
        widget.rows["ascension"].setCheckState(4, Qt.CheckState.Checked)
        widget.newer_button.click()
        assert ("its source archive" in asked[-1]) is archive


# ------------------------------- what today's list of mods lacks (ADR-0095)
def test_a_choice_no_list_has_is_said_and_forgotten_from_here(qtbot, tmp_path, monkeypatch):
    """Its mod cannot be downloaded: it held Next shut, and nothing said why."""
    from .test_mods import MODS, TP2
    chosen = [{"tp2": TP2, "component": 0, "label": "Restoration"},
              {"tp2": "Ghost/Ghost.tp2", "component": 3, "label": "A ghost"}]
    (tmp_path / api.SELECTION_FILE).write_text(json.dumps({"schema_version": 1, "installs": [
        {"game": "EET", "components": chosen}]}), encoding="utf-8")
    fake = Fake(mods=("bg1ub", "Ghost"), failing=("Ghost",))
    main = MainWindow(str(tmp_path), load=lambda *_: json.loads(json.dumps(MODS)),
                      check=lambda *_: {}, plan=lambda *_a, **_k: {}, download=fake)
    qtbot.addWidget(main)
    with qtbot.waitSignal(main.mods.loaded, timeout=5000):
        main.mods.start("EET")
    main.stack.setCurrentIndex(2)
    monkeypatch.setattr(main.order, "is_complete", lambda: True)
    main.go_next()
    assert main.current == 3 and not main.download.forget_button.isHidden()
    text = main.download.absent.text()
    assert "Ghost/Ghost.tp2 #3 (A ghost)" in text and "will not be installed" in text
    run(qtbot, main.download)
    qtbot.waitUntil(lambda: not main.mods.settling(), timeout=5000)
    assert not main.next.isEnabled()
    main.download.forget_button.click()
    assert states(main.download) == {"bg1ub": "Done"} and main.next.isEnabled()
    assert main.download.forget_button.isHidden()
    (install,) = api.load_selection(str(tmp_path / api.SELECTION_FILE)).installs
    assert [c.tp2 for c in install.components] == [TP2]


def test_a_mod_with_something_else_chosen_keeps_its_row(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Fake(mods=("a", "B"), failing=("B",)))
    run(qtbot, widget)
    widget.drop(["b"])
    assert states(widget) == {"a": "Done"} and widget.is_complete()


def test_what_is_still_missing_is_said_after_one_was_supplied(qtbot, tmp_path):
    """It said "1 done", with Next off for another mod and no word of it."""
    class Two(Gated):
        def __call__(self, folder, on_event, cancel, only, supplied=None):
            got = super().__call__(folder, on_event, cancel, only, supplied)
            for one in got["records"]:
                if one["folder"] == "tweaks":
                    one.update(status="failed", detail="timed out")
            return got
    widget = DownloadPage(str(tmp_path), Two(), choose_file=lambda *_: "/dl/ub.zip",
                          open_url=lambda *_: None)
    qtbot.addWidget(widget)
    widget.start()
    qtbot.waitUntil(lambda: not widget.running(), timeout=5000)
    assert "Still missing" not in widget.summary.text()             # the counts say it
    assert "Next waits until every mod is here" in widget.summary.text()
    widget.table.setCurrentItem(widget.rows["ub"])
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.supply_button.click()
    said = widget.summary.text()
    assert "Still missing: tweaks. " in said and "Next waits" in said and not widget.is_complete()


def test_a_missing_mod_that_is_dropped_is_not_still_missing(qtbot, tmp_path):
    """Next was on, and the page said that it waited for that mod."""
    widget = page(qtbot, tmp_path, Fake(mods=("a", "B"), failing=("B",)))
    run(qtbot, widget)
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.start(["B"])
    said = widget.summary.text()
    assert "1 failed" in said and "Still missing: B" in said and "Next waits" in said
    widget.drop(["b"])
    said = widget.summary.text()
    assert widget.is_complete()
    assert not any(words in said for words in ("failed", "missing", "Next waits", "by hand")), said


def test_one_tried_again_then_dropped_leaves_the_other_one_missing(qtbot, tmp_path):
    """It said "nothing to download. Still missing: C"."""
    widget = page(qtbot, tmp_path, Fake(mods=("a", "B", "C"), failing=("B", "C")))
    run(qtbot, widget)
    with qtbot.waitSignal(widget.finished, timeout=5000):
        widget.start(["B"])
    widget.drop(["b"])
    said = widget.summary.text()
    assert said.startswith("Still missing: C. ") and said.count("missing") == 1
    assert "Next waits" in said and "nothing" not in said and not widget.is_complete()


def test_what_is_dropped_before_any_download_changes_no_word(qtbot, tmp_path):
    widget = page(qtbot, tmp_path, Fake())
    said = widget.summary.text()
    widget.drop(["ub"])
    assert widget.summary.text() == said


@pytest.mark.parametrize("failing, said", [((), "Cancelled. Every mod chosen is here."),
                                           (("C",), "Cancelled. Still missing: C.")])
def test_a_cancel_that_counted_nothing_reads_as_two_sentences(qtbot, tmp_path, failing, said):
    widget = page(qtbot, tmp_path, Fake(mods=("a", "C"), failing=failing))
    run(qtbot, widget)
    widget._only = ["C"]
    widget._sum_up({**widget.result, "records": [], "counts": {}, "cancelled": True})
    assert widget.summary.text() == said


def test_after_a_cancel_next_is_not_said_to_wait(qtbot, tmp_path):
    fake = Fake(hold=True)
    widget = page(qtbot, tmp_path, fake)
    with qtbot.waitSignal(widget.finished, timeout=10000):
        widget.start()
        assert fake.started.wait(5)
        widget.stop()
    said = widget.summary.text()
    assert said.startswith("Cancelled: ") and "Next waits" not in said and not widget.is_complete()
