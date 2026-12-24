"""The desktop app in the tray: what the window's X does, when the window opens again, which ends of a transcription
give a notification, and the texts of the icon and the notifications.

The Controller holds the state and decides. It makes no system call itself: the tray icon and the notifications
are a backend (app/tray_windows.py, app/tray_linux.py), the window is an adapter of the desktop app
(app/desktop.py), and the settings, the jobs and the clock are given to it, so the tests run it with stand-ins.

State: the window is NONE (never opened, after a start with --hidden), SHOWN or HIDDEN; a tray exists or not; and
once Sedjem quits, nothing is hidden or shown any more.

  the user closes the window   with a tray, and "Keep running when the window is closed" on: the window is hidden, and
                               the first time a notice says that Sedjem still runs and how to quit it. Else Sedjem
                               quits, as it always did: nothing is left running out of sight
  open                         a click on the icon, Open Sedjem, a second start (POST /api/show) or a click on a
                               notification, which opens that transcription. The icon and Open Sedjem open one more
                               when a window is open that Sedjem can't bring to the front (a browser's)
  Quit in the tray's menu      quits at once when nothing runs. While transcriptions run, the window opens and its page
                               asks first, as Settings → Quit does (app/server.py, App.ask_quit)
  no tray, window not shown    after a start with --hidden the window opens when no tray came within 30 seconds; when
                               the tray goes away later (GNOME takes it away while the screen is locked), the icon
                               comes back with it, and after 2 minutes without one, the screen not locked, the window
                               opens
  a transcription ends         a notification, while the window is not shown and notifications are on: finished,
                               failed and cancelled, also for a job run here for another computer, never for one an
                               assistant started. A course gives one, 2 seconds after its last lecture ended, and its
                               click opens the course's first lecture. A minimised window counts as shown

The backend: start(on_open, on_quit, on_click, on_change), present (whether a tray exists now), set_status(text) (the
icon's tooltip), notify(summary, body, key) (key comes back in on_click) and stop(). A backend that fails counts as
no tray, and never stops the app.

The window: show(job=None) opens it when it is hidden or was never opened, activate(job=None) brings it to the front
when it is shown, each at that transcription when one is given and each returning whether a window is in front now
(False for a browser tab, which Sedjem can't see), and hide().
"""
import re
import sys
import threading
import time

NONE, SHOWN, HIDDEN = "none", "shown", "hidden"  # the window
RUNNING, WAITING = ("running",), ("preparing", "queued")  # a job's status (app/jobs.py ACTIVE), as the icon counts it
START_WAIT = 30    # seconds a start with --hidden waits for a tray before it opens the window
GONE_WAIT = 120    # seconds without a tray, the window not shown, before the window opens
BUSY_EVERY = 3     # seconds between two looks at the jobs for the icon's text, while some run
IDLE_EVERY = 20    # and while none does
JUST_OPENED = 5    # seconds after a window opened in which a click on the icon opens no other: a browser is slow to show
COURSE_WAIT = 2    # seconds after a lecture's end before its course is told of: two can end at the same moment
NAME = "Sedjem"    # the icon's text while nothing runs
TIP_LIMIT = 63     # NotifyIcon.Text on .NET Framework takes no more, and raises on a longer text
TITLE_LIMIT = 63   # a notification's title on Windows
BODY_LIMIT = 200   # what Microsoft recommends for a notification's text
REASON_LIMIT = 120
ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")  # a transcription's id (app/jobs.py)

NOTICE_TITLE = "Sedjem is still running"
NOTICE = {"windows": "Transcriptions keep going. Its icon is beside the clock, or under ^. Right-click it to quit.",
          "linux": "Transcriptions keep going. Click its icon in the top bar to open Sedjem or quit."}
# Why a transcription failed, when its own error can't be shown: by where it stopped (app/jobs.py Runner.ended)
STOPPED = {"read": "the recording couldn't be read", "download": "the download didn't work",
           "model": "the model stopped with an error", "hosted": "the service returned no transcript"}
