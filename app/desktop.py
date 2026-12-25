"""Sedjem as a desktop app: the same local server, shown in its own window.

The window, in order of preference:
  1. pywebview: a native window using the system's web engine (Edge WebView2 on Windows, WebKit on
     macOS, GTK WebKit or Qt on Linux), with native open/save dialogs
  2. a Chromium-family browser (Edge, Chrome, Chromium, Brave) in app mode: its own window with no
     tabs or address bar, and its own profile
  3. the default browser
  4. none: the server keeps running and the address is shown (--server asks for this directly)

The tray: every start with a window (not --server) also puts Sedjem's icon in the tray, with Open Sedjem and Quit in
its menu, where the system has a tray (Windows; on Linux KDE Plasma, and GNOME with the AppIndicator extension).
Closing the window (1 or 2) then hides it and Sedjem keeps running, so transcriptions go on, and a notification says
when one ends; Quit in the tray's menu and Settings → Quit quit. Without a tray, or with "Keep running when the
window is closed" off in Settings → Desktop, closing the window quits the app, as it always did. The rules are the
Controller's (app/background.py); the icon and the notifications are app/tray_windows.py and app/tray_linux.py; the
Window here is what the controller shows and hides.

  --hidden   start without a window, in the tray: what the start-up entry runs when the user signs in
             (app/startup.py). Without a tray within 30 seconds the window opens. When Sedjem already runs, nothing
             happens
  --quit     ask the copy that is running to quit, as Settings → Quit does, wait until it has stopped, and exit
             with 0 (also when none was running). The Windows installer runs it before it replaces or removes Sedjem

Started a second time, Sedjem asks the copy that is running to show its window (POST /api/show), and opens a window
of its own only when that copy can't: its window is a browser tab, or it runs with --server.

From source:   .venv/bin/python -m app.desktop        (Windows: .venv\\Scripts\\python -m app.desktop)
Desktop build: Sedjem / Sedjem.exe (see desktop/build.py)
"""
import argparse
import ctypes
import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import background, engines, exports, report, startup, updates
from .assistants import RECORDING_TYPES
from . import transcript as T
from . import session
from .session import Session
from . import history
from .config import FROZEN, ROOT, Config
from .server import NotLocal, make_server

WINDOWS = os.name == "nt"
SHOW_WAIT = 20  # seconds a request for the window waits for the main thread to make the native window
# A browser in app mode that ends within this many seconds may have handed its window to a browser that was already
# running (browser_on says whether one is); one that ends later was closed by the user
HANDED_OVER = 5
WM_CLASS = "Sedjem"  # the window class on Linux, which the desktop matches to sedjem.desktop for the icon
LAUNCHER = """[Desktop Entry]
Type=Application
Name=Sedjem
GenericName=Meeting transcription
Comment=Transcribe recordings with speaker labels, on this computer or with a hosted service
Exec={exec}
Icon={icon}
Terminal=false
Categories=AudioVideo;Audio;Office;
StartupNotify=true
StartupWMClass={wm_class}
"""


def app_icon():
    """The icon file for the window: an .ico on Windows (from source; the built .exe carries its own), else PNG."""
    ico = ROOT / "desktop" / "sedjem.ico"
    if os.name == "nt":
        return str(ico) if ico.exists() else None
    png = ROOT / "app" / "static" / "icon-512.png"
    return str(png) if png.exists() else None


def launch_command():
    """How the desktop menu should start the desktop app: the build itself, or Python from source."""
    if FROZEN:
        return f'"{sys.executable}"'
    return f"sh -c 'cd \"{ROOT}\" && exec \"{sys.executable}\" -m app.desktop'"


