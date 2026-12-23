#!/usr/bin/env python3
"""
The Windows installer as a player and winget use it (ADR-0066), on Windows:

    python tests/packages/windows.py installed SETUP.exe ZIP OUT  # install, look, use, uninstall
    python tests/packages/windows.py standard SETUP.exe OUT       # by a user who is no administrator
    python tests/packages/windows.py winget SETUP.exe OUT         # by winget, from local manifests

`installed` drives the installed program through a mock EET install with the
real WeiDU (drive.py). packaging/windows_installer.py's own check, which the
release runs, covers the upgrade and that the player's files stay; this one
looks at what the installer puts on the system and what is left after it.
Nothing is sent to winget's repository: `winget` reads manifests written here,
pointing at 127.0.0.1.
"""
import contextlib
import functools
import hashlib
import http.server
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import winreg
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "packaging"))
import windows_installer as installer  # noqa: E402
import winget as manifests  # noqa: E402

LOCAL = os.environ["LOCALAPPDATA"]
WINGET_SETTINGS = os.path.join(LOCAL, "Packages", "Microsoft.DesktopAppInstaller_8wekyb3d8bbwe",
                               "LocalState", "settings.json")
ZONES = [r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings\ZoneMap"
         rf"\{zones}\iemodtest" for zones in ("Ranges", "EscRanges")]
APP = os.path.join(LOCAL, installer.INSTALL_DIR)
MENU = os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs")
MENU_ALL = os.path.join(os.environ["PROGRAMDATA"], "Microsoft", "Windows", "Start Menu",
                        "Programs")
SETUP_ID = "iemod-fetch"


class Wrong(Exception):
    pass


def say(text):
    print(f"windows: {text}", flush=True)


def expect(true, text):
    if not true:
        raise Wrong(text)
    say(f"ok - {text}")


def version():
    """The version the files must say: the release's tag, or this checkout's."""
    tag = os.environ.get("IEMOD_RELEASE_TAG")
    return tag.removeprefix("v") if tag else installer.version()


def powershell(script, **kwargs):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=300, check=False, **kwargs)


def desktop():
    return powershell("[Environment]::GetFolderPath('Desktop')").stdout.strip()


def registered(hive=winreg.HKEY_CURRENT_USER):
    """The values of the "Installed apps" entry, {} when there is none."""
    values = {}
    try:
        with winreg.OpenKey(hive, installer.UNINSTALL_KEY) as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, value, _kind = winreg.EnumValue(key, i)
                values[name] = value
    except FileNotFoundError:
        pass
    return values


def shortcut(path):
    return powershell(f"(New-Object -ComObject WScript.Shell).CreateShortcut('{path}')"
                      ".TargetPath").stdout.strip()


def links():
    """Every shortcut of ours, wherever an installer may put one."""
    found = []
    for folder in (MENU, MENU_ALL, desktop(), os.path.join(os.environ["PUBLIC"], "Desktop")):
        for where, _folders, files in os.walk(folder):
            found += [os.path.join(where, n) for n in files if n.lower().startswith(SETUP_ID)]
    return sorted(found)


def files_of(folder):
    return {os.path.relpath(os.path.join(where, name), folder).replace("\\", "/")
            for where, _folders, files in os.walk(folder) for name in files}


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def install(setup, out, name, *more):
    subprocess.run([setup, *installer.QUIET, f"/LOG={os.path.join(out, name)}", *more],
                   check=True, timeout=600)


def uninstall():
    subprocess.run([os.path.join(APP, "unins000.exe"), *installer.QUIET], check=True,
                   timeout=600)
    end = time.monotonic() + 120
    # it goes on from a copy in %TEMP%: wait for what it removes last
    while (os.path.exists(APP) or registered()) and time.monotonic() < end:
        time.sleep(1)


def gone():
    left = [APP] if os.path.exists(APP) else []
    left += links()
    left += ["the Installed apps entry"] if registered() else []
    if os.path.exists(APP):
        left += sorted(files_of(APP))[:20]
    expect(not left, "uninstalled: no folder, no shortcut, no Installed apps entry"
           + (f" (left: {left})" if left else ""))


