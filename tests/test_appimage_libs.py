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
def test_a_programs_libraries_are_read_and_carried_is_by_name(tmp_path):
    shutil.copy(os.path.realpath("/bin/ls"), tmp_path / "program")
    needed, carried = appimage_libs.needs(str(tmp_path))
    assert needed["libc.so.6"] == ["program"] and carried == {"program"}
    assert appimage_libs.missing(needed, carried, set())["libc.so.6"] == ["program"]
    assert "libc.so.6" not in appimage_libs.missing(needed, {"libc.so.6"}, set())
    assert "libc.so.6" not in appimage_libs.missing(needed, set(), {"libc.so.6"})


def test_an_empty_folder_is_no_verdict(tmp_path):
    with pytest.raises(SystemExit, match="nothing was checked"):
        appimage_libs.check(str(tmp_path))


def test_a_missing_library_stops_the_build_and_is_named(monkeypatch):
    needed = {"libxcb-shape.so.0": ["plugins/platforms/libqxcb.so"], "libGL.so.1": ["Gui"]}
    monkeypatch.setattr(appimage_libs, "needs", lambda _root: (needed, {"libz.so.1"}))
    with pytest.raises(SystemExit, match=r"libxcb-shape\.so\.0 \(needed by .*libqxcb"):
        appimage_libs.check(".")
    monkeypatch.setattr(appimage_libs, "needs",
                        lambda _root: (needed, {"libz.so.1", "libxcb-shape.so.0"}))
    appimage_libs.check(".")


@pytest.mark.parametrize("name", ["libGL.so.1", "libgbm.so.1", "libxcb.so.1", "libc.so.6",
                                  "libwayland-client.so.0"])
def test_a_library_that_must_be_the_systems_stops_the_build(monkeypatch, name):
    monkeypatch.setattr(appimage_libs, "needs", lambda _root: ({}, {"libz.so.1", name}))
    with pytest.raises(SystemExit, match=re.escape(name)):
        appimage_libs.check(".")


def test_what_is_carried_all_the_same_is_on_the_list():
    assert appimage_libs.excludelist() >= appimage_libs.CARRIED      # no stale exception


def test_the_drivers_half_leaves_the_bundle(tmp_path):
    inner = tmp_path / "_internal"
    inner.mkdir()
    for name in ("libgbm.so.1", "libxcb-shape.so.0"):
        (inner / name).write_bytes(b"")
    gui_bundle.drop_driver_libraries(str(tmp_path))
    assert os.listdir(inner) == ["libxcb-shape.so.0"]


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
