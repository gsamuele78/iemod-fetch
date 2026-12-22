"""
The AppImage's libraries against AppImage's excludelist (ADR-0060, amendment):
4.2.0's first builds lacked libxcb-shape and libwayland-cursor, and their
window opened neither on Debian trixie nor on Wayland alone.
"""
import os
import re
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "packaging"))
import appimage_libs  # noqa: E402
import gui_bundle  # noqa: E402


def test_the_excludelist_is_read_without_its_comments():
    names = appimage_libs.excludelist()
    assert {"libwayland-client.so.0", "libX11.so.6", "libc.so.6"} <= names
    # what the AppImage must carry itself; commented out there, or never there
    assert not {"libwayland-cursor.so.0", "libxcb-cursor.so.0", "libcrypt.so.1"} & names
    assert all(re.fullmatch(r"\S+\.so(\.\d+)*", name) for name in names)


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("readelf"),
                    reason="readelf (binutils), on Linux")
def test_a_library_no_desktop_has_is_missing_and_one_carried_is_not(tmp_path, monkeypatch):
    shutil.copy(os.path.realpath("/bin/ls"), tmp_path / "program")
    needed, _carried = appimage_libs.needs(str(tmp_path))
    assert "libc.so.6" in needed
    monkeypatch.setattr(appimage_libs, "excludelist", set)
    assert appimage_libs.missing(str(tmp_path))["libc.so.6"] == ["program"]
    (tmp_path / "libc.so.6").write_bytes(b"")
    assert "libc.so.6" not in appimage_libs.missing(str(tmp_path))


def test_an_empty_folder_is_no_verdict(tmp_path):
    with pytest.raises(SystemExit, match="nothing was checked"):
        appimage_libs.missing(str(tmp_path))


def test_a_missing_library_stops_the_build_and_is_named(monkeypatch):
    monkeypatch.setattr(appimage_libs, "missing", lambda _root: {})
    appimage_libs.check(".")
    monkeypatch.setattr(appimage_libs, "missing",
                        lambda _root: {"libxcb-shape.so.0": ["plugins/platforms/libqxcb.so"]})
    with pytest.raises(SystemExit, match=r"libxcb-shape\.so\.0 \(needed by .*libqxcb"):
        appimage_libs.check(".")


def test_waylands_libraries_are_put_in_the_bundle_by_name(monkeypatch):
    monkeypatch.setattr(gui_bundle.platform, "system", lambda: "Linux")
    monkeypatch.setattr(gui_bundle, "library_path", lambda name: f"/lib/{name}")
    assert gui_bundle.wayland_args() == ["--add-binary", "/lib/libwayland-cursor.so.0:.",
                                         "--add-binary", "/lib/libwayland-egl.so.1:."]
    monkeypatch.setattr(gui_bundle, "library_path", lambda _name: None)
    with pytest.raises(SystemExit, match="libwayland-cursor0"):
        gui_bundle.wayland_args()
    monkeypatch.setattr(gui_bundle.platform, "system", lambda: "Windows")
    assert gui_bundle.wayland_args() == []
