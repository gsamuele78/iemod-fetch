"""
packaging/gui_bundle.py (GUI-AUDIT item 20, ADR-0040): the helpers that do not
need PyInstaller - the zip's name, its licence files and its bytes, which are
the same for the same folder.
"""
import importlib.util
import os
import stat
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "gui_bundle", os.path.join(ROOT, "packaging", "gui_bundle.py"))
assert SPEC and SPEC.loader
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)

VERSIONS = {"qt": "6.12.0", "pyside6": "6.12.0", "pyinstaller": "6.22.3",
            "python": "3.12.3"}


def program(tmp_path):
    folder = tmp_path / "out" / bundle.NAME
    (folder / "_internal" / "PySide6").mkdir(parents=True)
    (folder / bundle.NAME).write_bytes(b"\x7fELF program")
    (folder / "_internal" / "PySide6" / "libQt6Core.so.6").write_bytes(b"qt")
    return folder


@pytest.mark.parametrize("system,machine,expected", [
    ("Linux", "x86_64", "linux-x86_64"), ("Windows", "AMD64", "windows-x86_64"),
    ("Darwin", "arm64", "macos-arm64"), ("Linux", "aarch64", "linux-arm64")])
def test_the_zip_is_named_for_its_system(monkeypatch, system, machine, expected):
    monkeypatch.setattr(bundle.platform, "system", lambda: system)
    monkeypatch.setattr(bundle.platform, "machine", lambda: machine)
    assert bundle.tag() == expected


def test_the_qt_notice_names_the_licence_versions_and_source():
    text = bundle.notice(VERSIONS)
    assert "LGPL-3.0-only" in text and "Qt 6.12.0" in text and "PySide6 6.12.0" in text
    # the source of the exact versions, not the folder of all of them
    assert "https://download.qt.io/official_releases/qt/6.12/6.12.0/submodules/\n" in text
    assert "/QtForPython/pyside6/PySide6-6.12.0-src/\n" in text
    assert "licenses/LGPL-3.0-only.txt" in text and "licenses/GPL-3.0-only.txt" in text


def test_the_folder_carries_the_licences(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "versions", lambda: VERSIONS)
    folder = program(tmp_path)
    bundle.add_licences(str(folder))
    assert (folder / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
    assert sorted(os.listdir(folder / "licenses")) == ["GPL-3.0-only.txt",
                                                       "LGPL-3.0-only.txt",
                                                       "Python-LICENSE.txt",
                                                       "filelock-LICENSE",
                                                       "publicsuffixlist-LICENSE"]
    # MIT asks for its text and notice, which the licence file is: no source offer
    assert "MIT License" in (folder / "licenses" / "filelock-LICENSE").read_text(encoding="utf-8")
    assert not (folder / "NOTICE-filelock.txt").exists()
    # the runtime library's own licence, MPL-2.0 (ADR-0043)
    mpl = (folder / "licenses" / "publicsuffixlist-LICENSE").read_text(encoding="utf-8")
    assert "Mozilla Public License" in mpl
    notice = (folder / "NOTICE-publicsuffixlist.txt").read_text(encoding="utf-8")
    assert "unmodified" in notice and "https://pypi.org/project/publicsuffixlist/" in notice
    lgpl = (folder / "licenses" / "LGPL-3.0-only.txt").read_text(encoding="utf-8")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in lgpl and "Version 3" in lgpl
    assert "Qt 6.12.0" in (folder / "NOTICE-Qt.txt").read_text(encoding="utf-8")


def test_the_same_folder_zips_to_the_same_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "tag", lambda: "linux-x86_64")
    folder = program(tmp_path)
    first = bundle.pack(str(folder), str(tmp_path / "a"))
    os.utime(folder / bundle.NAME, (1_900_000_000, 1_900_000_000))
    second = bundle.pack(str(folder), str(tmp_path / "b"))
    with open(first, "rb") as a, open(second, "rb") as b:
        assert a.read() == b.read()
    assert os.path.basename(first) == "iemod-fetch-gui-linux-x86_64.zip"
    with zipfile.ZipFile(first) as zf:
        assert zf.namelist() == [f"{bundle.NAME}/{bundle.NAME}",
                                 f"{bundle.NAME}/_internal/PySide6/libQt6Core.so.6"]


