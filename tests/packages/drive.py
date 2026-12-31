#!/usr/bin/env python3
"""
The packaged wizard driven from outside, as a player drives it (ADR-0066):
the question on the choices it finds, its five pages, WeiDU downloaded, both games backed up, a mod's question
answered, the plan installed, the window closed.

    python3 tests/packages/drive.py WORLD [--shots DIR] -- PROGRAM ARGS...

The program is whatever starts the package: the AppImage, `docker run ...`,
`flatpak run ...`, the installed .exe. Nothing of iemod-fetch is imported and
nothing is injected into it: the controls are found by the names a screen
reader is given - AT-SPI on Linux (python3-gi and gir1.2-atspi-2.0, so the
system's Python), UI Automation on Windows (pywinauto). A button that cannot be
found that way fails here, and would for a blind player.

What was installed is judged by `world.py verify`, from the games.
"""
import argparse
import contextlib
import os
import subprocess
import sys
import threading
import time

TITLE = "iemod-fetch"
ANSWER = "42"                     # world.py's


class Failed(Exception):
    pass


class AtSpi:
    """The Linux desktop's accessibility tree."""

    def __init__(self):
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
        self.api = Atspi
        # pressing a button that opens a modal dialog answers once it closes
        Atspi.set_timeout(3000, 15000)
        self.roles = {"button": Atspi.Role.PUSH_BUTTON, "text": Atspi.Role.TEXT,
                      "label": Atspi.Role.LABEL}

    def _walk(self, node, depth=0):
        if node is None or depth > 25:
            return
        yield node
        with contextlib.suppress(Exception):       # a control gone meanwhile
            for i in range(node.get_child_count()):
                yield from self._walk(node.get_child_at_index(i), depth + 1)

    def windows(self):
        found = []
        with contextlib.suppress(Exception):
            desktop = self.api.get_desktop(0)
            for i in range(desktop.get_child_count()):
                with contextlib.suppress(Exception):
                    app = desktop.get_child_at_index(i)
                    if "iemod-fetch" in (app.get_name() or ""):
                        found += [app.get_child_at_index(n)
                                  for n in range(app.get_child_count())]
        return [w for w in found if w is not None]

    def programs(self):
        """{program: its windows' titles}, of every accessible program."""
        found = {}
        desktop = self.api.get_desktop(0)
        for i in range(desktop.get_child_count()):
            with contextlib.suppress(Exception):
                app = desktop.get_child_at_index(i)
                found[app.get_name()] = [app.get_child_at_index(n).get_name()
                                         for n in range(app.get_child_count())]
        return found

    def controls(self, kind):
        """Every shown control of this kind: (control, its name)."""
        role, out = self.roles[kind], []
        for window in self.windows():
            for node in self._walk(window):
                with contextlib.suppress(Exception):
                    if (node.get_role() == role and node.get_state_set().contains(
                            self.api.StateType.SHOWING)):
                        out.append((node, node.get_name() or ""))
        return out

    def enabled(self, node):
        return node.get_state_set().contains(self.api.StateType.ENABLED)

    def press(self, node):
        with contextlib.suppress(Exception):       # the answer waits on a dialog
            node.get_action_iface().do_action(0)

    def read(self, node):
        return self.api.Text.get_text(node, 0, -1)

    def write(self, node, text):
        node.get_editable_text_iface().set_text_contents(text)

    def close(self):
        """The window's close button, on X11: WM_DELETE_WINDOW, as a window
        manager sends it. Wayland gives another program no way to."""
        if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            return False
        from Xlib import X, display, protocol
        screen = display.Display()
        wanted = [screen.intern_atom(n) for n in ("WM_PROTOCOLS", "WM_DELETE_WINDOW")]
        sent = False
        for window in screen.screen().root.query_tree().children:
            if (window.get_wm_name() or "").startswith(TITLE + " "):
                window.send_event(protocol.event.ClientMessage(
                    window=window, client_type=wanted[0],
                    data=(32, [wanted[1], X.CurrentTime, 0, 0, 0])))
                sent = True
        screen.sync()
        return sent


