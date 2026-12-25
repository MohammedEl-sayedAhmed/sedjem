"""The local web server: the UI in app/static and a small JSON API (Python standard library only).

Safety: it listens on this computer only (make_server refuses any other host), answers only requests
addressed to 127.0.0.1 (no DNS rebinding), and every request that changes something must carry the
X-Sedjem header, which other websites open in the same browser cannot send (no cross-site requests). A
request that the browser marks as another site's is refused too, reading ones included; only the page itself
may be opened from anywhere (Handler.guard).
Every /api request except /api/ping and /api/login must also carry the secret that only this user's
own window has (app/session.py), since other programs on the computer, other user accounts included,
can connect too; the port is new at each start, and so is the secret. Running jobs for other computers (app/remote.py)
has a server of its own, on another port, off unless it is switched on, and so have assistants that connect over HTTP
(app/mcp_http.py).

The MCP server (app/mcp.py) is one of these clients when an assistant starts, follows or cancels a transcription. Its
requests carry "assistant", the assistant's name, and for them this server checks the assistant rules itself, with the
settings as they are at that moment (Handler.assistant): the switch for links or files on, a file only inside a
folder the user allowed, a hosted model only when allowed, never another computer, and a cancel only of a job an
assistant started. Each job an assistant starts is marked "assistant": {"client": name}.
"""
import base64
import collections
import hashlib
import json
import os
import posixpath
import re
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import sysinfo

from . import assistants, compare, courses, drive, engines, exports, hub, local, remote, report, session, updates, usage
from . import mcp_http
from . import startup
from . import video
from . import youtube
from . import transcript as T
from . import history
from .config import FALLBACK_SPEAKER_MODEL, FROZEN, ROOT, _read_json, power_profile, set_power_profile
from .downloads import Downloads
from .jobs import ACTIVE, Joined, Runner, Store, probe_seconds

STATIC = Path(__file__).resolve().parent / "static"
ID = r"(\d{8}-\d{6}-[0-9a-f]{4})"
def _utf8(text):
    """Whether text can be written as UTF-8 (a lone surrogate, which JSON allows, can't)."""
    try:
        text.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def copy_kind(frozen=FROZEN, windows=os.name == "nt"):
    """The kind of copy this is, for how the page says to start it again (app/static/app.js, startAgain): "installed"
    (a desktop build), "source" (the project folder, with app.sh) or "source-windows" (the same, with app.cmd)."""
    return "installed" if frozen else "source-windows" if windows else "source"


COPY = copy_kind()

# The page's preferences (app/static/app.js, updates.js), kept in <storage>/page.json, not in the browser: the port,
# and with it the page's origin and its localStorage, is new at each start (app/session.py)
PREFS = ("sedjem-theme", "sedjem-sort", "sedjem-video-large", "sedjem-update-noticed", "sedjem-update-from",
         "sedjem-youtube-video")
PREFS_FILE = "page.json"
# What the page may load and run, a second layer behind the escaping: the app's own files and API, and nothing inline
# but style attributes, which the page is full of. data: is the tick of a checkbox (app.css), blob: a recording picked
# to upload, played before it is sent, and the one frame YouTube's player, which plays a video added with streaming
# (app/static/youtube.js). See docs/agdr/AgDR-0028-a-strict-policy-and-eval-in-the-native-window-only.md.
PAGE_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
               "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; "
               "frame-src https://www.youtube-nocookie.com; "
               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# The native window opens /?window=native (app/desktop.py): pywebview makes the functions of its bridge with
# new Function and answers them through eval, both in the page, so there, and only there, the policy allows eval
NATIVE_POLICY = PAGE_POLICY.replace("script-src 'self'", "script-src 'self' 'unsafe-eval'")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png"}
AUDIO_EXT = re.compile(r"^\.[A-Za-z0-9]{1,6}$")
NOT_A_LINK = "paste the link of a YouTube video or playlist, or of a Google Drive file or folder"
QUIT_QUESTION_S = 60  # how long the tray's Quit waits for a page to ask its question (App.ask_quit)


class ApiError(Exception):
    """An answer other than 200: {"error": message}, with anything in extra next to it."""

    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