def links(base):
    """Qt's framework links as a macOS .app holds them; skip where none can be made."""
    if os.name == "nt":             # Windows builds hold no links; its links take no '/'
        pytest.skip("links are a macOS and Linux matter")
    versions = base / "QtCore.framework" / "Versions"
    (versions / "A").mkdir(parents=True)
    (versions / "A" / "QtCore").write_bytes(b"qt")
    try:
        os.symlink("A", versions / "Current", target_is_directory=True)
        os.symlink("Versions/Current/QtCore", versions.parent / "QtCore")
    except OSError:                 # Windows without the privilege to make links
        pytest.skip("cannot make a symbolic link here")


def test_links_in_a_macos_app_stay_links(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "tag", lambda: "macos-arm64")
    app = tmp_path / "out" / f"{bundle.NAME}.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / bundle.NAME).write_bytes(b"program")
    links(app / "Contents" / "Frameworks")
    path = bundle.pack(str(app), str(tmp_path / "dist"))
    with zipfile.ZipFile(path) as zf:
        entries = {i.filename: i for i in zf.infolist()}
        prefix = f"{bundle.NAME}.app/Contents/Frameworks/QtCore.framework/"
        for name, target in ((prefix + "Versions/Current", b"A"),
                             (prefix + "QtCore", b"Versions/Current/QtCore")):
            assert stat.S_ISLNK(entries[name].external_attr >> 16)
            assert zf.read(name) == target
        assert prefix + "Versions/Current/QtCore" not in entries     # not a copy


def test_linux_links_stay_links_and_unpack_as_links(tmp_path, monkeypatch):
    # Review of #42: following them doubled Qt in the zip (60 to 89 MB), and a
    # library replaced as NOTICE-Qt.txt says still loaded from its other copy
    monkeypatch.setattr(bundle, "tag", lambda: "linux-x86_64")
    monkeypatch.setattr(bundle.platform, "system", lambda: "Linux")
    folder = program(tmp_path)
    links(folder / "_internal")
    path = bundle.pack(str(folder), str(tmp_path / "dist"))
    with zipfile.ZipFile(path) as zf:
        prefix = f"{bundle.NAME}/_internal/QtCore.framework/"
        assert stat.S_ISLNK(zf.getinfo(prefix + "QtCore").external_attr >> 16)
    bundle.unpack(path, str(tmp_path / "unpacked"))
    unpacked = tmp_path / "unpacked" / bundle.NAME / "_internal" / "QtCore.framework"
    assert os.path.islink(unpacked / "QtCore")
    assert (unpacked / "QtCore").read_bytes() == b"qt"


@pytest.mark.skipif(os.name == "nt", reason="file modes are POSIX")
def test_the_unpacked_program_is_still_executable(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "tag", lambda: "linux-x86_64")
    monkeypatch.setattr(bundle.platform, "system", lambda: "Linux")
    folder = program(tmp_path)
    os.chmod(folder / bundle.NAME, 0o700)
    path = bundle.pack(str(folder), str(tmp_path / "dist"))
    bundle.unpack(path, str(tmp_path / "unpacked"))
    unpacked = tmp_path / "unpacked" / bundle.NAME / bundle.NAME
    assert unpacked.read_bytes() == b"\x7fELF program"
    assert os.stat(unpacked).st_mode & 0o100


def test_a_bundle_with_another_version_than_the_pin_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle.importlib.metadata, "version", lambda name: "0.0.1")
    with pytest.raises(SystemExit, match="pins"):
        bundle.build(str(tmp_path))


