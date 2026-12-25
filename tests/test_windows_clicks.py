"""The tray icon, its menu and the notifications of the installed Sedjem on a real Windows desktop, clicked with a real
mouse (docs/10-desktop.md). tests/test_tray_windows.py tests the same code without a desktop.

The Desktop build runs this with the installer it has just made, on GitHub's Windows 11 machine and on Windows Server,
which has Windows 11's taskbar (.github/workflows/desktop.yml, docs/agdr/AgDR-0036-*). It needs a computer nobody
works at: it installs Sedjem for the signed-in user, moves the mouse, turns "Do not disturb" off and closes other
programs' notifications. So it runs only where SEDJEM_CLICKS names the folder with the installer, and stops where
Sedjem has a data folder already. With SEDJEM_CLICKS_PICTURES set to a folder, the tests leave pictures of the screen
there: what they are about to click on, and how each test ended.

Run: python -m unittest tests.test_windows_clicks -v
Needs: Windows 11 in English, comtypes (.github/locks/clicks.txt)
"""
import ctypes
import json
import os
import struct
import subprocess
import sys
import threading
import time
import unittest
import urllib.parse
import urllib.request
import wave
import zlib
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SETUP = os.environ.get("SEDJEM_CLICKS")
PICTURES = os.environ.get("SEDJEM_CLICKS_PICTURES")
LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
PROGRAM = LOCAL / "Programs" / "Sedjem" / "Sedjem.exe"
DATA = LOCAL / "Sedjem"
SHORTCUT = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Sedjem.lnk"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"  # what starts at sign-in (app/startup.py)
NO_WINDOW = 0x08000000

TASKBAR, HIDDEN_ICONS = "Shell_TrayWnd", "TopLevelWindowForOverflowXamlIsland"
OTHER = "Another program"
# Another program: a window over the whole screen, as Sedjem has it when its user works in something else
OTHER_CODE = f"""
import tkinter
window = tkinter.Tk(); window.title({OTHER!r}); window.state("zoomed")
text = tkinter.Text(window); text.pack(fill="both", expand=True); text.focus_force(); window.mainloop()
"""