# What an error text must not have to be shown in a notification, which can show on a lock screen: a path or an
# address (a slash, a backslash, ~), an e-mail address, the name of a file or a host (x.m4a, x.3gp, example.com), an
# IP address, a host with its port (localhost:8080; a time such as 12:30 is none), or what could be a key (a long run
# of letters and digits)
UNSAFE = re.compile(r"[/\\~@]|\S\.(?:[A-Za-z][A-Za-z0-9]+|3[Gg][Pp2])\b|\d+\.\d+\.\d+\.\d+|::|(?:[0-9A-Fa-f]{1,4}:){3}"
                    r"|[^\W\d][\w-]*:\d+\b|[A-Za-z0-9_+=-]{32,}")
# Control characters and halves of a pair: a text with a NUL makes the bus close the connection
UNPRINTED = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
KEY_LIKE = re.compile(r"[A-Za-z0-9_+=-]{16,}")


# ---- texts ----------------------------------------------------------------------------------------

def units(text):
    """The length of text as Windows counts it: in UTF-16 units (an emoji is two)."""
    return len(text.encode("utf-16-le")) // 2


def clip(text, limit):
    """text in at most `limit` UTF-16 units, with … at the end of one that was cut."""
    text = " ".join(UNPRINTED.sub(" ", str(text)).split())
    if units(text) <= limit:
        return text
    out, used = [], 1  # (the …)
    for ch in text:
        used += units(ch)
        if used > limit:
            break
        out.append(ch)
    return "".join(out).rstrip() + "…"


def counts(jobs):
    """(running, waiting) of a list of jobs: the ones a model works on now, and the ones before that."""
    status = [j.get("status") for j in jobs if isinstance(j, dict)]
    return sum(s in RUNNING for s in status), sum(s in WAITING for s in status)


def status_text(running, waiting):
    """The icon's tooltip: Sedjem, and while transcriptions run or wait, how many, counted apart. The Linux menu's
    status line is the same text."""
    if running and waiting:
        text = f"{NAME}\n{running} transcribing, {waiting} waiting"
    elif running:
        text = f"{NAME} — {running} transcribing"
    elif waiting:
        text = f"{NAME} — {waiting} waiting"
    else:
        text = NAME
    return text if units(text) <= TIP_LIMIT else NAME


def title_of(job):
    """A notification's title: the transcription's title, never its file's name or path."""
    return clip(job.get("title") or "Untitled", TITLE_LIMIT) or "Untitled"


def length_text(seconds):
    """A recording's length in words: under 1 min, 48 min, 1 h 05 min; None when it isn't known."""
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds <= 0:
        return None
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under 1 min"
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes % 60 else f"{minutes // 60} h"


def speakers_text(lines):
    """3 speakers, from a transcript's lines; None without speaker labels."""
    n = len({x.get("speaker") for x in lines or [] if isinstance(x, dict)} - {None, ""})
    return f"{n} speaker{'' if n == 1 else 's'}" if n else None


def finished_text(job, lines=None):
    """(summary, body) for a transcription that finished: its title, then its length and how many speakers."""
    parts = ["Transcribed", length_text(job.get("audio_s")), speakers_text(lines)]
    return title_of(job), " · ".join(p for p in parts if p)


def reason(job, stage=None):
    """Why a transcription failed, in a few words: the first line of its error when that has no path, address or
    key in it and is short, else what went wrong by where it stopped. None when neither is known."""
    error = str(job.get("error") or "").strip().splitlines()
    first = " ".join(error[0].split()) if error else ""
    keyish = any(re.search(r"\d", m) and re.search(r"[A-Za-z]", m) for m in KEY_LIKE.findall(first))
    if first and not UNSAFE.search(first) and not keyish and len(first) <= REASON_LIMIT:
        return first
    return STOPPED.get(stage)


def failed_text(job, stage=None):
    """(summary, body) for a transcription that failed: its title, then a short reason."""
    why = reason(job, stage)
    if not why:
        return title_of(job), "Failed"
    return title_of(job), clip(f"Failed: {why}{'.' if why[-1].isalnum() else ''}", BODY_LIMIT)


def cancelled_text(job):
    return title_of(job), "Cancelled"


def course_text(title, done, failed=0, cancelled=0):
    """(summary, body) for a course whose last lecture ended: its title, then how its lectures went."""
    body = f"Course finished · {done} lecture{'' if done == 1 else 's'} transcribed"
    if failed:
        body += f", {failed} failed"
    if cancelled:
        body += f", {cancelled} cancelled"
    return clip(title or "Course", TITLE_LIMIT) or "Course", body


