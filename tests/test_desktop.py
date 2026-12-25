"""Tests for the desktop app's identity on Linux: the application-menu entry that gives the window its icon,
and the window class of the browser window; how it picks its port when started again; and the tray (#155): the
window that the tray's controller shows and hides, in each of its kinds, the flags --hidden and --quit, what a
second start asks of the copy that runs, and the self-test's tray check. The windows, the browsers and the tray
are stand-ins, so no display is needed and nothing touches the desktop or the real start-up entry.
Run: .venv/bin/python -m unittest discover -s tests -v
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import background, desktop, selftest  # noqa: E402
from app.config import Config  # noqa: E402
from app.server import make_server  # noqa: E402
from app.session import Session  # noqa: E402

JOB = "20261209-100001-ab01"  # a transcription's id


def wait_for(test, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return test()


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux desktop entries")
class LauncherTests(unittest.TestCase):
    def test_entry_names_the_window_class_and_icon_and_is_kept_current(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_DATA_HOME": d}):
            dest = desktop.install_launcher()
            self.assertEqual(dest, Path(d) / "applications" / "sedjem.desktop")
            text = dest.read_text(encoding="utf-8")
            self.assertIn(f"StartupWMClass={desktop.WM_CLASS}\n", text)
            self.assertIn(f"Icon={ROOT / 'app' / 'static' / 'icon-512.png'}\n", text)
            self.assertIn("-m app.desktop", text)
            dest.write_text("[Desktop Entry]\nName=old\n", encoding="utf-8")  # an older version is replaced
            desktop.install_launcher()
            self.assertEqual(dest.read_text(encoding="utf-8"), text)

    def test_browser_window_gets_the_class(self):
        with mock.patch.object(desktop, "browser_candidates", return_value=["/usr/bin/chromium"]), \
                mock.patch.object(desktop.subprocess, "Popen") as popen:
            desktop.app_mode_browser("http://127.0.0.1:8765/", "/tmp/profile")
        args = popen.call_args.args[0]
        self.assertIn(f"--class={desktop.WM_CLASS}", args)
        self.assertIn("--app=http://127.0.0.1:8765/", args)

    def test_on_wayland_the_window_goes_through_xwayland_to_keep_its_class(self):
        def launched(env):
            with mock.patch.object(desktop, "browser_candidates", return_value=["/usr/bin/chromium"]), \
                    mock.patch.object(desktop.subprocess, "Popen") as popen, mock.patch.dict(desktop.os.environ, env, clear=True), \
                    mock.patch.object(desktop.sys, "platform", "linux"):
                desktop.app_mode_browser("http://127.0.0.1:8765/", "/tmp/profile")
            return popen.call_args.args[0]
        self.assertIn("--ozone-platform=x11", launched({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}))
        self.assertNotIn("--ozone-platform=x11", launched({"DISPLAY": ":0"}), "plain X11 needs nothing more")
        self.assertNotIn("--ozone-platform=x11", launched({"WAYLAND_DISPLAY": "wayland-0"}), "no XWayland: stay on Wayland")


class PortTests(unittest.TestCase):
    """Starting the app again: it takes back its port from a copy that was just closed, and finds a copy
    that is still running even on another port."""

    def free_port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def test_waits_for_the_port_of_a_copy_that_is_closing(self):
        port = self.free_port()
        held = socket.socket()
        held.bind(("127.0.0.1", port))
        held.listen()
        threading.Timer(0.5, held.close).start()
        self.assertEqual(desktop.pick_port(port, wait=5), port)

    def test_takes_another_port_if_the_port_stays_taken(self):
        port = self.free_port()
        with socket.socket() as held:
            held.bind(("127.0.0.1", port))
            held.listen()
            other = desktop.pick_port(port, wait=0.3)
        self.assertNotEqual(other, port)
        self.assertGreater(other, 0)

    def test_finds_a_running_copy_on_the_port_it_noted(self):
        proves = []  # the secret the stand-in proves, if any (a Sedjem of this user's own)

        class Status(BaseHTTPRequestHandler):
            def do_GET(self):
                answer = {"app": "sedjem"}
                nonce = parse_qs(urlsplit(self.path).query).get("nonce", [""])[0]
                if proves:
                    answer["proof"] = proves[0].proof(nonce, self.server.server_address[1])
                body = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Status)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                cfg = types.SimpleNamespace(storage=Path(d))
                unused = self.free_port()
                self.assertIsNone(desktop.running_port(cfg, unused))
                (Path(d) / "port").write_text(str(server.server_address[1]), encoding="utf-8")
                self.assertIsNone(desktop.running_port(cfg, unused), "one that can't prove the secret is not ours")
                proves.append(Session(cfg.storage))
                self.assertEqual(desktop.running_port(cfg, unused), server.server_address[1])
                (Path(d) / "port").write_text("not a port", encoding="utf-8")
                self.assertIsNone(desktop.running_port(cfg, unused))
        finally:
            server.shutdown()
            server.server_close()


class LocalOnlyTests(unittest.TestCase):
    """The app has no login, so its server listens on this computer only."""

    def test_another_host_stops_the_start_and_says_why(self):
        from app.config import Config
        with tempfile.TemporaryDirectory() as d:
            storage = Path(d) / "app_data"
            storage.mkdir()
            (storage / "config.toml").write_text('[server]\nhost = "0.0.0.0"\n', encoding="utf-8")
            cfg = Config(home=d)
            with mock.patch.object(desktop, "Config", return_value=cfg), \
                    mock.patch.object(desktop, "install_launcher"), \
                    mock.patch.object(desktop, "running_port", return_value=None), \
                    mock.patch.object(desktop, "pick_port", return_value=0), \
                    mock.patch.object(desktop, "native_window") as window, \
                    mock.patch.object(desktop, "show_error") as shown, \
                    self.assertRaises(SystemExit) as stopped:
                desktop.main([])
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn('host is "0.0.0.0"', shown.call_args.args[0])
        window.assert_not_called()

    def test_the_reason_goes_to_the_console_or_the_log(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            desktop.show_error("the reason")
        self.assertEqual(err.getvalue(), "the reason\n")


class BuildTests(unittest.TestCase):
    def test_the_build_names_each_module_the_app_reads_from_the_top_folder(self):
        """The app imports a few modules from the repository's top folder, such as sysinfo.py and style_hint.py. The
        desktop build (desktop/build.py) names each one, as it names the model process's modules."""
        named = set(re.findall(r'"--hidden-import", "([\w.]+)"', (ROOT / "desktop" / "build.py").read_text(encoding="utf-8")))
        # the tray: its modules, two of them imported only on their own system
        self.assertLessEqual({"app.background", "app.startup", "app.tray_linux", "app.tray_windows"}, named)
        top = {p.stem for p in ROOT.glob("*.py")}
        used = set()
        for path in (ROOT / "app").glob("*.py"):
            for node in ast.parse(path.read_text(encoding="utf-8")).body:  # the imports at the top of each file
                if isinstance(node, ast.Import):
                    used |= {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    used.add(node.module.split(".")[0])
        self.assertIn("style_hint", used & top)
        self.assertLessEqual(used & top, named)


class IconTests(unittest.TestCase):
    def test_window_icon_exists(self):
        icon = desktop.app_icon()
        if os.name == "nt" and icon is None:
            self.skipTest("no desktop/sedjem.ico in this checkout")
        self.assertTrue(Path(icon).is_file(), icon)


# ---------------------------------------------------------------------------------------------
# The tray (#155): the window that the controller shows and hides
# ---------------------------------------------------------------------------------------------

class Handlers(list):
    """The handlers of one event, added with += as pywebview and .NET take them."""

    def __iadd__(self, fn):
        self.append(fn)
        return self

    def set(self):
        """Fire the event as pywebview does: True when a handler answered False, which cancels a close."""
        return False in [fn() for fn in list(self)]


class View:
    """A pywebview window that notes what it is asked. native stands in for the WinForms form."""

    def __init__(self, url):
        self.url, self.calls, self.closed = url, [], threading.Event()
        self.events = types.SimpleNamespace(**{name: Handlers() for name in (
            "before_show", "closing", "minimized", "restored", "maximized", "shown")})
        self.native = types.SimpleNamespace(FormClosing=Handlers(), Handle=types.SimpleNamespace(ToInt64=lambda: 77))

    def show(self):
        self.calls.append("show")

    def hide(self):
        self.calls.append("hide")

    def restore(self):
        self.calls.append("restore")

    def evaluate_js(self, script):
        self.calls.append(("js", script))

    def form_closing(self, reason):
        """Windows closes the form for that reason: whether a handler cancelled it."""
        args = types.SimpleNamespace(CloseReason=types.SimpleNamespace(ToString=lambda: reason), Cancel=False)
        for fn in list(self.native.FormClosing):
            fn(self.native, args)
        return args.Cancel

    def destroy(self):
        """As pywebview's destroy: the close passes through the same handlers as the user's own (on Windows it is
        Form.Close(), which counts as the user's)."""
        self.calls.append("destroy")
        if not self.form_closing("UserClosing") and not self.events.closing.set():
            self.closed.set()


def native(views, works=True):
    """Stands in for desktop.native_window: makes a View, shows it, and returns once it has closed."""
    def native_window(url, app, title="Sedjem", secret=None, made=None):
        if not works:
            return False
        view = View(url)
        views.append(view)
        made(view)
        view.events.before_show.set()
        view.events.shown.set()
        view.closed.wait(10)
        return True
    return native_window


class Browser:
    """A browser in app mode, as subprocess.Popen gives it: it runs until its window is closed."""

    def __init__(self, url, profile, token):
        self.url, self.profile, self.token, self.ended, self.terminated = url, profile, token, threading.Event(), False
        self.pid = -1  # (none that runs)

    def wait(self):
        self.ended.wait(10)

    def poll(self):
        return 0 if self.ended.is_set() else None

    def terminate(self):
        self.terminated = True
        self.ended.set()


class Tray:
    """A tray backend that only notes what it is asked (app/background.py describes the calls)."""

    def __init__(self, present=True):
        self.present, self.calls, self.shown, self.stops, self.activation_token = present, None, [], 0, None

    def start(self, on_open, on_quit, on_click, on_change):
        self.calls = {"open": on_open, "quit": on_quit, "click": on_click, "change": on_change}

    def set_status(self, text):
        pass

    def notify(self, summary, body, key):
        self.shown.append((summary, body, key))

    def stop(self):
        self.stops += 1


class Entry:
    """The start-up entry, in memory (app/startup.py Entry): the real one is never touched."""
    made = []

    def __init__(self):
        self.repairs = 0
        Entry.made.append(self)

    def exists(self):
        return False

    def apply(self, on):
        pass

    def repair(self):
        self.repairs += 1


def stand_in(case, *options, joined=True):
    """A process with these options on its command line, joined with spaces as a running Chromium has them, or apart.
    It waits until the test ends it."""
    name = ["chrome", "--app=about:blank", *options]
    proc = subprocess.Popen([" ".join(name), "-c", "read x"] if joined else ["chrome", "-c", "read x", *name[1:]],
                            executable="/bin/sh", stdin=subprocess.PIPE)

    def end():
        proc.kill()
        proc.wait()
        proc.stdin.close()
    case.addCleanup(end)
    return proc


class WindowCase(unittest.TestCase):
    windows = False  # the tests run the same on both systems: the system is what each test says

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.cfg = Config(home=self.dir.name)
        self.server, self.app = make_server(self.cfg, port=0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.app.runner.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        self.settings = {"close_to_tray": True, "notifications": True, "tray_notice_shown": True}
        self.tray = Tray()
        self.views, self.browsers, self.tabs, self.said = [], [], [], []
        self.native_works, self.browser_works, self.tab_works = True, True, True
        for name, value in (("WINDOWS", self.windows), ("HANDED_OVER", 0),
                            ("native_window", lambda *a, **kw: native(self.views, self.native_works)(*a, **kw)),
                            ("app_mode_browser", self.start_browser),
                            ("show_address", lambda url, login: self.said.append((url, login)))):
            patch = mock.patch.object(desktop, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for target, value in ((desktop.webbrowser, self.open_tab),):
            patch = mock.patch.object(target, "open", value)
            patch.start()
            self.addCleanup(patch.stop)
        quiet = mock.patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)

    def start_browser(self, url, profile, token=None):
        if not self.browser_works:
            return None
        self.browsers.append(Browser(url, profile, token))
        return self.browsers[-1]

    def open_tab(self, url):
        self.tabs.append(url)
        return self.tab_works

    def start(self, hidden=False, native=True):
        """The desktop app's window and its controller, with run() on a thread that stands in for the main one."""
        self.window = desktop.Window(self.app, self.url, self.tray, native=native)
        self.controller = self.window.controller = background.Controller(
            self.tray, self.window, settings=lambda: dict(self.settings), save=self.settings.update, jobs=lambda: [],
            ask_quit=lambda: None, on_quit=self.window.quit,
            timer=lambda seconds, fn: types.SimpleNamespace(cancel=lambda: None))
        self.controller.start(hidden=hidden)
        self.main = threading.Thread(target=self.window.run, kwargs={"first": not hidden}, daemon=True)
        self.main.start()
        self.addCleanup(self.window.quit)

    def ended(self):
        self.main.join(5)
        return not self.main.is_alive()

    def login(self):
        return (self.cfg.storage / "open-sedjem.html").read_text(encoding="utf-8")


class NativeWindow(WindowCase):
    def test_the_icon_never_makes_a_second_one(self):
        with mock.patch.object(background, "JUST_OPENED", 0):
            self.start()
            self.assertTrue(wait_for(lambda: self.views and self.views[0].events.shown))
            self.assertIs(self.tray.calls["open"](), True)
        self.assertEqual((len(self.views), self.browsers), (1, []))

    def test_a_click_while_it_is_being_made_waits_for_nothing(self):
        """The main thread makes the first window, so a second one would be asked for behind it."""
        window = desktop.Window(self.app, self.url, self.tray)
        window.controller = background.Controller(self.tray, window, settings=dict, save=dict, jobs=list,
                                                  ask_quit=lambda: None, on_quit=window.quit)
        with mock.patch.object(background, "JUST_OPENED", 0):
            window.controller.start()
            self.addCleanup(window.controller.stop)
            self.assertIs(self.tray.calls["open"](), True)
        self.assertTrue(window.asks.empty())

    def test_its_close_hides_it_and_the_tray_brings_it_back(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.views and self.views[0].events.shown))
        (view,) = self.views
        self.assertEqual(view.url, self.url)
        self.assertTrue(view.events.closing.set(), "the close is cancelled")
        self.assertEqual((view.calls, self.controller.state), (["hide"], background.HIDDEN))
        self.assertIs(self.tray.calls["open"](), True)  # a click on the icon
        self.assertEqual((view.calls[1:], self.controller.state), (["show", "restore"], background.SHOWN))
        self.assertFalse(view.closed.is_set())
        self.assertEqual(len(self.views), 1, "the same window, shown again")

    def test_a_notification_opens_its_transcription(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.views))
        self.assertTrue(self.views[0].events.closing.set())
        self.assertIs(self.tray.calls["click"](JOB), True)
        self.assertEqual(self.views[0].calls[-1], ("js", f'location.hash = "#/job/{JOB}"'))
        self.assertIs(self.tray.calls["click"]('x"; alert(1); "'), True, "what isn't an id only opens the window")
        self.assertEqual([c for c in self.views[0].calls if isinstance(c, tuple)], [("js", f'location.hash = "#/job/{JOB}"')])

    def test_quit_closes_it_and_ends_the_app(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.views))
        self.assertTrue(self.views[0].events.closing.set())  # hidden in the tray
        self.controller.quit()  # Quit in the tray's menu, Settings → Quit, --quit, an update
        self.assertTrue(self.ended())
        self.assertTrue(self.views[0].closed.is_set(), "quitting is set before the window closes, so it does close")
        self.assertEqual(self.tray.stops, 1)

    def test_without_a_tray_its_close_quits(self):
        self.tray.present = False
        self.start()
        self.assertTrue(wait_for(lambda: self.views))
        self.assertFalse(self.views[0].events.closing.set(), "the close goes on")
        self.views[0].closed.set()  # pywebview closes the window
        self.assertTrue(self.ended())
        self.assertEqual(self.views[0].calls, [])

    def test_with_closing_set_to_quit_its_close_quits(self):
        self.settings["close_to_tray"] = False
        self.start()
        self.assertTrue(wait_for(lambda: self.views))
        self.assertFalse(self.views[0].events.closing.set())

    def test_a_hidden_start_makes_it_when_it_is_asked_for(self):
        self.start(hidden=True)
        time.sleep(0.2)
        self.assertEqual((self.views, self.browsers, self.tabs), ([], [], []))
        self.assertEqual(self.controller.state, background.NONE)
        self.assertIs(self.tray.calls["click"](JOB), True)  # asked on the tray's thread, made on the main one
        self.assertEqual(self.views[0].url, f"{self.url}#/job/{JOB}")
        self.assertEqual(self.controller.state, background.SHOWN)
        self.assertIs(self.tray.calls["open"](), True)
        self.assertEqual(len(self.views), 1)

    def test_a_second_start_reaches_it_through_the_server(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.views))
        self.assertTrue(self.views[0].events.closing.set())
        self.app.on_show = self.controller.open
        self.assertIs(self.app.show(), True)
        self.assertEqual(self.views[0].calls[1:], ["show", "restore"])