def test_mod_installer_goes_beside_the_program_with_its_licence(tmp_path):
    """ADR-0046: the program the wizard installs with, beside the wizard's
    own, its GPL-3.0 text and a notice of its source at the commit built."""
    folder = program(tmp_path)
    built = tmp_path / "built"
    built.mkdir()
    name = "mod_installer" + (".exe" if os.name == "nt" else "")
    (built / name).write_bytes(b"\x7fELF mod_installer")
    (built / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE\nVersion 3", encoding="utf-8")
    bundle.add_mod_installer(str(folder), str(built))
    assert (folder / name).read_bytes() == b"\x7fELF mod_installer"
    assert "GENERAL PUBLIC LICENSE" in (folder / "licenses" / "mod_installer-LICENSE").read_text(
        encoding="utf-8")
    notice = (folder / "NOTICE-mod_installer.txt").read_text(encoding="utf-8")
    assert "unmodified" in notice and "General Public License v3.0" in notice
    assert "https://github.com/dark0dave/mod_installer/tree/3b6827a" in notice
    assert "mod_installer-16.0.0-source.tar.gz" in notice


# --- the libraries a bundle takes from the build system (GUI-AUDIT item 61) --

def _with_libraries(tmp_path, names):
    folder = tmp_path / "b"
    for name in names:
        path = folder / "_internal" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x7fELF")
    return folder


def test_only_what_the_build_system_gave_is_counted(tmp_path):
    folder = _with_libraries(tmp_path, [
        "libssl.so.3", "libz.so.1", "libfoo.so",
        "libpython3.14.so.1.0",                                   # Python's (PSF)
        "python3.14/lib-dynload/_ssl.cpython-314-x86_64-linux-gnu.so",
        "libpyside6.abi3.so.6.12",                                # the wheel's
        "PySide6/Qt/lib/libQt6Core.so.6", "shiboken6/libshiboken6.abi3.so.6.12",
        "readme.txt"])
    assert bundle.system_libraries(str(folder)) == ["libfoo.so", "libssl.so.3", "libz.so.1"]


@pytest.mark.skipif(os.name == "nt", reason="symbolic links")
def test_a_link_into_a_wheels_folder_is_the_wheels(tmp_path):
    folder = _with_libraries(tmp_path, ["PySide6/Qt/lib/libicuuc.so.73", "libssl.so.3"])
    os.symlink("PySide6/Qt/lib/libicuuc.so.73", folder / "_internal" / "libicuuc.so.73")
    assert bundle.system_libraries(str(folder)) == ["libssl.so.3"]


@pytest.mark.skipif(not os.path.isfile("/usr/share/doc/zlib1g/copyright"),
                    reason="needs a Debian or Ubuntu system's zlib1g")
def test_each_library_ships_with_its_package_copyright_and_source(tmp_path):
    folder = _with_libraries(tmp_path, ["libz.so.1"])
    owners = {"libz.so.1": ("zlib1g", "1:1.3.dfsg-3.1ubuntu2.2", "zlib",
                            "1:1.3.dfsg-3.1ubuntu2.2")}
    got = bundle.add_system_licences(str(folder), str(folder), owners.get, distro="ubuntu")
    assert got == ["zlib1g"]
    assert (folder / "licenses" / "system" / "zlib1g.copyright").read_text(encoding="utf-8")
    notice = (folder / "NOTICE-system-libraries.txt").read_text(encoding="utf-8")
    assert "libz.so.1" in notice and "zlib1g 1:1.3.dfsg-3.1ubuntu2.2" in notice
    assert "https://launchpad.net/ubuntu/+source/zlib/1:1.3.dfsg-3.1ubuntu2.2" in notice


def test_a_library_no_package_owns_stops_the_build(tmp_path):
    folder = _with_libraries(tmp_path, ["libmystery.so.1"])
    with pytest.raises(SystemExit, match="libmystery.so.1"):
        bundle.add_system_licences(str(folder), str(folder), lambda name: None, distro="ubuntu")


def test_no_system_library_writes_no_notice(tmp_path):
    folder = _with_libraries(tmp_path, ["libpython3.14.so.1.0"])
    assert bundle.add_system_licences(str(folder), str(folder), lambda name: None) == []
    assert not (folder / "NOTICE-system-libraries.txt").exists()


@pytest.mark.parametrize("distro, expected", [
    ("ubuntu", "https://launchpad.net/ubuntu/+source/openssl/3.0.13-0ubuntu3.16"),
    ("debian", "https://sources.debian.org/src/openssl/3.0.13-0ubuntu3.16/"),
    ("fedora", "apt-get source openssl=3.0.13-0ubuntu3.16")])
def test_the_source_is_named_where_the_distribution_keeps_it(distro, expected):
    assert bundle.source_link(distro, "openssl", "3.0.13-0ubuntu3.16") == expected


@pytest.mark.skipif(not os.path.isfile("/var/lib/dpkg/status"), reason="needs dpkg")
def test_dpkg_names_the_package_of_a_real_library():
    found = bundle.debian_package("libz.so.1")
    assert found is not None and found[0].startswith("zlib1g") and found[2] == "zlib"
    assert bundle.debian_package("libno-such-library.so.9") is None


def _fake_system(tmp_path, copyright_text):
    docs = tmp_path / "doc" / "libfoo1"
    docs.mkdir(parents=True)
    (docs / "copyright").write_text(copyright_text, encoding="utf-8")
    common = tmp_path / "common"
    common.mkdir()
    (common / "LGPL-2.1").write_text("GNU LESSER GENERAL PUBLIC LICENSE 2.1", encoding="utf-8")
    (common / "Apache-2.0").write_text("Apache License 2.0", encoding="utf-8")
    owner = {"libfoo.so.1": ("libfoo1", "1.0-1", "foo", "1.0-1")}
    return str(tmp_path / "doc"), str(common), owner.get


def test_the_common_licences_a_copyright_file_names_ship_too(tmp_path):
    """Debian's copyright files point at /usr/share/common-licenses/<X>
    without its text (review of #121)."""
    docs, common, owner = _fake_system(tmp_path, (
        "License: LGPL-2.1+\n On Debian systems, see /usr/share/common-licenses/LGPL-2.1.\n"
        "License: Apache-2.0\n see /usr/share/common-licenses/Apache-2.0\n"))
    folder = _with_libraries(tmp_path, ["libfoo.so.1"])
    bundle.add_system_licences(str(folder), str(folder), owner, distro="debian",
                               common=common, docs=docs)
    texts = folder / "licenses" / "system" / "common-licenses"
    assert sorted(os.listdir(texts)) == ["Apache-2.0", "LGPL-2.1"]
    assert "LESSER" in (texts / "LGPL-2.1").read_text(encoding="utf-8")


def test_a_named_licence_with_no_text_stops_the_build(tmp_path):
    docs, common, owner = _fake_system(tmp_path, "see /usr/share/common-licenses/MPL-1.1\n")
    folder = _with_libraries(tmp_path, ["libfoo.so.1"])
    with pytest.raises(SystemExit, match="MPL-1.1"):
        bundle.add_system_licences(str(folder), str(folder), owner, distro="debian",
                                   common=common, docs=docs)


def test_linux_without_dpkg_stops_rather_than_ship_no_licence(tmp_path, monkeypatch):
    folder = _with_libraries(tmp_path, ["libssl.so.3"])
    monkeypatch.setattr(bundle.shutil, "which", lambda name: None)
    monkeypatch.setattr(bundle.platform, "system", lambda: "Linux")
    with pytest.raises(SystemExit, match="dpkg-query"):
        bundle.add_system_licences(str(folder), str(folder))
    monkeypatch.setattr(bundle.platform, "system", lambda: "Windows")
    assert bundle.add_system_licences(str(folder), str(folder)) == []


def test_a_build_that_carries_readline_stops(tmp_path):
    folder = _with_libraries(tmp_path, ["libreadline.so.8"])
    with pytest.raises(SystemExit, match="libreadline.so.8"):
        bundle.check_unwanted(str(folder))
    bundle.check_unwanted(str(_with_libraries(tmp_path / "ok", ["libssl.so.3"])))


# The names as they are in the 4.1.0 bundles, one layout per system
KEYBOARD = {
    "linux": (["_internal/PySide6/Qt/plugins/platforminputcontexts/libqtvirtualkeyboardplugin.so",
               "_internal/PySide6/Qt/lib/libQt6VirtualKeyboard.so.6",
               "_internal/PySide6/Qt/lib/libQt6VirtualKeyboardQml.so.6",
               "_internal/PySide6/Qt/lib/libQt6Qml.so.6",
               "_internal/PySide6/Qt/lib/libQt6QmlWorkerScript.so.6",
               "_internal/PySide6/Qt/lib/libQt6Quick.so.6"],
              ["_internal/PySide6/Qt/plugins/platforminputcontexts/libibusplatforminputcontextplugin.so",
               "_internal/PySide6/Qt/plugins/platforms/libqvnc.so",
               "_internal/PySide6/Qt/lib/libQt6WaylandClient.so.6",
               "_internal/PySide6/Qt/lib/libQt6Core.so.6", "_internal/PySide6/QtCore.abi3.so"]),
    "windows": (["_internal/PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
                 "_internal/PySide6/Qt6VirtualKeyboard.dll", "_internal/PySide6/Qt6Qml.dll",
                 "_internal/PySide6/Qt6QmlMeta.dll", "_internal/PySide6/Qt6Quick.dll"],
                ["_internal/PySide6/Qt6Core.dll", "_internal/PySide6/QtCore.pyd",
                 "_internal/PySide6/Qt6Network.dll"]),
    "macos": (["PySide6/Qt/plugins/platforminputcontexts/libqtvirtualkeyboardplugin.dylib",
               "PySide6/Qt/lib/QtVirtualKeyboard.framework/Versions/A/QtVirtualKeyboard",
               "PySide6/Qt/lib/QtQml.framework/Versions/A/QtQml"],
              ["PySide6/Qt/lib/QtCore.framework/Versions/A/QtCore"])}


def _files(folder, names):
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x")


@pytest.mark.parametrize("system", KEYBOARD)
def test_qts_virtual_keyboard_is_left_out(tmp_path, system):
    """GPL-3.0 only, never used by the wizard, and collected by PyInstaller
    with Qt's plugins: in every wizard bundle up to 4.1.0."""
    unwanted, wanted = KEYBOARD[system]
    _files(tmp_path, unwanted + wanted)
    with pytest.raises(SystemExit, match="not under the LGPL"):
        bundle.check_unwanted(str(tmp_path))
    assert bundle.drop_unused_qt(str(tmp_path))
    bundle.check_unwanted(str(tmp_path))
    left = sorted(path.relative_to(tmp_path).as_posix()
                  for path in tmp_path.rglob("*") if path.is_file())
    assert left == sorted(wanted)


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need a privilege on Windows")
def test_the_links_to_what_is_left_out_go_too(tmp_path):
    """A dangling link would break the macOS signature, and unzip as a dead file."""
    _files(tmp_path, ["lib/QtQml.framework/Versions/A/QtQml", "lib/libQt6Quick.so.6",
                      "lib/libQt6Core.so.6"])
    for name, to in (("QtQml", "lib/QtQml.framework/Versions/A/QtQml"),
                     ("libQt6Quick.so.6", "lib/libQt6Quick.so.6"),
                     ("libQt6Core.so.6", "lib/libQt6Core.so.6")):
        (tmp_path / name).symlink_to(to)
    bundle.drop_unused_qt(str(tmp_path))
    assert sorted(os.listdir(tmp_path)) == ["lib", "libQt6Core.so.6"]
    assert os.listdir(tmp_path / "lib") == ["libQt6Core.so.6"]


@pytest.mark.parametrize("name", [
    "libQt6Charts.so.6", "Qt6DataVisualizationQml.dll", "QtGraphs.framework", "QtGraphs.abi3.so",
    "Qt6Quick3DRuntimeRender.dll", "libQt6WaylandCompositor.so.6", "QtNetworkAuth.pyd",
    "libQt6WaylandEglCompositorHwIntegration.so.6", "Qt6VncServer.dll", "QtHttpServer.pyd"])
def test_a_build_with_a_qt_module_that_is_not_lgpl_stops(tmp_path, name):
    _files(tmp_path, ["PySide6/" + name])
    with pytest.raises(SystemExit, match=name):
        bundle.check_unwanted(str(tmp_path))


# Files of the two modules whose own names do not start with Qt's
OTHER_NAMES = [
    "PySide6/Qt/qml/QtQuick/VirtualKeyboard/Styles/libqtvkbstylesplugin.so",
    "PySide6/Qt/plugins/virtualkeyboard/libqtvkbhunspellplugin.so",
    "PySide6/plugins/virtualkeyboard/qtvkbhunspellplugin.dll",
    "PySide6/Qt/lib/libQt6VirtualKeyboardSettings.so.6",
    "PySide6/Qt/qml/QtWayland/Compositor/libqwaylandcompositorplugin.so",
    "PySide6/Qt/plugins/wayland-graphics-integration-server/libqt-wayland-compositor-shm.so"]


@pytest.mark.parametrize("name", OTHER_NAMES)
def test_the_keyboards_and_the_compositors_other_files_stop_a_build(tmp_path, name):
    """Review of #147: these passed the check, having no Qt prefix."""
    _files(tmp_path, [name])
    with pytest.raises(SystemExit, match="not under the LGPL"):
        bundle.check_unwanted(str(tmp_path))


def test_the_keyboards_other_files_are_left_out_and_the_wayland_client_stays(tmp_path):
    client = ["PySide6/Qt/lib/libQt6WaylandClient.so.6",
              "PySide6/Qt/plugins/wayland-graphics-integration-client/libdmabuf-server.so"]
    _files(tmp_path, OTHER_NAMES[:4] + client)
    bundle.drop_unused_qt(str(tmp_path))
    bundle.check_unwanted(str(tmp_path))
    assert sorted(path.relative_to(tmp_path).as_posix()
                  for path in tmp_path.rglob("*") if path.is_file()) == sorted(client)


# ------------------------------------------ the Windows version resource
def test_the_version_resource_says_the_product_and_the_package_version():
    from iemod_fetch import __version__
    assert bundle.package_version() == __version__
    text = bundle.version_resource("4.2.1rc1", "iemod-fetch-gui", "the wizard")
    assert "StringStruct('ProductName', 'iemod-fetch')" in text
    assert "StringStruct('ProductVersion', '4.2.1rc1')" in text
    assert "StringStruct('FileVersion', '4.2.1rc1')" in text
    assert "StringStruct('OriginalFilename', 'iemod-fetch-gui.exe')" in text
    assert "filevers=(4, 2, 1, 0), prodvers=(4, 2, 1, 0)" in text


def test_only_a_windows_build_is_given_the_resource(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle.sys, "platform", "linux")
    assert bundle.version_args(str(tmp_path), "iemod-fetch", "x") == []
    monkeypatch.setattr(bundle.sys, "platform", "win32")
    flag, path = bundle.version_args(str(tmp_path), "iemod-fetch", "x")
    assert flag == "--version-file"
    with open(path, encoding="utf-8") as fh:
        assert "iemod-fetch.exe" in fh.read()


@pytest.mark.parametrize("found", [
    {}, {"ProductName": "iemod-fetch", "ProductVersion": "0.0.1"},
    {"ProductName": "other", "ProductVersion": "9.9.9"}])
def test_a_program_without_the_right_resource_stops_the_build(monkeypatch, found):
    monkeypatch.setattr(bundle, "package_version", lambda: "9.9.9")
    monkeypatch.setattr(bundle, "read_version_resource", lambda _path: found)
    with pytest.raises(SystemExit, match="version resource"):
        bundle.check_version_resource("program.exe")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' version resources")
def test_a_real_version_resource_is_read():
    assert bundle.read_version_resource(sys.executable)["ProductName"] == "Python"


def test_a_wrong_file_version_or_name_stops_the_build(monkeypatch):
    monkeypatch.setattr(bundle, "package_version", lambda: "9.9.9")
    good = {"ProductName": "iemod-fetch", "ProductVersion": "9.9.9",
            "FileVersion": "9.9.9", "OriginalFilename": "program.exe"}
    monkeypatch.setattr(bundle, "read_version_resource", lambda _path: good)
    bundle.check_version_resource("program.exe")
    for key, wrong in ("FileVersion", "0.0.1"), ("OriginalFilename", "other.exe"):
        monkeypatch.setattr(bundle, "read_version_resource",
                            lambda _path, k=key, w=wrong: {**good, k: w})
        with pytest.raises(SystemExit, match="version resource"):
            bundle.check_version_resource("program.exe")


@pytest.mark.parametrize("module", ["gui", "cli"])
def test_the_build_check_asks_for_the_resource_on_windows(tmp_path, monkeypatch, module):
    """Taken out of `check()`, the resource would be verified by nobody."""
    spec = importlib.util.spec_from_file_location(
        "cli_bundle_for_the_resource", os.path.join(ROOT, "packaging", "cli_bundle.py"))
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    target, shared = (bundle, bundle) if module == "gui" else (cli, cli.shared)
    asked = []

    class Asked(Exception):
        pass

    def stop(path):
        asked.append(path)
        raise Asked
    monkeypatch.setattr(shared, "check_version_resource", stop)
    monkeypatch.setattr(shared, "check_unwanted", lambda _folder: None)
    monkeypatch.setattr(shared, "check_ready", lambda _folder: None)
    monkeypatch.setattr(target.os, "name", "nt")
    folder = str(tmp_path / "program")
    expected = target.executable(folder)
    with pytest.raises(Asked):
        target.check(folder, str(tmp_path))
    assert asked == [expected]


def test_the_ready_presets_go_into_the_bundle():
    """Data files: PyInstaller takes them only when told (ADR-0095)."""
    flag, what = bundle.ready_args()
    source, target = what.split(os.pathsep) if os.name != "nt" else what.rsplit(";", 1)
    assert flag == "--add-data" and target == os.path.join("iemod_fetch", "ready")
    assert any(name.endswith(".notes.json") for name in os.listdir(source))


def test_the_build_is_told_of_them_and_a_bundle_without_them_is_refused(tmp_path, monkeypatch):
    asked = []

    def built(args, **_kwargs):
        asked.extend(args)
        raise SystemExit("far enough")
    monkeypatch.setattr(bundle.subprocess, "run", built)
    for name in ("runtime_args", "wayland_args"):
        monkeypatch.setattr(bundle, name, list)
    monkeypatch.setattr(bundle, "version_args", lambda *_a: [])
    with pytest.raises(SystemExit, match="far enough"):
        bundle.build(str(tmp_path))
    assert bundle.ready_args()[1] in asked
    into = tmp_path / "out" / "_internal" / "iemod_fetch" / "ready"
    into.mkdir(parents=True)
    with pytest.raises(SystemExit, match="ready presets"):
        bundle.check(str(tmp_path / "out"), str(tmp_path))
    source = os.path.join(ROOT, "iemod_fetch", "ready")
    for name in os.listdir(source):
        (into / name).write_bytes(b"")
    bundle.check_ready(str(tmp_path / "out"))