def installed(setup, zip_path, out):
    ver = version()
    expect(not os.path.exists(APP) and not registered() and not links(), "a clean system")
    with open(setup, "rb") as fh:
        asks = re.findall(rb'requestedExecutionLevel\s+level="(\w+)"', fh.read())
    expect(asks == [b"asInvoker"], f"the setup's manifest asks for no administrator: {asks}")

    install(setup, out, "install.log")
    with zipfile.ZipFile(zip_path) as zf:
        packed = {n.split("/", 1)[1]: n for n in zf.namelist() if not n.endswith("/")}
        put = files_of(APP)
        added = {"NOTICE-installer.txt", "licenses/inno-setup/license.txt", "unins000.exe",
                 "unins000.dat"}
        expect(put == set(packed) | added,
               f"{len(put)} files: the zip's {len(packed)} and the installer's {len(added)}"
               f" (differ: {sorted(put ^ (set(packed) | added))[:8]})")
        differ = [n for n, whole in packed.items()
                  if hashlib.sha256(zf.read(whole)).hexdigest() != sha256(os.path.join(APP, n))]
    expect(not differ, f"every file has the zip's bytes {differ[:5]}")
    entry = registered()
    say(f"Installed apps: {json.dumps(entry, ensure_ascii=False)}")
    wanted = {"DisplayName": manifests.DISPLAY_NAME, "Publisher": manifests.PUBLISHER,
              "DisplayVersion": ver, "InstallLocation": APP + "\\"}
    expect({k: entry.get(k) for k in wanted} == wanted, "registered as winget's manifest says")
    expect(not registered(winreg.HKEY_LOCAL_MACHINE), "nothing registered for the machine")
    program = os.path.join(APP, f"{installer.NAME}.exe")
    menu = os.path.join(MENU, "iemod-fetch.lnk")
    expect(links() == [menu] and shortcut(menu).lower() == program.lower(),
           "one Start menu shortcut, to the program; none on the desktop by default")

    # on this session's own desktop: Qt's "windows" platform, not offscreen
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    done = subprocess.run([program, "--check", "--project", out], env=env, timeout=180,
                          capture_output=True, text=True, check=False)
    expect(done.returncode == 0 and done.stdout.split() == ["ok"], "it opens its window: --check")

    world = os.path.join(out, "world")
    subprocess.run([sys.executable, os.path.join(HERE, "world.py"), "make", world], check=True)
    mirror = subprocess.Popen([sys.executable, os.path.join(HERE, "world.py"), "serve", world],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env["IEMOD_DATA_DIR"] = os.path.join(world, "cache", "iemod-fetch", "data")
    try:
        driven = subprocess.run([sys.executable, os.path.join(HERE, "drive.py"), world,
                                 "--shots", os.path.join(out, "shots"), "--", program,
                                 "--project", os.path.join(world, "project")],
                                env=env, timeout=900, check=False)
    finally:
        mirror.kill()
    expect(driven.returncode == 0, "driven from its first page to the end of an install")
    done = subprocess.run([sys.executable, os.path.join(HERE, "world.py"), "verify", world],
                          check=False)
    expect(done.returncode == 0, "the mock EET is installed by WeiDU for Windows")
    uninstall()
    gone()

    install(setup, out, "install-desktop.log", "/MERGETASKS=desktopicon")
    expect(os.path.join(desktop(), "iemod-fetch.lnk") in links(), "asked for, a desktop icon")
    uninstall()
    gone()

    # per machine: the installer does not offer it (PrivilegesRequired=lowest, no
    # override); what /ALLUSERS does then is measured, not assumed
    install(setup, out, "install-allusers.log", "/ALLUSERS")
    expect(bool(registered()) and not registered(winreg.HKEY_LOCAL_MACHINE)
           and os.path.isfile(program), "/ALLUSERS still installs for this user only")
    uninstall()
    gone()


def standard(setup, out):
    """The same install by a user in no administrators' group."""
    name, password = "iemodplayer", secrets.token_urlsafe(18) + "aA1!"
    public = os.path.join(os.environ["PUBLIC"], "iemod-test")
    os.makedirs(public, exist_ok=True)
    copy = os.path.join(public, "setup.exe")
    with open(setup, "rb") as src, open(copy, "wb") as dst:
        dst.write(src.read())
    script = os.path.join(public, "player.ps1")
    result = os.path.join(public, "result.txt")
    quiet = " ".join(installer.QUIET)
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(f"""$r = '{result}'
$p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
"admin=" + $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) | Out-File $r
$s = Start-Process '{copy}' '{quiet}' -Wait -PassThru
"setup=$($s.ExitCode)" | Out-File $r -Append
$app = "$env:LOCALAPPDATA\\Programs\\{installer.NAME}"
$env:QT_QPA_PLATFORM = 'offscreen'
$said = & "$app\\{installer.NAME}.exe" --check --project "$env:TEMP" | Out-String
"check=" + $said.Trim() | Out-File $r -Append
$u = Start-Process "$app\\unins000.exe" '{quiet}' -Wait -PassThru
for ($i = 0; $i -lt 60 -and (Test-Path $app); $i++) {{ Start-Sleep 1 }}
"left=" + (Test-Path $app) | Out-File $r -Append
"done" | Out-File $r -Append
""")
    env = dict(os.environ, IEMOD_PLAYER_PASSWORD=password)
    made = powershell(
        "$ErrorActionPreference='Stop';"
        "$s = ConvertTo-SecureString $env:IEMOD_PLAYER_PASSWORD -AsPlainText -Force;"
        f"New-LocalUser {name} -Password $s | Out-Null;"
        f"Add-LocalGroupMember -SID S-1-5-32-545 -Member {name} -ErrorAction SilentlyContinue;"
        f"icacls '{public}' /grant '{name}:(OI)(CI)M' | Out-Null;"
        f"$c = New-Object Management.Automation.PSCredential('{name}', $s);"
        "Start-Process powershell -Credential $c -LoadUserProfile -WorkingDirectory "
        f"'{public}' -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',"
        f"'{script}'", env=env)
    try:
        said = ""
        end = time.monotonic() + 240
        while "done" not in said and time.monotonic() < end:
            time.sleep(2)
            if os.path.isfile(result):
                with open(result, encoding="utf-16", errors="replace") as fh:
                    said = fh.read()
        say("the standard user: " + " | ".join(said.split("\n")) + made.stderr[-600:])
        with open(os.path.join(out, "standard-user.txt"), "w", encoding="utf-8") as fh:
            fh.write(said)
        expect(all(line in said for line in ("admin=False", "setup=0", "check=ok",
                                             "left=False")),
               "a user who is no administrator installs, starts and uninstalls it")
    finally:
        powershell(f"Remove-LocalUser {name}")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def copyfile(self, source, outputfile):
        with contextlib.suppress(ConnectionError):    # winget tries, hangs up, asks again
            super().copyfile(source, outputfile)


def by_winget(setup, out):
    """winget's own validator and an install from manifests on this disk."""
    if registered():                                  # a failed step before this one
        uninstall()
    folder = manifests.write(f"v{version()}", sha256(setup).upper(), out)
    # the release's manifests as written, first: what winget-pkgs would check
    winget("validate", "--manifest", folder)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(
        Quiet, directory=os.path.dirname(setup)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    path = os.path.join(folder, f"{manifests.IDENTIFIER}.installer.yaml")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    here = f"http://127.0.0.1:{server.server_address[1]}/{os.path.basename(setup)}"
    text, count = re.subn(r'InstallerUrl: "[^"]+"', f'InstallerUrl: "{here}"', text)
    expect(count == 1, "the manifest's one URL points at this machine for the test")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    winget("settings", "--enable", "LocalManifestFiles")
    with this_machine_trusted():
        install_and_remove(folder, out)
    say("left on: winget's LocalManifestFiles; `winget settings --disable LocalManifestFiles`")


@contextlib.contextmanager
def this_machine_trusted():
    """winget's settings and this user's trusted sites as the test needs them,
    then as they were: it may be somebody's own computer."""
    before = None
    if os.path.isfile(WINGET_SETTINGS):
        with open(WINGET_SETTINGS, "rb") as fh:
            before = fh.read()
    os.makedirs(os.path.dirname(WINGET_SETTINGS), exist_ok=True)
    try:
        # its default downloader (Delivery Optimization) asks for byte ranges, which
        # this server does not give: it would wait for ever
        with open(WINGET_SETTINGS, "w", encoding="utf-8") as fh:
            json.dump({"network": {"downloader": "wininet"}}, fh)
        # From an address of the Internet SmartScreen stops the unsigned installer
        # and waits for a click, before it starts (measured: ZoneId 3 on the file,
        # CHXSmartScreen.exe running). It stays on: this machine's own address is
        # made a trusted site, as a player's "Run anyway" would let it through
        for key in ZONES:
            powershell(f"New-Item -Force '{key}' | Out-Null; "
                       f"New-ItemProperty -Force '{key}' ':Range' -Value '127.0.0.1' | Out-Null; "
                       f"New-ItemProperty -Force '{key}' 'http' -Value 2 -PropertyType DWord "
                       "| Out-Null").check_returncode()
        yield
    finally:
        for key in ZONES:
            powershell(f"Remove-Item -Force -ErrorAction SilentlyContinue '{key}'")
        if before is None:
            os.remove(WINGET_SETTINGS)
        else:
            with open(WINGET_SETTINGS, "wb") as fh:
                fh.write(before)


def install_and_remove(folder, out):
    agree = ("--accept-source-agreements", "--disable-interactivity")
    winget("install", "--manifest", folder, "--silent", "--accept-package-agreements",
           "--log", os.path.join(out, "winget-install.log"), *agree)
    expect(registered().get("DisplayVersion") == version()
           and os.path.isfile(os.path.join(APP, f"{installer.NAME}.exe")),
           "winget installed it for this user")
    listed = winget("list", "--name", manifests.DISPLAY_NAME, "--exact", *agree)
    expect(version() in listed, "winget lists it with its version")
    winget("uninstall", "--manifest", folder, "--silent", *agree)
    end = time.monotonic() + 120
    while (os.path.exists(APP) or registered()) and time.monotonic() < end:
        time.sleep(1)
    gone()


def waiting_for():
    """What a winget that does not end is at, for the job's log."""
    return powershell(r"""
$ErrorActionPreference = 'SilentlyContinue'
'--- the installer, and what may stand before it'
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match
  'setup|winget|smartscreen|consent|OpenWith|PickerHost' } |
  ForEach-Object { "$($_.ProcessId) < $($_.ParentProcessId) $($_.Name): $($_.CommandLine)" }
'--- windows on the desktop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
[Windows.Automation.AutomationElement]::RootElement.FindAll('Children',
  [Windows.Automation.Condition]::TrueCondition) | ForEach-Object {
  "$($_.Current.ProcessId) [$($_.Current.ClassName)] $($_.Current.Name)" }
'--- where the installer is said to come from (Zone.Identifier)'
Get-ChildItem "$env:TEMP\WinGet" -Recurse -File | ForEach-Object { $_.FullName
  Get-Content $_.FullName -Stream Zone.Identifier }
"--- winget's log"
Get-ChildItem "$env:LOCALAPPDATA\Packages\Microsoft.DesktopAppInstaller_*\LocalState\DiagOutputDir\*.log" |
  Sort-Object LastWriteTime | Select-Object -Last 1 | Get-Content -Tail 40
""").stdout


def winget(*args):
    try:
        done = subprocess.run(["winget", *args], capture_output=True, text=True, timeout=240,
                              encoding="utf-8", errors="replace", check=False)
    except subprocess.TimeoutExpired as late:
        with contextlib.suppress(Exception):          # what it waits for
            from PIL import ImageGrab
            ImageGrab.grab().save(os.path.join(os.environ["RUNNER_TEMP"], "winget.png"))
        print(waiting_for(), flush=True)
        said = late.stdout or ""                      # text or bytes, by Python's version
        said = (said if isinstance(said, str) else said.decode("utf-8", "replace")).splitlines()
        said = [line.strip() for line in said if len(line.strip()) > 3 and " MB / " not in line]
        raise Wrong(f"winget {args[0]} did not end in 240 s; it said: {' / '.join(said)}"
                    ) from late
    lines = [line.strip() for line in done.stdout.splitlines() if len(line.strip()) > 3]
    print(f"+ winget {' '.join(args)}\n  " + "\n  ".join(lines[-12:]), flush=True)
    if done.returncode != 0:
        raise Wrong(f"winget {args[0]} exit {done.returncode & 0xFFFFFFFF:#x} {done.stderr}")
    return done.stdout


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")     # winget draws its bar
    what, setup, *rest = argv
    setup, out = os.path.abspath(setup), os.path.abspath(rest[-1])
    os.makedirs(out, exist_ok=True)
    try:
        if what == "installed":
            installed(setup, rest[0], out)
        else:
            {"standard": standard, "winget": by_winget}[what](setup, out)
    except Wrong as problem:
        print(f"::error::{what}: {problem}")
        return 1
    print(f"VERIFIED: {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