class App:
    """Shared state for all request threads."""

    def __init__(self, cfg):
        self.cfg = cfg
        # the secret in use; make_server makes a new one once it has the port, so a second start that finds the
        # port taken leaves the copy that is running alone (app/session.py)
        self.session = session.Session(cfg.storage)
        self.store = Store(cfg.storage)
        # the anonymous usage counts (app/usage.py); like updates, they send only once an entry point starts them
        self.usage = usage.Usage(cfg, version=lambda: self.updates.running()["version"], facts=self.usage_facts)  # type: ignore[has-type]  # set below, before the counts start
        self.served = Store(cfg.storage / "remote")  # jobs run here for other computers, apart from the library
        self.remote = remote.Remote(self)  # both sides of running jobs on another computer (app/remote.py)
        self.mcp_http = mcp_http.Endpoint(cfg, self.store)  # assistants over HTTP (app/mcp_http.py)
        # what else hears of each job that finished, failed or was cancelled, after the usage counts: the desktop
        # app's notifications (app/background.py), called as fn(job, lines, stage). The runner starts below, before
        # anything can listen, and gives up a job that the app died on (Runner.recover), so the ends wait for listen()
        self.job_listeners = []
        self.unheard = collections.deque(maxlen=50)  # None once an entry point has called listen()
        self.ends_lock = threading.Lock()  # guards the two
        self.runner = Runner(Joined(self.store, self.served), cfg, gpus=self.gpu_names, ended=self.job_ended)
        self.runner.remote = self.remote
        self.runner.recover()
        self.downloads = Downloads(cfg, done=self.usage.downloaded)
        self.server = None
        self.desktop = False    # set by the desktop app
        self.on_quit = None     # the desktop app closes its window instead of just stopping the server
        # The desktop app in the tray: both are None in a browser and with --server, and set by a desktop start.
        # background: its controller (app/background.py), read here for `tray`, whether a tray exists now.
        # startup: the start-up entry (app/startup.py), with exists() and apply(on).
        self.background = None
        self.startup = None
        self.on_show = None     # the desktop app shows its window: fn(job id or None) -> whether it did (show)
        self.quit_asked = None  # when the tray's Quit asked for the page's question (ask_quit), until a page takes it
        self.gpu = None         # what transcribe.py can use here; found in the background at start
        self.gpu_probing = False
        self.used: tuple = (0.0, None)  # (time, bytes) of the last count of the transcriptions' size
        self.inspected = {}      # link -> (time, what youtube or drive.inspect found), for adding it right after
        self.settings_lock = threading.Lock()  # settings.json is read, changed and written one request at a time
        self.prefs_lock = threading.Lock()  # and so is page.json, the page's preferences
        # Settings → Updates (app/updates.py); its background check is started by the app's entry points
        self.updates = updates.Updates(cfg, quit=self.quit, show_folder=lambda folder: show_folder(folder),
                                       port=lambda: self.server.server_address[1] if self.server else None)
        self.probe_gpu()

    def quit(self, restarting=False):
        """Quit as Settings → Quit does: the desktop app closes its window, else the server stops. restarting: an
        update starts the app again, on a new port (app/session.py), so it quits the same way."""
        threading.Thread(target=self.on_quit or self.server.shutdown, daemon=True).start()

    def job_ended(self, job, lines=None, stage=None):
        """A job finished, failed or was cancelled (app/jobs.py Runner.ended; stage: where a failed job stopped, or
        "cancelled"): the usage counts first, then each listener, also for a job that was cancelled and for one run
        here for another computer. One that fails stops neither the others nor the thread that runs the jobs."""
        with self.ends_lock:
            listeners = list(self.job_listeners)
            if self.unheard is not None:
                self.unheard.append((job, lines, stage))
        self.tell((self.usage.job_ended, *listeners), job, lines, stage)

    def listen(self, *listeners):
        """An entry point says, once, what else hears of the ends of jobs: these are told now of the ones that ended
        since the start, then of each as it ends. None in a browser and with --server."""
        with self.ends_lock:
            before, self.unheard = self.unheard or (), None
            self.job_listeners.extend(listeners)
        for end in before:
            self.tell(listeners, *end)

    @staticmethod
    def tell(listeners, job, lines, stage):
        for fn in listeners:
            try:
                fn(job, lines, stage)
            except Exception:  # noqa: BLE001 — telling of a job's end is never a reason for a job to fail
                pass

    def show(self, job=None):
        """Show the desktop app's window, at a transcription when its id is given: whether a window is in front
        now. False without a desktop app that can (a browser, --server), and for a window Sedjem can't see."""
        fn = self.on_show
        return bool(fn(job)) if fn else False

    # Quit in the tray's menu while transcriptions run: the page asks first, as Settings → Quit does. The tray can't
    # reach the page, so the server keeps the question for it: GET /api/jobs, which the page reads every 2 seconds
    # while transcriptions run, and the status's background say that one waits ("quit_question": true); the page
    # takes it with POST /api/quit/question, asks, and quits with POST /api/quit. Only the first page that takes it
    # asks. A question that no page took within QUIT_QUESTION_S is forgotten, so it never shows up much later.
    def ask_quit(self):
        """The tray's Quit (app/background.py), with transcriptions running: a page is to ask whether to quit."""
        self.quit_asked = time.monotonic()

    def quit_question(self):
        """Whether a question of the tray's Quit waits for a page."""
        asked = self.quit_asked
        return asked is not None and time.monotonic() - asked < QUIT_QUESTION_S

    def take_quit_question(self):
        """A page takes the question, to ask it: whether one waited. It no longer waits after."""
        with self.settings_lock:
            waiting = self.quit_question()
            self.quit_asked = None
        return waiting

    def background_view(self):
        """The status's "background": None in a browser and with --server, where Sedjem has no tray and never
        starts at sign-in (the page shows one line that says so, with no switches). For a desktop start {"tray":
        whether a tray exists now (without one the window's X quits, and the page says why), "start_at_sign_in":
        whether the start-up entry exists now (the setting of that name is what the user chose), "quit_question":
        whether the tray's Quit waits for the page's question}."""
        if self.background is None:
            return None
        return {"tray": bool(getattr(self.background, "tray", False)),
                "start_at_sign_in": bool(self.startup and self.startup.exists()),
                "quit_question": self.quit_question()}

    def end_on_signal(self):
        """The signals that Linux sends when the user logs out, shuts the computer down or closes the app's terminal
        still end the app, but as a proper exit (Runner.shutdown), so it doesn't look like a crash at the next start.
        For the entry points, in the main thread. Windows ends a process without one."""
        def end(number, _frame):
            self.runner.shutdown()
            signal.signal(number, signal.SIG_DFL)
            signal.raise_signal(number)
        for name in ("SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number and signal.getsignal(number) == signal.SIG_DFL:  # (nohup ignores SIGHUP, and that stays)
                signal.signal(number, end)

    def probe_gpu(self):
        if self.gpu_probing:
            return
        self.gpu_probing = True

        def run():
            try:
                self.gpu = engines.gpu_info(self.cfg)
            finally:
                self.gpu_probing = False
        threading.Thread(target=run, daemon=True, name="sedjem-gpu").start()

    def usage_facts(self):
        """active_month's props (app/usage.py), once the GPU check has an answer (it waits up to two minutes, in the
        usage counts' thread): the kind of install, the window, this computer in broad ranges, some settings, the
        library's size, and which models are downloaded and which hosted services have a key."""
        end = time.monotonic() + 120
        while self.gpu is None and time.monotonic() < end:
            time.sleep(0.5)
        try:
            free = shutil.disk_usage(self.cfg.storage).free
        except OSError:
            free = None
        return {**usage.facts(self.updates.running()["kind"], self.desktop, self.gpu, power=power_profile(), free=free),
                **usage.settings_facts(self.cfg), **usage.library_facts(self.store.list()),
                **usage.adoption_facts(self.cfg)}

    def gpu_names(self):
        """The graphics cards the check found, for the job details; None until it has run (or if it failed)."""
        devices = (getattr(self, "gpu", None) or {}).get("devices")  # jobs may start before __init__ ends
        return [d.get("name") for d in devices if isinstance(d, dict)] if isinstance(devices, list) else None

    def cuda_ready(self):
        items = self.cfg.download_items()
        return bool((self.gpu or {}).get("cuda_libs")) or ("cuda" in items and self.downloads.status("cuda")["installed"])

    def runs_on(self, model):
        """Where a local model is expected to run: "gpu" or "cpu"."""
        gpu = self.gpu or {}
        if model["kind"] != "local" or self.cfg.setting("device") == "cpu":
            return "cpu"
        if model["engine"] in ("cohere", "gguf") and gpu.get("devices"):
            return "gpu"
        if model["engine"] == "whisper" and gpu.get("cuda_devices") and self.cuda_ready():
            return "gpu"
        return "cpu"

    def speed(self, model, jobs):
        """The processing time / audio length to expect: measured on this computer (the median of the last
        runs on the same kind of device and power profile), else the config's figure."""
        where, power = self.runs_on(model), power_profile()
        past = [j["rtf"] for j in jobs if j.get("model") == model["id"] and j.get("status") == "done" and j.get("rtf")
                and j.get("kind") == "local" and (j.get("audio_s") or 0) >= 60 and j.get("power") == power
                and device_class(j.get("device")) == where][:5]
        if past:
            return {"rtf": round(statistics.median(past), 3), "measured": True, "runs_on": where}
        rtf = model.get("rtf_gpu") if where == "gpu" and model.get("rtf_gpu") else model.get("rtf")
        return {"rtf": rtf, "measured": False, "runs_on": where}

    def model_info(self, model, jobs=None):
        # the download before the files (Downloads.status says why): a download that ends meanwhile shows as
        # still running, never as done with the model not ready, which left its card greyed out until the next check
        items = self.cfg.download_items()
        download = self.downloads.status(model["id"]) if model["id"] in items else None
        ready, reason = self.cfg.availability(model)
        keys = ("id", "kind", "engine", "title", "tagline", "facts", "service", "key_url", "rtf", "rtf_gpu", "prompt", "hub",
                "privacy", "prompt_hint", "speakers_hint", "maker")
        if model["kind"] == "local":  # for the details in Settings
            try:
                file = (model.get("hub") or {}).get("file") or report.model_file(self.cfg, model) \
                    or posixpath.basename(model.get("cohere_model") or "") or None
            except Exception:  # noqa: BLE001 — a detail is never a reason for the status to fail
                file = None
            extra = {**hub.about(model), "file": file}
        else:
            extra = {"api_model": model.get("api_model") or ", ".join(model.get("speech_models") or []) or None,
                     "language": model.get("locale") or model.get("language")}
        return {**{k: model.get(k) for k in keys}, "about": extra, "ready": ready, "reason": reason,
                "speed": self.speed(model, self.store.list() if jobs is None else jobs) if model["kind"] == "local" else None,
                "key_source": self.cfg.key_source(model) if model["kind"] == "hosted" else None,
                "download": download,
                "region": self.cfg.region(model) if "region" in model else None}

    def speaker_models(self):
        """Settings → Models, Speaker labels: each speaker model with its download (and `item`, the download's id)
        and whether it is on disk, the one chosen, the one used (the one chosen once it is downloaded, else
        TitaNet-small, the fallback; None: no speaker labels)."""
        cfg, items = self.cfg, self.cfg.download_items()
        models = cfg.speaker_models()
        # the downloads before the files, as in model_info: one that ends meanwhile still shows as running
        downloads = {m["item"]: self.downloads.status(m["item"]) for m in models.values() if m["item"] in items}
        used = cfg.speaker_model()
        keys = ("id", "title", "note", "maker", "max_speakers", "item")
        return {"chosen": cfg.speaker_model_choice(models), "used": used and used["id"], "fallback": FALLBACK_SPEAKER_MODEL,
                "models": [{**{k: m.get(k) for k in keys}, "ready": cfg.speaker_model_ready(m),
                            "download": downloads.get(m["item"])} for m in models.values()]}

    def used_bytes(self):
        """Disk space of all transcriptions (audio copies, transcripts, logs), counted at most every 30 s."""
        at, size = self.used
        if size is None or time.time() - at > 30:
            size = sum(f.stat().st_size for f in self.store.root.rglob("*") if f.is_file())
            self.used = (time.time(), size)
        return size

    def prefs(self):
        """The page's preferences (PREFS), kept in <storage>/page.json."""
        found = _read_json(self.cfg.storage / PREFS_FILE)
        return {k: v for k, v in found.items() if k in PREFS and isinstance(v, str)}

    def set_prefs(self, changes):
        """Change some of the page's preferences ({name: text, or null to forget it}); returns them all."""
        for k, v in changes.items():
            if k not in PREFS:
                raise ApiError(400, f"not a page preference: {k}")
            if v is not None and not (isinstance(v, str) and len(v) <= 1000 and _utf8(v)):
                raise ApiError(400, f"{k}: a text of at most 1000 characters, or null")
        with self.prefs_lock:
            kept = {k: v for k, v in {**self.prefs(), **changes}.items() if v is not None}
            session.write_private(self.cfg.storage / PREFS_FILE, json.dumps(kept, indent=1))  # a temporary file of its own
        return kept

    def status(self):
        jobs = self.store.list()
        items = self.cfg.download_items()
        gpu = self.gpu or {}
        if gpu.get("cuda_devices") and not gpu.get("cuda_libs") and "cuda" in items \
                and self.downloads.status("cuda")["installed"]:
            self.probe_gpu()  # the NVIDIA libraries were just downloaded: check them again
        settings = self.cfg.settings()
        notices = ROOT / "THIRD-PARTY-NOTICES"  # the licences of what a desktop build bundles (desktop/notices.py)
        return {
            # a desktop build's stamp names its version (a nightly preview is newer than app.__version__)
            "app": "sedjem", "version": self.updates.running()["version"],
            "desktop": self.desktop, "frozen": FROZEN, "home": str(self.cfg.home),
            "notices": str(notices) if notices.is_file() else None,
            "models": [self.model_info(m, jobs) for m in self.cfg.models.values()],
            "catalog": hub.catalog(self.cfg),  # recommended models (app/catalog.toml)
            "voiceprints": self.downloads.status("voiceprints") if "voiceprints" in items else None,  # TitaNet-small's
            "speaker_models": self.speaker_models(),  # which one labels the speakers (Settings → Models)
            "cuda": self.downloads.status("cuda") if "cuda" in items else None,
            "deno": self.downloads.status("deno") if "deno" in items else None,  # for YouTube links
            "youtube": {"runtime": youtube.runtime(self.cfg), "courses": str(self.cfg.courses)},
            "gpu": self.gpu, "gpu_probing": self.gpu_probing,
            "defaults": {**self.cfg.defaults, "model": self.cfg.default_model()},  # with the model pinned in Settings
            "settings": settings,
            # the first-start question about checking for updates, and the top bar's pill (app/updates.py)
            "update": self.updates.summary(settings),
            # the switch for the anonymous usage counts, and whether the first-start dialog is to tell of them
            "usage": self.usage.summary(settings),
            "cpu_threads": sysinfo.cpu_threads(),
            "speakers_ready": self.cfg.speakers_ready(),
            "power": power_profile(),
            "performance_while_running": bool(self.cfg.setting("performance_while_running")),
            "storage": {"dir": str(self.cfg.storage), "free_gb": round(shutil.disk_usage(self.cfg.storage).free / 1e9, 1),
                        "used_mb": round(self.used_bytes() / 1e6), "jobs": len(jobs)},
            "active": sum(1 for j in jobs if j["status"] in ACTIVE),
            "remote": self.remote.summary(),  # the paired computers jobs can be sent to (app/remote.py)
            "background": self.background_view(),  # the desktop app in the tray; None in a browser and with --server
        }

    def assistants_view(self):
        """Settings → Assistants: the switches, the folders assistants may transcribe files from (each with whether
        it is a folder now), what is hidden one by one (newest first, with titles), the newest entries of the log of
        what assistants asked, and the configuration for each assistant. http: whether they may connect over HTTP,
        whether Sedjem listens and why not, the address, and the configuration for that, with <token> in place of
        the token, which only assistants_token gives."""
        s = self.cfg.settings()
        jobs = {j["id"]: j for j in self.store.list()}  # newest first
        marks = s["mcp_hidden"] if isinstance(s["mcp_hidden"], list) else []
        folders = [f for f in s["mcp_folders"] if isinstance(f, str)] if isinstance(s["mcp_folders"], list) else []
        return {"settings": {k: bool(s[k]) for k in ("mcp_courses", "mcp_recordings")}
                | {k: s[k] is True for k in ("mcp_write", "mcp_links", "mcp_files", "mcp_hosted")},
                "folders": [{"path": f, "found": os.path.isdir(f)} for f in folders],
                "hidden": [hidden_item(k, jobs) for k in reversed(marks) if isinstance(k, str)],
                "log": [log_item(e, jobs) for e in assistants.read_log(self.cfg, 50)],
                "snippets": assistants.snippets(self.cfg),
                "http": {**(http := self.mcp_http.view()), "snippets": assistants.http_snippets(http["url"])}}


def device_class(device):
    """"gpu" or "cpu" from a job's device, e.g. "vulkan: Intel(R) Iris(R) Xe Graphics" (older jobs have none)."""
    return "gpu" if (device or "").split(":")[0] in ("vulkan", "cuda", "metal", "rocm") else "cpu"


def summary(job):
    """A job as the list and the group give it. main: whether it is its recording's main transcript (the list and the
    group say it of the group's one main transcript, app/compare.py); branch: {name, from: {id, version}} for a
    branch, else None; recorded: when the recording was made (sysinfo.recording), or for a job made before that was
    kept, or not prepared yet, when it was added."""
    keys = ("id", "title", "created", "model", "model_title", "kind", "status", "stage", "done", "total",
            "audio_s", "seconds", "rtf", "elapsed", "source_name", "source_url", "youtube_id", "drive_id", "stream",
            "course", "branch", "remote", "assistant")
    source = job.get("source") if isinstance(job.get("source"), dict) else {}
    return {**{k: job.get(k) for k in keys}, "main": job.get("main") is True,
            "recorded": source.get("recorded") or job.get("created")}


# ---- assistants (app/assistants.py) -----------------------------------------------------------------

def job_assistants(cfg, job):
    """Whether assistants may see a transcription, for its page. reason: None (they may), "switch" (the switch
    for its kind is off), "course" (its course is hidden) or "hidden" (it is hidden on its own); hidden_key:
    the mark that hides it, if one does. The switch is named first: it hides it whatever the marks say."""
    s = cfg.settings()
    hidden = set(s.get("mcp_hidden") or ())
    key, *rest = assistants.keys(job)
    course = rest[0] if rest else None
    switch = "mcp_courses" if assistants.kind(job) == "course" else "mcp_recordings"
    hidden_key = course if course in hidden else key if key in hidden else None
    reason = None
    if not s[switch]:
        reason = "switch"
    elif hidden_key:
        reason = "course" if hidden_key == course else "hidden"
    return {"visible": assistants.visible(cfg, job, s), "reason": reason, "hidden_key": hidden_key,
            "key": key, "hidden": key in hidden, "course_key": course, "course_hidden": course in hidden,
            "switch": switch, "switch_on": bool(s[switch])}


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def day(iso):
    """2026-09-25T22:00:00+03:00 -> 25 Sep 2026"""
    try:
        d = datetime.fromisoformat(str(iso))
    except ValueError:
        return ""
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def hidden_item(key, jobs):
    """A transcription or course hidden from assistants, as Settings lists it: {key, kind, title, detail}. One
    that is no longer in the app keeps its key (title None), so its mark can still be taken off."""
    kind, _, ident = str(key).partition(":")
    if kind == "job":
        job = jobs.get(ident)
        if job is None:
            return {"key": key, "kind": "transcription", "title": None, "detail": "This transcription was deleted"}
        course = job.get("course") or {}
        detail = (f"{course.get('title') or 'A course'}, lecture {course.get('index')}" if course.get("id")
                  else "YouTube video" if job.get("youtube_id") else f"Recording, {day(job.get('created'))}".rstrip(", "))
        return {"key": key, "kind": "transcription", "title": job.get("title") or "Untitled", "detail": detail}
    lectures = [j for j in jobs.values() if (j.get("course") or {}).get("id") == ident]
    if not lectures:
        return {"key": key, "kind": "course", "title": None, "detail": "Its lectures were deleted"}
    course = lectures[0]["course"]  # the newest lecture's
    n, count = len({j["course"].get("index") for j in lectures}), course.get("count")
    lectures_text = f"{n} of {count} lectures" if isinstance(count, int) and count > n else f"{n} lecture{'' if n == 1 else 's'}"
    return {"key": key, "kind": "course", "title": course.get("title") or "Course", "detail": lectures_text}


# What an assistant asked, in words: the actions are app/mcp.py's tools, resources/read and prompts/get, and
# the detail is what it was about, as the server words it ("tokenizers, in Prompt Engineering"): (with the
# detail, without one). An action this list doesn't know (a newer server's) is shown by its own name.
ASKED = {"list_transcriptions": ("Listed the transcriptions ({})", "Listed the transcriptions"),
         "list_courses": ("Listed the courses ({})", "Listed the courses"),
         "course_outline": ("Read the outline of {}", "Read the outline of a course"),
         "get_transcript": ("Read {}", "Read a transcript"),
         "search": ("Searched for {}", "Searched the transcripts"),
         "get_course_text": ("Read the course text of {}", "Read the text of a course"),
         "save_version": ("{}", "Asked to save a version"),  # the detail says what was saved, or why it wasn't
         # starting, following and cancelling transcriptions: the detail says what was done, or why it wasn't
         "list_models": ("Listed the models ({})", "Listed the models"),
         "inspect_link": ("{}", "Looked at a link"),
         "transcribe_link": ("{}", "Asked to transcribe a link"),
         "transcribe_file": ("{}", "Asked to transcribe a file"),
         "job_status": ("{}", "Asked how transcriptions are going"),
         "cancel_job": ("{}", "Asked to cancel a transcription"),
         "resources/read": ("Read {}", "Read a transcript or a course"),
         "prompts/get": ("Used the prompt {}", "Used a prompt"),
         "tools/call": ("Asked for {}", "Asked for a tool that doesn't exist")}


def asked(entry):
    """An entry of the log in words: Searched for tokenizers, in Prompt Engineering. A detail that only says
    again what the words say ("courses" after Listed the courses) is left out."""
    action = str(entry.get("action") or "")
    detail = " ".join(str(entry.get("detail") or "").split())
    with_detail, plain = ASKED.get(action) or ("{}: {}", action.replace("_", " ").replace("/", " ").strip().capitalize() or "Asked")
    if not detail or detail.lower() in plain.lower().split():
        return plain
    return with_detail.format(detail) if action in ASKED else with_detail.format(plain, detail)


def log_item(entry, jobs):
    """An entry of the log for Settings, with the titles of the transcriptions it names (None for one that
    was deleted since) and what was asked in words. saved: an assistant saved a new version of a transcript, the
    one in version (Settings makes these stand out)."""
    ids = [str(i) for i in entry.get("ids") or []] if isinstance(entry.get("ids"), list) else []
    version = entry.get("version") if isinstance(entry.get("version"), int) and not isinstance(entry.get("version"), bool) else None
    return {"time": str(entry.get("time") or ""), "client": str(entry.get("client") or ""),
            "action": str(entry.get("action") or ""), "detail": str(entry.get("detail") or ""), "ids": ids,
            "titles": [(jobs[i].get("title") or "Untitled") if i in jobs else None for i in ids], "text": asked(entry),
            "saved": entry.get("action") == "save_version" and version is not None, "version": version}


def attachment(stem, ext, lead=""):
    """A Content-Disposition for a download named stem.ext (app/exports.py stem), with an ASCII name for clients that
    don't read the UTF-8 one: the name without its other letters. lead: the title at the start of stem; when it has no
    ASCII letter or digit (a title in Arabic letters), the ASCII name has "transcript" in its place. A name with no
    ASCII letter or digit left at all (a zip named after a course in Arabic letters) is transcript.ext."""
    name = f"{stem}.{ext}"
    if lead and stem.startswith(lead) and not re.search(r"[A-Za-z0-9]", lead):
        name_ascii = f"transcript{stem[len(lead):]}.{ext}"
    else:
        name_ascii = name
    # (no dot at its start, which would hide the file, and no dot or space at its end, which Windows drops)
    plain = " ".join(re.sub(r"[^A-Za-z0-9._()-]", " ", name_ascii.removesuffix(f".{ext}")).split()).strip(" .")
    name_ascii = f"{plain}.{ext}" if re.search(r"[A-Za-z0-9]", plain) else f"transcript.{ext}"
    return f'attachment; filename="{name_ascii}"; filename*=UTF-8\'\'{urllib.parse.quote(name)}'


def parse_options(p, cfg, model):
    speakers = str(p.get("speakers", cfg.defaults.get("speakers", "auto"))).lower()
    if speakers not in ("none", "auto"):
        if not speakers.isdigit() or not 1 <= int(speakers) <= 20:
            raise ApiError(400, "speakers must be none, auto or 1-20")
        speakers = int(speakers)  # type: ignore[assignment]  # a number from here on
    language = str(p.get("language", cfg.defaults.get("language", "ar")))
    if language not in ("ar", "en", "auto"):
        raise ApiError(400, "language must be ar, en or auto")
    prompt = str(p.get("prompt") or "")[:2000] if model.get("prompt") else ""
    return {"speakers": speakers, "language": language, "prompt": prompt}


class Handler(BaseHTTPRequestHandler):
    server_version = "Sedjem"
    protocol_version = "HTTP/1.1"
    app: App  # set by make_server

    def log_message(self, fmt, *args):  # quiet; errors are returned to the UI instead
        pass

    # ---- plumbing ----------------------------------------------------------------------------
    def reply(self, status, body=b"", ctype="application/json; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, obj, status=200):
        self.reply(status, json.dumps(obj, ensure_ascii=False).encode())

    def length(self):
        """The request's Content-Length; 400 if it isn't a number, and the connection closes after the answer,
        since the body can't be found."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            self.close_connection = True
            raise ApiError(400, "Content-Length must be a number")
        return n

    def body_json(self, limit=5_000_000):
        n = self.length()
        if n > limit:
            raise ApiError(413, "request too large")
        self._body_read = True
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise ApiError(400, "invalid JSON")

    def guard(self, method, path, params):
        port = self.server.server_address[1]  # type: ignore[index]  # make_server listens on this computer only (LOOPBACK)
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        if self.headers.get("Host") not in allowed:
            raise ApiError(403, "requests must be addressed to 127.0.0.1")
        origin = self.headers.get("Origin")
        if path == "/api/login":  # also posted by <storage>/open-sedjem.html, a local file (Origin: null)
            if origin and origin != "null" and origin.removeprefix("http://") not in allowed:
                raise ApiError(403, "cross-site request refused")
            return  # login() checks the secret itself
        if origin and origin.removeprefix("http://") not in allowed:
            raise ApiError(403, "cross-site request refused")
        # Browsers say where a request comes from, also for a media element or an image, which send no Origin
        site = self.headers.get("Sec-Fetch-Site")
        if path.startswith("/api/"):
            # Data is for the page alone: a page on another port of this computer is "same-site". "none" is the user's
            # own doing, such as the browser's Save video as; but a speculation rule on another site makes the browser
            # ask ahead with "none" too, for a tab that site then opens, and Sec-Purpose tells the two apart
            refused = site not in (None, "none", "same-origin") or self.headers.get("Sec-Purpose") is not None
        else:  # the page holds no data, so a link on another site may open it, but nothing may load or frame it
            refused = site == "cross-site" and not (path == "/" and self.headers.get("Sec-Fetch-Dest") == "document")
        if refused:
            raise ApiError(403, "cross-site request refused")
        if method not in ("GET", "HEAD") and self.headers.get("X-Sedjem") != "1":
            raise ApiError(403, "missing X-Sedjem header")
        if path.startswith("/api/") and path != "/api/ping" and not self.app.session.allows(self.headers):
            media = re.fullmatch(rf"/api/jobs/{ID}/(?:audio|video)", path)  # a media element can't send a header
            if not (media and method in ("GET", "HEAD") and self.app.session.signed(params.get("sig"), media.group(1))):
                raise ApiError(401, "open Sedjem from its own window: this page has no access to it yet")

    def dispatch(self, method):
        self._body_read = False  # one handler serves every request on a keep-alive connection
        path, _, query = self.path.partition("?")
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(query).items()}
        try:
            self.guard(method, path, params)
            for verb, pattern, fn in ROUTES:
                m = re.fullmatch(pattern, path)
                if m and verb == ("GET" if method == "HEAD" else method):
                    return fn(self, params, *m.groups())
            raise ApiError(404, "not found")
        except (ApiError, compare.Invalid) as e:
            self.drain()
            self.json({"error": str(e), **getattr(e, "extra", {})}, e.status)
        except ConnectionError:  # the browser went away (e.g. seeking the player); Windows: ConnectionAbortedError
            self.close_connection = True
        except Exception as e:  # report instead of dropping the connection
            self.drain()
            self.json({"error": f"{type(e).__name__}: {e}"}, 500)
        finally:
            self.drain()  # a body the handler didn't need would be read as the next request

    def drain(self):
        """Read an unread request body so the connection stays usable."""
        if self._body_read:
            return
        self._body_read = True
        try:
            n = self.length()
        except ApiError:  # the body can't be found: the connection closes
            return
        if n > 50_000_000:  # not worth reading a big upload we refused: close the connection instead
            self.close_connection = True
        elif n:
            try:
                self.rfile.read(n)
            except OSError:
                self.close_connection = True

    def do_GET(self):
        self.dispatch("GET")

    def do_HEAD(self):
        self.dispatch("HEAD")

    def do_POST(self):
        self.dispatch("POST")

    def do_PATCH(self):
        self.dispatch("PATCH")

    def do_DELETE(self):
        self.dispatch("DELETE")

    # ---- static -----------------------------------------------------------------------------------
    def static(self, _params, name="index.html"):
        f = (STATIC / name).resolve()
        if STATIC not in f.parents or not f.is_file():  # nosem: request-path  # looked at only when it is in STATIC
            raise ApiError(404, "not found")
        # nosem: request-path  # in STATIC, checked above
        self.reply(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"),
                   headers={"Content-Security-Policy": PAGE_POLICY} if f.suffix == ".html" else None)

    def index(self, params):
        """The page, in the theme the user chose (app/static/index.html would find it in localStorage, which is new
        with each port), so it doesn't show the other theme while it loads its preferences, and with the kind of copy
        (COPY), so it can say how to start Sedjem again when it has no status. A browser without the secret gets
        this page too, so nothing else goes into it."""
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        theme = self.app.prefs().get("sedjem-theme")
        shown = f' data-theme="{theme}"' if theme in ("light", "dark") else ""
        page = page.replace('<html lang="en">', f'<html lang="en"{shown} data-copy="{COPY}">', 1)
        # (the native window's own start is never cross-site: a link on another site gets the page without eval)
        native = params.get("window") == "native" and self.headers.get("Sec-Fetch-Site") != "cross-site"
        policy = NATIVE_POLICY if native else PAGE_POLICY
        self.reply(200, page.encode(), TYPES[".html"], headers={"Content-Security-Policy": policy})

    # ---- API ----------------------------------------------------------------------------------------
    def ping(self, params):
        """Whether Sedjem answers on this port, for starting it a second time. With ?nonce=, it also proves that it
        is this user's own copy, for this port, without showing the secret (app/session.py)."""
        nonce = str(params.get("nonce") or "")
        if nonce and not re.fullmatch(r"[0-9a-f]{16,64}", nonce):
            raise ApiError(400, "nonce: 16 to 64 hex digits")
        found = {"app": "sedjem"}
        if nonce:
            found["proof"] = self.app.session.proof(nonce, self.server.server_address[1])  # type: ignore[index]  # an internet address: (host, port)
        self.json(found)

    def login(self, _params):
        """The secret (app/session.py), posted as a form by <storage>/open-sedjem.html. The answer is a page from
        this origin that stores it for the app's page (sessionStorage, which belongs to this tab and this port) and
        goes on."""
        n = self.length()
        if n > 4096:
            raise ApiError(413, "request too large")
        self._body_read = True
        raw = self.rfile.read(n).decode("utf-8", "replace")
        if not self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded"):
            raise ApiError(415, "a form is expected")
        form = urllib.parse.parse_qs(raw)
        if not self.app.session.ok(form.get("secret", [""])[-1]):
            raise ApiError(401, "wrong secret")
        # the transcription to open (a click on its notification): only the id of one that is in the library, and
        # the address the page goes on to is made here, never taken from the request
        jid = form.get("job", [""])[-1]
        job = jid if re.fullmatch(ID, jid) and self.app.store.get(jid) is not None else None
        page = self.app.session.landing_page(job)
        script = page.partition("<script>")[2].partition("</script>")[0]  # its only one, allowed by its hash
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.reply(200, page.encode(), "text/html; charset=utf-8",
                   headers={"Referrer-Policy": "no-referrer",
                            "Content-Security-Policy": f"default-src 'none'; script-src 'sha256-{digest}'; "
                                                       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})

    def status(self, _params):
        self.json(self.app.status())

    def get_prefs(self, _params):
        self.json(self.app.prefs())

    def patch_prefs(self, _params):
        changes = self.body_json(limit=20_000)
        if not isinstance(changes, dict):
            raise ApiError(400, "an object of preferences is expected")
        self.json(self.app.set_prefs(changes))

    def list_jobs(self, _params):
        """{"jobs": [...]}, newest first, each with its recording's group, whether it is the main transcript, and
        changed: when its latest version was saved (history/index.json), else when it finished or was added. With
        "served": how many jobs for other computers run or wait here, which the page's question to quit names.
        "quit_question": whether the tray's Quit waits for the page to ask its question (App.ask_quit)."""
        store = self.app.store
        jobs = store.list()
        compare.fill_later(store, jobs)  # fingerprints of older jobs, for the groups
        groups = compare.group_ids(jobs)
        mains = compare.mains(jobs, groups)  # one main transcript per recording, at most
        self.json({"jobs": [{**summary(j), "group": groups[j["id"]], "main": mains.get(groups[j["id"]]) == j["id"],
                             "changed": history.latest_time(store, j["id"]) or j.get("finished") or j.get("created")}
                            for j in jobs],
                   "served": sum(j["status"] in ACTIVE for j in self.app.served.list()),
                   "quit_question": self.app.quit_question()})

    def assistant(self, p, switch=None):
        """For a request that an assistant made through the MCP server (app/mcp.py), which carries "assistant", its
        name: the mark for the jobs it starts, {"client": name}, once the assistant rules hold with the settings as
        they are now; None for any other request. switch: the setting that must be on, "mcp_links" or "mcp_files"
        (None: one of them). An assistant never sends a job to another computer."""
        if not isinstance(p, dict) or "assistant" not in p:
            return None
        name = p["assistant"]
        if not isinstance(name, str):
            raise ApiError(400, "assistant must be the assistant's name")
        s = self.app.cfg.settings()
        if not (s.get(switch) is True if switch else assistants.starts_jobs(None, s)):
            what = {"mcp_links": "start transcriptions from links", "mcp_files": "transcribe files"}.get(
                switch, "start transcriptions")
            raise ApiError(403, f"assistants may not {what}: that is off in Settings → Assistants")
        if p.get("run_on"):
            raise ApiError(403, "assistants can't send a transcription to another computer")
        return {"client": " ".join(name.split())[:120]}

    def assistant_model(self, mark, model):
        """A hosted model uploads the recording: an assistant may choose one only when the user allowed it. Any kind of
        model but a local one counts as hosted here, so a kind added later is refused until it is thought through."""
        if mark and model.get("kind") != "local" and not assistants.hosted(self.app.cfg):
            raise ApiError(403, f"assistants may not use {model['title']}: it uploads the recording to "
                                f"{model.get('service') or 'its service'}, and hosted models are off for assistants in "
                                "Settings → Assistants")

    def ready_model(self, p, default=None):
        """The model a request names (else the default), if it can run now; a hosted one only with the
        user's consent to upload the recording."""
        cfg = self.app.cfg
        model = cfg.models.get(p.get("model") or default or cfg.default_model())
        if model is None:
            raise ApiError(400, "unknown model")
        ready, reason = cfg.availability(model)
        if not ready:
            raise ApiError(400, f"{model['title']} is not ready: {reason}")
        if model["kind"] == "hosted" and str(p.get("confirm_upload")).lower() not in ("1", "true"):
            raise ApiError(400, f"confirm that the recording may be uploaded to {model['service']}")
        return model

    def remote_choice(self, p, default=None):
        """For a job on a paired computer (run_on, app/remote.py): (the computer, the model as that computer listed it,
        the job's fields that say so). The recording goes there only with consent, the form's tick, which is asked the
        first time for each computer. A computer that doesn't answer now still gets the job: it runs here instead when
        it starts, if it can."""
        rem = self.app.remote
        cid = str(p.get("run_on") or "")
        try:
            computer = rem.computer(cid)
        except remote.RemoteError:
            raise ApiError(400, "that computer isn't paired with this one")
        model_id = str(p.get("model") or default or "")
        if not remote.MODEL_ID.fullmatch(model_id):
            raise ApiError(400, "unknown model")
        if rem.listed_model(cid, model_id) is None:
            rem.ask(cid)  # its models as they are now
        model = rem.listed_model(cid, model_id)
        if model is None and rem.listed.get(cid) is not None:
            raise ApiError(400, f"that model isn't installed on {computer['name']}")
        if not computer.get("consented") and str(p.get("confirm_send")).lower() not in ("1", "true"):
            raise ApiError(400, f"confirm that the recording may be sent to {computer['name']} on your network")
        here = self.app.cfg.models.get(model_id) or {}
        model = model or {"id": model_id, "title": here.get("title") or model_id, "prompt": here.get("prompt")}
        return computer, model, {"remote": {"id": computer["id"], "name": computer["name"]}, "kind": "remote",
                                 "model_title": model["title"]}

    def job_model(self, p, mark=None):
        """(the paired computer or None, the model, the job's fields that say so) for a request that may name a paired
        computer (run_on, as remote_choice) or else a model here that is ready, and that an assistant may use."""
        if p.get("run_on"):  # on a paired computer
            return self.remote_choice(p)
        model = self.ready_model(p)
        self.assistant_model(mark, model)
        return None, model, {"assistant": mark} if mark else {}

    def create_job(self, params):
        cfg, runner = self.app.cfg, self.app.runner
        ctype = self.headers.get("Content-Type", "")
        is_json = ctype.startswith("application/json")
        p = self.body_json() if is_json else params
        mark = self.assistant(p, "mcp_files")
        if mark:  # an assistant: a recording inside a folder the user allowed, by its real path, never an upload
            if not is_json:
                raise ApiError(403, "an assistant transcribes a file by its path, not an upload")
            try:
                p = {**p, "path": assistants.recording_path(p.get("path"), self.app.cfg.settings())}
            except assistants.Refused as e:
                raise ApiError(403, str(e))
        computer, model, extra = self.job_model(p, mark)
        options = parse_options(p, cfg, model)
        if is_json:  # a file already on this computer: read it in place, no copy
            source = Path(str(p.get("path") or "")).expanduser()
            if source.is_dir():  # nosem: request-path  # the user's file, or allowed by recording_path
                raise ApiError(400, f"{source} is a folder, not a file: a folder's recordings are added as a course")
            if not source.is_file():  # nosem: request-path  # the user's file, or allowed by recording_path
                raise ApiError(400, f"file not found: {source}")
            job = runner.new_job(title=p.get("title") or source.stem, source_name=source.name,
                                 model_id=model["id"], options=options, source_path=str(source.resolve()), **extra)
        else:
            name = Path(p.get("name") or "recording").name
            ext = Path(name).suffix if AUDIO_EXT.match(Path(name).suffix or "") else ".bin"
            n = self.length()
            if n <= 0:
                raise ApiError(400, "empty upload")
            if n > cfg.max_upload:
                raise ApiError(413, f"file is larger than the {cfg.max_upload // 1024 ** 3} GB limit")
            cfg.storage.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(cfg.storage).free < n * 1.2 + 1e9:
                raise ApiError(507, "not enough free disk space for this file")
            try:  # one of several files added together, which make a course (app/local.py)
                course = local.upload_course(p)
            except local.LocalError as e:
                raise ApiError(400, str(e))
            if course:
                extra = {**extra, "course": course}
            job = runner.new_job(title=p.get("title") or Path(name).stem, source_name=name,
                                 model_id=model["id"], options=options, **extra)
            dest = self.app.store.dir(job["id"]) / f"source{ext.lower()}"
            try:
                # nosem: request-path  # Store.dir's folder, and AUDIO_EXT lets only letters and digits into the ending
                with open(dest, "wb") as f:
                    left = n
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            raise ApiError(400, "upload interrupted")
                        f.write(chunk)
                        left -= len(chunk)
                self._body_read = True
            except BaseException:
                self.app.store.delete(job["id"])
                raise
            # The file keeps its own modified time (the browser's lastModified, in ms), as a copy would: it is the
            # recording's date when its tags have none (sysinfo.recording)
            try:
                # nosem: request-path  # Store.dir's folder, and AUDIO_EXT lets only letters and digits into the ending
                os.utime(dest, (time.time(), float(p["modified"]) / 1000))
            except (KeyError, ValueError, OverflowError, OSError):
                pass
        if computer and not computer.get("consented"):  # the tick was given: not asked again for this computer
            self.app.remote.consent(computer["id"])
        runner.submit(job["id"])
        self.json(summary(self.app.store.get(job["id"])), 201)

    # Links (app/youtube.py, app/drive.py): a YouTube video or playlist, made into one job per video, or a Google
    # Drive file or folder, one job per file. /api/youtube and /api/youtube/inspect are the names these had before
    # Drive links, kept for scripts.
    def inspect_link(self, url, check_captions=True):
        """What youtube.inspect or drive.inspect finds at a link, by its host; ApiError for another site."""
        host = youtube.link_host(url)
        try:
            if host in drive.HOSTS:
                return drive.inspect(self.app.cfg, url)
            if host in youtube.HOSTS:
                return youtube.inspect(self.app.cfg, url, check_captions=check_captions)
        except (youtube.YouTubeError, drive.DriveError) as e:
            raise ApiError(400, str(e))
        raise ApiError(400, NOT_A_LINK)

    def link_inspect(self, _params):
        """{url}: a YouTube video or playlist, its videos in order and which have captions made by people; a Google
        Drive file, its name and length; or a Drive folder, its audio and video files in natural name order and how
        many subfolders and other files it skipped."""
        p = self.body_json()
        self.assistant(p, "mcp_links")
        url = str(p.get("url") or "").strip()
        found = self.inspect_link(url)
        self.app.inspected = {k: v for k, v in self.app.inspected.items() if time.time() - v[0] < 1800}
        self.app.inspected[url] = self.app.inspected[found["url"]] = (time.time(), found)
        self.json(found)

    def link_add(self, _params):
        """{url, model, speakers, language, prompt, confirm_upload, entries (the ids of the videos to transcribe;
        default all), and for YouTube captions (use captions made by people, default true) and stream (download only
        the sound, and play the video from YouTube; default false)}: one job per video, queued in playlist order,
        with the playlist as their course, or one job for a Google Drive file, or for each file picked of a Drive
        folder, queued in the folder's order with the folder as their course. Answers {"jobs": [...]}."""
        cfg, runner, store = self.app.cfg, self.app.runner, self.app.store
        p = self.body_json()
        mark = self.assistant(p, "mcp_links")
        model = self.ready_model(p)
        self.assistant_model(mark, model)
        options = parse_options(p, cfg, model)
        url = str(p.get("url") or "").strip()
        at, found = self.app.inspected.get(url, (0, None))
        if found is None or time.time() - at > 1800:
            found = self.inspect_link(url, check_captions=False)
        on_drive = found.get("site") == "drive"
        what = "file" if on_drive else "video"
        wanted = p.get("entries")
        if wanted is not None and not isinstance(wanted, list):
            raise ApiError(400, f"entries must be a list of {what} ids")
        picked = None if wanted is None else {str(x) for x in wanted}
        entries = [e for e in found["entries"] if e["available"] and (picked is None or e["id"] in picked)]
        if not entries:
            raise ApiError(400, f"choose at least one {what} that can be downloaded")
        if on_drive and any(not drive.DRIVE_ID.fullmatch(str(x)) for x in [found["id"]] + [e["id"] for e in entries]):
            raise ApiError(400, "a file has an id Google Drive doesn't use")
        if not on_drive and any(not youtube.SAFE_ID.fullmatch(str(e["id"])) for e in entries):  # it names files
            raise ApiError(400, "a video has an id YouTube doesn't use")
        cfg.storage.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(cfg.storage).free < 2e9:
            raise ApiError(507, f"not enough free disk space to download {what}s")
        course = None
        if found["kind"] == "folder":  # a Drive folder: a course, with no files in the courses folder and no count
            course = {"id": found["id"], "title": found["title"], "url": drive.folder_url(found["id"]),
                      "count": found["count"]}
        elif found["kind"] == "playlist":
            course = {"id": found["id"], "title": found["title"], "url": found["url"], "count": found["count"]}
            if not any((j.get("course") or {}).get("id") == course["id"] for j in store.list()):
                self.app.usage.count(courses_created=1)  # a playlist added for the first time
            course["folder"] = courses.folder_name(store, course)
        stream = str(p.get("stream", False)).lower() in ("1", "true")  # every video of a playlist alike
        marked = {"assistant": mark} if mark else {}  # started by an assistant (app/mcp.py)
        jobs = []
        for e in entries:
            extra = {"course": {**course, "index": e["index"]}, **marked} if course else dict(marked)
            if on_drive:  # the file itself, then as an upload: no streaming, no captions
                jobs.append(runner.new_job(title=e["title"], source_name=e["name"], model_id=model["id"], options=options,
                                           source_url=drive.file_url(e["id"]), drive_id=e["id"], **extra))
                continue
            if stream:
                extra["stream"] = True
            jobs.append(runner.new_job(title=e["title"], source_name=f"{e['title']}.mp4", model_id=model["id"],
                                       options=options, source_url=youtube.watch_url(e["id"]), youtube_id=e["id"],
                                       use_captions=str(p.get("captions", True)).lower() not in ("0", "false"), **extra))
        for job in jobs:  # in playlist (or folder) order: downloads run one at a time, in the order they were queued
            runner.submit(job["id"])
        self.json({"jobs": [summary(store.get(j["id"])) for j in jobs]}, 201)

    def job(self, jid):
        job = self.app.store.get(jid)
        if job is None:
            raise ApiError(404, "no such transcription")
        return job

    def get_job(self, _params, jid):
        job = self.job(jid)
        folder = self.app.store.dir(jid)
        data = self.app.store.transcript(jid)
        out = {"job": job, "lines": data["lines"] if data else engines.partial_lines(folder),
               "edited": bool(data and data.get("edited")), "partial": data is None,
               "has_audio": (folder / "audio.flac").exists(),
               "has_video": bool(job.get("video")) and (folder / video.NAME).exists()}
        out["details"] = report.details(job, out["lines"], out["edited"])
        out["detail_groups"] = report.groups(out["details"])  # the same, as the lines the job page shows
        out["version"] = history.current(self.app.store, jid, self.app.cfg)  # None while it runs
        out["assistants"] = job_assistants(self.app.cfg, job)  # whether assistants may read it, and why not
        out["media_sig"] = self.app.session.sign(jid)  # ?sig= for its audio and video (app/session.py)
        if job["status"] in ("failed", "interrupted", "cancelled"):
            log = folder / "log.txt"
            out["log"] = log.read_text(encoding="utf-8", errors="replace")[-4000:] if log.exists() else ""
        self.json(out)

    def lines_of(self, jid):
        data = self.app.store.transcript(jid)
        return data["lines"] if data else engines.partial_lines(self.app.store.dir(jid))

    def change_from(self, job, p):
        """What a request asks to change (title, speaker_names, lines, merge: {from, into}), as
        (change, kind, merge) for history.save."""
        change, kind, merge = {}, "rename", None
        if "title" in p:
            change["title"] = str(p["title"]).strip()[:200] or job["title"]
        if "speaker_names" in p:
            change["speaker_names"] = {str(k): str(v).strip()[:60] for k, v in (p["speaker_names"] or {}).items()
                                       if str(v).strip() and re.fullmatch(r"\d{1,3}", str(k))}
        if "lines" in p or "merge" in p:
            if job["status"] in ACTIVE:
                raise ApiError(409, "wait until the transcription has finished")
            lines = self.lines_of(job["id"])
            if "lines" in p:
                lines, kind = clean_lines(p["lines"]), "edit"
            if "merge" in p:
                src, dst = str(p["merge"].get("from")), str(p["merge"].get("into"))
                if not (re.fullmatch(r"\d{1,3}", src) and re.fullmatch(r"\d{1,3}", dst)):
                    raise ApiError(400, "speaker ids are numbers")
                names = change.get("speaker_names", job.get("speaker_names") or {})
                moved, who = sum(1 for x in lines if x["speaker"] == src), {"speaker_names": names}
                if "lines" not in p:
                    kind, merge = "merge", {"from": src, "note": f"{T.speaker_name(who, src)} merged into "
                                            f"{T.speaker_name(who, dst)} ({moved} line{'' if moved == 1 else 's'})"}
                lines = [{**x, "speaker": dst if x["speaker"] == src else x["speaker"]} for x in lines]
                change["speaker_names"] = {k: v for k, v in names.items() if k != src}  # type: ignore[union-attr]  # only title is a string
            change["lines"] = lines
        return change, kind, merge

    def patch_job(self, _params, jid):
        """A change to the title, speaker names or lines, saved as a new version (app/history.py). With
        base_version, the version the change was made on: when the latest version is another one, 409 with the
        latest one's number ({"error", "version"}) and nothing is changed."""
        store = self.app.store
        p = self.body_json()
        base = p.get("base_version")
        if base is not None and (not isinstance(base, int) or isinstance(base, bool) or base < 0):
            raise ApiError(400, "base_version must be a version number: a whole number, 0 or more")
        with history.locked(store, jid):  # one change at a time, so versions are numbered in the order they are saved
            change, kind, merge = self.change_from(self.job(jid), p)
            try:
                saved = history.save(store, jid, change, kind, p.get("message"), cfg=self.app.cfg, merge=merge,
                                     base_version=base)
            except history.Stale as e:
                now_at = f"version {e.latest} is the latest" if e.latest is not None else "it has no versions yet"
                raise ApiError(409, f"The transcript changed after version {base}: {now_at}. Nothing was saved.",
                               version=e.latest)
        if saved and kind in usage.EDITS:  # an edit, a rename or a merge, in the usage counts
            self.app.usage.count(**{usage.EDITS[kind]: 1})
        self.changed(jid)
        self.get_job({}, jid)

    def changed(self, jid, job=None):
        """After a transcript, its title or its speaker names changed (or it was deleted): a YouTube job's
        files in the courses folder follow (app/courses.py)."""
        courses.try_refresh(self.app.store, self.app.cfg, job or self.app.store.get(jid))

    def diff_job(self, _params, jid):
        """What a PATCH with the same body would change, without saving it: edits are reviewed first."""
        change, _, _ = self.change_from(self.job(jid), self.body_json())
        found = history.preview(self.app.store, jid, change, self.app.cfg)
        if found is None:
            raise ApiError(409, "wait until the transcription has finished")
        self.json(found)

    def delete_job(self, _params, jid):
        job = self.job(jid)
        if job["status"] in ACTIVE:
            self.app.runner.cancel(jid)
            for _ in range(60):  # let a running model stop before its folder goes
                if (self.app.store.get(jid) or {}).get("status") not in ACTIVE:
                    break
                threading.Event().wait(0.25)
        self.app.runner.stop_video(jid)  # its files are closed before the folder goes
        self.app.store.delete(jid)
        self.changed(jid, job)  # a deleted lecture leaves its course's files
        self.json({"deleted": jid})

    def cancel_job(self, _params, jid):
        """Cancels a job. An assistant's request (with "assistant") may cancel only a job that an assistant started and
        that assistants may see; to it, one they may not see isn't there."""
        job = self.job(jid)
        p = self.body_json(limit=20_000)
        if self.assistant(p) is not None:
            if not assistants.visible(self.app.cfg, job):
                raise ApiError(404, "no such transcription")
            if not isinstance(job.get("assistant"), dict):
                raise ApiError(403, "an assistant may cancel only a transcription that an assistant started")
        self.app.runner.cancel(jid)
        self.json(summary(self.app.store.get(jid)))

    def rerun_job(self, _params, jid):
        job = self.job(jid)
        p = self.body_json()
        folder = self.app.store.dir(jid)
        if not (folder / "audio.flac").exists():
            # a YouTube or Drive download that failed, or a recording that couldn't be read and is still there: again
            if job["status"] not in ACTIVE and (job.get("source_url") or self.app.runner.source(job, folder)):
                return self.retry_job(job, p)
            raise ApiError(409, "this transcription has no prepared audio yet")
        if p.get("run_on"):  # again on a paired computer
            computer, model, extra = self.remote_choice(p, job["model"])
            options = parse_options({**(job.get("options") or {}), **p}, self.app.cfg, model)
            new = self.app.runner.rerun(jid, model["id"], options, **extra)
            if not computer.get("consented"):
                self.app.remote.consent(computer["id"])
            return self.json(summary(new), 201)
        model = self.ready_model(p, job["model"])
        options = parse_options({**(job.get("options") or {}), **p}, self.app.cfg, model)
        self.json(summary(self.app.runner.rerun(jid, model["id"], options)), 201)

    def retry_job(self, job, p):
        """The same job, downloaded (a part already downloaded is resumed) or read again, with the model asked for, here
        or on a paired computer. The times the app died on it don't count any more (Runner.reading)."""
        default = job["model"] if p.get("run_on") or job["model"] in self.app.cfg.models else None
        computer, model, extra = self.job_model({**p, "model": p.get("model") or default})
        options = parse_options({**(job.get("options") or {}), **p}, self.app.cfg, model)
        self.app.runner.cancelled.discard(job["id"])
        self.app.store.update(job["id"], **{"model": model["id"], "model_title": model["title"], "remote": None,
                                            "kind": model.get("kind"), **extra}, options=options, error=None,
                              finished=None, prepare_tries=None, video_tries=None, video_skipped=None)
        if computer and not computer.get("consented"):
            self.app.remote.consent(computer["id"])
        self.app.runner.submit(job["id"])
        self.json(summary(self.app.store.get(job["id"])), 201)

    def send_file(self, f, ctype):
        """A file, or the part of it a Range header asks for (206; 416 outside the file), so players can seek."""
        size = f.stat().st_size
        start, end, status = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:  # suffix range: the last N bytes
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.reply(416, headers={"Content-Range": f"bytes */{size}"})
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(f, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(1 << 16, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def audio(self, _params, jid):
        self.job(jid)
        f = self.app.store.dir(jid) / "audio.flac"
        if not f.exists():
            raise ApiError(404, "audio not ready")
        self.send_file(f, "audio/flac")

    def video(self, _params, jid):
        """The recording's picture for the job page (app/video.py), when it has one."""
        self.job(jid)
        f = self.app.store.dir(jid) / video.NAME
        if not f.exists():
            raise ApiError(404, "this transcription has no video")
        self.send_file(f, "video/mp4")

    def export(self, params, jid, fmt):
        job = self.job(jid)
        if fmt not in T.EXPORTS:
            raise ApiError(404, "unknown format")
        fn, ctype = T.EXPORTS[fmt]
        n = params.get("version")  # text: "0" is the model's output; without it, the current version
        shown, lines, edited = self.at_version(job, n)
        details = None if params.get("details") == "0" else report.details(shown, lines, edited)
        body = fn(shown, lines, details).encode()
        if self.command == "GET" and params.get("details") == "0":  # the text that Copy asks for, without the details
            self.app.usage.count(copies=1)
        elif self.command == "GET":  # an export
            self.app.usage.exported(fmt)
        stem = exports.stem(job, tag=f"v{n}" if n else "")  # (the title it has now, as the page names it)
        lead = exports.safe(exports.clean(job.get("title")) or "transcript")
        self.reply(200, body, ctype, {"Content-Disposition": attachment(stem, fmt, lead)})

    def export_many(self, _params):
        """{ids, format, combined, as}: the transcripts chosen in the Export dialog, in the order given
        (app/exports.py). A zip with a file for each (as "zip", the default); their files as JSON, for the page to
        write into a folder (as "files": each with its path, its text, and the other name to use when its name is
        taken in the folder, or null); or with combined: true, one file with them all (text, Markdown or JSON).
        Transcriptions that have no transcript yet are left out."""
        p = self.body_json(limit=500_000)
        ids = p.get("ids")
        # the format's own name from the table, not the request's text, since it goes into a header (file name)
        fmt = {name: name for name in T.EXPORTS}.get(str(p.get("format")))
        if not (isinstance(ids, list) and 1 <= len(ids) <= 5000
                and all(isinstance(x, str) and re.fullmatch(ID, x) for x in ids)):
            raise ApiError(400, "ids: a list of transcription ids")
        if fmt is None:
            raise ApiError(400, "unknown format")
        combined = p.get("combined") is True
        if combined and fmt not in exports.COMBINED:
            raise ApiError(400, "subtitles can't be combined into one file")
        try:
            jobs = exports.chosen(self.app.store, ids)
        except KeyError as e:
            raise ApiError(404, f"no such transcription: {e.args[0]}")
        if not jobs:
            raise ApiError(400, "none of these transcriptions has a transcript yet")
        self.app.usage.exported(fmt, len(jobs))  # a file of this format for each (app/usage.py)
        if p.get("as") == "files" and not combined:
            return self.json({"files": [{"path": a, "text": b, "other": c} for a, b, c in exports.files(jobs, fmt, beside=True)]})
        stem = exports.name(jobs)
        if combined:
            body, ctype, ext = exports.combined(jobs, fmt).encode(), T.EXPORTS[fmt][1], fmt
        else:
            body, ctype, ext = exports.zipped(exports.files(jobs, fmt)), "application/zip", "zip"
        self.reply(200, body, ctype, {"Content-Disposition": attachment(stem, ext)})

    # transcripts of one recording: grouping, comparing and combining them (app/compare.py)
    def job_group(self, _params, jid):
        """The transcripts of a recording: its main one first, then the others oldest first, each with its label
        (a branch's name, else the model's title, numbered when two have the same one) and whether it is main."""
        self.job(jid)
        gid, jobs = compare.group_of(self.app.store, jid)
        main, names = compare.main_of(jobs), compare.labels(jobs)
        self.json({"group": gid, "jobs": [{**summary(j), "group": gid, "main": j is main, "label": names[j["id"]]}
                                          for j in compare.main_first(jobs)]})

    def branch_job(self, _params, jid):
        """{version, name}: a new transcript of the same recording that starts as that version of this one, a
        branch (app/jobs.py Runner.branch). No model runs. The name is required: spaces are folded and it is cut
        at 60 characters. A branch of a transcription hidden from assistants is hidden too. Answers like POST
        /api/jobs/<id>/rerun: 201 with the new job."""
        job, p, cfg = self.job(jid), self.body_json(), self.app.cfg
        n = p.get("version")
        if isinstance(n, str) and re.fullmatch(r"[0-9]{1,6}", n):
            n = int(n)
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise ApiError(400, "version must be a version number: a whole number, 0 or more")
        name = " ".join(str(p.get("name") or "").split())[:60].strip()
        if not name:
            raise ApiError(400, "give the branch a name")
        if job["status"] in ACTIVE:
            raise ApiError(409, "wait until the transcription has finished")
        if not (self.app.store.dir(jid) / "audio.flac").exists():
            raise ApiError(409, "this transcription has no prepared audio")

        def hide_too(new):  # before the branch is listed, so an assistant never sees it
            with self.app.settings_lock:
                hidden = cfg.setting("mcp_hidden")
                if isinstance(hidden, list) and f"job:{jid}" in hidden:
                    assistants.set_hidden(cfg, f"job:{new}", True)
        try:
            new = self.app.runner.branch(jid, n, name, before=hide_too)
        except KeyError:
            raise ApiError(404, "no such version")
        except ValueError as e:  # the list of hidden transcriptions is full
            raise ApiError(400, str(e))
        self.app.usage.count(branches=1)
        self.changed(new["id"], new)
        self.json(summary(new), 201)

    def set_main(self, _params, jid):
        """{"main": true or false}: this transcript becomes its recording's main one (no other of the group stays
        main), or stops being main. Only a finished transcript can be main. A course's files follow the main
        transcript. Answers like GET /api/jobs/<id>/group."""
        p, store = self.body_json(), self.app.store
        if not isinstance(p.get("main"), bool):
            raise ApiError(400, "main must be true or false")
        self.job(jid)
        _, jobs = compare.group_of(store, jid)  # (works out older jobs' fingerprints first)
        with store.lock:
            job = self.job(jid)
            if p["main"] and job["status"] != "done":
                raise ApiError(409, "only a finished transcription can be the main one")
            if p["main"]:
                for other in jobs:
                    if other["id"] != jid and (store.get(other["id"]) or {}).get("main"):
                        store.update(other["id"], main=False)
            store.update(jid, main=p["main"])
        self.changed(jid)
        self.job_group({}, jid)

    def compare_jobs(self, params):
        ids = [x for x in str(params.get("ids") or "").split(",") if x]
        found = compare.view(self.app.store, ids, params.get("base"))
        found["media_sig"] = self.app.session.sign(found["base"])  # ?sig= for the base's audio (app/session.py)
        if not params.get("base"):  # the compare view opened (it names the base when another one is chosen)
            self.app.usage.compared()
        self.json(found)

    def combine_jobs(self, _params):
        """The picked parts saved as a new version of the base transcript; answers like GET /api/jobs/<id>."""
        base, saved = compare.save_combined(self.app.store, self.body_json(), self.app.cfg)
        if saved:
            self.app.usage.count(combines=1)
        self.changed(base)
        self.get_job({}, base)

    def combine_preview(self, _params):
        """What POST /api/combine with the same body would change, to review it first."""
        self.json(compare.preview_combined(self.app.store, self.body_json(), self.app.cfg))

    def at_version(self, job, n):
        """(job, lines, edited by hand) as they are now, or as they were at version n."""
        if not n:
            data = self.app.store.transcript(job["id"])
            return job, self.lines_of(job["id"]), bool(data and data.get("edited"))
        found = history.at(self.app.store, job["id"], int(n), self.app.cfg) if re.fullmatch(r"[0-9]{1,6}", n) else None
        if found is None:
            raise ApiError(404, "no such version")
        return found

    # ---- version history (app/history.py) ----------------------------------------------------------
    def versions(self, _params, jid):
        self.job(jid)
        self.json({"versions": history.ensure(self.app.store, jid, self.app.cfg) or []})

    def get_version(self, params, jid, n):
        """Version n and its differences from the version before, or from ?against=m."""
        self.job(jid)
        against = params.get("against")
        if against is not None and not re.fullmatch(r"[0-9]{1,6}", against):
            raise ApiError(404, "no such version")
        found = history.version(self.app.store, jid, int(n), self.app.cfg, None if against is None else int(against))
        if found is None:
            raise ApiError(404, "no such version")
        self.json(found)

    def patch_version(self, _params, jid, n):
        """{"message": ...} adds, changes or clears the message of version n."""
        self.job(jid)
        message = self.body_json().get("message")
        try:
            versions = history.set_message(self.app.store, jid, int(n), message, self.app.cfg)
        except KeyError:
            raise ApiError(404, "no such version")
        self.json({"versions": versions})

    def restore_version(self, _params, jid, n):
        """Version n becomes the current one again, saved as a new version (optional {"message": ...})."""
        self.job(jid)
        message = self.body_json().get("message")
        try:
            restored = history.restore(self.app.store, jid, int(n), message, self.app.cfg)
        except KeyError:
            raise ApiError(404, "no such version")
        if restored:
            self.app.usage.count(restores=1)
        self.changed(jid)
        self.get_job({}, jid)

    def save_key(self, _params):
        p = self.body_json()
        model = self.app.cfg.models.get(p.get("model"))
        if model is None or model["kind"] != "hosted":
            raise ApiError(400, "not a hosted model")
        if "region" in p and "region" in model:  # Azure Speech: saved next to the key; empty = the config's
            region = str(p.get("region") or "").strip().lower()
            if region and not re.fullmatch(r"[a-z0-9]{2,40}", region):
                raise ApiError(400, "a region is a name like westeurope")
            self.app.cfg.save_key(f"{model['id']}:region", region)
        if "key" in p or "region" not in p:  # a request with only a region keeps the key
            self.app.cfg.save_key(model["id"], str(p.get("key") or "").strip())
        self.json(self.app.model_info(model))

    def power(self, _params):
        profile = self.body_json().get("profile")
        if profile not in ("performance", "balanced", "power-saver"):
            raise ApiError(400, "unknown power profile")
        if not set_power_profile(profile):
            raise ApiError(500, "could not change the power profile (is powerprofilesctl available?)")
        self.json({"power": power_profile()})

    def probe(self, _params):
        path = Path(str(self.body_json().get("path") or "")).expanduser()
        if path.is_dir():  # nosem: request-path  # the user chose this file
            raise ApiError(400, f"{path} is a folder, not a file")
        if not path.is_file():  # nosem: request-path  # the user chose this file
            raise ApiError(404, f"file not found: {path}")
        self.json(probed(path))

    # Recordings on this computer as a course (app/local.py): a folder's, or several files picked together, each read
    # in place. Only the user's own page adds them: an assistant transcribes one file at a time (POST /api/jobs).
    def not_for_assistants(self, p):
        if isinstance(p, dict) and "assistant" in p:
            raise ApiError(403, "assistants can't add a folder or files as a course; they transcribe one file at a time")

    def local_inspect(self, _params):
        """{path}: a file on its own, as POST /api/probe gives it with "kind": "file", or a folder's recordings in
        natural name order with what was skipped ("kind": "folder"); {paths}: files picked together ("kind": "files");
        {names, folders}: the names of files from the browser, and how many folders came with them, listed in the
        same way ("upload": true)."""
        p = self.body_json()
        self.not_for_assistants(p)
        try:
            found = local.inspect(p.get("path"), p.get("paths"), p.get("names"), p.get("folders", 0))
        except local.LocalError as e:
            raise ApiError(400, str(e))
        self.json({**probed(Path(found["path"])), "kind": "file"} if found["kind"] == "file" else found)

    def local_add(self, _params):
        """{path (a folder), entries (the real paths of its recordings to transcribe; default all)} or {paths (files
        picked together), title (the course's name)}, with model, speakers, language, prompt, confirm_upload, and
        run_on and confirm_send for a paired computer: one job per recording, read in place, queued in the order of
        the list, with the folder, or the files, as their course. Paths without a title whose recordings are all in
        one folder are that folder's course, as the folder with only those files picked; with a title, they are a
        course of files picked together with that name. Answers {"jobs": [...]}."""
        runner, store = self.app.runner, self.app.store
        p = self.body_json()
        self.not_for_assistants(p)
        computer, model, extra = self.job_model(p)
        options = parse_options(p, self.app.cfg, model)
        wanted = p.get("entries")
        if wanted is not None and not isinstance(wanted, list):
            raise ApiError(400, "entries must be a list of the recordings' paths")
        try:
            if p.get("paths") is not None:
                # with a title (the page's list of files from several folders, with its Course name), a course of
                # files picked together, even when the ones left ticked are all in one folder; without, files from
                # one folder are that folder's course (local.inspect_picked)
                found = local.inspect_files(p["paths"]) if "title" in p else local.inspect_picked(p["paths"])
                if found["kind"] == "folder":
                    course = local.folder_course(store, found)
                    wanted = found["picked"] if wanted is None else wanted
                else:
                    course = local.files_course(p.get("title"), found["count"])
            else:
                found = local.inspect_folder(p.get("path"))
                course = local.folder_course(store, found)
        except local.LocalError as e:
            raise ApiError(400, str(e))
        picked = None if wanted is None else {str(x) for x in wanted}
        entries = [e for e in found["entries"] if picked is None or e["id"] in picked]
        if not entries:
            raise ApiError(400, "choose at least one recording")
        jobs = []
        for e in entries:  # type: ignore[misc]  # the e above ends with its except
            jobs.append(runner.new_job(title=e["title"], source_name=e["name"], model_id=model["id"], options=options,
                                       source_path=e["id"], course={**course, "index": e["index"]}, **extra))
        if computer and not computer.get("consented"):  # the tick was given: not asked again for this computer
            self.app.remote.consent(computer["id"])
        for job in jobs:  # in the order of the list
            runner.submit(job["id"])
        self.json({"jobs": [summary(store.get(j["id"])) for j in jobs]}, 201)

    def settings(self, _params):
        """Save the settings a request names; answers like GET /api/status. start_at_sign_in also writes or removes
        the start-up entry (app/startup.py) before the answer: when that fails, the setting stays as it was and
        the answer is 500 {"error": the reason, "setting": "start_at_sign_in"}. Only a desktop start can turn it on."""
        p = self.body_json()
        values = {k: p[k] for k in self.app.cfg.SETTINGS if k in p}
        entry = self.app.startup
        if values.get("start_at_sign_in") is True and entry is None:
            raise ApiError(400, "start_at_sign_in: only the desktop app can start when you sign in")
        with self.app.settings_lock:
            before = self.app.cfg.settings()
            try:
                self.app.cfg.save_settings(**values)
            except ValueError as e:
                raise ApiError(400, str(e))
            if "start_at_sign_in" in values and entry is not None:
                try:
                    entry.apply(values["start_at_sign_in"])
                except startup.StartupError as e:
                    self.app.cfg.save_settings(start_at_sign_in=before["start_at_sign_in"] is True)
                    on = "on" if values["start_at_sign_in"] else "off"
                    raise ApiError(500, f"Couldn't turn {on} start at sign-in: {e}", setting="start_at_sign_in")
        self.app.usage.settings_changed(before, self.app.cfg.settings())  # turned off: what was kept goes at once
        if "remote_serve" in values:  # Run jobs for other computers: listen, or stop
            self.app.remote.apply()
        if "mcp_http" in values:  # assistants over HTTP: listen, or stop; sent again while on, it tries the port again
            self.app.mcp_http.apply()
        self.json(self.app.status())

    # Assistants over MCP (app/assistants.py; app/mcp.py is the server they start): Settings → Assistants. The
    # two switches are saved with the other settings (POST /api/settings).
    def assistants_info(self, _params):
        self.json(self.app.assistants_view())

    def hide_from_assistants(self, _params):
        """{key: "job:<id>" or "course:<playlist id>", hidden: true or false}: hidden from assistants, or
        shown again. Answers like GET /api/assistants."""
        p = self.body_json()
        if not isinstance(p.get("hidden"), bool):
            raise ApiError(400, "hidden must be true or false")
        with self.app.settings_lock:
            try:
                assistants.set_hidden(self.app.cfg, p.get("key"), p["hidden"])
            except ValueError as e:
                raise ApiError(400, str(e))
        self.json(self.app.assistants_view())

    def clear_assistants_log(self, _params):
        """Empties the list of what assistants asked. Answers like GET /api/assistants."""
        try:
            assistants.clear_log(self.app.cfg)
        except OSError as e:
            raise ApiError(500, f"could not clear the list: {e}")
        self.json(self.app.assistants_view())

    def assistants_token(self, _params):
        """{new: false}: the token that assistants need over HTTP, {"token": ...}, when the user asks to see or copy
        it. {new: true}: a new one, which takes the place of the one in use at once. 409 before the switch was ever
        on, since there is none yet."""
        p = self.body_json(limit=1000)
        if not isinstance(p, dict) or not isinstance(p.get("new"), bool):
            raise ApiError(400, "new must be true or false")
        try:
            token = self.app.mcp_http.token(new=p["new"])
        except mcp_http.NoToken:
            raise ApiError(409, "There is no token yet: let assistants connect over HTTP first")
        except OSError as e:
            raise ApiError(500, f"The new token couldn't be saved ({e.strerror or type(e).__name__}); the one before "
                                "still works")
        self.json({"token": token})

    # Other computers (app/remote.py): Settings, Other computers. The serving side's switch is saved with the other
    # settings (POST /api/settings with remote_serve).
    def remote_info(self, _params):
        self.json(self.app.remote.view())

    def remote_code(self, _params):
        """A new one-time pairing code, shown on this computer to be typed on the other. Answers like GET /api/remote."""
        try:
            self.app.remote.open_code()
        except remote.Denied as e:
            raise ApiError(e.status, str(e))
        self.json(self.app.remote.view())

    def remote_close_code(self, _params):
        self.app.remote.close_code()
        self.json(self.app.remote.view())

    def remote_revoke(self, _params, cid):
        """A computer no longer allowed to send jobs here (its token stops working at once)."""
        try:
            self.app.remote.revoke(cid)
        except remote.Denied as e:
            raise ApiError(e.status, str(e))
        self.json(self.app.remote.view())

    def remote_pair(self, _params):
        """{address, code}: pair with the computer at address, which shows the code. Answers like GET /api/remote."""
        p = self.body_json()
        try:
            self.app.remote.pair(p.get("address"), p.get("code"))
        except remote.Unreachable as e:
            raise ApiError(502, f"Couldn't reach {p.get('address')}: {e}. Check that Sedjem runs there with Run jobs for "
                                f"other computers turned on, and that both computers are on the same network")
        except remote.RemoteError as e:
            raise ApiError(400, str(e))
        self.json(self.app.remote.view())

    def remote_forget(self, _params, cid):
        """Unpair from a computer this one sends jobs to. Answers like GET /api/remote."""
        try:
            self.app.remote.forget(cid)
        except remote.RemoteError as e:
            raise ApiError(404, str(e))
        self.json(self.app.remote.view())

    def remote_ask(self, _params, cid):
        """What a paired computer says now: {"online": true, "name", "models" (its installed local models), "speakers",
        "machine", "busy"}, or {"online": false, "error"}."""
        self.json(self.app.remote.ask(cid))

    def open_folder(self, _params):
        """Show the data folder in the file manager, or with {"job": id} the courses folder a YouTube job's
        files are in (app/courses.py). Only these folders: the path isn't taken from the request."""
        jid = self.body_json().get("job")
        if jid:
            job = self.job(str(jid))
            if not job.get("youtube_id"):
                raise ApiError(400, "only a YouTube video's transcript has a course folder")
            try:
                path = courses.folder_of(self.app.cfg, job)
            except ValueError:
                raise ApiError(400, "this transcription's course folder is not in the courses folder")
            path = path if path.is_dir() else self.app.cfg.courses  # nothing finished yet: the courses folder
            path.mkdir(parents=True, exist_ok=True)
            folder = str(path)
        else:
            folder = str(self.app.cfg.storage)
        try:
            show_folder(folder)
        except OSError as e:
            raise ApiError(500, f"could not open the folder: {e}")
        self.json({"opened": folder})

    def download(self, _params, item_id):
        items = self.app.cfg.download_items()
        if item_id not in items:
            raise ApiError(404, "nothing to download with that name")
        wanted = [item_id]
        if item_id in self.app.cfg.models and "voiceprints" in items:  # speaker labels need it too
            wanted.append("voiceprints")
        try:
            self.app.downloads.start(wanted)
        except OSError as e:
            raise ApiError(507, str(e))
        self.json(self.app.status())

    def cancel_download(self, _params, item_id):
        self.app.downloads.cancel(item_id)
        self.json(self.app.status())

    def remove_download(self, _params, item_id):
        if item_id not in self.app.cfg.download_items():
            raise ApiError(404, "nothing to remove with that name")
        shared = {"cuda", *(m["item"] for m in self.app.cfg.speaker_models().values())}  # what any local run may use
        if any(j["status"] in ACTIVE and (j["model"] == item_id or item_id in shared) and j["kind"] == "local"
               or item_id == "deno" and j.get("stage") == "downloading" for j in self.app.store.list()):
            raise ApiError(409, "a transcription is using it; wait until it has finished")
        try:
            self.app.downloads.remove(item_id)
        except RuntimeError as e:
            raise ApiError(409, str(e))
        self.json(self.app.status())

    # Models added from Hugging Face (app/hub.py)
    def hub_inspect(self, _params):
        p = self.body_json()
        try:
            self.json(hub.inspect(self.app.cfg, p.get("url"), p.get("file"), p.get("revision")))
        except hub.HubError as e:
            raise ApiError(400, str(e))

    def hub_add(self, _params):
        p = self.body_json()
        try:
            model = hub.add(self.app.cfg, p.get("url"), p.get("file"), p.get("revision"))
        except hub.HubError as e:
            raise ApiError(400, str(e))
        self.download({}, model["id"])  # with the voiceprint model, as from a model card; replies with the status

    def forget_model(self, _params, model_id):
        if not (self.app.cfg.models.get(model_id) or {}).get("hub"):
            raise ApiError(404, "no model added from Hugging Face with that id")
        if any(j["status"] in ACTIVE and j["model"] == model_id for j in self.app.store.list()):
            raise ApiError(409, "a transcription is using it; wait until it has finished")
        if (self.app.downloads.jobs.get(model_id) or {}).get("state") == "queued" or self.app.downloads.busy(model_id):
            raise ApiError(409, "wait until the download has finished or cancel it")
        self.app.downloads.remove(model_id)
        hub.forget(self.app.cfg, model_id)
        self.json(self.app.status())

    # Updates (app/updates.py): Settings → Updates, the first-start question and the top bar's pill
    def updates_state(self, _params):
        self.json(self.app.updates.state())

    def check_updates(self, _params):
        """Asks GitHub now, whatever the automatic check is set to (at most about 15 s)."""
        self.app.updates.check()
        self.json(self.app.updates.state())

    def update_settings(self, _params):
        """{"enabled": true or false (check by itself once a day), "channel": "stable" or "latest"}, either or both."""
        p = self.body_json()
        values = {}
        if "enabled" in p:
            if not isinstance(p["enabled"], bool):
                raise ApiError(400, "enabled must be true or false")
            values["update_check"] = p["enabled"]
        if "channel" in p:
            if p["channel"] not in ("stable", "latest"):
                raise ApiError(400, "channel must be stable or latest")
            values["update_channel"] = p["channel"]
        with self.app.settings_lock:
            before = self.app.cfg.settings()
            self.app.cfg.save_settings(**values)
        self.app.updates.settings_changed(before, self.app.cfg.settings())
        self.json(self.app.updates.state())

    def skip_update(self, _params):
        """{"skip": true} skips what is available now (no pill, no notice; Settings still lists it), false undoes it."""
        p = self.body_json()
        if not isinstance(p.get("skip"), bool):
            raise ApiError(400, "skip must be true or false")
        with self.app.settings_lock:
            try:
                self.app.updates.skip(p["skip"])
            except updates.Refused as e:
                raise ApiError(409, str(e))
        self.json(self.app.updates.state())

    def install_update(self, _params):
        """Update now, in the background: GET /api/updates shows how far it got. Refused (409) with the reason when
        it can't run, and while transcriptions run if the app has to restart for it."""
        active = any(j["status"] in ACTIVE for j in self.app.store.list())
        try:
            self.app.updates.start_install(jobs_active=active)
        except updates.Refused as e:
            raise ApiError(409, str(e))
        self.app.usage.count(update_installs=1)
        self.json(self.app.updates.state())

    def quit(self, _params):
        self.json({"bye": True})
        self.app.quit()

    def show(self, _params):
        """{} or {"job": id}: the desktop app shows its window, at that transcription when one is given; a second
        start asks this of the copy that is running. The id must be one of the library's. Answers {"shown": whether
        a window is in front now}: false in a browser and with --server, and for a browser tab, which Sedjem can't
        see, so the second start then opens a window itself, as it always did."""
        p = self.body_json(limit=20_000)
        jid = p.get("job") if isinstance(p, dict) else None
        if jid is not None:
            if not isinstance(jid, str) or not re.fullmatch(ID, jid):
                raise ApiError(400, "job must be a transcription's id")
            self.job(jid)
        self.json({"shown": self.app.show(jid)})

    def quit_question(self, _params):
        """The page takes the question of the tray's Quit (App.ask_quit): {"ask": true} for the one page that is to
        ask "N transcriptions are still running and will be stopped. Quit Sedjem?", and false when none waits."""
        self.json({"ask": self.app.take_quit_question()})


def probed(path):
    """A file on this computer, as POST /api/probe gives it: its real path, name, size and length."""
    # nosem: request-path  # a file the user chose
    return {"path": str(path.resolve()), "name": path.name, "size": path.stat().st_size, "seconds": probe_seconds(path)}


def show_folder(folder):
    """Open one of the app's own folders in the file manager."""
    if os.name == "nt":
        os.startfile(folder)  # type: ignore[attr-defined]  # noqa: S606 — our own folder
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def clean_lines(lines):
    out = []
    for x in lines or []:
        try:
            start, end = float(x["start"]), float(x["end"])
        except (KeyError, TypeError, ValueError):
            raise ApiError(400, "each line needs a numeric start and end")
        text = str(x.get("text") or "").strip()
        speaker = None if x.get("speaker") in (None, "") else str(x["speaker"])
        if speaker is not None and not re.fullmatch(r"\d{1,3}", speaker):
            raise ApiError(400, "speaker ids are numbers")
        if text:
            out.append({"start": start, "end": max(start, end), "text": text[:20000], "speaker": speaker})
    return out


ROUTES: list[tuple] = [
    ("GET", r"/", Handler.index),
    ("GET", r"/static/((?:logos/)?[\w.-]+)", Handler.static),  # logos/: the brands' logo files (brands.js)
    ("GET", r"/api/ping", Handler.ping),     # no secret needed (app/session.py)
    ("POST", r"/api/login", Handler.login),  # checks the secret itself
    ("GET", r"/api/status", Handler.status),
    ("GET", r"/api/prefs", Handler.get_prefs),
    ("PATCH", r"/api/prefs", Handler.patch_prefs),
    ("GET", r"/api/jobs", Handler.list_jobs),
    ("POST", r"/api/jobs", Handler.create_job),
    ("GET", rf"/api/jobs/{ID}", Handler.get_job),
    ("PATCH", rf"/api/jobs/{ID}", Handler.patch_job),
    ("DELETE", rf"/api/jobs/{ID}", Handler.delete_job),
    ("POST", rf"/api/jobs/{ID}/cancel", Handler.cancel_job),
    ("POST", rf"/api/jobs/{ID}/rerun", Handler.rerun_job),
    ("GET", rf"/api/jobs/{ID}/audio", Handler.audio),
    ("GET", rf"/api/jobs/{ID}/video", Handler.video),
    ("GET", rf"/api/jobs/{ID}/export/(\w+)", Handler.export),
    ("POST", r"/api/export", Handler.export_many),
    ("GET", rf"/api/jobs/{ID}/group", Handler.job_group),
    ("POST", rf"/api/jobs/{ID}/branch", Handler.branch_job),
    ("POST", rf"/api/jobs/{ID}/main", Handler.set_main),
    ("GET", r"/api/compare", Handler.compare_jobs),
    ("POST", r"/api/combine", Handler.combine_jobs),
    ("POST", r"/api/combine/preview", Handler.combine_preview),
    ("POST", rf"/api/jobs/{ID}/diff", Handler.diff_job),
    ("GET", rf"/api/jobs/{ID}/versions", Handler.versions),
    ("GET", rf"/api/jobs/{ID}/versions/(\d+)", Handler.get_version),
    ("PATCH", rf"/api/jobs/{ID}/versions/(\d+)", Handler.patch_version),
    ("POST", rf"/api/jobs/{ID}/versions/(\d+)/restore", Handler.restore_version),
    ("POST", r"/api/keys", Handler.save_key),
    ("POST", r"/api/power", Handler.power),
    ("POST", r"/api/settings", Handler.settings),
    ("GET", r"/api/assistants", Handler.assistants_info),
    ("POST", r"/api/assistants/hide", Handler.hide_from_assistants),
    ("POST", r"/api/assistants/log/clear", Handler.clear_assistants_log),
    ("POST", r"/api/assistants/http/token", Handler.assistants_token),
    ("GET", r"/api/remote", Handler.remote_info),
    ("POST", r"/api/remote/code", Handler.remote_code),
    ("DELETE", r"/api/remote/code", Handler.remote_close_code),
    ("DELETE", r"/api/remote/clients/([0-9a-f]{12})", Handler.remote_revoke),
    ("POST", r"/api/remote/pair", Handler.remote_pair),
    ("GET", r"/api/remote/computers/([0-9a-f]{12})", Handler.remote_ask),
    ("DELETE", r"/api/remote/computers/([0-9a-f]{12})", Handler.remote_forget),
    ("POST", r"/api/open-folder", Handler.open_folder),
    ("POST", r"/api/probe", Handler.probe),
    ("POST", r"/api/local/inspect", Handler.local_inspect),
    ("POST", r"/api/local", Handler.local_add),
    ("POST", r"/api/downloads/([\w-]+)", Handler.download),
    ("POST", r"/api/downloads/([\w-]+)/cancel", Handler.cancel_download),
    ("DELETE", r"/api/downloads/([\w-]+)", Handler.remove_download),
    ("POST", r"/api/link/inspect", Handler.link_inspect),
    ("POST", r"/api/link", Handler.link_add),
    ("POST", r"/api/youtube/inspect", Handler.link_inspect),  # the names from before Drive links
    ("POST", r"/api/youtube", Handler.link_add),
    ("POST", r"/api/hub/inspect", Handler.hub_inspect),
    ("POST", r"/api/hub/add", Handler.hub_add),
    ("DELETE", r"/api/models/(hf-[\w-]+)", Handler.forget_model),
    ("GET", r"/api/updates", Handler.updates_state),
    ("POST", r"/api/updates/check", Handler.check_updates),
    ("POST", r"/api/updates/settings", Handler.update_settings),
    ("POST", r"/api/updates/skip", Handler.skip_update),
    ("POST", r"/api/updates/install", Handler.install_update),
    ("POST", r"/api/show", Handler.show),
    ("POST", r"/api/quit", Handler.quit),
    ("POST", r"/api/quit/question", Handler.quit_question),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, SO_REUSEADDR would let another program, another account's included, bind the same port and take some
    # of its connections, the login among them (app/session.py); there the port is the app's alone (server_bind)
    allow_reuse_address = os.name != "nt"
    # A page opens several connections at once. With the default queue of 5, Windows refuses the ones that
    # don't fit while the server is busy (Linux makes them wait), and the page fails to load.
    request_queue_size = 64

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined]  # Windows only
        super().server_bind()

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], ConnectionError):  # the browser dropped a connection it kept open (a player)
            return
        super().handle_error(request, client_address)


LOOPBACK = ("127.0.0.1", "localhost", "::1")  # the hosts the server may listen on: this computer's own


class NotLocal(ValueError):
    """[server] host names an address that other computers can reach. The app has no login, so it doesn't start."""


def make_server(cfg, host=None, port=None):
    host = host or cfg.server["host"]
    if host not in LOOPBACK:
        raise NotLocal(f'[server] host is "{host}", but Sedjem has no login, so it listens only on this computer. '
                       f'Set host = "127.0.0.1" under [server] in {cfg.file}, or in {cfg.storage / "config.toml"} '
                       'if it is set there.')
    app = App(cfg)
    handler = type("BoundHandler", (Handler,), {"app": app})
    try:
        server = Server((host, cfg.server["port"] if port is None else port), handler)
    except OSError:  # the port is taken: the jobs it took up again are let go
        app.runner.shutdown()
        raise
    app.server = server
    app.session.rotate(server.server_address[1])  # this copy has the port: a new secret (app/session.py)
    return server, app