class Uia:
    """Windows' UI Automation."""

    def __init__(self):
        from pywinauto import Desktop
        self.desktop = Desktop(backend="uia")
        self.roles = {"button": "Button", "text": "Edit", "label": "Text"}

    def windows(self):
        return [w for w in self.desktop.windows() if _ours(w)]

    def controls(self, kind):
        out = []
        for window in self.windows():
            with contextlib.suppress(Exception):
                for node in window.descendants(control_type=self.roles[kind]):
                    with contextlib.suppress(Exception):
                        if node.is_visible():
                            out.append((node, node.element_info.name or ""))
        return out

    def enabled(self, node):
        return node.is_enabled()

    def press(self, node):
        # invoking a button that opens a modal dialog may answer once it closes
        thread = threading.Thread(target=self._invoke, args=(node,), daemon=True)
        thread.start()
        thread.join(5)

    @staticmethod
    def _invoke(node):
        with contextlib.suppress(Exception):
            node.iface_invoke.Invoke()

    def read(self, node):
        return node.iface_text.DocumentRange.GetText(-1)

    def write(self, node, text):
        node.iface_value.SetValue(text)

    def close(self):
        for window in self.windows():
            if window.window_text().startswith(TITLE):
                window.close()
                return True
        return False


def _ours(window):
    with contextlib.suppress(Exception):
        import psutil
        return "iemod-fetch-gui" in psutil.Process(window.process_id()).name()
    return False


class Player:
    def __init__(self, ui, process, world, shots, install_within=300, browse=False):
        self.browse = browse
        self.world = world
        self.install_within = install_within
        self.ui, self.process, self.shots = ui, process, shots
        self.start, self.count = time.monotonic(), 0

    def say(self, text):
        print(f"[{time.monotonic() - self.start:6.1f}s] {text}", flush=True)

    def shoot(self, name):
        if not self.shots:
            return
        self.count += 1
        path = os.path.join(self.shots, f"{self.count:02d}-{name}.png")
        command = os.environ.get("SHOOT", "")
        with contextlib.suppress(Exception):        # a picture is a help, not a check
            if sys.platform == "win32":
                from PIL import ImageGrab
                ImageGrab.grab().save(path)
            elif command:
                subprocess.run([*command.split(), path], timeout=20, check=False,
                               capture_output=True)

    def until(self, what, seconds, check):
        end = time.monotonic() + seconds
        while True:
            found = check()
            if found:
                return found
            code = self.process.poll()
            if code is not None:
                raise Failed(f"the program ended (exit {code}) while waiting for {what}")
            if time.monotonic() > end:
                self.shoot("stuck")
                raise Failed(f"not seen in {seconds} s: {what}\n" + self.screen())
            time.sleep(0.3)

    def screen(self):
        lines = [f"  button {name!r}{'' if self.ui.enabled(n) else ' (disabled)'}"
                 for n, name in self.ui.controls("button")]
        return "\n".join(lines + [f"  text   {name[:300]!r}"
                                  for _n, name in self.ui.controls("label") if name])

    def button(self, *names):
        """The enabled button with one of these names (a mnemonic's & aside)."""
        for node, name in self.ui.controls("button"):
            if name.replace("&", "") in names:
                with contextlib.suppress(Exception):
                    if self.ui.enabled(node):
                        return node
        return None

    def press(self, *names, within=60):
        node = self.until(f"the button {names[0]!r}, enabled", within,
                          lambda: self.button(*names))
        self.say(f"press {names[0]}")
        self.ui.press(node)

    def label(self, part, within):
        def seen():
            return next((t for _n, t in self.ui.controls("label") if part in t), None)
        text = self.until(f"the text {part!r}", within, seen)
        self.say(f"read: {text[:200]}")
        return text

    def read_page(self, part=""):
        """What the window says, into the log: a package's own notes are there."""
        for _node, text in self.ui.controls("label"):
            if len(text) > 40 and part in text:
                self.say(f"it says: {text}")

    def look_at_browse(self):
        """ "Browse..." must open the desktop's own dialog, through the portal: Qt's
        would show the sandbox's folders, not the player's."""
        def portals():
            return {(name, window) for name, windows in self.ui.programs().items()
                    if name.startswith("xdg-desktop-portal") for window in windows}
        before = portals()
        self.press("Browse...")
        opened = self.until("the desktop's own dialog, by its portal", 30,
                            lambda: portals() - before)
        self.shoot("browse")
        self.say(f"BROWSE opened {sorted(opened)}")

    def go_on(self):
        """The world's project has choices no version used yet: the question at
        the start, answered (ADR-0098). It is modal: a screen reader's names reach
        the pages behind it, but the window would not close."""
        if os.path.exists(os.path.join(self.world, "project", "wizard-state.json")):
            return
        self.label("What do you want to do?", 45)
        self.shoot("go-on")
        self.press("Continue")
        self.until("the question closed", 30, lambda: not self.button("Continue"))

    def no_question(self):
        """A button behind an open message can be pressed by its name, and no
        player's mouse could: a message nobody awaits is a failure here, where it
        is, not a wrong "OK" four steps later. It opens as Next is enabled."""
        end = time.monotonic() + 2
        while time.monotonic() < end:
            if self.button("OK", "Yes"):
                self.shoot("message")
                raise Failed("a message nobody awaits:\n" + self.screen())
            time.sleep(0.3)

    def play(self):
        self.go_on()
        self.label("1. Game and folders", 45)
        self.until("the folders accepted", 30, lambda: self.button("Next >"))
        self.read_page()
        self.shoot("game")
        if self.browse:
            self.look_at_browse()
            return
        self.press("Next >")
        self.label("2. Mod selection", 30)
        self.press("Next >", within=120)                    # the mods, loaded
        self.label("3. Install order", 30)
        self.press("Next >", within=120)                    # the order, planned
        self.label("4. Download and extraction", 30)
        self.press("Download")
        self.until("every mod there", 180, lambda: self.button("Next >"))
        self.no_question()
        self.press("Next >")
        self.label("5. Installation", 30)
        self.press("Download WeiDU...")
        self.press("Yes")
        self.label("WeiDU downloaded", 180)
        for game in ("BGEE", "EET"):
            self.press(f"Back up {game}", within=60)
            self.label(f"Backed up {self.folder(game)}", 25)
        self.shoot("ready")
        self.press("Install", within=60)
        if sys.platform != "win32":
            # EET's own folders are EET and EET_end; mod_installer wants them
            # lower-case, and the wizard does it on the player's word (ADR-0022)
            self.label("Lower-case every name", 30)
            self.press("Yes")
        field = self.until("the field of the mod's question", 60, lambda: next(
            (n for n, t in self.ui.controls("text") if "inn's rooms" in t), None))
        self.ui.write(field, ANSWER)
        self.shoot("question")
        self.press("OK")
        self.until("the confirmation", 60, lambda: self.button("Yes"))
        self.read_page("Go on?")
        self.shoot("confirm")
        self.press("Yes")
        said = self.until("the end of the install", self.install_within, lambda: next(
            (t for _n, t in self.ui.controls("label")
             if t.startswith(("Installed.", "Not installed", "mod_installer stopped",
                              "Cancelled", "mods must"))), None))
        self.shoot("installed")
        self.say(f"read: {said}")
        if not said.startswith("Installed."):
            raise Failed(f"the install did not end well: {said}\n" + self.output())

    def folder(self, game):
        """The game's folder, as the project names it."""
        path = os.path.join(self.world, "project", "iemod-fetch.ini")
        key = {"BGEE": "bgee_dir", "EET": "bg2ee_dir"}[game]
        with open(path, encoding="utf-8") as fh:
            return next(line.split("=", 1)[1].strip() for line in fh if line.startswith(key))

    def output(self):
        """What mod_installer and WeiDU said, from the page's own text."""
        for node, name in self.ui.controls("text"):
            if name == "mod_installer's output":
                with contextlib.suppress(Exception):
                    return "its output:\n" + self.ui.read(node)
        return "its output could not be read"