def install_launcher():
    """Linux: keep ~/.local/share/applications/sedjem.desktop current, so the application menu lists Sedjem
    and the taskbar shows its icon for the app's window. Returns the file, or None elsewhere."""
    if not sys.platform.startswith("linux"):
        return None
    apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications"
    dest = apps / "sedjem.desktop"
    text = LAUNCHER.format(exec=launch_command(), icon=app_icon() or "audio-x-generic", wm_class=WM_CLASS)
    try:
        old = apps / "tafrigh.desktop"  # the app was called Tafrigh before: drop its entry, if it is ours
        if old.is_file() and "StartupWMClass=Tafrigh" in old.read_text(encoding="utf-8", errors="replace"):
            old.unlink()
        if not dest.exists() or dest.read_text(encoding="utf-8") != text:
            apps.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
            if shutil.which("update-desktop-database"):
                subprocess.run(["update-desktop-database", str(apps)], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return dest

# The file picker's filter: the recordings the app takes (app/assistants.py RECORDING_TYPES), or any file
RECORDINGS = (f"Recordings ({';'.join('*' + t for t in RECORDING_TYPES)})", "All files (*.*)")


def running_port(cfg, preferred):
    """The port of this user's Sedjem already running on this data folder (then we just show it): the preferred one,
    or the one it noted in <storage>/port. It proves that it knows the secret (app/session.py), so a program that only
    took the port is never shown a window or sent the secret. None if none is running."""
    return session.running_port(cfg.storage, preferred)


def pick_port(preferred, wait=3.0):
    """The preferred port, or any free one if something else keeps it (0, the default: a new free one at each start,
    app/session.py). A Sedjem that was just closed can hold it for a moment, so it is tried again for up to `wait`
    seconds."""
    if not preferred:
        return 0
    deadline = time.monotonic() + wait
    while True:
        with socket.socket() as s:
            if os.name != "nt":  # as the server binds it: the closed app's lingering connections don't block it
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", preferred))
                return preferred
            except OSError:
                if time.monotonic() >= deadline:
                    break
        time.sleep(0.2)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Api:
    """Functions the page can call as window.pywebview.api.* (native window only).
    Attributes starting with _ are not exposed to the page."""

    def __init__(self, app):
        self._app, self._window = app, None

    def session(self):
        """The secret that lets this window's page into the server (app/session.py): the page keeps it in its
        sessionStorage and sends it as a header. It is never in an address or a command line."""
        return self._app.session.secret

    def _dialog(self, kind):
        import webview
        if hasattr(webview, "FileDialog"):  # pywebview 5+
            return getattr(webview.FileDialog, kind)
        return getattr(webview, f"{kind}_DIALOG")

    def pick_files(self):
        """Recordings picked here, one or several at once: their paths, or [] when none was picked. The page reads one
        in place as a file on its own, and several as a course (app/local.py)."""
        result = self._window.create_file_dialog(self._dialog("OPEN"), allow_multiple=True, file_types=RECORDINGS)
        return [str(p) for p in result if p] if isinstance(result, (list, tuple)) else [str(result)] if result else []

    def pick_folder(self):
        """A folder picked here: its path, or None. Settings → Assistants saves it with the other settings (the folders
        assistants may transcribe files from), and the new transcription page lists its recordings as a course
        (app/local.py)."""
        result = self._window.create_file_dialog(self._dialog("FOLDER"))
        folder = (result[0] if result else None) if isinstance(result, (list, tuple)) else result
        return str(folder) if folder else None

    def save_export(self, job_id, fmt, version=None):
        store = self._app.store
        job = store.get(job_id)
        if job is None or fmt not in T.EXPORTS:
            return None
        data = store.transcript(job_id)
        lines = data["lines"] if data else engines.partial_lines(store.dir(job_id))
        edited = bool(data and data.get("edited"))
        # named with the title it has now, as the page names it (app/exports.py stem); a lecture of a folder course
        # opens the dialog in the folder of its recording
        name = f"{exports.stem(job, tag='' if version is None else f'v{int(version)}')}.{fmt}"
        here = exports.folder_of([job])
        if version is not None:  # a version picked in History (0 is the model's output)
            found = history.at(store, job_id, int(version), self._app.cfg)
            if found is None:
                return None
            job, lines, edited = found
        result = self._window.create_file_dialog(self._dialog("SAVE"), save_filename=name, **self._start(here))
        path = result[0] if isinstance(result, (list, tuple)) else result
        if not path:
            return None
        details = report.details(job, lines, edited)  # as the browser download
        Path(path).write_text(T.EXPORTS[fmt][0](job, lines, details), encoding="utf-8")
        self._app.usage.exported(fmt)  # one more export of this format in the usage counts (app/usage.py)
        return str(path)

    @staticmethod
    def _start(folder):
        """The dialog's starting folder, when there is one: the folder of a folder course's recordings."""
        return {"directory": folder} if folder else {}

    def _chosen(self, ids, fmt):
        """The transcripts the Export dialog chose, with a transcript (app/exports.py), or [] for anything amiss."""
        if fmt not in T.EXPORTS or not isinstance(ids, list):
            return []
        try:
            return exports.chosen(self._app.store, [x for x in ids if isinstance(x, str)])
        except KeyError:
            return []

    def save_many(self, ids, fmt, combined=False):
        """The Export dialog's zip, or its one combined file, saved where the user picks here: the path, or None. The
        dialog opens in the folder of the recordings when the transcripts are lectures of one folder course."""
        jobs = self._chosen(ids, fmt)
        if not jobs:
            return None
        one = bool(combined) and fmt in exports.COMBINED
        name = f"{exports.name(jobs)}.{fmt if one else 'zip'}"
        result = self._window.create_file_dialog(self._dialog("SAVE"), save_filename=name,
                                                 **self._start(exports.folder_of([j for j, _ in jobs])))
        path = result[0] if isinstance(result, (list, tuple)) else result
        if not path:
            return None
        data = exports.combined(jobs, fmt).encode() if one else exports.zipped(exports.files(jobs, fmt))
        Path(path).write_bytes(data)
        self._app.usage.exported(fmt, len(jobs))
        return str(path)

    def export_folder(self, ids, fmt):
        """The transcripts chosen in the Export dialog, a file for each (app/exports.py), written into a folder picked
        here: {"folder", "count", "renamed"}, or None when none was picked or there is nothing to export. A file never
        replaces one that is already in the folder: its name gets -2, -3, and "renamed" counts those. The dialog opens
        in the folder of the recordings when the transcripts are lectures of one folder course. A folder course's
        files go flat into the folder picked, named like the recordings."""
        jobs = self._chosen(ids, fmt)
        if not jobs:
            return None
        result = self._window.create_file_dialog(self._dialog("FOLDER"),
                                                 **self._start(exports.folder_of([j for j, _ in jobs])))
        folder = result[0] if isinstance(result, (list, tuple)) else result
        if not folder:
            return None
        count, renamed = exports.write(folder, exports.files(jobs, fmt, beside=True))
        self._app.usage.exported(fmt, count)
        return {"folder": str(folder), "count": count, "renamed": renamed}

    def open_url(self, url):
        if isinstance(url, str) and url.startswith("https://"):
            webbrowser.open(url)

    def quit(self):
        self._app.quit()  # as Settings → Quit: with a tray, closing the window would only hide it


class SessionApi:
    """The bridge of a window that a second start opens on a copy that is already running: the secret, so that its
    page can be let in, and links. It has no pick_files, pick_folder or save_export, so the page uses the browser's
    ways."""

    def __init__(self, secret):
        self._secret, self._window = secret, None

    def session(self):
        return self._secret

    open_url = Api.open_url


def webview2_available():
    """Windows: whether the Edge WebView2 runtime (and .NET 4.6.2+) is installed. Without it pywebview
    quietly falls back to the Internet Explorer engine, which can't run this app. Elsewhere: True."""
    if os.name != "nt":
        return True
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full") as k:
            if winreg.QueryValueEx(k, "Release")[0] < 394802:
                return False
    except OSError:
        return False
    client = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"  # the WebView2 runtime
    for root, path in ((winreg.HKEY_CURRENT_USER, rf"SOFTWARE\{client}"),
                       (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{client}"),
                       (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{client}")):
        try:
            with winreg.OpenKey(root, path) as k:
                if str(winreg.QueryValueEx(k, "pv")[0]) not in ("", "0.0.0.0"):  # nosec B104  # a version number
                    return True
        except OSError:
            continue
    return False


def show_address(url, login):
    """No window of any kind could be opened: keep serving and say where (a windowed build has no console). The
    page is let in by opening login, <storage>/open-sedjem.html (app/session.py), which only this user can read."""
    text = (f"Sedjem is running at {url}\n\nOpen this file in a web browser: {login}\n"
            "It opens Sedjem and lets that browser in. To stop Sedjem, use Settings → Quit.")
    print(text, flush=True)
    if os.name == "nt" and getattr(sys, "frozen", False):
        ctypes.windll.user32.MessageBoxW(None, text, "Sedjem", 0x40)  # type: ignore[attr-defined]  # MB_ICONINFORMATION


def show_error(text):
    """Why the app can't start: on the console or in sedjem.log, and in a message box in the Windows build."""
    print(text, file=sys.stderr, flush=True)
    if os.name == "nt" and getattr(sys, "frozen", False):
        ctypes.windll.user32.MessageBoxW(None, text, "Sedjem", 0x10)  # type: ignore[attr-defined]  # MB_ICONERROR


def native_address(url):
    """The app's address for a native window: its page allows eval, which pywebview's bridge needs (app/server.py,
    NATIVE_POLICY). A browser gets the page without it."""
    page, hash_, route = url.partition("#")
    return f"{page}?window=native{hash_}{route}"


def native_window(url, app, title="Sedjem", secret=None, made=None):
    """Show the app in a pywebview window until it is closed. False if no GUI backend is available. Without app (a
    copy that is already running), secret is that copy's, so the window's page can still be let in. made(window) is
    called with the window before it shows (Window.made hooks its close there)."""
    try:
        import webview
    except ImportError:
        return False
    if not webview2_available():
        print("no WebView2 runtime; using a browser window", file=sys.stderr)
        return False
    api = Api(app) if app else SessionApi(secret) if secret else None
    window = webview.create_window(title, native_address(url), js_api=api, width=1280, height=860, min_size=(820, 560),
                                   text_select=True)
    if api:
        api._window = window
    if made:
        made(window)
    try:
        storage = str(app.cfg.storage / "webview") if app else None
        webview.start(private_mode=False, storage_path=storage, icon=app_icon())
    except Exception as e:  # e.g. Linux without GTK WebKit or Qt: fall back to a browser window
        print(f"no native window ({type(e).__name__}: {e}); using a browser window", file=sys.stderr)
        return False
    return True


def browser_candidates():
    names = ["msedge", "microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable",
             "chrome", "chromium", "chromium-browser", "brave-browser"]
    found = [shutil.which(n) for n in names]
    if os.name == "nt":
        for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA")):
            if base:
                found += [str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
                          str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")]
    elif sys.platform == "darwin":
        found += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    return [p for p in found if p and os.path.isfile(p)]


def app_mode_browser(url, profile, token=None):
    """A Chromium-family browser showing only the app (--app), or None if there is none. token: the activation token
    the tray gave with the user's click (Linux), which lets the new window come to the front."""
    # its own profile makes it a separate browser process, so --class names only this window (Linux). Only X11
    # honours --class: on Wayland the browser names the window after its address, the taskbar can't match it
    # to sedjem.desktop and shows the browser's icon, so there the window is drawn through XWayland.
    extra = [f"--class={WM_CLASS}"] if sys.platform.startswith("linux") else []
    if extra and os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
        extra.append("--ozone-platform=x11")
    # (Wayland reads the token from XDG_ACTIVATION_TOKEN, X11 from DESKTOP_STARTUP_ID)
    env = {**os.environ, "XDG_ACTIVATION_TOKEN": token, "DESKTOP_STARTUP_ID": token} if token else None
    for exe in browser_candidates():
        try:
            return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                                     "--no-default-browser-check", "--window-size=1280,860", *extra],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        except OSError:
            continue
    return None


def browser_on(profile):
    """The process id of the Chromium-family browser that runs on this profile now, as its lock there says: a link to
    <host>-<pid>. None when none runs, and 0 where that can't be told (Windows has another kind of lock). A lock can
    be old: of a browser that crashed, whose id another program has now, or of a computer that has this folder too.
    So the lock must have this computer's name, and the process must have been started on this profile."""
    if not sys.platform.startswith("linux"):
        return 0
    try:
        host, _, pid = os.readlink(Path(profile) / "SingletonLock").rpartition("-")
        if host != socket.gethostname():
            return None
        line = Path(f"/proc/{int(pid)}/cmdline").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return None
    except (OSError, ValueError):
        return 0
    # A running Chromium has put its arguments together with spaces there. So another option or the end must follow the
    # path, or the profile "x 2" would pass for "x"
    return int(pid) if os.fsencode(f" --user-data-dir={profile} --") in line.replace(b"\0", b" ") + b"--" else None


def end_browser(profile):
    """Ask the browser on this profile to end, and never another program. The handle keeps to one process, so the id
    can't pass to another one between the check and the signal."""
    pid = browser_on(profile)
    if not pid:
        return
    try:
        handle = os.pidfd_open(pid)
    except (AttributeError, OSError):  # it ended, or a system without handles
        return
    try:
        if browser_on(profile) == pid:
            signal.pidfd_send_signal(handle, signal.SIGTERM)
    except OSError:
        pass  # it ended
    finally:
        os.close(handle)


class NoTray:
    """The tray of a system whose tray Sedjem doesn't know (macOS): none exists, so closing the window quits."""
    present = False

    def start(self, *callbacks):
        return self

    def set_status(self, text):
        pass

    def notify(self, summary, body, key):
        pass

    def stop(self):
        pass


def tray_backend():
    """(this system's tray icon and notifications, what says whether the screen is locked or None): NotifyIcon on
    Windows (app/tray_windows.py), a StatusNotifierItem over D-Bus on Linux (app/tray_linux.py)."""
    if os.name == "nt":
        from . import tray_windows
        return tray_windows.Tray(ROOT / "desktop" / "sedjem.ico"), None
    if sys.platform.startswith("linux"):
        from . import tray_linux
        return tray_linux.Tray(ROOT / "app" / "static" / "icon-512.png"), tray_linux.screen_locked
    return NoTray(), None


class Ask:
    """A window that was asked for: at which transcription, whether above the windows of the other programs (not at a
    normal start, which may end while the user works in another one), and the answer once it is known."""

    def __init__(self, job=None, above=False):
        self.job, self.above, self.shown, self.done = job, above, False, threading.Event()

    def answer(self, shown):
        self.shown = bool(shown)
        self.done.set()


def above_others(view):
    """Windows: put the native window above those of the other programs. Windows brings a window to the front only for
    the program that got the click, and a click on a notification goes to Windows itself, so Sedjem's window would
    open behind the one in use. Any program may make its window topmost, and one that stops being topmost stays above
    the ordinary windows.

    Never through pywebview's on_top. It sets a property of the form, which waits for the window's thread, and
    pythonnet keeps Python's lock meanwhile: when that thread is about to run Python, both wait forever. A call
    through ctypes gives the lock up."""
    if not WINDOWS:
        return
    try:
        user32 = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
        user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *[ctypes.c_int] * 4, ctypes.c_uint]
        handle = view.native.Handle.ToInt64()
        for place in (-1, -2):  # HWND_TOPMOST, HWND_NOTOPMOST
            user32.SetWindowPos(handle, place, 0, 0, 0, 0, 0x13)  # keep the place, the size and the active window
    except Exception as e:  # noqa: BLE001 — the window shows all the same
        print(f"window: coming up failed ({type(e).__name__}: {e})", file=sys.stderr, flush=True)


class Window:
    """The desktop app's window, as the tray's controller uses it (app/background.py): show(job) opens one,
    activate(job) brings the one that is open to the front, each at a transcription when its id is given and each
    answering whether a window is in front now, and hide() takes it off the screen.

    The native window is made once, then hidden and shown. When it is about to close, it asks the controller
    (closing): False means that the window was hidden instead. pywebview runs on the main thread until its window
    closes, so run() waits there for the first window that is asked for, and show() on another thread hands its
    request over and waits for the answer.

    Without a native window, each show starts a browser in app mode on the login page (app/session.py). That
    browser's end is the close of its window. When it hands the window to a browser that was already running, or
    when only a tab of the default browser opened, Sedjem can't see the window: it counts as shown until Quit."""

    def __init__(self, app, url, tray=None, native=True):
        self.app, self.url, self.tray = app, url, tray
        self.port = app.server.server_address[1]
        self.profile = app.cfg.storage / "browser-profile"
        self.native = native           # the native window is still to be tried (False: --browser, or it failed)
        self.controller = None         # set by main() before anything is shown
        self.view = None               # the native window, once it is made
        self.minimised = False
        self.browser = None            # the browser in app mode whose end is the close of the window
        self.asks = queue.Queue()      # the windows asked for, for the main thread
        self.over = threading.Event()  # Sedjem quits

    # ---- what the controller calls ------------------------------------------------------------------
    def show(self, job=None):
        """Open the window, which is hidden or was never opened: whether one opened."""
        if self.view is not None:
            return self.front(job)
        if not self.native:
            return self.browser_window(job)
        ask = Ask(job, above=True)  # the native window is made on the main thread (run)
        self.asks.put(ask)
        ask.done.wait(SHOW_WAIT)
        return ask.shown

    def activate(self, job=None):
        """Bring the window that is open to the front: whether it is there now. A browser's window can't be
        brought there, so False, but a transcription that was asked for opens in one more window or tab."""
        if self.view is not None:
            return self.front(job)
        if job:
            return self.browser_window(job)
        return self.native  # the first native window is still being made: it comes to the front by itself

    def hide(self):
        if self.view is not None:
            self.view.hide()  # (a browser's window is gone already when its close is seen)

    def quit(self):
        """Sedjem quits: close the window, whatever its kind, and let run() return."""
        self.over.set()
        view, browser = self.view, self.browser
        if view is not None:
            view.destroy()  # comes back through closing, which the controller lets go on now
        if browser is not None and browser.poll() is None:
            # Brave is started by a script that waits for the browser, and ending the script alone leaves the window
            if browser_on(self.profile) != browser.pid:
                end_browser(self.profile)
            browser.terminate()

    # ---- the native window --------------------------------------------------------------------------
    def front(self, job=None):
        view = self.view
        view.show()
        if self.minimised or not WINDOWS:  # (on Windows this would also undo a maximised window)
            view.restore()
        above_others(view)
        if job and background.ID.fullmatch(job):
            view.evaluate_js(f"location.hash = {json.dumps('#/job/' + job)}")
        return True

    def made(self, view, ask):
        """The native window exists, and is not shown yet: hook its close, and answer once it shows."""
        self.view = view
        if WINDOWS:
            view.events.before_show += self.watch_form
        else:
            view.events.closing += self.closing
        view.events.minimized += self.was_minimised
        view.events.restored += self.was_restored
        view.events.maximized += self.was_restored
        view.events.shown += lambda: self.was_shown(ask)

    def closing(self):
        """pywebview's closing event (GTK, Qt, macOS): False cancels the close, and the window was hidden."""
        return self.controller.closing()

    def watch_form(self):
        """Windows: the form's own FormClosing event, which says why the form closes; pywebview's event doesn't.
        The form exists now, and this runs on its thread before it shows."""
        self.view.native.FormClosing += self.form_closing

    def form_closing(self, sender, args):
        """Windows: only the user's own close (the X, Alt+F4, and Quit, which closes the form) can hide the window
        instead. Windows shutting down or signing the user out must really close it, or it would wait for Sedjem."""
        try:
            user = args.CloseReason.ToString() == "UserClosing"
            if not self.controller.closing(user=user):
                args.Cancel = True
        except Exception as e:  # noqa: BLE001 — never into .NET, where it would end the window's thread
            print(f"window: closing failed ({type(e).__name__}: {e})", file=sys.stderr, flush=True)

    def was_minimised(self):
        self.minimised = True

    def was_restored(self):
        self.minimised = False

    def was_shown(self, ask):
        if ask.above:
            above_others(self.view)
        ask.answer(True)
        if self.over.is_set():  # Quit came while the window was being made
            self.view.destroy()

    # ---- a browser's window ---------------------------------------------------------------------------
    def browser_window(self, job=None):
        """A browser in app mode, or else a tab of the default browser, on the login page, which goes on to the
        transcription when one is given: whether one opened."""
        login = self.app.session.login_page(self.port, job=job)  # a browser is let in by this page, not by its address
        self.profile.mkdir(parents=True, exist_ok=True)
        token = getattr(self.tray, "activation_token", None)
        if token:
            self.tray.activation_token = None  # it is for one window
        browser = app_mode_browser(login.as_uri(), self.profile, token)
        if not browser:
            return bool(webbrowser.open(login.as_uri()))
        if self.browser is None or self.browser.poll() is not None:
            self.browser = browser
        threading.Thread(target=self.watch_browser, args=(browser,), daemon=True, name="sedjem-window").start()
        return True

    def watch_browser(self, browser):
        started = time.monotonic()
        browser.wait()
        if self.over.is_set():
            return  # Sedjem quits
        # It handed the window to a browser that was already running, or the user was quick to close it. Without a
        # tray a quick end never quits Sedjem, since a browser that couldn't start looks the same
        quick = time.monotonic() - started < HANDED_OVER
        if quick and (not self.controller.tray or browser_on(self.profile) is not None):
            return
        if self.controller.closing():  # the user closed the window, and nothing keeps Sedjem running
            self.over.set()

    # ---- the main thread ------------------------------------------------------------------------------
    def run(self, first=True):
        """On the main thread until Sedjem quits. first: open the window now (every start but one with --hidden);
        when nothing can show it, say where Sedjem is."""
        if first:
            self.asks.put(Ask())
        while not self.over.is_set():
            try:
                ask = self.asks.get(timeout=1)
            except queue.Empty:
                continue
            url = self.url + (f"#/job/{ask.job}" if ask.job and background.ID.fullmatch(ask.job) else "")
            if self.native and native_window(url, self.app, made=lambda view: self.made(view, ask)):
                return  # it ran until its window closed, which only happens when Sedjem quits
            self.native, self.view = False, None  # no native window here: a browser from now on
            ask.answer(self.browser_window(ask.job))
            if first:
                first = False
                if not ask.shown:
                    show_address(self.url, self.app.session.login_page(self.port))
                print(f"Sedjem is running at {self.url} (close with Settings → Quit or Ctrl+C)", flush=True)


def post(port, path, secret, body=None, timeout=10):
    """POST to this user's Sedjem on port, with its secret (app/session.py): its JSON answer, or None when it gave
    none. Never through a proxy and never on to where a redirect points (session.LOCAL). Callers send the secret
    only to a server that has proved it knows it (running_port, session.running)."""
    request = urllib.request.Request(
        f"http://127.0.0.1:{int(port)}{path}", data=json.dumps(body or {}).encode(), method="POST",
        headers={"Content-Type": "application/json", session.HEADER: secret, "X-Sedjem": "1"})
    try:
        with session.LOCAL.open(request, timeout=timeout) as r:
            found = json.load(r)
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def show_running(port, secret):
    """A second start: the copy that is running shows its own window, also one that was hidden in the tray
    (POST /api/show). False when it can't, and this start then opens a window itself: its window is a browser tab,
    which it can't see, it runs with --server, or it didn't answer."""
    if WINDOWS:
        try:  # Windows lets only the program the user just started hand over the right to come to the front
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # type: ignore[attr-defined]  # ASFW_ANY
        except (AttributeError, OSError):
            pass
    answer = post(port, "/api/show", secret, timeout=SHOW_WAIT + 10)
    return bool(answer and answer.get("shown") is True)


def quit_running(storage, wait=60.0):
    """--quit: ask the copy of Sedjem that runs on this data folder to quit, as Settings → Quit does, and wait until
    it has stopped. 0 once none runs, also when none did; 1 when it still answers after `wait` seconds. It reads the
    port and the secret that the copy noted (session.running) and writes nothing."""
    found = session.running(storage)
    if found is None:
        return 0
    port, secret = found
    post(port, "/api/quit", secret)
    theirs = Session(storage, secret)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not theirs.answers(port, timeout=1):
            time.sleep(2)  # the server stops a moment before its process ends, which the installer waits for
            return 0
        time.sleep(0.25)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sedjem", description="Sedjem: transcribe recordings with speaker labels.")
    ap.add_argument("--browser", action="store_true", help="use a browser window instead of the native one")
    ap.add_argument("--no-window", "--server", action="store_true",
                    help="only run the server (open the printed address in any browser)")
    ap.add_argument("--port", type=int, help="default: [server] port in app/config.toml, or any free port")
    ap.add_argument("--hidden", action="store_true",
                    help="start in the tray, without a window (what the start at sign-in runs)")
    ap.add_argument("--quit", action="store_true", help="ask the Sedjem that is running to quit, and wait for it")
    ap.add_argument("--self-test", action="store_true", help="check this installation and exit (see app/selftest.py)")
    ap.add_argument("--window", action="store_true", help="with --self-test: also open and close a window")
    ap.add_argument("--report", help="with --self-test: write the results as JSON to this file")
    ap.add_argument("--models", action="store_true",
                    help="with --self-test: also download whisper-medium (~820 MB) and transcribe a speech sample")
    ap.add_argument("--mcp", action="store_true",
                    help="answer an assistant (Claude, Cursor, VS Code) over MCP on stdin and stdout; see app/mcp.py")
    args = ap.parse_args(argv)
    if args.mcp:  # before anything prints or opens: stdout carries only the assistant's messages
        from .mcp import main as serve
        sys.exit(serve())
    if args.self_test:
        from .selftest import run
        sys.exit(run(window=args.window, report=args.report, models=args.models))
    if args.quit:  # before anything is written or started: only the copy that runs is asked
        sys.exit(quit_running(Config().storage))

    cfg = Config()
    cfg.apply_installer_choice()  # the usage counts' box of the Windows installer, once (desktop/installer.iss)
    install_launcher()
    if sys.stderr is None:  # a windowed build has no console: keep messages in a log file
        cfg.storage.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(cfg.storage / "sedjem.log", "a", encoding="utf-8", buffering=1)
    updates.restarted()  # started again by an update (app/updates.py): once the copy before has stopped
    preferred = args.port if args.port is not None else cfg.server["port"]  # 0: a new free port at each start
    running = running_port(cfg, preferred)
    if running:  # already running (e.g. started twice): just show it
        if args.hidden:  # a start at sign-in: Sedjem runs already, and nobody asked for its window
            return
        url = f"http://127.0.0.1:{running}/"
        theirs = Session(cfg.storage)  # the running copy's secret, in the same data folder (app/session.py)
        if show_running(running, theirs.secret):  # it showed its own window, also one hidden in the tray
            return
        if args.browser or not native_window(url, None, secret=theirs.secret):
            login = theirs.login_page(running)  # a browser tab is let in by this page, not by its address
            if not app_mode_browser(login.as_uri(), cfg.storage / "browser-profile") and not webbrowser.open(login.as_uri()):
                show_address(url, login)
        return

    try:
        server, app = make_server(cfg, port=pick_port(preferred))
    except NotLocal as e:  # [server] host would let other computers in
        show_error(str(e))
        sys.exit(1)
    app.desktop = True
    app.end_on_signal()  # a logout or a shutdown is a proper exit
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    threading.Thread(target=server.serve_forever, daemon=True, name="sedjem-server").start()
    app.updates.start()  # checks for updates in the background, if the user agreed to it
    app.usage.start()  # sends the anonymous usage counts, while they are allowed (app/usage.py)
    app.remote.start()  # runs jobs for other computers, if that is switched on (app/remote.py)
    app.mcp_http.start()  # assistants over HTTP, if that is switched on (app/mcp_http.py)
    stopped = threading.Event()  # make_server noted the port in <storage>/port, for a second start (app/session.py)
    controller = None
    try:
        if args.no_window:
            login = app.session.login_page(server.server_address[1])  # lets a browser tab in (app/session.py)
            print(f"Sedjem is running at {url} (stop with Settings → Quit or Ctrl+C)\n"
                  f"Open {login} in a web browser to use it from there.", flush=True)
            app.on_quit = stopped.set
            app.listen()  # no tray, so nothing else hears of the ends of jobs
            while not stopped.wait(1):
                pass
            return
        # The tray, with any kind of window (app/background.py): its controller decides what closing the window
        # does and which ends of a transcription give a notification, and the server reads it for the page
        tray, locked = tray_backend()
        window = Window(app, url, tray, native=not args.browser)

        def save(**values):
            with app.settings_lock:
                cfg.save_settings(**values)

        controller = window.controller = background.Controller(
            tray, window, settings=cfg.settings, save=save, jobs=lambda: app.store.list() + app.served.list(),
            ask_quit=app.ask_quit, on_quit=window.quit, locked=locked)
        app.background, app.startup = controller, startup.Entry()
        app.on_show, app.on_quit = controller.open, controller.quit
        if cfg.settings().get("start_at_sign_in") is True:
            app.startup.repair()  # the start-up entry follows Sedjem when its folder moved (app/startup.py)
        controller.start(hidden=args.hidden)  # the icon before the window: on Windows it sets up WinForms first
        # once the controller knows whether a window shows: a start at sign-in tells of a job that was given up
        app.listen(controller.job_ended)
        window.run(first=not args.hidden)
    except KeyboardInterrupt:
        pass
    finally:
        app.runner.shutdown()  # first: when Windows shuts down it can end the process before the rest is done
        if controller is not None:
            controller.stop()  # the icon goes with Sedjem
        app.remote.stop()
        app.mcp_http.stop()  # before the server: an update's new copy waits for that port, then takes this one again
        server.shutdown()
        app.session.stopped(server.server_address[1])  # before the port is free, when an update's new copy goes on
        server.server_close()


if __name__ == "__main__":
    main()
