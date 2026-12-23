"""The tray icon and the notifications on Windows: System.Windows.Forms.NotifyIcon through pythonnet.

The icon runs on its own STA thread with its own message loop (Application.Run), so it works before the window
exists and with every kind of window. Other threads never touch it: they put commands on a queue, and a WinForms
Timer on the icon's thread reads the queue. A notification is the icon's own balloon (ShowBalloonTip): Windows 10
and 11 show it as a banner, and a click on it reaches Sedjem only while the banner is on the screen.

pythonnet (clr) is imported only when the backend starts, so this module imports anywhere, Linux included.

The interface, the same as app/tray_linux.py:
  start(on_open, on_quit, on_click, on_change)  on_open(): a click on the icon or "Open Sedjem"; on_quit(): "Quit";
                                                on_click(key): a click on a notification; on_change(present)
  present                                       whether the icon is in the notification area
  set_status(text)                              the tooltip
  notify(summary, body, key)                    show a notification; a click on it gives key to on_click
  stop()                                        remove the icon and end the thread
The callbacks run on the icon's thread: they should return quickly.
"""
import os
import queue
import sys
import threading

OPEN_LABEL, QUIT_LABEL = "Open Sedjem", "Quit"
TOOLTIP_MAX = 63  # NotifyIcon.Text raises for a longer text on .NET Framework
BALLOON_TITLE_MAX, BALLOON_TEXT_MAX = 63, 255  # the sizes of the fields that Windows copies them into
BALLOON_MS = 10000  # Windows decides how long a banner shows; the value is only a hint


def warn(text):
    print(f"tray: {text}", file=sys.stderr, flush=True)


def units(text):
    """The length of text as .NET counts it: UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


def fit(text, limit):
    """text cut to at most limit UTF-16 code units, with "…" at the end when it was cut."""
    text = (text or "").strip()
    if units(text) <= limit:
        return text
    while units(text) > limit - 1:
        text = text[:-1]
    return text.rstrip() + "…"


def tooltip(text, title="Sedjem"):
    """The tooltip: the status text (a second line is allowed), or the app's name when it is empty."""
    return fit((text or "").strip() or title, TOOLTIP_MAX)


def balloon(summary, body, title="Sedjem"):
    """(title, text) for ShowBalloonTip, which refuses an empty text."""
    summary, body = (summary or "").strip(), (body or "").strip()
    if not body:
        summary, body = title, summary or title
    return fit(summary, BALLOON_TITLE_MAX), fit(body, BALLOON_TEXT_MAX)


def load_clr():
    """pythonnet, loaded as pywebview loads it: .NET Framework, else .NET (Core)."""
    try:
        import clr
    except Exception:
        os.environ["PYTHONNET_RUNTIME"] = "coreclr"
        import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    return clr


def prepare_winforms(forms):
    """Set up WinForms before the icon exists. pywebview's setup_app() calls SetCompatibleTextRenderingDefault,
    which raises once a window of the process exists, and the icon has one. Calling it first, through pywebview's own
    guard, makes pywebview's later call do nothing. Without pywebview, only the visual styles are turned on."""
    try:
        from webview.platforms.winforms import setup_app
    except Exception:
        forms.Application.EnableVisualStyles()
        return
    setup_app()