class NativeWindowOnWindows(WindowCase):
    windows = True

    def setUp(self):
        super().setUp()
        self.user32 = mock.Mock()  # notes on the window when it is moved among those of the other programs
        self.user32.SetWindowPos.side_effect = lambda handle, place, *rest: self.views[-1].calls.append(
            {-1: "topmost", -2: "not topmost"}[place])
        patch = mock.patch.object(desktop.ctypes, "WinDLL", create=True, return_value=self.user32)
        patch.start()
        self.addCleanup(patch.stop)

    def started(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.views and self.views[0].native.FormClosing))
        return self.views[0]

    def test_the_users_close_hides_it(self):
        view = self.started()
        self.assertEqual(view.events.closing, [], "the form's own event decides, since it says why the form closes")
        self.assertIs(view.form_closing("UserClosing"), True, "cancelled")
        self.assertEqual((view.calls, self.controller.state), (["hide"], background.HIDDEN))

    def test_windows_shutting_down_closes_it(self):
        view = self.started()
        self.assertIs(view.form_closing("UserClosing"), True)
        for reason in ("WindowsShutDown", "TaskManagerClosing"):
            self.assertIs(view.form_closing(reason), False, reason)
        self.assertFalse(self.controller.quitting, "a shutdown that is stopped leaves Quit and the icon working")

    def test_only_a_minimised_window_is_restored(self):
        view = self.started()
        self.assertIs(view.form_closing("UserClosing"), True)
        self.assertIs(self.controller.open(), True)
        self.assertNotIn("restore", view.calls, "restoring would undo a maximised window")
        view.events.minimized.set()
        self.assertIs(self.controller.open(), True)
        self.assertEqual(view.calls.count("restore"), 1)
        view.events.restored.set()
        self.assertIs(self.controller.open(), True)
        self.assertEqual(view.calls.count("restore"), 1)

    def test_a_click_brings_it_above_the_other_windows(self):
        view = self.started()
        self.assertIs(view.form_closing("UserClosing"), True)
        self.assertIs(self.controller.clicked(JOB), True)
        self.assertEqual(view.calls[:4], ["hide", "show", "topmost", "not topmost"], "and it doesn't stay topmost")
        self.assertEqual(view.calls[4][0], "js", "at the notification's transcription")
        self.assertEqual([call.args for call in self.user32.SetWindowPos.call_args_list],
                         [(77, place, 0, 0, 0, 0, 0x13) for place in (-1, -2)], "it takes no keyboard and doesn't move")

    def test_a_normal_start_never_comes_up_over_the_users_work(self):
        self.assertEqual(self.started().calls, [], "the user may have gone on in another program while Sedjem started")

    def test_the_first_window_after_a_hidden_start_comes_up_too(self):
        self.start("--hidden")
        self.assertTrue(wait_for(lambda: self.tray.calls))
        self.assertIs(self.controller.clicked(None), True)
        self.assertEqual(self.views[0].calls, ["topmost", "not topmost"])

    def test_one_that_cant_come_up_still_opens(self):
        view = self.started()
        self.assertIs(view.form_closing("UserClosing"), True)
        self.user32.SetWindowPos.side_effect = OSError("no")
        self.assertIs(self.controller.clicked(None), True)
        self.assertEqual(view.calls, ["hide", "show"])

    def test_quit_closes_the_form(self):
        view = self.started()
        self.assertIs(view.form_closing("UserClosing"), True)
        self.controller.quit()
        self.assertTrue(self.ended())
        self.assertTrue(view.closed.is_set())

    def test_a_failure_in_the_handler_stays_out_of_dot_net(self):
        view = self.started()
        with mock.patch.object(self.controller, "closing", side_effect=RuntimeError("no")):
            self.assertIs(view.form_closing("UserClosing"), False)