class Desktop:
    """The windows on the screen and the mouse, through Win32, and what is in the windows, through UI Automation, which
    reads the taskbar, the notifications and the menus the way a screen reader does."""

    def __init__(self):
        import comtypes
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient
        self.api, self.gone = UIAutomationClient, comtypes.COMError
        self.uia = comtypes.client.CreateObject(self.api.CUIAutomation, interface=self.api.IUIAutomation)
        self.user32, self.gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        handle, number = wintypes.HANDLE, ctypes.c_int
        for library, name, result, arguments in (
                (self.user32, "GetAncestor", handle, [handle, wintypes.UINT]),
                (self.user32, "WindowFromPoint", handle, [wintypes.POINT]),
                (self.user32, "SetForegroundWindow", number, [handle]),
                (self.user32, "SetProcessDpiAwarenessContext", number, [handle]),
                (self.user32, "GetDC", handle, [handle]),
                (self.gdi32, "CreateCompatibleDC", handle, [handle]),
                (self.gdi32, "CreateCompatibleBitmap", handle, [handle, number, number]),
                (self.gdi32, "SelectObject", handle, [handle, handle]),
                (self.gdi32, "BitBlt", number, [handle, *[number] * 4, handle, number, number, wintypes.DWORD]),
                (self.gdi32, "GetDIBits", number, [handle, handle, wintypes.UINT, wintypes.UINT, ctypes.c_char_p,
                                                   ctypes.c_char_p, wintypes.UINT])):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
        self.user32.SetProcessDpiAwarenessContext(-4)  # the mouse's points are then the same as UI Automation's

    def wait(self, look, seconds, every=0.1):
        """What look() returns as soon as that is true, or what it returned last. An element that goes away while it is
        read counts as not there yet."""
        end = time.monotonic() + seconds
        while True:
            try:
                found = look()
            except self.gone:
                found = None
            if found or time.monotonic() > end:
                return found
            time.sleep(every)

    def read(self, look):
        """What look() returns, whatever that is. It looks again when a window went away while it was read."""
        for _ in range(50):
            try:
                return look()
            except self.gone:
                time.sleep(0.1)
        return look()

    # ---- windows ----------------------------------------------------------------------------------
    def windows(self):
        """The windows that are shown, the one in front first."""
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(window, _):
            if self.user32.IsWindowVisible(wintypes.HWND(window)):
                found.append(window)
            return True
        self.user32.EnumWindows(each, 0)
        return found

    def title(self, window):
        text = ctypes.create_unicode_buffer(200)
        self.user32.GetWindowTextW(wintypes.HWND(window), text, 200)
        return text.value

    def box(self, window):
        r = wintypes.RECT()
        self.user32.GetWindowRect(wintypes.HWND(window), ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def at(self, x, y):
        return self.user32.GetAncestor(self.user32.WindowFromPoint(wintypes.POINT(x, y)), 2)

    def to_front(self, window):
        """Windows lets only the program do this that made the last input: here the mouse, moved by nothing."""
        self.user32.mouse_event(1, 0, 0, 0, 0)
        self.user32.SetForegroundWindow(window)

    def picture(self, path):
        """The screen as a PNG file."""
        width, height = self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)
        screen = self.user32.GetDC(None)
        copy, bitmap = self.gdi32.CreateCompatibleDC(screen), self.gdi32.CreateCompatibleBitmap(screen, width, height)
        before = self.gdi32.SelectObject(copy, bitmap)
        self.gdi32.BitBlt(copy, 0, 0, width, height, screen, 0, 0, 0x00CC0020)
        self.gdi32.SelectObject(copy, before)
        data = ctypes.create_string_buffer(width * height * 4)  # blue, green, red and nothing, from the top row down
        header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, *[0] * 6)
        self.gdi32.GetDIBits(copy, bitmap, 0, height, data, header, 0)
        colours = bytearray(width * height * 3)
        colours[0::3], colours[1::3], colours[2::3] = data.raw[2::4], data.raw[1::4], data.raw[0::4]
        rows = b"".join(b"\0" + colours[i:i + width * 3] for i in range(0, len(colours), width * 3))
        parts = ((b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(rows)),
                 (b"IEND", b""))
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(
            struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d)) for kind, d in parts))

    # ---- what is in them --------------------------------------------------------------------------
    def top(self, kind=None):
        """The top windows as elements, all or those of a window class."""
        return self.inside(self.uia.GetRootElement(), kind=kind, scope=self.api.TreeScope_Children)

    def inside(self, element, name=None, id=None, kind=None, scope=None):
        """The elements in one: all, those with a name, with an automation id, or of a window class. None has none."""
        if element is None:
            return []
        api, condition = self.api, self.uia.CreateTrueCondition()
        for wanted, what in ((name, api.UIA_NamePropertyId), (id, api.UIA_AutomationIdPropertyId),
                             (kind, api.UIA_ClassNamePropertyId)):
            if wanted is not None:
                condition = self.uia.CreatePropertyCondition(what, wanted)
        found = element.FindAll(scope or api.TreeScope_Descendants, condition)
        return [found.GetElement(i) for i in range(found.Length)]

    def is_on(self, element):
        """Whether a switch is on; None for an element that is no switch."""
        pattern = element.GetCurrentPattern(self.api.UIA_TogglePatternId)
        return bool(pattern.QueryInterface(self.api.IUIAutomationTogglePattern).CurrentToggleState) if pattern else None

    def turn(self, element):
        pattern = element.GetCurrentPattern(self.api.UIA_TogglePatternId)
        pattern.QueryInterface(self.api.IUIAutomationTogglePattern).Toggle()

    # ---- the mouse --------------------------------------------------------------------------------
    def click(self, x, y, right=False):
        self.user32.SetCursorPos(x, y)
        time.sleep(0.25)
        for event in ((8, 16) if right else (2, 4)):  # down, up
            self.user32.mouse_event(event, 0, 0, 0, 0)
            time.sleep(0.05)

    def middle(self, element):
        r = element.CurrentBoundingRectangle
        return (r.left + r.right) // 2, (r.top + r.bottom) // 2

    def click_on(self, element, right=False):
        self.click(*self.middle(element), right)

    def rests(self, element, window=None):
        """Whether an element has stopped moving and, with a window, whether its middle can be seen in that window."""
        place = self.middle(element)
        time.sleep(0.2)
        return self.middle(element) == place and window in (None, self.at(*place))

    # ---- Windows' own parts -----------------------------------------------------------------------
    def prepare(self):
        """A desktop like a user's: GitHub's machines have a small screen, Windows 11's first-start page over all of it,
        and "Do not disturb" on, as in the first hour of a new Windows."""
        mode = ctypes.create_string_buffer(220)  # DEVMODEW: its size, then which fields are set, the width, the height
        for at, value, kind in ((68, 220, "<H"), (72, 0x180000, "<I"), (172, 1920, "<I"), (176, 1080, "<I")):
            struct.pack_into(kind, mode, at, value)
        self.user32.ChangeDisplaySettingsW(mode, 0)
        ready = self.wait(lambda: self.clear() and self.inside(self.taskbar(), id="StartButton"), 90, every=1)
        assert ready, "no taskbar"
        page = self.settings("notifications")
        quiet = "SystemSettings_Notifications_QuietHours_MuteNotification_Enabled_ToggleSwitch"

        def off():
            for switch in self.inside(page, id=quiet):
                if self.is_on(switch):
                    self.turn(switch)
                return not self.is_on(switch)
        assert self.wait(off, 40, every=1), "Do not disturb stays on, or Windows' settings have no switch for it"

    def clear(self):
        """End what covers the desktop: Windows' first-start page, its settings where a test opened them, and a console
        of wsl.exe that was open before (.github/workflows/desktop.yml). True when none was there."""
        covers = {"WWAHost.exe": self.top("UserOOBEWindowClass"), "SystemSettings.exe": self.settings_window(),
                  "wsl.exe": [e for e in self.top("CASCADIA_HOSTING_WINDOW_CLASS") if "wsl.exe" in e.CurrentName]}
        for program in (name for name, shown in covers.items() if shown):
            subprocess.run(["taskkill", "/F", "/IM", program], capture_output=True, creationflags=NO_WINDOW)
        return not any(covers.values())

    def settings(self, page):
        """The window of Windows' settings, at a page."""
        os.startfile(f"ms-settings:{page}")
        window = self.wait(self.settings_window, 60)
        assert window, f"Windows' settings didn't open at {page}"
        return window[0]

    def settings_window(self):
        return [e for e in self.top("ApplicationFrameWindow") if e.CurrentName == "Settings"]

    def taskbar(self):
        return next(iter(self.top(TASKBAR)), None)

    def hidden_icons(self):
        return next((e for e in self.top(HIDDEN_ICONS) if not e.CurrentIsOffscreen), None)

    def icon(self):
        """Sedjem's icon, beside the clock or behind the arrow there, which a click opens first."""
        def shown():
            for place in (self.taskbar(), self.hidden_icons()):
                for e in self.inside(place, id="NotifyItemIcon"):
                    if e.CurrentName.startswith("Sedjem") and self.rests(e, place.CurrentNativeWindowHandle):
                        return e
        if not self.read(shown) and not self.read(self.hidden_icons):
            for arrow in self.read(lambda: self.inside(self.taskbar(), name="Show Hidden Icons")):
                self.click_on(arrow)
        return self.wait(shown, 4)

    def in_taskbar(self):
        """The buttons of Sedjem's windows in the taskbar."""
        return self.read(lambda: [e.CurrentName for e in self.inside(self.taskbar())
                                  if e.CurrentName.startswith("Sedjem") and e.CurrentAutomationId.startswith("Appid")])

    def notification(self, text, seconds=30):
        """The pop-up of Sedjem's notification with this text, once it shows. Those of other programs are closed
        meanwhile: Windows shows one at a time, and some stay until somebody closes them."""
        def look():
            for popup in self.top("Windows.UI.Core.CoreWindow"):
                words = [e.CurrentName for e in self.inside(popup)]
                if any(w.startswith("New notification from Sedjem,") for w in words) and text in words:
                    return popup if self.rests(popup) else None
                if any(w.startswith("New notification from ") for w in words):
                    for button in self.inside(popup, name="Dismiss this notification"):
                        self.click_on(button)
        return self.wait(look, seconds)