class Tray:
    """The tray icon, its menu and the notifications. icon: the path of an .ico file (desktop/sedjem.ico)."""

    def __init__(self, icon, title="Sedjem"):
        self.icon, self.title = str(icon), title
        self.present = False
        self._status = ""
        self._key = None  # the key of the last notification (None is a key too): a click on the banner gives it
        self._shown = False  # whether a notification has been shown
        self._commands = queue.Queue()
        self._ready, self._ended = threading.Event(), threading.Event()
        self._ident = None  # the icon thread's id
        self._forms = self._notify_icon = None
        self._on_open = self._on_quit = self._on_click = self._on_change = None

    # ---- the interface ------------------------------------------------------------------------------------------
    def start(self, on_open=None, on_quit=None, on_click=None, on_change=None, wait=10.0):
        """Start the icon's thread, and wait up to `wait` seconds for the icon. on_change is called each time
        `present` changes, the first time included."""
        nothing = lambda *args: None  # noqa: E731
        self._on_open, self._on_quit = on_open or nothing, on_quit or nothing
        self._on_click, self._on_change = on_click or nothing, on_change or nothing
        try:
            load_clr()
            from System.Threading import ApartmentState, Thread, ThreadStart
            thread = Thread(ThreadStart(self._run))
            thread.IsBackground = True  # never keeps the process alive
            thread.SetApartmentState(ApartmentState.STA)  # WinForms needs a single-threaded apartment
            thread.Start()
        except Exception as e:  # no pythonnet or no .NET: no tray
            warn(f"no tray ({type(e).__name__}: {e})")
            self._ended.set()
            return self
        self._ready.wait(wait)
        return self

    def set_status(self, text):
        """The tooltip's text, cut to 63 characters. "" shows the app's name."""
        self._status = text or ""
        self._commands.put(("status", self._status))

    def notify(self, summary, body, key):
        """Show a notification as a banner. summary and body are plain text. A click on it, while it shows, calls
        on_click(key), with key as it was given (None too)."""
        self._commands.put(("notify", (key, *balloon(summary, body, self.title))))

    def stop(self, wait=5.0):
        """Remove the icon and end the thread. Safe to call more than once, and from a callback."""
        self._commands.put(("stop", None))
        if self._ident is not None and self._ident != threading.get_ident():
            self._ended.wait(wait)

    # ---- the icon's thread ----------------------------------------------------------------------------------------
    def _run(self):
        self._ident = threading.get_ident()
        try:
            parts = self._create()
        except Exception as e:
            warn(f"no tray icon ({type(e).__name__}: {e})")
            self._ready.set()
            self._ended.set()
            return
        try:
            self._set_present(True)
            self._ready.set()
            self._forms.Application.Run()  # until Application.ExitThread() on this thread
        except Exception as e:
            warn(f"the tray icon stopped ({type(e).__name__}: {e})")
        finally:
            self.present = False
            icon, menu, timer = parts
            for step in (timer.Stop, lambda: setattr(icon, "Visible", False), icon.Dispose, menu.Dispose,
                         timer.Dispose):
                try:
                    step()
                except Exception:
                    pass
            self._ready.set()
            self._ended.set()

    def _create(self):
        import System.Windows.Forms as Forms
        from System.Drawing import Font, FontStyle, Icon, SystemIcons
        self._forms = Forms
        prepare_winforms(Forms)
        icon = Forms.NotifyIcon()
        try:
            icon.Icon = Icon(self.icon, Forms.SystemInformation.SmallIconSize)  # the .ico has sizes 16 to 256
        except Exception as e:
            warn(f"no icon file ({type(e).__name__}: {e})")
            icon.Icon = SystemIcons.Application
        icon.Text = tooltip(self._status, self.title)
        menu = Forms.ContextMenuStrip()
        open_item = Forms.ToolStripMenuItem(OPEN_LABEL)
        open_item.Font = Font(open_item.Font, FontStyle.Bold)  # bold: what a click on the icon does
        open_item.Click += self._open_clicked
        quit_item = Forms.ToolStripMenuItem(QUIT_LABEL)
        quit_item.Click += self._quit_clicked
        menu.Items.Add(open_item)
        menu.Items.Add(Forms.ToolStripSeparator())
        menu.Items.Add(quit_item)
        icon.ContextMenuStrip = menu  # a right click shows it
        icon.MouseClick += self._icon_clicked
        icon.BalloonTipClicked += self._balloon_clicked
        timer = Forms.Timer()
        timer.Interval = 100
        timer.Tick += self._tick
        timer.Start()
        icon.Visible = True
        self._notify_icon = icon
        return icon, menu, timer

    def _set_present(self, value):
        if value != self.present:
            self.present = value
            self._callback(self._on_change, value)

    def _callback(self, fn, *args):
        """Run a callback. An exception must not reach .NET, where it would stop the message loop."""
        try:
            fn(*args)
        except Exception as e:
            warn(f"a callback failed ({type(e).__name__}: {e})")

    # Event handlers: .NET calls them on the icon's thread with (sender, event arguments)
    def _icon_clicked(self, sender, args):
        try:
            left = args.Button == self._forms.MouseButtons.Left
        except Exception:
            return
        if left:  # also the first click of a double click
            self._callback(self._on_open)

    def _open_clicked(self, sender, args):
        self._callback(self._on_open)

    def _quit_clicked(self, sender, args):
        self._callback(self._on_quit)

    def _balloon_clicked(self, sender, args):
        if self._shown:
            self._callback(self._on_click, self._key)

    def _tick(self, sender, args):
        while True:
            try:
                command, value = self._commands.get_nowait()
            except queue.Empty:
                return
            try:
                self._do(command, value)
            except Exception as e:
                warn(f"tray command {command} failed ({type(e).__name__}: {e})")

    def _do(self, command, value):
        icon = self._notify_icon
        if command == "status":
            icon.Text = tooltip(value, self.title)
        elif command == "notify":
            self._key, icon.BalloonTipTitle, icon.BalloonTipText = value
            self._shown = True
            icon.ShowBalloonTip(BALLOON_MS)
        elif command == "call":  # the tests run code on this thread
            value()
        elif command == "stop":
            icon.Visible = False  # at once, or a dead icon can stay beside the clock
            self._forms.Application.ExitThread()