class BrowserWindow(WindowCase):
    """No native window (the packaged Linux build, or --browser): a browser in app mode, whose end is the close."""

    def setUp(self):
        super().setUp()
        self.native_works = False

    def test_it_opens_on_the_login_page_and_its_end_hides_sedjem(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.browsers))
        login = self.cfg.storage / "open-sedjem.html"
        self.assertEqual((self.browsers[0].url, self.browsers[0].profile),
                         (login.as_uri(), self.cfg.storage / "browser-profile"))
        self.assertIn(self.app.session.secret, self.login())
        self.assertEqual((self.said, self.tabs), ([], []))
        self.browsers[0].ended.set()  # the user closes the window
        self.assertTrue(wait_for(lambda: self.controller.state == background.HIDDEN))
        self.assertFalse(self.window.over.is_set(), "Sedjem keeps running in the tray")
        self.tray.activation_token = "token-1"
        self.assertIs(self.tray.calls["click"](JOB), True)
        self.assertEqual((len(self.browsers), self.browsers[1].token), (2, "token-1"))
        self.assertIsNone(self.tray.activation_token, "used once")
        self.assertIn(f'name="job" value="{JOB}"', self.login())
        self.assertEqual(self.controller.state, background.SHOWN)

    def test_with_browser_it_never_tries_the_native_window(self):
        self.native_works = True
        self.start(native=False)  # --browser
        self.assertTrue(wait_for(lambda: self.browsers))
        self.assertEqual(self.views, [])

    def test_without_a_tray_its_end_quits(self):
        self.tray.present = False
        self.start()
        self.assertTrue(wait_for(lambda: self.browsers))
        self.browsers[0].ended.set()
        self.assertTrue(self.ended())

    def test_without_a_tray_its_end_quits_on_a_coarse_clock_too(self):
        """Python 3.12's clock on Windows moves in steps of about 16 ms, so a start and an end can be the same time."""
        self.tray.present = False
        with mock.patch.object(desktop, "time", types.SimpleNamespace(monotonic=lambda: 1000.0)):
            self.start()
            self.assertTrue(wait_for(lambda: self.browsers))
            self.browsers[0].ended.set()
            self.assertTrue(self.ended())

    def test_one_that_hands_its_window_over_counts_as_shown_until_quit(self):
        with mock.patch.object(desktop, "HANDED_OVER", 60), \
                mock.patch.object(desktop, "browser_on", return_value=0):
            self.start()
            self.assertTrue(wait_for(lambda: self.browsers))
            self.browsers[0].ended.set()  # at once: a browser that was already running took the window
            time.sleep(0.2)
            self.assertEqual(self.controller.state, background.SHOWN)
            self.assertIs(self.controller.open(), False, "Sedjem can't bring a browser's window to the front")
            self.assertEqual(len(self.browsers), 1)
            self.assertIs(self.controller.open(JOB), True, "but a transcription that is asked for opens")
            self.assertEqual(len(self.browsers), 2)
            self.controller.quit()
            self.assertTrue(self.ended())

    def test_the_icon_opens_one_more_and_only_the_last_close_hides_sedjem(self):
        with mock.patch.object(desktop, "HANDED_OVER", 60), mock.patch.object(background, "JUST_OPENED", 0), \
                mock.patch.object(desktop, "browser_on", return_value=4321) as on:
            self.start()
            self.assertTrue(wait_for(lambda: self.browsers))
            self.assertIs(self.tray.calls["open"](), True)
            self.assertEqual(len(self.browsers), 2)
            self.browsers[1].ended.set()  # the browser that runs took the second window, and either one can close
            time.sleep(0.2)
            self.assertEqual(self.controller.state, background.SHOWN)
            on.return_value = None
            self.browsers[0].ended.set()  # it ends with its last window
            self.assertTrue(wait_for(lambda: self.controller.state == background.HIDDEN))
            self.assertFalse(self.window.over.is_set())

    def test_quit_with_two_windows_ends_the_browser_that_has_them(self):
        with mock.patch.object(desktop, "HANDED_OVER", 60), mock.patch.object(background, "JUST_OPENED", 0), \
                mock.patch.object(desktop, "browser_on", return_value=0):
            self.start()
            self.assertTrue(wait_for(lambda: self.browsers))
            self.tray.calls["open"]()
            self.browsers[1].ended.set()
            self.controller.quit()
            self.assertTrue(self.ended())
            self.assertTrue(self.browsers[0].terminated)

    def test_one_closed_at_once_hides_sedjem_too(self):
        """A look at a finished transcription can take two seconds. No browser is left on the profile then."""
        with mock.patch.object(desktop, "HANDED_OVER", 60), \
                mock.patch.object(desktop, "browser_on", return_value=None):
            self.start()
            self.assertTrue(wait_for(lambda: self.browsers))
            self.browsers[0].ended.set()
            self.assertTrue(wait_for(lambda: self.controller.state == background.HIDDEN))
            self.assertIs(self.tray.calls["open"](), True)
            self.assertEqual(len(self.browsers), 2, "Open Sedjem opens a new one")

    def test_without_a_tray_a_quick_end_never_quits(self):
        self.tray.present = False
        with mock.patch.object(desktop, "HANDED_OVER", 60), \
                mock.patch.object(desktop, "browser_on", return_value=None):
            self.start()
            self.assertTrue(wait_for(lambda: self.browsers))
            self.browsers[0].ended.set()  # as a browser that couldn't start
            time.sleep(0.2)
            self.assertFalse(self.window.over.is_set())

    def test_quit_ends_the_browser(self):
        self.start()
        self.assertTrue(wait_for(lambda: self.browsers))
        self.controller.quit()
        self.assertTrue(self.ended())
        self.assertTrue(self.browsers[0].terminated)
        self.assertEqual(self.controller.state, background.SHOWN, "its end is no close by the user")

    def quit_with_a_lock(self, host, *options):
        """Quit while the browser's lock names a process that runs with these options; that process."""
        real = stand_in(self, *options)
        self.start()
        self.assertTrue(wait_for(lambda: self.browsers))
        (self.cfg.storage / "browser-profile" / "SingletonLock").symlink_to(f"{host}-{real.pid}")
        self.controller.quit()
        self.assertTrue(self.ended())
        self.assertTrue(self.browsers[0].terminated, "what Sedjem started ends")
        return real

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
    def test_quit_ends_a_browser_that_a_script_started(self):
        """As Brave's: ending the script alone would leave the window open, for the next start to run into."""
        real = self.quit_with_a_lock(socket.gethostname(), f"--user-data-dir={self.cfg.storage / 'browser-profile'}",
                                     "--no-first-run")
        self.assertEqual(real.wait(10), -signal.SIGTERM)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
    def test_quit_never_ends_another_program(self):
        """A lock can be old: its process id can be any program's by now, or a process of another computer."""
        this, profile = socket.gethostname(), self.cfg.storage / "browser-profile"
        for host, options in ((this, ()), (this, (f"--user-data-dir={profile} 2", "--no-first-run")),
                              ("old-hostname", ()), ("old-hostname", (f"--user-data-dir={profile}",))):
            with self.subTest(host=host, options=options):
                real = self.quit_with_a_lock(host, *options)
                with self.assertRaises(subprocess.TimeoutExpired):
                    real.wait(0.5)
                (profile / "SingletonLock").unlink()
                self.browsers.clear()

    def test_a_tab_of_the_default_browser_when_there_is_no_such_browser(self):
        self.browser_works = False
        self.start()
        self.assertTrue(wait_for(lambda: self.tabs))
        self.assertEqual(self.tabs, [(self.cfg.storage / "open-sedjem.html").as_uri()])
        self.assertEqual(self.said, [])
        self.assertIs(self.controller.open(), False, "a tab can't be brought to the front")
        self.assertEqual(len(self.tabs), 1)

    def test_with_nothing_to_show_it_the_address_is_said(self):
        self.browser_works = self.tab_works = False
        self.start()
        self.assertTrue(wait_for(lambda: self.said))
        self.assertEqual(self.said, [(self.url, self.cfg.storage / "open-sedjem.html")])
        self.assertFalse(self.window.over.is_set(), "the server keeps running")

    def test_a_hidden_start_opens_nothing_until_asked(self):
        self.start(hidden=True)
        time.sleep(0.2)
        self.assertEqual((self.browsers, self.tabs, self.said), ([], [], []))
        self.assertIs(self.tray.calls["open"](), True)
        self.assertEqual(len(self.browsers), 1)
        self.assertEqual(self.said, [])