class Service(BaseHTTPRequestHandler):
    """Stands in for the hosted service that transcribes. It answers when `go` is set."""
    go = threading.Event()

    def log_message(self, *args):
        pass

    def reply(self, answer):
        body = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.go.wait(120)
        self.reply({"language_code": "eng", "text": "hello there", "words": [
            {"text": "hello", "start": 0.1, "end": 0.5, "type": "word", "speaker_id": "speaker_0"},
            {"text": " ", "start": 0.5, "end": 0.6, "type": "spacing", "speaker_id": "speaker_0"},
            {"text": "there", "start": 0.6, "end": 1.0, "type": "word", "speaker_id": "speaker_1"}]})

    def do_DELETE(self):
        self.reply({})


@unittest.skipUnless(SETUP, "needs a Windows desktop to click on: SEDJEM_CLICKS names the folder with the installer")
class TrayClicks(unittest.TestCase):
    """In the order of their names: the notice of the first close comes once, and the last test quits."""

    @classmethod
    def setUpClass(cls):
        cls.desktop = Desktop()
        try:
            cls.install_and_prepare()
        except Exception:
            cls.picture("0-the-start")
            raise

    @classmethod
    def install_and_prepare(cls):
        assert not DATA.exists(), f"{DATA} exists: this test is not for a computer where somebody uses Sedjem"
        installers = list(Path(SETUP).glob("Sedjem-*-setup.exe"))
        assert len(installers) == 1, f"one installer expected in {SETUP}, not {installers}"
        cls.desktop.prepare()
        subprocess.run([installers[0], "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/USAGECOUNTS=0"], check=True,
                       timeout=300)
        service = ThreadingHTTPServer(("127.0.0.1", 0), Service)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        cls.addClassCleanup(service.server_close)
        cls.addClassCleanup(service.shutdown)
        (DATA / "app_data").mkdir(parents=True)
        (DATA / "app_data" / "settings.json").write_text('{"update_check": false}')
        (DATA / "app_data" / "config.toml").write_text(
            f'[[models]]\nid = "elevenlabs"\nbase_url = "http://127.0.0.1:{service.server_address[1]}"\n')
        # for the Sedjem started here: the stand-in takes any key, and a test is never counted as a user
        for name, value in (("ELEVENLABS_API_KEY", "any"), ("SEDJEM_NO_USAGE", "1")):
            os.environ[name] = value
        cls.addClassCleanup(cls.end, "Sedjem.exe")
        other = subprocess.Popen([sys.executable, "-c", OTHER_CODE], creationflags=NO_WINDOW)
        cls.addClassCleanup(other.wait)
        cls.addClassCleanup(other.kill)
        assert cls.desktop.wait(lambda: cls.window(OTHER), 60), "the other program has no window"

    @classmethod
    def picture(cls, name):
        if PICTURES:
            Path(PICTURES).mkdir(parents=True, exist_ok=True)
            cls.desktop.picture(Path(PICTURES) / f"{name}.png")

    @staticmethod
    def end(program):
        subprocess.run(["taskkill", "/F", "/IM", program], capture_output=True, creationflags=NO_WINDOW)

    def setUp(self):
        Service.go.set()
        self.addCleanup(self.picture, self._testMethodName.removeprefix("test_"))
        self.assertTrue(self.desktop.wait(self.desktop.clear, 30), "something covers the desktop")
        if not self.running():
            os.startfile(SHORTCUT)
            self.assertTrue(self.desktop.wait(self.window, 120), "started from the Start menu, Sedjem shows no window")

    # ---- Sedjem and the other program -------------------------------------------------------------
    @staticmethod
    def running():
        """The processes of Sedjem.exe."""
        lines = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Sedjem.exe", "/FO", "CSV", "/NH"], capture_output=True,
                               text=True, creationflags=NO_WINDOW).stdout.splitlines()
        return [int(line.split('","')[1]) for line in lines if line.startswith('"Sedjem.exe"')]

    @classmethod
    def window(cls, title="Sedjem"):
        """Sedjem's window, or the other program's, while it is shown."""
        return next((w for w in cls.desktop.windows() if cls.desktop.title(w) == title), None)

    def in_front(self):
        """Which of the two is above the other: "Sedjem", "the other", or None while Sedjem has no window."""
        sedjem, other = self.window(), self.window(OTHER)
        first = next((w for w in self.desktop.windows() if w in (sedjem, other)), None)
        return None if sedjem is None else "Sedjem" if first == sedjem else "the other"

    def work_in_the_other(self):
        """A click into the other program, where nothing covers it."""
        other = self.window(OTHER)
        left, top, right, bottom = self.desktop.box(other)
        for part in (0.02, 0.98, 0.5):
            x, y = int(left + (right - left) * part), (top + bottom) // 2
            if self.desktop.at(x, y) == other:
                self.desktop.click(x, y)
                break
        else:
            self.desktop.to_front(other)
        self.desktop.wait(lambda: not self.desktop.hidden_icons(), 5)  # the click closes their box

    def close_window(self):
        """Close Sedjem's window with a click on its X, and go on working in the other program."""
        window = self.window()
        if window:
            def cross():
                if self.in_front() != "Sedjem":
                    self.desktop.to_front(window)
                top = self.desktop.box(window)[1]
                return next((e for e in self.desktop.inside(self.desktop.uia.ElementFromHandle(window), name="Close")
                             if e.CurrentBoundingRectangle.top - top < 40 and self.desktop.rests(e, window)), None)
            x = self.desktop.wait(cross, 15, every=0.5)
            self.assertTrue(x, "no X to click on")
            self.desktop.click_on(x)
            self.assertTrue(self.desktop.wait(lambda: not self.window(), 10), "a click on the X left the window open")
        self.work_in_the_other()

    def opens(self, what):
        """The click just made opened Sedjem's window above the other program."""
        self.assertTrue(self.desktop.wait(self.window, 15), f"{what} opened no window")
        self.assertTrue(self.desktop.wait(lambda: self.in_front() == "Sedjem", 5),
                        f"{what} opened the window behind the other program")

    def icon(self):
        icon = self.desktop.wait(self.desktop.icon, 20)
        self.assertTrue(icon, "no icon")
        return icon

    def menu(self):
        """A right click on the icon: the menu's lines by their names."""
        mine = self.running()
        self.desktop.click_on(self.icon(), right=True)

        def lines():
            tops = [w for w in self.desktop.top() if w.CurrentProcessId in mine]
            found = {n: [e for w in tops for e in self.desktop.inside(w, name=n)
                         if self.desktop.rests(e, w.CurrentNativeWindowHandle)] for n in ("Open Sedjem", "Quit")}
            return all(found.values()) and {n: elements[0] for n, elements in found.items()}
        menu = self.desktop.wait(lines, 10)
        self.assertTrue(menu, "a right click on the icon opened no menu with Open Sedjem and Quit")
        return menu

    def ask(self, method, path, body=None, audio=None):
        """Sedjem's own answer to a request, as its page asks."""
        folder = DATA / "app_data"
        request = urllib.request.Request(
            f"http://127.0.0.1:{(folder / 'port').read_text().strip()}{path}", method=method,
            data=audio if audio else json.dumps(body).encode() if body is not None else None,
            headers={"X-Sedjem": "1", "X-Sedjem-Token": (folder / "session.key").read_text().strip(),
                     "Content-Type": "audio/wav" if audio else "application/json"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.loads(answer.read() or b"null")

    def transcribe(self, name):
        """Start the transcription of three seconds of sound, and return its id."""
        with wave.open(str(DATA / "sound.wav"), "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(16000)
            sound.writeframes(b"".join(struct.pack("<h", 6000 * (1 if i // 40 % 2 else -1)) for i in range(48000)))
        job = f"/api/jobs?model=elevenlabs&speakers=auto&name={urllib.parse.quote(name)}.wav&confirm_upload=1"
        return self.ask("POST", job, audio=(DATA / "sound.wav").read_bytes())["id"]

    def status(self, job):
        return self.ask("GET", f"/api/jobs/{job}")["job"]["status"]

    # ---- the tests --------------------------------------------------------------------------------
    def test_1_the_first_close_is_explained(self):
        self.assertTrue(self.desktop.wait(self.desktop.in_taskbar, 15), "Sedjem's window has no button in the taskbar")
        self.close_window()
        notice = self.desktop.notification("Sedjem is still running")
        self.assertTrue(notice, "no notice after the first close")
        self.picture("1-the-notice")
        self.assertTrue(self.running(), "Sedjem ended with its window")
        self.assertFalse(self.desktop.in_taskbar(), "Sedjem is still in the taskbar")
        self.desktop.click_on(notice)
        self.opens("a click on the notice")

    def test_2_a_click_on_the_icon(self):
        self.close_window()
        icon = self.icon()
        self.picture("2-the-icon")
        self.desktop.click_on(icon)
        self.opens("a click on the icon")

    def test_3_open_in_the_menu(self):
        self.close_window()
        menu = self.menu()
        self.picture("3-the-menu")
        self.desktop.click_on(menu["Open Sedjem"])
        self.opens("Open Sedjem")

    def test_4_a_finished_transcription(self):
        self.close_window()
        job = self.transcribe("Lecture")
        popup = self.desktop.notification("Lecture")
        self.assertTrue(popup, f"no notification; the transcription is {self.status(job)}")
        self.picture("4-the-notification")
        self.desktop.click_on(popup)
        self.opens("a click on the notification")
        page = self.desktop.uia.ElementFromHandle(self.window())
        self.assertTrue(self.desktop.wait(lambda: self.desktop.inside(page, name="hello"), 20),
                        "the window doesn't show the transcription")  # which begins with this word
        self.work_in_the_other()
        self.assertTrue(self.desktop.wait(lambda: self.in_front() == "the other", 5),
                        "Sedjem's window stays above the others")

    def test_5_quit_asks_while_a_transcription_runs(self):
        Service.go.clear()
        self.close_window()
        job = self.transcribe("Long lecture")
        self.desktop.click_on(self.menu()["Quit"])
        self.opens("Quit")
        page = self.desktop.uia.ElementFromHandle(self.window())

        def question():
            return [e for e in self.desktop.inside(page, name="Cancel") if self.desktop.rests(e)]
        cancel = self.desktop.wait(question, 20)
        self.assertTrue(cancel, "Quit doesn't ask")
        self.picture("5-the-question")
        time.sleep(1)  # to read it: Chromium ignores a click within a double click's time after its question came up
        self.desktop.click_on(cancel[0])
        self.assertTrue(self.desktop.wait(lambda: not self.desktop.inside(page, name="Cancel"), 10),
                        "a click on Cancel left the question open")
        self.assertEqual(self.status(job), "running", "Cancel stopped the transcription")
        Service.go.set()
        self.assertTrue(self.desktop.wait(lambda: self.status(job) == "done", 30),
                        "the transcription doesn't finish after Cancel")

    def test_6_hidden_at_sign_in(self):
        import winreg
        self.ask("POST", "/api/settings", {"start_at_sign_in": True})
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            command = winreg.QueryValueEx(key, "Sedjem")[0]
        page = self.desktop.settings("startupapps")

        def switches():
            named = [e for e in self.desktop.inside(page) if e.CurrentName.startswith("Sedjem")]
            return [on for on in map(self.desktop.is_on, named) if on is not None]
        self.assertEqual(self.desktop.wait(switches, 30), [True],
                         "Windows' list of startup apps doesn't have Sedjem, or has it as off")
        self.picture("6-startup-apps")
        self.assertTrue(self.desktop.wait(self.desktop.clear, 30), "Windows' settings stay open")
        subprocess.run([PROGRAM, "--quit"], check=True, timeout=120)
        self.assertTrue(self.desktop.wait(lambda: not self.running(), 30), "Sedjem still runs after --quit")
        subprocess.run(f'cmd /c start "" {command}', check=True, creationflags=NO_WINDOW)
        self.assertTrue(self.desktop.wait(self.desktop.icon, 120), "started as at sign-in, Sedjem has no icon")
        self.assertFalse(self.desktop.wait(self.window, 5), "started as at sign-in, Sedjem opened its window")
        self.assertFalse(self.desktop.in_taskbar(), "started as at sign-in, Sedjem is in the taskbar")
        self.assertTrue(self.running(), "started as at sign-in, Sedjem ended again")

    def test_7_quit_in_the_menu(self):
        self.close_window()
        self.desktop.click_on(self.menu()["Quit"])
        self.assertTrue(self.desktop.wait(lambda: not self.running(), 60), "Sedjem still runs after Quit")
        self.assertFalse(self.desktop.icon(), "Sedjem's icon is still there after Quit")


if __name__ == "__main__":
    unittest.main()