def stop(ui, process):
    """The window closed as a player closes it where there is a way to: the
    exit code and whether the window was closed so."""
    if ui.close():
        with contextlib.suppress(subprocess.TimeoutExpired):
            return process.wait(30), True
        print("the program is still there 30 s after its window was closed")
    process.terminate()
    with contextlib.suppress(subprocess.TimeoutExpired):
        return process.wait(30), False
    process.kill()
    return process.wait(30), False


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    split = argv.index("--")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("world")
    parser.add_argument("--shots", default="")
    parser.add_argument("--install-within", type=int, default=300, metavar="SECONDS")
    parser.add_argument("--browse", action="store_true",
                        help="only that Browse... opens the desktop's own dialog (Linux)")
    args, program = parser.parse_args(argv[:split]), argv[split + 1:]
    if args.shots:
        os.makedirs(args.shots, exist_ok=True)
    ui = Uia() if sys.platform == "win32" else AtSpi()
    env = dict(os.environ, QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1", QT_ACCESSIBILITY="1")
    process = subprocess.Popen(program, env=env)
    player = Player(ui, process, args.world, args.shots, args.install_within, args.browse)
    try:
        player.play()
    except Failed as problem:
        print(f"FAILED: {problem}", flush=True)
        stop(ui, process)
        return 1
    player.say("close the window")
    code, closed = stop(ui, process)
    print(f"ended: exit {code}, " + ("its window closed" if closed else "told to end"))
    if args.browse:                       # its dialog is open: only to be ended
        return 0
    if code != 0 and (closed or not isinstance(ui, AtSpi) or os.environ.get("DISPLAY")):
        print("FAILED: closing the window did not end the program well")
        return 1
    print("DRIVEN: every page, to the end of the install")
    return 0


if __name__ == "__main__":
    sys.exit(main())