class BrowserOnProfile(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
    def test_the_browsers_lock_says_whether_one_runs(self):
        with tempfile.TemporaryDirectory() as profile:
            lock, this = Path(profile) / "SingletonLock", socket.gethostname()
            browser = stand_in(self, f"--user-data-dir={profile}", "--no-first-run")
            early = stand_in(self, f"--user-data-dir={profile}", joined=False)  # before Chromium joins them
            self.assertIsNone(desktop.browser_on(profile), "a browser that ended took its lock away")
            for target, pid, why in ((f"{this}-{browser.pid}", browser.pid, "the browser on this profile"),
                                     (f"{this}-{early.pid}", early.pid, "one that has just started"),
                                     (f"{this}-{os.getpid()}", None, "another program has the id now"),
                                     (f"old-hostname-{browser.pid}", None, "a process of another computer"),
                                     (f"{this}-something", 0, "not known")):
                with self.subTest(why):
                    lock.symlink_to(target)
                    self.assertEqual(desktop.browser_on(profile), pid)
                    lock.unlink()
            lock.symlink_to(f"{this}-{browser.pid}")
            browser.kill()
            browser.wait()
            self.assertIsNone(desktop.browser_on(profile), "one that crashed left it")

    def test_on_another_system_it_isnt_known(self):
        for system in ("win32", "darwin"):
            with mock.patch.object(desktop.sys, "platform", system):
                self.assertEqual(desktop.browser_on("nowhere"), 0)


class BrowserCommand(unittest.TestCase):
    def test_the_trays_token_goes_to_the_browser_it_starts(self):
        def started(token):
            with mock.patch.object(desktop, "browser_candidates", return_value=["/usr/bin/chromium"]), \
                    mock.patch.object(desktop.subprocess, "Popen") as popen:
                desktop.app_mode_browser("file:///tmp/open-sedjem.html", "/tmp/profile", token)
            return popen.call_args.kwargs["env"]
        self.assertIsNone(started(None), "the environment as it is")
        env = started("token-1")
        self.assertEqual((env["XDG_ACTIVATION_TOKEN"], env["DESKTOP_STARTUP_ID"]), ("token-1", "token-1"))
        self.assertEqual(env.get("PATH"), os.environ.get("PATH"))


# ---------------------------------------------------------------------------------------------
# The tray (#155): a second start, --quit and --hidden
# ---------------------------------------------------------------------------------------------

class RunningCopy(unittest.TestCase):
    """What another start of Sedjem asks of the copy that runs, on a real server."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.cfg = Config(home=self.dir.name)
        self.server, self.app = make_server(self.cfg, port=0)
        self.port = self.server.server_address[1]
        self.serving = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.serving.start()
        self.addCleanup(self.stop)

    def stop(self):
        """As the desktop app stops (the end of app/desktop.py main)."""
        if self.serving.is_alive():
            self.app.runner.shutdown()
            self.server.shutdown()
            self.app.session.stopped(self.port)
            self.server.server_close()
            self.serving.join(5)

    def test_a_second_start_asks_for_the_window(self):
        asked = []
        self.app.on_show = lambda job: asked.append(job) or True
        self.assertIs(desktop.show_running(self.port, self.app.session.secret), True)
        self.assertEqual(asked, [None])
        self.app.on_show = lambda job: False  # a browser tab, which Sedjem can't see
        self.assertIs(desktop.show_running(self.port, self.app.session.secret), False)
        self.app.on_show = None  # --server, or a run in a browser
        self.assertIs(desktop.show_running(self.port, self.app.session.secret), False)

    def test_only_with_the_secret(self):
        asked = []
        self.app.on_show = lambda job: asked.append(job) or True
        self.assertIsNone(desktop.post(self.port, "/api/show", "0" * 64))
        self.assertIs(desktop.show_running(self.port, "0" * 64), False)
        self.assertEqual(asked, [])

    def test_quit_asks_and_waits_until_it_has_stopped(self):
        self.app.on_quit = self.stop
        with mock.patch.object(desktop.time, "sleep"):
            self.assertEqual(desktop.quit_running(self.cfg.storage), 0)
        self.assertFalse(self.serving.is_alive())
        self.assertFalse((self.cfg.storage / "port").exists())
        self.assertEqual(desktop.quit_running(self.cfg.storage), 0, "none runs now")

    def test_quit_gives_up_on_a_copy_that_stays(self):
        self.app.on_quit = lambda: None
        self.assertEqual(desktop.quit_running(self.cfg.storage, wait=0.6), 1)

    def test_quit_without_a_copy_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(desktop.quit_running(Path(d) / "app_data"), 0)
            self.assertEqual(list(Path(d).iterdir()), [])


class Flags(unittest.TestCase):
    """app.desktop's main with --quit and --hidden, and a second start."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.cfg = Config(home=self.dir.name)
        Entry.made.clear()

    def run_main(self, argv, running=None, shown=False, native=True, quits=0, leave=lambda app, view: app.on_quit()):
        """main(argv) with every window replaced, and Settings → Quit as soon as a window is open. running: the port
        of a copy that runs. native: whether a native window can open. leave: another way out than Settings → Quit,
        for a native window. Returns the stand-ins."""
        m = types.SimpleNamespace(tray=Tray(), app=None, seen={}, views=[], tabs=[])

        def server(cfg, port=None):
            made_server, m.app = make_server(cfg, port=0)
            for part in (m.app.updates, m.app.usage, m.app.remote):  # nothing in the background, nothing online
                part.start = lambda: None
            return made_server, m.app

        def window(url, app, title="Sedjem", secret=None, made=None):
            m.windows.append((url, app, secret))
            if app is None or not native:
                return native
            m.seen.update(background=app.background, startup=app.startup, on_show=app.on_show, on_quit=app.on_quit,
                          listeners=list(app.job_listeners), view=app.background_view())
            view = View(url)
            m.views.append(view)
            made(view)
            view.events.shown.set()
            leave(app, view)
            view.closed.wait(5)
            return True

        def tab(url):
            m.tabs.append(url)
            if m.app is not None:
                m.app.quit()  # Settings → Quit
            return True

        m.windows = []
        patches = {"Config": mock.Mock(return_value=self.cfg), "install_launcher": mock.Mock(),
                   "running_port": mock.Mock(return_value=running), "pick_port": mock.Mock(return_value=0),
                   "show_running": mock.Mock(return_value=shown), "quit_running": mock.Mock(return_value=quits),
                   "native_window": window, "make_server": mock.Mock(side_effect=server),
                   "app_mode_browser": mock.Mock(return_value=None), "show_address": mock.Mock(),
                   "tray_backend": mock.Mock(return_value=(m.tray, None))}
        with contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(desktop, name, value))
            stack.enter_context(mock.patch.object(desktop.startup, "Entry", Entry))
            stack.enter_context(mock.patch.object(desktop.webbrowser, "open", tab))
            stack.enter_context(mock.patch("builtins.print"))
            m.patches = patches
            try:
                desktop.main(argv)
                m.code = None
            except SystemExit as e:
                m.code = e.code
        return m

    def test_quit_only_asks_the_copy_that_runs(self):
        for code in (0, 1):
            m = self.run_main(["--quit"], quits=code)
            self.assertEqual(m.code, code)
            m.patches["quit_running"].assert_called_once_with(self.cfg.storage)
            for name in ("install_launcher", "running_port", "make_server", "tray_backend"):
                m.patches[name].assert_not_called()
        self.assertFalse(self.cfg.storage.exists(), "nothing was written")

    def test_the_trays_quit_asks_while_a_job_for_another_computer_runs(self):
        """Such a job is in a store of its own, not in the library."""
        seen = {}

        def leave(app, view):
            app.background.refresh()
            seen["idle"] = app.background.status
            app.served.create({"id": JOB, "title": "From laptop", "created": "2026-12-09T10:00:03+00:00",
                               "status": "running", "kind": "local", "model": "whisper-medium",
                               "served": {"client": "c1", "name": "laptop"}})
            app.background.refresh()
            seen["busy"] = app.background.status
            app.background.quit_asked()
            seen["asks"] = app.quit_question()
            app.on_quit()
        self.run_main([], leave=leave)
        self.assertEqual(seen, {"idle": "Sedjem", "busy": "Sedjem — 1 transcribing", "asks": True})

    def test_a_second_start_asks_the_running_copy_first(self):
        m = self.run_main([], running=4321, shown=True)
        m.patches["show_running"].assert_called_once_with(4321, Session(self.cfg.storage).secret)
        self.assertEqual(m.windows, [], "the copy that runs showed its own window")
        m.patches["make_server"].assert_not_called()
        m = self.run_main([], running=4321, shown=False)  # its window is a browser tab, or it runs with --server
        self.assertEqual(m.windows, [("http://127.0.0.1:4321/", None, Session(self.cfg.storage).secret)])
        m = self.run_main([], running=4321, shown=False, native=False)
        self.assertEqual(m.tabs, [(self.cfg.storage / "open-sedjem.html").as_uri()], "a window of its own, as before")

    def test_a_hidden_second_start_does_nothing(self):
        m = self.run_main(["--hidden"], running=4321)
        for name in ("show_running", "make_server", "app_mode_browser"):
            m.patches[name].assert_not_called()
        self.assertEqual(m.windows, [])

    def test_a_desktop_start_gets_the_tray(self):
        for argv in ([], ["--browser"]):  # a browser's window, as in the packaged Linux build, and when asked for
            with self.subTest(argv=argv):
                Entry.made.clear()
                m = self.run_main(argv, native=False)
                self.assertEqual(len(m.tabs), 1)
                self.assertEqual(m.windows == [], argv == ["--browser"], "--browser never tries the native window")
                self.assertEqual(set(m.tray.calls), {"open", "quit", "click", "change"})
                self.assertIsInstance(m.app.background, background.Controller)
                self.assertEqual(m.app.background_view(), {"tray": False, "start_at_sign_in": False,
                                                           "quit_question": False}, "after Quit the icon is gone")
                self.assertEqual((m.app.on_show, m.app.on_quit), (m.app.background.open, m.app.background.quit))
                self.assertEqual(m.app.job_listeners, [m.app.background.job_ended])
                self.assertTrue(m.app.runner.closing, "a proper exit: what is being read doesn't count as a crash")
                self.assertEqual([e.repairs for e in Entry.made], [0], "the setting is off: the entry is left alone")
                self.assertIs(m.app.startup, Entry.made[0])
                self.assertEqual(m.tray.stops, 1)
        m = self.run_main([])
        self.assertEqual(m.seen["view"], {"tray": True, "start_at_sign_in": False, "quit_question": False})
        self.assertTrue(m.views[0].closed.is_set(), "Settings → Quit closed the window, with a tray")

    def test_every_way_out_of_a_native_window_is_a_proper_exit(self):
        """What is being read then doesn't count as a crash at the next start (app/jobs.py, Runner.shutdown)."""
        def closed_without_a_tray(app, view):
            app.background.backend.present = False
            self.assertFalse(view.events.closing.set(), "the close goes on")
            view.closed.set()

        ways = {"the page's Quit, and --quit": lambda app, view: app.quit(),
                "an update": lambda app, view: app.updates.quit(restarting=True),
                "the tray's Quit": lambda app, view: app.background.quit_asked(),
                "the X without a tray": closed_without_a_tray}
        for way, leave in ways.items():
            with self.subTest(way):
                m = self.run_main([], leave=leave)
                self.assertTrue(m.views[0].closed.is_set())
                self.assertTrue(m.app.runner.closing)
                self.assertEqual(m.tray.stops, 1)

    def test_a_start_with_the_setting_on_repairs_the_entry(self):
        self.cfg.save_settings(start_at_sign_in=True)
        self.run_main([])
        self.assertEqual([e.repairs for e in Entry.made], [1])

    def test_the_controller_saves_through_the_apps_settings(self):
        self.cfg.save_settings(tray_notice_shown=False)
        m = self.run_main([])
        m.app.background.save(tray_notice_shown=True)
        self.assertIs(self.cfg.settings()["tray_notice_shown"], True)

    def test_a_server_start_gets_no_tray(self):
        def server(cfg, port=None):
            made_server, app = make_server(cfg, port=0)
            for part in (app.updates, app.usage, app.remote):
                part.start = lambda: None
            threading.Timer(0.3, app.quit).start()  # Settings → Quit, soon
            seen.append(app)
            return made_server, app
        seen = []
        with mock.patch.object(desktop, "Config", return_value=self.cfg), mock.patch.object(desktop, "install_launcher"), \
                mock.patch.object(desktop, "running_port", return_value=None), \
                mock.patch.object(desktop, "pick_port", return_value=0), \
                mock.patch.object(desktop, "make_server", side_effect=server), \
                mock.patch.object(desktop, "tray_backend") as tray, mock.patch("builtins.print"):
            desktop.main(["--server", "--hidden"])
        tray.assert_not_called()
        self.assertEqual((seen[0].background, seen[0].startup, seen[0].on_show, seen[0].job_listeners),
                         (None, None, None, []))