def notice_text(system):
    """(summary, body) of the notice at the first close: Sedjem still runs, where its icon is and how to quit."""
    return NOTICE_TITLE, NOTICE["windows" if system == "windows" else "linux"]


def first_lecture(lectures):
    """The first lecture of a course among its transcriptions: the lowest number, and of two with the same number
    (a lecture run again) the older one."""
    def order(j):
        index = (j.get("course") or {}).get("index")
        number = index if isinstance(index, (int, float)) and not isinstance(index, bool) else float("inf")
        return number, str(j.get("created") or ""), str(j.get("id") or "")
    return min(lectures, key=order)


# ---- the controller -------------------------------------------------------------------------------

def _timer(seconds, fn):
    t = threading.Timer(seconds, fn)
    t.daemon = True
    t.start()
    return t


class Controller:
    """The state of the window and the tray, and what follows from each event (this module's opening comment).

    backend, window: see the opening comment. settings(): the settings now, as a dict. save(**values): saves
    settings. jobs(): the library's jobs and those run for other computers. ask_quit(): has the page ask whether to
    quit. on_quit(): ends the app (closes the window, stops the server). locked(): whether the screen is locked.
    timer(seconds, fn): calls fn after that long, and can be cancelled. system: "windows" or "linux", for the wording
    of the first notice."""

    def __init__(self, backend, window, *, settings, save, jobs, ask_quit, on_quit, locked=None, timer=None,
                 system=None):
        self.backend, self.window = backend, window
        self.settings, self.save, self.jobs = settings, save, jobs
        self.ask_quit, self.on_quit = ask_quit, on_quit
        self.locked = locked or (lambda: False)
        self.timer = timer or _timer
        self.system = system or ("windows" if sys.platform == "win32" else "linux")
        self.lock = threading.RLock()     # the state below; never held while the backend or the window is called
        self.opening = threading.Lock()   # one open at a time, so that two clicks never make two windows
        self.state = SHOWN
        self.opened = 0.0        # when the newest window opened (time.monotonic)
        self.quitting = False
        self.failed = False      # the backend failed to start: as no tray
        self.stopped = False
        self.status = None       # the text the icon has now
        self.timers = {}         # name -> a timer that waits
        self.courses = {}        # course id -> {job id: (outcome, its own notification)} of its lectures that ended

    # ---- small helpers ----------------------------------------------------------------------------
    @property
    def tray(self):
        """Whether a tray exists now."""
        if self.failed or self.stopped:
            return False
        try:
            return bool(self.backend.present)
        except Exception:  # noqa: BLE001 — a backend that fails counts as no tray
            return False

    def report(self, what, e):
        print(f"tray: {what} failed ({type(e).__name__}: {e})", file=sys.stderr, flush=True)

    def after(self, name, seconds, fn):
        """Call fn after `seconds`, in place of a call of the same name that still waits."""
        with self.lock:
            old = self.timers.pop(name, None)
            if old is not None:
                old.cancel()
            if not self.stopped:
                self.timers[name] = self.timer(seconds, fn)

    def cancel(self, name):
        with self.lock:
            old = self.timers.pop(name, None)
        if old is not None:
            old.cancel()

    def setting(self, key, default):
        try:
            value = self.settings().get(key)
        except Exception:  # noqa: BLE001 — a settings file that can't be read: the default
            return default
        return value if isinstance(value, bool) else default

    def library(self):
        """The jobs, those run for other computers too (they have "served"): quitting stops them as well."""
        try:
            return [j for j in self.jobs() if isinstance(j, dict)]
        except Exception as e:  # noqa: BLE001
            self.report("reading the jobs", e)
            return []

    def notify(self, summary, body, key=None):
        """Show a notification; False when the backend couldn't."""
        try:
            self.backend.notify(summary, body, key)
            return True
        except Exception as e:  # noqa: BLE001
            self.report("a notification", e)
            return False

    # ---- start and stop ---------------------------------------------------------------------------
    def start(self, hidden=False):
        """Start the tray. hidden: started with --hidden, so no window opens while a tray exists; without one
        within START_WAIT seconds, the window opens. Else the desktop app opens its window itself, as always."""
        with self.lock:
            self.state = NONE if hidden else SHOWN
            self.opened = time.monotonic()
        try:
            self.backend.start(self.open_asked, self.quit_asked, self.clicked, self.tray_changed)
        except Exception as e:  # noqa: BLE001
            self.failed = True
            self.report("the tray icon", e)
        self.refresh()
        self.watch(START_WAIT, check_lock=False)

    def stop(self):
        """Take the icon away and stop waiting for anything. Safe to call twice."""
        with self.lock:
            if self.stopped:
                return
            self.stopped = True
            timers, self.timers = list(self.timers.values()), {}
        for t in timers:
            t.cancel()
        try:
            self.backend.stop()
        except Exception as e:  # noqa: BLE001
            self.report("removing the tray icon", e)

    def quit(self):
        """Quit Sedjem: from the tray's menu with nothing running, Settings → Quit, --quit or an update. Quitting is
        set before anything closes, because closing the window comes back through closing()."""
        with self.lock:
            if self.quitting:
                return
            self.quitting = True
        self.stop()
        try:
            self.on_quit()
        except Exception as e:  # noqa: BLE001
            self.report("quitting", e)

    # ---- the window -------------------------------------------------------------------------------
    def closing(self, user=True):
        """The window is closing. Returns True when the close goes on and Sedjem quits, and False when the window
        was hidden instead and Sedjem keeps running in the tray. user: False when the system closes it (Windows
        shutting down), which always goes on. Nothing changes here then: another program can still stop the shutdown,
        and the window, the icon and Quit must go on working. When it isn't stopped, the app ends as its window does."""
        if not user:
            return True
        stays = self.tray and self.setting("close_to_tray", True)
        with self.lock:
            keep = stays and not self.quitting
            if keep:
                self.state = HIDDEN
            else:
                self.quitting = True
        if not keep:
            self.stop()
            return True
        try:
            self.window.hide()
        except Exception as e:  # noqa: BLE001
            self.report("hiding the window", e)
        if not self.setting("tray_notice_shown", False) and self.notify(*notice_text(self.system)):
            try:  # once, also with notifications off: it is about the app, not about a transcription
                self.save(tray_notice_shown=True)
            except Exception as e:  # noqa: BLE001
                self.report("saving the settings", e)
        self.refresh()
        self.watch()
        return False

    def open(self, job=None, another=False):
        """Show the window, at a transcription when its id is given: True when a window is in front now. another:
        open one also when Sedjem counts its window as shown."""
        job = job if isinstance(job, str) and ID.fullmatch(job) else None
        with self.opening:
            with self.lock:
                if self.quitting:
                    return False
                was = self.state
            try:
                front = was == SHOWN and not another
                done = bool(self.window.activate(job) if front else self.window.show(job))
            except Exception as e:  # noqa: BLE001
                self.report("opening the window", e)
                done = False
            if done:
                with self.lock:
                    if not self.quitting:
                        self.state = SHOWN
                        if not front:
                            self.opened = time.monotonic()
        self.watch()
        return done

    def open_asked(self):
        """A click on the icon, or Open Sedjem. When the window that is open can't be brought to the front (a browser's),
        one more opens, since a click that does nothing looks broken. Not when one has only just opened: a double
        click gives two clicks on some trays, and an impatient user clicks again."""
        if self.open():
            return True
        with self.lock:
            if self.state != SHOWN or time.monotonic() - self.opened < JUST_OPENED:
                return False
        return self.open(another=True)

    def clicked(self, key=None):
        """A click on a notification: its transcription opens, or just the window for one without."""
        return self.open(key)

    def quit_asked(self):
        """Quit in the tray's menu. With nothing running, quit at once. While transcriptions run, the page asks
        first: the window opens for that, one more when Sedjem can't see the one that is open (a browser tab).
        When no window can open at all, quit, since nothing else could."""
        if any(counts(self.library())):
            self.ask_quit()
            if self.open() or self.open(another=True):
                return
        # not on the thread that called: it is the backend's own, which quitting ends
        self.after("quit", 0, self.quit)

    # ---- the tray ---------------------------------------------------------------------------------
    def tray_changed(self, present=None):
        """A tray appeared or went away (the backend puts the icon back by itself)."""
        self.watch()
        self.refresh(force=True)  # a new icon has no text yet

    def watch(self, seconds=GONE_WAIT, check_lock=True):
        """While the window is not shown and no tray exists, Sedjem would run out of sight: open the window after
        `seconds` of that. Called after anything that changes either."""
        tray = self.tray
        with self.lock:
            unseen = not self.quitting and self.state != SHOWN and not tray
            waiting = "tray" in self.timers
        if not unseen:
            self.cancel("tray")
        elif not waiting:
            self.after("tray", seconds, lambda: self.unseen(check_lock))

    def unseen(self, check_lock=True):
        """The wait for a tray is over."""
        with self.lock:
            self.timers.pop("tray", None)
            if self.quitting or self.state == SHOWN:
                return
        if self.tray:
            return
        locked = False
        if check_lock:
            try:
                locked = bool(self.locked())
            except Exception:  # noqa: BLE001 — not known: as not locked
                locked = False
        if locked:
            self.watch()  # the tray is away while the screen is locked: look again later
        elif not self.open():
            self.watch()

    def refresh(self, force=False):
        """Give the icon its text when it changed, and look again later: sooner while transcriptions run."""
        text = status_text(*counts(self.library()))
        with self.lock:
            changed, self.status = force or text != self.status, text
        if changed and self.tray:
            try:
                self.backend.set_status(text)
            except Exception as e:  # noqa: BLE001
                self.report("the icon's text", e)
        self.after("status", IDLE_EVERY if text == NAME else BUSY_EVERY, self.refresh)

    # ---- the ends of transcriptions ---------------------------------------------------------------
    def job_ended(self, job, lines=None, stage=None):
        """A job finished, failed or was cancelled (app/server.py App.job_ended passes on app/jobs.py's call).
        Never raises: the caller is the thread that runs the jobs."""
        try:
            self.ended(job, lines, stage)
        except Exception as e:  # noqa: BLE001
            self.report("a job's end", e)

    def ended(self, job, lines, stage):
        if not isinstance(job, dict) or job.get("assistant"):
            return  # one that an assistant started: the assistant follows it
        outcome = "cancelled" if stage == "cancelled" else {"done": "done", "failed": "failed"}.get(job.get("status"))
        if outcome is None:
            return
        text = {"done": lambda: finished_text(job, lines), "failed": lambda: failed_text(job, stage),
                "cancelled": lambda: cancelled_text(job)}[outcome]()
        key = None if job.get("served") else job.get("id")  # a job for another computer has no page here
        course = job.get("course") if isinstance(job.get("course"), dict) else {}
        if course.get("id") and not job.get("served"):
            with self.lock:  # (a lecture that was tried again has the same id: only its last end counts)
                self.courses.setdefault(course["id"], {})[job.get("id")] = (outcome, (text, key))
            self.after(("course", course["id"]), COURSE_WAIT, lambda: self.course_ended(course))
        else:
            self.tell(text, key)
        self.refresh()

    def tell(self, text, key):
        """Show a notification of an end, when the window is not shown and notifications are on."""
        with self.lock:
            unseen = self.state != SHOWN and not self.quitting
        if unseen and self.setting("notifications", True):
            self.notify(*text, key)  # type: ignore[call-arg]  # text is two values

    def course_ended(self, course):
        """COURSE_WAIT after a lecture of a course ended: nothing while other lectures of the course still run or wait,
        since their end asks again. Else one notification for the course, or the lecture's own when it was the only
        one."""
        cid = course["id"]
        lectures = [j for j in self.library() if (j.get("course") or {}).get("id") == cid and not j.get("served")]
        with self.lock:
            self.timers.pop(("course", cid), None)
            ended = self.courses.get(cid, {})
            # (a lecture that was cancelled while its model ran still says "running" for a moment)
            stopping = {jid for jid, (outcome, _) in ended.items() if outcome == "cancelled"}
            if not ended or any(j.get("status") in WAITING or (j.get("status") in RUNNING and j.get("id") not in stopping)
                                for j in lectures):
                return
            del self.courses[cid]
        outcomes = [outcome for outcome, _ in ended.values()]
        if len(outcomes) == 1:
            (_, told), = ended.values()
            self.tell(*told)
            return
        first = first_lecture(lectures).get("id") if lectures else None
        self.tell(course_text(course.get("title"), *(outcomes.count(x) for x in ("done", "failed", "cancelled"))), first)