class TrayBackend(unittest.TestCase):
    def test_each_system_gets_its_own_with_an_icon_that_exists(self):
        for platform, name, module, icon in (("linux", "posix", "app.tray_linux", "app/static/icon-512.png"),
                                             ("win32", "nt", "app.tray_windows", "desktop/sedjem.ico")):
            with self.subTest(platform), mock.patch.object(desktop.sys, "platform", platform), \
                    mock.patch.object(desktop, "os", types.SimpleNamespace(name=name)):
                tray, locked = desktop.tray_backend()
            self.assertEqual((type(tray).__module__, Path(tray.icon)), (module, ROOT / icon))
            self.assertTrue(Path(tray.icon).is_file(), tray.icon)
            self.assertEqual(locked is not None, platform == "linux", "GNOME hides the tray while the screen is locked")
        with mock.patch.object(desktop.sys, "platform", "darwin"), \
                mock.patch.object(desktop, "os", types.SimpleNamespace(name="posix")):
            tray, locked = desktop.tray_backend()
        self.assertIs(tray.start(None, None, None, None), tray)
        tray.set_status("Sedjem")
        tray.notify("Lecture 3", "Transcribed", JOB)
        tray.stop()
        self.assertEqual((tray.present, locked), (False, None), "no tray: closing the window quits")

    def test_the_build_carries_what_the_tray_needs(self):
        spec = importlib.util.spec_from_file_location("sedjem_build_tray", ROOT / "desktop" / "build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        windows, linux = build.tray_options("win32", ";"), build.tray_options("linux", ":")
        for opts in (windows, linux):
            pairs = list(zip(opts[::2], opts[1::2]))
            for module in ("app.background", "app.startup", "app.tray_linux", "app.tray_windows"):
                self.assertIn(("--hidden-import", module), pairs)
        ico = ROOT / "desktop" / "sedjem.ico"
        self.assertIn(("--add-data", f"{ico};desktop"), list(zip(windows[::2], windows[1::2])))
        self.assertTrue(ico.is_file(), "where app.desktop's tray_backend looks, in the build's own folder")
        self.assertNotIn("jeepney.io.blocking", windows)
        self.assertIn(("--hidden-import", "jeepney.io.blocking"), list(zip(linux[::2], linux[1::2])))
        self.assertFalse(any(o == "--add-data" for o in linux), "the Linux icon comes with app/static")
        source = (ROOT / "desktop" / "build.py").read_text(encoding="utf-8")
        self.assertIn("""f"{ROOT / 'app' / 'static'}{sep}app/static\"""", source)
        self.assertIn("    opts += tray_options(sys.platform, sep)\n", source)


class SelfTestTray(unittest.TestCase):
    """--self-test's tray check (app/selftest.py check_tray)."""

    def check(self, platform, loads=True, exists=False, present=True, frozen=False, icon=False):
        made = []

        class Icon(Tray):
            def start(self, *callbacks):
                made.append(self)
                return self

            def stop(self):
                self.present = False

        def load():
            if not loads:
                raise ImportError("No module named 'the library'")

        backend = selftest.importlib.import_module("app.tray_windows" if platform == "win32" else "app.tray_linux")
        results = {}
        with mock.patch.object(backend, "Tray", lambda file: Icon(present)), \
                mock.patch.object(selftest, "FROZEN", frozen), \
                mock.patch.object(backend, "load_clr", load, create=True), \
                mock.patch.object(backend, "tray_exists", lambda: exists, create=True), \
                mock.patch.object(selftest.importlib, "import_module", lambda name: load()):
            icons = selftest.check_tray(results, icon=icon, platform=platform)
            before = dict(results["tray"])
            selftest.remove_icons(results, icons)
        return before, results["tray"], made

    def test_linux_says_whether_a_tray_exists_and_none_is_no_failure(self):
        for exists in (False, True):
            before, after, made = self.check("linux", exists=exists)
            self.assertEqual(after, {"ok": True, "library": "jeepney", "loads": True, "icon_file": True, "tray": exists})
            self.assertEqual(made, [], "no icon without --window")

    def test_windows_always_has_a_tray(self):
        _, after, made = self.check("win32")
        self.assertEqual(after, {"ok": True, "library": "pythonnet", "loads": True, "icon_file": True, "tray": True})
        self.assertEqual(made, [])

    def test_a_build_must_carry_the_library_and_a_copy_from_source_may_lack_it(self):
        for platform in ("linux", "win32"):
            _, after, _ = self.check(platform, loads=False, exists=True)
            self.assertEqual((after["ok"], after["loads"], after["tray"]), (True, False, False), platform)
            self.assertIn("ImportError", after["error"])
            _, after, _ = self.check(platform, loads=False, frozen=True)
            self.assertIs(after["ok"], False, platform)

    def test_with_window_the_icon_is_made_and_removed(self):
        for platform in ("linux", "win32"):
            before, after, made = self.check(platform, exists=True, icon=True)
            self.assertEqual((before["icon"], before["ok"], len(made)), (True, True, 1), platform)
            self.assertNotIn("removed", before, "it stays while the window check runs")
            self.assertEqual((after["removed"], after["ok"]), (True, True))
        before, after, made = self.check("win32", icon=True, present=False)  # the icon didn't appear
        self.assertEqual((before["icon"], after["ok"]), (False, False))
        _, after, made = self.check("linux", exists=False, icon=True)
        self.assertEqual((made, after["ok"]), ([], True), "no tray on this desktop: nothing to make")

    def test_another_system_has_no_tray_icon(self):
        results = {}
        self.assertEqual(selftest.check_tray(results, icon=True, platform="darwin"), [])
        self.assertEqual((results["tray"]["ok"], results["tray"]["tray"]), (True, False))

    def test_it_runs_first_and_the_icon_goes_after_the_window_check(self):
        source = (ROOT / "app" / "selftest.py").read_text(encoding="utf-8")
        run = source[source.index("def run("):]
        order = [run.index(part) for part in ("check_tray(results, icon=window)", "check_server_and_job(",
                                              "remove_icons(results, icons)", "check_video(")]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
